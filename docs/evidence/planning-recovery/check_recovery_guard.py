"""Real full-manifest guard smoke; no model inference or generated code."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from external_benchmarks.recovery_planning_campaign import RecoveryPlanningCampaign as FullPlanningCampaign
from external_benchmarks.experiment_guard import ExperimentGuard,owned_containers
from runtime.common import Fault
from scripts.planning_experiment import source_hashes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-docker',action='store_true',required=True)
    parser.add_argument('--campaign',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('Preserve earlier receipts; choose a new output')
    manifest=FullPlanningCampaign.validate_manifest(json.loads((args.campaign/'manifest.json').read_text()))
    before=source_hashes();assert before==manifest['settings']['source_sha256']
    nonce=uuid.uuid4().hex;root=ROOT/'.runtime'/('full-guard-preflight-'+nonce)
    report={'timestamp_utc':datetime.now(timezone.utc).isoformat(),'benchmark':manifest['settings']['benchmark'],
            'manifest_fingerprint':manifest['manifest_fingerprint'],'phase':manifest['phase'],
            'purpose':'Actual recovery-phase manifest/guard/container lifecycle; no LLM quality claim',
            'provider_calls':0,'candidate_execution':False,'checks':[],'preflight_root':str(root)}
    def require(name,condition):
        report['checks'].append({'check':name,'passed':bool(condition)})
        if not condition:raise AssertionError(name)
    try:
        with FullPlanningCampaign(root,manifest) as campaign:
            require('fresh full ledger has zero native model admissions',campaign.budget()['model_calls_started']==0)
            with ExperimentGuard(root,manifest,allowed_images=[manifest['settings']['sandbox_image'],manifest['settings']['grader_image']]) as guard:
                require('independent guard is alive for the full phase',guard.process.poll() is None)
                observed=[]
                def fixture(op,**args):observed.append(op);return {'fixture':True}
                wrapped=guard.wrap_model(fixture)
                require('health-gated fixture dispatch works',wrapped('fixture_metadata')=={'fixture':True})
                cid=None
                try:
                    cid=guard.engine.create({'Image':manifest['settings']['sandbox_image'],
                        'Cmd':['python3','-B','-c',"print('full-phase-guard-ready')"],
                        'User':'1000:1000','Labels':{'project-a.instance':'full-guard-preflight-'+nonce},
                        'HostConfig':{'NetworkMode':'none','ReadonlyRootfs':True,'CapDrop':['ALL'],
                            'SecurityOpt':['no-new-privileges:true'],'Memory':67108864,
                            'MemorySwap':67108864,'NanoCpus':1000000000,'PidsLimit':16}})
                    guard.engine.start(cid);deadline=time.monotonic()+15
                    while guard.engine.inspect(cid)['Running']:
                        if time.monotonic()>deadline:raise TimeoutError('Trusted smoke did not exit')
                        time.sleep(.05)
                    require('trusted sandbox command completed with exit zero',guard.engine.inspect(cid)['ExitCode']==0)
                    require('trusted sandbox output is exact',guard.engine.logs(cid)['stdout']=='full-phase-guard-ready\n')
                finally:
                    if cid is not None:guard.engine.remove(cid)
                require('all owned preflight containers removed',not owned_containers(guard.backend,guard.fingerprint,guard.generation))
            require('guard process exited after clean shutdown',guard.process.poll()==0)
            try:wrapped('fixture_metadata')
            except Fault as exc:blocked=exc.details.get('request_maybe_sent') is False
            else:blocked=False
            require('closed guard blocks callback before dispatch',blocked and observed==['fixture_metadata'])
            require('native ledger remains free of model calls and attempts',not campaign.attempts and not campaign.calls)
        require('measured source remains unchanged',source_hashes()==before)
        report['passed']=True
    except BaseException as exc:
        report.update(passed=False,error=type(exc).__name__+': '+str(exc))
        raise
    finally:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x') as stream:json.dump(report,stream,indent=2);stream.write('\n')
    print(json.dumps({'benchmark':report['benchmark'],'passed':True,'checks':len(report['checks']),'provider_calls':0}))


if __name__=='__main__':main()
