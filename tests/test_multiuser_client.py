import contextlib
import io
import unittest
from unittest.mock import Mock, patch

from client.__main__ import main
from client.remote import RemoteClient, ssh_command
from runtime.common import Fault
from runtime.contracts import CLIENT, SANDBOX, validate


class MultiuserClientTests(unittest.TestCase):
    def test_restricted_ssh_uses_fixed_installed_helper_not_repository_command(self):
        args = ssh_command('tenant-alice', '/ignored/$(bad)', 2222, 18080,
                           30001, 30002, 22001, multiuser=True)
        self.assertEqual(args[-1], 'exec /usr/bin/python3 -I -u /opt/project-a/bin/broker-client.py')
        self.assertNotIn('/ignored', ' '.join(args))
        self.assertIn('127.0.0.1:22001:127.0.0.1:30002', args)
        self.assertIn('StrictHostKeyChecking=yes', args)

    def test_strict_client_requires_an_assigned_reverse_port_before_export(self):
        for port in (None, 0, 22, True, 65536):
            with self.subTest(port=port), self.assertRaises(ValueError):
                RemoteClient('token', 'tenant-alice', multiuser=True, reverse_port=port)
        client = RemoteClient('token', 'tenant-alice', multiuser=True, reverse_port=22001)
        self.assertIsNone(client.server_repo)
        self.assertEqual(client.ssh_port, 2222)
        self.assertEqual(client.gateway_port, 18081)
        client.close()

    def test_strict_gui_passes_broker_options_without_server_repository(self):
        with patch('client.desktop.launch') as launch:
            code = main(['--token', 'token', 'gui', '--ssh-host', 'tenant-alice',
                         '--ssh-port', '2222', '--multiuser', '--remote-export-port', '22001'])
        self.assertEqual(code, 0)
        options = launch.call_args.kwargs['remote']
        self.assertTrue(options['multiuser'])
        self.assertEqual(options['reverse_port'], 22001)
        self.assertIsNone(options['server_repo'])

    def test_strict_mount_can_send_and_release_without_repository_access(self):
        client = Mock(last_error=None, server='http://127.0.0.1:30001',
                      workspace='remote-' + 'a' * 32)
        client.create.return_value = 'session'
        client.send.return_value = 'run'
        client.watch.return_value = [{'type': 'result', 'outcome': 'success'}]
        with patch('client.remote.RemoteClient', return_value=client) as factory, contextlib.redirect_stdout(io.StringIO()):
            code = main(['--token', 'token', 'mount', '--folder', '/tmp', '--ssh-host', 'tenant-alice',
                         '--multiuser', '--remote-export-port', '22001', '--text', 'hello'])
        self.assertEqual(code, 0)
        self.assertEqual(factory.call_args.kwargs, {'multiuser': True, 'reverse_port': 22001})
        client.close.assert_called_once()

    def test_missing_strict_connection_configuration_fails_before_gui(self):
        with patch('client.desktop.launch') as launch, contextlib.redirect_stderr(io.StringIO()):
            code = main(['gui', '--multiuser', '--ssh-host', 'tenant-alice'])
        self.assertEqual(code, 1)
        launch.assert_not_called()

    def test_owner_is_internal_only_and_validated(self):
        body = {'v': 0, 'op': 'provision', 'session_id': 's',
                'workspace': 'remote-' + 'a' * 32, 'mode': 'rw', 'owner': 'alice'}
        validate(body, SANDBOX['provision'])
        with self.assertRaises(Fault):
            validate({**body, 'owner': 123}, SANDBOX['provision'])
        with self.assertRaises(Fault):
            validate({'v': 0, 'op': 'create', 'request_id': 'r', 'workspace': body['workspace'],
                      'mode': 'rw', 'owner': 'alice'}, CLIENT['create'])
