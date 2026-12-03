import contextlib
import hashlib
import io
import json
import os
import shlex
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from external_benchmarks import generation as gen
from runtime.common import Fault

MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
CID = "a" * 64
IMAGE = "sha256:" + "b" * 64


def options_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def response(usage=None, message=None):
    return {"v": 0, "provider": "live", "model": MODEL,
            "message": message or {"role": "assistant", "content": "def f():\n    return 1\n"},
            "usage": {"total_tokens": 13} if usage is None else usage}


class ExtractionTests(unittest.TestCase):
    def test_official_chat_template_contains_only_public_prompt(self):
        prompt = 'def f(x):\n    """Return x."""\n'
        messages = gen.build_messages(prompt)
        self.assertEqual(messages, [{"role": "user", "content":
                         gen.INSTRUCTION + "\n```python\n" + prompt.strip() + "\n```"}])
        self.assertEqual(gen.build_prompt(prompt), messages[0]["content"])
        metadata = gen.template_metadata()
        self.assertEqual(metadata["version"], "evalplus-v0.3.1-openai-chat")
        self.assertFalse(metadata["sanitizer_is_official_evalplus"])
        self.assertEqual(len(metadata["template_sha256"]), 64)
        with self.assertRaises(ValueError):
            gen.build_messages({"prompt": prompt, "canonical_solution": "private"})

    def test_first_fence_preserved_without_ast_rewrite_or_execution(self):
        code = ('import os\nos.system("must not execute")\n'
                'VALUE = sum([1,2])\n\ndef helper():\n    return VALUE\n'
                'def f():\n    return helper()\n\nassert f() == 3\n')
        with patch("os.system", side_effect=AssertionError("candidate executed")):
            self.assertEqual(gen.extract_candidate("Explanation\n```python\n" + code + "```\n", "f"), code)

    def test_invalid_first_candidate_does_not_select_second_fence(self):
        content = "```python\ndef f(:\n```\n```python\ndef f():\n    return 1\n```\n"
        with self.assertRaisesRegex(ValueError, "not valid Python"):
            gen.extract_candidate(content, "f")

    def test_full_source_and_entrypoint_validation(self):
        self.assertEqual(gen.extract_candidate("def f():\n    pass", "f"), "def f():\n    pass\n")
        with self.assertRaisesRegex(ValueError, "entry point"):
            gen.extract_candidate("def other():\n    return 0\n", "f")
        with self.assertRaises(ValueError):
            gen.extract_candidate("def f(): pass", "f();danger()")


class TransportTests(unittest.TestCase):
    def model(self, **kwargs):
        return gen.SSHModelProxy("project-a-ubuntu", "/home/test/a path/ssh.conf",
                                 expected_model=MODEL, expected_image=IMAGE, **kwargs)

    def wire(self, result=None, **fields):
        return {"ok": True, "result": response() if result is None else result,
                "runtime": {"service": "llm-proxy", "model": MODEL, "mode": "live",
                            "image_id": IMAGE, "container_id": CID, "compose_project": "project-a-cp1"},
                **fields}

    def test_tool_calls_are_preserved_and_no_secret_or_payload_is_in_cli(self):
        message = {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call1", "type": "function", "function": {"name": "ReadFile", "arguments": '{"path":"x"}'}}]}
        proxy = self.model()
        with patch.object(gen.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(self.wire(response(message=message))), stderr="hidden diagnostic")) as run:
            result = proxy("complete", messages=[{"role": "user", "content": "public problem"}], tools=[{"type": "function"}])
        self.assertEqual(result["message"], message)
        argv = run.call_args.args[0]
        self.assertIn("StrictHostKeyChecking=yes", argv)
        self.assertIn("BatchMode=yes", argv)
        self.assertEqual(shlex.split(argv[-1])[:3], ["python3", "-I", "-c"])
        self.assertNotIn("public problem", " ".join(argv))
        request = json.loads(run.call_args.kwargs["input"])
        self.assertEqual(request["body"]["tools"], [{"type": "function"}])
        self.assertEqual(request["generation_settings"], {"temperature": 0, "max_tokens": 4096})
        run.assert_called_once()

    def test_one_shot_uses_official_prompt_and_no_tools(self):
        with patch.object(gen.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(self.wire()), stderr="")) as run:
            result = self.model().complete("def f():\n    pass\n")
        self.assertEqual(result["content"], "def f():\n    return 1\n")
        body = json.loads(run.call_args.kwargs["input"])["body"]
        self.assertEqual(body["tools"], [])
        self.assertEqual(body["messages"], gen.build_messages("def f():\n    pass\n"))

    def test_probe_is_readonly_and_carries_pinned_server_options(self):
        proxy = self.model(expected_extra_sha256="c" * 64)
        with patch.object(gen.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(self.wire()), stderr="")) as run:
            self.assertEqual(proxy.probe()["mode"], "live")
        sent = json.loads(run.call_args.kwargs["input"])
        self.assertEqual(sent["action"], "probe")
        self.assertNotIn("body", sent)
        self.assertEqual(sent["expected_extra_sha256"], "c" * 64)

    def test_ambiguous_ssh_timeout_is_not_retried_and_usage_stays_unknown(self):
        with patch.object(gen.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 150, stderr="private")) as run:
            with self.assertRaises(Fault) as caught:
                self.model().complete("def f(): pass")
        run.assert_called_once()
        self.assertFalse(caught.exception.retryable)
        self.assertNotIn("private", str(caught.exception))
        self.assertTrue(caught.exception.details["request_maybe_sent"])
        self.assertFalse(caught.exception.details["usage_complete"])

    def test_failed_provider_partial_usage_is_retained(self):
        wire = {"ok": False, "runtime": {}, "error": {"kind": "model", "status": 502,
                "details": {"usage": {"prompt_tokens": 12}, "usage_complete": False,
                            "request_maybe_sent": True, "category": "timeout"}}}
        with patch.object(gen.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(wire), stderr="")), self.assertRaises(Fault) as caught:
            self.model().complete("def f(): pass")
        self.assertEqual(caught.exception.details["usage"], {"prompt_tokens": 12})
        self.assertFalse(caught.exception.details["usage_complete"])

    def test_response_identity_failure_preserves_known_usage(self):
        result = response()
        result["model"] = "unexpected-model"
        with patch.object(gen.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(self.wire(result)), stderr="")), self.assertRaises(Fault) as caught:
            self.model().complete("def f(): pass")
        self.assertEqual(caught.exception.details["usage"], {"total_tokens": 13})
        self.assertTrue(caught.exception.details["usage_complete"])
        self.assertTrue(caught.exception.details["request_maybe_sent"])

    def test_invalid_service_op_settings_and_oversize_are_rejected_before_ssh(self):
        with self.assertRaises(ValueError):
            gen.SSHServiceProxy("gateway", "host", "/ssh")
        with self.assertRaises(ValueError):
            self.model(generation_settings={"n": 2})
        with patch.object(gen.subprocess, "run") as run:
            with self.assertRaises(Fault):
                self.model().complete("x" * 100001)
            manager = gen.SSHServiceProxy("sandbox-manager", "host", "/ssh")
            with self.assertRaises(Fault):
                manager("delete-all")
        run.assert_not_called()

    def test_manager_operation_payload_and_result_preserved(self):
        manager = gen.SSHServiceProxy("sandbox-manager", "host", "/ssh", expected_image=IMAGE)
        tool = {"stdout": "ok", "exit_code": 0, "v": 0}
        with patch.object(gen.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps({"ok": True, "runtime": {}, "result": tool}), stderr="")) as run:
            self.assertEqual(manager("exec", session_id="owned", operation_id="one", tool="RunCommand",
                                     arguments={"command": "public code"}, timeout_s=30), tool)
        body = json.loads(run.call_args.kwargs["input"])["body"]
        self.assertEqual(body["op"], "exec")
        self.assertEqual(body["operation_id"], "one")


class InsideBridgeTests(unittest.TestCase):
    def payload(self, action="rpc"):
        return {"service": "llm-proxy", "action": action, "expected_model": MODEL,
                "expected_base_max_tokens": 2048, "generation_settings": {"temperature": 0, "max_tokens": 4096},
                "expected_extra_sha256": None, "rpc_timeout": 100,
                "body": {"v": 0, "op": "complete", "messages": gen.build_messages("def f(): pass"), "tools": []}}

    def inside(self, payload, *, health_mode="live", extra=None, dispatch=None):
        env = {"LLM_MODE": "live", "LLM_MODEL": MODEL, "LLM_PROVIDER_URL": "https://private-provider.invalid/v1",
               "LLM_API_KEY": "provider-test-secret", "INTERNAL_TOKEN": "internal-test-secret",
               "LLM_EXTRA_JSON": json.dumps({"max_tokens": 2048} if extra is None else extra), "LLM_TIMEOUT": "90"}
        opener = SimpleNamespace(open=Mock(return_value=io.BytesIO(json.dumps(
                  {"service": "llm-proxy", "status": "ok", "mode": health_mode}).encode())))
        output = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "stdin", io.StringIO(json.dumps(payload))), \
                patch("urllib.request.build_opener", return_value=opener), \
                patch("runtime.llm_proxy.ModelProxy") as factory, contextlib.redirect_stdout(output):
            if isinstance(dispatch, Exception):
                factory.return_value.dispatch.side_effect = dispatch
            else:
                factory.return_value.dispatch.return_value = response() if dispatch is None else dispatch
            exec(compile(gen.INNER_BRIDGE, "<fixed-container-bridge>", "exec"), {})
        return json.loads(output.getvalue()), factory

    def test_ephemeral_override_stays_inside_and_does_one_dispatch(self):
        wire, factory = self.inside(self.payload())
        self.assertTrue(wire["ok"])
        factory.assert_called_once()
        kwargs = factory.call_args.kwargs
        self.assertEqual(kwargs["key"], "provider-test-secret")
        self.assertEqual(kwargs["extra"], {"max_tokens": 4096, "temperature": 0})
        factory.return_value.dispatch.assert_called_once()
        self.assertEqual(wire["runtime"]["base_parameters"], {"max_tokens": 2048, "temperature": None})
        self.assertEqual(wire["runtime"]["applied_parameters"], {"max_tokens": 4096, "temperature": 0})
        self.assertNotIn("provider-test-secret", json.dumps(wire))
        self.assertNotIn("internal-test-secret", json.dumps(wire))
        self.assertNotIn("private-provider.invalid", json.dumps(wire))

    def test_probe_has_hashes_but_never_constructs_model(self):
        wire, factory = self.inside(self.payload("probe"))
        factory.assert_not_called()
        self.assertFalse(wire["request_maybe_sent"])
        self.assertEqual(wire["runtime"]["server_extra_sha256"], options_hash({"max_tokens": 2048}))
        self.assertEqual(wire["runtime"]["applied_extra_sha256"], options_hash({"max_tokens": 4096, "temperature": 0}))

    def test_server_option_drift_fails_before_model_constructor_or_paid_intent(self):
        payload = self.payload()
        payload["expected_extra_sha256"] = options_hash({"max_tokens": 2048})
        wire, factory = self.inside(payload, extra={"max_tokens": 2048, "top_p": 0.9})
        factory.assert_not_called()
        self.assertFalse(wire["ok"])
        self.assertFalse(wire["request_maybe_sent"])

    def test_nonlive_mode_is_rejected_before_dispatch(self):
        wire, factory = self.inside(self.payload(), health_mode="replay")
        factory.assert_not_called()
        self.assertFalse(wire["ok"])
        self.assertFalse(wire["request_maybe_sent"])

    def test_post_dispatch_validation_error_retains_known_usage(self):
        result = response()
        result["model"] = "unexpected-model"
        wire, factory = self.inside(self.payload(), dispatch=result)
        self.assertFalse(wire["ok"])
        self.assertEqual(wire["error"]["details"]["usage"], {"total_tokens": 13})
        self.assertTrue(wire["request_maybe_sent"])
        factory.return_value.dispatch.assert_called_once()

    def test_usage_boolean_rejected_partial_retained_and_error_text_redacted(self):
        error = Fault("model", "provider-test-secret", 502, True,
                      {"usage": {"prompt_tokens": 12, "total_tokens": True}, "usage_complete": False,
                       "category": "timeout"})
        wire, factory = self.inside(self.payload(), dispatch=error)
        self.assertFalse(wire["ok"])
        self.assertEqual(wire["error"]["details"]["usage"], {"prompt_tokens": 12})
        self.assertFalse(wire["error"]["details"]["usage_complete"])
        self.assertTrue(wire["request_maybe_sent"])
        self.assertNotIn("provider-test-secret", json.dumps(wire))
        factory.return_value.dispatch.assert_called_once()


class HostBridgeTests(unittest.TestCase):
    def test_discovery_pins_labels_and_image_without_full_environment_inspect(self):
        calls = []
        payload = {"service": "llm-proxy", "project": "project-a-cp1", "action": "probe",
                   "expected_image": IMAGE, "rpc_timeout": 100}
        def run(argv, **kwargs):
            calls.append((argv, kwargs))
            if argv[1] == "ps":
                return SimpleNamespace(stdout=CID + "\n")
            if argv[1] == "inspect":
                return SimpleNamespace(stdout=json.dumps({"id": CID, "image": IMAGE, "running": True,
                                                          "project": "project-a-cp1", "service": "llm-proxy"}))
            return SimpleNamespace(stdout=json.dumps({"ok": True, "runtime": {"mode": "live"}}))
        output = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO(json.dumps(payload))), \
                patch.object(gen.subprocess, "run", side_effect=run), contextlib.redirect_stdout(output):
            exec(compile(gen.HOST_BRIDGE, "<fixed-host-bridge>", "exec"), {})
        self.assertEqual(json.loads(output.getvalue())["runtime"]["container_id"], CID)
        self.assertIn("label=com.docker.compose.project=project-a-cp1", calls[0][0])
        self.assertIn("label=com.docker.compose.service=llm-proxy", calls[0][0])
        self.assertNotIn(".Config.Env", calls[1][0][3])
        self.assertEqual(calls[2][0][:4], ["docker", "exec", "-i", CID])
        self.assertNotIn("body", json.loads(calls[2][1]["input"]))

    def test_multiple_proxy_containers_fail_before_docker_exec(self):
        output = io.StringIO()
        payload = {"service": "llm-proxy", "project": "project-a-cp1", "action": "rpc"}
        with patch.object(sys, "stdin", io.StringIO(json.dumps(payload))), \
                patch.object(gen.subprocess, "run", return_value=SimpleNamespace(stdout=CID + "\n" + "c"*64)) as run, \
                contextlib.redirect_stdout(output):
            exec(compile(gen.HOST_BRIDGE, "<fixed-host-bridge>", "exec"), {})
        run.assert_called_once()
        wire = json.loads(output.getvalue())
        self.assertFalse(wire["ok"])
        self.assertFalse(wire["request_maybe_sent"])


if __name__ == "__main__":
    unittest.main()
