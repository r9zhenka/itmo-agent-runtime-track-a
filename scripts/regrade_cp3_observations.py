"""Data-only, versioned B5.4 score revision after a complete frozen CP3 campaign.

Never calls a model, Docker, subprocess, imports a candidate, or overwrites raw
observations. Original collector fingerprints remain; score provenance is separate.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import tempfile

from baf.additional_checks import check as check_additional
from baf.artifacts import read_file
from baf.cases import cases
from scripts.cp3_experiment import (analyze, comparison_markdown, component_hash,
                                    fingerprint, load_json, FIXTURE_NAMES)
from scripts.summarize_benchmark import load_records

VERSION = "cp3-probe-tail-status-v1"
CHECKER_FILES = ("baf/additional_checks.py", "baf/observations.py", "baf/artifacts.py",
                 "baf/json_output.py", "baf/additional_cases.py", "scripts/regrade_cp3_observations.py")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def identity(row):
    return row.get("pair_label"), row.get("task"), row.get("repeat")


def evaluation_metadata(root):
    root = Path(root)
    hashes = {name: digest((root / name).read_bytes()) for name in CHECKER_FILES}
    fixtures = {"baf/" + name: digest((root / "baf" / name).read_bytes()) for name in FIXTURE_NAMES}
    return {"version": VERSION, "evaluation_fingerprint": fingerprint({"version": VERSION, "files": hashes}),
            "checker_source_sha256": hashes, "fixture_fingerprint": component_hash(fixtures, "fixture"),
            "scope": "Only B5.4 is re-evaluated as data; original collector manifests and all other scores are retained"}


def validate_events(record, sidecar):
    if (sidecar.get("session_id") != record.get("session_id")
            or sidecar.get("run_id") != record.get("run_id")):
        raise ValueError("Event sidecar has mismatched session/run IDs")
    events = sidecar.get("events")
    if not isinstance(events, list):
        raise ValueError("Events must be an array")
    for seq, event in enumerate(events, 1):
        if (not isinstance(event, dict) or type(event.get("seq")) is not int or event["seq"] != seq
                or event.get("session_id") != record.get("session_id")
                or event.get("run_id") != record.get("run_id")
                or event.get("trace_id") != record.get("trace_id")):
            raise ValueError("Events must be contiguous and match the original session/trace/run")
        if event.get("type") == "model" and ({"provider": event.get("provider"), "model": event.get("model")} != record.get("model")):
            raise ValueError("Event model provenance differs from the original row")
    finals = [event for event in events if event.get("type") == "result"]
    if len(finals) > 1 or (finals and finals[0] is not events[-1]):
        raise ValueError("Events contain duplicated or nonterminal final results")
    if record.get("event_cursor") is not None and record["event_cursor"] != len(events):
        raise ValueError("Event cursor does not cover the original observations")
    if not finals:
        if record["pass"] or not (record.get("error_kind") or record.get("cleanup_error") or record.get("events_archive_error")):
            raise ValueError("Missing terminal result without a recorded runtime failure")
        return None
    final = finals[0]
    if final.get("outcome") not in ("success", "error", "cancelled"):
        raise ValueError("Unexpected terminal outcome")
    if type(final.get("tokens")) is not int or final["tokens"] != record.get("tokens"):
        raise ValueError("Terminal token count differs from raw record")
    if final["outcome"] == "success" and final.get("error"):
        raise ValueError("Successful terminal event contains an error")
    if final["outcome"] != "success" and record["pass"]:
        raise ValueError("Original pass contradicts the terminal failure")
    return final


def workspace_directory(root, record):
    root = Path(root).resolve(strict=True)
    name = record.get("workspace")
    if not isinstance(name, str) or "\\" in name:
        raise ValueError("Missing or invalid original workspace")
    path = Path(name)
    if ".." in path.parts or not re.fullmatch(r"baf-B5-4-[0-9a-f]{10}", path.name):
        raise ValueError("Unexpected B5.4 workspace name")
    candidate = root / path.name
    if len(path.parts) > 1 and path.absolute().parent.resolve() != root:
        raise ValueError("Workspace is outside the supplied original workspace root")
    if candidate.is_symlink() or not candidate.is_dir() or candidate.resolve() != candidate:
        raise ValueError("Workspace must be an existing direct nonsymlink child")
    return candidate


def snapshot(workspace):
    files = {}
    for name in ("probe.py", "answer.json"):
        try:
            data = read_file(workspace, name)
            files[name] = {"utf8": data.decode("utf-8"), "bytes": len(data), "sha256": digest(data)}
        except (OSError, ValueError, UnicodeError) as exc:
            files[name] = {"read_error": type(exc).__name__}
    return files


def grade_data(case, files, events):
    # The temporary snapshot contains only bounded UTF-8 data. B5.4's existing
    # canonical checker inspects bytes/JSON/events; candidate Python is never run.
    with tempfile.TemporaryDirectory(prefix="cp3-probe-audit-") as directory:
        root = Path(directory)
        for name, file in files.items():
            if "utf8" in file:
                (root / name).write_text(file["utf8"], encoding="utf-8")
        verdict = check_additional(case, root, events)
    if any("read_error" in file for file in files.values()):
        return {"pass": False, "reason": "Required artifact is missing, unsafe, oversized or not UTF-8"}
    return verdict


def regrade(records, event_rows, manifests, workspace_root, evaluation):
    original = analyze(records, manifests)
    if (len(manifests) != 3 or not original["cp3_coverage_complete"]
            or original["expected"]["repeats"] != 3 or original["observed_runs"] != 351):
        raise ValueError("Require the complete three-pair 39-task three-repeat live campaign before regrading")
    if any(manifest["fixture_fingerprint"] != evaluation["fixture_fingerprint"] for manifest in manifests):
        raise ValueError("Current fixture contract differs from the frozen campaign")
    if any("posthoc_evaluation" in row for row in records):
        raise ValueError("Input is already regraded; use untouched original raw records")
    indexed = {}
    for sidecar in event_rows:
        key = identity(sidecar)
        if key in indexed:
            raise ValueError("Duplicate event sidecar identity")
        indexed[key] = sidecar
    if set(indexed) != {identity(row) for row in records}:
        raise ValueError("Event sidecars must cover exactly all original attempts")
    finals = {identity(row): validate_events(row, indexed[identity(row)]) for row in records}
    affected = [row for row in records if row["task"] == "B5.4"]
    if len(affected) != 9:
        raise ValueError("Require all nine B5.4 attempts uniformly")
    case = next(case for case in cases() if case["id"] == "B5.4")
    paths = {identity(row): workspace_directory(workspace_root, row) for row in affected}
    revised, snapshots, changes = [], [], []
    for record in records:
        row = copy.deepcopy(record)
        if row["task"] != "B5.4":
            revised.append(row)
            continue
        key = identity(record)
        events = indexed[key]["events"]
        files = snapshot(paths[key])
        verdict = grade_data(case, files, events)
        if snapshot(paths[key]) != files:
            raise ValueError("Candidate artifacts changed during data-only evaluation")
        final = finals[key]
        runtime_failed = (final is None or final["outcome"] != "success" or bool(record.get("error_kind"))
                          or bool(record.get("cleanup_error")) or bool(record.get("events_archive_error"))
                          or bool(record.get("manifest_error")))
        row["pass"] = bool(verdict["pass"] and not runtime_failed)
        row["reason"] = record["reason"] if runtime_failed else verdict["reason"]
        row["posthoc_evaluation"] = {"version": evaluation["version"],
            "evaluation_fingerprint": evaluation["evaluation_fingerprint"],
            "checker_source_sha256": evaluation["checker_source_sha256"],
            "original_pass": record["pass"], "original_reason": record["reason"],
            "original_record_sha256": digest(encoded(record)),
            "events_sha256": digest(encoded(events)),
            "artifacts_sha256": {name: file.get("sha256") for name, file in files.items()},
            "data_verdict": verdict, "runtime_failure_preserved": runtime_failed}
        snapshots.append({"pair_label": key[0], "task": key[1], "repeat": key[2],
                          "session_id": record.get("session_id"), "workspace": paths[key].name,
                          "files": files, "events_sha256": digest(encoded(events))})
        if (row["pass"], row["reason"]) != (record["pass"], record["reason"]):
            changes.append({"pair_label": key[0], "task": key[1], "repeat": key[2],
                            "original_pass": record["pass"], "original_reason": record["reason"],
                            "revised_pass": row["pass"], "revised_reason": row["reason"]})
        revised.append(row)
    corrected = analyze(revised, manifests)
    corrected["comparability"].update(score_revision=VERSION,
        evaluation_fingerprint=evaluation["evaluation_fingerprint"],
        score_scope="Original frozen collector metadata retained; B5.4 scores revised separately after collection")
    corrected["posthoc_evaluation"] = {**evaluation, "affected_task": "B5.4", "regraded": 9,
        "unchanged_tasks": len(records) - 9, "original_metrics_file": "original-matrix.json"}
    corrected["original_metrics"] = {"observed_runs": original["observed_runs"],
        "reported_tokens_total": original["reported_tokens_total"],
        "pairs": [{"pair_label": pair["pair_label"], "passed": pair["passed"], "failed": pair["failed"],
                   "baf": pair["baf"]} for pair in original["pairs"]]}
    audit = {**evaluation, "records": len(records), "regraded": 9, "unchanged_records": len(records) - 9,
        "model_calls": 0, "docker_calls": 0, "changed_verdicts": changes,
        "original_passed": sum(row["pass"] for row in records),
        "revised_passed": sum(row["pass"] for row in revised),
        "collector_manifest_metadata": "Retained unchanged; evaluation fingerprint is a separate score revision",
        "artifact_scope": "Current bounded data snapshots; this audit cannot attest historic workspace contents against external changes"}
    return revised, audit, snapshots, original, corrected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", nargs="+", required=True)
    parser.add_argument("--events", nargs="+", required=True)
    parser.add_argument("--manifest", nargs="+", required=True)
    parser.add_argument("--workspace-root", required=True)
    parser.add_argument("--output-dir", required=True, help="New directory; never an original input file")
    args = parser.parse_args()
    try:
        inputs = [Path(name) for name in args.input + args.events + args.manifest]
        if len({path.resolve() for path in inputs}) != len(inputs):
            raise ValueError("Input raw/event/manifest paths must be distinct")
        output = Path(args.output_dir)
        if output.exists() or output.is_symlink():
            raise ValueError("Output directory must not exist; originals cannot be overwritten")
        workspaces = Path(args.workspace_root).resolve(strict=True)
        if output.resolve().is_relative_to(workspaces):
            raise ValueError("Output must be outside original candidate workspaces")
        original_bytes = {str(path.resolve()): path.read_bytes() for path in inputs}
        root = Path(__file__).resolve().parents[1]
        evaluation = evaluation_metadata(root)
        results = regrade(load_records(args.input), load_records(args.events),
                          [load_json(name) for name in args.manifest], workspaces, evaluation)
        revised, audit, snapshots, original, corrected = results
        if evaluation_metadata(root) != evaluation:
            raise ValueError("Evaluation source changed during regrading")
        if any(Path(name).read_bytes() != data for name, data in original_bytes.items()):
            raise ValueError("Original inputs changed during regrading")
        revised_data = b"".join(encoded(row) for row in revised)
        audit.update(original_inputs_sha256={name: digest(data) for name, data in original_bytes.items()},
                     revised_records_sha256=digest(revised_data),
                     note="Original raw/event/manifest files were read only; hashes above cover their exact bytes")
        note = ("# Post-hoc score revision\n\nB5.4 only, evaluated uniformly across all nine attempts. "
                "Collector manifests remain original; scores use separate evaluation fingerprint `"
                + evaluation["evaluation_fingerprint"] + "`. Original matrix: original-matrix.json.\n\n")
        outputs = {"corrected.jsonl": revised_data, "audit.json": encoded(audit),
                   "snapshots.json": encoded(snapshots), "original-matrix.json": encoded(original),
                   "original-matrix.md": comparison_markdown(original).encode(),
                   "corrected-matrix.json": encoded(corrected),
                   "corrected-matrix.md": (note + comparison_markdown(corrected)).encode()}
        output.mkdir(parents=True, exist_ok=False)
        for name, data in outputs.items():
            with (output / name).open("xb") as file:
                file.write(data)
        print(f"Data-only regraded 9/351; passes {audit['original_passed']} -> {audit['revised_passed']}; model calls 0; {output}")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
