"""Exercise two restricted SSH users on the installed replay-only multiuser stack.

Uses fresh local folders. Needs separate private client credentials/SSH config and
an existing trusted admin alias for read-only cleanup inspection; no sudo calls,
model-provider requests, host-account changes or automatic operation replays.
"""
import argparse
import json
import re
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import time
import uuid

from baf.cases import cases, prepare, prompt
from client.remote import RemoteClient, free_port
from runtime.common import Fault


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--alice-host', required=True)
    parser.add_argument('--bob-host', required=True)
    parser.add_argument('--ssh-config', required=True)
    parser.add_argument('--identities', type=Path, required=True)
    parser.add_argument('--admin-host', default='project-a-ubuntu')
    parser.add_argument('--admin-config', default=str(Path.home()/'.ssh/config'))
    parser.add_argument('--server-repo', required=True, help='Staged source, only used for read-only admin inspection')
    parser.add_argument('--workspace-root', default='/srv/project-a/workspaces')
    parser.add_argument('--output', type=Path, default=Path('results/multiuser/remote.json'))
    args = parser.parse_args()
    identities = json.loads(args.identities.read_text())
    records = []
    clients = []
    last_events = []
    completed = False
    replay_verified = False
    case = next(c for c in cases() if c['id'] == 'B2.1')
    stats = next(c for c in cases() if c['id'] == 'B5.1')

    def record(name, passed):
        records.append({'check': name, 'passed': bool(passed)})
        print(('PASS: ' if passed else 'FAIL: ') + name, flush=True)
        if not passed:
            raise AssertionError(name)

    def ssh(host, *, admin=False):
        return ['ssh', '-F', args.admin_config if admin else args.ssh_config,
                '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                '-o', 'ConnectTimeout=5', '-o', 'ControlMaster=no', '-o', 'ControlPath=none', host]

    def admin(command):
        result = subprocess.run([*ssh(args.admin_host, admin=True), command],
                                capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise RuntimeError('Trusted admin inspection failed; no remote output printed')
        return result.stdout

    def inspect(workspace):
        command = ('cd -- ' + shlex.quote(args.server_repo) +
                   ' && python3 -B -m scripts.inspect_remote --workspace-root ' +
                   shlex.quote(args.workspace_root) + ' ' + shlex.quote(workspace))
        return json.loads(admin(command))

    def clean(workspace):
        deadline = time.monotonic() + 45
        while True:
            state = inspect(workspace)
            if not any(state.values()):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.5)

    def denied(name, action, statuses=(403,), *, kind=None, message=None):
        try:
            action()
        except Fault as exc:
            record(name, exc.status in statuses and (kind is None or exc.kind == kind)
                   and (message is None or exc.message == message))
        else:
            record(name, False)

    def remote(owner, port):
        client = RemoteClient(identities[owner], getattr(args, owner + '_host'),
                              ssh_config=args.ssh_config, multiuser=True, reverse_port=port)
        clients.append(client)
        return client

    def run(client, sid, task):
        rid = client.send(sid, prompt(task))
        events = list(client.watch(sid, rid, timeout=90))
        last_events[:] = events
        models=[e for e in events if e.get('type')=='model']
        record('replay provider only', bool(models) and all(e.get('provider') == 'synthetic-replay' for e in models))
        return events[-1]

    def restricted_command(host):
        marker = '/tmp/project-a-ssh-escape-' + uuid.uuid4().hex
        command = 'touch ' + shlex.quote(marker) + '; cat /etc/project-a/runtime.env; id'
        result = subprocess.run([*ssh(host), command], input='', capture_output=True, text=True, timeout=15)
        # Never echo response: a regression might have exposed private data.
        absent = admin('test ! -e ' + shlex.quote(marker) + ' && echo absent').strip() == 'absent'
        try:
            messages = [json.loads(line) for line in result.stdout.splitlines()]
        except ValueError:
            messages = []
        record('ForceCommand rejects shell, secret read and arbitrary command',
               result.returncode != 0 and absent and bool(messages)
               and all(isinstance(m, dict) and m.get('state') in ('error', 'closed') for m in messages))

    def forwarding(host):
        base = ssh(host)
        # A port outside either profile tests policy rather than a bind collision.
        result = subprocess.run([*base[:-1], '-N', '-o', 'ExitOnForwardFailure=yes',
                                 '-R', '127.0.0.1:23111:127.0.0.1:1', base[-1]],
                                capture_output=True, text=True, timeout=15)
        record('unassigned reverse port rejected', result.returncode != 0 and 'forwarding failed' in result.stderr)
        local_port = free_port()
        proc = subprocess.Popen([*base[:-1], '-N', '-L', f'127.0.0.1:{local_port}:127.0.0.1:22', base[-1]],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        received = b''
        try:
            deadline = time.monotonic() + 10
            while True:
                try:
                    connection = socket.create_connection(('127.0.0.1', local_port), timeout=0.5)
                    break
                except OSError:
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError('Forwarding policy probe could not establish its local listener')
                    time.sleep(0.1)
            with connection:
                connection.settimeout(3)
                try:
                    received = connection.recv(256)
                except ConnectionResetError:
                    pass
        finally:
            proc.terminate()
            _, stderr = proc.communicate(timeout=5)
        record('local forwarding to admin SSH denied', not received and 'administratively prohibited' in stderr)

    try:
        cid=admin("docker ps --filter label=com.docker.compose.project=project-a-multiuser --filter label=com.docker.compose.service=llm-proxy --format '{{.ID}}'").strip()
        if not re.fullmatch(r'[0-9a-f]{12,64}',cid):
            raise RuntimeError('Expected exactly one isolated multiuser model service')
        health_code="import json,urllib.request; print(json.dumps(json.load(urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3))))"
        health=json.loads(admin(shlex.join(['docker','exec',cid,'python','-c',health_code])))
        replay_verified=(health.get('service')=='llm-proxy' and health.get('mode')=='replay')
        record('separate model service verified replay before requests',replay_verified)
        restricted_command(args.alice_host)
        restricted_command(args.bob_host)
        forwarding(args.alice_host)
        with tempfile.TemporaryDirectory(prefix='project-a-multiuser-') as tmp:
            folders = {owner: Path(tmp)/owner for owner in ('alice', 'bob')}
            for owner, folder in folders.items():
                prepare(case, folder)
                (folder/'src/dates.py').rename(folder/('src/'+owner+'_dates.py'))
            alice, bob = remote('alice', 22001), remote('bob', 22003)
            sa, sb = alice.create(str(folders['alice'])), bob.create(str(folders['bob']))
            for owner, client, sid, uid in (('alice', alice, sa, 20001), ('bob', bob, sb, 20002)):
                result = run(client, sid, case)
                record(owner + ' reads and writes own Fedora folder', result['outcome'] == 'success'
                       and (folders[owner]/'answer.txt').read_text().strip() == 'src/'+owner+'_dates.py')
                probe = ("import os,json,pathlib\n"
                         "pathlib.Path('identity.json').write_text(json.dumps({"
                         "'uid':os.getuid(),'gid':os.getgid(),'groups':os.getgroups(),"
                         "'docker_socket':pathlib.Path('/var/run/docker.sock').exists(),"
                         "'secret_env':any(k in os.environ for k in ('LLM_API_KEY','CLIENT_TOKEN','INTERNAL_TOKEN')),"
                         "'interfaces':sorted(p.name for p in pathlib.Path('/sys/class/net').iterdir())}))\n")
                (folders[owner]/'stats.py').write_text(probe + stats['fixture']['stats.py'])
                (folders[owner]/'data.csv').write_text(stats['fixture']['data.csv'])
                result = run(client, sid, stats)
                identity = json.loads((folders[owner]/'identity.json').read_text())
                record(owner + ' sandbox assigned UID/GID and isolation', result['outcome'] == 'success'
                       and identity['uid'] == identity['gid'] == uid
                       and not identity['docker_socket'] and not identity['secret_env']
                       and identity['interfaces'] == ['lo'])
            for operation in ('message','cancel','collect','release','history_get'):
                fields = {'session_id': sa}
                if operation == 'message': fields.update(text='must not run',request_id=uuid.uuid4().hex)
                denied('Bob denied Alice '+operation, lambda op=operation, kw=fields: bob.rpc(op, **kw))
            denied('Bob denied Alice event stream', lambda: list(bob.event_batch(sa)))
            denied('Bob denied Alice workspace', lambda: bob.rpc('create', request_id=uuid.uuid4().hex,
                    workspace=alice.workspace, mode='rw'), (503,), kind='transport',
                    message='Client folder disconnected or owned mount lease unavailable; reconnect the folder')
            denied('public owner injection denied', lambda: bob.rpc('create', request_id=uuid.uuid4().hex,
                    workspace=bob.workspace, mode='rw', owner='alice'), (400,))
            denied('server path denied in strict mode', lambda: bob.rpc('create', request_id=uuid.uuid4().hex,
                    workspace='/home/bebra', mode='rw'), (400,403))
            for client, own, foreign in ((alice,sa,sb),(bob,sb,sa)):
                saved={c['session_id'] for c in client.history_list()['conversations']}
                record('history belongs to authenticated principal', own in saved and foreign not in saved)
            extra_folder=Path(tmp)/'alice-second'
            prepare(case,extra_folder)
            extra=remote('alice',22002)
            extra_sid=extra.create(str(extra_folder))
            try:
                denied('Alice session quota enforced',lambda: alice.rpc('create',request_id=uuid.uuid4().hex,
                        workspace=alice.workspace,mode='rw'),(429,))
                record('Bob remains usable under Alice quota',bob.history_get(sb)['conversation']['session_id']==sb)
            finally:
                extra_workspace=extra.workspace
                extra.release(extra_sid)
                record('second Alice mount cleanup',clean(extra_workspace))
            old_workspace=alice.workspace
            alice.release(sa)
            record('release removes lease, FUSE and worker containers', clean(old_workspace))
            (folders['alice']/'answer.txt').unlink()
            ro=remote('alice',22002)
            sr=ro.create(str(folders['alice']),'ro')
            denied('read-only lease cannot be escalated',lambda: ro.rpc('create',request_id=uuid.uuid4().hex,
                    workspace=ro.workspace,mode='rw'), (503,), kind='transport',
                    message='Client folder disconnected or owned mount lease unavailable; reconnect the folder')
            run(ro,sr,case)
            ro_errors=[e.get('result',{}) for e in last_events
                       if e.get('type')=='tool_result' and e.get('tool')=='RunCommand' and e.get('outcome')=='error']
            record('read-only rejects real sandbox write',not (folders['alice']/'answer.txt').exists()
                   and any(r.get('exit_code') not in (None,0) and
                           any(text in r.get('stderr','').lower() for text in ('read-only file system','permission denied'))
                           for r in ro_errors))
            ro_workspace=ro.workspace
            ro.release(sr)
            record('read-only cleanup',clean(ro_workspace))
            lost=remote('alice',22001)
            sl=lost.create(str(folders['alice']))
            lost.process.kill();lost.process.wait(timeout=5)
            record('SSH process loss revokes and cleans mount',clean(lost.workspace))
            record('Bob survives Alice disconnect',run(bob,sb,case)['outcome']=='success')
            bob_workspace=bob.workspace
            bob.release(sb)
            record('Bob cleanup',clean(bob_workspace))
        record('all checks completed',True)
        completed=True
    except BaseException as exc:
        records.append({'check':'acceptance execution','passed':False,'error_type':type(exc).__name__})
        raise
    finally:
        for client in reversed(clients):
            try:
                client.close()
            except Exception as exc:
                records.append({'check':'final client cleanup','passed':False,'error_type':type(exc).__name__})
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps({'backend':'restricted SSH + root broker + per-UID systemd workers + FUSE + Docker',
                                          'live_model_calls':0 if replay_verified else None,'complete':completed,
                                          'passed':completed and all(r['passed'] for r in records),'checks':records},indent=2)+'\n')
    if not completed or not all(r['passed'] for r in records):
        raise SystemExit(1)


if __name__=='__main__':
    main()
