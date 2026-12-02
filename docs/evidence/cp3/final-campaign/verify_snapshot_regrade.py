"""Reproduce the nine B5.4 data-only regrades from committed snapshots.

No historical workspaces, candidate execution, Docker, LLM or network are used.
All names/UTF-8 byte limits/hashes are checked before grade_data writes a temp file.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ALLOWED_FILES = {"probe.py", "answer.json"}
MAX_BYTES = 65536


def validate_files(files):
    if not isinstance(files, dict) or set(files) != ALLOWED_FILES:
        raise ValueError("Snapshot must contain exactly probe.py and answer.json; unsafe filenames forbidden")
    for name, value in files.items():
        if not isinstance(value, dict):
            raise ValueError("File metadata must be an object")
        if set(value) == {"read_error"}:
            if not isinstance(value["read_error"], str) or not value["read_error"]:
                raise ValueError("Invalid read_error metadata")
            continue
        if set(value) != {"utf8", "bytes", "sha256"} or not isinstance(value["utf8"], str):
            raise ValueError("File must have bounded UTF-8 text, byte length and SHA256")
        data = value["utf8"].encode("utf-8")
        if type(value["bytes"]) is not int or not 0 <= value["bytes"] <= MAX_BYTES or len(data) != value["bytes"]:
            raise ValueError("Snapshot byte length is invalid or exceeds65536")
        if hashlib.sha256(data).hexdigest() != value["sha256"]:
            raise ValueError("Snapshot content hash mismatch: " + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--output", required=True, help="New JSON file; never overwrite an input or previous replay")
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[4]
    sys.path.insert(0, str(repository))
    from baf.cases import cases
    from scripts.cp3_experiment import analyze, load_json
    from scripts.regrade_cp3_observations import (digest, encoded, evaluation_metadata,
                                                 grade_data, identity, validate_events)
    from scripts.summarize_benchmark import load_records
    root = Path(args.evidence).resolve()
    output = Path(args.output)
    if output.exists() or output.is_symlink():
        parser.error("Output must be a new file")
    audit = load_json(root / "corrected/audit.json")
    current = evaluation_metadata(repository)
    for field in ("version", "evaluation_fingerprint", "checker_source_sha256", "fixture_fingerprint"):
        if current[field] != audit[field]:
            raise ValueError("Current evaluation implementation differs from published audit: " + field)
    originals = load_records([root / "original" / (policy + ".jsonl") for policy in ("baseline", "plan-execute", "verify-final")])
    event_rows = load_records([root / "original" / (policy + ".events.jsonl") for policy in ("baseline", "plan-execute", "verify-final")])
    corrected = load_records([root / "corrected/corrected.jsonl"])
    manifests = [load_json(root / "original/manifests" / (policy + ".json")) for policy in ("baseline", "plan-execute", "verify-final")]
    if not analyze(originals, manifests)["cp3_coverage_complete"] or len(originals) != 351:
        raise ValueError("Expected the published complete351 cohort")
    def index(values):
        result = {identity(value): value for value in values}
        if len(result) != len(values):
            raise ValueError("Duplicate evidence identity")
        return result
    old, revised, sidecars = index(originals), index(corrected), index(event_rows)
    if set(old) != set(revised) or set(old) != set(sidecars):
        raise ValueError("Original/corrected/event identity sets differ")
    finals = {key: validate_events(before, sidecars[key]) for key, before in old.items()}
    snapshots = index(load_json(root / "corrected/snapshots.json"))
    affected = {key for key in old if key[1] == "B5.4"}
    if len(affected) != 9 or set(snapshots) != affected:
        raise ValueError("Require all nine B5.4 snapshots uniformly")
    # Validate ALL snapshot names/bytes/hashes before the first temporary write.
    for key, snapshot in snapshots.items():
        validate_files(snapshot["files"])
        if snapshot.get("session_id") != old[key].get("session_id"):
            raise ValueError("Snapshot session differs from original observation")
        expected = revised[key]["posthoc_evaluation"]
        if expected["evaluation_fingerprint"] != current["evaluation_fingerprint"]:
            raise ValueError("Corrected row evaluation differs from published audit")
        if digest(encoded(old[key])) != expected["original_record_sha256"]:
            raise ValueError("Corrected record does not bind the original row")
        if digest(encoded(sidecars[key]["events"])) != snapshot["events_sha256"] or snapshot["events_sha256"] != expected["events_sha256"]:
            raise ValueError("Snapshot/corrected event hashes differ")
        if {name: value.get("sha256") for name, value in snapshot["files"].items()} != expected["artifacts_sha256"]:
            raise ValueError("Snapshot artifact hashes differ from corrected record")
    unsafe_rejected = []
    for name in ("../escape.py", "/tmp/escape.py", "nested/probe.py"):
        try:
            validate_files({"probe.py": {"read_error": "missing"}, "answer.json": {"read_error": "missing"}, name: {"read_error": "missing"}})
        except ValueError:
            unsafe_rejected.append(name)
        else:
            raise AssertionError("Unsafe filename guard failed")
    case = next(case for case in cases() if case["id"] == "B5.4")
    checked, runtime_failure_count = [], 0
    for key in sorted(affected):
        before, after = old[key], revised[key]
        data_verdict = grade_data(case, snapshots[key]["files"], sidecars[key]["events"])
        final = finals[key]
        runtime_failed = (final is None or final["outcome"] != "success" or bool(before.get("error_kind"))
                          or bool(before.get("cleanup_error")) or bool(before.get("events_archive_error"))
                          or bool(before.get("manifest_error")))
        expected_pass = bool(data_verdict["pass"] and not runtime_failed)
        expected_reason = before["reason"] if runtime_failed else data_verdict["reason"]
        meta = after["posthoc_evaluation"]
        if ((after["pass"], after["reason"]) != (expected_pass, expected_reason)
                or meta["data_verdict"] != data_verdict or meta["runtime_failure_preserved"] != runtime_failed):
            raise ValueError("Snapshot replay differs from committed corrected verdict")
        if {key: value for key, value in before.items() if key not in ("pass", "reason")} != {
                key: value for key, value in after.items() if key not in ("pass", "reason", "posthoc_evaluation")}:
            raise ValueError("Runtime evidence was changed by score correction")
        runtime_failure_count += runtime_failed
        checked.append({"pair_label": key[0], "task": key[1], "repeat": key[2], "original_pass": before["pass"],
                        "replayed_pass": expected_pass, "matches_committed_corrected": True,
                        "runtime_failure_preserved": runtime_failed})
    unaffected = [key for key in old if key not in affected]
    if len(unaffected) != 342 or any(old[key] != revised[key] for key in unaffected):
        raise ValueError("A non-B5.4 record changed")
    input_paths = ([root / "corrected" / name for name in ("snapshots.json", "corrected.jsonl", "audit.json")]
                   + [root / "original" / (policy + suffix) for policy in ("baseline", "plan-execute", "verify-final") for suffix in (".jsonl", ".events.jsonl")]
                   + [root / "original/manifests" / (policy + ".json") for policy in ("baseline", "plan-execute", "verify-final")])
    report = {"version": "cp3-committed-snapshot-replay-v1", "passed": True,
              "evaluation_fingerprint": current["evaluation_fingerprint"],
              "checker_source_sha256": current["checker_source_sha256"],
              "snapshot_inputs_validated_before_any_tempwrite": True,
              "allowed_snapshot_filenames": sorted(ALLOWED_FILES), "max_utf8_bytes_per_file": MAX_BYTES,
              "regraded": len(checked), "regraded_matches_corrected": len(checked),
              "unchanged_other_records": len(unaffected), "runtime_failures_preserved": runtime_failure_count,
              "unsafe_filenames_rejected": unsafe_rejected, "checks": checked,
              "historical_workspaces_read": False, "candidate_executions": 0, "model_calls": 0,
              "docker_calls": 0, "network_calls": 0, "input_mutations": 0,
              "input_sha256": {str(path.relative_to(root)): digest(path.read_bytes()) for path in input_paths}}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")
    print(json.dumps({"passed": True, "regraded_matches_corrected": len(checked),
                      "unchanged_other_records": len(unaffected), "model_calls": 0,
                      "docker_calls": 0, "candidate_executions": 0}))


if __name__ == "__main__":
    main()
