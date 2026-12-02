"""Review/install an isolated multiuser broker and dedicated SSH listener.

Dry-run is the default. --apply requires root. Existing admin sshd and the live
single-user Compose project are never edited. Runtime credentials stay in0600
files and are never printed. Initial deployment uses synthetic replay only.
"""
import argparse
import base64
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile

from runtime.workspace_broker import validate_config

ROOT = Path('/opt/project-a')
ETC = Path('/etc/project-a')
STATE = Path('/var/lib/project-a')
GROUP = 'project-a-mount'
RUNTIME_SERVICE = 'project-a-multiuser-runtime.service'


def unique_pairs(items):
    value = dict(items)
    if len(value) != len(items):
        raise ValueError('Duplicate configuration field')
    return value


def root_regular(path, private=False):
    info = Path(path).lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
            or info.st_mode & (0o077 if private else 0o022)):
        raise ValueError('Unsafe root-owned installation file')
    return info


def username(profile):
    return 'pa_u' + str(profile['uid'])


def safe_directory(path, mode=0o755):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Installation path must be absolute')
    current = Path('/')
    for part in path.parts[1:]:
        current /= part
        if not current.exists() and not current.is_symlink():
            current.mkdir(mode=0o755)
        info = current.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('Installation requires root-owned, non-writable directory ancestry')
    path.chmod(mode)


def write_root(path, data, mode=0o644):
    path = Path(path)
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1:
            raise ValueError('Refuse unsafe existing installation file')
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.install-', delete=False) as temp:
        name = temp.name
        os.fchmod(temp.fileno(), mode)
        temp.write(data.encode() if isinstance(data, str) else data)
        temp.flush(); os.fsync(temp.fileno())
    os.replace(name, path)


def ssh_config(config, port):
    lines = [f'Port {port}', 'ListenAddress 0.0.0.0',
             'HostKey /etc/project-a/ssh_host_ed25519_key',
             'PidFile /run/project-a-sshd.pid', 'UsePAM yes',
             'PasswordAuthentication no', 'KbdInteractiveAuthentication no',
             'PubkeyAuthentication yes', 'PermitRootLogin no',
             'AuthorizedKeysFile /etc/project-a/authorized_keys/%u',
             'AllowUsers ' + ' '.join(username(p) for p in config['profiles']),
             'PermitTTY no', 'PermitUserRC no', 'PermitUserEnvironment no',
             'AllowAgentForwarding no', 'X11Forwarding no',
             'AllowStreamLocalForwarding no', 'GatewayPorts no',
             'MaxAuthTries 3', 'MaxSessions 1', 'MaxStartups 10:30:30',
             'LoginGraceTime 15', 'ClientAliveInterval 10', 'ClientAliveCountMax 3',
             'ForceCommand /usr/bin/python3 -I -u /opt/project-a/bin/broker-client.py']
    for profile in config['profiles']:
        lines += ['Match User ' + username(profile),
                  '    AllowTcpForwarding yes',
                  '    PermitOpen 127.0.0.1:' + str(config['gateway_port']),
                  '    PermitListen ' + ' '.join('127.0.0.1:' + str(p) for p in profile['ports'])]
    return '\n'.join(lines) + '\n'


def wrapper(module, function='main'):
    return ("import sys\nsys.dont_write_bytecode=True\nsys.path.insert(0, '/opt/project-a')\nfrom runtime." + module +
            ' import ' + function + '\nraise SystemExit(' + function + '())\n')


def service(description, command, *, runtime_dir=None, state_dir=None, group='root'):
    lines = ['[Unit]', 'Description=' + description, 'After=network.target',
             '[Service]', 'Type=exec', 'User=root', 'Group=' + group,
             'WorkingDirectory=/', 'ExecStart=' + command, 'Restart=on-failure',
             'RestartSec=3', 'KillMode=mixed', 'TimeoutStopSec=60',
             'CPUQuota=100%', 'MemoryMax=268435456', 'TasksMax=128']
    if runtime_dir:
        lines += ['RuntimeDirectory=' + runtime_dir, 'RuntimeDirectoryMode=0755']
    if state_dir:
        lines += ['StateDirectory=' + state_dir, 'StateDirectoryMode=0700']
    return '\n'.join([*lines, '[Install]', 'WantedBy=multi-user.target']) + '\n'


def runtime_service(docker):
    command = (docker + ' compose --project-name project-a-multiuser'
               ' --env-file /etc/project-a/runtime.env -f /opt/project-a/compose.yml'
               ' -f /opt/project-a/compose.limits.yml')
    return ('[Unit]\nDescription=Project A isolated multiuser runtime\n'
            'Requires=docker.service project-a-workspace-broker.service\n'
            'After=docker.service project-a-workspace-broker.service network.target\n'
            '[Service]\nType=oneshot\nRemainAfterExit=yes\nWorkingDirectory=/opt/project-a\n'
            'User=root\nGroup=root\nTimeoutStartSec=180\nTimeoutStopSec=90\n'
            'CPUQuota=100%\nMemoryMax=268435456\nTasksMax=128\n'
            'ExecStart=' + command + ' up -d --wait --wait-timeout 90\n'
            'ExecStop=' + command + ' stop --timeout 35\n'
            '[Install]\nWantedBy=multi-user.target\n')


def run(args):
    proc = subprocess.run(args, capture_output=True, text=True, timeout=300)
    if proc.returncode:
        raise RuntimeError('Installation command failed (output withheld): ' + args[0])
    return proc.stdout


def public_keys(values, owners):
    keys = {}
    for value in values:
        owner, sep, name = value.partition('=')
        if not sep or owner not in owners or owner in keys:
            raise ValueError('--key requires one configured owner=/absolute/public-key.pub')
        key_path=Path(name)
        if not key_path.is_absolute() or key_path.is_symlink():
            raise ValueError('Public key path must be absolute and not a symlink')
        info=key_path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size>16384:
            raise ValueError('Invalid public key file')
        text = key_path.read_text().strip()
        parts = text.split()
        if len(text.splitlines()) != 1 or len(parts) < 2 or parts[0] != 'ssh-ed25519':
            raise ValueError('Use one plain Ed25519 public key, without authorized_keys options')
        blob = base64.b64decode(parts[1], validate=True)
        if len(blob) != 51 or blob[:15] != b'\x00\x00\x00\x0bssh-ed25519' or int.from_bytes(blob[15:19], 'big') != 32:
            raise ValueError('Malformed Ed25519 public key blob')
        keys[owner] = ' '.join(parts[:2]) + '\n'
    if set(keys) != owners:
        raise ValueError('Every profile needs its own --key owner=public-key.pub')
    if len(set(keys.values())) != len(keys):
        raise ValueError('Each user must have a separate SSH key')
    return keys


def identities_file(path, owners):
    def unique(items):
        value = dict(items)
        if len(value) != len(items): raise ValueError('Duplicate identity')
        return value
    value = json.loads(Path(path).read_text(), object_pairs_hook=unique)
    if not isinstance(value, dict) or set(value) != owners:
        raise ValueError('Private identities must match all configured owners')
    if any(not isinstance(token, str) or not 32 <= len(token) <= 512
           or any(ord(c) < 33 or ord(c) > 126 or c == "'" for c in token)
           for token in value.values()) or len(set(value.values())) != len(value):
        raise ValueError('Use distinct random HTTP tokens of at least32 ASCII characters')
    return value


def runtime_values(path):
    value = {}
    for line in Path(path).read_text().splitlines():
        key, sep, item = line.partition('=')
        if sep: value[key] = item.strip().strip("\"'")
    return value


def require_stopped_services():
    for unit in ('project-a-multiuser-ssh.service', RUNTIME_SERVICE,
                 'project-a-workspace-broker.service'):
        result = subprocess.run(['systemctl','show','--property=ActiveState','--value',unit],
                                capture_output=True,text=True,timeout=10)
        if result.returncode or result.stdout.strip() not in ('inactive','failed'):
            raise ValueError('Before updating, stop the dedicated SSH, multiuser runtime and broker services')


def private_lock(path):
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    stream=os.fdopen(fd,'r+b')
    try:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:
            raise ValueError('Installation lock must be private root-owned regular data')
        try:
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('An installation or broker instance is still running') from None
        return stream
    except BaseException:
        stream.close()
        raise


def apply(config, keys, ssh_port, rclone, source, start_runtime, identities=None):
    if os.geteuid()!=0:
        raise ValueError('--apply requires sudo/root')
    safe_directory(STATE,0o700)
    installation_lock=private_lock(STATE/'installation.lock')
    registry_guard=None
    try:
        if (ETC/'installation.json').exists():
            require_stopped_services()
            # The broker holds this exact lock for its entire lifetime. After a
            # service-state check, pin exclusive registry authority while checking
            # active rows and replacing code. Never copy into a live worker.
            registry_guard=private_lock(STATE/'workspaces.sqlite3.lock')
        return _apply_locked(config,keys,ssh_port,rclone,source,start_runtime,identities,registry_guard)
    finally:
        if registry_guard is not None:
            registry_guard.close()
        installation_lock.close()


def _apply_locked(config, keys, ssh_port, rclone, source, start_runtime, identities=None, registry_guard=None):
    if os.geteuid() != 0:
        raise ValueError('--apply requires sudo/root')
    marker = ETC / 'installation.json'
    normalized = {**config, 'socket_gid': 0}
    config_hash = hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()
    old = None
    if marker.exists():
        root_regular(marker, private=True)
        old = json.loads(marker.read_text())
        if old.get('config_sha256') != config_hash or old.get('ssh_port') != ssh_port:
            raise ValueError('Existing installation differs; do not reassign live owner/UID/ports')
        db = STATE / 'workspaces.sqlite3'
        if db.exists():
            con = sqlite3.connect('file:' + str(db) + '?mode=ro', uri=True)
            try:
                if con.execute("SELECT count(*) FROM mounts WHERE status!='closed'").fetchone()[0]:
                    raise ValueError('Disconnect all broker workspaces before updating installation')
            finally:
                con.close()
    elif (ETC / 'workspace-broker.json').exists() or (ROOT / 'runtime').exists():
        raise ValueError('Refuse to replace an unmanaged existing /opt/project-a or broker config')
    existing_env = ETC / 'runtime.env'
    if existing_env.exists():
        root_regular(existing_env, private=True)
    if existing_env.exists() and identities is not None:
        values = runtime_values(existing_env)
        installed = json.loads(values['CLIENT_IDENTITIES_JSON'])
        if 'default' in identities: installed['default'] = values['CLIENT_TOKEN']
        if installed != identities:
            raise ValueError('Provided identities differ from installed credentials; refusing implicit rotation')
    for p in config['profiles']:
        if p['uid'] < 20000 or p['gid'] < 20000:
            raise ValueError('Dedicated application UID/GID must be >=20000')
        try:
            account = pwd.getpwuid(p['uid'])
        except KeyError:
            account = None
        try:
            named=pwd.getpwnam(username(p))
        except KeyError:
            named=None
        if named is not None and (account is None or named.pw_uid!=p['uid']):
            raise ValueError('Unix account name is already in use')
        if account is not None and (old is None or account.pw_name != username(p) or account.pw_gid != p['gid']):
            raise ValueError('UID belongs to an unmanaged account')
        try:
            group = grp.getgrgid(p['gid'])
        except KeyError:
            group = None
        try:
            named_group=grp.getgrnam(username(p))
        except KeyError:
            named_group=None
        if named_group is not None and (group is None or named_group.gr_gid!=p['gid']):
            raise ValueError('Unix group name is already in use')
        if group is not None and (old is None or group.gr_name != username(p)):
            raise ValueError('GID belongs to an unmanaged group')
    for directory, mode in ((ETC,0o755),(ETC/'authorized_keys',0o755),(ETC/'clients',0o700),
                            (STATE,0o700),(ROOT,0o755),(ROOT/'bin',0o755),
                            (Path(config['workspace_root']),0o711),(Path('/var/empty/project-a'),0o755)):
        safe_directory(directory, mode)
    write_root(marker, json.dumps({'config_sha256':config_hash,'ssh_port':ssh_port}, indent=2)+'\n',0o600)
    try:
        broker_group = grp.getgrnam(GROUP)
    except KeyError:
        run(['groupadd','--system',GROUP]); broker_group = grp.getgrnam(GROUP)
    config['socket_gid'] = broker_group.gr_gid
    for p in config['profiles']:
        name = username(p)
        try:
            pwd.getpwuid(p['uid'])
        except KeyError:
            try:
                grp.getgrgid(p['gid'])
            except KeyError:
                run(['groupadd','--gid',str(p['gid']),name])
            run(['useradd','--uid',str(p['uid']),'--gid',str(p['gid']),
                 '--no-create-home','--home-dir','/var/empty/project-a','--shell','/bin/sh',
                 '--password','*',name])
        run(['usermod','--groups',GROUP,name])
        write_root(ETC/'authorized_keys'/name, keys[p['owner']])
        bounds=f"CPUQuota={p['cpu_percent']}%\nMemoryMax={p['memory_bytes']}\nTasksMax={p['tasks_max']}\n"
        write_root(Path('/etc/systemd/system')/f"project-a-user-{p['uid']}.slice", '[Unit]\nDescription=Project A mount workers\n[Slice]\n'+bounds)
        # PAM-created SSH sessions use the standard user slice, separately
        # bounded from mount workers and Docker command cgroups.
        dropin=Path('/etc/systemd/system')/f"user-{p['uid']}.slice.d"
        safe_directory(dropin)
        write_root(dropin/'50-project-a.conf', '[Slice]\nCPUQuota=50%\nMemoryMax=201326592\nTasksMax=32\n')
    from runtime.workspace_broker import validate_accounts
    validate_accounts(config['profiles'])
    # Only trusted source is installed; private env, histories, workspaces and SSH
    # keys are never copied from the developer checkout.
    for folder in ('runtime','baf'):
        target=ROOT/folder; safe_directory(target)
        for file in (source/folder).rglob('*'):
            if '__pycache__' in file.parts or file.suffix=='.pyc': continue
            if file.is_symlink(): raise ValueError('Refuse source symlinks')
            dest=target/file.relative_to(source/folder)
            if file.is_dir(): safe_directory(dest)
            elif file.is_file() and ((folder=='runtime' and file.suffix=='.py') or (folder=='baf' and file.suffix in ('.py','.json','.jsonl'))):
                write_root(dest,file.read_bytes())
    for name in ('Dockerfile','sandbox.Dockerfile'):
        write_root(ROOT/name,(source/name).read_bytes())
    write_root(ROOT/'compose.yml',(source/'docker-compose.yml').read_bytes())
    bounded_services = ('gateway','harness','llm-proxy','sandbox-manager','sandbox-watchdog')
    override='services:\n'+''.join('  '+name+':\n    mem_limit: 256m\n    cpus: 0.5\n    pids_limit: 128\n' for name in bounded_services)
    write_root(ROOT/'compose.limits.yml',override)
    write_root(ROOT/'.dockerignore', 'bin/\n__pycache__/\n*.pyc\n')
    write_root(ROOT/'bin/broker-client.py',wrapper('broker_client'))
    write_root(ROOT/'bin/broker-worker.py',wrapper('workspace_broker','worker_main'))
    write_root(ROOT/'bin/workspace-broker.py',wrapper('workspace_broker'))
    rclone=Path(rclone).resolve(strict=True)
    if subprocess.check_output([str(rclone),'version'],text=True).splitlines()[0]!='rclone v1.68.2':
        raise ValueError('Pinned rclone1.68.2 is required')
    write_root(ROOT/'bin/rclone',rclone.read_bytes(),0o755)
    write_root(ETC/'workspace-broker.json',json.dumps(config,indent=2)+'\n',0o600)
    hostkey=ETC/'ssh_host_ed25519_key'
    if not hostkey.exists(): run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(hostkey)])
    write_root(ETC/'sshd_config',ssh_config(config,ssh_port))
    fuse=Path('/etc/fuse.conf')
    text=fuse.read_text() if fuse.exists() else ''
    if 'user_allow_other' not in [line.strip() for line in text.splitlines() if not line.lstrip().startswith('#')]:
        write_root(fuse,text.rstrip()+'\nuser_allow_other\n')
    sshd=shutil.which('sshd')
    if not sshd: raise ValueError('Install openssh-server before applying')
    safe_directory('/run/sshd')
    run([sshd,'-t','-f',str(ETC/'sshd_config')])
    units=Path('/etc/systemd/system')
    write_root(units/'project-a-workspace-broker.service',service('Project A workspace broker',
               '/usr/bin/python3 -I -u /opt/project-a/bin/workspace-broker.py',runtime_dir='project-a',state_dir='project-a'))
    write_root(units/'project-a-multiuser-ssh.service',service('Project A restricted SSH',sshd+' -D -e -f /etc/project-a/sshd_config'))
    env_path=ETC/'runtime.env'
    if not env_path.exists():
        provided = identities or {p['owner']:secrets.token_urlsafe(32) for p in config['profiles']}
        identities={name:token for name,token in provided.items() if name!='default'}
        default_token=provided.get('default') or secrets.token_urlsafe(32)
        values={'CLIENT_TOKEN':default_token,'INTERNAL_TOKEN':secrets.token_urlsafe(32),
                'CLIENT_IDENTITIES_JSON':json.dumps(identities),'WORKSPACE_ROOT':config['workspace_root'],
                'MULTIUSER_MODE':'1','TENANT_LIMITS_JSON':json.dumps({p['owner']:{} for p in config['profiles']}),
                'TENANT_GLOBAL_RUN_LIMIT':'4','TENANT_HTTP_REQUEST_LIMIT':'4','ALLOW_LOCAL_RW':'0','GATEWAY_BIND':'127.0.0.1',
                'GATEWAY_PORT':str(config['gateway_port']),'SERVICE_IMAGE':'project-a-multiuser:dev','SANDBOX_IMAGE':'project-a-multiuser-sandbox:dev',
                'INSTANCE_ID':'project-a-multiuser','LLM_MODE':'replay','LLM_API_KEY':'','HARNESS_POLICY':'baseline'}
        write_root(env_path,''.join(k+"='"+v+"'\n" for k,v in values.items()),0o600)
    saved = runtime_values(env_path)
    identities = json.loads(saved['CLIENT_IDENTITIES_JSON'])
    default_token = saved['CLIENT_TOKEN']
    for p in config['profiles']:
        private={'owner':p['owner'],'ssh_user':username(p),'ssh_port':ssh_port,
                 'gateway_port':config['gateway_port'],'reverse_ports':p['ports'],
                 'client_token':default_token if p['owner']=='default' else identities[p['owner']]}
        write_root(ETC/'clients'/(username(p)+'.json'),json.dumps(private,indent=2)+'\n',0o600)
    run(['systemctl','daemon-reload'])
    if registry_guard is not None:
        registry_guard.close()  # New broker must acquire its lifetime lock itself.
    run(['systemctl','enable','project-a-workspace-broker.service','project-a-multiuser-ssh.service'])
    run(['systemctl','restart','project-a-workspace-broker.service','project-a-multiuser-ssh.service'])
    if start_runtime:
        docker = shutil.which('docker')
        if not docker:
            raise ValueError('Install Docker and Compose before starting runtime')
        command=[docker,'compose','--project-name','project-a-multiuser','--env-file',str(env_path),'-f',str(ROOT/'compose.yml'),'-f',str(ROOT/'compose.limits.yml')]
        run(command+['build'])
        write_root(units/RUNTIME_SERVICE,runtime_service(docker))
        run(['systemctl','daemon-reload'])
        run(['systemctl','enable',RUNTIME_SERVICE])
        run(['systemctl','restart',RUNTIME_SERVICE])
    return {'applied':True,'ssh_port':ssh_port,'gateway_port':config['gateway_port'],
            'profile_count':len(config['profiles']),'runtime_started':start_runtime,
            'private_client_configs':'/etc/project-a/clients/','secret_values_returned':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--key',action='append',default=[],help='owner=/path/to/ed25519.pub (one per profile)')
    parser.add_argument('--ssh-port',type=int,default=2222)
    parser.add_argument('--rclone',default=str(Path.home()/'.local/bin/rclone'))
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--identities',type=Path,help='Optional private owner->HTTP-token JSON; never printed or committed')
    parser.add_argument('--start-runtime',action='store_true',help='Start a separate replay Compose project on the broker gateway port')
    args=parser.parse_args()
    config=validate_config(json.loads(args.config.read_text(), object_pairs_hook=unique_pairs))
    if config['installed_root']!=str(ROOT): parser.error('This installer uses the fixed /opt/project-a path')
    if (not 1024<=args.ssh_port<=65535 or args.ssh_port==config['gateway_port']
            or args.ssh_port==18080 or config['gateway_port']==18080):
        parser.error('Dedicated SSH/gateway ports must not use legacy admin22/main18080')
    if any(not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',p['owner']) for p in config['profiles']): parser.error('Installer owner names must be safe ASCII identities')
    if any(args.ssh_port in p['ports'] or config['gateway_port'] in p['ports'] or 18080 in p['ports'] for p in config['profiles']): parser.error('SSH/gateway/export ports must be distinct')
    keys=public_keys(args.key,{p['owner'] for p in config['profiles']}) if args.apply or args.key else None
    private = identities_file(args.identities,{p['owner'] for p in config['profiles']}) if args.identities else None
    if args.apply:
        result=apply(config,keys,args.ssh_port,args.rclone,Path(__file__).resolve().parents[1],args.start_runtime,private)
    else:
        result={'applied':False,'config':config,'ssh_port':args.ssh_port,'dedicated_sshd':ssh_config(config,args.ssh_port),
                'root_required':True,'existing_admin_sshd_modified':False,'runtime_replay_only':True,
                'keys_validated':keys is not None,'private_identities_validated':private is not None,'source':str(Path(__file__).resolve().parents[1])}
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
