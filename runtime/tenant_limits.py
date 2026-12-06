"""Persistent owner admission quotas, not a provider-billing guarantee.

One harness process owns the ledger. UTC-day call admissions and reservations
survive restart; process-local execution slots become interrupted, never replayed.
Lifetime admission counts and reply byte limits bound logical records/text, not
physical filesystem consumption (SQLite pages, WAL and filesystem overhead vary).
"""
from contextlib import contextmanager
import datetime
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import threading
import time

from .common import Fault

DEFAULT_PROFILE = {"max_sessions": 2, "max_runs": 1, "daily_model_calls": 200,
                   "daily_token_budget": 20_000_000, "token_reservation": 1_000_000,
                   "max_archived_sessions": 1000, "max_archived_runs": 1000,
                   "max_reply_bytes": 65536}


def multiuser_enabled(value):
    if type(value) is bool:
        return value
    if type(value) is str and value in ("0", "1"):
        return value == "1"
    raise ValueError("MULTIUSER_MODE must be 0 or 1")


def profiles(value):
    if not isinstance(value, dict) or not value:
        raise ValueError("TENANT_LIMITS_JSON must map configured owners to profiles")
    result = {}
    for owner, profile in value.items():
        if (not isinstance(owner, str) or not owner or owner.strip() != owner or len(owner) > 128
                or any(ord(char) < 32 for char in owner) or not isinstance(profile, dict)
                or set(profile) - set(DEFAULT_PROFILE)):
            raise ValueError("Invalid tenant owner/profile or unknown profile fields")
        merged = {**DEFAULT_PROFILE, **profile}
        if any(type(number) is not int or not 1 <= number <= 2**63 - 1 for number in merged.values()):
            raise ValueError("Tenant limits must be positive SQLite-range integers")
        if not 256 <= merged["max_reply_bytes"] <= 1_048_576:
            raise ValueError("max_reply_bytes must be 256..1048576")
        if merged["token_reservation"] > merged["daily_token_budget"]:
            raise ValueError("Token reservation exceeds daily admission budget")
        result[owner] = merged
    return result


def unique_pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate tenant configuration field")
        result[key] = value
    return result


class TenantLimits:
    def __init__(self, path, owner_profiles, global_run_limit=4, clock=time.time):
        self.profiles = profiles(owner_profiles)
        if type(global_run_limit) is not int or not 1 <= global_run_limit <= 128:
            raise ValueError("TENANT_GLOBAL_RUN_LIMIT must be 1..128")
        self.global_run_limit, self.clock = global_run_limit, clock
        self.lock, self.lock_fd, self.db = threading.RLock(), None, None
        self.closed = False
        try:
            if str(path) != ":memory:":
                path = Path(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_symlink() or (path.exists() and not path.is_file()):
                    raise ValueError("Tenant quota DB must be a regular file")
                self.lock_fd = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                try:
                    fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    os.fchmod(self.lock_fd, 0o600)
                except OSError:
                    raise ValueError("Tenant quota DB already has an active harness owner") from None
            if str(path) != ":memory:":
                if path.exists() and path.stat().st_nlink != 1:
                    raise ValueError("Tenant quota DB must not have hard links")
                if not path.exists():
                    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    os.close(fd)
                os.chmod(path, 0o600)
            self.db = sqlite3.connect(str(path), timeout=2, isolation_level=None, check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS tenant_sessions (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, state TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS tenant_sessions_owner ON tenant_sessions(owner,state);
                CREATE TABLE IF NOT EXISTS tenant_runs (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES tenant_sessions(id),
                    owner TEXT NOT NULL, state TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS tenant_runs_owner ON tenant_runs(owner,state);
                CREATE TABLE IF NOT EXISTS model_admissions (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES tenant_runs(id),
                    owner TEXT NOT NULL, day TEXT NOT NULL, reservation INTEGER NOT NULL,
                    charged INTEGER NOT NULL CHECK(charged>=0), reported INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS model_admissions_owner ON model_admissions(owner,day);
            """)
            if str(path) != ":memory:":
                os.chmod(path, 0o600)
            with self.transaction():
                self.db.execute("UPDATE tenant_sessions SET state='interrupted' WHERE state='active'")
                self.db.execute("UPDATE tenant_runs SET state='interrupted' WHERE state='active'")
                self.db.execute("UPDATE model_admissions SET state='held' WHERE state='reserved'")
        except BaseException:
            if self.db is not None:
                self.db.close()
            if self.lock_fd is not None:
                os.close(self.lock_fd)
            raise

    @classmethod
    def from_environment(cls):
        config = json.loads(os.getenv("TENANT_LIMITS_JSON", "{}"), object_pairs_hook=unique_pairs)
        return cls(os.getenv("TENANT_LIMITS_DB", "/data/tenant-limits.sqlite3"), config,
                   int(os.getenv("TENANT_GLOBAL_RUN_LIMIT", "4")))

    def profile(self, owner):
        if owner not in self.profiles:
            raise Fault("auth", "Identity has no configured tenant quota profile", 403)
        return self.profiles[owner]

    @contextmanager
    def transaction(self):
        with self.lock:
            if self.closed:
                raise Fault("quota", "Tenant quota ledger is unavailable", 503)
            try:
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    yield
                except BaseException:
                    self.db.rollback()
                    raise
                self.db.commit()
            except sqlite3.Error:
                self.db.rollback()
                raise Fault("quota", "Tenant quota ledger is unavailable", 503) from None

    def day(self):
        return datetime.datetime.fromtimestamp(self.clock(), datetime.timezone.utc).date().isoformat()

    def open_session(self, owner, session_id):
        profile = self.profile(owner)
        with self.transaction():
            old = self.db.execute("SELECT owner FROM tenant_sessions WHERE id=?", (session_id,)).fetchone()
            if old is not None:
                raise Fault("validation", "Session admission ID already exists", 409)
            archived = self.db.execute("SELECT count(*) FROM tenant_sessions WHERE owner=?", (owner,)).fetchone()[0]
            if archived >= profile["max_archived_sessions"]:
                raise Fault("quota", "Owner lifetime session admission quota reached", 429)
            count = self.db.execute("SELECT count(*) FROM tenant_sessions WHERE owner=? AND state='active'", (owner,)).fetchone()[0]
            if count >= profile["max_sessions"]:
                raise Fault("busy", "Owner active session capacity reached", 429, True)
            self.db.execute("INSERT INTO tenant_sessions VALUES(?,?,'active')", (session_id, owner))

    def release_session(self, session_id):
        with self.transaction():
            self.db.execute("UPDATE tenant_sessions SET state='released' WHERE id=? AND state='active'", (session_id,))

    def start_run(self, owner, session_id, run_id):
        profile = self.profile(owner)
        with self.transaction():
            session = self.db.execute("SELECT owner,state FROM tenant_sessions WHERE id=?", (session_id,)).fetchone()
            if session is None or session["owner"] != owner or session["state"] != "active":
                raise Fault("auth", "Session admission is unavailable to this identity", 403)
            if self.db.execute("SELECT 1 FROM tenant_runs WHERE id=?", (run_id,)).fetchone():
                raise Fault("validation", "Run admission ID already exists", 409)
            archived = self.db.execute("SELECT count(*) FROM tenant_runs WHERE owner=?", (owner,)).fetchone()[0]
            if archived >= profile["max_archived_runs"]:
                raise Fault("quota", "Owner lifetime run admission quota reached", 429)
            own = self.db.execute("SELECT count(*) FROM tenant_runs WHERE owner=? AND state='active'", (owner,)).fetchone()[0]
            total = self.db.execute("SELECT count(*) FROM tenant_runs WHERE state='active'").fetchone()[0]
            if own >= profile["max_runs"] or total >= self.global_run_limit:
                raise Fault("busy", "Owner or global active run capacity reached", 429, True)
            self.db.execute("INSERT INTO tenant_runs VALUES(?,?,?,'active')", (run_id, session_id, owner))

    def finish_run(self, run_id):
        with self.transaction():
            self.db.execute("UPDATE model_admissions SET state='held' WHERE run_id=? AND state='reserved'", (run_id,))
            self.db.execute("UPDATE tenant_runs SET state='finished' WHERE id=? AND state='active'", (run_id,))

    def reserve_model(self, owner, run_id, call_id):
        profile = self.profile(owner)
        day = self.day()
        with self.transaction():
            run = self.db.execute("SELECT owner,state FROM tenant_runs WHERE id=?", (run_id,)).fetchone()
            if run is None or run["owner"] != owner or run["state"] != "active":
                raise Fault("auth", "Run admission is unavailable to this identity", 403)
            if self.db.execute("SELECT id FROM model_admissions WHERE id=?", (call_id,)).fetchone():
                raise Fault("validation", "Model call was already admitted; never replay an ambiguous RPC", 409)
            usage = self.db.execute("SELECT count(*),coalesce(sum(charged),0) FROM model_admissions WHERE owner=? AND day=?", (owner, day)).fetchone()
            if usage[0] >= profile["daily_model_calls"] or usage[1] + profile["token_reservation"] > profile["daily_token_budget"]:
                raise Fault("quota", "Owner daily model admission quota reached", 429, True)
            self.db.execute("INSERT INTO model_admissions(id,run_id,owner,day,reservation,charged,state) VALUES(?,?,?,?,?,?,'reserved')",
                            (call_id, run_id, owner, day, profile["token_reservation"], profile["token_reservation"]))
        return call_id

    def settle_model(self, call_id, tokens=None, known_tokens=0):
        if tokens is not None and (type(tokens) is not int or not 0 <= tokens <= 1_000_000_000):
            raise ValueError("Reported model usage must be a bounded nonnegative integer")
        if type(known_tokens) is not int or not 0 <= known_tokens <= 1_000_000_000:
            raise ValueError("Known model usage must be a bounded nonnegative integer")
        with self.transaction():
            old = self.db.execute("SELECT * FROM model_admissions WHERE id=?", (call_id,)).fetchone()
            if old is None:
                raise Fault("validation", "Unknown model admission", 409)
            if old["state"] == "settled":
                if tokens != old["charged"]:
                    raise Fault("validation", "Model admission already settled with another outcome", 409)
                return
            if tokens is None:
                charged = max(old["charged"], old["reservation"], known_tokens)
                reported = max(old["reported"], known_tokens)
                self.db.execute("UPDATE model_admissions SET charged=?,reported=?,state='held' WHERE id=?", (charged, reported, call_id))
            else:
                if tokens < old["reported"]:
                    raise Fault("validation", "Reported usage cannot erase already known usage", 409)
                self.db.execute("UPDATE model_admissions SET charged=?,reported=?,state='settled' WHERE id=?", (tokens, tokens, call_id))

    def usage(self, owner, day=None):
        self.profile(owner)
        with self.transaction():
            calls = self.db.execute("SELECT count(*),coalesce(sum(charged),0),coalesce(sum(reported),0) FROM model_admissions WHERE owner=? AND day=?", (owner, day or self.day())).fetchone()
            return {"model_calls": calls[0], "charged_tokens": calls[1], "reported_tokens": calls[2],
                    "active_sessions": self.db.execute("SELECT count(*) FROM tenant_sessions WHERE owner=? AND state='active'", (owner,)).fetchone()[0],
                    "active_runs": self.db.execute("SELECT count(*) FROM tenant_runs WHERE owner=? AND state='active'", (owner,)).fetchone()[0],
                    "global_active_runs": self.db.execute("SELECT count(*) FROM tenant_runs WHERE state='active'").fetchone()[0]}

    def close(self):
        with self.lock:
            if not self.closed:
                self.db.close()
                self.closed = True
                if self.lock_fd is not None:
                    os.close(self.lock_fd)
                    self.lock_fd = None
