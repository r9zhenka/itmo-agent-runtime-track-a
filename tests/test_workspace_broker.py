import io
import json
import os
from pathlib import Path
import socket
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from runtime import workspace_broker as broker_module
from runtime.broker_client import client_request, run as run_helper
from runtime.mount_lease import CONTROL
from runtime.remote_mount import MountedFolder
from runtime.workspace_broker import WorkspaceBroker, SystemdRunner, validate_config, worker_main


class FakeWorker:
    def __init__(self, workspace):
        self.events = [{"state": "heartbeat"}, {"state": "ready", "workspace": workspace}]
        self.closed = False
        self.heartbeats = True
        self.last = time.monotonic()
        self.commands = []

    def event(self, timeout):
        if self.events:
            return self.events.pop(0)
        if self.heartbeats and not self.closed and time.monotonic() - self.last > 0.05:
            self.last = time.monotonic()
            return {"state": "heartbeat"}
        time.sleep(min(timeout, 0.005))
        return None

    def send(self, command):
        self.commands.append(command)
        if command == "revoke":
            self.heartbeats = False


class FakeRunner:
    def __init__(self):
        self.started, self.stopped, self.closed = [], [], []
        self.unmount_error = False
        self.bootstrap_error = False
        self.operation_exit_failure = False

    def start(self, profile, config, unit):
        lease = Path(config["root"]) / CONTROL / (config["workspace"] + ".json")
        assert json.loads(lease.read_text())["expires"] == 0
        worker = FakeWorker(config["workspace"])
        if self.bootstrap_error:
            worker.events = [{"state": "ready", "workspace": config["workspace"]}, {"state": "error"}]
        self.started.append((profile, dict(config), unit, worker))
        return worker

    def close(self, worker):
        worker.closed = True
        self.closed.append(worker)
        if self.operation_exit_failure:
            raise RuntimeError("fixture worker operation exit1 after finally cleanup")

    def stop(self, unit):
        self.stopped.append(unit)

    def unmount(self, path):
        if self.unmount_error:
            raise RuntimeError("fixture failed unmount")


class BrokerTests(unittest.TestCase):
    def setUp(self):
        # Explicit non-root fixture, never a production/environment bypass.
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".broker-test-")
        self.base = Path(self.temp.name)
        self.root = self.base / "workspaces"
        self.root.mkdir(mode=0o755)
        self.private = self.base / "private"
        self.private.mkdir(mode=0o700)
        self.config = {"v": 1, "workspace_root": str(self.root), "socket_gid": os.getgid(),
                       "gateway_port": 18081, "max_mounts": 2, "max_connections": 8, "setup_timeout": 1,
                       "profiles": [{"uid": os.getuid(), "gid": os.getgid(), "owner": "alice",
                                     "ports": [22001, 22002], "modes": ["ro", "rw"], "max_mounts": 2,
                                     "cpu_percent": 100, "memory_bytes": 268435456, "tasks_max": 64}]}
        self.runner = FakeRunner()
        self.broker = self.make_broker()
        self.server_thread = None
        self.clients = []

    def make_broker(self):
        return WorkspaceBroker(self.config, socket_path=self.base / "broker.sock",
                               registry_path=self.private / "registry.sqlite3", runner=self.runner,
                               trusted_uid=os.getuid())

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.broker.stop_event.set()
        if self.server_thread:
            self.server_thread.join(timeout=3)
            self.assertFalse(self.server_thread.is_alive())
        self.broker.close()
        self.temp.cleanup()

    def start(self):
        self.server_thread = threading.Thread(target=self.broker.serve)
        self.server_thread.start()
        deadline = time.monotonic() + 2
        while not self.broker.socket_path.exists() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(self.broker.socket_path.exists())

    def connect(self):
        client = socket.socket(socket.AF_UNIX)
        client.settimeout(2)
        client.connect(str(self.broker.socket_path))
        self.clients.append(client)
        return client

    def send(self, client, value):
        client.sendall(json.dumps(value).encode() + b"\n")

    def receive(self, client):
        line = b""
        while not line.endswith(b"\n"):
            part = client.recv(1)
            if not part:
                raise EOFError()
            line += part
        return json.loads(line)

    def request(self, **changes):
        body = {"op": "mount", "port": 22001, "mode": "rw", "token": "m" * 40}
        body.update(changes)
        return body

    def row(self, workspace):
        with self.broker.lock:
            return self.broker.db.execute("SELECT status FROM mounts WHERE workspace=?", (workspace,)).fetchone()[0]

    def wait_closed(self, workspace):
        deadline = time.monotonic() + 2
        while self.row(workspace) not in ("closed", "cleanup_failed") and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.row(workspace), "closed")

    def test_actual_peer_gets_only_profile_owned_opaque_workspace_and_eof_revokes(self):
        self.start()
        client = self.connect()
        self.send(client, self.request())
        result = self.receive(client)
        workspace = result["workspace"]
        self.assertRegex(workspace, r"^remote-[0-9a-f]{32}$")
        self.assertEqual(result["gateway_port"], 18081)
        lease = self.root / CONTROL / (workspace + ".json")
        saved = json.loads(lease.read_text())
        self.assertEqual((saved["owner"], saved["uid"], saved["mode"]), ("alice", os.getuid(), "rw"))
        self.assertGreater(saved["expires"], time.time())
        client.close()
        self.wait_closed(workspace)
        self.assertFalse(lease.exists())
        self.assertFalse((self.root / workspace).exists())
        self.assertEqual(len(self.runner.closed), 1)

    def test_eof_during_bootstrap_revokes_without_waiting_for_ready_deadline(self):
        original = self.runner.start
        def hold(*args):
            worker = original(*args)
            worker.events = []
            worker.heartbeats = False
            return worker
        self.start()
        with patch.object(self.runner, "start", side_effect=hold):
            client = self.connect(); self.send(client, self.request())
            deadline = time.monotonic() + 1
            while not self.runner.started and time.monotonic() < deadline:
                time.sleep(0.005)
            workspace = self.runner.started[0][1]["workspace"]
            client.close()
            self.wait_closed(workspace)
        self.assertFalse((self.root / CONTROL / (workspace + ".json")).exists())

    def test_second_broker_does_not_recover_or_revoke_live_first_instance(self):
        self.start()
        client = self.connect(); self.send(client, self.request())
        workspace = self.receive(client)["workspace"]
        with patch.object(broker_module.sqlite3, "connect") as database, \
                self.assertRaisesRegex(RuntimeError, "already running"):
            self.make_broker()
        database.assert_not_called()
        self.assertEqual(self.row(workspace), "ready")
        self.assertFalse(self.runner.closed)
        self.assertFalse(self.runner.stopped)
        client.close(); self.wait_closed(workspace)

    def test_forbidden_port_owner_uid_or_client_token_never_starts_worker(self):
        self.start()
        for changes in ({"port": 22003}, {"owner": "bob"}, {"uid": 20002}, {"client_token": "secret"}):
            with self.subTest(changes=list(changes)):
                client = self.connect()
                self.send(client, self.request(**changes))
                self.assertEqual(self.receive(client)["state"], "error")
                client.close()
        self.assertFalse(self.runner.started)

    def test_profile_modes_and_busy_reverse_port_are_enforced(self):
        self.config["profiles"][0]["modes"] = ["ro"]
        self.start()
        bad = self.connect(); self.send(bad, self.request())
        self.assertEqual(self.receive(bad)["state"], "error")
        first = self.connect(); self.send(first, self.request(mode="ro"))
        workspace = self.receive(first)["workspace"]
        duplicate = self.connect(); self.send(duplicate, self.request(mode="ro"))
        self.assertEqual(self.receive(duplicate)["state"], "error")
        first.close(); self.wait_closed(workspace)

    def test_unknown_uid_rejected_before_body_or_thread(self):
        fake = Mock()
        fake.getsockopt.return_value = struct.pack("3i", 1, os.getuid() + 1, os.getgid())
        with patch.object(broker_module.threading, "Thread") as thread:
            self.assertFalse(self.broker.admit(fake))
        thread.assert_not_called()
        fake.recv.assert_not_called()
        fake.close.assert_called_once()

    def test_per_uid_connection_cap_applies_before_body(self):
        self.start()
        first = [self.connect() for _ in range(3)]
        deadline = time.monotonic() + 1
        while self.broker.active_connections < 3 and time.monotonic() < deadline:
            time.sleep(0.005)
        fourth = self.connect()
        self.assertEqual(fourth.recv(1), b"")
        self.assertEqual(self.broker.active_connections, 3)
        self.assertFalse(self.runner.started)
        for client in first:
            client.close()

    def test_absolute_setup_deadline_not_extended_by_trickled_bytes(self):
        self.start()
        client = self.connect()
        begun = time.monotonic()
        for byte in (b"{", b'"', b"o"):
            client.sendall(byte)
            time.sleep(0.4)
        self.assertEqual(self.receive(client)["state"], "error")
        self.assertLess(time.monotonic() - begun, 1.8)
        self.assertFalse(self.runner.started)

    def test_ready_without_verified_probe_does_not_publish_live_lease(self):
        self.runner.bootstrap_error = True
        published = []
        original = self.broker.lease
        def record(row, expires):
            published.append(expires)
            return original(row, expires)
        self.start()
        with patch.object(self.broker, "lease", side_effect=record):
            client = self.connect(); self.send(client, self.request())
            self.assertEqual(self.receive(client)["state"], "error")
            self.assertEqual(self.receive(client)["state"], "closed")
        self.assertTrue(published)
        self.assertTrue(all(expires == 0 for expires in published))

    def test_missing_verified_heartbeat_revokes_without_waiting_for_client_eof(self):
        self.start()
        with patch.object(broker_module, "TTL", 0.2):
            client = self.connect(); self.send(client, self.request())
            workspace = self.receive(client)["workspace"]
            self.runner.started[0][-1].heartbeats = False
            self.assertEqual(self.receive(client)["state"], "error")
            self.assertEqual(self.receive(client)["state"], "closed")
            self.wait_closed(workspace)

    def test_operation_exit1_after_successful_stop_and_unmount_closes_registry_row(self):
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        self.broker.lease(row, time.time() + 10)
        worker = FakeWorker(row["workspace"])
        lease_path = self.root / CONTROL / (row["workspace"] + ".json")
        stop = self.runner.stop
        def prove_stop(unit):
            # Revocation precedes both graceful close and forced stop fallback.
            self.assertEqual(json.loads(lease_path.read_text())["expires"], 0)
            stop(unit)
        self.runner.operation_exit_failure = True
        with patch.object(self.runner, "stop", side_effect=prove_stop):
            self.assertTrue(self.broker.cleanup(row, worker))
        self.assertTrue(worker.closed)
        self.assertEqual(self.runner.stopped, [row["unit"]])
        self.assertEqual(self.row(row["workspace"]), "closed")
        self.assertFalse(lease_path.exists())
        self.assertFalse((self.root / row["workspace"]).exists())

    def test_failed_setups_with_exit1_do_not_exhaust_active_ports_or_mount_capacity(self):
        self.runner.bootstrap_error = True
        self.runner.operation_exit_failure = True
        self.start()
        for _ in range(self.config["profiles"][0]["max_mounts"] + 1):
            client = self.connect()
            self.send(client, self.request())
            self.assertEqual(self.receive(client)["state"], "error")
            closed = self.receive(client)
            self.assertEqual(closed["state"], "closed")
            self.assertTrue(closed["clean"])
            client.close()
        self.assertEqual(len(self.runner.started), 3)
        self.assertEqual(len(self.runner.stopped), 3)
        with self.broker.lock:
            self.assertEqual(self.broker.db.execute("SELECT COUNT(*) FROM mounts").fetchone()[0], 3)
            self.assertEqual(self.broker.db.execute("SELECT COUNT(*) FROM mounts WHERE status!='closed'").fetchone()[0], 0)

    def test_uncertain_stop_stays_cleanup_failed_even_if_unmount_and_path_removal_succeed(self):
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        worker = FakeWorker(row["workspace"])
        self.runner.operation_exit_failure = True
        with patch.object(self.runner, "stop", side_effect=RuntimeError("unknown unit state")):
            self.assertFalse(self.broker.cleanup(row, worker))
        self.assertEqual(self.row(row["workspace"]), "cleanup_failed")
        with self.assertRaises(RuntimeError):
            self.broker.reserve(self.config["profiles"][0], self.request())

    def test_cleanup_failure_keeps_revoked_lease_and_blocks_admission(self):
        self.runner.unmount_error = True
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        self.assertFalse(self.broker.cleanup(row))
        self.assertEqual(self.row(row["workspace"]), "cleanup_failed")
        saved = json.loads((self.root / CONTROL / (row["workspace"] + ".json")).read_text())
        self.assertEqual(saved["expires"], 0)
        with self.assertRaises(RuntimeError):
            self.broker.reserve(self.config["profiles"][0], self.request())

    def test_lease_storage_failure_still_stops_worker_and_removes_authority(self):
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        self.broker.lease(row, time.time() + 10)
        worker = FakeWorker(row["workspace"])
        with patch.object(self.broker, "lease", side_effect=OSError("storage unavailable")):
            self.assertFalse(self.broker.cleanup(row, worker))
        self.assertTrue(worker.closed)
        self.assertFalse((self.root / CONTROL / (row["workspace"] + ".json")).exists())
        self.assertFalse((self.root / row["workspace"]).exists())
        self.assertEqual(self.row(row["workspace"]), "cleanup_failed")

    def test_lifetime_turnover_cap_counts_closed_rows_before_any_new_path_or_lease(self):
        self.broker.config["max_archived_mounts"] = 2
        for _ in range(2):
            row = self.broker.reserve(self.config["profiles"][0], self.request())
            self.assertTrue(self.broker.cleanup(row))
        self.assertEqual(self.broker.db.execute("SELECT COUNT(*) FROM mounts").fetchone()[0], 2)
        before = set(self.root.iterdir())
        with patch.object(self.broker, "lease") as lease, self.assertRaises(RuntimeError):
            self.broker.reserve(self.config["profiles"][0], self.request(port=22002))
        lease.assert_not_called()
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(self.broker.db.execute("SELECT COUNT(*) FROM mounts").fetchone()[0], 2)

    def test_lifetime_mount_cap_also_counts_failed_rows(self):
        self.broker.config["max_archived_mounts"] = 1
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        self.broker.status(row, "cleanup_failed")
        # Another reverse port still has active capacity; lifetime storage is
        # the reason admission fails, independently of gateway authentication.
        with self.assertRaisesRegex(RuntimeError, "history admission"):
            self.broker.reserve(self.config["profiles"][0], self.request(port=22002))
        self.assertTrue(self.broker.cleanup(row))

    def test_lifetime_mount_cap_is_durable_across_broker_restart(self):
        self.config["max_archived_mounts"] = 1
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        self.assertTrue(self.broker.cleanup(row))
        self.broker.close()
        self.broker = self.make_broker()
        with self.assertRaises(RuntimeError):
            self.broker.reserve(self.config["profiles"][0], self.request())
        self.assertEqual(self.broker.db.execute("SELECT COUNT(*) FROM mounts").fetchone()[0], 1)
        self.assertEqual(self.row(row["workspace"]), "closed")

    def test_registry_contains_no_mount_or_client_credentials(self):
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        self.broker.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for path in self.private.iterdir():
            if path.is_file():
                self.assertNotIn(b"m" * 40, path.read_bytes())
                self.assertNotIn(b"c" * 40, path.read_bytes())
        self.broker.cleanup(row)

    def test_recovery_revokes_and_cleans_registry_rows_without_resuming_work(self):
        row = self.broker.reserve(self.config["profiles"][0], self.request())
        self.broker.lease(row, time.time() + 10)
        self.broker.close()
        self.broker = self.make_broker()
        self.broker.recover()
        self.assertEqual(self.row(row["workspace"]), "closed")
        self.assertEqual(self.runner.stopped, [row["unit"]])
        self.assertFalse(self.runner.started)

    def test_restricted_helper_keeps_client_token_out_of_broker_and_releases(self):
        self.start()
        read_fd, write_fd = os.pipe()
        os.write(write_fd, json.dumps({"port": 22001, "mode": "rw", "mount_token": "m" * 40,
                                      "client_token": "c" * 40}).encode() + b"\nclose\n")
        os.close(write_fd)
        observed, rpc_calls = [], []
        def factory(url, token, timeout):
            self.assertEqual(token, "c" * 40)
            self.assertEqual(url, "http://127.0.0.1:18081")
            def rpc(op, **fields):
                rpc_calls.append((op, fields))
                return {"session_id": "owned-session"} if op == "create" else {}
            return rpc
        try:
            result = run_helper(str(self.broker.socket_path), stdin_fd=read_fd,
                                publish=observed.append, rpc_factory=factory,
                                health=lambda *a, **kw: {"service": "gateway"})
        finally:
            os.close(read_fd)
        self.assertEqual(result, 0, observed)
        self.assertEqual([op for op, _ in rpc_calls], ["create", "release"])
        self.assertEqual(observed[0]["state"], "ready")
        self.assertEqual(observed[-1]["state"], "closed")
        self.assertNotIn("c" * 40, json.dumps(self.runner.started[0][1]))

    def test_profile_schema_rejects_root_duplicate_uid_ports_and_unsafe_caps(self):
        for key, value in (("uid", 0), ("gid", 0), ("cpu_percent", 0), ("tasks_max", 0),
                           ("max_mounts", 3), ("ports", [80]), ("modes", ["root"])):
            config = json.loads(json.dumps(self.config))
            config["profiles"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_config(config)
        self.assertEqual(validate_config(self.config)["max_archived_mounts"], 1000)
        for value in (0, -1, True, 1.5, 100001):
            with self.subTest(max_archived_mounts=value), self.assertRaises(ValueError):
                validate_config(dict(self.config, max_archived_mounts=value))
        config = json.loads(json.dumps(self.config))
        config["profiles"].append(dict(config["profiles"][0]))
        with self.assertRaises(ValueError):
            validate_config(config)


class ManagedWorkerTests(unittest.TestCase):
    def test_broker_mount_never_writes_or_removes_root_lease_or_mountpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); workspace = "remote-" + "a" * 32
            path = root / workspace; path.mkdir(mode=0o700)
            (root / CONTROL).mkdir(); lease = root / CONTROL / (workspace + ".json")
            lease.write_text("root-owned metadata sentinel")
            heartbeat = Mock(); process = Mock(); process.poll.return_value = None
            mount = MountedFolder(root, "rw", "http://127.0.0.1:22001/", "m" * 40,
                                  os.getuid(), os.getgid(), broker_managed=True,
                                  workspace=workspace, heartbeat=heartbeat)
            try:
                with patch("runtime.remote_mount.check_dependencies"), patch("runtime.remote_mount.probe"), \
                        patch("runtime.remote_mount.subprocess.Popen", return_value=process), \
                        patch("runtime.remote_mount.os.path.ismount", return_value=True), \
                        patch("runtime.remote_mount.write_lease") as legacy_write:
                    mount.start(); mount.revoke()
                    self.assertEqual(heartbeat.call_count, 1)
                    legacy_write.assert_not_called()
                with patch("runtime.remote_mount.os.path.ismount", return_value=False):
                    mount.close()
                self.assertTrue(path.exists())
                self.assertEqual(lease.read_text(), "root-owned metadata sentinel")
            finally:
                path.chmod(0o700)

    def test_failed_probe_never_heartbeats(self):
        with tempfile.TemporaryDirectory() as tmp:
            heartbeat = Mock()
            mount = MountedFolder(tmp, "rw", "http://127.0.0.1:22001/", "m" * 40,
                                  os.getuid(), os.getgid(), broker_managed=True,
                                  workspace="remote-" + "b" * 32, heartbeat=heartbeat)
            mount.process = Mock(); mount.process.poll.return_value = None
            with patch("runtime.remote_mount.os.path.ismount", return_value=True), \
                    patch("runtime.remote_mount.probe", side_effect=RuntimeError("failed probe")), \
                    self.assertRaises(RuntimeError):
                mount.renew()
            heartbeat.assert_not_called()

    def test_worker_launcher_clears_environment_and_groups_before_guard(self):
        order = []
        def guard():
            order.append("guard")
            self.assertNotIn("API_KEY", os.environ)
            self.assertEqual(os.environ["PATH"], "/opt/project-a/bin:/usr/bin:/bin")
            return 0
        with patch.object(broker_module.os, "geteuid", return_value=0), \
                patch.object(broker_module, "directory"), patch.dict(os.environ, {"API_KEY": "private"}), \
                patch.object(broker_module.os, "setgroups", side_effect=lambda groups: order.append(("groups", groups))), \
                patch.object(broker_module.os, "setgid", side_effect=lambda gid: order.append(("gid", gid))), \
                patch.object(broker_module.os, "setuid", side_effect=lambda uid: order.append(("uid", uid))), \
                patch("runtime.mount_guard.main", side_effect=guard):
            self.assertEqual(worker_main(["--uid", "20001", "--gid", "20001"]), 0)
        self.assertEqual(order, [("groups", []), ("gid", 20001), ("uid", 20001), "guard"])

    def test_systemd_aggregate_limits_precede_worker_and_have_no_fallback(self):
        runner = object.__new__(SystemdRunner)
        runner.installed_root = "/opt/project-a"
        runner.wrapper = Path("/opt/project-a/bin/broker-worker.py")
        profile = {"uid": 20001, "gid": 20001, "cpu_percent": 100,
                   "memory_bytes": 268435456, "tasks_max": 64}
        process = Mock(); process.stdin = io.BytesIO()
        actions = []
        with patch.object(broker_module.subprocess, "run", side_effect=lambda argv, **kw: actions.append(argv)), \
                patch.object(broker_module.subprocess, "Popen", side_effect=lambda argv, **kw: actions.append(argv) or process):
            runner.start(profile, {}, "project-a-mount-test.service")
        self.assertEqual(actions[0][:2], ["systemctl", "start"])
        self.assertEqual(actions[1][:3], ["systemctl", "set-property", "--runtime"])
        self.assertEqual(actions[2][0], "systemd-run")
        self.assertIn("--slice=project-a-user-20001.slice", actions[2])
        self.assertIn("--property=MemoryMax=268435456", actions[2])
        self.assertIn("--property=TasksMax=64", actions[2])
        self.assertIn("--property=CPUQuota=100%", actions[2])
        with patch.object(broker_module.subprocess, "run", side_effect=RuntimeError("no systemd")), \
                patch.object(broker_module.subprocess, "Popen") as spawn, self.assertRaises(RuntimeError):
            runner.start(profile, {}, "project-a-mount-test.service")
        spawn.assert_not_called()

    def test_request_filter_drops_only_http_credential_and_rejects_claimed_owner(self):
        body = {"port": 22001, "mode": "rw", "mount_token": "m" * 40, "client_token": "c" * 40}
        forwarded = client_request(body)
        self.assertEqual(set(forwarded), {"op", "port", "mode", "token"})
        self.assertNotIn("c" * 40, json.dumps(forwarded))
        with self.assertRaises(ValueError):
            client_request(dict(body, owner="bob"))


if __name__ == "__main__":
    unittest.main()
