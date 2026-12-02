"""Offline admission/concurrency regressions; no provider or Docker calls."""
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from runtime.common import Fault
from runtime.harness import Harness
from runtime.history import HistoryStore
from runtime.tenant_limits import TenantLimits, multiuser_enabled, profiles


PROFILE = {"max_sessions": 2, "max_runs": 1, "daily_model_calls": 3,
           "daily_token_budget": 200, "token_reservation": 100}


def answer(tokens=7):
    return {"message": {"role": "assistant", "content": "done"},
            "usage": {"total_tokens": tokens}}


class TenantLedgerTests(unittest.TestCase):
    def limits(self, **kwargs):
        limits = TenantLimits(":memory:", {"alice": PROFILE, "bob": PROFILE}, **kwargs)
        self.addCleanup(limits.close)
        return limits

    def test_strict_configuration_and_unknown_identity_fail_closed(self):
        for bad in ({}, [], {"alice": {"oops": 1}}, {"alice": {"max_runs": True}},
                    {"alice": {"max_sessions": 0}}, {"alice": {"max_archived_runs": 0}},
                    {"alice": {"max_reply_bytes": 255}}, {"alice": {"max_reply_bytes": 1048577}}, {" alice": {}},
                    {"alice": {"token_reservation": 201, "daily_token_budget": 200}}):
            with self.subTest(config=bad), self.assertRaises(ValueError):
                profiles(bad)
        for bad in (1, 0, None, "true", "", "false"):
            with self.subTest(mode=bad), self.assertRaises(ValueError):
                multiuser_enabled(bad)
        self.assertTrue(multiuser_enabled("1"))
        self.assertFalse(multiuser_enabled("0"))
        limits = self.limits()
        with self.assertRaises(Fault) as caught:
            limits.open_session("default", "s")
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(limits.usage("alice")["active_sessions"], 0)
        with patch.dict(os.environ, {"TENANT_LIMITS_JSON": '{"alice":{},"alice":{}}'}):
            with self.assertRaises(ValueError):
                TenantLimits.from_environment()

    def test_sessions_and_owner_run_limits_are_independent(self):
        limits = self.limits(global_run_limit=2)
        limits.open_session("alice", "a1")
        limits.open_session("alice", "a2")
        with self.assertRaises(Fault) as caught:
            limits.open_session("alice", "a3")
        self.assertEqual(caught.exception.status, 429)
        limits.open_session("bob", "b1")
        limits.start_run("alice", "a1", "r1")
        with self.assertRaises(Fault):
            limits.start_run("alice", "a2", "r2")
        limits.start_run("bob", "b1", "r3")
        self.assertEqual(limits.usage("bob")["global_active_runs"], 2)
        limits.finish_run("r1")
        limits.finish_run("r1")
        limits.release_session("a1")
        limits.release_session("a1")
        limits.open_session("alice", "a3")
        limits.start_run("alice", "a2", "r2")
        self.assertEqual(limits.usage("alice")["active_runs"], 1)
        with self.assertRaises(Fault):
            limits.reserve_model("bob", "r2", "wrong")

    def test_lifetime_admissions_survive_release_failure_restart_and_midnight(self):
        now = [1735689599]
        profile = {**PROFILE, "max_archived_sessions": 2, "max_archived_runs": 2}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "limits.sqlite3"
            limits = TenantLimits(path, {"alice": profile}, clock=lambda: now[0])
            try:
                limits.open_session("alice", "s1")
                limits.start_run("alice", "s1", "r1")
                limits.finish_run("r1")
                limits.start_run("alice", "s1", "r2")
                limits.release_session("s1")
            finally:
                limits.close()
            now[0] += 2
            limits = TenantLimits(path, {"alice": profile}, clock=lambda: now[0])
            try:
                limits.open_session("alice", "s2")
                with self.assertRaises(Fault) as caught:
                    limits.start_run("alice", "s2", "r3")
                self.assertEqual(caught.exception.kind, "quota")
                self.assertEqual(limits.db.execute("SELECT count(*) FROM tenant_runs").fetchone()[0], 2)
                limits.release_session("s2")
                with self.assertRaises(Fault):
                    limits.open_session("alice", "s3")
                self.assertEqual(limits.db.execute("SELECT count(*) FROM tenant_sessions").fetchone()[0], 2)
            finally:
                limits.close()

    def test_global_run_admission_is_atomic_across_owners(self):
        limits = self.limits(global_run_limit=1)
        limits.open_session("alice", "a")
        limits.open_session("bob", "b")
        barrier, successes, errors = threading.Barrier(3), [], []
        def admit(owner, sid):
            barrier.wait(timeout=3)
            try:
                limits.start_run(owner, sid, "r-" + owner)
                successes.append(owner)
            except Fault as exc:
                errors.append(exc.status)
        workers = [threading.Thread(target=admit, args=(owner, sid))
                   for owner, sid in (("alice", "a"), ("bob", "b"))]
        for worker in workers:
            worker.start()
        barrier.wait(timeout=3)
        for worker in workers:
            worker.join(3)
            self.assertFalse(worker.is_alive())
        self.assertEqual(len(successes), 1)
        self.assertEqual(errors, [429])
        self.assertEqual(limits.usage("alice")["global_active_runs"], 1)

    def test_reservations_settle_idempotently_and_unknown_usage_stays_held(self):
        limits = self.limits()
        limits.open_session("alice", "a")
        limits.start_run("alice", "a", "r")
        limits.reserve_model("alice", "r", "c1")
        limits.settle_model("c1", tokens=30)
        limits.settle_model("c1", tokens=30)
        with self.assertRaises(Fault):
            limits.reserve_model("alice", "r", "c1")
        with self.assertRaises(Fault):
            limits.settle_model("c1", tokens=0)
        limits.reserve_model("alice", "r", "c2")
        limits.settle_model("c2", known_tokens=40)
        limits.settle_model("c2", known_tokens=20)
        self.assertEqual(limits.usage("alice")["charged_tokens"], 130)
        self.assertEqual(limits.usage("alice")["reported_tokens"], 70)
        with self.assertRaises(Fault) as caught:
            limits.reserve_model("alice", "r", "c3")
        self.assertEqual(caught.exception.kind, "quota")
        self.assertEqual(limits.usage("alice")["model_calls"], 2)
        limits.settle_model("c2", tokens=40)
        limits.reserve_model("alice", "r", "c3")
        limits.settle_model("c3", tokens=0)
        with self.assertRaises(Fault):
            limits.reserve_model("alice", "r", "c4")
        self.assertEqual(limits.usage("alice")["model_calls"], 3)

    def test_known_usage_cannot_be_erased_and_overshoot_blocks_new_admission(self):
        limits = self.limits()
        limits.open_session("alice", "a")
        limits.start_run("alice", "a", "r")
        limits.reserve_model("alice", "r", "c1")
        limits.settle_model("c1", known_tokens=120)
        with self.assertRaises(Fault):
            limits.settle_model("c1", tokens=100)
        limits.settle_model("c1", tokens=220)
        self.assertEqual(limits.usage("alice")["charged_tokens"], 220)
        with self.assertRaises(Fault):
            limits.reserve_model("alice", "r", "c2")

    def test_midnight_settlement_is_charged_to_original_admission_day(self):
        now = [1735689599]  # 2024-12-31 UTC, one second before midnight.
        limits = self.limits(clock=lambda: now[0])
        limits.open_session("alice", "a")
        limits.start_run("alice", "a", "r")
        limits.reserve_model("alice", "r", "c1")
        now[0] += 2
        limits.settle_model("c1", tokens=30)
        self.assertEqual(limits.usage("alice", "2024-12-31")["charged_tokens"], 30)
        self.assertEqual(limits.usage("alice")["model_calls"], 0)
        limits.reserve_model("alice", "r", "c2")
        self.assertEqual(limits.usage("alice")["charged_tokens"], 100)

    def test_exclusive_restart_releases_slots_but_preserves_unknown_reservations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "quota.sqlite3"
            limits = TenantLimits(path, {"alice": PROFILE})
            try:
                limits.open_session("alice", "s")
                limits.start_run("alice", "s", "r")
                limits.reserve_model("alice", "r", "c")
                with self.assertRaises(ValueError):
                    TenantLimits(path, {"alice": PROFILE})
                self.assertEqual(limits.usage("alice")["active_runs"], 1)
            finally:
                limits.close()
            restarted = TenantLimits(path, {"alice": PROFILE})
            try:
                self.assertEqual(restarted.usage("alice"), {"model_calls": 1, "charged_tokens": 100,
                    "reported_tokens": 0, "active_sessions": 0, "active_runs": 0, "global_active_runs": 0})
                self.assertEqual(restarted.db.execute("SELECT state FROM model_admissions").fetchone()[0], "held")
                with self.assertRaises(Fault):
                    restarted.reserve_model("alice", "r", "replay")
                restarted.open_session("alice", "new")
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            finally:
                restarted.close()


class HarnessTenantTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.provisions = []
        self.calls = []
        self.limits = TenantLimits(":memory:", {"alice": PROFILE, "bob": PROFILE}, global_run_limit=1)
        self.addCleanup(self.limits.close)

    def sandbox(self, op, **args):
        self.provisions.append((op, args))
        return {}

    def harness(self, model=None, history=None):
        harness = Harness(self.sandbox, model or self.model, self.tmp.name, history=history,
                          multiuser_mode=True, tenant_limits=self.limits)
        self.addCleanup(harness.history.close)
        return harness

    def model(self, *args, **kwargs):
        self.calls.append(kwargs)
        return answer()

    def join(self, harness, sid):
        worker = harness.session(sid)["current"]["thread"]
        worker.join(3)
        self.assertFalse(worker.is_alive())

    def test_owner_forwarding_create_quotas_and_retries_do_not_leak(self):
        harness = self.harness()
        sid = harness.create("a", "a", "rw", owner="alice")["session_id"]
        self.assertEqual(self.provisions[0][1]["owner"], "alice")
        self.assertEqual(harness.create("a", "a", "rw", owner="alice")["session_id"], sid)
        harness.create("a2", "b", "ro", owner="alice")
        with self.assertRaises(Fault):
            harness.create("a3", "c", "rw", owner="alice")
        with self.assertRaises(Fault):
            harness.create("default", "c", "rw")
        self.assertEqual(len(self.provisions), 2)
        harness.create("b", "c", "rw", owner="bob")
        harness.release(sid)
        harness.release(sid)
        self.assertEqual(self.limits.usage("alice")["active_sessions"], 1)
        harness.create("a3", "c", "rw", owner="alice")

    def test_legacy_mode_does_not_require_profiles_or_forward_owner(self):
        with patch.dict(os.environ, {"TENANT_LIMITS_JSON": "invalid"}):
            harness = Harness(self.sandbox, self.model, self.tmp.name)
            self.addCleanup(harness.history.close)
            harness.create("legacy", "w", "rw")
        self.assertNotIn("owner", self.provisions[0][1])
        with self.assertRaises(ValueError):
            Harness(self.sandbox, self.model, self.tmp.name, multiuser_mode=True)

    def test_create_history_and_provision_failure_roll_back_owner_slot(self):
        history = HistoryStore()
        harness = self.harness(history=history)
        with patch.object(history, "create", side_effect=Fault("history", "unavailable", 503)):
            with self.assertRaises(Fault):
                harness.create("bad", "w", "rw", owner="alice")
        self.assertEqual([op for op, _ in self.provisions], ["provision", "release"])
        self.assertEqual(self.limits.usage("alice")["active_sessions"], 0)
        harness.sandbox = lambda *a, **kw: (_ for _ in ()).throw(Fault("transport", "gone", 503))
        with self.assertRaises(Fault):
            harness.create("bad2", "w", "rw", owner="alice")
        self.assertEqual(self.limits.usage("alice")["active_sessions"], 0)

    def test_model_quota_enforced_before_rpc_and_retry_not_charged_twice(self):
        harness = self.harness()
        sid = harness.create("c", "w", "rw", owner="alice")["session_id"]
        for i in range(3):
            accepted = harness.message(sid, str(i), "hello")
            self.join(harness, sid)
            self.assertEqual(accepted, harness.message(sid, str(i), "hello"))
        harness.message(sid, "over", "hello")
        self.join(harness, sid)
        results = harness.collect(sid)["results"]
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.limits.usage("alice")["model_calls"], 3)
        self.assertEqual(self.limits.usage("alice")["reported_tokens"], 21)
        self.assertEqual(results[-1]["error"]["kind"], "quota")
        self.assertEqual(results[-1]["model_calls"], 0)
        self.assertEqual(self.limits.usage("alice")["active_runs"], 0)

    def test_exhausted_model_quota_cannot_write_unbounded_history(self):
        self.limits.close()
        self.limits = TenantLimits(":memory:", {"alice": {**PROFILE, "daily_model_calls": 1,
                                                         "max_archived_runs": 3}})
        self.addCleanup(self.limits.close)
        harness = self.harness()
        sid = harness.create("c", "w", "rw", owner="alice")["session_id"]
        for i in range(3):
            harness.message(sid, str(i), "x" * 16000)
            self.join(harness, sid)
        self.assertEqual(len(self.calls), 1)
        for i in range(3, 10):
            with self.assertRaises(Fault) as caught:
                harness.message(sid, str(i), "x" * 16000)
            self.assertEqual(caught.exception.kind, "quota")
        self.assertEqual(harness.history.db.execute("SELECT count(*) FROM messages").fetchone()[0], 6)
        self.assertEqual(self.limits.db.execute("SELECT count(*) FROM tenant_runs").fetchone()[0], 3)
        self.assertEqual(len(harness.collect(sid)["results"]), 3)

    def test_create_release_cycles_are_lifetime_bounded(self):
        self.limits.close()
        self.limits = TenantLimits(":memory:", {"alice": {**PROFILE, "max_archived_sessions": 2}})
        self.addCleanup(self.limits.close)
        harness = self.harness()
        for i in range(2):
            sid = harness.create(str(i), "w", "rw", owner="alice")["session_id"]
            harness.release(sid)
        for i in range(2, 5):
            with self.assertRaises(Fault) as caught:
                harness.create(str(i), "w", "rw", owner="alice")
            self.assertEqual(caught.exception.kind, "quota")
        self.assertEqual(harness.history.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 2)
        self.assertEqual(len([op for op, _ in self.provisions if op == "provision"]), 2)

    def test_reply_limit_counts_utf8_bytes_and_rejects_without_huge_archive(self):
        self.limits.close()
        self.limits = TenantLimits(":memory:", {"alice": {**PROFILE, "max_reply_bytes": 256}})
        self.addCleanup(self.limits.close)
        huge = "🙂" * 100  # 100 characters, but 400 UTF-8 bytes.
        def model(*args, **kwargs):
            return {"message": {"role": "assistant", "content": huge}, "usage": {"total_tokens": 7}}
        harness = self.harness(model=model)
        sid = harness.create("c", "w", "rw", owner="alice")["session_id"]
        harness.message(sid, "m", "hello")
        self.join(harness, sid)
        result = harness.collect(sid)["results"][0]
        self.assertEqual(result["outcome"], "error")
        self.assertEqual(result["error"]["kind"], "quota")
        self.assertEqual(result["error"]["details"]["limit"], "max_reply_bytes")
        self.assertNotIn("text", result)
        row = harness.history.db.execute("SELECT text,status FROM messages WHERE role='assistant'").fetchone()
        self.assertEqual(row["status"], "error")
        self.assertLessEqual(len(row["text"].encode("utf-8")), 256)
        self.assertNotIn(huge, row["text"])
        self.assertEqual(self.limits.usage("alice")["reported_tokens"], 7)
        harness.model = lambda *a, **kw: {"message": {"role": "assistant", "content": "🙂" * 64},
                                         "usage": {"total_tokens": 7}}
        harness.message(sid, "boundary", "hello")
        self.join(harness, sid)
        self.assertEqual(harness.collect(sid)["results"][-1]["outcome"], "success")

    def test_cancel_keeps_global_slot_until_rpc_returns_and_late_usage_settles(self):
        entered, finish = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            if not finish.wait(3):
                raise RuntimeError("test timed out")
            return answer(50)
        harness = self.harness(model=blocked)
        a = harness.create("a", "a", "rw", owner="alice")["session_id"]
        b = harness.create("b", "b", "rw", owner="bob")["session_id"]
        harness.message(a, "m", "wait")
        self.assertTrue(entered.wait(3))
        try:
            harness.cancel(a)
            self.assertEqual(harness.collect(a)["results"][0]["outcome"], "cancelled")
            self.assertEqual(self.limits.usage("alice")["active_runs"], 1)
            with self.assertRaises(Fault) as caught:
                harness.message(b, "blocked", "hello")
            self.assertEqual(caught.exception.status, 429)
            self.assertEqual(self.limits.usage("bob")["model_calls"], 0)
        finally:
            finish.set()
            self.join(harness, a)
        self.assertEqual(self.limits.usage("alice")["reported_tokens"], 50)
        self.assertEqual(self.limits.usage("alice")["charged_tokens"], 50)
        self.assertEqual(self.limits.usage("bob")["global_active_runs"], 0)
        self.assertEqual(len(harness.collect(a)["results"]), 1)
        harness.model = self.model
        harness.message(b, "blocked", "hello")
        self.join(harness, b)
        self.assertEqual(self.limits.usage("bob")["reported_tokens"], 7)

    def test_failed_model_unknown_hold_and_complete_usage_settle(self):
        for details, expected in ((None, 100), ({"usage": {"total_tokens": 17}}, 100),
                                  ({"usage": {"total_tokens": 17}, "usage_complete": True}, 17),
                                  ({"usage": None, "usage_complete": True}, 100),
                                  ({"usage": {"total_tokens": True}, "usage_complete": True}, 100)):
            with self.subTest(details=details):
                limits = TenantLimits(":memory:", {"alice": PROFILE})
                def fail(*args, **kwargs):
                    raise Fault("model", "provider unavailable", 502, details=details)
                harness = Harness(self.sandbox, fail, self.tmp.name, multiuser_mode=True, tenant_limits=limits)
                try:
                    sid = harness.create("c", "w", "rw", owner="alice")["session_id"]
                    harness.message(sid, "m", "hello")
                    self.join(harness, sid)
                    self.assertEqual(limits.usage("alice")["charged_tokens"], expected)
                    self.assertEqual(limits.usage("alice")["active_runs"], 0)
                    self.assertEqual(len(harness.collect(sid)["results"]), 1)
                finally:
                    harness.history.close()
                    limits.close()

    def test_history_begin_and_thread_start_failure_release_slot(self):
        harness = self.harness()
        sid = harness.create("c", "w", "rw", owner="alice")["session_id"]
        with patch.object(harness.history, "begin", side_effect=Fault("history", "unavailable", 503)):
            with self.assertRaises(Fault):
                harness.message(sid, "failed", "hello")
        self.assertEqual(self.limits.usage("alice")["active_runs"], 0)
        self.assertEqual(self.limits.usage("alice")["model_calls"], 0)
        with patch("runtime.harness.threading.Thread.start", side_effect=RuntimeError("out of threads")):
            accepted = harness.message(sid, "launch", "hello")
        self.assertEqual(accepted, harness.message(sid, "launch", "hello"))
        self.assertEqual(self.limits.usage("alice")["active_runs"], 0)
        self.assertEqual(len(harness.collect(sid)["results"]), 1)
        self.assertEqual(harness.collect(sid)["results"][0]["outcome"], "error")
        harness.message(sid, "next", "hello")
        self.join(harness, sid)
        self.assertEqual(self.limits.usage("alice")["model_calls"], 1)


if __name__ == "__main__":
    unittest.main()
