"""Sequential, fail-closed batches for the authorized full-coverage extension.

Only run --execute-live starts paid work. This supervisor never grants budget,
regenerates started slots or retries an errored controller. The native ledger
admits every RPC and the independent guard owns container cleanup.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from external_benchmarks.full_planning_campaign import FullPlanningCampaign
from external_benchmarks.campaign import unique_object

ROOT = Path(__file__).resolve().parents[1]
ORDER = ('humaneval', 'baf')
TOTAL_CAPS = {'humaneval':6_000_000, 'baf':9_000_000}
NAMES = {'humaneval':'humaneval-full-reuse-seed42', 'baf':'baf-full-reuse-seed42'}


def read_json(path):
    with Path(path).open() as stream:
        return json.load(stream, object_pairs_hook=unique_object)


def classify_batch(code, summary):
    if summary is None:
        return 'summary_missing'
    reason=summary.get('stop_reason')
    if code==2 and reason=='budget_stop':
        return 'experiment_complete' if summary.get('complete') is True else 'awaiting_budget_approval'
    if code!=0:
        return 'controller_failed'
    if reason not in (None,'requested_batch_complete'):
        return 'halted_for_review'
    if summary.get('complete') is True:
        return 'experiment_complete'
    if reason=='requested_batch_complete':
        return 'continue'
    return 'halted_for_review'


def compact(summary):
    if summary is None:return None
    fields=('complete','planned_solutions','never_started','stop_reason','budget')
    return {**{key:summary.get(key) for key in fields},'modes':{
        mode:{key:value.get(key) for key in ('planned','started','graded','passed','checker_passed','unresolved')}
        for mode,value in summary.get('modes',{}).items()}}


def child_arguments(campaign, manifest, args):
    benchmark=manifest['settings']['benchmark']
    return [sys.executable,'-B','-m','scripts.full_planning_experiment','run','--execute-live',
        '--benchmark',benchmark,'--campaign',str(campaign),
        '--reuse-campaign',str(ROOT/manifest['settings']['reuse_refs'][0]['archive_root']),
        '--token-budget',str(TOTAL_CAPS[benchmark]),'--seed','42',
        '--sandbox-image',manifest['settings']['sandbox_image'],
        '--grader-image',manifest['settings']['grader_image'],
        '--dataset',str(args.dataset),'--ssh-host',args.ssh_host,
        '--ssh-config',str(args.ssh_config),'--project',args.project,
        '--max-new-solutions',str(args.batch_size)]


def write_state(path, **values):
    value={'supervisor_pid':os.getpid(),'updated_at_utc':datetime.now(timezone.utc).isoformat(),**values}
    temporary=path.with_suffix('.tmp')
    with temporary.open('w') as stream:
        json.dump(value,stream,indent=2,allow_nan=False);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    temporary.replace(path)
    print(json.dumps(value,allow_nan=False),flush=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-live',action='store_true',required=True)
    parser.add_argument('--campaign-dir',type=Path,default=Path('results/planning-full'))
    parser.add_argument('--state-dir',type=Path,default=Path('.runtime/full-planning'))
    parser.add_argument('--dataset',type=Path,default=Path('results/planning-full/data/HumanEvalPlus-v0.1.10.jsonl'))
    parser.add_argument('--batch-size',type=int,choices=(1,2),default=2)
    parser.add_argument('--ssh-host',default='project-a-ubuntu')
    parser.add_argument('--ssh-config',type=Path,default=Path.home()/'.ssh/config')
    parser.add_argument('--project',default='project-a-cp1')
    args=parser.parse_args(argv)
    os.chdir(ROOT)
    args.campaign_dir=args.campaign_dir.resolve();args.state_dir=args.state_dir.resolve()
    args.dataset=args.dataset.resolve();args.ssh_config=args.ssh_config.resolve()
    for path in (args.campaign_dir,args.state_dir):
        if not path.is_relative_to(ROOT):parser.error('Operator state/campaign directories must remain in this checkout')
    args.state_dir.mkdir(parents=True,exist_ok=True)
    status=args.state_dir/'status.json';stop=args.state_dir/'stop-between-batches'
    with (args.state_dir/'supervisor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        manifests={}
        for benchmark in ORDER:
            campaign=args.campaign_dir/NAMES[benchmark]
            manifest=FullPlanningCampaign.validate_manifest(read_json(campaign/'manifest.json'))
            if manifest['settings']['benchmark']!=benchmark or manifest['settings']['initial_total_token_budget']!=TOTAL_CAPS[benchmark]:
                raise ValueError('Manifest differs from the approved benchmark allocation')
            manifests[benchmark]=manifest
        completed=[]
        for benchmark in ORDER:
            campaign=args.campaign_dir/NAMES[benchmark];manifest=manifests[benchmark]
            while True:
                path=campaign/'summary.json';previous=read_json(path) if path.exists() else None
                if previous and (previous.get('manifest_fingerprint') != manifest['manifest_fingerprint']
                                 or previous.get('phase') != manifest['phase']):
                    write_state(status,status='summary_identity_mismatch',benchmark=benchmark,completed=completed)
                    return 1
                if previous and previous.get('complete'):
                    if previous.get('stop_reason') not in (None,'requested_batch_complete','budget_stop'):
                        write_state(status,status='halted_for_review',benchmark=benchmark,
                                    completed=completed,summary=compact(previous))
                        return 1
                    completed.append({'benchmark':benchmark,**compact(previous)})
                    break
                if stop.exists():
                    write_state(status,status='stopped_between_batches',benchmark=benchmark,
                                completed=completed,summary=compact(previous));return 0
                log=args.state_dir/(benchmark+'-'+str(time.time_ns())+'.log')
                with log.open('x') as output:
                    child=subprocess.Popen(child_arguments(campaign,manifest,args),cwd=ROOT,
                        stdout=output,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
                    write_state(status,status='running',benchmark=benchmark,child_pid=child.pid,
                                log=str(log),completed=completed,previous_summary=compact(previous))
                    code=child.wait()
                current=read_json(path) if path.exists() else None
                outcome=classify_batch(code,current)
                if outcome=='continue':continue
                if outcome=='experiment_complete':
                    completed.append({'benchmark':benchmark,**compact(current)});break
                write_state(status,status=outcome,benchmark=benchmark,child_exit=code,
                            log=str(log),completed=completed,summary=compact(current),
                            next_action=('Request explicit numeric user approval before grant-budget; no automatic grant or retry'
                                         if outcome=='awaiting_budget_approval' else 'Inspect evidence before further paid admissions'))
                return 2 if outcome=='awaiting_budget_approval' else 1
        write_state(status,status='all_full_extensions_finished',completed=completed)
        return 0


if __name__=='__main__':raise SystemExit(main())
