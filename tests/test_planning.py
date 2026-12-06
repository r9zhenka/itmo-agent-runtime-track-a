"""Durable plan metadata, ownership, bounds, and cross-connection CAS."""
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from runtime.common import Fault
from runtime.history import HistoryStore
from runtime.planning import PlanStore


def item(identifier="read", content="Read the input", status="pending"):
    return {"id": identifier, "content": content, "status": status}


class PlanTests(unittest.TestCase):
    def store(self, *args, **kwargs):
        store = PlanStore(*args, **kwargs)
        self.addCleanup(store.close)
        return store

    def fault(self, status, action, kind=None):
        with self.assertRaises(Fault) as caught:
            action()
        self.assertEqual(caught.exception.status, status)
        if kind:
            self.assertEqual(caught.exception.kind, kind)

    def test_snapshot_exact_schema_empty_creation_and_detached_replacement(self):
        store = self.store()
        snapshot = store.create("alice", "sid", "rid")
        self.assertEqual(set(snapshot), {"v", "session_id", "run_id", "revision", "items", "state", "updated_at"})
        self.assertEqual(snapshot, {"v": 0, "session_id": "sid", "run_id": "rid", "revision": 0,
                                    "items": [], "state": "running", "updated_at": snapshot["updated_at"]})
        self.assertIs(type(snapshot["updated_at"]), float)
        items = [item(status="in_progress")]
        updated = store.replace("alice", "sid", "rid", 0, items)
        self.assertEqual(updated["revision"], 1)
        items[0]["content"] = "external mutation"
        updated["items"].clear()
        self.assertEqual(store.get("alice", "sid", "rid")["items"], [item(status="in_progress")])
        self.fault(409, lambda: store.create("alice", "sid", "rid"), "conflict")

    def test_owner_run_session_bindings_never_expose_missing_or_foreign(self):
        store = self.store()
        store.create("alice", "sid", "rid")
        for owner, sid, rid in [("bob", "sid", "rid"), ("alice", "missing", "rid"),
                                ("alice", "sid", "missing"), ("alice' OR 1=1 --", "sid", "rid")]:
            for action in (lambda: store.get(owner, sid, rid),
                           lambda: store.replace(owner, sid, rid, 0, [item()]),
                           lambda: store.finish(owner, sid, rid, "success")):
                self.fault(403, action, "auth")
        self.fault(403, lambda: store.create("bob", "sid", "rid"), "auth")
        self.assertEqual(store.get("alice", "sid", "rid")["revision"], 0)

    def test_invalid_items_are_rejected_atomically(self):
        store = self.store()
        original = store.create("alice", "sid", "rid")
        invalid = [None, {}, (), [], [item()]*33, [None], [dict(item(), extra="x")],
                   [{"id":"x","content":"text"}], [item(identifier="")], [item(identifier="x"*65)],
                   [item(identifier="x y")], [item(identifier=1)], [item(content="  \n\t")],
                   [item(content="x"*1001)], [item(content=4)], [item(status="done")],
                   [item(status=[])], [item(), item()], [item("a",status="in_progress"),item("b",status="in_progress")],
                   [item(content="\ud800")], [item(str(i), "😀"*1000) for i in range(9)]]
        for items in invalid:
            with self.subTest(items=repr(items)[:80]):
                self.fault(400, lambda: store.replace("alice", "sid", "rid", 0, items), "validation")
                self.assertEqual(store.get("alice", "sid", "rid"), original)
        for revision in (True, False, -1, 1.0, "0", None):
            self.fault(400, lambda: store.replace("alice", "sid", "rid", revision, [item()]), "validation")
        self.fault(409, lambda: store.replace("alice", "sid", "rid", 2**100, [item()]), "conflict")

    def test_unicode_aggregate_bound_and_all_statuses(self):
        store = self.store()
        store.create("alice", "sid", "rid")
        # Exactly 32768 UTF-8 content bytes, despite fewer Unicode characters.
        items = [item(str(i), "😀"*1000) for i in range(8)] + [item("edge", "😀"*192)]
        self.assertEqual(sum(len(x["content"].encode()) for x in items), 32768)
        self.assertEqual(len(store.replace("alice", "sid", "rid", 0, items)["items"]), 9)
        over = items[:-1] + [item("edge", "😀"*193)]
        self.fault(400, lambda: store.replace("alice", "sid", "rid", 1, over))
        statuses = [item(str(i), status=status) for i, status in enumerate(("pending","in_progress","completed","cancelled"))]
        self.assertEqual(store.replace("alice", "sid", "rid", 1, statuses)["revision"], 2)
        self.assertEqual(len(store.replace("alice", "sid", "rid", 2, [item(str(i)) for i in range(32)])["items"]), 32)

    def test_finish_preserves_items_revision_and_terminal_immutability(self):
        for outcome in ("success", "error", "cancelled"):
            with self.subTest(outcome=outcome):
                store = self.store()
                store.create("alice", "sid", "rid")
                before = store.replace("alice", "sid", "rid", 0, [item(status="in_progress")])
                finished = store.finish("alice", "sid", "rid", outcome)
                self.assertEqual(finished["items"], before["items"])
                self.assertEqual(finished["revision"], before["revision"])
                self.assertEqual(finished["state"], outcome)
                self.assertEqual(store.finish("alice", "sid", "rid", outcome), finished)
                self.fault(409, lambda: store.replace("alice", "sid", "rid", 1, [item(status="completed")]), "conflict")
                other = "error" if outcome != "error" else "success"
                self.fault(409, lambda: store.finish("alice", "sid", "rid", other), "conflict")
                self.fault(400, lambda: store.finish("alice", "sid", "rid", "completed"), "validation")

    def test_restart_interrupts_only_running_and_keeps_previous_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"plans.sqlite3"
            store = PlanStore(path)
            store.create("alice", "sid", "pending")
            before = store.replace("alice", "sid", "pending", 0, [item(status="in_progress")])
            store.create("alice", "sid", "finished")
            terminal = store.finish("alice", "sid", "finished", "success")
            store.close()
            restarted = self.store(path)
            pending = restarted.get("alice", "sid", "pending")
            self.assertEqual(pending["state"], "interrupted")
            self.assertEqual((pending["revision"], pending["items"]), (before["revision"], before["items"]))
            self.assertEqual(restarted.get("alice", "sid", "finished"), terminal)
            self.fault(409, lambda: restarted.replace("alice", "sid", "pending", 1, [item()]))
            self.fault(409, lambda: restarted.finish("alice", "sid", "pending", "error"))

    def test_two_connection_cas_has_exactly_one_winner(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"plans.sqlite3"
            first, second = self.store(path), self.store(path, recover=False)
            first.create("alice", "sid", "rid")
            barrier, results, errors = threading.Barrier(2), [], []
            def replace(store, label):
                try:
                    barrier.wait(timeout=5)
                    results.append(store.replace("alice", "sid", "rid", 0, [item(label)]))
                except Fault as exc:
                    errors.append((exc.status, exc.kind))
            threads = [threading.Thread(target=replace, args=(store, label)) for store, label in ((first,"a"),(second,"b"))]
            for thread in threads:thread.start()
            for thread in threads:thread.join(6)
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            self.assertEqual(len(results), 1)
            self.assertEqual(errors, [(409, "conflict")])
            self.assertEqual(first.get("alice", "sid", "rid"), second.get("alice", "sid", "rid"))
            self.assertEqual(first.get("alice", "sid", "rid")["revision"], 1)

    def test_connection_can_explicitly_skip_startup_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"plans.sqlite3"
            first = self.store(path)
            first.create("alice", "sid", "rid")
            second = self.store(path, recover=False)
            self.assertEqual(second.get("alice", "sid", "rid")["state"], "running")
            second.replace("alice", "sid", "rid", 0, [item()])
            self.assertEqual(first.get("alice", "sid", "rid")["revision"], 1)

    def test_history_v1_database_migration_is_additive_and_shared(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"shared.sqlite3"
            history = HistoryStore(path)
            self.addCleanup(history.close)
            history.create("sid", "alice", "demo", "rw")
            history.begin("sid", "rid", "original user text")
            self.assertEqual(history.path, str(path))
            tables_before = history.db.execute("SELECT name,sql FROM sqlite_master WHERE name IN ('conversations','messages') ORDER BY name").fetchall()
            plans = self.store(history.path)
            plans.create("alice", "sid", "rid")
            plans.replace("alice", "sid", "rid", 0, [item()])
            self.assertEqual(history.get("alice", "sid")["messages"][0]["text"], "original user text")
            history.finish("sid", "rid", "success", "assistant response")
            self.assertEqual(plans.get("alice", "sid", "rid")["state"], "running")
            self.assertEqual(history.db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual([tuple(x) for x in tables_before], [tuple(x) for x in history.db.execute("SELECT name,sql FROM sqlite_master WHERE name IN ('conversations','messages') ORDER BY name")])

    def borrowed(self, history, **kwargs):
        store = PlanStore(history.path, connection=history.db, lock=history.lock, **kwargs)
        self.addCleanup(store.close)
        return store

    def test_atomic_begin_persists_plan_and_real_user_before_worker_or_cancel(self):
        history = HistoryStore()
        self.addCleanup(history.close)
        plans = self.borrowed(history)
        history.create("sid", "alice", "demo", "rw")
        started = plans.begin_with_history(history, "alice", "sid", "rid", "real request")
        self.assertEqual((started["revision"], started["items"], started["state"]), (0, [], "running"))
        archived = history.get("alice", "sid")
        self.assertEqual(archived["conversation"]["status"], "running")
        self.assertEqual([(m["role"],m["text"],m["status"]) for m in archived["messages"]],
                         [("user","real request","running")])
        # No worker/model/tool has run; immediate cancel still has durable state.
        cancelled = plans.finish_with_history(history, "alice", "sid", "rid", "cancelled", "cancelled before worker")
        self.assertEqual((cancelled["revision"],cancelled["items"],cancelled["state"]), (0, [], "cancelled"))
        self.assertEqual([m["status"] for m in history.get("alice", "sid")["messages"]], ["cancelled","cancelled"])

    def test_atomic_begin_rejects_foreign_missing_and_duplicate_without_mutation(self):
        history = HistoryStore()
        self.addCleanup(history.close)
        plans = self.borrowed(history)
        history.create("sid", "alice", "demo", "rw")
        before = history.get("alice", "sid")
        for owner, sid in (("bob","sid"),("alice","missing")):
            self.fault(403, lambda: plans.begin_with_history(history, owner, sid, "rid", "request"), "auth")
        self.assertEqual(history.get("alice", "sid"), before)
        self.assertEqual(history.db.execute("SELECT COUNT(*) FROM run_plans").fetchone()[0], 0)
        plan = plans.begin_with_history(history, "alice", "sid", "rid", "request")
        after = history.get("alice", "sid")
        for text in ("request", "different request"):
            self.fault(409, lambda: plans.begin_with_history(history, "alice", "sid", "rid", text), "conflict")
        self.assertEqual(history.get("alice", "sid"), after)
        self.assertEqual(plans.get("alice", "sid", "rid"), plan)
        history.begin("sid", "legacy", "existing user without plan")
        self.fault(409, lambda: plans.begin_with_history(history, "alice", "sid", "legacy", "request"), "conflict")
        self.fault(403, lambda: plans.get("alice", "sid", "legacy"))

    def test_invalid_unicode_admission_and_completion_never_change_storage(self):
        history = HistoryStore()
        self.addCleanup(history.close)
        plans = self.borrowed(history)
        history.create("sid", "alice", "demo", "rw")
        before_history = history.get("alice", "sid")
        for invalid in ("request\ud800", "request\udfff", 123):
            with self.subTest(phase="begin", value=repr(invalid)):
                self.fault(400, lambda: plans.begin_with_history(history, "alice", "sid", "rid", invalid), "validation")
                self.assertEqual(history.get("alice", "sid"), before_history)
                self.assertEqual(history.db.execute("SELECT COUNT(*) FROM run_plans").fetchone()[0], 0)
                self.assertFalse(history.db.in_transaction)
        before_plan = plans.begin_with_history(history, "alice", "sid", "rid", "valid request")
        before_history = history.get("alice", "sid")
        for invalid in ("reply\ud800", "reply\udfff", 123):
            with self.subTest(phase="finish", value=repr(invalid)):
                with self.assertRaises(Fault) as caught:
                    plans.finish_with_history(history, "alice", "sid", "rid", "success", invalid)
                self.assertEqual((caught.exception.kind,caught.exception.status), ("validation",400))
                self.assertNotIn("reply", caught.exception.message)
                self.assertEqual(plans.get("alice", "sid", "rid"), before_plan)
                self.assertEqual(history.get("alice", "sid"), before_history)
                self.assertFalse(history.db.in_transaction)
        finished = plans.finish_with_history(history, "alice", "sid", "rid", "success", "valid reply 😀")
        self.assertEqual(finished["state"], "success")

    def test_atomic_begin_failure_rolls_back_both_user_and_plan_inserts(self):
        triggers = {
            "history_user_insert": """CREATE TRIGGER reject_admission BEFORE INSERT ON messages
                                       WHEN NEW.role='user'
                                       BEGIN SELECT RAISE(ABORT, 'history unavailable'); END""",
            "plan_insert": """CREATE TRIGGER reject_admission BEFORE INSERT ON run_plans
                               BEGIN SELECT RAISE(ABORT, 'plan unavailable'); END""",
        }
        for failure, trigger in triggers.items():
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"atomic-begin.sqlite3"
                history = HistoryStore(path)
                plans = PlanStore(path, connection=history.db, lock=history.lock)
                history.create("sid", "alice", "demo", "rw")
                before = history.get("alice", "sid")
                history.db.execute(trigger)
                self.fault(503, lambda: plans.begin_with_history(history, "alice", "sid", "rid", "not admitted"), "planning")
                self.assertEqual(history.get("alice", "sid"), before)
                self.assertEqual(history.db.execute("SELECT COUNT(*) FROM run_plans").fetchone()[0], 0)
                self.assertFalse(history.db.in_transaction)
                plans.close()
                history.close()
                restarted_history = HistoryStore(path)
                restarted_plans = PlanStore(path, connection=restarted_history.db, lock=restarted_history.lock)
                try:
                    self.assertEqual(restarted_history.get("alice", "sid"), before)
                    self.assertEqual(restarted_history.db.execute("SELECT COUNT(*) FROM run_plans").fetchone()[0], 0)
                    self.assertEqual(restarted_history.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)
                finally:
                    restarted_plans.close()
                    restarted_history.close()

    def test_atomic_finish_shares_memory_connection_and_preserves_owner_binding(self):
        history = HistoryStore()
        self.addCleanup(history.close)
        plans = self.borrowed(history)
        self.assertIs(plans.db, history.db)
        self.assertIs(plans.lock, history.lock)
        self.assertFalse(plans.owns_connection)
        history.create("sid", "alice", "demo", "rw")
        history.begin("sid", "rid", "user request")
        plans.create("alice", "sid", "rid")
        before = plans.replace("alice", "sid", "rid", 0, [item(status="completed")])
        self.fault(403, lambda: plans.finish_with_history(history, "bob", "sid", "rid", "success", "reply"))
        done = plans.finish_with_history(history, "alice", "sid", "rid", "success", "reply")
        self.assertEqual((done["revision"], done["items"]), (before["revision"], before["items"]))
        self.assertEqual(done["state"], "success")
        archived = history.get("alice", "sid")
        self.assertEqual(archived["conversation"]["status"], "success")
        self.assertEqual([(m["role"],m["text"],m["status"]) for m in archived["messages"]],
                         [("user","user request","success"),("assistant","reply","success")])
        self.assertEqual(plans.finish_with_history(history, "alice", "sid", "rid", "success", "reply"), done)
        self.assertEqual(len(history.get("alice", "sid")["messages"]), 2)
        self.fault(409, lambda: plans.finish_with_history(history, "alice", "sid", "rid", "success", "different reply"))
        self.fault(409, lambda: plans.finish_with_history(history, "alice", "sid", "rid", "error", "reply"))
        plans.close()
        self.assertEqual(history.db.execute("SELECT 1").fetchone()[0], 1)
        self.assertEqual(len(history.get("alice", "sid")["messages"]), 2)

    def test_atomic_finish_requires_same_connection_and_lock(self):
        history = HistoryStore()
        self.addCleanup(history.close)
        other = self.store()
        self.fault(503, lambda: other.finish_with_history(history, "alice", "sid", "rid", "success"), "planning")
        self.fault(503, lambda: other.begin_with_history(history, "alice", "sid", "rid", "request"), "planning")
        wrong_lock = PlanStore(history.path, connection=history.db, lock=threading.RLock())
        self.addCleanup(wrong_lock.close)
        self.fault(503, lambda: wrong_lock.finish_with_history(history, "alice", "sid", "rid", "success"), "planning")
        self.fault(503, lambda: wrong_lock.begin_with_history(history, "alice", "sid", "rid", "request"), "planning")
        self.fault(503, lambda: PlanStore(connection=history.db), "planning")
        self.assertEqual(history.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)

    def test_borrowed_constructor_failure_never_closes_or_rolls_back_owner_transaction(self):
        history = HistoryStore()
        self.addCleanup(history.close)
        history.db.execute("BEGIN IMMEDIATE")
        history.db.execute("INSERT INTO conversations(session_id,owner,workspace,mode,created_at,updated_at,status) VALUES('sid','alice','demo','rw',0,0,'open')")
        self.fault(503, lambda: PlanStore(connection=history.db, lock=history.lock), "planning")
        self.assertTrue(history.db.in_transaction)
        self.assertEqual(history.db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0], 1)
        history.db.rollback()
        history.db.execute("CREATE TABLE run_plans(unrelated TEXT)")
        self.fault(503, lambda: PlanStore(connection=history.db, lock=history.lock), "planning")
        self.assertEqual(history.db.execute("SELECT 1").fetchone()[0], 1)
        self.assertFalse(history.db.in_transaction)

    def test_borrowed_store_never_nests_or_rolls_back_external_transaction(self):
        history = HistoryStore()
        self.addCleanup(history.close)
        plans = self.borrowed(history)
        history.db.execute("BEGIN IMMEDIATE")
        history.db.execute("INSERT INTO conversations(session_id,owner,workspace,mode,created_at,updated_at,status) VALUES('sid','alice','demo','rw',0,0,'open')")
        self.fault(503, lambda: plans.create("alice", "sid", "rid"), "planning")
        self.assertTrue(history.db.in_transaction)
        self.assertEqual(history.db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0], 1)
        history.db.rollback()
        self.assertEqual(plans.create("alice", "sid", "rid")["revision"], 0)

    def test_atomic_completion_failures_rollback_both_stores_and_restart_interrupts(self):
        triggers = {
            "history_insert": """CREATE TRIGGER reject_completion BEFORE INSERT ON messages
                                  WHEN NEW.role='assistant'
                                  BEGIN SELECT RAISE(ABORT, 'history unavailable'); END""",
            "plan_update": """CREATE TRIGGER reject_completion BEFORE UPDATE ON run_plans
                               WHEN NEW.state='success'
                               BEGIN SELECT RAISE(ABORT, 'plan unavailable'); END""",
        }
        for failure, trigger in triggers.items():
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"atomic.sqlite3"
                history = HistoryStore(path)
                plans = PlanStore(path, connection=history.db, lock=history.lock)
                history.create("sid", "alice", "demo", "rw")
                history.begin("sid", "rid", "user request")
                plans.create("alice", "sid", "rid")
                before_plan = plans.replace("alice", "sid", "rid", 0, [item(status="completed")])
                before_history = history.get("alice", "sid")
                history.db.execute(trigger)
                self.fault(503, lambda: plans.finish_with_history(history, "alice", "sid", "rid", "success", "uncommitted reply"), "planning")
                self.assertEqual(plans.get("alice", "sid", "rid"), before_plan)
                self.assertEqual(history.get("alice", "sid"), before_history)
                self.assertFalse(history.db.in_transaction)
                plans.close()
                history.close()
                restarted_history = HistoryStore(path)
                restarted_plans = PlanStore(path, connection=restarted_history.db, lock=restarted_history.lock)
                try:
                    self.assertEqual(restarted_plans.get("alice", "sid", "rid")["state"], "interrupted")
                    archived = restarted_history.get("alice", "sid")
                    self.assertEqual(archived["conversation"]["status"], "interrupted")
                    self.assertEqual([(m["role"],m["text"],m["status"]) for m in archived["messages"]],
                                     [("user","user request","interrupted")])
                    self.assertEqual(restarted_plans.get("alice", "sid", "rid")["items"], before_plan["items"])
                    self.assertEqual(restarted_plans.get("alice", "sid", "rid")["revision"], before_plan["revision"])
                    self.fault(409, lambda: restarted_plans.finish_with_history(restarted_history, "alice", "sid", "rid", "success", "not replayed"))
                    self.assertEqual(len(restarted_history.get("alice", "sid")["messages"]), 1)
                finally:
                    restarted_plans.close()
                    restarted_history.close()

    def test_sqlite_write_failure_rolls_back_revision_and_content(self):
        store = self.store()
        before = store.create("alice", "sid", "rid")
        store.db.execute("""CREATE TRIGGER reject_plan_update BEFORE UPDATE ON run_plans
                            BEGIN SELECT RAISE(ABORT, 'simulated storage refusal'); END""")
        self.fault(503, lambda: store.replace("alice", "sid", "rid", 0, [item()]), "planning")
        self.assertEqual(store.get("alice", "sid", "rid"), before)
        store.db.execute("DROP TRIGGER reject_plan_update")
        self.assertEqual(store.replace("alice", "sid", "rid", 0, [item()])["revision"], 1)

    def test_closed_or_broken_database_reports_storage_fault(self):
        store = self.store()
        store.create("alice", "sid", "rid")
        store.close()
        store.close()
        for action in (lambda: store.get("alice", "sid", "rid"), lambda: store.create("alice", "new", "run"),
                       lambda: store.replace("alice", "sid", "rid", 0, [item()]),
                       lambda: store.finish("alice", "sid", "rid", "error")):
            self.fault(503, action, "planning")
        broken = self.store()
        broken.db.close()
        self.fault(503, lambda: broken.get("alice", "sid", "rid"), "planning")
        self.fault(503, lambda: broken.create("alice", "sid", "rid"), "planning")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"invalid.sqlite3"
            path.write_bytes(b"not sqlite")
            self.fault(503, lambda: PlanStore(path), "planning")


if __name__ == "__main__":
    unittest.main()
