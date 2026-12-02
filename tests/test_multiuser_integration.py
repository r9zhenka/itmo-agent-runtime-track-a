"""Strict HTTP identity wiring with a fixed local executor fixture.

This checks application authorization/admission and generated Docker settings.
FixtureProcessEngine does not enforce OS users, mounts, or Docker isolation.
No provider, Docker, broker installation, or network outside loopback is used.
"""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import tempfile
import time
import unittest

from client.api import Client
from runtime.common import Fault, Remote, request_json
from runtime.gateway import Gateway
from runtime.harness import Harness
from runtime.mount_lease import write_owned_lease
from runtime.sandbox_manager import SandboxManager
from runtime.tenant_limits import TenantLimits
from tests.support import FixtureProcessEngine, server


class FixedReadModel:
    def health(self):
        return {"status": "ok", "service": "test-model", "v": 0}

    def dispatch(self, body):
        if body.get("op") != "complete":
            raise Fault("validation", "Unexpected fixture operation")
        if body['messages'][-1]['role'] == 'tool':
            message = {"role": "assistant", "content": "Read completed."}
        else:
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "fixed-read", "function": {"name": "ReadFile",
                    "arguments": json.dumps({"path": "sentinel.txt"})}}]}
        return {"v": 0, "provider": "offline-test", "model": "fixed-read-fixture",
                "message": message, "usage": {"total_tokens": 13}}


@contextmanager
def strict_stack():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        root = Path(tmp)
        work = root / 'workspaces'
        work.mkdir(mode=0o755)
        engine = FixtureProcessEngine()
        stack.callback(engine.close)
        folders = {'alice': 'remote-' + 'a' * 32, 'bob': 'remote-' + 'b' * 32}
        modes = {'alice': 'rw', 'bob': 'ro'}
        for owner, uid, gid in (('alice',20001,21001), ('bob',20002,21002)):
            folder = work / folders[owner]
            folder.mkdir()
            (folder / 'sentinel.txt').write_text(owner + '-private-data')
            write_owned_lease(work, folders[owner], owner, uid, gid, modes[owner], time.time() + 120,
                              trusted_uid=os.getuid())
        manager = SandboxManager(engine, work, work, multiuser=True, trusted_uid=os.getuid())
        stack.callback(manager.close)
        limits = TenantLimits(root / 'limits.sqlite3', {owner: {'max_sessions': 1} for owner in folders})
        stack.callback(limits.close)
        manager_url = stack.enter_context(server(manager))
        model_url = stack.enter_context(server(FixedReadModel()))
        harness = Harness(Remote(manager_url, 'internal'), Remote(model_url, 'internal'), root / 'traces',
                          multiuser_mode=True, tenant_limits=limits)
        stack.callback(harness.close)
        harness_url = stack.enter_context(server(harness))
        gateway = Gateway(Remote(harness_url, 'internal'), request_limit=4)
        public_url = stack.enter_context(server(gateway, {'alice': 'alice-token', 'bob': 'bob-token'}))
        yield {'clients': {owner: Client(public_url, owner + '-token') for owner in folders},
               'url': public_url, 'manager_url': manager_url, 'folders': folders, 'work': work,
               'manager': manager, 'harness': harness, 'limits': limits, 'engine': engine}


class StrictHttpIntegrationTests(unittest.TestCase):
    def test_identity_reaches_manager_and_own_reply_history_and_events(self):
        with strict_stack() as app:
            for owner, uid, gid, mode in (('alice',20001,21001,'rw'), ('bob',20002,21002,'ro')):
                with self.subTest(owner=owner):
                    client = app['clients'][owner]
                    sid = client.create(app['folders'][owner], mode, request_id='same-request')
                    state = app['manager'].session(sid)
                    self.assertEqual((state['owner'], state['uid'], state['gid'], state['mode']),
                                     (owner, uid, gid, mode))
                    self.assertEqual(app['harness'].session(sid)['owner'], owner)
                    run = client.send(sid, 'Read my sentinel.', request_id='m')
                    events = list(client.watch(sid, run, timeout=5))
                    final = events[-1]
                    self.assertEqual((final['type'], final['outcome'], final['text']),
                                     ('result', 'success', 'Read completed.'))
                    tool = next(event for event in events if event['type'] == 'tool_result')
                    self.assertIn(owner + '-private-data', tool['result']['stdout'])
                    self.assertNotIn(('bob' if owner == 'alice' else 'alice') + '-private-data', tool['result']['stdout'])
                    history = client.history_get(sid)
                    self.assertEqual([row['text'] for row in history['messages']],
                                     ['Read my sentinel.', 'Read completed.'])
                    self.assertEqual(client.history_list()['conversations'][0]['session_id'], sid)
                    config = app['engine'].created[-1]
                    self.assertEqual(config['User'], f'{uid}:{gid}')
                    self.assertEqual(config['Labels']['project-a.owner'], owner)
                    self.assertEqual(config['HostConfig']['Mounts'][0]['ReadOnly'], mode == 'ro')
                    self.assertEqual(app['limits'].usage(owner)['reported_tokens'], 26)
                    client.release(sid)

    def test_foreign_session_history_events_and_cancel_are_denied(self):
        with strict_stack() as app:
            alice, bob = app['clients']['alice'], app['clients']['bob']
            sid = alice.create(app['folders']['alice'])
            for op in ('collect', 'message', 'cancel', 'release'):
                body = {'v': 0, 'op': op, 'session_id': sid}
                if op == 'message':
                    body.update(request_id='foreign', text='do not execute')
                with self.subTest(op=op), self.assertRaises(Fault) as caught:
                    request_json(app['url'] + '/v0', body, 'bob-token')
                self.assertEqual(caught.exception.status, 403)
            with self.assertRaises(Fault) as caught:
                list(bob.event_batch(sid))
            self.assertEqual(caught.exception.status, 403)
            with self.assertRaises(Fault) as caught:
                bob.history_get(sid)
            self.assertEqual(caught.exception.status, 403)
            self.assertEqual(bob.history_list()['conversations'], [])
            self.assertFalse(app['harness'].session(sid)['cancelled'])
            self.assertFalse(app['manager'].session(sid)['cancel'].is_set())
            self.assertEqual(app['limits'].usage('bob')['model_calls'], 0)
            run = alice.send(sid, 'still usable')
            self.assertEqual(list(alice.watch(sid, run, timeout=5))[-1]['outcome'], 'success')

    def test_public_owner_injection_and_ro_escalation_fail_before_resources(self):
        with strict_stack() as app:
            for op, extra in (('create', {'request_id': 'inject', 'workspace': app['folders']['alice'], 'mode': 'rw'}),
                              ('history_list', {})):
                with self.subTest(op=op), self.assertRaises(Fault) as caught:
                    request_json(app['url'] + '/v0', {'v': 0, 'op': op, 'owner': 'alice', **extra}, 'bob-token')
                self.assertEqual(caught.exception.status, 400)
            with self.assertRaises(Fault):
                app['clients']['bob'].create(app['folders']['bob'], 'rw')
            self.assertEqual(app['manager'].sessions, {})
            self.assertEqual(app['limits'].usage('bob')['active_sessions'], 0)
            self.assertEqual(app['engine'].created, [])
            with self.assertRaises(Fault) as caught:
                request_json(app['manager_url'] + '/v0', {'v': 0, 'op': 'provision',
                    'session_id': 'direct', 'workspace': app['folders']['alice'], 'mode': 'rw', 'owner': 'alice'}, 'bob-token')
            self.assertEqual(caught.exception.status, 401)
            sid = app['clients']['bob'].create(app['folders']['bob'], 'ro')
            self.assertEqual(app['manager'].session(sid)['mode'], 'ro')

    def test_failed_foreign_and_missing_provision_roll_back_session_admission(self):
        with strict_stack() as app:
            bob = app['clients']['bob']
            for folder in (app['folders']['alice'], 'remote-' + 'f' * 32):
                with self.subTest(folder=folder), self.assertRaises(Fault):
                    bob.create(folder, 'rw')
                self.assertEqual(app['limits'].usage('bob')['active_sessions'], 0)
                self.assertEqual(app['manager'].sessions, {})
                self.assertEqual(bob.history_list()['conversations'], [])
            sid = bob.create(app['folders']['bob'], 'ro')
            self.assertEqual(app['limits'].usage('bob')['active_sessions'], 1)
            self.assertEqual(app['manager'].session(sid)['owner'], 'bob')
            bob.release(sid)
            self.assertEqual(app['limits'].usage('bob')['active_sessions'], 0)


if __name__ == '__main__':
    unittest.main()
