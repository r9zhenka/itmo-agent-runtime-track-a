"""Real watchdog-loss + late-create + both-policy Docker grading preflight.

Only synthetic fixture responses; no provider calls, VM deployment or user data.
The killed process and every created container belong exclusively to this check.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import quote
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from baf.cases import cases
from external_benchmarks.agent_adapter import MeteredModel
from external_benchmarks.experiment_guard import ExperimentGuard, PROFILE
from external_benchmarks.planning_adapter import generate_task, grade_task
from external_benchmarks.planning_campaign import PlanningCampaign
from runtime.docker_engine import Docker
from runtime.llm_proxy import ModelProxy

CHILD = '''import json,sys,time
from pathlib import Path
from external_benchmarks.planning_campaign import PlanningCampaign
from external_benchmarks.experiment_guard import ExperimentGuard
root=Path(sys.argv[1]);manifest=json.loads((root/'manifest.json').read_text())
with PlanningCampaign(root,manifest):
 with ExperimentGuard(root,manifest,allowed_images=[sys.argv[2]]) as guard:
  cid=guard.engine.create({'Image':sys.argv[2],'Cmd':['python','-c','import time; time.sleep(300)'],'User':'1000:1000','Labels':{'project-a.instance':'guard-preflight'},'HostConfig':{'NetworkMode':'none','ReadonlyRootfs':True,'CapDrop':['ALL'],'SecurityOpt':['no-new-privileges:true'],'Memory':268435456,'NanoCpus':1000000000,'PidsLimit':64}})
  guard.engine.start(cid)
  (root/'controller-ready.json').write_text(json.dumps({'container':cid,'watcher_pid':guard.process.pid,'generation':guard.generation}))
  time.sleep(600)
'''


def wait_absent(engine, cid, seconds=12):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        rows = engine.request('GET', '/containers/json?all=true&filters=' + quote(json.dumps({'id': [cid]})))
        if not rows:
            return True
        time.sleep(.05)
    return False


def fixed_model(case, policy):
    if policy == 'plan-execute-v2':
        proxy = ModelProxy()
        return lambda op, **args: proxy.dispatch({'v': 0, 'op': op, **args})
    sequence = [{'role': 'assistant', 'content': 'Fixed fixture plan; implement and check.'}]
    sequence += [{'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'fixed-' + str(i), 'type': 'function',
                  'function': {'name': row['name'], 'arguments': json.dumps(row['arguments'])}}]}
                 for i, row in enumerate(case['replay'])]
    sequence.append({'role': 'assistant', 'content': 'Fixed fixture complete.'})
    queue = iter(sequence)
    return lambda *args, **kwargs: {'v': 0, 'provider': 'synthetic-controlled', 'model': 'fixed-no-provider',
                                   'usage': {'total_tokens': 0}, 'message': next(queue)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a new output; preserve prior evidence')
    engine = Docker()
    image = engine.request('GET', '/images/' + quote('project-a-sandbox:planning-v2-test', safe='') + '/json')['Id']
    grader = engine.request('GET', '/images/' + quote('project-a-evalplus:0.3.1', safe='') + '/json')['Id']
    root = ROOT / '.runtime' / ('guard-preflight-' + uuid.uuid4().hex)
    manifest = PlanningCampaign.validate_manifest({'campaign_id': root.name, 'phase': 'planning-ab-v1',
        'task_ids': ['B6.1@1'], 'modes': ['plan-execute', 'plan-execute-v2'], 'seed': 42,
        'model': 'synthetic-no-provider-preflight', 'dataset_sha256': 'a' * 64,
        'settings': {'benchmark': 'baf', 'repeats': 1, 'guard_profile': PROFILE}, 'token_budget': 1000000})
    with PlanningCampaign(root, manifest):
        pass
    report = {'purpose': 'Real SIGKILL, delayed create, generation isolation and both-policy grading preflight',
              'model_scope': 'Fixed synthetic fixture, not measured LLM quality', 'live_model_calls': 0,
              'image_id': image, 'grader_image_id': grader, 'checks': [], 'root': str(root)}
    parent = None
    extra = []
    original_labels = None
    def require(name, condition):
        report['checks'].append({'check': name, 'passed': bool(condition)})
        if not condition:
            raise AssertionError(name)
    try:
        parent = subprocess.Popen([sys.executable, '-B', '-c', CHILD, str(root), image], cwd=ROOT,
            env={'PATH': os.environ['PATH'], 'LANG': 'C.UTF-8'}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        until = time.monotonic() + 18
        while not (root / 'controller-ready.json').exists():
            if parent.poll() is not None:
                raise RuntimeError('Fixed controller startup failed: ' + parent.stderr.read().decode()[:300])
            if time.monotonic() > until:
                raise TimeoutError('Controller readiness')
            time.sleep(.05)
        ready = json.loads((root / 'controller-ready.json').read_text())
        cid = ready['container']
        original_labels = engine.request('GET', '/containers/' + cid + '/json')['Config']['Labels']
        report['controller_ready'] = ready
        require('owned container actually running', engine.inspect(cid)['Running'])
        parent.kill();parent.wait(timeout=5)
        require('controller killed with SIGKILL', parent.returncode == -9)
        require('independent guard removes exact owned container', wait_absent(engine, cid))
        time.sleep(.4)
        config = {'Image': image, 'Cmd': ['python', '-c', 'import time;time.sleep(300)'], 'User': '1000:1000',
                  'Labels': copy.deepcopy(original_labels), 'HostConfig': {'NetworkMode': 'none', 'ReadonlyRootfs': True,
                  'CapDrop': ['ALL'], 'Memory': 67108864, 'PidsLimit': 16}}
        late = engine.create(config);extra.append(late)
        require('late Docker create is reaped after initial empty result', wait_absent(engine, late))
        newer = copy.deepcopy(config);newer['Labels']['project-a.experiment.guard'] = uuid.uuid4().hex
        next_id = engine.create(newer);extra.append(next_id);engine.start(next_id)
        foreign = copy.deepcopy(config);foreign['Labels']['project-a.experiment'] = 'f' * 64
        foreign_id = engine.create(foreign);extra.append(foreign_id);engine.start(foreign_id)
        time.sleep(.5)
        require('orphan guard preserves new generation of SAME campaign', engine.inspect(next_id)['Running'])
        require('orphan guard preserves other experiment', engine.inspect(foreign_id)['Running'])
        for own in extra:
            engine.remove(own)
        extra.clear()
        # Reuse the same experiment while its old-generation watcher remains in
        # grace. The new independent guard and every grader have a new scope.
        case = next(row for row in cases() if row['id'] == 'B6.1')
        report['policy_results'] = {}
        with PlanningCampaign(root, manifest) as campaign:
            with ExperimentGuard(root, manifest, allowed_images=[image, grader]) as guard:
                for policy in manifest['modes']:
                    handle = campaign.begin(policy, 'B6.1@1')
                    metered = MeteredModel(campaign, handle, guard.wrap_model(fixed_model(case, policy)))
                    artifact_dir = root / 'runs' / handle
                    result, bundle = generate_task(benchmark='baf', task=case, policy=policy,
                        workspace=root / ('workspace-' + policy), artifact_dir=artifact_dir,
                        model=metered, engine=guard.engine, sandbox_image=image)
                    campaign.finish(handle, result, bundle)
                    grade = grade_task(benchmark='baf', task=case, artifact_json=bundle,
                        events_path=artifact_dir / 'events.json', engine=guard.engine,
                        sandbox_image=image, grader_image=grader)
                    campaign.record_grade(handle, grade)
                    require(policy + ' actual Docker generation and independent grader',
                            result['generation_success'] and result['cleanup_ok'] and grade['passed'])
                    report['policy_results'][policy] = {'generation_success': result['generation_success'],
                        'cleanup_ok': result['cleanup_ok'], 'checker_passed': grade['passed'], 'model_calls': metered.calls}
                require('synthetic preflight has zero token usage', campaign.budget()['known_tokens'] == 0)
        logs = ''.join(path.read_text() for path in (root / '.watchers').glob('*.jsonl'))
        records = [json.loads(line) for line in logs.splitlines() if line.startswith('{')]
        require('watchdog log proves exact original and delayed container cleanup',
                {cid, late}.issubset({row.get('container') for row in records if row.get('reason') == 'controller_closed'}))
        report['watchdog_log'] = records
        report['orphan_grace_seconds'] = 145
        report['source_sha256'] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in ['external_benchmarks/experiment_guard.py', 'external_benchmarks/planning_adapter.py',
                         'external_benchmarks/planning_campaign.py', 'external_benchmarks/campaign.py',
                         'runtime/harness.py', 'runtime/harness_policy.py']}
        report['passed'] = True
    finally:
        if parent is not None and parent.poll() is None:
            parent.kill();parent.wait(timeout=5)
        for own in extra:
            engine.remove(own)
        rows = engine.request('GET', '/containers/json?all=true&filters=' + quote(json.dumps(
            {'label': ['project-a.experiment=' + manifest['manifest_fingerprint']]})))
        for row in rows:
            engine.remove(row['Id'])
        report['containers_remaining'] = 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(report, stream, indent=2);stream.write('\n')
    print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']), 'live_model_calls': 0}))


if __name__ == '__main__':
    main()
