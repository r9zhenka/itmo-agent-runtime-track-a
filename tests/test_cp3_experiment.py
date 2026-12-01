"""Synthetic analytics tests; these records are not experimental evidence."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from scripts.cp3_experiment import (analyze, attach_record, basis_analysis,
                                    comparison_markdown, fingerprint, freeze_manifest,
                                    seal_manifest, source_hashes, validate_manifest,
                                    validate_manifests, validate_record_manifest, verify_snapshot)
from scripts.summarize_benchmark import summarize_campaign

TASKS = ["B1.1", "B2.1", "B4.1", "B5.1", "B7.1", "C1"]
BASIS = {"C1": ["B2", "B1", "B7", "B4", "B5"]}


def configuration(label="pair-a", model="test-model-a"):
    return {"campaign_id": "unit-test-only", "pair_label": label,
            "model": {"id": model, "parameters": {"max_tokens": 2048},
                      "eligibility": {"checked_at": "2026-12-01", "basis": "aa-index",
                                      "reference": "https://artificialanalysis.ai/models/unit-test-only",
                                      "score": 40, "baseline_score": 33,
                                      "index_version": "test-v1", "baseline_index_version": "test-v1"}},
            "harness": {"id": "custom", "version": "unit-test-version", "entrypoint": "runtime/harness.py",
                        "config": {"max_steps": 16}},
            "environment": {"images": {"sandbox": "sha256:" + "a" * 64}, "resource_limits": {"memory": 268435456},
                            "transport": "ssh-fuse", "parallel": 3, "run_timeout": 600, "tool_timeout": 30},
            "tasks": TASKS, "repeats": 3}


def record(task="B1.1", repeat=1, passed=True, label="pair-a", model="test-model-a"):
    return {"task": task, "repeat": repeat, "pass": passed, "pair_label": label,
            "model": {"provider": "live", "model": model}, "quality_evaluation": True,
            "harness_policy": "baseline",
            "tokens": 100, "duration_ms": 1000, "generation_ms": 900,
            "error_kind": None, "reason": "ok" if passed else "wrong answer",
            "session_id": "test-session", "trace_id": "test-trace"}


class CP3ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name, content in (("runtime/harness.py", "# fixed harness"),
                              ("baf/cases.py", "# fixed fixture"),
                              ("baf/code_checks.py", "# fixed checker")):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        self.manifest = freeze_manifest(self.root, configuration())

    def three_manifests(self):
        return [freeze_manifest(self.root, configuration("pair-" + suffix, "test-model-" + suffix))
                for suffix in "abc"]

    def test_freeze_excludes_secrets_workspaces_docs_and_binds_selected_sources(self):
        before = source_hashes(self.root)
        (self.root / ".env").write_text("LLM_API_KEY=not-a-real-key")
        (self.root / "workspaces").mkdir()
        (self.root / "workspaces/solution.py").write_text("# candidate")
        (self.root / "docs").mkdir()
        (self.root / "docs/report.md").write_text("mutable report")
        self.assertEqual(before, source_hashes(self.root))
        manifest = freeze_manifest(self.root, configuration())
        self.assertNotIn("not-a-real-key", json.dumps(manifest))
        self.assertEqual(manifest["source_hashes"], before)
        (self.root / "baf/cases.py").write_text("# changed fixture")
        changed = freeze_manifest(self.root, configuration())
        self.assertNotEqual(manifest["fixture_fingerprint"], changed["fixture_fingerprint"])
        self.assertEqual(manifest["checker_fingerprint"], changed["checker_fingerprint"])

    def test_tampered_manifest_and_wrong_component_digests_are_rejected(self):
        changed = copy.deepcopy(self.manifest)
        changed["environment"]["parallel"] = 4
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            validate_manifest(changed)
        for key in ("source_fingerprint", "fixture_fingerprint", "checker_fingerprint", "environment_fingerprint"):
            changed = copy.deepcopy(self.manifest)
            changed[key] = "not-the-digest"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                validate_manifest(seal_manifest(changed))

    def test_comparison_requires_three_distinct_actual_pairs(self):
        manifests = self.three_manifests()
        self.assertEqual(len(validate_manifests(manifests)), 3)
        with self.assertRaisesRegex(ValueError, "at least 3"):
            validate_manifests(manifests[:2])
        renamed = copy.deepcopy(manifests[0])
        renamed["pair_label"] = "renamed-only"
        renamed["harness"]["id"] = "renamed-harness-only"
        renamed["harness"]["version"] = "renamed-version-only"
        with self.assertRaisesRegex(ValueError, "Duplicate actual pair"):
            validate_manifests([manifests[0], seal_manifest(renamed), manifests[2]])

    def test_changed_environment_runtime_fixtures_or_checkers_break_comparability(self):
        configs = self.three_manifests()
        other = configuration("pair-c", "test-model-c")
        other["environment"]["parallel"] = 4
        with self.assertRaisesRegex(ValueError, "environment_fingerprint"):
            validate_manifests(configs[:2] + [freeze_manifest(self.root, other)])
        for name in ("runtime/harness.py", "baf/cases.py", "baf/code_checks.py"):
            path = self.root / name
            old = path.read_text()
            path.write_text(old + "\n# changed")
            changed = freeze_manifest(self.root, configuration("pair-c", "test-model-c"))
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Non-comparable"):
                validate_manifests(configs[:2] + [changed])
            path.write_text(old)

    def test_snapshot_check_detects_runtime_changes_after_freeze(self):
        self.assertTrue(verify_snapshot(self.manifest, self.root))
        (self.root / "runtime/harness.py").write_text("# source changed during run")
        with self.assertRaisesRegex(ValueError, "snapshot changed.*runtime/harness.py"):
            verify_snapshot(self.manifest, self.root)

    def test_generation_parameters_alone_do_not_count_as_another_pair(self):
        altered = copy.deepcopy(self.manifest)
        altered["pair_label"] = "different-max-tokens-only"
        altered["model"]["parameters"]["max_tokens"] = 4096
        third = self.three_manifests()[2]
        with self.assertRaisesRegex(ValueError, "Duplicate actual pair"):
            validate_manifests([self.manifest, seal_manifest(altered), third])

    def test_budget_changes_do_not_create_another_algorithm(self):
        for key, value in (("max_steps", 32), ("run_timeout", 1200), ("context_budget", 360000)):
            changed = copy.deepcopy(self.manifest)
            changed["pair_label"] = "larger-budget"
            changed["harness"]["config"][key] = value
            third = self.three_manifests()[2]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Duplicate actual pair"):
                validate_manifests([self.manifest, seal_manifest(changed), third])

    def test_three_implemented_policies_with_one_model_are_distinct_and_observed(self):
        manifests, rows = [], []
        for policy in ("baseline", "plan-execute", "verify-final"):
            config = configuration("custom-" + policy)
            config["harness"]["config"]["policy"] = policy
            manifest = freeze_manifest(self.root, config)
            manifests.append(manifest)
            for task in TASKS:
                for repeat in (1, 2, 3):
                    row = record(task, repeat, label=config["pair_label"])
                    row["harness_policy"] = policy
                    rows.append(attach_record(manifest, row))
        self.assertEqual(len(validate_manifests(manifests)), 3)
        report = analyze(rows, manifests)
        self.assertTrue(report["complete"])
        self.assertEqual(report["observed_runs"], 54)
        self.assertEqual({row["harness_policy"] for row in rows}, {"baseline", "plan-execute", "verify-final"})
        for missing_or_wrong in (None, "baseline", "verify-final"):
            wrong = {**record(label="custom-plan-execute"), "harness_policy": missing_or_wrong}
            with self.subTest(policy=missing_or_wrong), self.assertRaisesRegex(ValueError, "Observed harness policy"):
                attach_record(manifests[1], wrong)

    def test_unknown_policy_and_policy_comparison_with_changed_budgets_are_rejected(self):
        config = configuration()
        config["harness"]["config"]["policy"] = "renamed-baseline"
        with self.assertRaisesRegex(ValueError, "Harness policy"):
            freeze_manifest(self.root, config)
        other = configuration("pair-b")
        other["harness"]["config"] = {"policy": "plan-execute", "max_steps": 32}
        third = configuration("pair-c", "test-model-c")
        with self.assertRaisesRegex(ValueError, "config beyond policy"):
            validate_manifests([self.manifest, freeze_manifest(self.root, other), freeze_manifest(self.root, third)])

    def test_actual_harness_configuration_can_define_a_second_algorithm(self):
        other = configuration("pair-b")
        other["harness"]["config"] = {"max_steps": 16, "policy": "plan-execute"}
        third = configuration("pair-c", "test-model-c")
        self.assertEqual(len(validate_manifests([self.manifest, freeze_manifest(self.root, other),
                                                freeze_manifest(self.root, third)])), 3)

    def test_environment_facts_cannot_be_empty_or_tag_only_placeholders(self):
        for key, value in (("images", {"sandbox": "project-a-sandbox:latest"}),
                           ("resource_limits", {}), ("transport", ""), ("parallel", True),
                           ("parallel", 5), ("run_timeout", 0), ("tool_timeout", float("inf"))):
            config = configuration()
            config["environment"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                freeze_manifest(self.root, config)

    def test_course_permission_does_not_match_version_digits_only_in_date_suffix(self):
        config = configuration(model="deepseek-ai/DeepSeek-V3-Flash-2041017")
        config["model"]["eligibility"] = {"checked_at": "2026-12-01", "basis": "course-explicit", "reference": "course README 0-1"}
        with self.assertRaisesRegex(ValueError, "explicit DeepSeek Flash"):
            freeze_manifest(self.root, config)
        for identifier in ("deepseek-ai/DeepSeek-V4.1-Flash-1017", "deepseek-ai/DeepSeek-V4.0-Flash"):
            config["model"]["id"] = identifier
            self.assertEqual(freeze_manifest(self.root, config)["model"]["id"], identifier)

    def test_invalid_eligibility_and_obvious_credential_fields_are_rejected(self):
        changes = [lambda c: c["model"]["eligibility"].update(score=1),
                   lambda c: c["model"]["eligibility"].update(baseline_index_version="different"),
                   lambda c: c["model"]["eligibility"].update(checked_at="yesterday"),
                   lambda c: c["model"]["eligibility"].update(basis="course-explicit"),
                   lambda c: c["model"]["parameters"].update(api_key="not-real"),
                   lambda c: c["environment"].update(endpoint="https://user:password@example.test/v1"),
                   lambda c: c["environment"].update(endpoint="https://example.test/?key=not-real")]
        for mutate in changes:
            config = configuration()
            mutate(config)
            with self.subTest(config=config), self.assertRaises(ValueError):
                freeze_manifest(self.root, config)
        config = configuration(model="deepseek-ai/DeepSeek-V4.1-Flash-1017")
        config["model"]["eligibility"] = {"checked_at": "2026-12-01", "basis": "course-explicit",
                                           "reference": "../agentic-course-itmo/projects/README.md#0-1"}
        validate_manifest(freeze_manifest(self.root, config))

    def test_attached_metadata_requires_exact_live_model_and_cannot_be_relabelled(self):
        bound = attach_record(self.manifest, record())
        validate_record_manifest(bound, self.manifest)
        for key in ("campaign_id", "manifest_fingerprint", "harness", "source_fingerprint",
                    "fixture_fingerprint", "checker_fingerprint", "environment_fingerprint"):
            changed = copy.deepcopy(bound)
            changed.pop(key)
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "missing frozen metadata"):
                validate_record_manifest(changed, self.manifest)
        for changes in ({"model": {"provider": "live", "model": "wrong-model"}},
                        {"model": {"provider": "synthetic-replay", "model": "test-model-a"}},
                        {"pair_label": "wrong-label"}, {"campaign_id": "wrong-campaign"},
                        {"repeat": 4}, {"task": "B99.1"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                attach_record(self.manifest, {**record(), **changes})

    def test_failure_before_first_model_event_keeps_unknown_provenance(self):
        failed = {**record(passed=False), "model": None, "quality_evaluation": False,
                  "error_kind": "model", "usage_partial": True, "tokens": 0}
        failed.pop("harness_policy")
        bound = attach_record(self.manifest, failed)
        self.assertIsNone(bound["model"])
        validate_record_manifest(bound, self.manifest)
        with self.assertRaisesRegex(ValueError, "Observed harness policy"):
            attach_record(self.manifest, {**failed, "harness_policy": "verify-final"})
        with self.assertRaisesRegex(ValueError, "Unknown model"):
            attach_record(self.manifest, {**failed, "pass": True})

    def test_basis_ideal_success_failure_and_missing_are_not_overclaimed(self):
        rows = [record(task, repeat) for task in TASKS for repeat in (1, 2, 3)]
        report = summarize_campaign(rows, TASKS, 3)
        basis = basis_analysis(report, rows, BASIS)[0]
        self.assertEqual(basis["status"], "compatible_on_tested_tasks")
        self.assertEqual(basis["weakest_basis_rate"], 1)
        rows[-1]["pass"] = False
        rows[-1]["reason"] = "composite failed"
        basis = basis_analysis(summarize_campaign(rows, TASKS, 3), rows, BASIS)[0]
        self.assertEqual(basis["status"], "observed_counterexample")
        self.assertEqual(basis["failures_to_inspect"][0]["trace_id"], "test-trace")
        partial = rows[:-1]
        basis = basis_analysis(summarize_campaign(partial, TASKS, 3), partial, BASIS)[0]
        self.assertEqual(basis["status"], "inconclusive_missing_data")
        self.assertIsNone(basis["all_basis_pass"])
        missing_basis = [row for row in rows if row["task"] != "B1.1"]
        basis = basis_analysis(summarize_campaign(missing_basis, TASKS, 3), missing_basis, BASIS)[0]
        self.assertEqual(basis["status"], "inconclusive_missing_data")
        rows[-1]["pass"] = True
        rows[0]["pass"] = False
        basis = basis_analysis(summarize_campaign(rows, TASKS, 3), rows, BASIS)[0]
        self.assertEqual(basis["status"], "basis_not_perfect")
        self.assertTrue(basis["composite_all_pass"])

    def test_three_pair_analysis_reuses_spread_and_retains_failure_and_missing(self):
        manifests = self.three_manifests()
        rows = []
        for manifest in manifests:
            for task in TASKS:
                for repeat in (1, 2, 3):
                    if manifest["pair_label"] == "pair-c" and task == "C1" and repeat == 3:
                        continue
                    row = record(task, repeat, not (task == "B1.1" and repeat == 1),
                                 manifest["pair_label"], manifest["model"]["id"])
                    rows.append(attach_record(manifest, row))
        report = analyze(rows, manifests)
        self.assertEqual(report["pair_count"], 3)
        self.assertEqual(report["reported_tokens_total"], 5300)
        self.assertEqual(report["observed_runs"], 53)
        self.assertFalse(report["complete"])
        self.assertFalse(report["cp3_coverage_complete"])
        self.assertEqual(sum(pair["failed"] for pair in report["pairs"]), 3)
        self.assertEqual(report["pairs"][2]["missing_runs"], 1)
        self.assertEqual(report["pairs"][0]["baf"]["B1"]["complete_repeat_rate_spread"]["range"], 1)
        text = comparison_markdown(report)
        self.assertIn("pair-a", text)
        self.assertIn("pair-b", text)
        self.assertIn("pair-c", text)
        self.assertIn("inconclusive_missing_data", text)
        self.assertIn("not proof", text)
        with self.assertRaisesRegex(ValueError, "Duplicate attempt"):
            analyze(rows + [rows[0]], manifests)

    def test_full_cp3_flag_requires_all_registered_tasks_and_live_coverage(self):
        from baf.cases import cases
        manifests, rows = [], []
        for suffix in "abc":
            config = configuration("pair-" + suffix, "test-model-" + suffix)
            config.pop("tasks")
            manifest = freeze_manifest(self.root, config)
            manifests.append(manifest)
            rows.extend(attach_record(manifest, record(case["id"], repeat, label=config["pair_label"],
                                                       model=config["model"]["id"]))
                        for case in cases() for repeat in (1, 2, 3))
        report = analyze(rows, manifests)
        self.assertEqual(report["observed_runs"], 351)
        self.assertTrue(report["cp3_coverage_complete"])
        self.assertEqual(len(report["basis_analysis"]), 12)
        self.assertTrue(all(row["status"] == "compatible_on_tested_tasks" for row in report["basis_analysis"]))


if __name__ == "__main__":
    unittest.main()
