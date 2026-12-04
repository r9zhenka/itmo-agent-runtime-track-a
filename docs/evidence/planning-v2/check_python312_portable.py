"""Prepared offline Python3.12 check. Run ONLY after explicit operator go."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

IMAGE = 'sha256:d7af2264d1cc9164ac85410de249b93347b1d76aee412d28080ce9f8c7469f2f'
MODULES = ['tests.test_planning', 'tests.test_planning_replay',
           'tests.test_planning_campaign', 'tests.test_planning_adapter',
           'tests.test_planning_experiment', 'tests.test_structured_harness',
           'tests.test_runtime', 'tests.test_protocol']
INNER = r"""
import hashlib,json,os,platform,signal,sys,time,unittest
from pathlib import Path
payload=json.load(sys.stdin)
started=time.monotonic()
receipt={'python':platform.python_version(),'tests_run':0,'failures':0,'errors':0,'skipped':0,
         'passed':False,'source_files_checked':len(payload['source_sha256']),
         'network':'none; test HTTP loopback only','real_provider_calls':0,
         'executor':'explicit trusted offline fixture process engine inside this container; not nested Docker'}
def emit():
    receipt['elapsed_seconds']=round(time.monotonic()-started,3)
    print('PY312_RECEIPT='+json.dumps(receipt,sort_keys=True),flush=True)
def deadline(_signum,_frame):
    receipt.update(passed=False,timed_out=True)
    emit()
    os._exit(124)
signal.signal(signal.SIGALRM,deadline)
signal.alarm(180)
def drift():
    return [name for name,sha in payload['source_sha256'].items()
            if hashlib.sha256((Path('/source')/name).read_bytes()).hexdigest()!=sha]
try:
    receipt['source_drift_before']=drift()
    receipt['embedded_image_code_matches']={name:hashlib.sha256(Path(image_path).read_bytes()).hexdigest()==payload['source_sha256'][name]
        for name,image_path in [('runtime/file_tool.py','/opt/file_tool.py'),('runtime/code_worker.py','/opt/code_worker.py')]}
    private=['/source/.env','/source/.runtime','/var/run/docker.sock','/root/.ssh','/tmp/.ssh']
    targets={line.split()[4] for line in Path('/proc/self/mountinfo').read_text().splitlines()}
    receipt['no_secret_or_socket_mounts']=not any(target==p or target.startswith(p+'/')
        for target in targets for p in private+['/home'])
    receipt['private_paths_readable']=any(os.access(p,os.R_OK) for p in private)
    if (receipt['python']!='3.12.10' or receipt['source_drift_before']
            or not all(receipt['embedded_image_code_matches'].values()) or not receipt['no_secret_or_socket_mounts']
            or receipt['private_paths_readable']):
        raise RuntimeError('Pinned runtime/source or mount preflight mismatch')
    suite=unittest.defaultTestLoader.loadTestsFromNames(payload['modules'])
    result=unittest.TextTestRunner(stream=sys.stderr,verbosity=2).run(suite)
    receipt.update(tests_run=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped))
    receipt['source_drift_after']=drift()
    receipt['passed']=result.wasSuccessful() and not receipt['source_drift_after'] and not result.skipped
except Exception as exc:
    receipt.update(passed=False,setup_error=type(exc).__name__+': '+str(exc))
finally:
    signal.alarm(0)
    emit()
sys.exit(0 if receipt['passed'] else 1)
"""


def cli(arguments,timeout=20):
    return subprocess.run(arguments,check=False,capture_output=True,text=True,timeout=timeout)


def cleanup_owned(name,nonce):
    query=['docker','ps','-aq','--filter','label=project-a.offline-nonce='+nonce]
    found=cli(query)
    if found.returncode:return False
    for cid in found.stdout.split():
        template='{"id":{{json .Id}},"name":{{json .Name}},"labels":{{json .Config.Labels}}}'
        inspected=cli(['docker','inspect','--format',template,cid])
        if inspected.returncode:return False
        observed=json.loads(inspected.stdout)
        labels=observed.get('labels') or {}
        if (observed.get('name')!='/'+name or labels.get('project-a.offline-nonce')!=nonce
                or labels.get('project-a.offline-check')!='python312-core'):
            return False
        if cli(['docker','rm','-f',observed['id']]).returncode:return False
    checked=cli(query)
    return checked.returncode==0 and not checked.stdout.strip()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-offline',action='store_true',required=True)
    parser.add_argument('--manifest',type=Path,default=Path('results/planning-ab/baf-v1-v2-seed42/manifest.json'))
    parser.add_argument('--output',type=Path,default=Path('.runtime/python312-core-receipt.json'))
    args=parser.parse_args()
    root=next((path for path in [Path.cwd().resolve(), *Path.cwd().resolve().parents, *Path(__file__).resolve().parents]
               if (path/'runtime/harness.py').is_file() and (path/'external_benchmarks/planning_adapter.py').is_file()), None)
    if root is None:raise SystemExit('Run from the source checkout containing runtime/harness.py')
    manifest=json.loads((root/args.manifest).read_text())
    hashes=manifest['settings']['source_sha256']
    before=[p for p,sha in hashes.items() if hashlib.sha256((root/p).read_bytes()).hexdigest()!=sha]
    if before:raise SystemExit('Frozen source mismatch before Docker; no tests started')
    if args.output.exists() or args.output.with_suffix('.log').exists():raise SystemExit('Receipt and log outputs must be new files')
    if os.getuid()<=0 or os.getgid()<=0:raise SystemExit('Use a non-root Docker user')
    nonce=uuid.uuid4().hex
    name='project-a-py312-core-'+nonce
    command=['docker','run','--rm','--pull=never','--name',name,
        '--label','project-a.offline-check=python312-core','--label','project-a.offline-nonce='+nonce,
        '--network','none','--read-only','--cpus','1','--memory','768m','--memory-swap','768m',
        '--pids-limit','128','--cap-drop','ALL','--security-opt','no-new-privileges:true',
        '--security-opt','label=disable','--user',f'{os.getuid()}:{os.getgid()}',
        '--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=256m,mode=1777',
        '--workdir','/source','--env','HOME=/tmp','--env','TMPDIR=/tmp',
        '--env','PYTHONDONTWRITEBYTECODE=1','--env','PYTHONPATH=/source','-i']
    directories=['runtime','client','baf','scripts','external_benchmarks','tests','contracts']
    top=[name for name in hashes if '/' not in name]
    for path in [*directories,*top]:
        source=root/path
        if source.is_symlink() or not source.exists():raise SystemExit('Unsafe or missing code mount: '+path)
        command.extend(['--mount',f'type=bind,src={source},dst=/source/{path},readonly'])
    command.extend([IMAGE,'python','-B','-c',INNER])
    receipt={'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'helper_path':str(Path(__file__).resolve().relative_to(root)),
        'invocation':[sys.executable,'-B',*sys.argv],
        'timestamp_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'image_requested':IMAGE,'container_name':name,'ownership_nonce':nonce,
        'modules':MODULES,'manifest_fingerprint':manifest['manifest_fingerprint'],
        'source_files_checked':len(hashes),'source_drift_before':before,'executed':True,
        'resource_limits':{'cpu':1,'memory_mib':768,'pids':128,'tmpfs_mib':256,
                           'container_alarm_s':180,'outer_timeout_s':210},
        'mount_scope':{'read_only_directories':directories,'read_only_top_configs':top,
                       'docker_socket':False,'env_file':False,'runtime_dir':False,'ssh_keys':False,'home':False}}
    output=error=''
    try:
        completed=subprocess.run(command,input=json.dumps({'source_sha256':hashes,'modules':MODULES}),
            capture_output=True,text=True,timeout=210,check=False)
        output,error=completed.stdout,completed.stderr
        receipt['docker_exit_code']=completed.returncode
    except subprocess.TimeoutExpired as exc:
        receipt.update(docker_exit_code=None,outer_timeout=True)
        output=exc.stdout.decode(errors='replace') if isinstance(exc.stdout,bytes) else exc.stdout or ''
        error=exc.stderr.decode(errors='replace') if isinstance(exc.stderr,bytes) else exc.stderr or ''
    finally:
        try:receipt['owned_container_cleanup_confirmed']=cleanup_owned(name,nonce)
        except Exception:receipt['owned_container_cleanup_confirmed']=False
    markers=[line[len('PY312_RECEIPT='):] for line in output.splitlines() if line.startswith('PY312_RECEIPT=')]
    receipt['container_receipt']=json.loads(markers[-1]) if markers else None
    receipt['source_drift_after']=[p for p,sha in hashes.items() if hashlib.sha256((root/p).read_bytes()).hexdigest()!=sha]
    receipt['passed']=bool(receipt.get('docker_exit_code')==0 and receipt['owned_container_cleanup_confirmed']
        and not receipt['source_drift_after'] and receipt['container_receipt'] and receipt['container_receipt']['passed'])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x') as stream:json.dump(receipt,stream,indent=2);stream.write('\n')
    log=args.output.with_suffix('.log')
    with log.open('x') as stream:stream.write((output+'\n'+error)[:2*1024*1024])
    print(json.dumps({'passed':receipt['passed'],'receipt':str(args.output),'log':str(log)}))
    return 0 if receipt['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
