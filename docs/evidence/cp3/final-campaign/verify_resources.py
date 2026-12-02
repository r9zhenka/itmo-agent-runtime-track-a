"""Read-only final resource proof. No credentials or process argv are returned."""
import argparse
import datetime
import json
from pathlib import Path
import shlex
import subprocess

INNER = r'''
import collections,json,os,sqlite3,sys,urllib.parse
ids=json.load(sys.stdin)
path=os.getenv('HISTORY_DB','/data/history.sqlite3')
con=sqlite3.connect('file:'+urllib.parse.quote(path,safe='/')+'?mode=ro',uri=True,timeout=5)
rows=dict(con.execute('SELECT session_id,status FROM conversations WHERE session_id IN ('+','.join('?' for _ in ids)+')',ids))
print(json.dumps({'cohort_statuses':dict(collections.Counter(rows.values())),'missing_cohort_sids':sorted(set(ids)-set(rows)),'all_running_conversations':con.execute("SELECT COUNT(*) FROM conversations WHERE status='running'").fetchone()[0]}))
'''
REMOTE = r'''
import datetime,json,os,subprocess,sys
from pathlib import Path
value=json.load(sys.stdin)
p=subprocess.run(['docker','compose','exec','-T','harness','python3','-c',value['inner']],input=json.dumps(value['sids']).encode(),capture_output=True,timeout=30)
if p.returncode: raise SystemExit('History proof failed; subprocess output withheld')
r=json.loads(p.stdout)
instance=subprocess.check_output(['docker','compose','exec','-T','sandbox-manager','python3','-c',"import os;print(os.getenv('INSTANCE_ID','checkpoint1'))"],timeout=20,text=True).strip()
r['active_command_containers']=subprocess.check_output(['docker','ps','-q','--filter','label=project-a.instance='+instance,'--filter','label=project-a.guard=v1'],timeout=20,text=True).split()
repo=Path.cwd().resolve()
helpers=guards=rclones=0
for entry in Path('/proc').iterdir():
    if not entry.name.isdigit(): continue
    try:
        if (entry/'cwd').resolve()!=repo: continue
        args=(entry/'cmdline').read_bytes().split(b'\0')
        helpers+=b'runtime.remote_mount' in args
        guards+=b'runtime.mount_guard' in args
        rclones+=bool(args and os.path.basename(args[0])==b'rclone' and b':webdav:' in args)
    except (OSError,RuntimeError): continue
from runtime.remote_mount import host_settings
import re
root=Path(host_settings()['WORKSPACE_ROOT']).resolve()
mounts=[]
for line in Path('/proc/self/mountinfo').read_text().splitlines():
    if ' - fuse.rclone ' not in line: continue
    point=Path(re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),line.split()[4]))
    if point==root or point.is_relative_to(root): mounts.append(str(point))
r['remaining_fuse_mounts']=mounts
r.update({'remote_mount_helpers':helpers,'mount_guards':guards,'rclone_mounts':rclones,'checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'read_only_proof':True,'model_requests':0})
print(json.dumps(r))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--ssh-config',default='/home/r9zhenka/.ssh/config')
    parser.add_argument('--ssh-host',default='project-a-ubuntu')
    parser.add_argument('--server-repo',default='/home/bebra/itmo-agent-runtime-track-a')
    args=parser.parse_args()
    rows=[json.loads(line) for line in (args.campaign/'verify-final.jsonl').read_text().splitlines()]
    if len(rows)!=117 or len({(r['task'],r['repeat']) for r in rows})!=117:
        parser.error('Require all117 verify-final observations before final resource proof')
    sids=[r['session_id'] for r in rows]
    if len(set(sids))!=117 or any(not isinstance(s,str) or len(s)!=32 for s in sids):
        parser.error('Expected117 distinct saved session IDs')
    command='cd -- '+shlex.quote(args.server_repo)+' && python3 -c '+shlex.quote(REMOTE)
    proc=subprocess.run(['ssh','-F',args.ssh_config,'-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=10',args.ssh_host,command],input=json.dumps({'sids':sids,'inner':INNER}).encode(),capture_output=True,timeout=90)
    if proc.returncode: raise SystemExit('Resource proof failed; remote output withheld')
    report=json.loads(proc.stdout)
    with args.output.open('x') as target: target.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))
    if report['cohort_statuses']!={'closed':117} or report['missing_cohort_sids'] or report['all_running_conversations'] or report['active_command_containers'] or report['remote_mount_helpers'] or report['mount_guards'] or report['rclone_mounts'] or report['remaining_fuse_mounts']:
        raise SystemExit(1)


if __name__=='__main__': main()
