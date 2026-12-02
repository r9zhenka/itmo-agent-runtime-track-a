#!/usr/bin/env python3
"""Ten local guard checks. No Ubuntu, real SSH/Docker or provider requests.

Run from any directory. --output writes the evidence JSON; omission prints JSON.
Temporary local AF_UNIX sockets are created only inside TemporaryDirectory.
"""

import argparse
import ast
import contextlib
from datetime import datetime, timezone
import errno
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


HELPER = Path(__file__).resolve().with_name('provider_proxy_supervisor.py')
MODULE = None


def load_helper():
    ast.parse(HELPER.read_text())
    spec = importlib.util.spec_from_file_location('provider_supervisor_artifact', HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SupervisorArtifactTest(unittest.TestCase):
    def run_guard(self, path, mode):
        # This is the only real subprocess: the current local Python interpreter
        # running the isolated guard, against our own temporary socket path.
        return subprocess.run(
            [sys.executable, '-B', '-c', MODULE.REMOTE_SOCKET_GUARD, str(path), mode],
            capture_output=True, text=True, timeout=10,
        )

    def test_absent_does_not_create_socket(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'proxy.sock'
            result = self.run_guard(path, 'cleanup')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['state'], 'absent')
            self.assertFalse(path.exists())
            self.assertEqual(self.run_guard(path, 'ready').returncode, 42)

    def test_stale_owned_socket_removed_only_by_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'proxy.sock'
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(path))
            self.assertEqual(self.run_guard(path, 'ready').returncode, 42)
            self.assertTrue(path.exists())
            result = self.run_guard(path, 'cleanup')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['state'], 'removed-stale')
            self.assertFalse(path.exists())

    def test_live_owned_socket_never_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'proxy.sock'
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(path))
                server.listen(4)
                self.assertEqual(self.run_guard(path, 'cleanup').returncode, 43)
                self.assertTrue(path.exists())
                self.assertEqual(self.run_guard(path, 'ready').returncode, 0)
                self.assertTrue(path.exists())

    def test_regular_file_and_symlink_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'proxy.sock'
            path.write_text('preserve')
            self.assertEqual(self.run_guard(path, 'cleanup').returncode, 43)
            self.assertEqual(path.read_text(), 'preserve')
            link = Path(directory) / 'link.sock'
            link.symlink_to(path)
            self.assertEqual(self.run_guard(link, 'cleanup').returncode, 43)
            self.assertTrue(link.is_symlink())

    def test_symlink_directory_and_writable_parent_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            real = root / 'real'
            real.mkdir()
            linked = root / 'linked'
            linked.symlink_to(real, target_is_directory=True)
            self.assertEqual(self.run_guard(linked / 'proxy.sock', 'cleanup').returncode, 43)
            real.chmod(0o777)
            self.assertEqual(self.run_guard(real / 'proxy.sock', 'cleanup').returncode, 43)

    def test_unexpected_probe_error_never_unlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'proxy.sock'
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(path))
            probe = mock.MagicMock()
            probe.connect.side_effect = OSError(errno.EACCES, 'blocked')
            with mock.patch.object(sys, 'argv', ['guard', str(path), 'cleanup']), \
                    mock.patch('socket.socket', return_value=probe), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    exec(compile(MODULE.REMOTE_SOCKET_GUARD, '<guard>', 'exec'), {})
            self.assertEqual(error.exception.code, 43)
            self.assertTrue(path.exists())

    def test_socket_owner_must_match(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'proxy.sock'
            path.write_text('preserve')
            with mock.patch.object(sys, 'argv', ['guard', str(path), 'cleanup']), \
                    mock.patch('os.getuid', return_value=-1), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    exec(compile(MODULE.REMOTE_SOCKET_GUARD, '<guard>', 'exec'), {})
            self.assertEqual(error.exception.code, 43)
            self.assertTrue(path.exists())

    def test_dry_run_never_connects_and_keeps_exact_forwards(self):
        output = io.StringIO()
        with mock.patch.object(MODULE.subprocess, 'run', side_effect=AssertionError('no subprocess')), \
                mock.patch.object(MODULE.subprocess, 'Popen', side_effect=AssertionError('no subprocess')), \
                contextlib.redirect_stdout(output):
            self.assertEqual(MODULE.main(['--dry-run']), 0)
        plan = json.loads(output.getvalue())
        argv = plan['tunnel_argv']
        self.assertIn('/home/bebra/itmo-agent-runtime-track-a/.runtime/provider-proxy.sock:127.0.0.1:12334', argv)
        self.assertIn('127.0.0.1:17890:127.0.0.1:12334', argv)
        self.assertIn('StreamLocalBindUnlink=no', argv)
        self.assertIn('StrictHostKeyChecking=yes', argv)
        self.assertEqual(plan['refresh_argv'][-1], 'llm-proxy')

    def test_refresh_after_readiness_and_only_owned_child_cleanup(self):
        args = MODULE.arguments([])
        child = mock.MagicMock()
        child.poll.return_value = None
        calls = []

        def guard(args, mode):
            calls.append(mode)
            return True

        def refresh(args, source, repo, **kwargs):
            calls.append('refresh')
            self.assertIs(source, MODULE.REMOTE_REFRESH)
            self.assertEqual(repo, args.remote_repo)
            return subprocess.CompletedProcess([], 0)

        with mock.patch.object(MODULE, 'socket_guard', side_effect=guard), \
                mock.patch.object(MODULE.subprocess, 'Popen', return_value=child), \
                mock.patch.object(MODULE, 'remote_python', side_effect=refresh), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'must restart'):
                MODULE.supervise(args)
        self.assertEqual(calls, ['cleanup', 'ready', 'refresh'])
        child.terminate.assert_called_once_with()

    def test_existing_live_socket_refusal_never_starts_ssh(self):
        with mock.patch.object(MODULE, 'socket_guard', side_effect=RuntimeError('live socket')), \
                mock.patch.object(MODULE.subprocess, 'Popen') as start:
            with self.assertRaisesRegex(RuntimeError, 'live socket'):
                MODULE.supervise(MODULE.arguments([]))
        start.assert_not_called()


class RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed_names = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed_names.append(test._testMethodName)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='write this JSON evidence file')
    args = parser.parse_args(argv)
    global MODULE
    MODULE = load_helper()
    before_hash = hashlib.sha256(HELPER.read_bytes()).hexdigest()
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordingResult).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(SupervisorArtifactTest)
    )
    after_hash = hashlib.sha256(HELPER.read_bytes()).hexdigest()
    success = result.wasSuccessful() and result.testsRun == 10 and before_hash == after_hash
    report = {
        'status': 'PASS' if success else 'FAIL',
        'validated_at_utc': datetime.now(timezone.utc).isoformat(),
        'helper': HELPER.name,
        'helper_sha256': before_hash,
        'helper_unchanged_during_validation': before_hash == after_hash,
        'validator_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'python_version': sys.version.split()[0],
        'checks_run': result.testsRun,
        'checks_passed': len(result.passed_names),
        'failures': len(result.failures),
        'errors': len(result.errors),
        'passed_checks': result.passed_names,
        'scope': {
            'temporary_local_unix_sockets': True,
            'mocked_ssh_and_compose_orchestration': True,
            'real_ssh_invocations': 0,
            'real_docker_invocations': 0,
            'vm_changes': 0,
            'provider_requests': 0,
            'provider_credentials_read': False,
            'live_systemd_validation': False,
            'note': 'Guard semantics and orchestration order only; does not prove production handover.',
        },
    }
    text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.write_text(text)
        print(f'Validation report: {args.output}')
    else:
        print(text, end='')
    return 0 if success else 1


if __name__ == '__main__':
    raise SystemExit(main())
