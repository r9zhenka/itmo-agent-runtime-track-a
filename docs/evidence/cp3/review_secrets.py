"""Compare publication files with service secrets on the VM; never return values."""
import argparse
import base64
import datetime
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

INNER = r'''
import base64,hashlib,json,os,sys
value=json.load(sys.stdin)
secrets={key:os.environ[key].encode() for key in value['labels'] if os.environ.get(key)}
if len(secrets)!=len(value['labels']): raise SystemExit('Missing required service secret')
if 'CLIENT_TOKEN' in secrets:
    extras=json.loads(os.getenv('CLIENT_IDENTITIES_JSON') or '{}')
    if not isinstance(extras,dict): raise SystemExit('Invalid extra identity configuration')
    for index,token in enumerate(extras.values()):
        if not isinstance(token,str) or not token: raise SystemExit('Invalid extra identity token')
        secrets['CLIENT_IDENTITIES_JSON['+str(index)+']']=token.encode()
matches=[]
for name,encoded in value['files'].items():
    data=base64.b64decode(encoded,validate=True)
    for key,secret in secrets.items():
        if secret in data: matches.append({'path':name,'secret_label':key})
print(json.dumps({'files_scanned':len(value['files']),'secret_labels_checked':sorted(secrets),
 'matches':matches,'internal_digest':hashlib.sha256(secrets['INTERNAL_TOKEN']).hexdigest()}))
'''
REMOTE = r'''
import json,subprocess,sys
value=json.load(sys.stdin)
reports=[]
for role,labels in [('gateway',['CLIENT_TOKEN','INTERNAL_TOKEN']),('harness',['INTERNAL_TOKEN']),('llm-proxy',['LLM_API_KEY','INTERNAL_TOKEN'])]:
    payload=json.dumps({'files':value['files'],'labels':labels}).encode()
    proc=subprocess.run(['docker','compose','exec','-T',role,'python3','-c',value['inner']],input=payload,capture_output=True,timeout=120)
    if proc.returncode: raise SystemExit('Secret review failed in '+role+'; output withheld')
    try: report=json.loads(proc.stdout)
    except Exception: raise SystemExit('Invalid secret review response; output withheld')
    report['role']=role
    reports.append(report)
digests=[report.pop('internal_digest') for report in reports]
print(json.dumps({'reports':reports,'internal_auth_consistent':len(set(digests))==1,'secret_values_returned':False}))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ssh-host',default='project-a-ubuntu')
    parser.add_argument('--ssh-config',default='/home/r9zhenka/.ssh/config')
    parser.add_argument('--server-repo',default='/home/bebra/itmo-agent-runtime-track-a')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    repo=Path(__file__).resolve().parents[3]
    # Review all versioned files plus our publication artifacts, not ignored .env,
    # live workspaces or the user's separate diagrams/notes.
    names=set(filter(None,subprocess.check_output(['git','ls-files','-z'],cwd=repo).decode().split('\0')))
    for folder in ('docs/evidence/cp3','docs/adr'):
        names.update(str(path.relative_to(repo)) for path in (repo/folder).rglob('*') if path.is_file() and '__pycache__' not in path.parts)
    names.update(('scripts/cp3_authorized_continuation.py','tests/test_cp3_authorized_continuation.py','docs/cp3-plan.md'))
    excluded={'docs/answers-task-a.md','docs/diagrams/README.md'}
    output=args.output.resolve()
    blobs={}
    for name in sorted(names-excluded):
        path=repo/name
        if path.resolve()==output or not path.is_file(): continue
        if path.is_symlink() or '.env' in path.name and path.name!='.env.example':
            raise ValueError('Refuse secret/symlink input: '+name)
        blobs[name]=path.read_bytes()
    if sum(map(len,blobs.values()))>100_000_000: raise ValueError('Review payload exceeds 100 MB')
    hashes={name:hashlib.sha256(data).hexdigest() for name,data in blobs.items()}
    payload=json.dumps({'files':{name:base64.b64encode(data).decode() for name,data in blobs.items()},'inner':INNER}).encode()
    command='cd -- '+shlex.quote(args.server_repo)+' && python3 -c '+shlex.quote(REMOTE)
    proc=subprocess.run(['ssh','-F',args.ssh_config,'-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=10',args.ssh_host,command],input=payload,capture_output=True,timeout=420)
    if proc.returncode: raise SystemExit('Remote secret review failed; output withheld')
    report=json.loads(proc.stdout)
    local_secrets={}
    local_env=repo/'.env'
    if local_env.exists():
        if local_env.is_symlink(): raise ValueError('Refuse symlink private env')
        config={}
        for line in local_env.read_text().splitlines():
            key,sep,value=line.partition('=')
            if sep: config[key.strip()]=value.strip().strip("\"'")
        for key in ('CLIENT_TOKEN','INTERNAL_TOKEN','LLM_API_KEY'):
            if config.get(key): local_secrets[key]=config[key].encode()
        for index,token in enumerate(json.loads(config.get('CLIENT_IDENTITIES_JSON') or '{}').values()):
            if isinstance(token,str) and token: local_secrets['CLIENT_IDENTITIES_JSON['+str(index)+']']=token.encode()
    local_matches=[{'path':name,'secret_label':key} for name,data in blobs.items() for key,value in local_secrets.items() if value in data]
    report['reports'].append({'role':'fedora-private-env','files_scanned':len(blobs),'secret_labels_checked':sorted(local_secrets),'matches':local_matches})
    report['local_env_checked']=local_env.exists()
    for name,digest in hashes.items():
        if hashlib.sha256((repo/name).read_bytes()).hexdigest()!=digest: raise ValueError('Publication file changed during review: '+name)
    report.update({'checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'files':len(blobs),'artifact_bytes':sum(map(len,blobs.values())),'artifact_sha256':hashes,'private_env_excluded':True,'user_unrelated_paths_excluded':True,'api_key_remained_on_vm':True,'output_excluded_to_avoid_self_hash_cycle':str(output.relative_to(repo))})
    with args.output.open('x') as destination: destination.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'files':len(blobs),'artifact_bytes':report['artifact_bytes'],'internal_auth_consistent':report['internal_auth_consistent'],'matches':sum(len(r['matches']) for r in report['reports'])}))
    if not report['internal_auth_consistent'] or any(r['matches'] for r in report['reports']): raise SystemExit(1)


if __name__=='__main__': main()
