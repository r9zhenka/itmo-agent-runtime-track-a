"""A lost SSH owner must not turn SSE recovery into a 900-second HTTP retry loop."""
import unittest
from unittest.mock import Mock, patch

from client.api import Client
from client.remote import RemoteClient
from runtime.common import Fault


def event(seq, kind="started"):
    return {"v": 0, "seq": seq, "session_id": "session", "run_id": "run", "type": kind}


class RemoteEventTests(unittest.TestCase):
    def client(self):
        client = RemoteClient("test-token", "test-host", "/test/repo")
        client.process = Mock()
        client.process.poll.return_value = None
        return client

    def test_dead_or_absent_helper_stops_watch_before_http_or_retry(self):
        for exit_code in (0, 255, None):
            client = self.client()
            if exit_code is None:
                client.process = None
            else:
                client.process.poll.return_value = exit_code
            with self.subTest(exit_code=exit_code), \
                 patch.object(Client, "event_batch") as http, \
                 patch("client.api.time.sleep") as retry:
                with self.assertRaises(Fault) as caught:
                    list(client.watch("session", "run", timeout=900))
                self.assertEqual((caught.exception.kind, caught.exception.status), ("transport", 503))
                self.assertFalse(caught.exception.retryable)
                http.assert_not_called()
                retry.assert_not_called()

    def test_alive_helper_preserves_event_batch_and_cursor(self):
        client = self.client()
        received = event(8)
        with patch.object(Client, "event_batch", autospec=True, return_value=iter([received])) as http:
            self.assertEqual(list(client.event_batch("session", after=7)), [received])
        http.assert_called_once_with(client, "session", 7)

    def test_alive_helper_keeps_retryable_stream_recovery_and_cursor(self):
        client = self.client()
        cursors = []
        def batch(_client, sid, after):
            self.assertEqual(sid, "session")
            cursors.append(after)
            if len(cursors) == 1:
                yield event(1)
                raise Fault("transport", "Fixed interrupted response", 502, True)
            yield event(2, "result")
        with patch.object(Client, "event_batch", batch), patch("client.api.time.sleep") as retry:
            received = list(client.watch("session", "run"))
        self.assertEqual([e["seq"] for e in received], [1, 2])
        self.assertEqual(cursors, [0, 1])
        retry.assert_called_once_with(.1)

    def test_helper_death_between_batches_prevents_another_http_attempt(self):
        client = self.client()
        calls = []
        def batch(_client, sid, after):
            calls.append(after)
            yield event(1)
            client.process.poll.return_value = 255
            raise Fault("transport", "Fixed tunnel loss", 502, True)
        received = []
        with patch.object(Client, "event_batch", batch), patch("client.api.time.sleep") as retry:
            with self.assertRaises(Fault) as caught:
                for item in client.watch("session", "run"):
                    received.append(item)
        self.assertFalse(caught.exception.retryable)
        self.assertEqual([e["seq"] for e in received], [1])
        self.assertEqual(calls, [0])
        retry.assert_called_once_with(.1)
