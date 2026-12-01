"""Prove SQLite archive persistence only in a verified disposable replay stack."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from client.api import Client, settings
from runtime.common import Fault
from runtime.docker_engine import Docker
from scripts.check_watchdog_crash import owned_services, service_command
from scripts.measure_common import environment, save_report

QUESTION = "Checkpoint 3 history persistence acceptance question."
BOB_QUESTION = "Checkpoint 3 separate-owner history acceptance question."


def history_volume(engine, container, project):
    info = engine.request("GET", "/containers/" + container + "/json")
    mounts = [item for item in info.get("Mounts", []) if item.get("Destination") == "/data"]
    if len(mounts) != 1 or mounts[0].get("Type") != "volume" or not mounts[0].get("RW"):
        raise ValueError("Harness must use a persistent writable named history volume")
    name = mounts[0].get("Name")
    if name != project + "_history":
        raise ValueError("Refusing a history volume outside this disposable project")
    volume = engine.request("GET", "/volumes/" + name)
    labels = volume.get("Labels") or {}
    if labels.get("com.docker.compose.project") != project or labels.get("com.docker.compose.volume") != "history":
        raise ValueError("History volume ownership does not match disposable stack")
    return name


def secondary_token(config):
    extra = json.loads(config.get("CLIENT_IDENTITIES_JSON") or "{}")
    if not isinstance(extra, dict):
        raise ValueError("Acceptance requires a configured secondary test identity")
    for name, token in extra.items():
        if (name != "default" and isinstance(name, str) and isinstance(token, str)
                and token and token != config["CLIENT_TOKEN"]):
            return token
    raise ValueError("Acceptance requires a distinct secondary test identity")


def denied(operation, description):
    try:
        operation()
    except Fault as exc:
        if exc.status == 403:
            return
        raise AssertionError(description + " returned an unexpected error category") from None
    raise AssertionError(description + " was unexpectedly allowed")


def create_conversation(client, root, text):
    folder = Path(tempfile.mkdtemp(prefix="history-", dir=root))
    folder.chmod(0o755)
    sid = client.create(folder.name)
    try:
        run = client.send(sid, text)
        events = list(client.watch(sid, run, timeout=30))
        results = [event for event in events if event.get("type") == "result" and event.get("run_id") == run]
        providers = [event.get("provider") for event in events if event.get("type") == "model"]
        if (len(results) != 1 or results[0].get("outcome") != "success"
                or providers != ["synthetic-replay"] or not results[0].get("text")):
            raise AssertionError("Expected exactly one successful synthetic-only conversation result")
        expected = [("user", text), ("assistant", results[0]["text"])]
    finally:
        client.release(sid)
    return sid, expected


def verify_archive(client, sid, expected):
    # Exercise both keyset cursors against actual HTTP/SQLite, not only one page.
    cursor, messages = 0, []
    for _ in range(3):
        page = client.history_get(sid, after=cursor, limit=1)
        messages.extend(page["messages"])
        cursor = page["next_after"]
        if cursor is None:
            break
    if cursor is not None or [(row["role"], row["text"]) for row in messages] != expected:
        raise AssertionError("Saved messages were missing, duplicated or reordered")
    if [row["seq"] for row in messages] != [1, 2] or page["conversation"]["status"] != "closed":
        raise AssertionError("Archive sequence or released conversation status changed")
    if any(row["status"] != "success" for row in messages):
        raise AssertionError("Completed message statuses were not preserved")
    # A closed conversation remains listed independently of active session caches.
    before = None
    for _ in range(1000):
        page = client.history_list(before=before, limit=1)
        if any(row["session_id"] == sid for row in page["conversations"]):
            return
        before = page["next_before"]
        if before is None:
            break
    raise AssertionError("Owner's saved conversation is missing from paginated list")


def check_history(alice, bob, root, restart):
    sid_a, expected_a = create_conversation(alice, root, QUESTION)
    sid_b, expected_b = create_conversation(bob, root, BOB_QUESTION)
    checks = []
    for phase in ("before_restart", "after_restart"):
        if phase == "after_restart":
            restart()
        verify_archive(alice, sid_a, expected_a)
        verify_archive(bob, sid_b, expected_b)
        denied(lambda: bob.history_get(sid_a), "Other identity reading Alice's archive")
        denied(lambda: alice.history_get(sid_b), "Other identity reading Bob's archive")
        # Even owner injection is rejected by the public schema, before dispatch.
        try:
            bob.rpc("history_get", session_id=sid_a, owner="default")
        except Fault as exc:
            if exc.status != 400:
                raise AssertionError("Public owner injection returned an unexpected error") from None
        else:
            raise AssertionError("Public caller could supply an archive owner")
        checks.append({"phase": phase, "messages_preserved": True,
                       "pagination": True, "owner_isolation": True, "owner_injection_rejected": True})
    for client, sid in ((alice, sid_a), (bob, sid_b)):
        denied(lambda: client.send(sid, "Do not resume this archived session."),
               "Reusing an archived session after gateway restart")
    checks.append({"phase": "archived_execution", "old_sessions_rejected": True})
    return checks


def restart_controllers(engine, checkout, project, services, volume):
    # Recheck exact container ownership immediately before the scoped restart.
    ids = (services["harness"], services["gateway"])
    started = {}
    for name in ("harness", "gateway"):
        info = engine.request("GET", "/containers/" + services[name] + "/json")
        labels = info.get("Config", {}).get("Labels", {})
        if (labels.get("com.docker.compose.project") != project
                or labels.get("com.docker.compose.service") != name
                or Path(labels.get("com.docker.compose.project.working_dir", "")).resolve() != checkout):
            raise ValueError("Controller ownership changed before history restart")
        started[name] = info["State"]["StartedAt"]
    command = ["docker", "compose", "--project-name", project,
               "--file", str(checkout / "docker-compose.yml"), "restart", "harness", "gateway"]
    subprocess.run(command, cwd=checkout, check=True, capture_output=True, text=True, timeout=90)
    end = time.monotonic() + 40
    while time.monotonic() < end:
        states = [engine.inspect(cid) for cid in ids]
        if all(state.get("Running") and state.get("Health", {}).get("Status") == "healthy" for state in states):
            if any(engine.inspect(services[name])["StartedAt"] == started[name] for name in started):
                raise AssertionError("A history controller did not actually restart")
            if history_volume(engine, services["harness"], project) != volume:
                raise AssertionError("History volume changed during restart")
            return
        time.sleep(0.1)
    raise AssertionError("History controllers did not recover healthy status")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--output", default="results/history-acceptance.json")
    args = parser.parse_args()
    checkout = Path.cwd().resolve()
    keys = ("INSTANCE_ID", "WORKSPACE_ROOT", "LLM_MODE", "GATEWAY_PORT", "CLIENT_TOKEN", "CLIENT_IDENTITIES_JSON")
    config = {**settings(), **{key: os.environ[key] for key in keys if key in os.environ}}
    engine = Docker()
    report = {"passed": False, "environment": environment(), "checks": [],
              "backend": "real isolated Compose + SQLite history volume", "live_model_calls": 0}
    try:
        services, root = owned_services(engine, checkout, args.project, config)
        mode = subprocess.check_output(service_command(checkout, args.project, "llm-proxy",
            "import json,urllib.request; print(json.load(urllib.request.urlopen('http://127.0.0.1:8000/health'))['mode'])"),
            text=True, timeout=10).strip()
        if mode != "replay":
            raise ValueError("History acceptance requires actual replay proxy, never a live model")
        volume = history_volume(engine, services["harness"], args.project)
        url = "http://127.0.0.1:" + config["GATEWAY_PORT"]
        alice, bob = Client(url, config["CLIENT_TOKEN"]), Client(url, secondary_token(config))
        report["checks"] = check_history(alice, bob, root, lambda: restart_controllers(
            engine, checkout, args.project, services, volume))
        report.update(passed=True, history_volume=volume, synthetic_model_requests=2)
        print("PASS: owner-scoped SQLite history survived actual harness/gateway restarts", flush=True)
    except Exception as exc:
        report["error"] = type(exc).__name__ + ": " + str(exc)
        raise
    finally:
        save_report(args.output, report)


if __name__ == "__main__":
    main()
