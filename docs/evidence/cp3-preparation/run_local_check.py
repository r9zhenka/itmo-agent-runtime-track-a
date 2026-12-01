"""Reproduce the local Docker-only preparation check from cached images.

Run from anywhere: python3 docs/evidence/cp3-preparation/run_local_check.py
Requires Docker access and cached project-a-service:cp1/project-a-sandbox:cp1.
Uses a unique disposable stack, no provider key, no FUSE and no live model.
The normal full acceptance remains make check-all on a prepared Linux host.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

source = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(source))
from scripts.check_all import copy_source, free_port, replay_environment
from scripts.cp3_experiment import source_hashes

out = source / 'results/cp3/history-docker'
out.mkdir(parents=True, exist_ok=True)
project = 'project-a-check-' + uuid.uuid4().hex[:12]
report = {'passed': False, 'project': project, 'live_model_calls': 0,
          'source_hashes': source_hashes(source),
          'build_method': 'Offline derived image from existing project-a-service:cp1; current runtime/baf copied; no dependency changes'}
with tempfile.TemporaryDirectory(prefix='.project-a-check-', dir=Path.home()) as temp:
    checkout = Path(temp)
    copy_source(source, checkout)
    (checkout / 'workspaces').mkdir()
    (checkout / '.acceptance-stack.json').write_text(json.dumps({'project': project, 'instance': project}))
    tag = 'project-a-service:history-check-' + project[-12:]
    compose_file = checkout / 'docker-compose.yml'
    compose_file.write_text(compose_file.read_text().replace('project-a-service:cp1', tag))
    buildfile = checkout / 'history-check.Dockerfile'
    buildfile.write_text('FROM project-a-service:cp1\nUSER 0:0\nCOPY runtime /app/runtime\nCOPY baf /app/baf\nRUN mkdir -p /data && chown 1000:1000 /data && chmod 700 /data\nUSER 1000:1000\n')
    env = replay_environment(checkout, free_port(), project)
    env['DOCKER_BUILDKIT'] = '0'
    compose = ['docker', 'compose', '--project-name', project, '--file', str(compose_file)]
    steps = []
    def run(name, command):
        print('CHECK:', name, flush=True)
        start = time.monotonic()
        result = subprocess.run(command, cwd=checkout, env=env)
        steps.append({'name': name, 'passed': result.returncode == 0, 'seconds': round(time.monotonic()-start, 3)})
        if result.returncode:
            raise RuntimeError(name + ' failed')
    try:
        report['base_image'] = subprocess.check_output(['docker','image','inspect','project-a-service:cp1','--format','{{.Id}}'], text=True).strip()
        run('build-current-runtime-offline', ['docker','build','--network','none','--pull=false','-f',str(buildfile),'-t',tag,str(checkout)])
        report['tested_image'] = subprocess.check_output(['docker','image','inspect',tag,'--format','{{.Id}}'], text=True).strip()
        run('start-isolated-stack', compose + ['up','--no-build','--pull','never','-d','--wait'])
        run('conversation-history-restart', [sys.executable,'-B','-m','scripts.check_history','--project',project])
        run('docker-isolation', [sys.executable,'-B','-m','scripts.docker_check'])
        run('isolated-code-grader', [sys.executable,'-B','-m','scripts.check_b6'])
        run('full-synthetic-baf', [sys.executable,'-B','-m','scripts.benchmark','--parallel','3','--pair','custom+replay','--repeats','1'])
        report['passed'] = True
    except Exception as exc:
        report['error'] = str(exc)
        print('CHECK FAILED:', str(exc), flush=True)
    finally:
        with (out / 'compose.log').open('w') as log:
            subprocess.run(compose + ['logs','--no-color'], cwd=checkout, env=env, stdout=log, stderr=subprocess.STDOUT)
        result = subprocess.run(compose + ['down','-v','--remove-orphans'], cwd=checkout, env=env)
        report['cleanup_passed'] = result.returncode == 0
        report['passed'] &= report['cleanup_passed']
        if (checkout/'results').is_dir():
            import shutil
            shutil.copytree(checkout/'results', out/'artifacts', dirs_exist_ok=True)
        # The unique test image is the only image removed; cached service/sandbox stay intact.
        subprocess.run(['docker','image','rm',tag], stdout=subprocess.DEVNULL)
        report['steps'] = steps
        (out/'summary.json').write_text(json.dumps(report, indent=2)+'\n')
print(json.dumps({'passed':report['passed'],'cleanup_passed':report.get('cleanup_passed'),'steps':steps,'report':str(out/'summary.json')}), flush=True)
sys.exit(0 if report['passed'] else 1)
