"""Response rendering must preserve failures even when a partial answer exists."""
import unittest

from client.presentation import result_message


class ResultPresentationTests(unittest.TestCase):
    def test_final_answer_preserves_unicode_and_execution_metadata(self):
        text, metadata, error = result_message({
            "outcome": "success", "text": "Готово: 8137", "duration_ms": 1280,
            "tokens": 1234, "tool_calls": 2})
        self.assertEqual(text, "Готово: 8137")
        self.assertIn("1.3s", metadata)
        self.assertIn("1,234 tokens", metadata)
        self.assertIn("2 tool calls", metadata)
        self.assertFalse(error)

    def test_partial_answer_does_not_hide_history_failure(self):
        text, metadata, error = result_message({
            "outcome": "error", "text": "Partial answer",
            "error": {"kind": "history", "message": "Final response could not be saved"},
            "history_persisted": False})
        self.assertIn("Partial answer", text)
        self.assertIn("could not be saved", text)
        self.assertEqual(metadata, "Error")
        self.assertTrue(error)

    def test_tool_failure_without_assistant_text_is_visible(self):
        text, _, error = result_message({
            "outcome": "error", "error": {"kind": "timeout", "message": "Run deadline exceeded"}})
        self.assertEqual(text, "Run deadline exceeded")
        self.assertTrue(error)

    def test_cancellation_explains_that_a_new_session_is_needed(self):
        text, metadata, error = result_message({"outcome": "cancelled"})
        self.assertIn("Connect again", text)
        self.assertEqual(metadata, "Cancelled")
        self.assertTrue(error)

    def test_empty_success_and_unknown_outcomes_stay_distinct(self):
        self.assertFalse(result_message({"outcome": "success"})[2])
        text, metadata, error = result_message({"outcome": "new-status"})
        self.assertIn("new-status", text)
        self.assertTrue(error)

    def test_degraded_history_is_visible_even_without_an_error_object(self):
        text, _, _ = result_message({"outcome": "success", "text": "Done", "history_persisted": False})
        self.assertIn("could not be saved", text)


class PlanPresentationTests(unittest.TestCase):
    def snapshot(self, revision=1, session="session", run="run", state="running"):
        return {"v": 0, "session_id": session, "run_id": run, "revision": revision,
                "items": [{"id": "a", "content": "<b>не markup</b> ```code```", "status": "in_progress"}],
                "state": state, "updated_at": 123.0}

    def event(self, snapshot, seq=2):
        return {"type": "plan", "seq": seq, "session_id": snapshot["session_id"],
                "run_id": snapshot["run_id"], "plan": snapshot}

    def test_literal_format_keeps_item_status_text_and_terminal_state(self):
        from client.presentation import format_plan
        for state in ("running", "success", "error", "cancelled", "interrupted"):
            with self.subTest(state=state):
                rendered = format_plan(self.snapshot(state=state))
                self.assertIn(state, rendered)
                self.assertIn("[in_progress] a: <b>не markup</b> ```code```", rendered)
        self.assertIn("No plan saved", format_plan(None))
        empty = self.snapshot(revision=0)
        empty["items"] = []
        self.assertIn("No plan items yet", format_plan(empty))

    def test_revisions_never_regress_and_cross_run_session_payloads_rejected(self):
        from client.presentation import PlanState
        state = PlanState()
        state.begin("session", "run")
        newest = self.snapshot(revision=4)
        self.assertTrue(state.apply(self.event(newest)))
        for rejected in (self.snapshot(3), self.snapshot(4),
                         self.snapshot(100, run="old"), self.snapshot(100, session="old")):
            self.assertFalse(state.apply(self.event(rejected)))
        mismatch = self.event(self.snapshot(100, session="foreign"))
        mismatch["session_id"] = "session"
        self.assertFalse(state.apply(mismatch))
        self.assertIs(state.snapshot, newest)
        self.assertTrue(state.apply(self.event(self.snapshot(5, state="success"), seq=3)))

    def test_new_started_resets_plan_but_replayed_old_start_cannot_override(self):
        from client.presentation import PlanState
        state = PlanState()
        state.reset("session")
        self.assertTrue(state.apply({"type": "started", "session_id": "session", "run_id": "first", "seq": 1}))
        state.apply(self.event(self.snapshot(run="first")))
        self.assertTrue(state.apply({"type": "started", "session_id": "session", "run_id": "second", "seq": 10}))
        self.assertIsNone(state.snapshot)
        newest = self.snapshot(0, run="second")
        state.apply(self.event(newest, 11))
        self.assertFalse(state.apply({"type": "started", "session_id": "session", "run_id": "first", "seq": 1}))
        self.assertFalse(state.apply({"type": "started", "session_id": "session", "run_id": "second", "seq": 10}))
        self.assertIs(state.snapshot, newest)

    def test_rpc_selected_new_run_blocks_queued_previous_starts_and_plans(self):
        from client.presentation import PlanState
        state = PlanState()
        state.begin("session", "new")
        self.assertFalse(state.apply({"type": "started", "session_id": "session", "run_id": "old", "seq": 20}))
        self.assertFalse(state.apply(self.event(self.snapshot(50, run="old"))))
        self.assertEqual(state.run_id, "new")
        self.assertTrue(state.apply({"type": "started", "session_id": "session", "run_id": "new", "seq": 21}))
        self.assertTrue(state.apply(self.event(self.snapshot(0, run="new"), 22)))
        state.reset("new-session")
        self.assertIsNone(state.snapshot)
        self.assertIsNone(state.run_id)
        self.assertFalse(state.apply(self.event(self.snapshot(100, run="new"))))

    def test_plan_event_updates_only_read_only_panel_without_chat_message(self):
        from client.presentation import ChatView, PlanState
        from unittest.mock import Mock
        view = ChatView.__new__(ChatView)
        view.plan_state = PlanState()
        view.plan_state.begin("session", "run")
        view.events, view._append = object(), Mock()
        view.message, view.notice, view.render_plan = Mock(), Mock(), Mock()
        view.event(self.event(self.snapshot()))
        view.render_plan.assert_called_once_with()
        view.message.assert_not_called()
        view.notice.assert_not_called()


class PlanTerminalPresentationTests(unittest.TestCase):
    snapshot = PlanPresentationTests.snapshot
    event = PlanPresentationTests.event

    def test_same_revision_terminal_transition_requires_identical_items_and_new_sequence(self):
        from client.presentation import PlanState
        state = PlanState()
        state.begin("session", "run")
        running = self.snapshot(2)
        self.assertTrue(state.apply(self.event(running, seq=10)))
        changed = self.snapshot(2, state="success")
        changed["items"] = []
        self.assertFalse(state.apply(self.event(changed, seq=11)))
        self.assertEqual(state.snapshot["state"], "running")
        terminal = self.snapshot(2, state="success")
        self.assertFalse(state.apply(self.event(terminal, seq=10)))
        self.assertTrue(state.apply(self.event(terminal, seq=12)))
        self.assertEqual((state.revision, state.snapshot["state"]), (2, "success"))
        self.assertFalse(state.apply(self.event(terminal, seq=12)))
        self.assertFalse(state.apply(self.event(self.snapshot(3), seq=13)))
        self.assertEqual(state.snapshot["state"], "success")

    def test_stale_plan_sequence_cannot_override_even_with_higher_revision(self):
        from client.presentation import PlanState
        state = PlanState()
        state.begin("session", "run")
        state.apply(self.event(self.snapshot(1), seq=20))
        self.assertFalse(state.apply(self.event(self.snapshot(2), seq=19)))
        self.assertEqual(state.revision, 1)
        state.begin("session", "new-run")
        self.assertTrue(state.apply(self.event(self.snapshot(0, run="new-run"), seq=21)))
        self.assertEqual(state.revision, 0)

    def test_final_persistence_failure_is_visible_without_fabricating_a_saved_terminal_snapshot(self):
        from client.presentation import ChatView, PlanState
        from unittest.mock import Mock
        state = PlanState()
        state.begin("session", "run")
        state.apply(self.event(self.snapshot(2), seq=8))
        self.assertTrue(state.apply({"type": "result", "session_id": "session", "run_id": "run",
            "seq": 9, "outcome": "error", "plan_persisted": False}))
        self.assertEqual(state.snapshot["state"], "running")
        view = ChatView.__new__(ChatView)
        view.plan_state, view.plan = state, Mock()
        view.render_plan()
        self.assertIn("Error: final plan state could not be saved", view.plan.insert.call_args.args[1])
        view.plan.configure.assert_called_with(state="disabled")
        state.begin("session", "next")
        self.assertEqual(state.notice, "")

    def test_actual_harness_stream_renders_terminal_state_at_same_revision(self):
        import tempfile
        from unittest.mock import Mock
        from baf.cases import cases, prompt
        from client.presentation import ChatView, PlanState
        from runtime.harness import Harness
        from runtime.llm_proxy import ModelProxy
        proxy = ModelProxy()
        def sandbox(op, **kwargs):
            return {"error": None, "exit_code": 0, "stdout": "Synthetic observation"} if op == "exec" else {}
        with tempfile.TemporaryDirectory() as tmp:
            harness = Harness(sandbox, lambda op, **kwargs: proxy.dispatch({"op": op, **kwargs}),
                              tmp, policy="plan-execute-v2")
            try:
                sid = harness.create("create", "demo", "rw")["session_id"]
                run_id = harness.message(sid, "request", prompt(cases()[0]))["run_id"]
                thread = harness.session(sid)["current"]["thread"]
                thread.join(3)
                self.assertFalse(thread.is_alive())
                events = harness.session(sid)["events"]
                plans = [event["plan"] for event in events if event["type"] == "plan"]
                self.assertEqual([plan["revision"] for plan in plans], [0, 1, 2, 2])
                view = ChatView.__new__(ChatView)
                view.plan_state, view.plan = PlanState(), Mock()
                view.plan_state.begin(sid, run_id)
                view.events, view.activity, view.model = Mock(), Mock(), Mock()
                view._append, view.message, view.notice = Mock(), Mock(), Mock()
                for event in events:
                    view.event(event)
                self.assertEqual(view.plan_state.snapshot["state"], "success")
                self.assertIn("State: success · Revision: 2", view.plan.insert.call_args.args[1])
                view.plan.configure.assert_called_with(state="disabled")
            finally:
                harness.close()
