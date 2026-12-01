"""Persistence, authorization and failure boundaries for the conversation archive."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from client.api import Client
from runtime.common import Fault, Remote
from runtime.gateway import Gateway
from runtime.harness import Harness
from runtime.history import HistoryStore
from tests.support import server


class HistoryTests(unittest.TestCase):
    def test_owner_isolation_and_keyset_pagination(self):
        store = HistoryStore()
        self.addCleanup(store.close)
        for sid, owner in [('a1', 'alice'), ('b1', 'bob'), ('a2', 'alice'), ('a3', 'alice')]:
            store.create(sid, owner, 'demo', 'rw')
        first = store.list('alice', limit=2)
        self.assertEqual([c['session_id'] for c in first['conversations']], ['a3', 'a2'])
        second = store.list('alice', limit=2, before=first['next_before'])
        self.assertEqual([c['session_id'] for c in second['conversations']], ['a1'])
        self.assertIsNone(second['next_before'])
        self.assertEqual(store.list('unknown')['conversations'], [])
        for sid in ('a1', 'nonexistent'):
            with self.assertRaises(Fault) as caught:
                store.get('bob', sid)
            self.assertEqual(caught.exception.status, 403)

    def test_atomic_messages_persist_restart_and_interrupt_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'history.sqlite3'
            store = HistoryStore(path)
            store.create('sid', 'alice', 'demo', 'ro')
            store.begin('sid', 'r1', 'Привет')
            store.finish('sid', 'r1', 'success', 'Здравствуйте')
            store.begin('sid', 'r2', 'unfinished request')
            store.close()
            reopened = HistoryStore(path)
            self.addCleanup(reopened.close)
            result = reopened.get('alice', 'sid')
            self.assertEqual([m['text'] for m in result['messages']], ['Привет', 'Здравствуйте', 'unfinished request'])
            self.assertEqual([m['seq'] for m in result['messages']], [1, 2, 3])
            self.assertEqual(result['conversation']['status'], 'interrupted')
            self.assertEqual(result['messages'][-1]['status'], 'interrupted')
            self.assertEqual(result['messages'][0]['status'], 'success')
            self.assertIsNone(result['next_after'])

    def test_message_pages_and_response_byte_limit(self):
        store = HistoryStore()
        self.addCleanup(store.close)
        store.create('sid', 'alice', 'demo', 'rw')
        for i in range(4):
            store.begin('sid', str(i), 'user')
            store.finish('sid', str(i), 'success', '\u2603' * 65536)
        cursor, texts = 0, []
        while True:
            page = store.get('alice', 'sid', after=cursor, limit=100)
            self.assertLess(len(json.dumps(page).encode()), 1048576)
            texts.extend(m['seq'] for m in page['messages'])
            if page['next_after'] is None:
                break
            self.assertGreater(page['next_after'], cursor)
            cursor = page['next_after']
        self.assertEqual(texts, list(range(1, 9)))

    def test_conversation_list_is_byte_bounded_with_long_unicode_paths(self):
        store = HistoryStore()
        self.addCleanup(store.close)
        for i in range(100):
            store.create("sid" + str(i), "alice", "я" * 4000, "rw")
        before, seen = None, []
        while True:
            result = store.list("alice", limit=100, before=before)
            self.assertLess(len(json.dumps(result).encode()), 1048576)
            seen.extend(c["session_id"] for c in result["conversations"])
            before = result["next_before"]
            if before is None:
                break
        self.assertEqual(len(seen), 100)
        self.assertEqual(len(set(seen)), 100)
        self.assertEqual(seen, ["sid" + str(i) for i in reversed(range(100))])

    def test_parameterized_owner_and_concurrent_writes(self):
        store = HistoryStore()
        self.addCleanup(store.close)
        malicious = "alice' OR 1=1 --"
        store.create('private', 'alice', 'demo', 'rw')
        store.create('own', malicious, 'demo', 'rw')
        self.assertEqual([c['session_id'] for c in store.list(malicious)['conversations']], ['own'])
        for i in range(10):
            store.create('s' + str(i), 'alice', 'demo', 'rw')
        failures = []
        def write(i):
            try:
                store.begin('s' + str(i), str(i), 'question')
                store.finish('s' + str(i), str(i), 'success', 'answer')
            except Exception as exc:
                failures.append(exc)
        threads = [threading.Thread(target=write, args=(i,)) for i in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(len(store.get('alice', 's9')['messages']), 2)

    def test_http_owner_scope_survives_both_service_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'history.sqlite3'
            model = lambda *a, **kw: {'message': {'role': 'assistant', 'content': 'saved answer'}, 'provider': 'test', 'model': 'fixture'}
            harness = Harness(lambda *a, **kw: {'v': 0}, model, Path(tmp) / 'traces', history=HistoryStore(path))
            with server(harness) as internal:
                gateway = Gateway(Remote(internal, 'internal'))
                with server(gateway, {'alice': 'token-a', 'bob': 'token-b'}) as url:
                    alice, bob = Client(url, 'token-a'), Client(url, 'token-b')
                    sid = alice.create('demo')
                    run = alice.send(sid, 'saved question', request_id='one')
                    list(alice.watch(sid, run))
                    self.assertEqual(alice.send(sid, 'saved question', request_id='one'), run)
                    self.assertEqual(bob.history_list()['conversations'], [])
                    with self.assertRaises(Fault):
                        bob.history_get(sid)
                    # Public callers cannot inject the owner passed internally.
                    with self.assertRaises(Fault):
                        bob.rpc('history_get', session_id=sid, owner='alice')
                    alice.release(sid)
            harness.close()
            new_harness = Harness(lambda *a, **kw: {'v': 0}, model, Path(tmp) / 'traces', history=HistoryStore(path))
            try:
                with server(new_harness) as internal:
                    with server(Gateway(Remote(internal, 'internal')), {'alice': 'rotated-token', 'bob': 'token-b'}) as url:
                        alice = Client(url, 'rotated-token')
                        self.assertEqual(alice.history_list()['conversations'][0]['session_id'], sid)
                        saved = alice.history_get(sid)
                        self.assertEqual([(m['role'], m['text']) for m in saved['messages']], [('user', 'saved question'), ('assistant', 'saved answer')])
                        self.assertEqual(saved['conversation']['status'], 'closed')
                        self.assertEqual(new_harness.sessions, {})
                        with self.assertRaises(Fault):
                            alice.send(sid, 'must not resume old execution')
            finally:
                new_harness.close()

    def test_history_write_failure_never_starts_model(self):
        called = []
        with tempfile.TemporaryDirectory() as tmp:
            harness = Harness(lambda *a, **kw: {}, lambda *a, **kw: called.append(True), tmp)
            self.addCleanup(harness.close)
            sid = harness.create('c', 'demo', 'rw')['session_id']
            with patch.object(harness.history, 'begin', side_effect=Fault('history', 'test unavailable', 503)):
                with self.assertRaises(Fault):
                    harness.message(sid, 'm', 'question')
            self.assertEqual(called, [])
            self.assertIsNone(harness.session(sid)['current'])
            self.assertEqual(harness.session(sid)['runs'], {})
            self.assertEqual(len(harness.session(sid)['messages']), 1)

    def test_final_persistence_failure_still_has_one_explicit_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness = Harness(lambda *a, **kw: {}, lambda *a, **kw: {'message': {'role': 'assistant', 'content': 'done'}}, tmp)
            self.addCleanup(harness.close)
            sid = harness.create('c', 'demo', 'rw')['session_id']
            with patch.object(harness.history, 'finish', side_effect=Fault('history', 'test unavailable', 503)):
                harness.message(sid, 'm', 'question')
                harness.session(sid)['current']['thread'].join(3)
            final = harness.collect(sid)['results']
            self.assertEqual(len(final), 1)
            self.assertEqual(final[0]['outcome'], 'error')
            self.assertEqual(final[0]['error']['kind'], 'history')
            self.assertFalse(final[0]['history_persisted'])

    def test_archive_release_failure_does_not_consume_active_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness = Harness(lambda *a, **kw: {}, None, tmp, session_limit=1)
            self.addCleanup(harness.close)
            gateway = Gateway(lambda op, **args: harness.dispatch({"v": 0, "op": op, **args}))
            sid = gateway.dispatch_authenticated({"v": 0, "op": "create", "request_id": "a", "workspace": "a", "mode": "rw"}, "alice")["session_id"]
            with patch.object(harness.history, "release", side_effect=Fault("history", "test unavailable", 503)):
                with self.assertRaises(Fault) as caught:
                    gateway.dispatch_authenticated({"v": 0, "op": "release", "session_id": sid}, "alice")
            self.assertEqual(caught.exception.details, {"resources_released": True})
            self.assertTrue(harness.session(sid)["closed"])
            self.assertTrue(gateway.owners[sid]["closed"])
            other = harness.create("b", "b", "rw")["session_id"]
            self.assertNotEqual(sid, other)

    def test_invalid_history_cursors_and_limits(self):
        from runtime.contracts import CLIENT, validate_request
        for fields in ({'limit': 0}, {'limit': 101}, {'before': 0}, {'limit': True}, {'before': '1'}):
            with self.subTest(fields=fields), self.assertRaises(Fault):
                validate_request({'v': 0, 'op': 'history_list', **fields}, CLIENT)
        for fields in ({'after': -1}, {'limit': 101}, {'after': True}):
            with self.subTest(fields=fields), self.assertRaises(Fault):
                validate_request({'v': 0, 'op': 'history_get', 'session_id': 'sid', **fields}, CLIENT)


if __name__ == '__main__':
    unittest.main()
