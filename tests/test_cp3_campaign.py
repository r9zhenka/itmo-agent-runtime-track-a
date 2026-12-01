"""Offline orchestrator tests. Subprocesses, SSH, Docker and models are mocked."""
import argparse
import contextlib
import copy
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

from baf.cases import cases
from scripts.cp3_campaign import (Campaign, DEFAULT_MODEL, POLICIES, RESERVE,
                                  assert_runtime, charged_file, invocation_budget,
                                  pair_config, policy_command, ssh_command)
from scripts.cp3_experiment import attach_record, fingerprint, load_json, source_hashes


class CP3CampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("runtime/harness.py", "baf/cases.py", "baf/code_checks.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# synthetic offline snapshot\n")
        self.config = {"campaign_id": "unit-test-only", "pair_label": "overridden",
                       "model": {"id": DEFAULT_MODEL, "parameters": {"max_tokens": 2048},
                                 "eligibility": {"checked_at": "2026-12-01", "basis": "course-explicit",
                                                 "reference": "course README 0-1"}},
                       "harness": {"id": "custom", "version": "test", "entrypoint": "runtime/harness.py",
                                   "config": {"max_steps": 16}},
                       "environment": {"images": {"service": "sha256:" + "a" * 64,
                                                    "sandbox": "sha256:" + "b" * 64,
                                                    "grader": "sha256:" + "c" * 64},
                                       "resource_limits": {"memory": 268435456}, "transport": "ssh-fuse",
                                       "parallel": 3, "run_timeout": 600, "tool_timeout": 30}}
        self.config_path = self.root / "base.json"
        self.config_path.write_text(json.dumps(self.config))
        self.args = argparse.Namespace(ssh_host="project-a-ubuntu", ssh_config="/home/test/.ssh/config",
                                       server_repo="/home/test/repo with spaces", config=str(self.config_path),
                                       output=str(self.root / "results/campaign"), model=DEFAULT_MODEL,
                                       token_budget=100_000_000, initial_charged=6757, phase="run")
        self.current_policy = "baseline"
        self.commands = []
        self.fail_policy = None
        self.early_code = None
        self.bad_source = False
        self.bad_parameters = False

    def observed(self):
        return {"source_fingerprint": "wrong" if self.bad_source else fingerprint(source_hashes(self.root)),
                "harness": {"policy": self.current_policy, "max_steps": 16, "run_timeout": 600},
                "model": {"id": DEFAULT_MODEL, "mode": "live",
                          "parameters": {"max_tokens": 4096 if self.bad_parameters else 2048}},
                "images": {"service": "sha256:" + "a" * 64, "harness": "sha256:" + "a" * 64,
                           "llm-proxy": "sha256:" + "a" * 64, "sandbox": "sha256:" + "b" * 64}}

    def execute(self, command, **kwargs):
        self.commands.append(command)
        if command[0] == "ssh":
            switch = re.search(r"HARNESS_POLICY=([a-z-]+)", command[-1])
            if switch:
                self.current_policy = switch.group(1)
                return subprocess.CompletedProcess(command, 0, "", "")
            return subprocess.CompletedProcess(command, 0, json.dumps(self.observed()), "")
        if command[0] == "docker":
            return subprocess.CompletedProcess(command, 0, "sha256:" + "c" * 64 + "\n", "")
        def arg(name):
            return command[command.index(name) + 1]
        if self.early_code is not None:
            return subprocess.CompletedProcess(command, self.early_code)
        path = Path(arg("--output"))
        path.parent.mkdir(parents=True, exist_ok=True)
        scored = "--manifest" in command
        manifest = load_json(arg("--manifest")) if scored else None
        tasks = manifest["tasks"] if scored else [arg("--task")]
        repeats = manifest["repeats"] if scored else 1
        rows = []
        for task in tasks:
            for repeat in range(1, repeats + 1):
                passed = self.current_policy != self.fail_policy or task != tasks[0] or repeat != 1
                row = {"task": task, "repeat": repeat, "pass": passed, "reason": "ok" if passed else "test failure",
                       "tokens": 10, "model": {"provider": "live", "model": DEFAULT_MODEL},
                       "harness_policy": self.current_policy, "quality_evaluation": True,
                       "error_kind": None, "pair_label": arg("--pair"), "usage_partial": False,
                       "duration_ms": 100, "generation_ms": 90,
                       "campaign_budget_charged": (len(rows) + 1) * 10}
                rows.append(attach_record(manifest, row) if scored else row)
        with path.open("a") as file:
            for row in rows:
                file.write(json.dumps(row) + "\n")
        Path(arg("--events-output")).write_text("".join(json.dumps({"task": row["task"], "events": []}) + "\n" for row in rows))
        return subprocess.CompletedProcess(command, 0 if all(row["pass"] for row in rows) else 1)

    def campaign(self, phase="run"):
        self.args.phase = phase
        return Campaign(self.args, self.root, self.execute)

    def benchmark_commands(self):
        return [command for command in self.commands if "scripts.benchmark" in command]

    def test_ssh_policy_switch_is_quoted_and_rejects_unsafe_inputs(self):
        for host in ("-oProxyCommand=bad", "user@host;touch bad", "host\nother"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                ssh_command(host, "/tmp/repo", "true")
        for repo in ("relative", "/tmp/repo\nrm -rf", "/tmp/repo\x00"):
            with self.subTest(repo=repo), self.assertRaises(ValueError):
                ssh_command("host", repo, "true")
        command = ssh_command("host", "/tmp/a b;literal", policy_command("plan-execute"))
        self.assertEqual(shlex.split(command[-1])[:3], ["cd", "--", "/tmp/a b;literal"])
        self.assertIn("StrictHostKeyChecking=yes", command)
        with self.assertRaises(ValueError):
            policy_command("baseline;touch bad")

    def test_config_requires_fixed_model_full_suite_and_equal_budget(self):
        for change in ({"model": {"id": "other"}}, {"tasks": ["B1.1"]}, {"repeats": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                pair_config({**self.config, **change}, "baseline", DEFAULT_MODEL)
        changed = copy.deepcopy(self.config)
        changed["harness"]["config"]["max_steps"] = 32
        with self.assertRaises(ValueError):
            pair_config(changed, "baseline", DEFAULT_MODEL)

    def test_global_budget_counts_every_file_without_double_counting_current(self):
        files = [self.root / "first.jsonl", self.root / "second.jsonl"]
        for path, tokens, checkpoint in ((files[0], 20, 40), (files[1], 30, 30)):
            path.write_text(json.dumps({"tokens": tokens, "model": {"provider": "live"},
                                        "campaign_budget_charged": checkpoint}) + "\n")
        self.assertEqual(charged_file(files[0], reserve=10), 40)
        self.assertEqual(invocation_budget(100, files, files[0], reserve=10), 70)
        self.assertEqual(invocation_budget(100, files, self.root / "third.jsonl", reserve=10), 30)

    def test_complete_three_pair_run_continues_on_failure_and_generates_matrix(self):
        self.fail_policy = "baseline"
        campaign = self.campaign()
        with contextlib.redirect_stdout(io.StringIO()):
            status = campaign.run()
        self.assertEqual(status, 1)
        commands = self.benchmark_commands()
        self.assertEqual(len(commands), 3)
        self.assertTrue(all("--manifest" in command and "--resume" not in command for command in commands))
        budgets = [int(command[command.index("--token-budget") + 1]) for command in commands]
        self.assertEqual(budgets, [100_000_000 - 6757, 100_000_000 - 6757 - 1170, 100_000_000 - 6757 - 2340])
        matrix = load_json(Path(self.args.output) / "matrix.json")
        self.assertTrue(matrix["cp3_coverage_complete"])
        self.assertEqual(matrix["observed_runs"], 351)
        self.assertEqual(sum(pair["failed"] for pair in matrix["pairs"]), 1)
        self.assertEqual(self.current_policy, "baseline")
        self.assertFalse((Path(self.args.output) / "campaign.lock").exists())
        self.assertFalse(any(".env" in command[-1] for command in self.commands if command[0] == "ssh"))

    def test_pilots_are_six_separate_files_without_scored_manifests(self):
        self.assertEqual(self.campaign("pilot").run(), 0)
        commands = self.benchmark_commands()
        self.assertEqual(len(commands), 6)
        self.assertTrue(all("--manifest" not in command and "--task" in command for command in commands))
        self.assertEqual(len(list((Path(self.args.output) / "pilot").glob("*.jsonl"))), 12)
        self.assertFalse((Path(self.args.output) / "matrix.json").exists())
        self.assertEqual(list((Path(self.args.output) / "manifests").glob("*")), [])
        self.commands.clear()
        self.assertEqual(self.campaign("pilot").run(), 0)
        self.assertEqual(self.benchmark_commands(), [])

    def test_initial_charge_persists_when_next_invocation_omits_flag(self):
        self.campaign("pilot").run()
        self.args.initial_charged = 0
        campaign = self.campaign()
        self.assertEqual(campaign.initial_charged, 6757)
        self.assertEqual(campaign.run(), 0)
        command = self.benchmark_commands()[6]
        self.assertEqual(int(command[command.index("--token-budget") + 1]), 100_000_000 - 6757 - 60)

    def test_completed_scored_attempts_are_not_rerun(self):
        campaign = self.campaign()
        self.assertEqual(campaign.run(), 0)
        first = [path.read_bytes() for path in sorted((Path(self.args.output) / "manifests").glob("*.json"))]
        self.commands.clear()
        self.assertEqual(self.campaign().run(), 0)
        self.assertEqual(self.benchmark_commands(), [])
        self.assertEqual(first, [path.read_bytes() for path in sorted((Path(self.args.output) / "manifests").glob("*.json"))])

    def test_budget_exit_stops_later_pairs_but_restores_original_policy(self):
        self.early_code = 2
        self.assertEqual(self.campaign().run(), 2)
        self.assertEqual(len(self.benchmark_commands()), 1)
        self.assertEqual(self.current_policy, "baseline")

    def test_interrupted_child_leaves_lock_and_refuses_automatic_resume(self):
        self.early_code = -9
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.campaign().run()
        self.assertTrue((Path(self.args.output) / "campaign.lock").is_file())
        before = len(self.commands)
        with self.assertRaisesRegex(ValueError, "reconcile"):
            self.campaign().run()
        self.assertEqual(before, len(self.commands))

    def test_remote_source_or_parameters_mismatch_prevents_model_calls(self):
        for field in ("bad_source", "bad_parameters"):
            with self.subTest(field=field):
                setattr(self, field, True)
                self.args.output = str(self.root / field)
                with self.assertRaises(ValueError):
                    self.campaign().run()
                self.assertEqual(self.benchmark_commands(), [])
                setattr(self, field, False)


if __name__ == "__main__":
    unittest.main()
