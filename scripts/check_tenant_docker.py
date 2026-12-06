"""Real Docker UID acceptance on disposable bind fixtures; no FUSE/SSH claim.

Uses the existing image only. Root fixture helpers see one random temporary
folder. The root/cap-drop-ALL controller receives the Docker socket; command
containers receive neither that socket nor source/configuration/secrets.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import tempfile
import threading
import time
import uuid
from urllib.parse import quote

MARKER = ".tenant-docker-fixture"


def marker(nonce):
    if not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("Expected explicit disposable fixture marker")
    fd = os.open("/fixture/" + MARKER, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or os.read(fd, 256) != nonce.encode():
            raise ValueError("Disposable fixture marker mismatch")
    finally:
        os.close(fd)


def fixture_helper(payload):
    marker(payload["nonce"])
    phase = payload["phase"]
    metadata = None
    if phase == "prepare":
        from runtime.mount_lease import write_owned_lease
        os.chown("/fixture", 0, 0)
        os.chmod("/fixture", 0o700)
        root = Path("/fixture/pool")
        root.mkdir(mode=0o755)
        for name, workspace in payload["workspaces"].items():
            if not re.fullmatch(r"remote-[0-9a-f]{32}", workspace):
                raise ValueError("Invalid fixture workspace ID")
            owner, uid = ("bob", 20002) if name == "bob" else ("alice", 20001)
            folder = root / workspace
            folder.mkdir(mode=0o700)
            (folder / "marker.txt").write_text(owner + "-private\n")
            os.chmod(folder / "marker.txt", 0o600)
            os.chown(folder / "marker.txt", uid, uid)
            os.chown(folder, uid, uid)
            mode = "ro" if name == "read-only" else "rw"
            expiry = time.time() - 1 if name == "expired" else time.time() + 300
            write_owned_lease(root, workspace, owner, uid, uid, mode, expiry)
        (Path("/fixture") / "server-secret.txt").write_text("fixture-server-secret\n")
        os.chmod("/fixture/server-secret.txt", 0o600)
        def attributes(path):
            info = path.stat()
            return {"uid": info.st_uid, "gid": info.st_gid, "mode": oct(stat.S_IMODE(info.st_mode))}
        metadata = {"pool": attributes(root), "control": attributes(root / ".remote-control"),
                    "workspaces": {name: attributes(root / workspace) for name, workspace in payload["workspaces"].items()},
                    "leases": {name: attributes(root / ".remote-control" / (workspace + ".json"))
                               for name, workspace in payload["workspaces"].items()}}
    elif phase == "cleanup":
        # Delete descriptor-relative entries without following tenant symlinks.
        def clear(directory, keep_marker=False):
            for name in os.listdir(directory):
                if keep_marker and name == MARKER:
                    continue
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                    try:
                        clear(child)
                    finally:
                        os.close(child)
                    os.rmdir(name, dir_fd=directory)
                else:
                    os.unlink(name, dir_fd=directory)
        fd = os.open("/fixture", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            clear(fd, keep_marker=True)
            os.fchown(fd, payload["host_uid"], payload["host_gid"])
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)
    else:
        raise ValueError("Unknown fixture helper phase")
    print(json.dumps({"phase": phase, "pass": True, "metadata": metadata}))


def controller(payload):
    marker(payload["nonce"])
    from runtime.common import Fault
    from runtime.docker_engine import Docker
    from runtime.sandbox_manager import SandboxManager
    from runtime.sandbox_watchdog import reap_once

    instance, root = payload["instance"], Path("/fixture/pool")
    checks, owned = [], []

    class CapturingDocker(Docker):
        def create(self, config):
            config["Labels"]["project-a.acceptance"] = instance
            cid = super().create(config)
            owned.append(cid)
            return cid

    engine = CapturingDocker()
    manager = SandboxManager(engine, root, Path(payload["host_fixture"]) / "pool",
                             image=payload["image"], instance=instance, multiuser=True)

    def require(name, condition, detail=None):
        checks.append({"check": name, "pass": bool(condition), "detail": detail})
        if not condition:
            raise AssertionError(name)

    def run(sid, code):
        return manager.exec(sid, uuid.uuid4().hex, "RunCommand",
                            {"command": shlex.join(["python", "-c", code])}, 15)

    def denied(owner, workspace, mode, sid):
        try:
            manager.provision(sid, workspace, mode, owner=owner)
        except Fault:
            return True
        return False

    def containers_for(sid):
        value = manager.session(sid)["active"]
        return value is not None and engine.inspect(value)["Running"]

    foreign = None
    cleanup_error = None
    try:
        caps = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
        require("controller root with no effective capabilities", os.geteuid() == 0 and int(caps["CapEff"].strip(), 16) == 0,
                {"uid": os.geteuid(), "cap_eff_hex": caps["CapEff"].strip()})
        require("controller read-only root filesystem", bool(os.statvfs("/").f_flag & os.ST_RDONLY))
        alice, bob = payload["workspaces"]["alice"], payload["workspaces"]["bob"]
        manager.provision("alice", alice, "rw", owner="alice")
        manager.provision("bob", bob, "rw", owner="bob")
        require("Bob denied Alice opaque workspace ID", denied("bob", alice, "rw", "cross-owner"))
        require("mode escalation denied", denied("alice", payload["workspaces"]["read-only"], "rw", "mode"))
        require("expired lease denied", denied("alice", payload["workspaces"]["expired"], "rw", "expired"))
        for owner, uid, peer in (("alice", 20001, bob), ("bob", 20002, alice)):
            code = """import json,os
from pathlib import Path
marker=Path('/work/marker.txt').read_text().strip()
Path('/work/own.txt').write_text('written-by-'+str(os.getuid()))
assert sorted(p.name for p in Path('/work').iterdir())==['marker.txt','own.txt']
assert not any(k in os.environ for k in ['LLM_API_KEY','INTERNAL_TOKEN','CLIENT_TOKEN'])
assert __import__('shutil').which('docker') is None
assert Path('/work/own.txt').stat().st_uid == os.getuid()
assert Path('/work/own.txt').stat().st_gid == os.getgid()
assert not any(Path(p).exists() for p in ['/var/run/docker.sock','/app/runtime','/fixture/server-secret.txt'])
print(json.dumps({'uid':os.getuid(),'gid':os.getgid(),'marker':marker,'written':Path('/work/own.txt').read_text()}))
"""
            result = run(owner, code)
            actual = json.loads(result["stdout"]) if result["exit_code"] == 0 else result
            require(owner + " kernel UID/GID and own bind read/write", result["exit_code"] == 0 and actual == {
                "uid": uid, "gid": uid, "marker": owner + "-private", "written": "written-by-" + str(uid)}, actual)
            require(owner + " cannot reach peer workspace through parent", run(owner,
                "from pathlib import Path; assert not Path('/work/../" + peer + "/marker.txt').exists()") ["exit_code"] == 0)
        # Extra adversarial bind: prove kernel DAC, independently of normal bind isolation.
        config = manager.config(manager.session("bob"), "bob", "foreign-dac", "RunCommand",
            {"command": "python -c \"from pathlib import Path; Path('/peer/marker.txt').read_text()\""})
        config["HostConfig"]["Mounts"].append({"Type": "bind", "Source": str(Path(payload["host_fixture"]) / "pool" / alice),
                                               "Target": "/peer", "ReadOnly": True})
        cid = engine.create(config)
        engine.start(cid)
        deadline = time.monotonic() + 10
        while engine.inspect(cid)["Running"] and time.monotonic() < deadline:
            time.sleep(0.05)
        state, logs = engine.inspect(cid), engine.logs(cid)
        require("kernel DAC denies Bob explicitly bound Alice0700 folder", not state["Running"] and state["ExitCode"] != 0
                and "PermissionError" in logs["stderr"], {"exit_code": state["ExitCode"], "stderr": logs["stderr"]})
        engine.remove(cid)

        results, errors = {}, []
        def long_command(sid):
            try:
                results[sid] = manager.exec(sid, "cancel", "RunCommand", {"command": "sleep 30"}, 30)
            except Exception as exc:
                errors.append(type(exc).__name__)
        threads = {sid: threading.Thread(target=long_command, args=(sid,)) for sid in ("alice", "bob")}
        for thread in threads.values():
            thread.start()
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and not all(containers_for(sid) for sid in threads):
            time.sleep(0.05)
        require("both owner commands started", all(containers_for(sid) for sid in threads))
        manager.cancel("alice")
        threads["alice"].join(10)
        require("cancel Alice leaves Bob running", not threads["alice"].is_alive() and containers_for("bob")
                and (results.get("alice", {}).get("error") or {}).get("kind") == "cancelled", results.get("alice"))
        manager.cancel("bob")
        threads["bob"].join(10)
        require("both cancelled commands cleaned", not threads["bob"].is_alive() and not errors
                and (results.get("bob", {}).get("error") or {}).get("kind") == "cancelled")

        def sleeper(label_instance, owner="alice", deadline=None):
            config = manager.config(manager.session("alice"), "reaper", uuid.uuid4().hex,
                                    "RunCommand", {"command": "sleep 30"}, deadline=deadline)
            config["Labels"].update({"project-a.instance": label_instance, "project-a.owner": owner})
            cid = engine.create(config)
            engine.start(cid)
            return cid
        expired = sleeper(instance, deadline=time.time() - 1)
        wrong_owner = sleeper(instance, owner="bob", deadline=time.time() + 60)
        foreign = sleeper(instance + "-foreign", deadline=time.time() - 1)
        reaped = reap_once(engine, instance, root, multiuser=True)
        require("watchdog reaps deadline and wrong owner only in its instance",
                {item["container"] for item in reaped} == {expired, wrong_owner}
                and engine.inspect(foreign)["Running"], reaped)
        manager.close()
        require("manager cleanup preserves another instance", engine.inspect(foreign)["Running"])
        engine.remove(foreign)
        foreign = None
    finally:
        try:
            manager.close()
            for cid in owned:
                engine.remove(cid)
        except Exception as exc:
            cleanup_error = type(exc).__name__
    require("controller cleanup succeeded", cleanup_error is None, cleanup_error)
    print(json.dumps({"checks": checks, "scope": "Real Docker kernel UID/DAC and disposable bind fixtures; no SSH/FUSE/broker-install proof"}))


def validate_evidence(path):
    """Independently inspect the report as data; no Docker/model calls here."""
    data = path.read_bytes()
    report = json.loads(data)
    indexed = {item["check"]: item for item in report["checks"]}
    ids = {}
    for owner, uid in (("alice", 20001), ("bob", 20002)):
        ids[owner] = indexed[owner + " kernel UID/GID and own bind read/write"]["detail"]
        assert ids[owner] == {"uid": uid, "gid": uid, "marker": owner + "-private", "written": "written-by-" + str(uid)}
    assert len(indexed) == len(report["checks"]) == 16
    assert all(item["pass"] is True for item in indexed.values())
    assert report["pass"] is True and report["backend"] == "docker" and report["error"] is None
    assert report["live_model_calls"] == report["host_accounts_created"] == report["owned_containers_remaining"] == 0
    assert report["fuse_used"] is False
    assert report["preexisting_containers_preserved"] and report["temporary_fixture_removed"]
    assert report["fixture_restored_to_host_user"] and report["sources_unchanged"]
    setup = report["fixture_setup"]["metadata"]
    assert setup["pool"]["uid"] == setup["control"]["uid"] == 0
    assert all(item["uid"] == 0 and item["mode"] == "0o644" for item in setup["leases"].values())
    assert setup["workspaces"]["alice"] == {"uid": 20001, "gid": 20001, "mode": "0o700"}
    assert setup["workspaces"]["bob"] == {"uid": 20002, "gid": 20002, "mode": "0o700"}
    evidence = {"pass": True, "validation_scope": "Independent data-only inspection of the completed real-Docker report; not a second execution",
                "report_sha256": hashlib.sha256(data).hexdigest(), "checks_validated": 16,
                "observed_identities": ids, "source_sha256": report["source_sha256"],
                "docker_version": report["docker_version"], "image_id": report["image_id"],
                "live_model_calls": 0, "fuse_proven": False}
    target = path.with_suffix(".validation.json")
    target.write_text(json.dumps(evidence, indent=2) + "\n")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="project-a-sandbox:cp1")
    parser.add_argument("--output", type=Path, default=Path("results/multiuser/tenant-docker.json"))
    parser.add_argument("--fixture-helper", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--controller", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.fixture_helper or args.controller:
        payload = json.load(__import__("sys").stdin)
        return fixture_helper(payload) if args.fixture_helper else controller(payload)
    from runtime.docker_engine import Docker
    engine = Docker()
    info = engine.request("GET", "/info")
    inspected = subprocess.run(["docker", "image", "inspect", args.image, "--format", "{{.Id}}"],
                               check=True, text=True, capture_output=True)
    image = inspected.stdout.strip()
    before = {item["Id"]: item["State"] for item in engine.request("GET", "/containers/json?all=true")}
    nonce = uuid.uuid4().hex
    instance = "tenant-check-" + nonce
    source = Path(__file__).resolve()
    runtime = source.parents[1] / "runtime"
    records, failure = None, None
    started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    source_files = [source, *[runtime / name for name in ("__init__.py", "common.py", "contracts.py", "docker_engine.py", "mount_lease.py", "sandbox_manager.py", "sandbox_watchdog.py")]]
    source_sha256 = {str(path.relative_to(source.parents[1])): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_files}
    evidence = {"schema_version": 1, "backend": "docker", "docker_version": info["ServerVersion"],
                "image_id": image, "instance": instance, "live_model_calls": 0,
                "host_accounts_created": 0, "fuse_used": False, "started_at": started_at,
                "source_sha256": source_sha256}
    def own_containers():
        filters = quote(json.dumps({"label": ["project-a.acceptance=" + instance]}))
        return engine.request("GET", "/containers/json?all=true&filters=" + filters)
    with tempfile.TemporaryDirectory(prefix="tenant-docker-") as temporary:
        fixture = Path(temporary)
        (fixture / MARKER).write_text(nonce)
        (fixture / MARKER).chmod(0o644)
        payload = {"nonce": nonce, "instance": instance, "image": image,
                   "host_fixture": str(fixture), "host_uid": os.getuid(), "host_gid": os.getgid(),
                   "workspaces": {name: "remote-" + uuid.uuid4().hex for name in ("alice", "bob", "read-only", "expired")}}
        def container(flag, readonly=False):
            command = ["docker", "run", "--rm", "--pull=never", "-i", "--user", "0:0", "--network=none",
                       "--read-only", "--security-opt", "no-new-privileges:true", "--cap-drop=ALL",
                       "--label", "project-a.acceptance=" + instance,
                       "--mount", "type=bind,src=" + str(runtime) + ",dst=/app/runtime,readonly",
                       "--mount", "type=bind,src=" + str(source) + ",dst=/app/check.py,readonly",
                       "--mount", "type=bind,src=" + str(fixture) + ",dst=/fixture" + (",readonly" if readonly else ""),
                       "--tmpfs", "/tmp:rw,nosuid,nodev,size=16m,mode=1777", "--workdir", "/app",
                       "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONUNBUFFERED=1"]
            if flag == "--controller":
                command += ["--mount", "type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock,readonly",
                            "-e", "LLM_API_KEY=fixture-only-not-a-real-provider-key", "-e", "CLIENT_TOKEN=fixture-only"]
            else:
                command += ["--cap-add=CHOWN", "--cap-add=FOWNER", "--cap-add=DAC_OVERRIDE"]
            command += [image, "python", "/app/check.py", flag]
            result = subprocess.run(command, input=json.dumps(payload), text=True, capture_output=True, timeout=100)
            if result.returncode:
                raise RuntimeError("Fixture container failed: " + result.stderr[-2000:])
            return json.loads(result.stdout)
        try:
            payload["phase"] = "prepare"
            evidence["fixture_setup"] = container("--fixture-helper")
            records = container("--controller", readonly=True)
        except Exception as exc:
            failure = str(exc)
        finally:
            for item in own_containers():
                engine.remove(item["Id"])
            payload["phase"] = "cleanup"
            container("--fixture-helper")
        evidence.update(records or {"checks": []})
        evidence["fixture_restored_to_host_user"] = fixture.stat().st_uid == os.getuid() and sorted(p.name for p in fixture.iterdir()) == [MARKER]
    after = {item["Id"]: item["State"] for item in engine.request("GET", "/containers/json?all=true")}
    evidence.update({"owned_containers_remaining": len(own_containers()),
                     "preexisting_containers_preserved": all(cid in after and (state != "running" or after[cid] == "running") for cid, state in before.items()),
                     "temporary_fixture_removed": not fixture.exists(), "error": failure})
    evidence["sources_unchanged"] = all(hashlib.sha256(path.read_bytes()).hexdigest() == source_sha256[str(path.relative_to(source.parents[1]))] for path in source_files)
    evidence["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    evidence["pass"] = (evidence["sources_unchanged"] and failure is None and bool(evidence["checks"]) and all(item["pass"] for item in evidence["checks"])
                        and evidence["fixture_restored_to_host_user"] and evidence["temporary_fixture_removed"]
                        and evidence["owned_containers_remaining"] == 0 and evidence["preexisting_containers_preserved"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(evidence, indent=2) + "\n")
    validation = validate_evidence(args.output) if evidence["pass"] else None
    print(json.dumps({"pass": evidence["pass"], "checks": len(evidence["checks"]), "output": str(args.output), "validation": str(validation), "error": failure}))
    if not evidence["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
