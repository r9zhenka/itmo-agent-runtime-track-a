"""Preregistered local-Harness planning A/B: BAF72 + HumanEval+40, <=5M allocated.

plan probes public metadata only. Generation requires run --execute-live; each RPC
is durably admitted before reaching the existing SSH model proxy. No live VM
services or keys are modified. summarize/audit replay data without Docker or APIs.
"""
import argparse
from contextlib import contextmanager
import datetime
import hashlib
import json
import math
import os
import platform
import re
import shutil
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
import uuid

from baf.cases import cases, prompt
from external_benchmarks.agent_adapter import CALL_RESERVATION, MAX_REQUEST_BYTES, MeteredModel
from external_benchmarks.campaign import BudgetExceeded, canonical, fingerprint, unique_object
from external_benchmarks.generation import SSHModelProxy
from external_benchmarks.humaneval_data import (JSONL_SHA256, DATASET_VERSION, EVALPLUS_VERSION,
                                               load_dataset, pilot_task_ids)
from external_benchmarks.humaneval_grader import HumanEvalGrader
from external_benchmarks.planning_adapter import generate_task, grade_task
from external_benchmarks.planning_campaign import PlanningCampaign, validate_manifest
from runtime.sandbox_manager import SandboxManager
from runtime.common import Fault

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'deepseek-ai/DeepSeek-V4.1-Flash-1017'
MODES = ['plan-execute', 'plan-execute-v2']
BAF_TASKS = ['B4.2','B6.1','B6.2','B6.3','B7.2','B7.3','B8.2','B9.2','C1','C2','C3','C4']
CAPS = {'baf':3_000_000, 'humaneval':2_000_000}
SANDBOX_IMAGE = 'sha256:d7af2264d1cc9164ac85410de249b93347b1d76aee412d28080ce9f8c7469f2f'
GRADER_IMAGE = 'sha256:a44cd1cb9670553ae79d70ffcb4e8f98043646a5cd4a99165c48bc74cd0944b4'
GUARD_PROFILE = 'experiment-label-deadline-parent-pipe-v1'


def source_hashes():
    selected = []
    for directory in ('runtime','client','baf','external_benchmarks','scripts'):
        base = ROOT/directory
        if base.is_symlink():
            raise ValueError('Source package cannot be a symlink')
        selected.extend(base.rglob('*.py'))
    selected.extend((ROOT/'contracts').glob('*.json'))
    selected.extend(ROOT.glob('*Dockerfile'))
    selected.extend(ROOT.glob('*compose*.yml'))
    selected.extend(ROOT.glob('*compose*.yaml'))
    result = {}
    for path in sorted(set(selected)):
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError('Source snapshot cannot follow symlinks outside the repository')
        if any(parent.is_symlink() for parent in path.parents if parent != ROOT and parent.is_relative_to(ROOT)):
            raise ValueError('Source snapshot parent cannot be a symlink')
        if path.is_file():
            result[path.relative_to(ROOT).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def image_id(reference):
    result = subprocess.run(['docker','image','inspect',reference,'--format','{{.Id}}'],
                            check=True,capture_output=True,text=True,timeout=15)
    return result.stdout.strip()


def model_proxy(args):
    proxy = SSHModelProxy(args.ssh_host,str(Path(args.ssh_config).resolve()),args.project,
                          expected_model=args.model,expected_max_tokens=4096,expected_base_max_tokens=2048)
    observed = proxy.probe()
    proxy.expected_image = observed['image_id']
    proxy.expected_extra_sha256 = observed['server_extra_sha256']
    return proxy, observed


def task_data(benchmark, dataset, seed=42):
    if benchmark == 'baf':
        available = {task['id']:task for task in cases()}
        return {identifier:available[identifier] for identifier in BAF_TASKS}
    tasks = load_dataset(dataset,expected_sha256=JSONL_SHA256)
    return {identifier:{key:tasks[identifier][key] for key in ('task_id','prompt','entry_point')}
            for identifier in pilot_task_ids(tasks,count=20,seed=seed)}


def shuffled_tasks(benchmark, identifiers, seed):
    return sorted(identifiers,key=lambda identifier:(hashlib.sha256(
        f'planning-ab-v1:{seed}:{benchmark}:{identifier}'.encode()).hexdigest(),identifier))


def fixture_metadata(benchmark, tasks):
    result = {}
    for identifier, task in tasks.items():
        public_prompt = prompt(task) if benchmark == 'baf' else task['prompt']
        row = {'prompt_sha256':hashlib.sha256(public_prompt.encode()).hexdigest()}
        if benchmark == 'baf':
            row['files'] = {name:hashlib.sha256(value if isinstance(value,bytes) else value.encode()).hexdigest()
                            for name,value in sorted(task['fixture'].items())}
        result[identifier] = row
    return result


def sandbox_profile(image):
    manager = SandboxManager(object(),ROOT,ROOT,image=image,uid=os.getuid(),gid=os.getgid())
    session = {'source':'/manifest-only','path':Path('/manifest-only'),'mode':'rw',
               'remote_workspace':'manifest-only','uid':os.getuid(),'gid':os.getgid(),'owner':None}
    config = manager.config(session,'manifest','manifest','ReadFile',{'path':'spec.md'})
    host = {key:value for key,value in config['HostConfig'].items() if key != 'Mounts'}
    return {'user':config['User'],'environment':config['Env'],'host_config':host,
            'max_steps':16,'run_timeout_s':600,'tool_timeout_s':30}


def grader_profile(image):
    grader = HumanEvalGrader(image=image,engine=object())
    config = grader.config(image,Path('/manifest-dataset'),Path('/manifest-input'),'manifest-only')
    return {'user':config['User'],'environment':config['Env'],
            'host_config':{key:value for key,value in config['HostConfig'].items() if key != 'Mounts'},
            'wall_timeout_s':grader.wall_timeout}


def public_manifest(args, tasks, observed_model, sandbox_image, grader_image):
    if (args.benchmark not in CAPS or type(args.token_budget) is not int
            or not 1 <= args.token_budget <= CAPS[args.benchmark] or args.seed != 42 or args.model != MODEL):
        raise ValueError('Manifest differs from the two authorized fixed experiment allocations')
    expected = set(BAF_TASKS) if args.benchmark == 'baf' else set(pilot_task_ids(
        {f'HumanEval/{i}':None for i in range(164)},count=20,seed=42))
    if set(tasks) != expected:
        raise ValueError('Manifest task cohort differs from the preregistered sample')
    if any(type(image) is not str or re.fullmatch(r'sha256:[0-9a-f]{64}',image) is None
           for image in (sandbox_image,grader_image)):
        raise ValueError('Sandbox/checker images must resolve to immutable SHA-256 image IDs')
    hashes = source_hashes()
    fixtures = fixture_metadata(args.benchmark,tasks)
    repeats = 3 if args.benchmark == 'baf' else 1
    bases = shuffled_tasks(args.benchmark,tasks,args.seed)
    checker_sources = {name:sha for name,sha in hashes.items() if name.startswith('baf/')
                       or name in ('external_benchmarks/humaneval_grader.py','external_benchmarks/humaneval_data.py',
                                   'runtime/code_worker.py')}
    settings = {'benchmark':args.benchmark,'repeats':repeats,'base_task_order':bases,
                'order_method':'sha256 planning-ab-v1:{seed}:{benchmark}:{baseID}; numeric repeats; alternate first policy by expanded task@repeat index',
                'comparison_scope':('targeted 12-task hypothesis sample; not full39 or new three-policy comparison' if args.benchmark == 'baf'
                                    else 'same preregistered SHA-ranked20 seed42; not full164 or leaderboard rank'),
                'source_sha256':hashes,'source_fingerprint':fingerprint(hashes),
                'fixtures':fixtures,'fixture_fingerprint':fingerprint(fixtures),
                'checker_source_sha256':checker_sources,'checker_fingerprint':fingerprint(checker_sources),
                'model_proxy':observed_model,'generation':{'temperature':0,'max_tokens':4096},
                'sandbox_image':sandbox_image,'grader_image':grader_image,
                'sandbox_profile':sandbox_profile(sandbox_image),'grader_profile':grader_profile(grader_image),
                'controller_python':platform.python_version(),'controller_system':platform.system(),
                'controller_kernel':platform.release(),'controller_architecture':platform.machine(),
                'parallel':1,'agent_max_steps':16,'agent_run_timeout_s':600,
                'guard_profile':GUARD_PROFILE,'max_request_bytes':MAX_REQUEST_BYTES,
                'call_reservation':CALL_RESERVATION,
                'reservation_assumption':'conservative request serialization/framing/output reservation; admission cap, not authoritative billing attestation',
                'allocated_experiment_cap':CAPS[args.benchmark],'two_experiment_allocation':5_000_000,
                'stop_policy':'budget denial, cleanup failure, source drift or unsent guard/service preflight failure halt further generation; no automatic retries',
                'dataset_version':DATASET_VERSION if args.benchmark == 'humaneval' else 'source-pinned-baf',
                'evalplus_version':EVALPLUS_VERSION if args.benchmark == 'humaneval' else None}
    return validate_manifest({'campaign_id':args.campaign.name,'phase':'planning-ab-v1',
        'task_ids':[f'{base}@{repeat}' for base in bases for repeat in range(1,repeats+1)],
        'modes':MODES,'seed':args.seed,'model':args.model,
        'dataset_sha256':JSONL_SHA256 if args.benchmark == 'humaneval' else fingerprint(fixtures),
        'settings':settings,'token_budget':args.token_budget})


def verify_snapshot(manifest):
    settings = manifest['settings']
    if source_hashes() != settings['source_sha256']:
        raise ValueError('Frozen experiment source changed; no generation or grading admitted')
    if (settings['controller_python'] != platform.python_version()
            or settings['controller_system'] != platform.system()
            or settings['controller_kernel'] != platform.release()
            or settings['controller_architecture'] != platform.machine()):
        raise ValueError('Frozen controller environment changed')


def schedule(manifest):
    if manifest.get('phase') == 'planning-recovery-ab-v1':
        from external_benchmarks.recovery_planning_campaign import recovery_schedule
        return recovery_schedule(manifest)
    settings = manifest['settings']
    result = []
    for index,base in enumerate(settings['base_task_order']):
        for repeat in range(1,settings['repeats']+1):
            pair_index = index*settings['repeats']+repeat-1
            modes = manifest['modes'] if pair_index % 2 == 0 else list(reversed(manifest['modes']))
            result.extend((mode,f'{base}@{repeat}') for mode in modes)
    if len(result) != 2*len(manifest['task_ids']) or {key for _,key in result} != set(manifest['task_ids']):
        raise ValueError('Frozen schedule differs from declared task@repeat cohort')
    return result


def _checker_pass(row):
    grade = row['grade']
    return bool(grade is not None and row.get('candidate') is not None and grade.get('passed') is True
                and grade.get('pass',True) is True and not grade.get('error'))


def statistics_for(rows, campaign, planned):
    graded = [row for row in rows if row['grade'] is not None]
    finished = [row for row in rows if row['result'] is not None]
    strict = sum(_checker_pass(row) and row['result'].get('generation_success') is True
                 and row['result'].get('cleanup_ok') is True and row['result'].get('outcome','success')=='success' for row in graded)
    failures = sum(row['grade'] is None and (row['result'].get('generation_success') is False
                   or row['result'].get('cleanup_ok') is False
                   or row['result'].get('outcome') in ('error','failed','cancelled','budget_exhausted')) for row in finished)
    known = held = unknown = calls = charged = 0
    for row in rows:
        for ticket in row['calls']:
            call = campaign.calls[ticket];usage = call['usage'];calls += 1
            reported = usage['total_tokens'] if usage else 0;known += reported
            if usage is None or not usage['complete']:
                amount=max(call['reserve_tokens'],reported);held += amount;charged += amount;unknown += 1
            else:charged += reported
    durations = [row['result']['duration_ms'] for row in finished
                 if type(row['result'].get('duration_ms')) in (int,float)
                 and math.isfinite(row['result']['duration_ms']) and row['result']['duration_ms'] >= 0]
    ordered = sorted(durations)
    unresolved = planned-len(graded)-failures
    return {'planned':planned,'started':len(rows),'finished':len(finished),'graded':len(graded),
            'checker_passed':sum(_checker_pass(row) for row in graded),'passed':strict,'unresolved':unresolved,
            'pass_fraction_planned_lower':strict/planned,'pass_fraction_planned_upper':(strict+unresolved)/planned,
            'reported_tokens':known,'charged_tokens':charged,'held_tokens':held,'unknown_calls':unknown,'model_calls':calls,
            'duration_N':len(durations),'median_duration_ms':statistics.median(durations) if durations else None,
            'p95_duration_ms':ordered[max(0,math.ceil(.95*len(ordered))-1)] if ordered else None}


def _atomic_json(path, value):
    path = Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    data = json.dumps(value,indent=2,allow_nan=False)+'\n'
    temporary = path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('x') as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)


def write_summary(campaign, *, stop_reason=None):
    summary = campaign.summary()
    settings = campaign.manifest['settings'];rows = list(campaign.attempts.values())
    summary['scope'] = settings['comparison_scope']
    summary['stop_reason'] = stop_reason
    summary['performance'] = {mode:statistics_for([row for row in rows if row['mode']==mode],campaign,len(campaign.manifest['task_ids']))
                              for mode in campaign.manifest['modes']}
    matrix=[]
    for key in campaign.manifest['task_ids']:
        base,repeat=key.rsplit('@',1)
        matrix.append({'key':key,'task':base,'repeat':int(repeat),
                       'modes':{mode:statistics_for([row for row in rows if row['task']==key and row['mode']==mode],campaign,1)
                                for mode in campaign.manifest['modes']}})
    summary['matrix']=matrix
    if campaign.manifest.get('phase') == 'planning-recovery-ab-v1':
        # A recovery tail can begin inside a base's repeats. Preserve each exact
        # task@repeat denominator instead of manufacturing missing earlier slots.
        keys = campaign.manifest['task_ids']
        summary['tasks'] = {base: {mode: statistics_for(
            [row for row in rows if row['task'].rsplit('@', 1)[0] == base and row['mode'] == mode],
            campaign, sum(key.rsplit('@', 1)[0] == base for key in keys))
            for mode in campaign.manifest['modes']} for base in settings['base_task_order']}
        summary['repeats'] = {str(repeat): {mode: statistics_for(
            [row for row in rows if row['task'].endswith('@' + str(repeat)) and row['mode'] == mode],
            campaign, sum(key.endswith('@' + str(repeat)) for key in keys))
            for mode in campaign.manifest['modes']} for repeat in range(1, settings['repeats'] + 1)}
    else:
        summary['tasks']={base:{mode:statistics_for([row for row in rows if row['task'].rsplit('@',1)[0]==base and row['mode']==mode],
                                                   campaign,settings['repeats']) for mode in campaign.manifest['modes']}
                          for base in settings['base_task_order']}
        summary['repeats']={str(repeat):{mode:statistics_for([row for row in rows if row['task'].endswith('@'+str(repeat)) and row['mode']==mode],
                                                          campaign,len(settings['base_task_order'])) for mode in campaign.manifest['modes']}
                            for repeat in range(1,settings['repeats']+1)}
    exported=[]
    for handle,row in campaign.attempts.items():
        base,repeat=row['task'].rsplit('@',1)
        exported.append({'manifest_fingerprint':campaign.manifest['manifest_fingerprint'],'model':campaign.manifest['model'],
                         'handle':handle,'mode':row['mode'],'key':row['task'],'task':base,'repeat':int(repeat),
                         'result':row['result'],'candidate':row.get('candidate'),'grade':row['grade']})
    summary['attempts']=exported
    _atomic_json(campaign.root/'summary.json',summary)
    lines=['# Structured planning A/B','',summary['scope'],'',
           '|Policy|Strict PASS / planned|Checker PASS|Started|Reported tokens|Held|Unknown calls|Median / p95, s|',
           '|---|---:|---:|---:|---:|---:|---:|---|']
    for mode,stats in summary['performance'].items():
        median,p95=stats['median_duration_ms'],stats['p95_duration_ms']
        times='-' if median is None else f'{median/1000:.3f} / {p95/1000:.3f}'
        lines.append(f"|{mode}|{stats['passed']}/{stats['planned']}|{stats['checker_passed']}|{stats['started']}|{stats['reported_tokens']}|{stats['held_tokens']}|{stats['unknown_calls']}|{times} (N={stats['duration_N']})|")
    lines+=['','|Task@repeat|plan-execute|plan-execute-v2|','|---|---:|---:|']
    for row in matrix:
        cells=[]
        for mode in campaign.manifest['modes']:
            stats=row['modes'][mode]
            cells.append(str(stats['passed'])+'/1' if stats['graded'] else 'unresolved /1')
        lines.append('|'+row['key']+'|'+'|'.join(cells)+'|')
    budget=summary['budget']
    lines+=['',f"Complete: {summary['complete']}. Admission charge {budget['charged_tokens']}/{budget['token_budget']}; known {budget['known_tokens']}; held {budget['held_tokens']}; unknown calls {budget['unknown_calls']}.",
            'Reported tokens are known usage, not full cost when usage is missing. Reservations are not invoices.',
            'All preregistered slots remain in denominators. Runtime/checker failures are retained; no causal superiority or full-dataset claim.']
    if stop_reason:lines+=['','Controller stop: '+stop_reason]
    temporary=campaign.root/('.report-'+uuid.uuid4().hex+'.tmp')
    temporary.write_text('\n'.join(lines)+'\n');temporary.replace(campaign.root/'report.md')
    target=campaign.root/'attempts.jsonl';temporary=target.with_name('.attempts-'+uuid.uuid4().hex+'.tmp')
    temporary.write_text(''.join(json.dumps(row,sort_keys=True,allow_nan=False)+'\n' for row in exported));temporary.replace(target)
    return summary


def artifact_path(campaign, value):
    path = Path(value)
    resolved = path.resolve() if path.is_absolute() else (campaign.root/path).resolve()
    if not resolved.is_relative_to(campaign.root.resolve()):
        raise ValueError('Attempt evidence path escapes campaign root')
    return resolved


def grade_attempt(campaign, handle, tasks, engine, dataset):
    row=campaign.attempts[handle]
    if row['result'] is None or row['grade'] is not None:return
    artifact=campaign.candidate_code(handle)
    if artifact is None:
        grade={'pass':False,'passed':False,'base_pass':False,'plus_pass':False,'error':'missing_artifact'}
    else:
        key=row['task'];base=key.rsplit('@',1)[0];settings=campaign.manifest['settings']
        path=row['result'].get('events_path')
        if not path:raise ValueError('Persisted attempt lacks its event evidence path')
        grade=grade_task(benchmark=settings['benchmark'],task=tasks[base],artifact_json=artifact,
                         events_path=artifact_path(campaign,path),engine=engine,
                         sandbox_image=settings['sandbox_image'],grader_image=settings['grader_image'],dataset=dataset)
    campaign.record_grade(handle,grade)


class BatchModel(MeteredModel):
    def __init__(self,campaign,handle,proxy):
        super().__init__(campaign,handle,proxy)
        self.budget_denied=False;self.preflight_failed=False

    def __call__(self,op,**args):
        if self.budget_denied:
            raise Fault('budget','This solution already encountered a budget denial; no further RPC admitted',
                        429,details={'request_maybe_sent':False})
        try:return super().__call__(op,**args)
        except BudgetExceeded:
            self.budget_denied=True
            raise Fault('budget','Experiment model-call admission quota exhausted',429,
                        details={'request_maybe_sent':False}) from None
        except Exception as exc:
            if getattr(exc,'kind',None)=='budget':self.budget_denied=True
            details=getattr(exc,'details',None)
            if isinstance(details,dict) and details.get('request_maybe_sent') is False:
                self.preflight_failed=True
            raise


@contextmanager
def guarded_resources(campaign,manifest):
    from external_benchmarks.experiment_guard import ExperimentGuard
    scratch=[];confirmed=False;records=[]
    try:
        with ExperimentGuard(campaign.root,manifest,allowed_images=[manifest['settings']['sandbox_image'],manifest['settings']['grader_image']]) as guard:
            yield guard,scratch
        confirmed=True
    finally:
        for directory in scratch:
            removed=False
            if confirmed:
                try:shutil.rmtree(directory);removed=True
                except OSError:pass
            records.append({'path':str(directory),'removed':removed})
        _atomic_json(campaign.root/'scratch-cleanup'/(uuid.uuid4().hex+'.json'),
                     {'guard_context_completed':confirmed,'workspaces':records,
                      'policy':'never remove scratch before a successfully closed independent guard'})
        if confirmed and any(not row['removed'] for row in records):
            raise ValueError('Experiment scratch cleanup failed; inspect retained receipt')


def run(args,tasks,proxy,manifest,*,campaign_type=PlanningCampaign):
    reason=None
    with campaign_type(args.campaign,manifest) as campaign:
        try:
            campaign.assert_safe_to_continue()
            verify_snapshot(manifest)
            with guarded_resources(campaign,manifest) as (guard,scratch):
                for handle in list(campaign.attempts):grade_attempt(campaign,handle,tasks,guard.engine,args.dataset)
                todo=set(campaign.remaining());new=0
                for mode,key in schedule(manifest):
                    if (mode,key) not in todo:continue
                    verify_snapshot(manifest)
                    budget=campaign.budget()
                    if budget['charged_tokens']+CALL_RESERVATION>budget['token_budget']:
                        reason='budget_stop';return write_summary(campaign,stop_reason=reason)
                    handle=campaign.begin(mode,key)
                    metered=BatchModel(campaign,handle,guard.wrap_model(proxy))
                    instance='planning-'+uuid.uuid4().hex
                    base,repeat=key.rsplit('@',1)
                    artifacts=campaign.root/'runs'/handle
                    started=time.monotonic()
                    try:
                        temporary=Path(tempfile.mkdtemp(prefix='planning-ab-'));scratch.append(temporary)
                        result,artifact=generate_task(benchmark=manifest['settings']['benchmark'],task=tasks[base],policy=mode,
                            workspace=temporary/'workspace',artifact_dir=artifacts,model=metered,engine=guard.engine,
                            sandbox_image=manifest['settings']['sandbox_image'],max_steps=16,run_timeout=600,instance=instance)
                    except Exception as exc:
                        # Preserve a safely settled failed admission; an unsettled RPC
                        # remains an orphan requiring explicit reconciliation.
                        reason='generation_adapter_failed'
                        if all(campaign.calls[t]['usage'] is not None for t in campaign.attempts[handle]['calls']):
                            result={'generation_success':False,'cleanup_ok':False,'outcome':'error',
                                    'error_kind':getattr(exc,'kind',type(exc).__name__),'duration_ms':(time.monotonic()-started)*1000}
                            campaign.finish(handle,result,None)
                            grade_attempt(campaign,handle,tasks,guard.engine,args.dataset)
                        raise ValueError('Generation adapter failed; inspect retained attempt, never retry it') from None
                    for name in ('events_path','plan_path'):
                        if result.get(name):result[name]=artifact_path(campaign,result[name]).relative_to(campaign.root.resolve()).as_posix()
                    result['admitted_model_calls']=metered.calls
                    if metered.budget_denied:
                        result.update(generation_success=False,outcome='error',error_kind='budget')
                    drift=source_hashes()!=manifest['settings']['source_sha256']
                    if drift:result.update(generation_success=False,outcome='error',error_kind='source_drift')
                    campaign.finish(handle,result,artifact)  # Hash/fsync bundle BEFORE any checker call.
                    if drift:
                        reason='source_drift';raise ValueError('Source changed during generation; candidate retained without grading')
                    grade_attempt(campaign,handle,tasks,guard.engine,args.dataset)
                    new+=1
                    summary=write_summary(campaign)
                    print(json.dumps({'key':key,'policy':mode,'generation_success':result['generation_success'],
                                      'checker_passed':campaign.attempts[handle]['grade']['passed'],
                                      'charged_tokens':summary['budget']['charged_tokens']}),flush=True)
                    if metered.budget_denied:reason='budget_stop';return write_summary(campaign,stop_reason=reason)
                    if result.get('cleanup_ok') is not True:reason='cleanup_failed';return write_summary(campaign,stop_reason=reason)
                    if metered.preflight_failed:reason='service_preflight_failed';return write_summary(campaign,stop_reason=reason)
                    if args.max_new_solutions is not None and new>=args.max_new_solutions:
                        reason='requested_batch_complete';return write_summary(campaign,stop_reason=reason)
                return write_summary(campaign)
        except BaseException:
            if reason in (None,'requested_batch_complete','budget_stop','cleanup_failed','service_preflight_failed'):
                reason='guard_or_controller_failure'
            raise
        finally:
            write_summary(campaign,stop_reason=reason)


def load_manifest(path):
    return validate_manifest(json.loads((Path(path)/'manifest.json').read_text(),object_pairs_hook=unique_object))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    for action in ('plan','run'):
        command=sub.add_parser(action)
        command.add_argument('--benchmark',choices=('baf','humaneval'),required=True)
        command.add_argument('--campaign',type=Path,required=True)
        command.add_argument('--dataset',type=Path,default=Path('.runtime/humanevalplus/HumanEvalPlus-v0.1.10.jsonl'))
        command.add_argument('--seed',type=int,default=42)
        command.add_argument('--token-budget',type=int)
        command.add_argument('--model',default=MODEL)
        command.add_argument('--ssh-host',default='project-a-ubuntu')
        command.add_argument('--ssh-config',default=str(Path.home()/'.ssh/config'))
        command.add_argument('--project',default='project-a-cp1')
        command.add_argument('--sandbox-image',default='project-a-sandbox:planning-v2-test')
        command.add_argument('--grader-image',default='project-a-evalplus:0.3.1')
        if action=='run':
            command.add_argument('--execute-live',action='store_true',required=True)
            command.add_argument('--max-new-solutions',type=int)
    for action in ('summarize','audit'):
        command=sub.add_parser(action);command.add_argument('--campaign',type=Path,required=True)
        if action=='audit':command.add_argument('--require-complete',action='store_true')
    args=parser.parse_args();args.campaign=args.campaign.resolve()
    if args.action in ('summarize','audit'):
        manifest=load_manifest(args.campaign)
        with PlanningCampaign(args.campaign,manifest) as campaign:
            result=write_summary(campaign)
            if args.action=='audit':
                result['audit_kind']='durable-ledger-replay; not an independent external audit'
                if args.require_complete and not result['complete']:raise ValueError('Preregistered experiment remains incomplete')
        print(json.dumps(result,indent=2));return
    if args.seed!=42 or args.model!=MODEL:parser.error('This preregistration fixes seed42 and the exact DeepSeek model ID')
    if args.token_budget is None:args.token_budget=CAPS[args.benchmark]
    if not 1<=args.token_budget<=CAPS[args.benchmark]:parser.error('Experiment cap exceeds its fixed allocation (BAF3M, HumanEval2M)')
    if getattr(args,'max_new_solutions',None) is not None and args.max_new_solutions<1:parser.error('Batch size must be positive')
    tasks=task_data(args.benchmark,args.dataset,args.seed)
    proxy,observed=model_proxy(args)
    sandbox=image_id(args.sandbox_image);grader=image_id(args.grader_image)
    manifest=public_manifest(args,tasks,observed,sandbox,grader)
    if args.action=='plan':
        with PlanningCampaign(args.campaign,manifest) as campaign:
            print(json.dumps({'manifest':campaign.manifest,'planned_schedule':schedule(manifest),'budget':campaign.budget()},indent=2))
        return
    result=run(args,tasks,proxy,manifest)
    if result.get('stop_reason') in ('budget_stop','cleanup_failed','service_preflight_failed'):
        raise SystemExit(2)


if __name__=='__main__':main()
