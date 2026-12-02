"""Offline authorization/copy invariants; never start a provider or campaign."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts/cp3_authorized_continuation.py"
spec = importlib.util.spec_from_file_location("authorized_adapter_under_test", MODULE_PATH)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


def user_authorization():
    return {"schema_version": 1, "campaign_id": "cp3-20261201-frozen", "authorized_by": "user",
            "authorized_cap": 200000000, "previous_cap": 100000000,
            "authorization_text": "Да", "authorization_context": "Test-only approval fixture for cap200M, no reruns",
            "authorized_at": "2026-12-02T05:45:00+00:00"}


class AuthorizedContinuationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source, self.output = self.root / "stopped", self.root / "authorized200"
        self.source.mkdir()
        (self.source / "workspaces").mkdir()
        for name in ("manifests", "pilot", "recovery"):
            (self.source / name).mkdir()
        for policy in adapter.POLICIES:
            (self.source / (policy + ".jsonl")).write_text('{"campaign_budget_charged":48985721}\n')
            (self.source / (policy + ".events.jsonl")).write_text('{"events":[]}\n')
        self.old_budget = {"token_budget": 100000000, "initial_charged": 255337}
        (self.source / "budget.json").write_text(json.dumps(self.old_budget) + "\n")
        self.auth_path = self.root / "authorization.json"
        self.auth_path.write_text(json.dumps(user_authorization()))
        self.proof = {"version": adapter.VERSION, "initial_charged": 255337, "prior_charged": 96415844,
                      "remaining_attempts": 63,
                      "preserved_prefixes": {path.name: {"bytes": len(path.read_bytes()), "sha256": adapter.digest(path.read_bytes())}
                                             for path in self.source.glob("*.jsonl")}}

    def test_explicit_200m_user_approval_is_required(self):
        self.assertEqual(adapter.authorization(user_authorization(), "cp3-20261201-frozen")["authorized_cap"], 200000000)
        for key, value in (("authorized_cap", 300000000), ("authorized_cap", "200000000"),
                           ("previous_cap", 0), ("authorized_by", "agent"),
                           ("authorization_text", ""), ("authorization_context", ""),
                           ("campaign_id", "different-campaign"), ("authorized_at", "no timestamp")):
            auth = user_authorization()
            auth[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                adapter.authorization(auth, "cp3-20261201-frozen")

    def test_prepare_keeps_old_prefix_and_reservations_without_double_initial_charge(self):
        old_files = {path.name: path.read_bytes() for path in self.source.iterdir() if path.is_file()}
        adapter.prepare(self.source, self.output, self.proof, self.auth_path)
        self.assertEqual(json.loads((self.output / "budget.json").read_text()),
                         {"token_budget": 200000000, "initial_charged": 255337})
        self.assertEqual(json.loads((self.output / "authorization/previous-budget-100m.json").read_text()), self.old_budget)
        for name, content in old_files.items():
            self.assertEqual((self.source / name).read_bytes(), content)
            if name != "budget.json":
                self.assertEqual((self.output / name).read_bytes(), content)
        self.assertEqual((self.output / "workspaces").resolve(), (self.source / "workspaces").resolve())
        self.assertEqual(json.loads((self.output / "authorization/continuation.json").read_text())["prior_charged"], 96415844)
        adapter.check_prefixes(self.output, self.proof)

    def test_prepare_never_overwrites_original_or_an_existing_output(self):
        with self.assertRaises(ValueError):
            adapter.prepare(self.source, self.source, self.proof, self.auth_path)
        self.output.mkdir()
        with self.assertRaises(ValueError):
            adapter.prepare(self.source, self.output, self.proof, self.auth_path)

    def test_continuation_may_append_but_cannot_rewrite_recorded_prefix(self):
        adapter.prepare(self.source, self.output, self.proof, self.auth_path)
        path = self.output / "verify-final.jsonl"
        with path.open("ab") as file:
            file.write(b'{"new_attempt":true}\n')
        adapter.check_prefixes(self.output, self.proof)
        path.write_bytes(b"X" + path.read_bytes()[1:])
        with self.assertRaisesRegex(ValueError, "prefix changed"):
            adapter.check_prefixes(self.output, self.proof)

    def test_wrong_new_cap_or_initial_charge_is_not_a_continuation(self):
        adapter.prepare(self.source, self.output, self.proof, self.auth_path)
        for value in ({"token_budget": 100000000, "initial_charged": 255337},
                      {"token_budget": 200000000, "initial_charged": 96415844},
                      {"token_budget": 200000000, "initial_charged": 0}):
            (self.output / "budget.json").write_text(json.dumps(value))
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "prior initial charge"):
                adapter.check_prefixes(self.output, self.proof)

    def test_import_guard_refuses_cached_main_package(self):
        fake = types.ModuleType("scripts")
        fake.__file__ = str(self.root / "MAIN/scripts/__init__.py")
        with patch.dict(sys.modules, {"scripts": fake}), self.assertRaisesRegex(ValueError, "standalone"):
            adapter.load_frozen(self.root / "frozen")


if __name__ == "__main__":
    unittest.main()
