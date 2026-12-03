"""Synthetic v2 control-flow fixtures; no provider, Docker or candidate execution."""
import copy
import json
import tempfile
import unittest
from unittest.mock import Mock

from baf.cases import cases, prompt
from runtime.common import Fault
from runtime.contracts import tool_definitions
from runtime.harness import Harness
from runtime.harness_policy import RunPolicy, STRUCTURED_START
from runtime.llm_proxy import ModelProxy


class StructuredReplayTests(unittest.TestCase):
    def setUp(self):
        self.proxy = ModelProxy()
        self.case = cases()[0]
        self.messages = [{"role": "user", "content": prompt(self.case)},
                         {"role": "user", "content": STRUCTURED_START}]
        self.tools = RunPolicy("plan-execute-v2").tools()

    def complete(self, messages=None):
        return self.proxy.dispatch({"op": "complete", "messages": self.messages if messages is None else messages,
                                    "tools": self.tools})

    def advance(self, result=None):
        response = self.complete()
        message = response["message"]
        self.messages.append(message)
        call = message["tool_calls"][0]
        self.messages.append({"role": "tool", "tool_call_id": call["id"],
                              "content": json.dumps({"error": None} if result is None else result)})
        return call

    def test_dispatch_selects_v2_only_when_write_plan_is_advertised(self):
        self.proxy.replay = Mock(return_value={"legacy": True})
        self.proxy.replay_structured = Mock(return_value={"structured": True})
        request = {"op": "complete", "messages": [], "tools": tool_definitions()}
        self.assertEqual(self.proxy.dispatch(request), {"legacy": True})
        self.proxy.replay_structured.assert_not_called()
        request["tools"] = self.tools
        self.assertEqual(self.proxy.dispatch(request), {"structured": True})
        self.proxy.replay.assert_called_once_with([])
        self.proxy.replay_structured.assert_called_once_with([])

    def test_discovery_plan_fixture_steps_resolution_and_zero_usage(self):
        first = self.complete()
        self.assertEqual((first["provider"], first["model"], first["usage"]),
                         ("synthetic-replay", "fixture-v1", {"total_tokens": 0}))
        call = self.advance()
        self.assertEqual(call["function"], {"name": "ListFiles", "arguments": json.dumps({"path": "."})})
        initial = self.advance({"plan": {"revision": 1}})
        initial_args = json.loads(initial["function"]["arguments"])
        self.assertEqual(initial["function"]["name"], "write_plan")
        self.assertEqual(initial_args["revision"], 0)
        self.assertEqual(initial_args["items"][0]["status"], "in_progress")
        actual = [self.advance()["function"] for _ in self.case["replay"]]
        self.assertEqual(actual, [{"name": step["name"], "arguments": json.dumps(step["arguments"])}
                                  for step in self.case["replay"]])
        resolved = self.advance({"plan": {"revision": 2}})
        self.assertEqual(json.loads(resolved["function"]["arguments"]),
                         {"revision": 1, "items": [{**initial_args["items"][0], "status": "completed"}]})
        final = self.complete()
        self.assertNotIn("tool_calls", final["message"])
        self.assertIn("independent checker", final["message"]["content"])

    def test_unrelated_tool_responses_do_not_skip_discovery_or_fixture_steps(self):
        self.messages.append({"role": "tool", "tool_call_id": "not-an-assistant-call", "content": "{}"})
        self.assertEqual(self.complete()["message"]["tool_calls"][0]["function"]["name"], "ListFiles")
        self.advance()
        self.advance({"plan": {"revision": 1}})
        expected = self.complete()["message"]
        # Matching tool name without its corresponding response is incomplete.
        self.messages.append(copy.deepcopy(expected))
        self.messages.append({"role": "tool", "tool_call_id": "foreign-id", "content": "{}"})
        self.assertEqual(self.complete()["message"], expected)
        # A matching id with the wrong function name must not count either.
        modified = copy.deepcopy(expected)
        modified["tool_calls"][0]["function"]["name"] = "write_plan"
        self.messages.extend([modified, {"role": "tool", "tool_call_id": modified["tool_calls"][0]["id"], "content": "{}"}])
        self.assertEqual(self.complete()["message"], expected)

    def test_deliberate_workspace_command_error_still_counts_as_observation(self):
        self.advance()
        self.advance({"plan": {"revision": 1}})
        first = self.advance({"error": {"kind": "command", "message": "Fixed failing test fixture"}})
        following = self.complete()["message"]["tool_calls"][0]
        self.assertNotEqual(first["id"], following["id"])
        self.assertEqual(following["function"]["name"], self.case["replay"][1]["name"])

    def test_discovery_or_plan_errors_do_not_unlock_workspace_mutations(self):
        self.advance({"error": {"kind": "validation", "message": "No listing"}})
        with self.assertRaisesRegex(Fault, "inspection failed"):
            self.complete()
        self.messages = self.messages[:2]
        self.advance()
        self.advance({"error": {"kind": "conflict", "message": "No saved plan"}})
        with self.assertRaisesRegex(Fault, "initial plan"):
            self.complete()

    def test_arbitrary_second_request_cannot_reuse_previous_bundled_case(self):
        self.advance()
        previous = copy.deepcopy(self.messages)
        previous.extend([{"role": "user", "content": "A new arbitrary request"},
                         {"role": "user", "content": STRUCTURED_START}])
        result = self.complete(previous)["message"]
        self.assertNotIn("tool_calls", result)
        self.assertIn("only supports", result["content"])
        # Even a later real user message lacking a new start must override old context.
        previous = copy.deepcopy(self.messages) + [{"role": "user", "content": "Application control note: arbitrary new content"}]
        self.assertNotIn("tool_calls", self.complete(previous)["message"])

    def test_exact_premature_note_is_control_but_a_user_request_with_that_text_is_not(self):
        policy = RunPolicy("plan-execute-v2")
        control = []
        policy.accept_response({"role": "assistant", "content": "Too early"}, control)
        self.messages.extend(control)
        self.assertEqual(self.complete()["message"]["tool_calls"][0]["function"]["name"], "ListFiles")
        self.messages.extend([control[0], {"role": "user", "content": STRUCTURED_START}])
        self.assertNotIn("tool_calls", self.complete()["message"])

    def test_existing_legacy_fixture_messages_are_unchanged(self):
        messages = [{"role": "user", "content": prompt(self.case)}]
        result = self.proxy.dispatch({"op": "complete", "messages": messages, "tools": tool_definitions()})
        self.assertEqual(result, self.proxy.replay(messages))
        self.assertEqual(result["message"]["tool_calls"][0]["id"], "replay-B1.1-0")
        messages.extend([result["message"], {"role": "tool", "tool_call_id": "replay-B1.1-0", "content": "{}"}])
        second = self.proxy.dispatch({"op": "complete", "messages": messages, "tools": []})
        self.assertEqual(second, self.proxy.replay(messages))
        self.assertEqual(second["message"]["tool_calls"][0]["id"], "replay-B1.1-1")


class StructuredReplayHarnessTests(unittest.TestCase):
    def test_all_39_fixture_control_flows_complete_within_original_16_call_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            operations = []
            proxy = ModelProxy()
            def sandbox(op, **args):
                if op == "exec":
                    operations.append((args["tool"], args["arguments"]))
                    return {"error": None, "exit_code": 0, "stdout": "Fixed synthetic observation", "duration_ms": 0}
                return {}
            def model(op, **args):
                return proxy.dispatch({"op": op, **args})
            harness = Harness(sandbox, model, tmp, policy="plan-execute-v2")
            try:
                for case in cases():
                    with self.subTest(task=case["id"]):
                        operations.clear()
                        sid = harness.create(case["id"], "demo", "rw")["session_id"]
                        run_id = harness.message(sid, "request", prompt(case))["run_id"]
                        thread = harness.session(sid)["current"]["thread"]
                        thread.join(3)
                        self.assertFalse(thread.is_alive())
                        result = harness.collect(sid)["results"][-1]
                        self.assertEqual(result["outcome"], "success", result)
                        self.assertEqual(result["model_calls"], len(case["replay"]) + 4)
                        self.assertLessEqual(result["model_calls"], 16)
                        self.assertEqual(result["tokens"], 0)
                        self.assertEqual(operations, [("ListFiles", {"path": "."}),
                            *[(step["name"], step["arguments"]) for step in case["replay"]]])
                        saved = harness.plan_get(sid, run_id)["plan"]
                        self.assertEqual(saved["state"], "success")
                        self.assertEqual(saved["items"][0]["status"], "completed")
                        model_events = [event for event in harness.session(sid)["events"] if event["type"] == "model"]
                        self.assertTrue(all(event["provider"] == "synthetic-replay" for event in model_events))
                        harness.release(sid)
            finally:
                harness.close()
