"""Offline campaign-control regressions; mocked runs never contact an LLM/Docker."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import benchmark
from scripts.cp3_experiment import attach_record, freeze_manifest


class FakeClient:
    def __init__(self, *args, **kwargs):
        pass

    def close(self):
        pass


class CP3RunnerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name in ("runtime/harness.py", "baf/cases.py", "baf/code_checks.py", "scripts/benchmark.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# frozen synthetic source for offline runner test\n")
        self.output = self.root / "results/runs.jsonl"
        self.manifest_path = self.root / "results/manifest.json"
        self.events_path = self.root / "results/events.jsonl"
        self.tasks = ["B1.1", "B2.1"]
        self.manifest = self.freeze()

    def freeze(self, tasks=None, repeats=2, parallel=1, transport="local-bind"):
        config = {"campaign_id": "offline-runner-test", "pair_label": "test-pair",
                  "model": {"id": "test-model", "parameters": {"max_tokens": 2048},
                            "eligibility": {"checked_at": "2026-12-01", "basis": "aa-index",
                                            "reference": "https://artificialanalysis.ai/models/unit-test-only",
                                            "index_version": "test-v1", "baseline_index_version": "test-v1",
                                            "score": 40, "baseline_score": 33}},
                  "harness": {"id": "custom", "version": "test-version", "entrypoint": "runtime/harness.py",
                              "config": {"max_steps": 16}},
                  "environment": {"images": {"sandbox": "sha256:" + "a" * 64},
                                  "resource_limits": {"memory": 268435456}, "transport": transport,
                                  "parallel": parallel, "run_timeout": 600, "tool_timeout": 30},
                  "tasks": tasks or self.tasks, "repeats": repeats}
        manifest = freeze_manifest(self.root, config)
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(manifest))
        self.manifest = manifest
        return manifest

    @staticmethod
    def result(task="B1.1", repeat=1, passed=True, tokens=10, model="test-model", **extra):
        return {"task": task, "repeat": repeat, "pair_label": "test-pair", "pass": passed, "reason": "ok" if passed else "wrong answer",
                "error_kind": None, "tokens": tokens,
                "model": {"provider": "live", "model": model} if model is not None else None, "harness_policy": "baseline", "quality_evaluation": True,
                "duration_ms": 100, "generation_ms": 90, "usage_partial": False, **extra}

    def previous(self, rows):
        self.output.parent.mkdir(parents=True, exist_ok=True)
        bound = [attach_record(self.manifest, row) for row in rows]
        self.output.write_text("".join(json.dumps(row) + "\n" for row in bound))
        return bound

    def invoke(self, runner=None, extra=(), *, budget=10000, reserve=100, manifest=True):
        argv = ["benchmark", "--root", str(self.root / "workspaces"), "--output", str(self.output),
                "--token", "offline-test-token", "--pair", self.manifest["pair_label"],
                "--repeats", str(self.manifest["repeats"]),
                "--parallel", str(self.manifest["environment"]["parallel"]),
                "--token-budget", str(budget), "--run-token-reserve", str(reserve)]
        if manifest:
            argv.extend(["--manifest", str(self.manifest_path)])
        argv.extend(extra)
        capture = io.StringIO()
        def completed(client, case, root, repeat, **kwargs):
            return self.result(case["id"], repeat)
        with patch("sys.argv", argv), patch.object(benchmark, "__file__", str(self.root / "scripts/benchmark.py")), patch.object(
                benchmark, "settings", return_value={}), patch.object(
                benchmark, "cases", return_value=[{"id": task} for task in self.tasks]), patch.object(
                benchmark, "Client", FakeClient), patch.object(benchmark, "RemoteClient", FakeClient), patch.object(
                benchmark, "run_case", side_effect=runner or completed) as calls, contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
            try:
                status = benchmark.main()
            except SystemExit as exc:
                status = exc.code
        rows = [json.loads(line) for line in self.output.read_text().splitlines()] if self.output.is_file() else []
        return status, rows, calls, capture.getvalue()

    def test_resume_skips_all_recorded_attempts_including_failures(self):
        prior = self.previous([self.result("B1.1", 1, passed=False), self.result("B2.1", 2)])
        status, rows, calls, _ = self.invoke(extra=["--resume"])
        self.assertEqual(status, 1)
        self.assertEqual(calls.call_count, 2)
        self.assertEqual({(call.args[1]["id"], call.args[3]) for call in calls.call_args_list},
                         {("B1.1", 2), ("B2.1", 1)})
        self.assertEqual(rows[:2], prior)
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({(row["task"], row["repeat"]) for row in rows}), 4)
        self.assertFalse(rows[0]["pass"])
        self.assertEqual(rows[-1]["campaign_tokens"], 40)
        self.assertEqual(rows[-1]["campaign_budget_charged"], 40)

    def test_complete_resume_does_not_call_model_or_append_any_rows(self):
        prior = self.previous([self.result(task, repeat) for task in self.tasks for repeat in (1, 2)])
        status, rows, calls, _ = self.invoke(extra=["--resume"])
        self.assertEqual(status, 0)
        calls.assert_not_called()
        self.assertEqual(rows, prior)

    def test_existing_scored_output_requires_explicit_resume(self):
        prior = self.previous([self.result()])
        status, rows, calls, text = self.invoke()
        self.assertEqual(status, 2)
        self.assertIn("already contains attempts", text)
        calls.assert_not_called()
        self.assertEqual(rows, prior)

    def test_resume_requires_manifest_and_rejects_duplicate_attempts(self):
        status, _, calls, text = self.invoke(extra=["--resume"], manifest=False)
        self.assertEqual(status, 2)
        self.assertIn("requires a frozen manifest", text)
        calls.assert_not_called()
        self.previous([self.result(), self.result()])
        status, rows, calls, text = self.invoke(extra=["--resume"])
        self.assertEqual(status, 2)
        self.assertIn("Duplicate", text)
        calls.assert_not_called()
        self.assertEqual(len(rows), 2)

    def test_unknown_usage_from_prior_attempt_consumes_cumulative_budget(self):
        self.previous([self.result(passed=False, tokens=0, model=None, quality_evaluation=False,
                                  error_kind="model", usage_partial=True)])
        status, rows, calls, _ = self.invoke(extra=["--resume"], budget=150, reserve=100)
        self.assertEqual(status, 2)
        calls.assert_not_called()
        self.assertEqual(len(rows), 1)

    def test_reducing_resume_reserve_cannot_erase_previously_charged_usage(self):
        self.previous([self.result(passed=False, tokens=0, model=None, quality_evaluation=False,
                                  error_kind="model", usage_partial=True,
                                  campaign_tokens=0, campaign_budget_charged=100)])
        status, rows, calls, _ = self.invoke(extra=["--resume"], budget=50, reserve=1)
        self.assertEqual(status, 2)
        calls.assert_not_called()
        self.assertEqual(len(rows), 1)

    def test_malformed_prior_verdict_is_rejected_before_more_calls(self):
        self.previous([self.result(passed="false")])
        status, rows, calls, text = self.invoke(extra=["--resume"])
        self.assertEqual(status, 2)
        self.assertIn("boolean", text)
        calls.assert_not_called()
        self.assertEqual(len(rows), 1)

    def test_snapshot_mismatch_prevents_any_model_calls(self):
        (self.root / "runtime/harness.py").write_text("# changed since freeze")
        status, rows, calls, text = self.invoke()
        self.assertEqual(status, 2)
        self.assertIn("snapshot changed", text)
        self.assertEqual(rows, [])
        calls.assert_not_called()

    def test_source_drift_during_campaign_keeps_attempts_but_invalidates_exit(self):
        def drift(client, case, root, repeat, **kwargs):
            (self.root / "runtime/harness.py").write_text("# source changed after preflight")
            return self.result(case["id"], repeat)
        status, rows, calls, text = self.invoke(drift)
        self.assertEqual(status, 3)
        self.assertGreaterEqual(calls.call_count, 1)
        self.assertGreaterEqual(len(rows), 1)
        self.assertIn("snapshot", text.lower())

    def test_runner_cli_pair_repeats_parallel_and_task_selection_are_bound(self):
        for extra in (["--pair", "wrong-pair"], ["--repeats", "1"], ["--parallel", "2"],
                      ["--task", "B1.1"], ["--smoke", "--task", "B2.1"]):
            with self.subTest(extra=extra):
                status, rows, calls, text = self.invoke(extra=extra)
                self.assertEqual(status, 2)
                self.assertIn("differ from frozen manifest", text)
                self.assertEqual(rows, [])
                calls.assert_not_called()

    def test_declared_transport_cannot_switch_from_remote_to_local(self):
        self.freeze(transport="ssh-fuse")
        status, rows, calls, text = self.invoke()
        self.assertEqual(status, 2)
        self.assertIn("transport", text.lower())
        self.assertEqual(rows, [])
        calls.assert_not_called()

    def test_wrong_observed_model_is_preserved_and_stops_future_scheduling(self):
        def wrong_model(client, case, root, repeat, **kwargs):
            return self.result(case["id"], repeat, model="unexpected-model")
        status, rows, calls, _ = self.invoke(wrong_model)
        self.assertEqual(status, 3)
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["model"]["model"], "unexpected-model")
        self.assertFalse(rows[0]["pass"])
        self.assertIn("manifest_error", rows[0])

    def test_events_remain_separate_and_resume_appends_only_new_attempts(self):
        self.previous([self.result("B1.1", 1, passed=False)])
        self.events_path.write_text(json.dumps({"task": "B1.1", "repeat": 1, "events": [{"seq": 1}]}) + "\n")
        def with_events(client, case, root, repeat, **kwargs):
            self.assertTrue(kwargs["capture_events"])
            return self.result(case["id"], repeat, _events=[{"seq": 1, "type": "started"},
                                                          {"seq": 2, "type": "tool_result", "result": {"stdout": "fixed fixture"}}])
        status, rows, calls, _ = self.invoke(with_events, ["--resume", "--events-output", str(self.events_path)])
        self.assertEqual(status, 1)
        self.assertEqual(calls.call_count, 3)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all("_events" not in row and "events" not in row for row in rows))
        events = [json.loads(line) for line in self.events_path.read_text().splitlines()]
        self.assertEqual(len(events), 4)
        self.assertEqual(events[0]["events"], [{"seq": 1}])
        self.assertEqual(events[1]["events"][-1]["result"]["stdout"], "fixed fixture")

    def test_events_and_results_cannot_share_a_path(self):
        status, rows, calls, text = self.invoke(extra=["--events-output", str(self.output)])
        self.assertEqual(status, 2)
        self.assertIn("paths must differ", text)
        self.assertEqual(rows, [])
        calls.assert_not_called()

    def test_events_archival_failure_after_preflight_keeps_completed_result(self):
        self.events_path.write_text("")
        def archive_becomes_unavailable(client, case, root, repeat, **kwargs):
            if self.events_path.is_file():
                self.events_path.unlink()
                self.events_path.mkdir()
            return self.result(case["id"], repeat, _events=[{"seq": 1, "type": "started"}])
        status, rows, calls, text = self.invoke(archive_becomes_unavailable,
                                                ["--events-output", str(self.events_path)])
        self.assertEqual(status, 3)
        self.assertGreaterEqual(calls.call_count, 1)
        self.assertGreaterEqual(len(rows), 1)
        self.assertEqual(rows[0]["model"]["model"], "test-model")

    def test_invalid_events_destination_is_detected_before_any_paid_attempt(self):
        self.events_path.mkdir()
        status, rows, calls, text = self.invoke(extra=["--events-output", str(self.events_path)])
        self.assertEqual(status, 2)
        calls.assert_not_called()
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
