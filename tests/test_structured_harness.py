"""V2 control boundaries, lifecycle and authenticated archive; no live model."""
import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from client.api import Client
from runtime.common import Fault, Remote
from runtime.gateway import Gateway
from runtime.harness import Harness
from runtime.history import HistoryStore
from runtime.tenant_limits import TenantLimits
from tests.support import server
from tests.test_harness_policies import answer, tool


def items(status="in_progress", content="Inspect, implement and check"):
    return [{"id": "work", "content": content, "status": status}]


def plan(revision=0, status="in_progress", content="Inspect, implement and check"):
    return tool("write_plan", {"revision": revision, "items": items(status, content)})


def workflow():
    return [tool("ListFiles", {"path": "."}), plan(),
            tool("WriteFile", {"path": "answer.txt", "content": "done"}),
            tool("ReadFile", {"path": "answer.txt"}), plan(1, "completed"), answer("Checked and done")]


class StructuredHarnessTests(unittest.TestCase):
    def harness(self, responses=None, *, model=None, **kwargs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.operations, self.requests = [], []
        queue = iter(workflow() if responses is None else responses)
        def default_model(op, **args):
            self.requests.append(copy.deepcopy(args))
            return next(queue, answer("Premature final"))
        def sandbox(op, **args):
            if op == "exec":
                self.operations.append(copy.deepcopy(args))
                return {"error": None, "exit_code": 0, "stdout": "Observed", "duration_ms": 1}
            return {"v": 0}
        harness = Harness(sandbox, model or default_model, Path(tmp.name) / "traces",
                          policy="plan-execute-v2", **kwargs)
        self.addCleanup(harness.close)
        sid = harness.create("create", "demo", "rw", owner="alice")["session_id"]
        return harness, sid, Path(tmp.name)

    def complete(self, harness, sid, request="request"):
        rid = harness.message(sid, request, "Real user request")["run_id"]
        harness.session(sid)["current"]["thread"].join(5)
        self.assertFalse(harness.session(sid)["current"]["thread"].is_alive())
        results = [row for row in harness.collect(sid)["results"] if row["run_id"] == rid]
        self.assertEqual(len(results), 1)
        return rid, results[0]

    def test_real_inspection_then_structured_execution_with_stable_system_prefix(self):
        harness, sid, root = self.harness()
        rid, result = self.complete(harness, sid)
        self.assertEqual((result["outcome"], result["model_calls"], result["tool_calls"]), ("success", 6, 5))
        advertised = [{row["function"]["name"] for row in r["tools"]} for r in self.requests]
        self.assertEqual(advertised[0], {"ReadFile", "ListFiles", "SearchFiles", "write_plan"})
        self.assertNotIn("WriteFile", advertised[1])
        self.assertIn("WriteFile", advertised[2])
        self.assertEqual(len({r["messages"][0]["content"] for r in self.requests}), 1)
        self.assertTrue(any(m["role"] == "tool" and json.loads(m["content"]).get("origin") == "agent_plan"
                            for m in self.requests[-1]["messages"] if m["role"] == "tool"))
        self.assertEqual([op["tool"] for op in self.operations], ["ListFiles", "WriteFile", "ReadFile"])
        saved = harness.plan_get(sid, rid, "alice")["plan"]
        self.assertEqual((saved["revision"], saved["state"], saved["items"][0]["status"]), (2, "success", "completed"))
        events = [e for e in harness.session(sid)["events"] if e["type"] == "plan"]
        self.assertEqual([e["plan"]["revision"] for e in events], [0, 1, 2, 2])
        trace = [json.loads(line) for line in (root / "traces" / (sid + ".jsonl")).read_text().splitlines()]
        self.assertFalse(any("plan" in row or "Inspect, implement and check" in json.dumps(row) for row in trace))
        self.assertTrue(any(row.get("plan_steps") == 1 for row in trace))
        self.assertEqual([m["text"] for m in harness.history_get(sid, "alice")["messages"]],
                         ["Real user request", "Checked and done"])

    def test_forged_mutation_is_rejected_before_plan_even_if_in_same_response_as_plan(self):
        cases = [
            [tool("RunCommand", {"command": "touch leaked"}), *workflow()],
            [tool("WriteFile", {"path": "leaked", "content": "bad"}), *workflow()],
        ]
        mixed = plan()
        injected = tool("WriteFile", {"path": "leaked", "content": "bad"})["message"]["tool_calls"][0]
        mixed["message"]["tool_calls"].append({**injected, "id": "forged-extra"})
        cases.append([tool("ListFiles", {"path": "."}), mixed,
                      tool("ReadFile", {"path": "answer.txt"}), plan(1, "completed"), answer()])
        for responses in cases:
            with self.subTest(case=responses[0]["message"]):
                harness, sid, _ = self.harness(responses)
                _, result = self.complete(harness, sid)
                self.assertEqual(result["outcome"], "success")
                self.assertFalse(any(op["arguments"].get("path") == "leaked" or
                                     op["tool"] == "RunCommand" for op in self.operations))
                self.assertTrue(any(e.get("error_kind") == "validation" for e in harness.session(sid)["events"]))

    def test_first_plan_cannot_be_precomputed_in_same_batch_as_initial_inspection(self):
        combined = tool("ListFiles", {"path": "."})
        combined["message"]["tool_calls"].append({**plan()["message"]["tool_calls"][0], "id": "blind-plan"})
        harness, sid, _ = self.harness([combined, plan(), tool("ReadFile", {"path": "answer.txt"}),
                                       plan(1, "completed"), answer()])
        rid, result = self.complete(harness, sid)
        self.assertEqual(result["outcome"], "success")
        errors = [e for e in harness.session(sid)["events"] if e.get("error_kind") == "validation"]
        self.assertEqual(len(errors), 1)
        self.assertIn("previous model turn", errors[0]["result"]["error"]["message"])
        self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["revision"], 2)

    def test_cancel_before_worker_start_still_has_durable_cancelled_plan(self):
        harness, sid, _ = self.harness()
        with patch("runtime.harness.threading.Thread.start"):
            rid = harness.message(sid, "request", "Cancel immediately")["run_id"]
        harness.cancel(sid)
        self.assertEqual(self.requests, [])
        self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["state"], "cancelled")
        self.assertEqual([r["outcome"] for r in harness.collect(sid)["results"]], ["cancelled"])
        self.assertEqual([(e["plan"]["revision"], e["plan"]["state"]) for e in harness.session(sid)["events"]
                          if e["type"] == "plan"], [(0, "running"), (0, "cancelled")])
        self.assertEqual([m["status"] for m in harness.history_get(sid, "alice")["messages"]],
                         ["cancelled", "cancelled"])

    def test_atomic_begin_failure_starts_no_worker_and_leaves_no_partial_request(self):
        harness, sid, _ = self.harness()
        harness.history.db.execute("CREATE TRIGGER refuse_user BEFORE INSERT ON messages WHEN NEW.role='user' BEGIN SELECT RAISE(FAIL,'test'); END")
        with self.assertRaises(Fault) as caught:
            harness.message(sid, "request", "Real user request")
        self.assertEqual(caught.exception.kind, "planning")
        self.assertEqual((self.requests, self.operations, harness.session(sid)["runs"]), ([], [], {}))
        self.assertEqual(harness.history_get(sid, "alice")["messages"], [])
        self.assertEqual(harness.plans.db.execute("SELECT count(*) FROM run_plans").fetchone()[0], 0)
        harness.history.db.execute("DROP TRIGGER refuse_user")
        _, result = self.complete(harness, sid)
        self.assertEqual(result["outcome"], "success")

    def test_plan_requires_successful_inspection_and_initial_unfinished_steps(self):
        harness, sid, _ = self.harness([plan(), tool("ListFiles", {"path": "."}),
                                       plan(0, "completed"), plan(),
                                       tool("ReadFile", {"path": "answer.txt"}), plan(1, "completed"), answer()])
        rid, result = self.complete(harness, sid)
        self.assertEqual(result["outcome"], "success")
        self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["revision"], 2)
        self.assertEqual(sum(e.get("error_kind") == "validation" for e in harness.session(sid)["events"]), 2)

    def test_stale_and_duplicate_json_updates_cannot_replace_current_plan(self):
        duplicate = tool("write_plan", {})
        duplicate["message"]["tool_calls"][0]["function"]["arguments"] = '{"revision":0,"revision":1,"items":[]}'
        harness, sid, _ = self.harness([tool("ListFiles", {"path": "."}), plan(), duplicate,
                                       tool("ReadFile", {"path": "answer.txt"}), plan(0, "completed"),
                                       plan(1, "completed"), answer()])
        rid, result = self.complete(harness, sid)
        self.assertEqual(result["outcome"], "success")
        self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["revision"], 2)
        errors = [e["result"] for e in harness.session(sid)["events"]
                  if e["type"] == "tool_result" and e.get("outcome") == "error"]
        self.assertEqual([r["error"]["kind"] for r in errors], ["validation", "conflict"])
        self.assertEqual(errors[-1]["plan"]["revision"], 1)

    def test_pending_cancelled_and_unexecuted_plans_cannot_claim_success(self):
        prefixes = [[], [tool("ListFiles", {"path": "."}), plan()],
                    [tool("ListFiles", {"path": "."}), plan(), plan(1, "completed")],
                    [tool("ListFiles", {"path": "."}), plan(),
                     tool("ReadFile", {"path": "answer.txt"}), plan(1, "cancelled")]]
        for prefix in prefixes:
            with self.subTest(prefix=len(prefix)):
                harness, sid, _ = self.harness(prefix)
                rid, result = self.complete(harness, sid)
                self.assertEqual((result["outcome"], result["error"]["kind"], result["model_calls"]),
                                 ("error", "step_limit", 16))
                self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["state"], "error")

    def test_new_run_starts_at_revision_zero_and_cannot_use_prior_completed_plan(self):
        harness, sid, _ = self.harness([*workflow(), answer("Reuse previous plan")])
        first, result = self.complete(harness, sid)
        second, result2 = self.complete(harness, sid, "request-2")
        self.assertEqual(result["outcome"], "success")
        self.assertEqual(result2["error"]["kind"], "step_limit")
        self.assertEqual(harness.plan_get(sid, first, "alice")["plan"]["state"], "success")
        self.assertEqual(harness.plan_get(sid, second, "alice")["plan"]["items"], [])

    def test_cancel_waiting_model_freezes_plan_and_has_one_terminal(self):
        entered, resume = threading.Event(), threading.Event()
        responses = iter([tool("ListFiles", {"path": "."}), plan()])
        def model(*args, **kwargs):
            value = next(responses, None)
            if value is not None:
                return value
            entered.set()
            resume.wait(4)
            return answer("Late response")
        harness, sid, _ = self.harness(model=model)
        rid = harness.message(sid, "request", "Real request")["run_id"]
        try:
            self.assertTrue(entered.wait(3))
            harness.cancel(sid)
        finally:
            resume.set()
            harness.session(sid)["current"]["thread"].join(5)
        self.assertEqual([r["outcome"] for r in harness.collect(sid)["results"]], ["cancelled"])
        self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["state"], "cancelled")

    def test_storage_failure_is_fatal_without_unpersisted_mutation(self):
        harness, sid, _ = self.harness()
        with patch.object(harness.plans, "replace", side_effect=Fault("planning", "Unavailable", 503)):
            rid, result = self.complete(harness, sid)
        self.assertEqual((result["outcome"], result["error"]["kind"]), ("error", "planning"))
        self.assertEqual([op["tool"] for op in self.operations], ["ListFiles"])
        self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["revision"], 0)

    def test_atomic_archive_refusal_never_emits_or_persists_success(self):
        triggers = (
            "CREATE TRIGGER refuse_final BEFORE INSERT ON messages WHEN NEW.role='assistant' BEGIN SELECT RAISE(FAIL,'test'); END",
            "CREATE TRIGGER refuse_final BEFORE UPDATE ON run_plans WHEN NEW.state<>'running' BEGIN SELECT RAISE(FAIL,'test'); END",
        )
        for trigger in triggers:
            with self.subTest(trigger=trigger):
                harness, sid, _ = self.harness()
                harness.history.db.execute(trigger)
                rid, result = self.complete(harness, sid)
                self.assertEqual((result["outcome"], result["error"]["kind"]), ("error", "planning"))
                self.assertFalse(result["plan_persisted"])
                self.assertFalse(result["history_persisted"])
                self.assertNotIn("text", result)
                self.assertEqual(harness.plan_get(sid, rid, "alice")["plan"]["state"], "running")
                self.assertFalse(any(e["type"] == "plan" and e["plan"]["state"] == "success"
                                     for e in harness.session(sid)["events"]))
                archived = harness.history_get(sid, "alice")["messages"]
                self.assertEqual([(m["role"], m["status"]) for m in archived], [("user", "running")])
                harness.history.db.execute("DROP TRIGGER refuse_final")

    def test_strict_tenant_budgets_cover_planning_calls_and_release_run_slot(self):
        limits = TenantLimits(":memory:", {"alice": {"daily_model_calls": 6, "daily_token_budget": 1000,
                                                    "token_reservation": 100}})
        harness, sid, _ = self.harness(multiuser_mode=True, tenant_limits=limits)
        _, result = self.complete(harness, sid)
        self.assertEqual((result["outcome"], result["model_calls"]), ("success", 6))
        usage = limits.usage("alice")
        self.assertEqual((usage["model_calls"], usage["reported_tokens"], usage["active_runs"]), (6, 18, 0))


class PlanArchiveHTTPTests(unittest.TestCase):
    def test_owner_archive_survives_restart_without_live_session_or_command_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.sqlite3"
            calls = []
            responses = iter(workflow())
            def sandbox(op, **args):
                calls.append(op)
                return {"error": None, "exit_code": 0, "stdout": "Observed"} if op == "exec" else {}
            harness = Harness(sandbox, lambda *a, **kw: next(responses), Path(tmp) / "traces",
                              history=HistoryStore(path), policy="plan-execute-v2")
            sid = harness.create("c", "demo", "rw", "alice")["session_id"]
            rid = harness.message(sid, "r", "Request")["run_id"]
            harness.session(sid)["current"]["thread"].join(5)
            self.assertEqual(harness.collect(sid)["results"][0]["outcome"], "success")
            harness.close()
            before = len(calls)
            reopened = Harness(sandbox, lambda *a, **kw: self.fail("Restart must not call model"),
                               Path(tmp) / "new-traces", history=HistoryStore(path))
            try:
                with server(reopened) as internal:
                    gateway = Gateway(Remote(internal, "internal"))
                    with server(gateway, {"alice": "alice-test", "bob": "bob-test"}) as public:
                        alice, bob = Client(public, "alice-test"), Client(public, "bob-test")
                        snapshot = alice.plan_get(sid, rid)["plan"]
                        self.assertEqual((snapshot["state"], snapshot["revision"]), ("success", 2))
                        self.assertEqual(gateway.owners, {})
                        for operation in (lambda: bob.plan_get(sid, rid), lambda: alice.plan_get(sid, "unknown")):
                            with self.assertRaises(Fault) as caught:
                                operation()
                            self.assertEqual(caught.exception.status, 403)
                        with self.assertRaises(Fault) as caught:
                            bob.rpc("plan_get", session_id=sid, run_id=rid, owner="alice")
                        self.assertEqual(caught.exception.status, 400)
            finally:
                reopened.close()
            self.assertEqual(len(calls), before)


if __name__ == "__main__":
    unittest.main()
