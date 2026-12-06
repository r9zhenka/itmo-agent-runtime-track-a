"""Stdlib-only adapter tests; synthetic fixtures do not measure model quality."""
import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from external_benchmarks.humaneval_data import (FULL_COUNT, load_dataset, parse_dataset,
    pilot_task_ids, prepare_dataset, sha256)
from external_benchmarks.humaneval_grader import HumanEvalGrader


def dataset_bytes():
    return b"".join((json.dumps({"task_id": f"HumanEval/{n}", "prompt": "def f(x):\n",
        "entry_point": "f", "canonical_solution": "    return x\n", "base_input": [[1], [2]],
        "plus_input": [[3]], "atol": 0, "contract": ""}) + "\n").encode() for n in range(FULL_COUNT))


class FakeEngine:
    def __init__(self, mode="pass"):
        self.mode, self.configs, self.removed, self.cleaned = mode, [], [], []
        self.request_data = None
        self.pings = 0

    def ping(self):
        self.pings += 1

    def request(self, method, path):
        return {"Id": "sha256:test-only-image"}

    def create(self, config):
        self.configs.append(config)
        request = Path(config["HostConfig"]["Mounts"][1]["Source"]) / "request.json"
        self.request_data = json.loads(request.read_text())
        if self.mode == "create_failure":
            raise RuntimeError("ambiguous create")
        return "fixture-container"

    def start(self, cid):
        if self.mode == "start_failure":
            raise RuntimeError("start failed")

    def inspect(self, cid):
        return {"Running": self.mode == "timeout", "ExitCode": 1 if self.mode == "exit_failure" else 0,
                "OOMKilled": False}

    def logs(self, cid):
        request = self.request_data
        result = {"task_id": request["task_id"], "nonce": request["nonce"], "evalplus_version": "0.3.1",
                  "source_sha256": sha256(request["source"].encode()), "base_status": "pass", "plus_status": "pass",
                  "base_checked": 2, "plus_checked": 1, "base_expected": 2, "plus_expected": 1,
                  "base_pass": True, "plus_pass": True}
        if self.mode == "base_fail":
            result.update(base_status="fail", base_pass=False)
        elif self.mode == "plus_fail":
            result.update(plus_status="fail", plus_pass=False)
        elif self.mode == "omitted_plus":
            del result["plus_checked"]
        elif self.mode == "short_pass":
            result["plus_checked"] = 0
        elif self.mode == "wrong_task":
            result["task_id"] = "HumanEval/2"
        elif self.mode == "boolean_count":
            result["plus_checked"] = True
        return {"stdout": json.dumps(result), "stderr": "", "truncated": self.mode == "truncated"}

    def remove(self, cid):
        self.removed.append(cid)
        if self.mode == "cleanup_failure":
            raise RuntimeError("remove failed")

    def cleanup(self, instance):
        self.cleaned.append(instance)


class DataTests(unittest.TestCase):
    def test_all164_ids_fields_and_deterministic_twenty(self):
        tasks = parse_dataset(dataset_bytes())
        self.assertEqual(len(tasks), 164)
        self.assertEqual(list(tasks)[-1], "HumanEval/163")
        pilot = pilot_task_ids(tasks)
        self.assertEqual(len(pilot), 20)
        self.assertEqual(pilot, pilot_task_ids(dict(reversed(list(tasks.items()))), seed=42))
        self.assertNotEqual(pilot, pilot_task_ids(tasks, seed=43))
        self.assertEqual(len(set(pilot)), 20)
        self.assertEqual(pilot[0], "HumanEval/0")

    def test_missing_duplicate_invalid_fields_and_nonfinite_rejected(self):
        rows = dataset_bytes().splitlines()
        for data in (b"\n".join(rows[:-1]), b"\n".join(rows + [rows[0]])):
            with self.assertRaises(ValueError):
                parse_dataset(data)
        task = json.loads(rows[0])
        for field in ["contract", "plus_input", "entry_point"]:
            bad = {k: v for k, v in task.items() if k != field}
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse_dataset(json.dumps(bad).encode(), require_full=False)
        task["atol"] = float("inf")
        with self.assertRaises(ValueError):
            parse_dataset(json.dumps(task).encode(), require_full=False)

    def test_dataset_reader_rejects_symlinks_hardlinks_and_hash_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.jsonl"
            path.write_bytes(dataset_bytes())
            self.assertEqual(len(load_dataset(path, expected_sha256=sha256(path.read_bytes()))), 164)
            with self.assertRaises(ValueError):
                load_dataset(path, expected_sha256="0" * 64)
            link = Path(tmp) / "link"
            link.symlink_to(path)
            with self.assertRaises(OSError):
                load_dataset(link)
            link.unlink()
            os.link(path, link)
            with self.assertRaises(ValueError):
                load_dataset(path)

    def test_import_preserves_original_bytes_and_manifest_without_network_on_reuse(self):
        data = dataset_bytes()
        compressed = gzip.compress(data)
        with tempfile.TemporaryDirectory() as tmp, patch("external_benchmarks.humaneval_data.GZIP_SHA256", sha256(compressed)), \
                patch("external_benchmarks.humaneval_data.JSONL_SHA256", sha256(data)), \
                patch("urllib.request.urlopen", return_value=io.BytesIO(compressed)):
            manifest = prepare_dataset(tmp)
            self.assertEqual(Path(manifest["dataset_path"]).read_bytes(), data)
            self.assertEqual(manifest["task_count"], 164)
            self.assertEqual(len(manifest["pilot_task_ids"]), 20)
            with patch("urllib.request.urlopen", side_effect=AssertionError("must reuse pinned cached bytes")):
                self.assertEqual(prepare_dataset(tmp), manifest)


class GraderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "dataset.jsonl"
        self.path.write_bytes(dataset_bytes())
        self.pin = patch("external_benchmarks.humaneval_grader.JSONL_SHA256", sha256(self.path.read_bytes()))
        self.pin.start()

    def tearDown(self):
        self.pin.stop()
        self.tmp.cleanup()

    def grade(self, mode="pass", source="def f(x): return x", task_ids=None):
        engine = FakeEngine(mode)
        grader = HumanEvalGrader(engine=engine, wall_timeout=0.01 if mode == "timeout" else 1)
        report = grader.grade(self.path, [{"task_id": "HumanEval/0", "source": source}],
                              task_ids=task_ids or ["HumanEval/0"])
        return report, engine

    def test_base_and_plus_required_and_subset_not_full164(self):
        report, engine = self.grade()
        self.assertEqual((report["passed"], report["base_passed"], report["plus_passed"]), (1, 1, 1))
        self.assertEqual(report["scope"], "subset")
        self.assertEqual(report["dataset_total"], 164)
        self.assertEqual(report["selected_task_ids"], ["HumanEval/0"])
        self.assertEqual(engine.removed, ["fixture-container"])
        for mode in ("base_fail", "plus_fail"):
            with self.subTest(mode=mode):
                row = self.grade(mode)[0]["results"][0]
                self.assertFalse(row["pass"])
                self.assertIsNone(row["error"])

    def test_incomplete_or_malformed_official_reply_never_passes(self):
        for mode in ("omitted_plus", "short_pass", "wrong_task", "boolean_count", "truncated", "exit_failure"):
            with self.subTest(mode=mode):
                row, engine = self.grade(mode)
                self.assertFalse(row["results"][0]["pass"])
                self.assertEqual(row["results"][0]["error"]["kind"], "grader")
                self.assertEqual(engine.removed, ["fixture-container"])

    def test_timeout_start_and_ambiguous_create_are_cleaned(self):
        for mode in ("timeout", "start_failure", "create_failure", "cleanup_failure"):
            with self.subTest(mode=mode):
                report, engine = self.grade(mode)
                self.assertFalse(report["results"][0]["pass"])
                if mode == "create_failure":
                    self.assertEqual(len(engine.cleaned), 1)
                else:
                    self.assertEqual(engine.removed, ["fixture-container"])
                self.assertEqual(report["results"][0]["error"]["kind"], "timeout" if mode == "timeout" else "cleanup" if mode == "cleanup_failure" else "grader")

    def test_stopped_response_arriving_after_deadline_is_not_accepted(self):
        class SlowStopped(FakeEngine):
            def inspect(self, cid):
                time.sleep(0.02)
                return {"Running": False, "ExitCode": 0, "OOMKilled": False}
        engine = SlowStopped()
        report = HumanEvalGrader(engine=engine, wall_timeout=0.01).grade(self.path,
            [{"task_id": "HumanEval/0", "source": "def f(x): return x"}])
        self.assertFalse(report["results"][0]["pass"])
        self.assertEqual(report["results"][0]["error"]["kind"], "timeout")
        self.assertEqual(engine.removed, ["fixture-container"])

    def test_missing_candidates_recorded_and_no_silent_unknown_or_duplicate_ids(self):
        engine = FakeEngine()
        grader = HumanEvalGrader(engine=engine)
        report = grader.grade(self.path, [], task_ids=["HumanEval/0", "HumanEval/1"])
        self.assertEqual(len(report["results"]), 2)
        self.assertTrue(all(r["error"]["kind"] == "missing_candidate" for r in report["results"]))
        self.assertEqual(engine.pings, 0)
        candidate = {"task_id": "HumanEval/0", "source": "pass"}
        for candidates, ids in (([], None), ([candidate, candidate], None),
                                ([{**candidate, "task_id": "HumanEval/164"}], None),
                                ([candidate], ["HumanEval/1"])):
            with self.subTest(candidates=candidates), self.assertRaises(ValueError):
                grader.grade(self.path, candidates, task_ids=ids)

    def test_host_never_executes_source_and_container_has_no_secrets_or_socket(self):
        sentinel = Path(self.tmp.name) / "host-must-not-execute"
        source = "from pathlib import Path\nPath(" + repr(str(sentinel)) + ").touch()\ndef f(x): return x"
        with patch.dict(os.environ, {"LLM_API_KEY": "SECRET-CANARY", "CLIENT_TOKEN": "SECRET-CANARY"}):
            report, engine = self.grade(source=source)
        self.assertFalse(sentinel.exists())
        config = engine.configs[0]
        self.assertEqual(config["User"], "1000:1000")
        self.assertNotIn("SECRET-CANARY", json.dumps(config))
        host = config["HostConfig"]
        self.assertEqual(host["NetworkMode"], "none")
        self.assertTrue(host["ReadonlyRootfs"])
        self.assertEqual(host["CapDrop"], ["ALL"])
        self.assertTrue(all(mount["ReadOnly"] for mount in host["Mounts"]))
        self.assertNotIn("docker.sock", json.dumps(host["Mounts"]))
        self.assertEqual(host["PidsLimit"], 64)
        self.assertEqual(host["Memory"], host["MemorySwap"])
        self.assertEqual(host["NanoCpus"], 1000000000)
        self.assertIn("noexec", host["Tmpfs"]["/tmp"])
        self.assertIn("not tamper-proof", report["oracle_boundary"])


if __name__ == "__main__":
    unittest.main()
