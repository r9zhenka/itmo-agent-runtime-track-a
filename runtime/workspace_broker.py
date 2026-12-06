"""Root-only Unix mount broker. Worker/root lease authority are separate.

Production uses systemd units and fixed installed code. Tests inject a runner and
explicit trusted_uid; there is no CLI/environment switch to bypass privilege or
resource enforcement. Registry rows contain ownership/lifecycle, never tokens.
"""
import argparse
import fcntl
import grp
import json
import os
from pathlib import Path
import pwd
import re
import select
import signal
import socket
import sqlite3
import stat
import struct
import subprocess
import sys
import threading
import time
import uuid

from .mount_lease import CONTROL, TTL, write_owned_lease

SOCKET = "/run/project-a/workspace-broker.sock"
CONFIG = "/etc/project-a/workspace-broker.json"
REGISTRY = "/var/lib/project-a/workspaces.sqlite3"
INSTALLED_ROOT = "/opt/project-a"
SAFE_ENV = {"PATH": "/opt/project-a/bin:/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C.UTF-8"}
MAX_LINE = 8192


def integer(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("Invalid broker numeric setting")
    return value


def directory(path, trusted_uid, mode=None):
    path = Path(path)
    if not path.is_absolute() or any(part in (".", "..") for part in path.parts):
        raise ValueError("Broker directory must be an absolute trusted path")
    for current in reversed([path, *path.parents]):
        info = current.lstat()
        # Nonzero trusted_uid is an explicit non-root fixture override, usable
        # only with an injected runner. Production checks every ancestor.
        check_metadata = current == path or trusted_uid == 0
        if (not stat.S_ISDIR(info.st_mode) or check_metadata and
                (info.st_uid != trusted_uid or info.st_mode & 0o022)):
            raise ValueError("Broker directory is not trusted")
    if mode is not None:
        path.chmod(mode)
    return path


def validate_config(value):
    if not isinstance(value, dict) or value.get("v") != 1:
        raise ValueError("Invalid broker profile configuration")
    allowed = {"v", "workspace_root", "profiles", "socket_gid", "gateway_port",
               "max_mounts", "max_archived_mounts", "max_connections", "setup_timeout", "installed_root"}
    if set(value) - allowed:
        raise ValueError("Unknown broker setting")
    result = dict(value)
    result.setdefault("socket_gid", 0)
    result.setdefault("gateway_port", 18080)
    result.setdefault("max_mounts", 4)
    result.setdefault("max_archived_mounts", 1000)
    result.setdefault("max_connections", 32)
    result.setdefault("setup_timeout", 5)
    result.setdefault("installed_root", INSTALLED_ROOT)
    integer(result["socket_gid"], 0, 2**31 - 1)
    integer(result["gateway_port"], 1024, 65535)
    integer(result["max_mounts"], 1, 32)
    integer(result["max_archived_mounts"], 1, 100000)
    integer(result["max_connections"], 1, 32)
    integer(result["setup_timeout"], 1, 5)
    for key in ("workspace_root", "installed_root"):
        if (not isinstance(result.get(key), str) or not result[key].startswith("/")
                or any(c in result[key] for c in "\n\r\x00")
                or ".." in Path(result[key]).parts):
            raise ValueError("Invalid trusted broker path")
    profiles = result.get("profiles")
    if not isinstance(profiles, list) or not 1 <= len(profiles) <= 64:
        raise ValueError("Broker requires profiles")
    uids, gids, owners, ports = set(), set(), set(), set()
    for profile in profiles:
        fields = {"uid", "gid", "owner", "ports", "modes", "max_mounts",
                  "cpu_percent", "memory_bytes", "tasks_max"}
        if not isinstance(profile, dict) or set(profile) != fields:
            raise ValueError("Invalid broker profile fields")
        uid = integer(profile["uid"], 1, 2**31 - 1)
        gid = integer(profile["gid"], 1, 2**31 - 1)
        owner = profile["owner"]
        if (not isinstance(owner, str) or not owner.strip() or len(owner) > 128
                or any(ord(char) < 32 for char in owner)):
            raise ValueError("Invalid profile owner")
        if uid in uids or gid in gids or owner in owners:
            raise ValueError("Profiles require distinct UID/GID/owner")
        uids.add(uid); gids.add(gid); owners.add(owner)
        allowed_ports = profile["ports"]
        if not isinstance(allowed_ports, list) or not 1 <= len(allowed_ports) <= 8:
            raise ValueError("Invalid profile ports")
        for port in allowed_ports:
            integer(port, 1024, 65535)
            if port in ports:
                raise ValueError("Each reverse port belongs to one profile")
            ports.add(port)
        if (not isinstance(profile["modes"], list) or not profile["modes"]
                or len(profile["modes"]) != len(set(profile["modes"]))
                or any(mode not in ("ro", "rw") for mode in profile["modes"])):
            raise ValueError("Invalid allowed mount modes")
        integer(profile["max_mounts"], 1, len(allowed_ports))
        integer(profile["cpu_percent"], 1, 400)
        integer(profile["memory_bytes"], 16 * 1024**2, 16 * 1024**3)
        integer(profile["tasks_max"], 4, 4096)
    return result


def load_config(path=CONFIG):
    path = Path(path)
    directory(path.parent, 0)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
            or info.st_mode & 0o022 or info.st_size > 65536):
        raise ValueError("Broker configuration must be root-owned regular data")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if os.fstat(fd).st_ino != info.st_ino:
            raise ValueError("Broker config changed")
        with os.fdopen(fd, "r") as stream:
            fd = None
            return validate_config(json.load(stream))
    finally:
        if fd is not None:
            os.close(fd)


def validate_accounts(profiles):
    for profile in profiles:
        account = pwd.getpwuid(profile["uid"])
        if account.pw_gid != profile["gid"]:
            raise ValueError("Profile primary group differs from Unix account")
        groups = os.getgrouplist(account.pw_name, account.pw_gid)
        forbidden = {0}
        for name in ("docker", "sudo", "wheel"):
            try:
                forbidden.add(grp.getgrnam(name).gr_gid)
            except KeyError:
                pass
        if forbidden.intersection(groups):
            raise ValueError("Mount profile account has privileged group membership")


class Worker:
    def __init__(self, process, unit):
        self.process, self.unit, self.pending = process, unit, b""

    def send(self, command):
        self.process.stdin.write(command.encode("ascii") + b"\n")
        self.process.stdin.flush()

    def event(self, timeout):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.pending:
            remaining = max(0, deadline - time.monotonic())
            if not select.select([self.process.stdout], [], [], remaining)[0]:
                return None
            data = os.read(self.process.stdout.fileno(), 4096)
            if not data:
                raise RuntimeError("Mount worker exited")
            self.pending += data
            if len(self.pending) > MAX_LINE:
                raise RuntimeError("Invalid mount worker response")
        line, self.pending = self.pending.split(b"\n", 1)
        value = json.loads(line)
        if not isinstance(value, dict) or value.get("state") not in (
                "ready", "heartbeat", "revoked", "closed", "error"):
            raise RuntimeError("Invalid mount worker response")
        return value


class SystemdRunner:
    def __init__(self, installed_root):
        directory(installed_root, 0)
        self.installed_root = str(installed_root)
        runtime = directory(Path(installed_root) / "runtime", 0)
        self.wrapper = Path(installed_root) / "bin" / "broker-worker.py"
        directory(self.wrapper.parent, 0)
        for source in [*runtime.glob("*.py"), self.wrapper]:
            info = source.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                    or info.st_nlink != 1 or info.st_mode & 0o022):
                raise ValueError("Worker Python source is not immutable root-owned code")

    def start(self, profile, config, unit):
        slice_name = f"project-a-user-{profile['uid']}.slice"
        limits = [f"CPUQuota={profile['cpu_percent']}%",
                  f"MemoryMax={profile['memory_bytes']}", f"TasksMax={profile['tasks_max']}"]
        # Installer provides root-owned slice units. Failure is fatal: do not
        # start a guard first and briefly leave aggregate resources unbounded.
        subprocess.run(["systemctl", "start", slice_name], check=True, timeout=15,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env=SAFE_ENV)
        subprocess.run(["systemctl", "set-property", "--runtime", slice_name, *limits],
                       check=True, timeout=15, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=SAFE_ENV)
        # This tiny root-owned prelude clears supplementary groups before the
        # guard's first import. systemd User=uid alone initializes NSS groups.
        # Do not set NNP/capability/mount-namespace properties: fusermount3 needs
        # its narrowly scoped setuid privilege and host mount propagation.
        argv = ["systemd-run", "--quiet", "--pipe", "--wait", "--collect", "--unit=" + unit,
                "--slice=" + slice_name, "--property=User=root", "--property=Group=root",
                "--property=KillMode=control-group", "--property=TimeoutStopSec=35s",
                *["--property=" + item for item in limits],
                "/usr/bin/python3", "-I", "-u", str(self.wrapper),
                "--uid", str(profile["uid"]), "--gid", str(profile["gid"]),
                "--installed-root", self.installed_root]
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, close_fds=True, env=SAFE_ENV)
        try:
            process.stdin.write(json.dumps(config).encode() + b"\n")
            process.stdin.flush()
        except BaseException:
            process.stdin.close()
            process.terminate()
            process.wait(timeout=5)
            self.stop(unit)
            raise
        return Worker(process, unit)

    def stop(self, unit):
        state = subprocess.run(["systemctl", "show", "--property=LoadState", "--value", unit],
                               check=False, timeout=10, capture_output=True, text=True,
                               stdin=subprocess.DEVNULL, env=SAFE_ENV)
        if state.stdout.strip() == "not-found":
            return
        if state.returncode:
            raise RuntimeError("Cannot determine worker unit state")
        subprocess.run(["systemctl", "stop", unit], check=True, timeout=45,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, env=SAFE_ENV)

    def close(self, worker):
        worker.process.stdin.close()
        try:
            worker.process.wait(timeout=40)
        except subprocess.TimeoutExpired:
            self.stop(worker.unit)
            worker.process.wait(timeout=5)
        finally:
            worker.process.stdout.close()
        if worker.process.returncode:
            raise RuntimeError("Mount worker cleanup failed")

    def unmount(self, path):
        if os.path.ismount(path):
            subprocess.run(["fusermount3", "-uz", str(path)], check=True, timeout=10,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, env=SAFE_ENV)
        if os.path.ismount(path):
            raise RuntimeError("Mount remained attached")


class WorkspaceBroker:
    def __init__(self, config, *, socket_path=SOCKET, registry_path=REGISTRY,
                 runner=None, trusted_uid=0):
        self.config = validate_config(config)
        if runner is None and (trusted_uid != 0 or os.geteuid() != 0):
            raise PermissionError("Production workspace broker must run as root")
        self.trusted_uid = trusted_uid
        self.root = directory(self.config["workspace_root"], trusted_uid)
        self.socket_path = Path(socket_path)
        directory(self.socket_path.parent, trusted_uid)
        registry_path = Path(registry_path)
        directory(registry_path.parent, trusted_uid, 0o700)
        # A live root service holds this lock before ANY registry/control writes,
        # recovery or socket bind. Socket probing alone has a startup TOCTOU.
        lock_path = registry_path.with_name(registry_path.name + ".lock")
        self.registry_lock = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        self.db = None
        try:
            info = os.fstat(self.registry_lock)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != trusted_uid
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError("Broker lifetime lock is not private regular data")
            try:
                fcntl.flock(self.registry_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Workspace broker is already running") from None
            control = self.root / CONTROL
            control.mkdir(mode=0o755, exist_ok=True)
            directory(control, trusted_uid, 0o755)
            if registry_path.exists() or registry_path.is_symlink():
                info = registry_path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != trusted_uid
                        or info.st_nlink != 1 or info.st_mode & 0o077):
                    raise ValueError("Broker registry is not private regular data")
            self.runner = runner if runner is not None else SystemdRunner(self.config["installed_root"])
            if runner is None:
                validate_accounts(self.config["profiles"])
            self.profiles = {p["uid"]: p for p in self.config["profiles"]}
            self.lock = threading.RLock()
            self.db = sqlite3.connect(registry_path, check_same_thread=False)
            registry_path.chmod(0o600)
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("CREATE TABLE IF NOT EXISTS mounts (workspace TEXT PRIMARY KEY, uid INTEGER,"
                            " gid INTEGER, owner TEXT, mode TEXT, port INTEGER, unit TEXT,"
                            " status TEXT, created REAL, updated REAL)")
            self.db.commit()
        except BaseException:
            if self.db is not None:
                self.db.close()
            os.close(self.registry_lock)
            self.registry_lock = None
            raise
        self.active_connections = 0
        self.peer_connections = {}
        self.connections, self.threads = set(), set()
        self.stop_event = threading.Event()
        self.listener = None
        self.closed = False

    def lease(self, row, expires):
        write_owned_lease(self.root, row["workspace"], row["owner"], row["uid"], row["gid"],
                          row["mode"], expires, trusted_uid=self.trusted_uid)

    def status(self, row, status):
        with self.lock, self.db:
            self.db.execute("UPDATE mounts SET status=?,updated=? WHERE workspace=?",
                            (status, time.time(), row["workspace"]))

    def reserve(self, profile, body):
        if (not isinstance(body, dict) or set(body) != {"op", "port", "mode", "token"}
                or body.get("op") != "mount" or type(body.get("port")) is not int
                or body["port"] not in profile["ports"] or body.get("mode") not in profile["modes"]
                or not isinstance(body.get("token"), str) or not 32 <= len(body["token"]) <= 512
                or any(ord(c) < 33 or ord(c) > 126 for c in body["token"])):
            raise ValueError("Mount request not allowed by peer profile")
        with self.lock:
            # Lifetime per-owner admission includes failed and closed mounts,
            # including attempts whose caller later fails gateway authentication.
            # Count durable rows before allocating any path/lease/new row; restart
            # never resets this storage bound. No automatic retention/deletion.
            archived = self.db.execute("SELECT COUNT(*) FROM mounts WHERE owner=?",
                                       (profile["owner"],)).fetchone()[0]
            if archived >= self.config["max_archived_mounts"]:
                raise RuntimeError("Owner mount history admission limit reached")
            active = self.db.execute("SELECT uid,port FROM mounts WHERE status!='closed'").fetchall()
            if (len(active) >= self.config["max_mounts"]
                    or sum(uid == profile["uid"] for uid, _ in active) >= profile["max_mounts"]
                    or any(port == body["port"] for _, port in active)):
                raise RuntimeError("Mount admission limit reached")
            workspace = "remote-" + uuid.uuid4().hex
            row = {key: profile[key] for key in ("uid", "gid", "owner")}
            row.update(workspace=workspace, mode=body["mode"], port=body["port"],
                       unit="project-a-mount-" + workspace.removeprefix("remote-") + ".service")
            path = self.root / workspace
            path.mkdir(mode=0o700)
            try:
                os.chown(path, profile["uid"], profile["gid"])
                self.lease(row, 0)  # No command may use an unverified mount.
                with self.db:
                    self.db.execute("INSERT INTO mounts VALUES (?,?,?,?,?,?,?,?,?,?)",
                                    (*[row[k] for k in ("workspace", "uid", "gid", "owner", "mode", "port", "unit")],
                                     "starting", time.time(), time.time()))
            except BaseException:
                (self.root / CONTROL / (workspace + ".json")).unlink(missing_ok=True)
                path.rmdir()
                raise
            return row

    def cleanup(self, row, worker=None):
        # Revoke first even if worker stop/unmount later fails. Failed cleanup
        # remains in registry/admission count, with no valid lease.
        failure = False
        try:
            self.lease(row, 0)
        except Exception:
            failure = True
            # A failed rewrite must not leave the previous live lease usable.
            try:
                (self.root / CONTROL / (row["workspace"] + ".json")).unlink(missing_ok=True)
            except OSError:
                pass
        try:
            self.status(row, "revoked")
        except Exception:
            failure = True
        try:
            if worker is not None:
                self.runner.close(worker)
            else:
                self.runner.stop(row["unit"])
        except Exception:
            # Worker exit1 can mean setup/probe/operation failed even when its
            # finally cleanup succeeded. A successful root stop proves the unit
            # is gone; unmount and empty-directory checks below still must pass.
            # Only inability to establish that stop is a cleanup failure.
            try:
                self.runner.stop(row["unit"])
            except Exception:
                failure = True
        path = self.root / row["workspace"]
        try:
            self.runner.unmount(path)
            if path.exists():
                info = path.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != row["uid"]:
                    raise RuntimeError("Mountpoint no longer belongs to registry owner")
                path.rmdir()  # Never recursively remove exported files.
            (self.root / CONTROL / (row["workspace"] + ".json")).unlink(missing_ok=True)
        except Exception:
            failure = True
        try:
            self.status(row, "cleanup_failed" if failure else "closed")
        except Exception:
            failure = True
        return not failure

    def recover(self):
        with self.lock:
            self.db.row_factory = sqlite3.Row
            rows = [dict(row) for row in self.db.execute("SELECT * FROM mounts WHERE status!='closed'")]
        for row in rows:
            if not re.fullmatch(r"remote-[0-9a-f]{32}", row["workspace"]):
                raise ValueError("Registry workspace is invalid")
            self.cleanup(row)

    @staticmethod
    def send(connection, value):
        connection.sendall(json.dumps(value).encode() + b"\n")

    def handle(self, connection, profile):
        row = worker = None
        try:
            setup_deadline = time.monotonic() + self.config["setup_timeout"]
            pending = b""
            while b"\n" not in pending:
                remaining = setup_deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("Mount setup deadline exceeded")
                connection.settimeout(remaining)
                data = connection.recv(min(1024, MAX_LINE + 1 - len(pending)))
                if not data:
                    return
                pending += data
                if len(pending) > MAX_LINE:
                    raise ValueError("Mount request too large")
            line, pending = pending.split(b"\n", 1)
            row = self.reserve(profile, json.loads(line))
            config = {"root": str(self.root), "mode": row["mode"], "workspace": row["workspace"],
                      "broker_managed": True, "url": f"http://127.0.0.1:{row['port']}/",
                      "token": json.loads(line)["token"], "uid": row["uid"], "gid": row["gid"]}
            worker = self.runner.start(profile, config, row["unit"])
            del config, line
            deadline = time.monotonic() + 35
            verified, ready = False, False
            while not (ready and verified):
                if (select.select([connection], [], [], 0)[0]
                        and connection.recv(1, socket.MSG_PEEK) == b""):
                    raise RuntimeError("Client disconnected during mount setup")
                if time.monotonic() > deadline or self.stop_event.is_set():
                    raise RuntimeError("Mount readiness deadline")
                event = worker.event(1)
                if event is None:
                    continue
                if event["state"] == "heartbeat":
                    verified = True
                    self.lease(row, time.time() + TTL)
                elif event["state"] == "ready" and event.get("workspace") == row["workspace"]:
                    ready = True
                else:
                    raise RuntimeError("Mount worker failed before readiness")
            self.status(row, "ready")
            self.send(connection, {"state": "ready", "workspace": row["workspace"],
                                   "gateway_port": self.config["gateway_port"]})
            connection.settimeout(1)
            revoked = False
            last_heartbeat = time.monotonic()
            while not self.stop_event.is_set():
                event = worker.event(0)
                if event is not None:
                    if event["state"] == "heartbeat" and not revoked:
                        self.lease(row, time.time() + TTL)
                        last_heartbeat = time.monotonic()
                    elif event["state"] in ("error", "closed"):
                        raise RuntimeError("Mount worker failed")
                if not revoked and time.monotonic() - last_heartbeat > TTL / 2:
                    raise RuntimeError("Verified mount heartbeat missing")
                if b"\n" not in pending:
                    if not select.select([connection], [], [], 0.1)[0]:
                        continue
                    data = connection.recv(1024)
                    if not data:
                        break
                    pending += data
                    if len(pending) > MAX_LINE:
                        raise ValueError("Invalid broker control")
                if b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    command = json.loads(line)
                    if command == {"op": "close"}:
                        break
                    if command == {"op": "revoke"} and not revoked:
                        self.lease(row, 0)
                        self.status(row, "revoked")
                        revoked = True
                        worker.send("revoke")
                        self.send(connection, {"state": "revoked"})
                    else:
                        raise ValueError("Invalid broker control")
        except Exception:
            # Never echo request, token, backend error or arbitrary worker text.
            try:
                self.send(connection, {"state": "error", "message": "Workspace broker rejected or lost the mount"})
            except OSError:
                pass
        finally:
            try:
                clean = row is None or self.cleanup(row, worker)
            except Exception:
                clean = False
            try:
                self.send(connection, {"state": "closed", "clean": clean})
            except OSError:
                pass
            connection.close()
            with self.lock:
                self.connections.discard(connection)
                self.active_connections -= 1
                self.peer_connections[profile["uid"]] -= 1
                self.threads.discard(threading.current_thread())

    def admit(self, connection):
        # This executes in the accept thread, before any body or worker thread.
        _, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        with self.lock:
            profile = self.profiles.get(uid)
            if (profile is None or self.active_connections >= self.config["max_connections"]
                    or self.peer_connections.get(uid, 0) >= profile["max_mounts"] + 1):
                connection.close()
                return False
            self.active_connections += 1
            self.peer_connections[uid] = self.peer_connections.get(uid, 0) + 1
            self.connections.add(connection)
            thread = threading.Thread(target=self.handle, args=(connection, profile), daemon=True)
            self.threads.add(thread)
            try:
                thread.start()
            except BaseException:
                self.threads.discard(thread)
                self.connections.discard(connection)
                self.active_connections -= 1
                self.peer_connections[uid] -= 1
                connection.close()
                raise
            return True

    def serve(self):
        if self.socket_path.exists() or self.socket_path.is_symlink():
            info = self.socket_path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != self.trusted_uid:
                raise ValueError("Existing broker socket is not trusted")
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(1)
                try:
                    probe.connect(str(self.socket_path))
                except ConnectionRefusedError:
                    self.socket_path.unlink()
                else:
                    raise RuntimeError("Workspace broker is already running")
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(self.socket_path))
        os.chown(self.socket_path, self.trusted_uid, self.config["socket_gid"])
        self.socket_path.chmod(0o660)
        self.listener.listen(32)
        self.listener.settimeout(0.5)
        try:
            # Only the instance that owns the bound endpoint may revoke old rows.
            self.recover()
            while not self.stop_event.is_set():
                try:
                    connection, _ = self.listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if self.stop_event.is_set():
                        break
                    raise
                self.admit(connection)
        finally:
            self.close()

    def close(self):
        with self.lock:
            if self.closed:
                return
        self.stop_event.set()
        if self.listener is not None:
            self.listener.close()
        with self.lock:
            connections, threads = list(self.connections), list(self.threads)
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        for thread in threads:
            thread.join(timeout=50)
        with self.lock:
            if self.threads:
                raise RuntimeError("Broker cleanup is still running")
            self.db.close()
            os.close(self.registry_lock)
            self.registry_lock = None
            self.closed = True
        if self.listener is not None:
            self.socket_path.unlink(missing_ok=True)
            self.listener = None


def worker_main(argv=None):
    """Root-owned wrapper entrypoint; drop before guard import or stdin read."""
    if os.geteuid() != 0:
        raise PermissionError("Mount worker launcher must start as root")
    parser = argparse.ArgumentParser()
    parser.add_argument("--uid", type=int, required=True)
    parser.add_argument("--gid", type=int, required=True)
    parser.add_argument("--installed-root", default=INSTALLED_ROOT)
    args = parser.parse_args(argv)
    integer(args.uid, 1, 2**31 - 1)
    integer(args.gid, 1, 2**31 - 1)
    directory(args.installed_root, 0)
    os.environ.clear()
    os.environ.update(SAFE_ENV)
    os.setgroups([])
    os.setgid(args.gid)
    os.setuid(args.uid)
    # Python -I and the wrapper's trusted root path exclude caller cwd/PYTHONPATH.
    from .mount_guard import main as guard_main
    return guard_main()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=CONFIG)
    parser.add_argument("--socket", default=SOCKET)
    parser.add_argument("--registry", default=REGISTRY)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Workspace broker must run as root")
    broker = WorkspaceBroker(load_config(args.config), socket_path=args.socket, registry_path=args.registry)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: broker.stop_event.set())
    broker.serve()


if __name__ == "__main__":
    main()
