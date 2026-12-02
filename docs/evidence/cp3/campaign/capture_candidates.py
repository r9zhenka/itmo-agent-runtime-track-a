"""Archive current candidate bytes as data; never execute/import candidate files."""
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
    parser.add_argument("--input-dir", type=Path, default=repo / "results/cp3/campaign-20261201-resumed")
    parser.add_argument("--frozen-root", type=Path, default=repo.parent / ".cp3-frozen-2d13990")
    parser.add_argument("--resumed-workspace-root", type=Path, default=repo / "results/cp3/campaign-20261201-resumed/workspaces")
    parser.add_argument("--resource-snapshot", type=Path, default=repo / "docs/evidence/cp3/collector-interruption/budget-stop-resources.json")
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
             args.resumed_workspace_root.resolve(strict=True)}
    resource_bytes = args.resource_snapshot.read_bytes()
    resources = json.loads(resource_bytes)
    if (resources.get("cohort_statuses") != {"closed": 54} or resources.get("missing_cohort_sids")
            or resources.get("all_running_conversations") != 0 or resources.get("active_command_containers")
            or resources.get("remote_mount_helpers") != 0):
        parser.error("The 54-session stopped cohort must be confirmed closed first")
    inputs, rows = {}, []
    for policy, expected in (("baseline", 117), ("plan-execute", 117), ("verify-final", 54)):
        path = args.input_dir / (policy + ".jsonl")
        data = path.read_bytes(); inputs[path] = sha(data)
        manifest_path = args.input_dir / "manifests" / (policy + ".json")
        manifest_data = manifest_path.read_bytes(); inputs[manifest_path] = sha(manifest_data)
        manifest = validate_manifest(json.loads(manifest_data))
        verify_snapshot(manifest, frozen)
        records = [json.loads(line) for line in data.splitlines()]
        if len(records) != expected:
            parser.error("Capture is pinned to the stopped 288-row cohort")
        for row in records:
            validate_record_manifest(row, manifest)
            rows.append((row, path, definitions[row["task"]]))
    keys = [(r["pair_label"], r["task"], r["repeat"]) for r, _, _ in rows]
    if len(rows) != 288 or len(set(keys)) != 288:
        parser.error("Expected exactly 288 unique original observations")
    selected = [(r, p, c) for r, p, c in rows if c.get("check") == "python_function" or c.get("code_task")]
    if len(selected) != 45:
        parser.error("Expected 45 code-task observations in the stopped cohort")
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
