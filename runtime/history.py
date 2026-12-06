"""Owner-scoped conversation archive; never a command-replay journal."""
import json
import sqlite3
import threading
import time
from pathlib import Path

from .common import Fault


class HistoryStore:
    def __init__(self, path=":memory:"):
        self.path = str(path)
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), timeout=5, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL UNIQUE,
                owner TEXT NOT NULL,
                workspace TEXT NOT NULL,
                mode TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                status TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS history_owner ON conversations(owner, id);
            CREATE TABLE IF NOT EXISTS messages (
                session_id TEXT NOT NULL REFERENCES conversations(session_id),
                seq INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                text TEXT NOT NULL,
                created_at REAL NOT NULL,
                status TEXT NOT NULL,
                PRIMARY KEY(session_id, seq),
                UNIQUE(session_id, run_id, role)
            );
            PRAGMA user_version=1;
        """)
        # A restart archives prior work, never retries its side effects.
        with self.db:
            self.db.execute("UPDATE conversations SET status='interrupted' WHERE status='running'")
            self.db.execute("UPDATE messages SET status='interrupted' WHERE status='running'")

    def _write(self, action):
        try:
            with self.lock, self.db:
                return action()
        except sqlite3.Error:
            raise Fault("history", "Conversation history could not be saved", 503) from None

    def create(self, sid, owner, workspace, mode):
        now = time.time()
        self._write(lambda: self.db.execute(
            "INSERT INTO conversations(session_id,owner,workspace,mode,created_at,updated_at,status) VALUES(?,?,?,?,?,?,?)",
            (sid, owner, workspace, mode, now, now, "open")))

    def _append(self, sid, run_id, role, text, status):
        seq = self.db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM messages WHERE session_id=?", (sid,)).fetchone()[0]
        self.db.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?)",
                        (sid, seq, run_id, role, text, time.time(), status))

    def _begin(self, sid, run_id, text):
        """SQL-only admission; caller owns this connection's lock/transaction."""
        self._append(sid, run_id, "user", text, "running")
        self.db.execute("UPDATE conversations SET status='running',updated_at=? WHERE session_id=?", (time.time(), sid))

    def begin(self, sid, run_id, text):
        self._write(lambda: self._begin(sid, run_id, text))

    def _finish(self, sid, run_id, outcome, text=""):
        """SQL-only completion; caller owns this connection's lock/transaction."""
        self._append(sid, run_id, "assistant", text, outcome)
        self.db.execute("UPDATE messages SET status=? WHERE session_id=? AND run_id=? AND role='user'", (outcome, sid, run_id))
        self.db.execute("UPDATE conversations SET status=?,updated_at=? WHERE session_id=?", (outcome, time.time(), sid))

    def finish(self, sid, run_id, outcome, text=""):
        self._write(lambda: self._finish(sid, run_id, outcome, text))

    def release(self, sid):
        self._write(lambda: self.db.execute("UPDATE conversations SET status='closed',updated_at=? WHERE session_id=?", (time.time(), sid)))

    @staticmethod
    def _conversation(row):
        return {key: row[key] for key in ("session_id", "workspace", "mode", "created_at", "updated_at", "status")}

    def list(self, owner, limit=30, before=None):
        try:
            with self.lock:
                rows = self.db.execute(
                    "SELECT * FROM conversations WHERE owner=? AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?",
                    (owner, before, before, limit + 1)).fetchall()
                page, size = [], 0
                for row in rows[:limit]:
                    value = self._conversation(row)
                    encoded = len(json.dumps(value).encode())
                    if page and size + encoded > 600000:
                        break
                    page.append(value)
                    size += encoded
                return {"v": 0, "conversations": page,
                        "next_before": rows[len(page)-1]["id"] if page and len(rows) > len(page) else None}
        except sqlite3.Error:
            raise Fault("history", "Conversation history is unavailable", 503) from None

    def get(self, owner, sid, after=0, limit=100):
        try:
            with self.lock:
                row = self.db.execute("SELECT * FROM conversations WHERE owner=? AND session_id=?", (owner, sid)).fetchone()
                if row is None:
                    raise Fault("auth", "Conversation is unavailable to this identity", 403)
                rows = self.db.execute("SELECT seq,role,text,created_at,run_id,status FROM messages WHERE session_id=? AND seq>? ORDER BY seq LIMIT ?",
                                       (sid, after, limit + 1)).fetchall()
                page, size = [], 0
                for message in rows[:limit]:
                    message = dict(message)
                    encoded = len(json.dumps(message).encode())
                    if page and size + encoded > 600000:
                        break
                    page.append(message)
                    size += encoded
                return {"v": 0, "conversation": self._conversation(row), "messages": page,
                        "next_after": page[-1]["seq"] if page and len(rows) > len(page) else None}
        except sqlite3.Error:
            raise Fault("history", "Conversation history is unavailable", 503) from None

    def close(self):
        with self.lock:
            self.db.close()

    def __del__(self):
        # Some embedding callers do not own a server lifecycle; release SQLite too.
        if hasattr(self, "db"):
            self.db.close()
