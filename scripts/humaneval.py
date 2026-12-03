"""Pinned HumanEval+ pilot: official checker, actual Harness, metered live calls.

prepare/plan/summarize never generate. run requires --execute-live and can spend
only the explicitly authorized 1M-token pilot admission budget. Full164x2 requires
a separately authorized manifest/controller extension after the pilot forecast.
"""
import argparse
import datetime
import hashlib
import json
import platform
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from external_benchmarks.agent_adapter import (CALL_RESERVATION,MAX_REQUEST_BYTES,MeteredModel,
                                              run_agent_task,write_json)
from external_benchmarks.campaign import Campaign,BudgetExceeded,validate_manifest
from external_benchmarks.generation import (SSHModelProxy,SSHServiceProxy,build_messages,
                                          extract_candidate,template_metadata)
from external_benchmarks.humaneval_data import (JSONL_SHA256,DATASET_VERSION,EVALPLUS_VERSION,
                                               load_dataset,pilot_task_ids,prepare_dataset)
from external_benchmarks.humaneval_grader import HumanEvalGrader
from runtime.common import Fault
from client.api import settings
from client.remote import RemoteClient

MODEL='deepseek-ai/DeepSeek-V4.1-Flash-1017'
SOURCE_ROOT=Path(__file__).resolve().parents[1]


def source_hashes():
    files=[SOURCE_ROOT/'scripts/humaneval.py',SOURCE_ROOT/'evalplus.Dockerfile']
    for directory in ('external_benchmarks','runtime','client','baf'):
        files.extend(sorted((SOURCE_ROOT/directory).glob('*.py')))
    return {str(p.relative_to(SOURCE_ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def image_id(image):
    result=subprocess.run(['docker','image','inspect',image,'--format','{{.Id}}'],
                          capture_output=True,text=True,check=True,timeout=15)
    return result.stdout.strip()


def proxies(args):
    config=str(Path(args.ssh_config).resolve())
    model=SSHModelProxy(args.ssh_host,config,args.project,expected_model=args.model,
                        expected_max_tokens=4096,expected_base_max_tokens=2048)
    manager=SSHServiceProxy('sandbox-manager',args.ssh_host,config,args.project)
    observed_model=model.probe();observed_manager=manager.probe()
    model.expected_image=observed_model['image_id']
    model.expected_extra_sha256=observed_model['server_extra_sha256']
    manager.expected_image=observed_manager['image_id']
    return model,manager,observed_model,observed_manager


def grader_limits(image):
    grader=HumanEvalGrader(image=image,engine=object())
    config=grader.config(image,Path('/dataset'),Path('/request'),'manifest-only')['HostConfig']
    return {'memory_bytes':config['Memory'],'cpu':config['NanoCpus']/1_000_000_000,
            'pids':config['PidsLimit'],'tmpfs':config['Tmpfs'],'ulimits':config['Ulimits'],
            'wall_timeout_s':grader.wall_timeout}


def public_manifest(args,tasks,observed_model,observed_manager,grader_image):
    # No credentials, provider URLs or private chat data enter this manifest.
    settings_value={'dataset_version':DATASET_VERSION,'evalplus_version':EVALPLUS_VERSION,
                    'controller_python':platform.python_version(),'controller_system':platform.system(),
                    'checker_limits':grader_limits(grader_image),
                    'template':template_metadata(),'generation':{'temperature':0,'max_tokens':4096},
                    'model_proxy':observed_model,'sandbox_manager':observed_manager,
                    'grader_image':grader_image,'source_sha256':source_hashes(),
                    'max_request_bytes':MAX_REQUEST_BYTES,'call_reservation':CALL_RESERVATION,
                    'reservation_assumption':'conservative UTF-8/serialization+framing headroom; admission cap, not verified provider billing bound',
                    'agent_max_steps':16,'agent_run_timeout_s':600,'parallel':1,
                    'mode_order':'alternate first mode by frozen task index; paired sequential',
                    'agent_controller':'actual runtime.Harness on client; SSH borrowed manager session',
                    'transport':'Fedora client export -> SSH/WebDAV/rclone FUSE -> Ubuntu Docker',
                    'comparison_scope':'pilot subset only; one-shot and agent have different tool/call budgets',
                    'extraction':'first Python fence/full source, AST syntax/entry-point check; no repair'}
    return validate_manifest({'campaign_id':args.campaign.name,'phase':'pilot',
                              'task_ids':pilot_task_ids(tasks,count=20,seed=args.seed),
                              'modes':['one-shot','plan-execute'],'seed':args.seed,'model':args.model,
                              'dataset_sha256':JSONL_SHA256,'settings':settings_value,
                              'token_budget':args.token_budget})


def write_summary(campaign):
    summary=campaign.summary()
    stats={}
    records=[]
    for handle,attempt in campaign.attempts.items():
        row={'handle':handle,'mode':attempt['mode'],'task':attempt['task'],'result':attempt['result'],
             'candidate':attempt.get('candidate'),'grade':attempt['grade']}
        records.append(row)
    for mode in campaign.manifest['modes']:
        rows=[row for row in records if row['mode']==mode]
        times=[row['result']['duration_ms'] for row in rows if row['result'] and 'duration_ms' in row['result']]
        totals=[]
        for row in rows:
            attempt=campaign.attempts[row['handle']]
            totals.append(sum((campaign.calls[t]['usage'] or {}).get('total_tokens',0) for t in attempt['calls']))
        stats[mode]={'median_duration_ms':statistics.median(times) if times else None,
                     'reported_tokens':sum(totals),'model_calls':sum(len(campaign.attempts[r['handle']]['calls']) for r in rows)}
    summary.update(performance=stats,attempts=records,
                   complete=all(v['unresolved']==0 and v['finished']==v['planned'] for v in summary['modes'].values()),
                   scope='20 frozen pilot tasks; no full-dataset or leaderboard rank claim')
    path=campaign.root/'summary.json'
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(summary,indent=2)+'\n');temporary.replace(path)
    lines=['# HumanEval+ pilot','',summary['scope'],'',
           '|Mode|Resolved / planned|Strict PASS|Code-only PLUS PASS|Reported tokens|Median duration, s|',
           '|---|---:|---:|---:|---:|---:|']
    for mode,data in summary['modes'].items():
        perf=stats[mode];duration=perf['median_duration_ms']
        lines.append(f"|{mode}|{data['planned']-data['unresolved']}/{data['planned']}|{data['passed']}|{data['candidate_code_plus_pass']}|{perf['reported_tokens']}|{round(duration/1000,3) if duration is not None else '-'}|")
    budget=summary['budget']
    lines+=['',f"Admission charge: {budget['charged_tokens']}/{budget['token_budget']}; reported known tokens: {budget['known_tokens']}; unknown calls: {budget['unknown_calls']}.",
            'Unknown usage reservations are not provider invoices. Failures/missing and never-started slots remain in the planned denominator.',
            'Official HumanEval+ base AND extra tests define code correctness. Strict PASS also requires generation and cleanup success.']
    (campaign.root/'report.md').write_text('\n'.join(lines)+'\n')
    return summary


def grade_attempt(campaign,handle,grader,dataset):
    attempt=campaign.attempts[handle]
    if attempt['result'] is None or attempt['grade'] is not None:
        return
    code=campaign.candidate_code(handle)
    if code is None or not code.strip():
        grade={'base_pass':False,'plus_pass':False,'passed':False,'error':'missing_candidate'}
    else:
        evaluated=grader.grade(dataset,[{'task_id':attempt['task'],'source':code}],task_ids=[attempt['task']])
        grade={**evaluated['results'][0]}
        grade['passed']=bool(grade['base_pass'] and grade['plus_pass'] and grade.get('pass'))
    campaign.record_grade(handle,grade)


def oneshot(task,metered):
    started=time.monotonic();code=None
    result={'outcome':'error','generation_success':False,'cleanup_ok':True,'error_kind':None}
    try:
        response=metered('complete',messages=build_messages(task['prompt']),tools=[])
        message=response['message']
        if message.get('tool_calls'):
            raise ValueError('One-shot returned a tool request')
        code=extract_candidate(message.get('content'),task['entry_point'])
        result.update(outcome='success',generation_success=True)
    except Exception as exc:
        result.update(error_kind=getattr(exc,'kind',type(exc).__name__))
    result.update(duration_ms=round((time.monotonic()-started)*1000,3),model_calls=metered.calls,tool_calls=0)
    return result,code


def run(args,tasks,model,manager,manifest):
    config=settings(Path(args.client_env))
    token=config.get('CLIENT_TOKEN','')
    if not token:
        raise ValueError('Client credential is missing; configure an ignored client env file')
    grader=HumanEvalGrader(image=manifest['settings']['grader_image'])
    with Campaign(args.campaign,manifest) as campaign:
        if any(a['result'] is None for a in campaign.attempts.values()):
            write_summary(campaign)
            raise ValueError('Unfinished old attempt requires manual reconciliation before more paid work')
        if any(c['usage'] is None for c in campaign.calls.values()):
            write_summary(campaign)
            raise ValueError('Unsettled old RPC requires manual reconciliation before more paid work')
        try:
            # Grading finished artifacts is safe to resume. Paid generation never
            # resumes a started attempt or retries a failed/uncertain request.
            for handle in list(campaign.attempts):
                grade_attempt(campaign,handle,grader,args.dataset)
            todo=set(campaign.remaining())
            newly_finished=0
            for task_index,task_id in enumerate(manifest['task_ids']):
                ordered=manifest['modes'] if task_index%2==0 else list(reversed(manifest['modes']))
                for mode in ordered:
                    if (mode,task_id) not in todo:
                        continue
                    if source_hashes()!=manifest['settings']['source_sha256']:
                        raise ValueError('Frozen local benchmark source changed')
                    if campaign.budget()['charged_tokens']+CALL_RESERVATION>manifest['token_budget']:
                        print('STOP: insufficient conservative headroom; no further model calls.',flush=True)
                        write_summary(campaign)
                        return
                    handle=campaign.begin(mode,task_id)
                    metered=MeteredModel(campaign,handle,model)
                    task=tasks[task_id]
                    if mode=='one-shot':
                        result,code=oneshot(task,metered)
                    else:
                        with tempfile.TemporaryDirectory(prefix='humaneval-client-') as temporary:
                            workspace=Path(temporary)/'workspace';workspace.mkdir()
                            client=RemoteClient(token,args.ssh_host,args.server_repo,ssh_config=str(Path(args.ssh_config).resolve()))
                            result,code=run_agent_task(task,workspace,client,manager,metered,
                                                       campaign.root/'agent-traces'/handle)
                    campaign.finish(handle,result,code)
                    grade_attempt(campaign,handle,grader,args.dataset)
                    summary=write_summary(campaign)
                    grade=campaign.attempts[handle]['grade']
                    print(json.dumps({'task':task_id,'mode':mode,'generation_success':result['generation_success'],
                                      'plus_pass':grade['plus_pass'],'charged_tokens':summary['budget']['charged_tokens'],
                                      'model_calls':metered.calls}),flush=True)
                    newly_finished+=1
                    if args.max_new_solutions is not None and newly_finished>=args.max_new_solutions:
                        print('PAUSE: requested batch completed; remaining slots are never-started.',flush=True)
                        return
            summary=write_summary(campaign)
            print(json.dumps({'complete':summary['complete'],'modes':summary['modes'],'budget':summary['budget']}),flush=True)
        finally:
            write_summary(campaign)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    prepare=sub.add_parser('prepare');prepare.add_argument('--directory',type=Path,default=Path('.runtime/humanevalplus'))
    for action in ('plan','run'):
        p=sub.add_parser(action)
        p.add_argument('--dataset',type=Path,default=Path('.runtime/humanevalplus/HumanEvalPlus-v0.1.10.jsonl'))
        p.add_argument('--campaign',type=Path,required=True)
        p.add_argument('--seed',type=int,default=42)
        p.add_argument('--token-budget',type=int,default=1_000_000)
        p.add_argument('--model',default=MODEL)
        p.add_argument('--ssh-host',default='project-a-ubuntu')
        p.add_argument('--ssh-config',default=str(Path.home()/'.ssh/config'))
        p.add_argument('--project',default='project-a-cp1')
        p.add_argument('--server-repo',default='/home/bebra/itmo-agent-runtime-track-a')
        p.add_argument('--client-env',default=str(SOURCE_ROOT.parent/'itmo-agent-runtime-track-a/.env'))
        p.add_argument('--grader-image',default='project-a-evalplus:0.3.1')
        if action=='run':
            p.add_argument('--execute-live',action='store_true',required=True)
            p.add_argument('--max-new-solutions',type=int,help='Optional operator batch; never changes the frozen20x2 denominator')
    summary=sub.add_parser('summarize');summary.add_argument('--campaign',type=Path,required=True)
    args=parser.parse_args()
    if getattr(args,'max_new_solutions',None) is not None and args.max_new_solutions<1:
        parser.error('--max-new-solutions must be positive')
    if args.action=='prepare':
        print(json.dumps(prepare_dataset(args.directory),indent=2));return
    if args.action=='summarize':
        manifest=json.loads((args.campaign/'manifest.json').read_text())
        with Campaign(args.campaign,manifest) as campaign:
            result=write_summary(campaign)
        print(json.dumps(result,indent=2));return
    tasks=load_dataset(args.dataset,expected_sha256=JSONL_SHA256)
    model,manager,pm,ps=proxies(args)
    manifest=public_manifest(args,tasks,pm,ps,image_id(args.grader_image))
    if args.action=='plan':
        with Campaign(args.campaign,manifest) as campaign:
            print(json.dumps({'manifest':campaign.manifest,'budget':campaign.budget()},indent=2))
        return
    run(args,tasks,model,manager,manifest)


if __name__=='__main__':
    main()
