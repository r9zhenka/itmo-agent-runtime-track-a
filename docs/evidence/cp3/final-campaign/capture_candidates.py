"""Capture the completed 351-row cohort as data, with explicit final resource proof.

Post-run current bytes are not an attestation of the historical grader source.
Candidate files are never executed, compiled, or imported; output is x-created.
"""
import argparse
import base64
import datetime
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True


def sha(data):
    return hashlib.sha256(data).hexdigest()



def utc_timestamp(value):
    if type(value) in (int, float):
        return datetime.datetime.fromtimestamp(value, datetime.timezone.utc)
    if isinstance(value, str):
        result = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is not None:
            return result
    raise ValueError("Timestamp must be epoch seconds or a timezone-aware ISO string")

def capture(workspace, relative, initial, read_file):
    entry = {"path": relative, "initial_fixture": initial is not None}
    if initial is not None:
        entry["initial_sha256"] = sha(initial.encode())
    try:
        data = read_file(workspace, relative, limit=65536)
    except (OSError, ValueError) as exc:
        entry["read_error"] = {"type": type(exc).__name__, "message": str(exc)}
        return entry
    entry.update({"size_bytes": len(data), "sha256": sha(data),
                  "bytes_base64": base64.b64encode(data).decode("ascii")})
    if initial is not None:
        entry["match_initial"] = data == initial.encode()
    try:
        entry["utf8_text"] = data.decode("utf-8")
    except UnicodeDecodeError:
        entry["utf8_text"] = None
    return entry


def main():
    repo = Path(__file__).resolve().parents[4]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=repo / "results/cp3/campaign-20261202-authorized200")
    parser.add_argument("--frozen-root", type=Path, default=repo.parent / ".cp3-frozen-2d13990")
    parser.add_argument("--resumed-workspace-root", type=Path, default=repo / "results/cp3/campaign-20261201-resumed/workspaces")
    parser.add_argument("--authorized-workspace-root", type=Path, default=repo / "results/cp3/campaign-20261202-authorized200/workspaces")
    parser.add_argument("--resource-snapshot", type=Path, required=True,
                        help="Final read-only proof: all117 verify sessions closed and no active resources")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("candidate-artifacts.jsonl"))
    args = parser.parse_args()
    frozen = args.frozen_root.resolve(strict=True)
    # Only these trusted repository modules are imported, never a candidate path.
    sys.path.insert(0, str(frozen))
    from baf.artifacts import read_file
    from baf.cases import cases
    from scripts.cp3_experiment import validate_manifest, validate_record_manifest, verify_snapshot
    definitions = {case["id"]: case for case in cases()}
    roots = {(frozen / "results/cp3/campaign-20261201-frozen/workspaces").resolve(strict=True),
             args.resumed_workspace_root.resolve(strict=True),
             args.authorized_workspace_root.resolve(strict=True)}
    inputs, rows = {}, []
    for policy, expected in (("baseline", 117), ("plan-execute", 117), ("verify-final", 117)):
        path = args.input_dir / (policy + ".jsonl")
        data = path.read_bytes(); inputs[path] = sha(data)
        manifest_path = args.input_dir / "manifests" / (policy + ".json")
        manifest_data = manifest_path.read_bytes(); inputs[manifest_path] = sha(manifest_data)
        manifest = validate_manifest(json.loads(manifest_data))
        verify_snapshot(manifest, frozen)
        records = [json.loads(line) for line in data.splitlines()]
        if len(records) != expected:
            parser.error("Require the completed 351-row cohort: 117 observations per policy")
        for row in records:
            validate_record_manifest(row, manifest)
            rows.append((row, path, definitions[row["task"]]))
    keys = [(r["pair_label"], r["task"], r["repeat"]) for r, _, _ in rows]
    if len(rows) != 351 or len(set(keys)) != 351:
        parser.error("Expected exactly 351 unique original observations")
    selected = [(r, p, c) for r, p, c in rows if c.get("check") == "python_function" or c.get("code_task")]
    if len(selected) != 54:
        parser.error("Expected 54 code-task observations in the completed cohort")
    resource_bytes = args.resource_snapshot.read_bytes()
    resources = json.loads(resource_bytes)
    if (resources.get("cohort_statuses") != {"closed": 117}
            or resources.get("missing_cohort_sids") != []
            or type(resources.get("all_running_conversations")) is not int
            or resources["all_running_conversations"] != 0
            or resources.get("active_command_containers") != []
            or type(resources.get("remote_mount_helpers")) is not int
            or resources["remote_mount_helpers"] != 0
            or resources.get("mount_guards") != 0
            or resources.get("rclone_mounts") != 0
            or resources.get("remaining_fuse_mounts") != []):
        parser.error("Final 117-session cohort must be closed with zero running conversations/helpers/containers")
    try:
        checked_at = utc_timestamp(resources["checked_at"])
        # The three explicitly recovered cancellations have no collector timestamp.
        # Keep it unknown; compare proof time to the available original timestamps.
        if any(row.get("timestamp") is None and not row.get("recovery", {}).get("added_after_collection_loss")
               for row, _, _ in rows):
            raise ValueError("Missing timestamp outside an explicit collection-loss recovery")
        last_row = max(utc_timestamp(row["timestamp"])
                       for row, _, _ in rows if row.get("timestamp") is not None)
        if checked_at.tzinfo is None or last_row.tzinfo is None or checked_at < last_row:
            raise ValueError("Resource proof predates completion of the input cohort")
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
        parser.error("Invalid final resource-proof timestamp: " + str(exc))
    when = datetime.datetime.now(datetime.timezone.utc).isoformat()
    output = []
    for row, input_path, case in selected:
        source = case.get("source_file", "solution.py")
        paths = sorted(set(case["fixture"]) | {source} |
                       ({"tests/test_duration.py", "main.py", "README.md"} if row["task"] == "C3" else set()))
        workspace = Path(row["workspace"])
        workspace_error = None
        try:
            if (workspace.parent.resolve(strict=True) not in roots or workspace.is_symlink()
                    or not stat.S_ISDIR(os.lstat(workspace).st_mode)
                    or workspace.resolve(strict=True).parent not in roots):
                raise ValueError("Workspace must be a nonsymlink direct child of an approved original root")
        except (OSError, ValueError) as exc:
            workspace_error = {"type": type(exc).__name__, "message": str(exc)}
        artifacts = []
        for relative in paths:
            if workspace_error:
                artifacts.append({"path": relative, "read_error": workspace_error})
            else:
                artifacts.append(capture(workspace.resolve(strict=True), relative, case["fixture"].get(relative), read_file))
        output.append({"snapshot_kind": "post_run_current_data_not_historical_grader_attestation",
                       "captured_at": when, "capture_script_sha256": sha(Path(__file__).read_bytes()),
                       "artifact_reader_sha256": sha((frozen / "baf/artifacts.py").read_bytes()),
                       "resource_snapshot": {"path": str(args.resource_snapshot), "sha256": sha(resource_bytes),
                                             "checked_at": resources["checked_at"]},
                       "original_input": {"path": str(input_path), "sha256": inputs[input_path]},
                       "identity": {key: row.get(key) for key in ("campaign_id", "pair_label", "task", "repeat", "session_id", "run_id", "trace_id")},
                       "original_fingerprints": {key: row[key] for key in ("manifest_fingerprint", "source_fingerprint", "fixture_fingerprint", "checker_fingerprint", "environment_fingerprint")},
                       "workspace": str(workspace), "source_file": source,
                       "original_result": {key: row.get(key) for key in ("pass", "reason", "error_kind", "checker_backend", "checks_run", "checks_passed", "checks_total", "checks", "check_ms")},
                       "artifacts": artifacts})
    for path, expected in inputs.items():
        if sha(path.read_bytes()) != expected:
            parser.error("Input cohort changed during capture; refusing output")
    with args.output.open("x", encoding="utf-8") as destination:
        for row in output:
            destination.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    print(json.dumps({"observations": len(rows), "code_observations": len(output),
                      "artifacts": sum(len(r["artifacts"]) for r in output),
                      "read_errors": sum("read_error" in a for r in output for a in r["artifacts"]),
                      "output_sha256": sha(args.output.read_bytes())}))


if __name__ == "__main__":
    main()
