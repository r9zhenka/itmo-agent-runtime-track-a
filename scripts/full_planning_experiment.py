"""Versioned full-coverage planning A/B, reusing immutable completed pilot bases.

The old campaigns stay separate. New native ledgers contain only never-started
remaining keys. Native initial budgets subtract old admission charges, including
held unknown usage. plan probes metadata only; run requires --execute-live.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat

from baf.cases import cases
from external_benchmarks.agent_adapter import CALL_RESERVATION, MAX_REQUEST_BYTES
from external_benchmarks.campaign import CampaignError, fingerprint, unique_object
from external_benchmarks.humaneval_data import JSONL_SHA256, DATASET_VERSION, EVALPLUS_VERSION, load_dataset
from external_benchmarks.full_planning_campaign import FullPlanningCampaign, validate_manifest
from scripts import planning_experiment as pilot

ROOT = Path(__file__).resolve().parents[1]
PHASE = 'planning-full-ab-v1'
MODEL = pilot.MODEL
MODES = list(pilot.MODES)
INITIAL_TOTAL_CAPS = {'humaneval':6_000_000, 'baf':9_000_000}
FULL_ALLOCATION = 15_000_000
BAF_IDS = frozenset([f'B{group}.{variant}' for group in range(1,9) for variant in range(1,5)]
                    + [f'B9.{variant}' for variant in range(1,4)] + [f'C{i}' for i in range(1,5)])
HE_IDS = frozenset(f'HumanEval/{i}' for i in range(164))


def task_data(benchmark, dataset):
    if benchmark == 'baf':
        tasks={task['id']:task for task in cases()}
        expected=BAF_IDS
    else:
        loaded=load_dataset(dataset,expected_sha256=JSONL_SHA256)
        tasks={identifier:{key:task[key] for key in ('task_id','prompt','entry_point')}
               for identifier,task in loaded.items()}
        expected=HE_IDS
    if set(tasks)!=expected:
        raise ValueError('Full benchmark membership differs from the frozen catalog')
    return tasks


def shuffled_tasks(benchmark, identifiers, seed=42):
    return sorted(identifiers,key=lambda identifier:(hashlib.sha256(
        f'{PHASE}:{seed}:{benchmark}:{identifier}'.encode()).hexdigest(),identifier))


def reuse_binding(args, settings, full_task_ids):
    from external_benchmarks.planning_reuse import build_reuse
    return build_reuse(args.benchmark,args.reuse_campaign,settings,full_task_ids)


def public_manifest(args,tasks,observed_model,sandbox_image,grader_image):
    if (args.benchmark not in INITIAL_TOTAL_CAPS or args.seed!=42 or args.model!=MODEL
            or type(args.token_budget) is not int or args.token_budget!=INITIAL_TOTAL_CAPS[args.benchmark]):
        raise ValueError('Freeze the exact authorized initial full allocation (HE6M, BAF9M)')
    if set(tasks)!=(BAF_IDS if args.benchmark=='baf' else HE_IDS):
        raise ValueError('Freeze every full benchmark task before excluding reused bases')
    if any(type(image) is not str or re.fullmatch(r'sha256:[0-9a-f]{64}',image) is None
           for image in (sandbox_image,grader_image)):
        raise ValueError('Sandbox/checker images must resolve to immutable SHA-256 image IDs')
    hashes=pilot.source_hashes();fixtures=pilot.fixture_metadata(args.benchmark,tasks)
    repeats=3 if args.benchmark=='baf' else 1
    full_bases=shuffled_tasks(args.benchmark,tasks,args.seed)
    full_keys=[f'{base}@{repeat}' for base in full_bases for repeat in range(1,repeats+1)]
    checker_sources={name:sha for name,sha in hashes.items() if name.startswith('baf/')
                     or name in ('external_benchmarks/humaneval_grader.py','external_benchmarks/humaneval_data.py',
                                 'runtime/code_worker.py')}
    settings={'benchmark':args.benchmark,'repeats':repeats,
        'full_task_ids':full_keys,'initial_total_token_budget':INITIAL_TOTAL_CAPS[args.benchmark],
        'order_method':f'sha256 {PHASE}:{{seed}}:{{benchmark}}:{{baseID}}; numeric repeats; remaining bases preserve full SHA order; alternate first policy by remaining expanded task@repeat index; reused phase retains its original order',
        'comparison_scope':('remaining 27 BAF bases x3 x2 plus separate immutable pilot12 x3 x2; full39 coverage is an explicitly mixed-phase union' if args.benchmark=='baf'
                            else 'remaining144 HumanEval+ bases x1 x2 plus separate immutable pilot20 x1 x2; full164 coverage is an explicitly mixed-phase union, not leaderboard rank'),
        'source_sha256':hashes,'source_fingerprint':fingerprint(hashes),
        'fixtures':fixtures,'fixture_fingerprint':fingerprint(fixtures),
        'checker_source_sha256':checker_sources,'checker_fingerprint':fingerprint(checker_sources),
        'model_proxy':observed_model,'generation':{'temperature':0,'max_tokens':4096},
        'sandbox_image':sandbox_image,'grader_image':grader_image,
        'sandbox_profile':pilot.sandbox_profile(sandbox_image),'grader_profile':pilot.grader_profile(grader_image),
        'controller_python':platform.python_version(),'controller_system':platform.system(),
        'controller_kernel':platform.release(),'controller_architecture':platform.machine(),
        'parallel':1,'agent_max_steps':16,'agent_run_timeout_s':600,
        'guard_profile':pilot.GUARD_PROFILE,'max_request_bytes':MAX_REQUEST_BYTES,'call_reservation':CALL_RESERVATION,
        'reservation_assumption':'conservative request serialization/framing/output reservation; admission cap, not authoritative billing attestation',
        'allocated_experiment_cap':INITIAL_TOTAL_CAPS[args.benchmark],'two_experiment_allocation':FULL_ALLOCATION,
        'stop_policy':'budget denial, cleanup failure, source drift or unsent guard/service preflight failure halt further generation; no automatic retries or grants',
        'dataset_version':DATASET_VERSION if args.benchmark=='humaneval' else 'source-pinned-baf',
        'evalplus_version':EVALPLUS_VERSION if args.benchmark=='humaneval' else None}
    binding=reuse_binding(args,settings,full_keys)
    if type(binding) is not dict or set(binding)!={'reuse_task_ids','reused_charge_tokens','reuse_refs'}:
        raise ValueError('Reuse verifier returned an invalid binding')
    settings.update(binding)
    reused=set(binding['reuse_task_ids']);remaining=[key for key in full_keys if key not in reused]
    settings['base_task_order']=[base for base in full_bases if f'{base}@1' not in reused]
    native_cap=INITIAL_TOTAL_CAPS[args.benchmark]-binding['reused_charge_tokens']
    return validate_manifest({'campaign_id':args.campaign.name,'phase':PHASE,'task_ids':remaining,
        'modes':MODES,'seed':args.seed,'model':args.model,
        'dataset_sha256':JSONL_SHA256 if args.benchmark=='humaneval' else fingerprint(fixtures),
        'settings':settings,'token_budget':native_cap})


def load_manifest(path):
    return validate_manifest(json.loads((Path(path)/'manifest.json').read_text(),object_pairs_hook=unique_object))


def run(args,tasks,proxy,manifest):
    from external_benchmarks.planning_reuse import verify_reuse
    if (args.campaign/'manifest.json').exists() and load_manifest(args.campaign)!=manifest:
        raise CampaignError('Existing campaign differs from the reconstructed full manifest')
    verify_reuse(manifest)
    return pilot.run(args,tasks,proxy,manifest,campaign_type=FullPlanningCampaign)


def grant_budget(args):
    manifest=load_manifest(args.campaign)
    if not args.approved:
        raise CampaignError('A budget request is not user approval; explicit approval is required')
    reused=manifest['settings']['reused_charge_tokens']
    native_cap=(args.new_native_cap if args.new_native_cap is not None else args.new_total_cap-reused)
    total_cap=native_cap+reused
    path=args.approval_file.absolute()
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 1<=info.st_size<=65536:
            raise CampaignError('Approval must be a bounded regular public JSON file')
        with os.fdopen(fd,'rb',closefd=False) as stream:raw=stream.read(65537)
    finally:os.close(fd)
    approval=json.loads(raw,object_pairs_hook=unique_object)
    if (type(approval) is not dict or approval.get('approved') is not True
            or approval.get('campaign_id')!=manifest['campaign_id']
            or approval.get('manifest_fingerprint')!=manifest['manifest_fingerprint']
            or type(approval.get('new_cap')) is not int or approval['new_cap']!=native_cap
            or type(approval.get('new_total_token_budget')) is not int
            or approval['new_total_token_budget']!=total_cap
            or type(approval.get('authorization_text')) is not str or not approval['authorization_text'].strip()):
        raise CampaignError('Approval must bind this campaign, original manifest and requested new cap')
    pilot.verify_snapshot(manifest)
    with FullPlanningCampaign(args.campaign,manifest) as campaign:
        campaign.grant_budget(native_cap,str(path),hashlib.sha256(raw).hexdigest(),approved=True)
        return pilot.write_summary(campaign,stop_reason='budget_granted; no generation executed')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    for action in ('plan','run'):
        command=sub.add_parser(action)
        command.add_argument('--benchmark',choices=('baf','humaneval'),required=True)
        command.add_argument('--campaign',type=Path,required=True)
        command.add_argument('--reuse-campaign',type=Path,required=True)
        command.add_argument('--dataset',type=Path,default=Path('.runtime/humanevalplus/HumanEvalPlus-v0.1.10.jsonl'))
        command.add_argument('--seed',type=int,default=42)
        command.add_argument('--token-budget',type=int,help='Initial total including reused charges: HE6000000 or BAF9000000')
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
    command=sub.add_parser('grant-budget');command.add_argument('--campaign',type=Path,required=True)
    caps=command.add_mutually_exclusive_group(required=True)
    caps.add_argument('--new-native-cap',type=int,help='New remaining-cohort cap, excluding frozen reused charge')
    caps.add_argument('--new-total-cap',type=int,help='New per-benchmark total including frozen reused charge; native cap is derived')
    command.add_argument('--approval-file',type=Path,required=True)
    command.add_argument('--approved',action='store_true',help='Operator attestation of actual user approval; never inferred from a request')
    args=parser.parse_args(argv);args.campaign=args.campaign.resolve()
    if args.action in ('summarize','audit'):
        manifest=load_manifest(args.campaign)
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            result=pilot.write_summary(campaign)
            if args.action=='audit':
                result['audit_kind']='full durable-ledger replay; independent reuse union is a separate audit'
                if args.require_complete and not result['complete']:raise CampaignError('Native remaining campaign is incomplete')
        print(json.dumps(result,indent=2));return
    if args.action=='grant-budget':
        print(json.dumps(grant_budget(args),indent=2));return
    if args.seed!=42 or args.model!=MODEL:parser.error('Full preregistration fixes seed42 and the exact DeepSeek model ID')
    if args.token_budget is None:args.token_budget=INITIAL_TOTAL_CAPS[args.benchmark]
    if args.token_budget!=INITIAL_TOTAL_CAPS[args.benchmark]:parser.error('Initial full budgets are fixed HE6M/BAF9M; later approval uses grant-budget')
    if getattr(args,'max_new_solutions',None) is not None and args.max_new_solutions<1:parser.error('Batch size must be positive')
    tasks=task_data(args.benchmark,args.dataset)
    proxy,observed=pilot.model_proxy(args)
    manifest=public_manifest(args,tasks,observed,pilot.image_id(args.sandbox_image),pilot.image_id(args.grader_image))
    if args.action=='plan':
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            print(json.dumps({'manifest':campaign.manifest,'planned_schedule':pilot.schedule(manifest),'budget':campaign.budget()},indent=2))
        return
    result=run(args,tasks,proxy,manifest)
    if result.get('stop_reason') in ('budget_stop','cleanup_failed','service_preflight_failed'):raise SystemExit(2)


if __name__=='__main__':main()
