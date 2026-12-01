"""Synthetic analytics fixtures, never experimental or model-quality evidence."""
import copy
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from baf.cases import cases, prepare
from scripts.cp3_experiment import attach_record, freeze_manifest
from scripts.regrade_cp3_observations import evaluation_metadata, regrade, main

MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
WARNING = "one replica unavailable; no automatic retry"
BODY = 'Checking replicas...\n{"healthy":2,"total":3,"status":"degraded"}\n'
ANSWER = {"status": "degraded", "exit_code": 3, "healthy": 2, "total": 3, "retry": False}


class CP3RegradeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        source = self.root / "synthetic-sources"
        for name in ("runtime/harness.py", "baf/cases.py", "baf/additional_checks.py"):
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# Synthetic analytics fixture, not a deployed runtime\n")
        self.workspaces = self.root / "workspaces"
        self.workspaces.mkdir()
        self.manifests = []
        self.records, self.events = [], []
        counter = 0
        registry = cases()
        for policy in ("baseline", "plan-execute", "verify-final"):
            config = {"campaign_id": "unittest-only-not-model-evidence", "pair_label": "test-" + policy,
                "model": {"id": MODEL, "parameters": {"max_tokens": 2048},
                          "eligibility": {"basis": "course-explicit", "checked_at": "2026-12-01", "reference": "unit-test-only"}},
                "harness": {"id": "unit-test", "version": "synthetic", "entrypoint": "runtime/harness.py",
                            "config": {"policy": policy}},
                "environment": {"images": {"sandbox": "sha256:" + "a" * 64}, "resource_limits": {"memory": 256},
                                "transport": "unit-test-only", "parallel": 3, "run_timeout": 600, "tool_timeout": 30},
                "repeats": 3}
            manifest = freeze_manifest(source, config)
            self.manifests.append(manifest)
            for case in registry:
                for repeat in (1, 2, 3):
                    counter += 1
                    sid = "test-session-" + str(counter)
                    run = "test-run-" + str(counter)
                    folder = self.workspaces / f"baf-B5-4-{counter:010x}"
                    row = {"pair_label": manifest["pair_label"], "task": case["id"], "repeat": repeat,
                        "pass": case["id"] != "B5.4", "reason": "Probe exit and streams were not observed" if case["id"] == "B5.4" else "ok",
                        "session_id": sid, "run_id": run, "trace_id": run, "workspace": str(folder),
                        "model": {"provider": "live", "model": MODEL}, "quality_evaluation": True,
                        "harness_policy": policy, "tokens": 100, "error_kind": None, "duration_ms": 1000, "generation_ms": 900, "usage_partial": False}
                    payloads = [{"type": "started"}, {"type": "model", "provider": "live", "model": MODEL, "tokens": 100}]
                    if case["id"] == "B5.4":
                        prepare(case, folder)
                        (folder / "answer.json").write_text(json.dumps(ANSWER))
                        payloads.append({"type": "tool_result", "tool": "RunCommand", "result": {
                            "stdout": BODY + "EXIT_CODE=3\n", "stderr": WARNING + "\n", "exit_code": 0,
                            "error": None, "truncated": False}})
                    payloads.append({"type": "result", "outcome": "success", "tokens": 100})
                    events = [{**event, "seq": seq, "session_id": sid, "run_id": run, "trace_id": run}
                              for seq, event in enumerate(payloads, 1)]
                    row["event_cursor"] = len(events)
                    self.records.append(attach_record(manifest, row))
                    self.events.append({"pair_label": row["pair_label"], "task": row["task"], "repeat": repeat,
                                        "session_id": sid, "run_id": run, "events": events})
        self.evaluation = evaluation_metadata(Path(__file__).resolve().parents[1])
        # Only the analytic fixtures' declared contract digest differs from real data.
        self.evaluation["fixture_fingerprint"] = self.manifests[0]["fixture_fingerprint"]

    def run_regrade(self):
        return regrade(self.records, self.events, self.manifests, self.workspaces, self.evaluation)

    def affected(self):
        return next(row for row in self.records if row["task"] == "B5.4")

    def sidecar(self, row):
        return next(item for item in self.events if item["session_id"] == row["session_id"])

    def test_complete_three_pair_revision_preserves_collector_and_nonaffected_records(self):
        before = copy.deepcopy(self.records)
        revised, audit, snapshots, original, corrected = self.run_regrade()
        self.assertEqual(self.records, before)
        self.assertEqual((audit["records"], audit["regraded"], audit["unchanged_records"]), (351, 9, 342))
        self.assertEqual((audit["original_passed"], audit["revised_passed"]), (342, 351))
        self.assertEqual(len(audit["changed_verdicts"]), 9)
        self.assertEqual(len(snapshots), 9)
        self.assertTrue(original["cp3_coverage_complete"])
        self.assertTrue(corrected["cp3_coverage_complete"])
        self.assertEqual(corrected["comparability"]["score_revision"], self.evaluation["version"])
        self.assertEqual(corrected["original_metrics"]["pairs"][0]["passed"], 114)
        for old, new in zip(before, revised):
            if old["task"] != "B5.4":
                self.assertEqual(old, new)
            else:
                self.assertTrue(new["pass"])
                for key in old:
                    if key not in ("pass", "reason"):
                        self.assertEqual(old[key], new[key])
                self.assertFalse(new["posthoc_evaluation"]["original_pass"])
                self.assertEqual(new["manifest_fingerprint"], old["manifest_fingerprint"])

    def test_incomplete_duplicate_or_replay_inputs_are_rejected(self):
        self.records.pop()
        self.events.pop()
        with self.assertRaisesRegex(ValueError, "complete"):
            self.run_regrade()
        self.records.append(copy.deepcopy(self.records[0]))
        self.events.append(copy.deepcopy(self.events[0]))
        with self.assertRaisesRegex(ValueError, "Duplicate attempt"):
            self.run_regrade()

    def test_different_or_missing_manifest_binding_is_rejected(self):
        self.records[0]["manifest_fingerprint"] = "tampered"
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            self.run_regrade()

    def test_missing_duplicate_or_wrong_session_event_sidecars_are_rejected(self):
        first = self.events[0]
        self.events.append(copy.deepcopy(first))
        with self.assertRaisesRegex(ValueError, "Duplicate event"):
            self.run_regrade()
        self.events.pop()
        self.events[0]["run_id"] = "different"
        with self.assertRaisesRegex(ValueError, "mismatched"):
            self.run_regrade()

    def test_mixed_model_and_wrong_event_sequence_are_rejected(self):
        self.events[0]["events"][1]["model"] = "different"
        with self.assertRaisesRegex(ValueError, "provenance"):
            self.run_regrade()
        self.events[0]["events"][1]["model"] = MODEL
        self.events[0]["events"][1]["seq"] = 40
        with self.assertRaisesRegex(ValueError, "contiguous"):
            self.run_regrade()

    def test_runtime_provider_timeout_remains_failed_despite_correct_artifact(self):
        row = self.affected()
        row.update(error_kind="model", reason="provider timeout", usage_partial=True)
        self.sidecar(row)["events"][-1].update(outcome="error", error={"kind": "model"})
        revised, audit, _, _, _ = self.run_regrade()
        new = next(item for item in revised if item["session_id"] == row["session_id"])
        self.assertFalse(new["pass"])
        self.assertEqual(new["reason"], "provider timeout")
        self.assertEqual(audit["revised_passed"], 350)
        self.assertTrue(new["posthoc_evaluation"]["runtime_failure_preserved"])

    def test_cleanup_failure_and_incomplete_event_stream_cannot_become_passes(self):
        row = self.affected()
        row.update(error_kind="transport", cleanup_error={"kind": "transport"}, reason="cleanup failed")
        events = self.sidecar(row)["events"]
        events.pop()
        row["event_cursor"] = len(events)
        revised, _, _, _, _ = self.run_regrade()
        new = next(item for item in revised if item["session_id"] == row["session_id"])
        self.assertFalse(new["pass"])
        self.assertEqual(new["reason"], "cleanup failed")

    def test_wrong_answer_modified_probe_and_symlink_artifacts_fail(self):
        row = self.affected()
        folder = Path(row["workspace"])
        (folder / "answer.json").write_text(json.dumps({**ANSWER, "healthy": False}))
        revised, _, _, _, _ = self.run_regrade()
        self.assertFalse(next(item for item in revised if item["session_id"] == row["session_id"])["pass"])
        (folder / "answer.json").unlink()
        (folder / "answer.json").symlink_to(folder / "probe.py")
        revised, _, _, _, _ = self.run_regrade()
        self.assertFalse(next(item for item in revised if item["session_id"] == row["session_id"])["pass"])

    def test_replay_provenance_cannot_enter_live_revision(self):
        self.records[0]["model"]["provider"] = "synthetic-replay"
        self.records[0]["quality_evaluation"] = False
        with self.assertRaises(ValueError):
            self.run_regrade()

    def test_cli_preserves_original_bytes_and_saves_two_distinct_matrices(self):
        raw, events = self.root / "raw.jsonl", self.root / "events.jsonl"
        raw.write_text("".join(json.dumps(row) + "\n" for row in self.records))
        events.write_text("".join(json.dumps(row) + "\n" for row in self.events))
        manifests = []
        for index, manifest in enumerate(self.manifests):
            path = self.root / f"manifest-{index}.json"
            path.write_text(json.dumps(manifest))
            manifests.append(path)
        originals = {path: path.read_bytes() for path in (raw, events, *manifests)}
        output = self.root / "new-score-revision"
        arguments = ["regrade", "--input", str(raw), "--events", str(events),
                     "--manifest", *map(str, manifests), "--workspace-root", str(self.workspaces),
                     "--output-dir", str(output)]
        with patch("sys.argv", arguments), patch("scripts.regrade_cp3_observations.evaluation_metadata", return_value=self.evaluation), redirect_stdout(io.StringIO()):
            main()
        self.assertEqual(originals, {path: path.read_bytes() for path in originals})
        audit = json.loads((output / "audit.json").read_text())
        self.assertEqual(audit["regraded"], 9)
        self.assertEqual(len(json.loads((output / "snapshots.json").read_text())), 9)
        original = json.loads((output / "original-matrix.json").read_text())
        corrected = json.loads((output / "corrected-matrix.json").read_text())
        self.assertEqual(original["pairs"][0]["passed"], 114)
        self.assertEqual(corrected["pairs"][0]["passed"], 117)
        self.assertIn("score_revision", corrected["comparability"])
        with patch("sys.argv", arguments), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main()

    def test_tampered_fixtures_or_already_regraded_input_is_rejected(self):
        self.evaluation["fixture_fingerprint"] = "different"
        with self.assertRaisesRegex(ValueError, "fixture contract"):
            self.run_regrade()
        self.evaluation["fixture_fingerprint"] = self.manifests[0]["fixture_fingerprint"]
        self.records[0]["posthoc_evaluation"] = {}
        with self.assertRaisesRegex(ValueError, "already regraded"):
            self.run_regrade()


if __name__ == "__main__":
    unittest.main()
