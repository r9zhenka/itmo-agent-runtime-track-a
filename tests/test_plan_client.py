"""Plan RPC access and archived UI responses without Tk or network access."""
import queue
import unittest
from unittest.mock import Mock, patch

from client.api import Client
from client.desktop import HistoryWindow
from client.presentation import format_plan
from client.remote import RemoteClient
from runtime.common import Fault


def snapshot(sid="saved-session", run="saved-run", revision=1, state="success"):
    return {"v": 0, "session_id": sid, "run_id": run, "revision": revision,
            "items": [{"id": "inspect", "content": "Read <file> ```literally```", "status": "completed"}],
            "state": state, "updated_at": 123.0}


class Variable:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Widget:
    def __init__(self):
        self.options = {}
        self.text = ""

    def configure(self, **options):
        self.options.update(options)

    def delete(self, *args):
        self.text = ""

    def insert(self, _position, text):
        self.text += text


class PlanClientTests(unittest.TestCase):
    def test_archived_plan_reads_exact_ids_without_creating_session(self):
        client = Client("http://127.0.0.1:18080", "test-token")
        client.check_server = Mock()
        expected = {"v": 0, "plan": snapshot()}
        client.rpc = Mock(return_value=expected)
        self.assertIs(client.plan_get("saved-session", "saved-run"), expected)
        client.check_server.assert_called_once_with()
        client.rpc.assert_called_once_with("plan_get", session_id="saved-session", run_id="saved-run")

    def test_wrong_server_is_rejected_before_token_rpc(self):
        client = Client("http://127.0.0.1:18080", "test-token")
        client.check_server = Mock(side_effect=Fault("transport", "Wrong server", 502))
        client.rpc = Mock()
        with self.assertRaises(Fault):
            client.plan_get("saved-session", "saved-run")
        client.rpc.assert_not_called()

    def test_remote_plan_requires_live_owning_tunnel(self):
        client = RemoteClient("test-token", "host", "/repo")
        client.check_server = Mock()
        client.rpc = Mock(return_value={"v": 0, "plan": snapshot()})
        for process in (None, Mock()):
            client.process = process
            if process is not None:
                process.poll.return_value = 1
            with self.subTest(process_exists=process is not None):
                with self.assertRaises(Fault):
                    client.plan_get("saved-session", "saved-run")
        client.check_server.assert_not_called()
        client.rpc.assert_not_called()
        client.process.poll.return_value = None
        client.plan_get("saved-session", "saved-run")
        client.rpc.assert_called_once_with("plan_get", session_id="saved-session", run_id="saved-run")

    def test_old_server_missing_operation_remains_controlled_fault(self):
        client = Client("http://127.0.0.1:18080", "test-token")
        client.check_server = Mock()
        client.rpc = Mock(side_effect=Fault("validation", "Unknown operation", 400))
        with self.assertRaisesRegex(Fault, "Unknown operation"):
            client.plan_get("saved-session", "saved-run")
        client.rpc.assert_called_once()


class ArchivedPlanWindowTests(unittest.TestCase):
    def window(self):
        view = HistoryWindow.__new__(HistoryWindow)
        view.client = Mock()
        view.window = Mock()
        view.window.winfo_exists.return_value = True
        view.closed = False
        view.replies = queue.Queue()
        view.list_generation, view.message_generation, view.plan_generation = 2, 5, 0
        view.selected, view.before, view.after = "saved-session", None, 0
        view.run_ids = ["saved-run", "second-run"]
        view.plan_run = Variable("saved-run")
        view.status = Variable()
        view.saved_plan, view.transcript = Widget(), Widget()
        view.run_selector, view.plan_button = Widget(), Widget()
        view.more_list, view.more_messages = Widget(), Widget()
        view.listbox = Mock()
        view.loading_messages = False
        return view

    def test_plan_fetch_uses_archived_message_run_and_never_sends(self):
        view = self.window()
        view.client.plan_get.return_value = {"v": 0, "plan": snapshot()}
        pending = []
        view.request = lambda *args: pending.append(args)
        view.load_plan()
        kind, generation, operation = pending[0]
        self.assertEqual((kind, generation), ("plan", (2, 5, 1)))
        operation()
        view.client.plan_get.assert_called_once_with("saved-session", "saved-run")
        view.client.send.assert_not_called()
        view.client.create.assert_not_called()
        self.assertEqual(view.saved_plan.options["state"], "disabled")

    def test_unknown_run_cannot_fetch(self):
        view = self.window()
        view.plan_run.set("foreign-run")
        view.request = Mock()
        view.load_plan()
        view.request.assert_not_called()

    def test_out_of_order_plan_replies_and_foreign_snapshot_are_ignored(self):
        view = self.window()
        view.plan_generation = 4
        view.plan_run.set("second-run")
        view.replies.put(("plan", (2, 5, 3), {"plan": snapshot()}, None))
        view.replies.put(("plan", (2, 5, 4), {"plan": snapshot(run="foreign-run")}, None))
        view.replies.put(("plan", (2, 4, 4), {"plan": snapshot(run="second-run")}, None))
        view.poll()
        self.assertEqual(view.saved_plan.text, "")
        current = snapshot(run="second-run", state="interrupted")
        view.replies.put(("plan", (2, 5, 4), {"plan": current}, None))
        view.poll()
        self.assertEqual(view.saved_plan.text, format_plan(current))
        self.assertEqual(view.saved_plan.options["state"], "disabled")

    def test_conversation_switch_invalidates_inflight_plan_and_resets_selector(self):
        view = self.window()
        view.conversations = [{"session_id": "other-session", "workspace": "demo", "mode": "ro", "status": "closed"}]
        view.listbox.curselection.return_value = (0,)
        view.load_messages = Mock()
        view.select()
        self.assertEqual(view.selected, "other-session")
        self.assertEqual(view.message_generation, 6)
        self.assertEqual(view.run_ids, [])
        self.assertEqual(view.plan_run.get(), "")
        self.assertEqual(view.plan_button.options["state"], "disabled")
        before = view.saved_plan.text
        view.replies.put(("plan", (2, 5, 0), {"plan": snapshot()}, None))
        view.poll()
        self.assertEqual(view.saved_plan.text, before)

    def test_paginated_messages_add_unique_runs_and_preserve_selected_run(self):
        view = self.window()
        view.plan_run.set("second-run")
        def message(run):
            return {"role": "assistant", "status": "success", "created_at": 123,
                    "text": "Done", "run_id": run}
        view.replies.put(("messages", (2, 5), {"next_after": 9,
            "messages": [message("saved-run"), message("third-run"), message("third-run")]}, None))
        view.poll()
        self.assertEqual(view.run_ids, ["saved-run", "second-run", "third-run"])
        self.assertEqual(view.plan_run.get(), "second-run")
        self.assertEqual(view.after, 9)
        self.assertEqual(view.more_messages.options["state"], "normal")
        self.assertEqual(view.transcript.options["state"], "disabled")

    def test_missing_plan_and_older_server_show_read_only_explanation(self):
        view = self.window()
        view.replies.put(("plan", (2, 5, 0), {"plan": None}, None))
        view.poll()
        self.assertIn("No plan saved", view.saved_plan.text)
        view.replies.put(("plan", (2, 5, 0), None, "Unknown operation"))
        view.poll()
        self.assertIn("Older servers", view.saved_plan.text)
        self.assertIn("Unknown operation", view.saved_plan.text)
        self.assertEqual(view.saved_plan.options["state"], "disabled")

    def test_worker_only_enqueues_reply_without_touching_widgets(self):
        view = self.window()
        with patch("client.desktop.threading.Thread") as thread:
            view.request("plan", (2, 5, 0), lambda: {"plan": snapshot()})
        self.assertEqual(view.saved_plan.text, "")
        thread.call_args.kwargs["target"]()
        self.assertEqual(view.saved_plan.text, "")
        self.assertEqual(view.replies.get_nowait()[:2], ("plan", (2, 5, 0)))
