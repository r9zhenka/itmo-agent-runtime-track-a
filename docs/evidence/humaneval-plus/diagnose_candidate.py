"""Post-hoc fixed-candidate diagnosis using official checks inside Docker only.

No generation, candidate repair or change to scored records. Prints one small
counterexample after full official grading; never runs candidate code on host.
"""
import argparse
import json
from pathlib import Path
import tempfile
import time
import uuid

SCRIPT=r'''
import contextlib,hashlib,json,os
from pathlib import Path
from evalplus.evaluate import get_groundtruth,check_correctness
from evalplus.data.humaneval import get_human_eval_plus
request=json.loads(Path('/input/request.json').read_text())
problems={json.loads(line)['task_id']:json.loads(line) for line in Path('/trusted/humaneval.jsonl').read_text().splitlines() if line}
task=problems[request['task_id']]
with open(os.devnull,'w') as quiet,contextlib.redirect_stdout(quiet),contextlib.redirect_stderr(quiet):
 oracle=get_groundtruth({task['task_id']:task},hashlib.sha256(('diagnostic-v1'+task['task_id']).encode()).hexdigest(),[])[task['task_id']]
 grade=check_correctness('humaneval',0,task,request['source'],oracle,base_only=False,fast_check=False)
 flags=[bool(x) for x in grade['plus'][1]]
 failed=[i for i,value in enumerate(flags) if not value]
 index=min(failed,key=lambda i:len(json.dumps(task['plus_input'][i]))) if failed else None
 observed=None
 if index is not None:
  namespace={};exec(compile(request['source'],'solution.py','exec'),namespace)
  observed=namespace[task['entry_point']](*task['plus_input'][index])
print(json.dumps({'task_id':task['task_id'],'source_sha256':hashlib.sha256(request['source'].encode()).hexdigest(),
 'base_status':grade['base'][0],'plus_status':grade['plus'][0],'plus_failed':len(failed),'plus_checked':len(flags),
 'shortest_failing_input':task['plus_input'][index] if index is not None else None,
 'reference_expected':oracle['plus'][index] if index is not None else None,'candidate_observed':observed,
 'scope':'Post-hoc diagnosis of archived fixed candidate; no generation or score changes'}))
'''


def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--source-root',type=Path,required=True);p.add_argument('--campaign',type=Path,required=True)
 p.add_argument('--dataset',type=Path,required=True);p.add_argument('--task',required=True)
 p.add_argument('--mode',required=True);p.add_argument('--output',type=Path,required=True)
 args=p.parse_args()
 import sys
 sys.path.insert(0,str(args.source_root.resolve()))
 from external_benchmarks.campaign import Campaign
 from external_benchmarks.humaneval_grader import HumanEvalGrader
 manifest=json.loads((args.campaign/'manifest.json').read_text())
 with Campaign(args.campaign,manifest) as campaign:
  attempt_handle=campaign.keys[(args.mode,args.task)]
  attempt=campaign.attempts[attempt_handle]
  if attempt['result'] is None or attempt['grade'] is None:raise ValueError('Wait for immutable scored candidate')
  code=campaign.candidate_code(attempt_handle)
  if code is None:raise ValueError('No source to diagnose')
 grader=HumanEvalGrader(image=manifest['settings']['grader_image'])
 with tempfile.TemporaryDirectory(prefix='humaneval-diagnosis-') as tmp:
  folder=Path(tmp);folder.chmod(0o755)
  request=folder/'request.json';request.write_text(json.dumps({'task_id':args.task,'source':code}));request.chmod(0o444)
  config=grader.config(grader.image,args.dataset.resolve(),folder,'humaneval-diagnosis-'+uuid.uuid4().hex)
  config['Entrypoint']=['python','-I','-c',SCRIPT];config['Cmd']=[]
  cid=grader.engine.create(config)
  try:
   grader.engine.start(cid);deadline=time.monotonic()+120
   while grader.engine.inspect(cid)['Running']:
    if time.monotonic()>deadline:raise TimeoutError('Post-hoc checker exceeded timeout')
    time.sleep(0.05)
   state=grader.engine.inspect(cid);logs=grader.engine.logs(cid)
   if state['ExitCode'] or logs.get('truncated'):raise ValueError('Diagnostic failed; no score changes')
   result=json.loads(logs['stdout'])
  finally:grader.engine.remove(cid)
 if args.output.exists():raise ValueError('Do not overwrite diagnosis')
 args.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
