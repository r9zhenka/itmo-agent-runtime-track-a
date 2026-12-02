"""Installer plan checks: fixtures only, never create users/services/listeners."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import install_multiuser as installer
from runtime.workspace_broker import validate_config


def config():
    return {"v": 1, "workspace_root": "/var/lib/project-a/workspaces", "gateway_port": 18081,
            "profiles": [{"uid": uid, "gid": uid, "owner": owner, "ports": [port],
                          "modes": ["ro", "rw"], "max_mounts": 1, "cpu_percent": 75,
                          "memory_bytes": 268435456, "tasks_max": 32}
                         for uid, owner, port in ((22001, "alice", 23001), (22002, "bob", 23002))]}


def key_blob(char):
    return 'ssh-ed25519 ' + base64.b64encode(b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20' + char * 32).decode() + ' fixture\n'


class InstallerTests(unittest.TestCase):
    def invoke(self, value, *args, raw=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'profiles.json'
            path.write_text(value if raw else json.dumps(value))
            output = io.StringIO()
            with patch('sys.argv', ['install_multiuser', '--config', str(path), *args]), redirect_stdout(output), redirect_stderr(io.StringIO()):
                installer.main()
            return json.loads(output.getvalue())

    def test_default_is_reviewable_dry_plan_and_never_calls_apply(self):
        with patch.object(installer, 'apply', side_effect=AssertionError('host mutation')):
            result = self.invoke(config())
        self.assertFalse(result['applied'])
        self.assertTrue(result['root_required'])
        self.assertFalse(result['existing_admin_sshd_modified'])
        self.assertEqual(result['ssh_port'], 2222)
        self.assertEqual(result['config']['gateway_port'], 18081)
        self.assertTrue(result['runtime_replay_only'])
        self.assertFalse(result['keys_validated'])
        self.assertNotIn('client_token', json.dumps(result))
        self.assertNotIn('INTERNAL_TOKEN', json.dumps(result))

    def test_ssh_restrictions_and_per_user_port_scopes(self):
        result = self.invoke(config())
        text = result['dedicated_sshd']
        for line in ('PasswordAuthentication no', 'KbdInteractiveAuthentication no',
                     'PermitRootLogin no', 'PermitTTY no', 'PermitUserRC no',
                     'PermitUserEnvironment no', 'AllowAgentForwarding no',
                     'X11Forwarding no', 'AllowStreamLocalForwarding no', 'GatewayPorts no',
                     'ForceCommand /usr/bin/python3 -I -u /opt/project-a/bin/broker-client.py'):
            self.assertIn(line + '\n', text)
        alice = text.split('Match User pa_u22001\n', 1)[1].split('Match User ', 1)[0]
        bob = text.split('Match User pa_u22002\n', 1)[1]
        for section, own, other in ((alice,23001,23002), (bob,23002,23001)):
            self.assertIn('PermitOpen 127.0.0.1:18081\n', section)
            self.assertIn(f'PermitListen 127.0.0.1:{own}\n', section)
            self.assertNotIn(str(other), section)
            self.assertNotIn('*', section)
        self.assertIn('AllowUsers pa_u22001 pa_u22002\n', text)
        self.assertNotIn('Port 22\n', text)

    def test_duplicate_owner_uid_gid_or_reverse_port_rejected(self):
        for field in ('owner', 'uid', 'gid', 'ports'):
            value = config()
            value['profiles'][1][field] = copy.deepcopy(value['profiles'][0][field])
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.invoke(value)

    def test_owner_injection_and_overlapping_listener_ports_rejected(self):
        bad_owner = config()
        bad_owner['profiles'][0]['owner'] = 'alice\nMatch All'
        with self.assertRaises((ValueError, SystemExit)):
            self.invoke(bad_owner)
        for ssh in (22, 18080, 18081, 23001):
            with self.subTest(ssh=ssh), self.assertRaises(SystemExit):
                self.invoke(config(), '--ssh-port', str(ssh))
        value = config()
        value['profiles'][0]['ports'] = [18081]
        with self.assertRaises(SystemExit):
            self.invoke(value)

    def test_legacy_gateway_and_reverse_port_are_never_reused(self):
        for placement in ('gateway', 'reverse'):
            value = config()
            if placement == 'gateway':
                value['gateway_port'] = 18080
            else:
                value['profiles'][0]['ports'] = [18080]
            with self.subTest(placement=placement), self.assertRaises(SystemExit):
                self.invoke(value)

    def test_private_identities_validate_without_printing_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private.json'
            value = {'alice': 'alice-synthetic-' + 'a' * 32, 'bob': 'bob-synthetic-' + 'b' * 32}
            path.write_text(json.dumps(value))
            path.chmod(0o600)
            result = self.invoke(config(), '--identities', str(path))
            self.assertTrue(result['private_identities_validated'])
            for token in value.values():
                self.assertNotIn(token, json.dumps(result))
            invalid = ({'alice': value['alice']}, {'alice': value['alice'], 'bob': value['alice']},
                       {'alice': 'short', 'bob': value['bob']},
                       {'alice': "'" + 'a' * 40, 'bob': value['bob']},
                       {'alice': 'a' * 32 + '\n', 'bob': value['bob']})
            for item in invalid:
                path.write_text(json.dumps(item))
                with self.subTest(item=item), self.assertRaises(ValueError):
                    installer.identities_file(path, {'alice', 'bob'})
            path.write_text('{"alice":"' + value['alice'] + '","alice":"' + value['alice'] + '","bob":"' + value['bob'] + '"}')
            with self.assertRaises(ValueError):
                installer.identities_file(path, {'alice', 'bob'})

    def test_duplicate_json_keys_rejected_before_plan(self):
        raw = json.dumps(config()).replace('"v": 1', '"v": 1, "v": 1', 1)
        with self.assertRaises(ValueError):
            self.invoke(raw, raw=True)

    def test_distinct_plain_ed25519_keys_and_no_key_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            alice, bob = Path(tmp) / 'alice.pub', Path(tmp) / 'bob.pub'
            alice.write_text(key_blob(b'a'))
            bob.write_text(key_blob(b'b'))
            result = self.invoke(config(), '--key', 'alice=' + str(alice), '--key', 'bob=' + str(bob))
            self.assertTrue(result['keys_validated'])
            self.assertNotIn(base64.b64encode(b'a' * 32).decode(), json.dumps(result))
            for values in (['alice=' + str(alice)],
                           ['alice=' + str(alice), 'bob=' + str(alice)],
                           ['alice=' + str(alice), 'alice=' + str(bob)],
                           ['mallory=' + str(alice), 'bob=' + str(bob)]):
                with self.subTest(values=values), self.assertRaises(ValueError):
                    installer.public_keys(values, {'alice', 'bob'})
            for bad in ('command="sh" ' + key_blob(b'a'),
                        'ssh-rsa ' + key_blob(b'a').split()[1],
                        'ssh-ed25519 ***', 'ssh-ed25519 YQ==',
                        key_blob(b'a') + key_blob(b'b')):
                alice.write_text(bad)
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    installer.public_keys(['alice=' + str(alice)], {'alice'})

    def test_apply_requires_root_before_any_host_action(self):
        with patch.object(installer.os, 'geteuid', return_value=1000), \
                patch.object(installer, 'run', side_effect=AssertionError('host mutation')), \
                patch.object(installer, 'safe_directory', side_effect=AssertionError('host mutation')):
            with self.assertRaisesRegex(ValueError, 'root'):
                installer.apply(validate_config(config()), {}, 2222, '/irrelevant', Path('/irrelevant'), False)

    def test_update_requires_all_dedicated_services_stopped_before_copy(self):
        from types import SimpleNamespace
        for state in ('active','activating','deactivating','unknown',''):
            with self.subTest(state=state), patch.object(installer.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=state)):
                with self.assertRaisesRegex(ValueError,'stop'):
                    installer.require_stopped_services()
        with patch.object(installer.subprocess,'run',side_effect=[SimpleNamespace(returncode=0,stdout=value) for value in ('inactive','inactive','failed')]) as run:
            installer.require_stopped_services()
        self.assertEqual(run.call_count,3)
        self.assertEqual([call.args[0][-1] for call in run.call_args_list],
                         ['project-a-multiuser-ssh.service',installer.RUNTIME_SERVICE,'project-a-workspace-broker.service'])

    def test_boot_runtime_uses_separate_project_without_rebuild_or_inline_secrets(self):
        text=installer.runtime_service('/usr/bin/docker')
        self.assertIn('Requires=docker.service project-a-workspace-broker.service', text)
        self.assertIn('RemainAfterExit=yes', text)
        self.assertIn('--project-name project-a-multiuser', text)
        self.assertIn('--env-file /etc/project-a/runtime.env', text)
        self.assertIn(' up -d --wait --wait-timeout 90', text)
        self.assertIn(' stop --timeout 35', text)
        self.assertNotIn(' build', text)
        self.assertNotIn('CLIENT_TOKEN=', text)
        self.assertNotIn(' down', text)

    def test_installed_wrapper_uses_isolated_interpreter_and_fixed_root(self):
        wrapper = installer.wrapper('broker_client')
        self.assertIn("sys.path.insert(0, '/opt/project-a')", wrapper)
        self.assertNotIn('cwd', wrapper)
        text = installer.service('fixture', '/usr/bin/python3 -I -u /opt/project-a/bin/broker-worker.py')
        self.assertIn('User=root\n', text)
        self.assertIn('WorkingDirectory=/\n', text)
        self.assertIn('CPUQuota=100%\n', text)
        self.assertIn('MemoryMax=268435456\n', text)
        self.assertIn('TasksMax=128\n', text)


if __name__ == '__main__':
    unittest.main()
