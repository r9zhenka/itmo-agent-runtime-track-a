"""Safety and observation checks; these tests never invoke Docker or live models."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from runtime.common import Fault
from runtime.history import HistoryStore
from scripts.check_history import (QUESTION, check_history, history_volume, main,
                                   secondary_token, verify_archive)


class ArchiveClient:
    """Data-only acceptance-flow double, not an execution/isolation backend."""
    def __init__(self, state, owner):
        self.state, self.owner, self.active = state, owner, set()

    def create(self, workspace):
        sid = self.owner + '-' + workspace
        self.state['store'].create(sid, self.owner, workspace, 'rw')
        self.active.add(sid)
        return sid

    def send(self, sid, text):
        if sid not in self.active:
            raise Fault('auth', 'Session unavailable', 403)
        self.state['store'].begin(sid, 'run', text)
        return 'run'

    def watch(self, sid, run, timeout):
        self.state['store'].finish(sid, run, 'success', 'synthetic answer')
        return iter([{'type': 'model', 'provider': 'synthetic-replay'},
                     {'type': 'result', 'run_id': run, 'outcome': 'success', 'text': 'synthetic answer'}])

    def release(self, sid):
        self.state['store'].release(sid)

    def history_list(self, limit=30, before=None):
        return self.state['store'].list(self.owner, limit, before)

    def history_get(self, sid, after=0, limit=100):
        return self.state['store'].get(self.owner, sid, after, limit)

    def rpc(self, op, **args):
        if 'owner' in args:
            raise Fault('validation', 'Unknown field', 400)
        raise AssertionError('Unexpected fake RPC')


class HistoryAcceptanceTests(unittest.TestCase):
    def test_main_refuses_normal_project_before_docker_or_controller_commands(self):
        engine = Mock()
        with patch('scripts.check_history.Docker', return_value=engine), \
             patch('scripts.check_history.subprocess.run') as restart, \
             patch('scripts.check_history.subprocess.check_output') as probe, \
             patch('scripts.check_history.Client') as client, \
             patch('scripts.check_history.save_report') as save, \
             patch('sys.argv', ['check_history', '--project', 'project-a-cp1']):
            with self.assertRaisesRegex(ValueError, 'Only a check-all'):
                main()
        engine.request.assert_not_called()
        probe.assert_not_called()
        restart.assert_not_called()
        client.assert_not_called()
        self.assertFalse(save.call_args.args[1]['passed'])

    def test_missing_marker_refuses_before_any_docker_mutation(self):
        with tempfile.TemporaryDirectory(prefix='.project-a-check-') as tmp:
            engine = Mock()
            with patch('scripts.check_history.Path.cwd', return_value=Path(tmp)), \
                 patch('scripts.check_history.Docker', return_value=engine), \
                 patch('scripts.check_history.subprocess.run') as restart, \
                 patch('scripts.check_history.save_report'), \
                 patch('sys.argv', ['check_history', '--project', 'project-a-check-123456789abc']):
                with self.assertRaisesRegex(ValueError, 'ownership marker'):
                    main()
            engine.request.assert_not_called()
            restart.assert_not_called()

    def test_actual_live_proxy_refuses_before_client_creation_or_restart(self):
        with patch('scripts.check_history.owned_services', return_value=({}, Path('/tmp'))), \
             patch('scripts.check_history.subprocess.check_output', return_value='live\n'), \
             patch('scripts.check_history.subprocess.run') as restart, \
             patch('scripts.check_history.Client') as client, \
             patch('scripts.check_history.save_report'), \
             patch('sys.argv', ['check_history', '--project', 'project-a-check-123456789abc']):
            with self.assertRaisesRegex(ValueError, 'actual replay'):
                main()
        client.assert_not_called()
        restart.assert_not_called()

    def test_only_owned_named_volume_is_persistence_evidence(self):
        project = 'project-a-check-123456789abc'
        mounted = {'Mounts': [{'Destination': '/data', 'Type': 'volume', 'RW': True, 'Name': project + '_history'}]}
        volume = {'Labels': {'com.docker.compose.project': project, 'com.docker.compose.volume': 'history'}}
        engine = Mock()
        engine.request.side_effect = [mounted, volume]
        self.assertEqual(history_volume(engine, 'harness', project), project + '_history')
        for change in ({'Type': 'bind'}, {'RW': False}, {'Name': 'production_history'}):
            engine.request.reset_mock()
            engine.request.side_effect = [{"Mounts": [{**mounted['Mounts'][0], **change}]}]
            with self.subTest(change=change), self.assertRaises(ValueError):
                history_volume(engine, 'harness', project)
            self.assertEqual(engine.request.call_count, 1)
        engine.request.side_effect = [mounted, {'Labels': {'com.docker.compose.project': 'production'}}]
        with self.assertRaisesRegex(ValueError, 'ownership'):
            history_volume(engine, 'harness', project)

    def test_secondary_identity_cannot_silently_share_default_token(self):
        for extra in ('', '{}', '[]', json.dumps({'bob': 'same'})):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                secondary_token({'CLIENT_TOKEN': 'same', 'CLIENT_IDENTITIES_JSON': extra})
        self.assertEqual(secondary_token({'CLIENT_TOKEN': 'same',
                         'CLIENT_IDENTITIES_JSON': json.dumps({'bob': 'different'})}), 'different')

    def test_flow_verifies_data_after_real_sqlite_reopen_and_both_owners(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'history.sqlite3'
            state = {'store': HistoryStore(path)}
            alice, bob = ArchiveClient(state, 'alice'), ArchiveClient(state, 'bob')
            restarts = []
            def restart():
                restarts.append(True)
                state['store'].close()
                state['store'] = HistoryStore(path)
                alice.active.clear()
                bob.active.clear()
            try:
                checks = check_history(alice, bob, root, restart)
                self.assertEqual(len(checks), 3)
                self.assertEqual(restarts, [True])
                self.assertTrue(checks[1]['messages_preserved'])
                self.assertTrue(checks[-1]['old_sessions_rejected'])
            finally:
                state['store'].close()

    def test_missing_or_reordered_messages_cannot_pass_archive_assertion(self):
        client = Mock()
        client.history_get.return_value = {'messages': [
            {'seq': 1, 'role': 'assistant', 'text': 'wrong', 'status': 'success'}],
            'next_after': None, 'conversation': {'status': 'closed'}}
        with self.assertRaisesRegex(AssertionError, 'missing, duplicated or reordered'):
            verify_archive(client, 'sid', [('user', QUESTION), ('assistant', 'answer')])
        client.history_list.assert_not_called()
