"""Owner-bound durable run plans; metadata only, never an execution queue."""
import json
from pathlib import Path
import re
import sqlite3
import threading
import time

from .common import Fault

MAX_ITEMS = 32
MAX_CONTENT_CHARS = 1000
MAX_CONTENT_BYTES = 32 * 1024
ITEM_STATUSES = frozenset(('pending', 'in_progress', 'completed', 'cancelled'))
OUTCOMES = frozenset(('success', 'error', 'cancelled'))


class PlanStore:
    def __init__(self, path=":memory:", *, recover=True, connection=None, lock=None):
        if type(recover) is not bool:
            raise Fault("validation", "Recovery flag must be boolean", 400)
        if connection is not None and (not isinstance(connection, sqlite3.Connection) or lock is None):
            raise Fault("planning", "Borrowed plan storage requires a connection and its shared lock", 503)
        self.path = str(path)
        self.lock = lock if lock is not None else threading.RLock()
        self.owns_connection = connection is None
        self.closed = False
        self.db = connection
        with self.lock:
            transaction_started = False
            try:
                if self.owns_connection:
                    if self.path != ":memory:":
                        Path(path).parent.mkdir(parents=True, exist_ok=True)
                    self.db = sqlite3.connect(self.path, timeout=5, check_same_thread=False,
                                              isolation_level=None)
                if self.db.in_transaction:
                    raise Fault("planning", "Plan storage cannot initialize inside another transaction", 503)
                self.db.row_factory = sqlite3.Row
                self.db.execute("PRAGMA journal_mode=WAL")
                # This database may also hold HistoryStore schema version 1.
                # Add tables without repurposing its global user_version.
                self.db.execute("""CREATE TABLE IF NOT EXISTS run_plans (
                    session_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK(revision >= 0),
                    items TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('running','interrupted','success','error','cancelled')),
                    updated_at REAL NOT NULL,
                    PRIMARY KEY(session_id, run_id)
                )""")
                # One recovery at single-harness startup. Extra connections may
                # opt out; a borrowed connection always uses its owner's RLock.
                if recover:
                    self.db.execute("BEGIN IMMEDIATE")
                    transaction_started = True
                    self.db.execute("UPDATE run_plans SET state='interrupted',updated_at=? WHERE state='running'",
                                    (time.time(),))
                    self.db.commit()
            except (sqlite3.Error, OSError, Fault) as exc:
                if transaction_started:
                    try:
                        self.db.rollback()
                    except sqlite3.Error:
                        pass
                if self.db is not None and self.owns_connection:
                    self.db.close()
                self.closed = True
                if isinstance(exc, Fault):
                    raise
                raise Fault("planning", "Plan storage is unavailable", 503) from None

    @staticmethod
    def _identity(owner, sid, rid):
        if any(type(value) is not str or not value for value in (owner, sid, rid)):
            raise Fault("validation", "Plan identity requires nonempty strings", 400)

    @staticmethod
    def _items(items):
        if type(items) is not list or not 1 <= len(items) <= MAX_ITEMS:
            raise Fault("validation", "A plan requires between 1 and 32 items", 400)
        seen, active, size = set(), 0, 0
        for item in items:
            if type(item) is not dict or set(item) != {"id", "content", "status"}:
                raise Fault("validation", "Plan items require exactly id, content and status", 400)
            identifier, content, status = item["id"], item["content"], item["status"]
            if (type(identifier) is not str or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", identifier)
                    or identifier in seen or type(content) is not str or not content.strip()
                    or len(content) > MAX_CONTENT_CHARS or type(status) is not str or status not in ITEM_STATUSES):
                raise Fault("validation", "Invalid plan item identity, content or status", 400)
            seen.add(identifier)
            active += status == "in_progress"
            try:
                size += len(content.encode("utf-8"))
            except UnicodeError:
                raise Fault("validation", "Plan content must be valid UTF-8", 400) from None
        if active > 1 or size > MAX_CONTENT_BYTES:
            raise Fault("validation", "Plan exceeds active-item or UTF-8 content limits", 400)
        # Serialize before the transaction, producing a detached data snapshot.
        return json.dumps(items, ensure_ascii=True, separators=(",", ":"))

    @staticmethod
    def _snapshot(row):
        return {"v": 0, "session_id": row["session_id"], "run_id": row["run_id"],
                "revision": row["revision"], "items": json.loads(row["items"]),
                "state": row["state"], "updated_at": float(row["updated_at"])}

    def _lookup(self, owner, sid, rid):
        row = self.db.execute("SELECT * FROM run_plans WHERE session_id=? AND run_id=? AND owner=?",
                              (sid, rid, owner)).fetchone()
        if row is None:
            raise Fault("auth", "Plan is unavailable to this identity", 403)
        return row

    def _transaction(self, action):
        with self.lock:
            if self.closed:
                raise Fault("planning", "Plan storage is closed", 503)
            try:
                active_transaction = self.db.in_transaction
            except sqlite3.Error:
                raise Fault("planning", "Plan storage is unavailable", 503) from None
            if active_transaction:
                raise Fault("planning", "Plan storage cannot nest a transaction", 503)
            try:
                # Serialize the read + CAS + write across SQLite connections.
                self.db.execute("BEGIN IMMEDIATE")
                result = action()
                self.db.commit()
                return result
            except BaseException as exc:
                try:
                    if self.db.in_transaction:
                        self.db.rollback()
                except sqlite3.Error:
                    self.closed = True
                    if self.owns_connection:
                        self.db.close()
                if isinstance(exc, sqlite3.Error):
                    raise Fault("planning", "Plan storage is unavailable", 503) from None
                raise

    def _create_plan(self, owner, sid, rid):
        """SQL-only insertion; the caller owns the transaction and shared lock."""
        existing = self.db.execute("SELECT owner FROM run_plans WHERE session_id=? AND run_id=?",
                                   (sid, rid)).fetchone()
        if existing is not None:
            if existing["owner"] != owner:
                raise Fault("auth", "Plan is unavailable to this identity", 403)
            raise Fault("conflict", "Plan already exists", 409)
        self.db.execute("INSERT INTO run_plans VALUES(?,?,?,?,?,?,?)",
                        (sid, rid, owner, 0, "[]", "running", time.time()))
        return self._snapshot(self._lookup(owner, sid, rid))

    def create(self, owner, sid, rid):
        self._identity(owner, sid, rid)
        return self._transaction(lambda: self._create_plan(owner, sid, rid))

    def _shared_history(self, history):
        if self.db is not history.db or self.lock is not history.lock:
            raise Fault("planning", "Atomic plan/history writes require shared storage and lock", 503)

    @staticmethod
    def _text(text):
        if type(text) is not str:
            raise Fault("validation", "Archived text must be a string", 400)
        try:
            text.encode("utf-8")
        except UnicodeError:
            raise Fault("validation", "Archived text must be valid UTF-8", 400) from None

    def begin_with_history(self, history, owner, sid, rid, text):
        """Persist real user input and an empty plan BEFORE accepting a v2 run."""
        self._identity(owner, sid, rid)
        self._shared_history(history)
        self._text(text)
        def action():
            conversation = self.db.execute("SELECT owner FROM conversations WHERE session_id=?", (sid,)).fetchone()
            if conversation is None or conversation["owner"] != owner:
                raise Fault("auth", "Plan history is unavailable to this identity", 403)
            if self.db.execute("SELECT 1 FROM messages WHERE session_id=? AND run_id=?", (sid, rid)).fetchone() is not None:
                raise Fault("conflict", "Run already exists in history", 409)
            snapshot = self._create_plan(owner, sid, rid)
            history._begin(sid, rid, text)
            return snapshot
        return self._transaction(action)

    def get(self, owner, sid, rid):
        self._identity(owner, sid, rid)
        with self.lock:
            if self.closed:
                raise Fault("planning", "Plan storage is closed", 503)
            try:
                return self._snapshot(self._lookup(owner, sid, rid))
            except sqlite3.Error:
                raise Fault("planning", "Plan storage is unavailable", 503) from None

    def replace(self, owner, sid, rid, expected_revision, items):
        self._identity(owner, sid, rid)
        if type(expected_revision) is not int or expected_revision < 0:
            raise Fault("validation", "Expected revision must be a nonnegative integer", 400)
        encoded = self._items(items)
        def action():
            row = self._lookup(owner, sid, rid)
            if row["revision"] != expected_revision or row["state"] != "running":
                raise Fault("conflict", "Plan revision changed or run has finished", 409)
            self.db.execute("UPDATE run_plans SET revision=revision+1,items=?,updated_at=? WHERE session_id=? AND run_id=?",
                            (encoded, time.time(), sid, rid))
            return self._snapshot(self._lookup(owner, sid, rid))
        return self._transaction(action)

    @staticmethod
    def _outcome(outcome):
        if type(outcome) is not str or outcome not in OUTCOMES:
            raise Fault("validation", "Invalid plan run outcome", 400)

    def _finish_plan(self, owner, sid, rid, outcome):
        """SQL-only transition; the caller owns the transaction and shared lock."""
        row = self._lookup(owner, sid, rid)
        if row["state"] == outcome:
            return self._snapshot(row)
        if row["state"] != "running":
            raise Fault("conflict", "Finished plans are immutable", 409)
        self.db.execute("UPDATE run_plans SET state=?,updated_at=? WHERE session_id=? AND run_id=?",
                        (outcome, time.time(), sid, rid))
        return self._snapshot(self._lookup(owner, sid, rid))

    def finish(self, owner, sid, rid, outcome):
        self._identity(owner, sid, rid)
        self._outcome(outcome)
        return self._transaction(lambda: self._finish_plan(owner, sid, rid, outcome))

    def finish_with_history(self, history, owner, sid, rid, outcome, text=""):
        """Atomically commit terminal history and plan, using their ONE connection.

        Never starts a nested transaction or closes HistoryStore's connection.
        No model/tool operations are replayed when completion cannot be saved.
        """
        self._identity(owner, sid, rid)
        self._outcome(outcome)
        self._shared_history(history)
        self._text(text)
        def action():
            plan = self._lookup(owner, sid, rid)
            conversation = self.db.execute("SELECT owner FROM conversations WHERE session_id=?", (sid,)).fetchone()
            user = self.db.execute("SELECT status FROM messages WHERE session_id=? AND run_id=? AND role='user'",
                                   (sid, rid)).fetchone()
            if conversation is None or conversation["owner"] != owner or user is None:
                raise Fault("auth", "Plan history is unavailable to this identity", 403)
            if plan["state"] == outcome:
                assistant = self.db.execute("SELECT text,status FROM messages WHERE session_id=? AND run_id=? AND role='assistant'",
                                            (sid, rid)).fetchone()
                if assistant is not None and assistant["text"] == text and assistant["status"] == outcome and user["status"] == outcome:
                    return self._snapshot(plan)
                raise Fault("conflict", "Existing completion differs from history", 409)
            if plan["state"] != "running" or user["status"] != "running":
                raise Fault("conflict", "Finished or interrupted runs are immutable", 409)
            # This helper has no transaction boundary: any subsequent plan-write
            # or commit failure rolls these history writes back as well.
            history._finish(sid, rid, outcome, text)
            return self._finish_plan(owner, sid, rid, outcome)
        return self._transaction(action)

    def close(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                if self.owns_connection:
                    self.db.close()
