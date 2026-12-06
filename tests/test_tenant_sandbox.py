"""Offline ownership-contract tests; no host accounts or Docker required."""
import json
import os
from pathlib import Path
import stat
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from runtime.common import Fault
from runtime.mount_lease import (CONTROL, check_lease, multiuser_mode,
                                 read_owned_lease, write_lease, write_owned_lease)
from runtime.sandbox_manager import SandboxManager
from runtime.sandbox_watchdog import reap_once


class RecordingEngine:
    def __init__(self):
        self.created, self.containers, self.removed = [], {}, []
        self.on_inspect = None

    def create(self, config):
        cid = str(len(self.created))
        self.created.append(config)
        self.containers[cid] = config
        return cid

    def start(self, cid):
        pass

    def inspect(self, cid):
        if self.on_inspect:
            self.on_inspect()
        return {"Running": False, "ExitCode": 0, "OOMKilled": False}

    def logs(self, cid):
        return {"stdout": "done", "stderr": "", "truncated": False}

    def remove(self, cid):
        self.removed.append(cid)
        self.containers.pop(cid, None)

    def cleanup(self, instance):
        self.containers.clear()


class TenantLeaseFixture:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.trusted_uid = os.getuid()  # Explicit fixture anchor; production uses root.
        self.workspace = "remote-" + "a" * 32
        (self.root / self.workspace).mkdir()
        self.write()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, owner="alice", uid=20001, gid=21001, mode="rw", expires=None):
        write_owned_lease(self.root, self.workspace, owner, uid, gid, mode,
                          time.time() + 60 if expires is None else expires,
                          trusted_uid=self.trusted_uid)

    @property
    def lease(self):
        return self.root / CONTROL / (self.workspace + ".json")

    def read(self, owner="alice", mode="rw", root=None):
        return read_owned_lease(root or self.root, self.workspace, mode, owner,
                                trusted_uid=self.trusted_uid)


class TenantLeaseTests(TenantLeaseFixture, unittest.TestCase):
    def test_alice_lease_and_atomic_renewal(self):
        first = self.read()
        self.assertEqual((first["owner"], first["uid"], first["gid"]), ("alice", 20001, 21001))
        self.assertEqual(stat.S_IMODE(self.lease.stat().st_mode), 0o644)
        self.write(expires=time.time() + 120)
        self.assertGreater(self.read()["expires"], first["expires"])
        self.assertEqual(list((self.root / CONTROL).iterdir()), [self.lease])

    def test_bob_and_missing_owner_denied_without_leaking_lease(self):
        for owner in ("bob", None, "", 42):
            with self.subTest(owner=owner), self.assertRaises(Fault) as caught:
                self.read(owner)
            message = str(caught.exception)
            for secret in (str(self.root), "alice", "20001", "21001"):
                self.assertNotIn(secret, message)

    def test_expired_revoked_and_mode_mismatch_denied(self):
        with self.assertRaises(Fault):
            self.read(mode="ro")
        for expires in (time.time() - 1, 0):
            self.write(expires=expires)
            with self.subTest(expires=expires), self.assertRaises(Fault):
                self.read()

    def test_remote_id_required_even_for_local_ro(self):
        for workspace in ("demo", "/tmp/demo", self.workspace + "/child", CONTROL):
            with self.subTest(workspace=workspace), self.assertRaises(Fault):
                read_owned_lease(self.root, workspace, "ro", "alice", self.trusted_uid)

    def test_forged_schema_and_root_uid_denied(self):
        original = json.loads(self.lease.read_text())
        variants = [{**original, "v": True}, {**original, "uid": 0},
                    {**original, "uid": True}, {**original, "gid": "21001"},
                    {**original, "workspace": "remote-" + "b" * 32},
                    {**original, "expires": float("inf")},
                    {**original, "expires": True}, {**original, "extra": "ignored?"},
                    {key: value for key, value in original.items() if key != "owner"}]
        for value in variants:
            self.lease.write_text(json.dumps(value))
            with self.subTest(value=value), self.assertRaises(Fault):
                self.read()
        self.lease.write_text('{"v":1,"v":1}')
        with self.assertRaises(Fault):
            self.read()
        self.lease.write_text("x" * 4097)
        with self.assertRaises(Fault):
            self.read()

    def test_writable_root_control_and_lease_denied(self):
        for target, bad in ((self.root, 0o777), (self.root / CONTROL, 0o775),
                            (self.lease, 0o666), (self.lease, 0o600)):
            initial = stat.S_IMODE(target.stat().st_mode)
            target.chmod(bad)
            try:
                with self.subTest(target=target, mode=bad), self.assertRaises(Fault):
                    self.read()
            finally:
                target.chmod(initial)

    def test_wrong_trust_anchor_and_forged_file_ownership_denied(self):
        with self.assertRaises(Fault):
            read_owned_lease(self.root, self.workspace, "rw", "alice", self.trusted_uid + 1)
        original = os.fstat
        def wrong_file_uid(fd):
            info = original(fd)
            if stat.S_ISREG(info.st_mode):
                return SimpleNamespace(st_uid=self.trusted_uid + 1, st_mode=info.st_mode,
                                       st_nlink=info.st_nlink)
            return info
        with patch("runtime.mount_lease.os.fstat", side_effect=wrong_file_uid), self.assertRaises(Fault):
            self.read()

    def test_symlink_lease_control_root_and_hardlink_denied(self):
        real = self.lease.with_suffix(".saved")
        self.lease.rename(real)
        self.lease.symlink_to(real)
        with self.assertRaises(Fault):
            self.read()
        with self.assertRaises(ValueError):
            self.write()
        self.lease.unlink()
        os.link(real, self.lease)
        with self.assertRaises(Fault):
            self.read()
        self.lease.unlink()
        real.rename(self.lease)
        control = self.root / CONTROL
        saved = control.with_name("control-saved")
        control.rename(saved)
        control.symlink_to(saved, target_is_directory=True)
        with self.assertRaises(Fault):
            self.read()
        control.unlink()
        saved.rename(control)
        link = self.root / "root-link"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(Fault):
            self.read(root=link)
        subroot = self.root / "nested-root"
        subroot.mkdir()
        write_owned_lease(subroot, self.workspace, "alice", 20001, 21001, "rw",
                          time.time() + 60, trusted_uid=self.trusted_uid)
        with self.assertRaises(Fault):
            self.read(root=link / "nested-root")

    def test_strict_rejects_legacy_lease_and_legacy_mode_still_works(self):
        write_lease(self.root, self.workspace, "rw", time.time() + 60)
        self.assertIsNone(check_lease(self.root, self.workspace, "rw"))
        with self.assertRaises(Fault):
            check_lease(self.root, self.workspace, "rw", owner="alice", strict=True,
                        trusted_uid=self.trusted_uid)
        self.assertIsNone(check_lease(self.root, "demo", "ro"))

    def test_reader_failure_does_not_leak_descriptors(self):
        descriptors = Path("/proc/self/fd")
        if not descriptors.exists():
            self.skipTest("Linux descriptor inventory unavailable")
        before = len(list(descriptors.iterdir()))
        for _ in range(30):
            with self.assertRaises(Fault):
                self.read("bob")
        self.assertEqual(len(list(descriptors.iterdir())), before)

    def test_multiuser_environment_is_exact_zero_or_one(self):
        for raw, expected in (("0", False), ("1", True)):
            with patch.dict(os.environ, {"MULTIUSER_MODE": raw}):
                self.assertIs(multiuser_mode(), expected)
        for raw in ("true", "yes", "", "01", " 1"):
            with patch.dict(os.environ, {"MULTIUSER_MODE": raw}), self.assertRaises(ValueError):
                multiuser_mode()


class TenantSandboxTests(TenantLeaseFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.engine = RecordingEngine()
        self.manager = SandboxManager(self.engine, self.root, self.root, uid=1000, gid=1000,
                                      multiuser=True, trusted_uid=self.trusted_uid)

    def tearDown(self):
        self.manager.close()
        super().tearDown()

    def provision(self, owner="alice", sid="alice-session"):
        return self.manager.provision(sid, self.workspace, "rw", owner=owner)

    def test_docker_user_is_lease_mapping_not_global_uid_or_payload(self):
        self.provision()
        result = self.manager.exec("alice-session", "one", "RunCommand", {"command": "true"}, 1)
        self.assertIsNone(result["error"])
        config = self.engine.created[0]
        self.assertEqual(config["User"], "20001:21001")
        self.assertEqual(config["Labels"]["project-a.owner"], "alice")
        self.assertEqual(config["HostConfig"]["NetworkMode"], "none")
        self.assertEqual(config["HostConfig"]["Mounts"][0]["Source"], str(self.root / self.workspace))
        self.assertEqual(self.engine.containers, {})
        self.assertEqual(self.manager.session("alice-session")["owner"], "alice")
        with self.assertRaises(TypeError):
            self.manager.provision("forged", self.workspace, "rw", owner="alice", uid=0)

    def test_two_owners_have_distinct_docker_users_and_mounts(self):
        self.provision()
        bob = "remote-" + "b" * 32
        (self.root / bob).mkdir()
        write_owned_lease(self.root, bob, "bob", 20002, 21002, "rw", time.time() + 60,
                          trusted_uid=self.trusted_uid)
        self.manager.provision("bob-session", bob, "rw", owner="bob")
        for sid in ("alice-session", "bob-session"):
            self.assertIsNone(self.manager.exec(sid, "one", "RunCommand", {"command": "true"}, 1)["error"])
        self.assertEqual([config["User"] for config in self.engine.created], ["20001:21001", "20002:21002"])
        self.assertEqual([config["Labels"]["project-a.owner"] for config in self.engine.created], ["alice", "bob"])
        self.assertEqual([config["HostConfig"]["Mounts"][0]["Source"] for config in self.engine.created],
                         [str(self.root / self.workspace), str(self.root / bob)])
        self.assertEqual(self.engine.containers, {})

    def test_bob_cannot_provision_alice_and_local_ro_is_forbidden(self):
        with self.assertRaises(Fault):
            self.provision("bob", "bob-session")
        (self.root / "local").mkdir()
        with self.assertRaises(Fault):
            self.manager.provision("local", "local", "ro", owner="alice")
        self.assertEqual(self.manager.sessions, {})
        self.assertEqual(self.engine.created, [])

    def test_owner_and_uid_reassignment_are_checked_per_command(self):
        self.provision()
        for owner, uid in (("bob", 20001), ("alice", 20002)):
            self.write(owner=owner, uid=uid)
            result = self.manager.exec("alice-session", owner, "RunCommand", {"command": "true"}, 1)
            self.assertEqual(result["error"]["kind"], "transport")
        self.assertEqual(self.engine.created, [])

    def test_revocation_during_command_removes_container(self):
        self.provision()
        self.engine.on_inspect = lambda: self.write(expires=0)
        result = self.manager.exec("alice-session", "revoke", "RunCommand", {"command": "true"}, 1)
        self.assertEqual(result["error"]["kind"], "transport")
        self.assertEqual(len(self.engine.removed), 1)
        self.assertEqual(self.engine.containers, {})

    def test_owner_label_does_not_expose_tokens_or_other_owner(self):
        self.provision()
        with patch.dict(os.environ, {"LLM_API_KEY": "secret-provider-key", "CLIENT_TOKEN": "secret-client-token"}):
            config = self.manager.config(self.manager.session("alice-session"), "alice-session", "op", "RunCommand", {"command": "true"})
        text = json.dumps(config)
        self.assertNotIn("secret-provider-key", text)
        self.assertNotIn("secret-client-token", text)
        self.assertNotIn("bob", text)
        self.assertEqual(config["User"], "20001:21001")

    def test_watchdog_removes_wrong_or_missing_owner_and_local_labels(self):
        self.provision()
        base = self.manager.config(self.manager.session("alice-session"), "alice-session", "one", "RunCommand", {"command": "true"})["Labels"]
        items = [{"Id": "alice", "Labels": base},
                 {"Id": "bob", "Labels": {**base, "project-a.owner": "bob"}},
                 {"Id": "missing", "Labels": {k: v for k, v in base.items() if k != "project-a.owner"}},
                 {"Id": "local", "Labels": {**base, "project-a.workspace": "local"}},
                 {"Id": "other-instance", "Labels": {**base, "project-a.instance": "elsewhere"}}]
        class ReaperEngine:
            removed = []
            def request(self, method, path):
                return items
            def remove(self, cid):
                self.removed.append(cid)
        engine = ReaperEngine()
        result = reap_once(engine, "checkpoint1", self.root, multiuser=True, trusted_uid=self.trusted_uid)
        self.assertEqual({x["container"] for x in result}, {"bob", "missing", "local"})
        self.assertNotIn("alice", engine.removed)
        self.assertNotIn("other-instance", engine.removed)


if __name__ == "__main__":
    unittest.main()
