#!/usr/bin/env python3
"""Operator artifact: supervise the existing Fedora -> Ubuntu proxy forwards.

No provider credentials are read. Run only after an operator has handed over the
old tunnel. systemd --user owns retries; this process owns only its SSH child.
"""

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time


# Run as the SSH account, never sudo. Messages intentionally contain no config.
REMOTE_SOCKET_GUARD = r"""
import errno
import json
import os
import socket
import stat
import sys


def fail(reason):
    print(json.dumps({'state': 'refused', 'reason': reason}), flush=True)
    raise SystemExit(43)


def identity(info):
    return (info.st_dev, info.st_ino, info.st_uid, stat.S_IFMT(info.st_mode))


def main():
    path, mode = sys.argv[1:]
    if mode not in ('cleanup', 'ready') or not path.startswith('/'):
        fail('invalid arguments')
    parts = path.split('/')[1:]
    if not parts or any(part in ('', '.', '..') for part in parts):
        fail('noncanonical socket path')
    directory = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            next_directory = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=directory,
            )
            os.close(directory)
            directory = next_directory
        parent = os.fstat(directory)
        if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
            fail('socket directory must be owned and not group/world writable')
        name = parts[-1]
        try:
            before = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            print(json.dumps({'state': 'absent'}), flush=True)
            return 0 if mode == 'cleanup' else 42
        if not stat.S_ISSOCK(before.st_mode) or before.st_uid != os.getuid():
            fail('path is not an owned nonsymlink socket')
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe.settimeout(2)
        try:
            probe.connect(path)
        except OSError as exc:
            # No other errno, including timeout/permission/ENOENT, permits unlink.
            if exc.errno != errno.ECONNREFUSED:
                fail('socket probe did not return ECONNREFUSED')
            after = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if identity(after) != identity(before):
                fail('socket identity changed during probe')
            if mode == 'ready':
                print(json.dumps({'state': 'not-ready'}), flush=True)
                return 42
            os.unlink(name, dir_fd=directory)
            print(json.dumps({'state': 'removed-stale'}), flush=True)
            return 0
        else:
            after = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if identity(after) != identity(before):
                fail('socket identity changed during probe')
            if mode == 'cleanup':
                fail('live socket exists; operator handover required')
            print(json.dumps({'state': 'ready'}), flush=True)
            return 0
        finally:
            probe.close()
    finally:
        os.close(directory)


try:
    raise SystemExit(main())
except (OSError, ValueError):
    fail('socket guard failed closed')
"""

REMOTE_REFRESH = r"""
import os
import subprocess
import sys
os.chdir(sys.argv[1])
raise SystemExit(subprocess.run([
    'docker', 'compose', 'up', '--no-deps', '--force-recreate', '-d',
    '--wait', '--wait-timeout', '90', 'llm-proxy',
], stdin=subprocess.DEVNULL).returncode)
"""


class StopRequested(Exception):
    pass


def absolute_path(value):
    if (not value.startswith('/') or any(ord(char) < 32 for char in value)
            or '\x7f' in value or any(part in ('', '.', '..') for part in value.split('/')[1:])):
        raise argparse.ArgumentTypeError('use a canonical absolute path')
    return value


def port(value):
    number = int(value)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError('port must be between 1 and 65535')
    return number


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ssh-host', default='project-a-ubuntu')
    parser.add_argument('--ssh-config', type=absolute_path, default='/home/r9zhenka/.ssh/config')
    parser.add_argument('--remote-repo', type=absolute_path,
                        default='/home/bebra/itmo-agent-runtime-track-a')
    parser.add_argument('--remote-socket', type=absolute_path,
                        default='/home/bebra/itmo-agent-runtime-track-a/.runtime/provider-proxy.sock')
    parser.add_argument('--local-proxy-port', type=port, default=12334)
    parser.add_argument('--remote-tcp-port', type=port, default=17890)
    parser.add_argument('--dry-run', action='store_true', help='print the plan; make no connections')
    args = parser.parse_args(argv)
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]*', args.ssh_host):
        parser.error('invalid SSH host alias')
    if ':' in args.remote_socket:
        parser.error('socket path cannot contain a forwarding separator')
    return args


def ssh_base(args):
    return [
        'ssh', '-F', args.ssh_config, '-T',
        '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15',
        '-o', 'ServerAliveCountMax=3', '-o', 'ExitOnForwardFailure=yes',
        '-o', 'ControlMaster=no', '-o', 'ControlPath=none',
        '-o', 'StreamLocalBindUnlink=no',
    ]


def tunnel_argv(args):
    return ssh_base(args) + [
        '-N', '-R', f'{args.remote_socket}:127.0.0.1:{args.local_proxy_port}',
        '-R', f'127.0.0.1:{args.remote_tcp_port}:127.0.0.1:{args.local_proxy_port}',
        args.ssh_host,
    ]


def remote_python(args, source, *parameters, timeout=30, capture=False):
    # SSH itself invokes a remote shell. Quote every remote token; no local shell.
    command = shlex.join(['python3', '-c', source, *parameters])
    return subprocess.run(
        ssh_base(args) + [args.ssh_host, command], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None, text=True, timeout=timeout,
        check=False,
    )


def socket_guard(args, mode):
    result = remote_python(args, REMOTE_SOCKET_GUARD, args.remote_socket, mode, capture=True)
    try:
        payload = json.loads(result.stdout)
    except (ValueError, TypeError):
        raise RuntimeError('remote socket guard returned no valid status') from None
    if result.returncode == 0:
        expected = ('absent', 'removed-stale') if mode == 'cleanup' else ('ready',)
        if payload.get('state') not in expected:
            raise RuntimeError('remote socket guard returned an unexpected status')
        return True
    if result.returncode == 42 and mode == 'ready':
        return False
    raise RuntimeError('remote socket guard refused access or handover')


def stop_child(child):
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def supervise(args):
    child = None
    try:
        socket_guard(args, 'cleanup')
        child = subprocess.Popen(tunnel_argv(args), stdin=subprocess.DEVNULL)
        deadline = time.monotonic() + 45
        while True:
            if child.poll() is not None:
                raise RuntimeError('SSH forwarding exited before readiness')
            if socket_guard(args, 'ready'):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError('SSH Unix forward readiness deadline exceeded')
            time.sleep(1)
        if child.poll() is not None:
            raise RuntimeError('SSH forwarding exited before proxy refresh')
        # Compose binds the socket FILE. Recreate only its consumer to pick up
        # the new inode; no build, dependency restart, model or .env mutation.
        refresh = remote_python(args, REMOTE_REFRESH, args.remote_repo, timeout=120)
        if refresh.returncode != 0:
            raise RuntimeError('llm-proxy refresh failed')
        if child.poll() is not None:
            raise RuntimeError('SSH forwarding exited during proxy refresh')
        print('Provider forwards ready; llm-proxy recreated and healthy.', flush=True)
        child.wait()
        # Even a spontaneous SSH exit 0 must restart under Restart=on-failure.
        raise RuntimeError('SSH forwarding exited; supervisor must restart')
    finally:
        stop_child(child)


def main(argv=None):
    args = arguments(argv)
    if args.dry_run:
        print(json.dumps({
            'tunnel_argv': tunnel_argv(args),
            'remote_repo': args.remote_repo,
            'readiness': 'owned Unix socket AF_UNIX connect; no HTTP payload',
            'refresh_argv': ['docker', 'compose', 'up', '--no-deps', '--force-recreate',
                             '-d', '--wait', '--wait-timeout', '90', 'llm-proxy'],
        }, indent=2))
        return 0

    def stop(signum, frame):
        raise StopRequested()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        supervise(args)
    except StopRequested:
        print('Provider supervisor stopped; owned SSH child closed.', flush=True)
        return 0
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f'Provider supervisor: {exc}', file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
