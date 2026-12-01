import unittest
from unittest.mock import Mock

from client.api import Client
from client.remote import RemoteClient
from runtime.common import Fault


class HistoryClientTests(unittest.TestCase):
    def test_history_can_be_read_without_creating_session_and_pages_keep_cursors(self):
        client = Client("http://127.0.0.1:18080", "test-token")
        client.check_server = Mock()
        client.rpc = Mock(return_value={"v": 0, "conversations": [], "next_before": None})
        client.history_list()
        client.rpc.assert_called_once_with("history_list", limit=30)
        client.history_list(limit=7, before=51)
        client.rpc.assert_called_with("history_list", limit=7, before=51)
        client.history_get("old-session")
        client.rpc.assert_called_with("history_get", session_id="old-session", after=0, limit=100)
        client.history_get("old-session", after=100, limit=12)
        client.rpc.assert_called_with("history_get", session_id="old-session", after=100, limit=12)
        self.assertEqual([call.args[0] for call in client.rpc.call_args_list],
                         ["history_list", "history_list", "history_get", "history_get"])

    def test_history_rejects_foreign_server_before_sending_token(self):
        client = Client("http://127.0.0.1:18080", "test-token")
        client.check_server = Mock(side_effect=Fault("transport", "Wrong server", 502))
        client.rpc = Mock()
        with self.assertRaises(Fault):
            client.history_list()
        client.rpc.assert_not_called()

    def test_remote_history_requires_live_tunnel_and_never_creates_mount(self):
        client = RemoteClient("test-token", "host", "/repo")
        client.rpc = Mock()
        for process in (None, Mock()):
            client.process = process
            if process is not None:
                process.poll.return_value = 1
            with self.subTest(process_exists=process is not None):
                with self.assertRaises(Fault):
                    client.history_list()
                with self.assertRaises(Fault):
                    client.history_get("old-session")
        client.rpc.assert_not_called()
        client.process.poll.return_value = None
        client.check_server = Mock()
        client.history_list(before=9)
        client.rpc.assert_called_with("history_list", limit=30, before=9)
        client.history_get("old-session", after=17)
        client.rpc.assert_called_with("history_get", session_id="old-session", after=17, limit=100)
