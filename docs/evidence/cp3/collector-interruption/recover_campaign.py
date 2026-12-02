"""Prepare a derived continuation after the documented collector SIGTERM.

Data only: no SSH, Docker, LLM, candidate execution or original/source mutation.
Without --apply, validate everything and print a preview; create no files.
"""
import argparse
import copy
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

POLICIES = ("baseline", "plan-execute", "verify-final")
EXPECTED_SLOTS = {("B3.2", 3), ("B3.3", 1), ("B3.3", 2)}
RESERVE = 4_000_000


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load(path):
    return json.loads(Path(path).read_bytes())


def read_rows(path):
    raw = Path(path).read_bytes()
    if raw and not raw.endswith(b"\n"):
        raise ValueError("Partial last JSONL line requires separate reconciliation: " + str(path))
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen-root", required=True)
    parser.add_argument("--original", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--evidence", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    frozen, original = Path(args.frozen_root).resolve(), Path(args.original).resolve()
    output, evidence = Path(args.output).absolute(), Path(args.evidence).resolve()
    if output.exists() or output.is_symlink() or output.resolve().is_relative_to(original):
        parser.error("Derived output must be new and outside the untouched original")
    sys.path.insert(0, str(frozen))
    from baf.cases import cases, prompt
    from scripts.benchmark import budget_charge
    from scripts.cp3_experiment import attach_record, analyze, validate_record_manifest, verify_snapshot
    from scripts.summarize_benchmark import validate_records
    manifests = [load(original / "manifests" / (policy + ".json")) for policy in POLICIES]
    for manifest in manifests:
        verify_snapshot(manifest, frozen)
    rows = {policy: read_rows(original / (policy + ".jsonl")) for policy in POLICIES}
    if [len(rows[policy]) for policy in POLICIES] != [117, 117, 23]:
        raise ValueError("Original recorded cohort no longer matches the approved 117/117/23 recovery point")
    manifest = manifests[-1]
    completed = {(row["task"], row["repeat"]) for row in rows["verify-final"]}
    scheduled = [(task, repeat) for task in manifest["tasks"] for repeat in (1, 2, 3)
                 if (task, repeat) not in completed]
    if set(scheduled[:3]) != EXPECTED_SLOTS:
        raise ValueError("The next three scheduled slots differ from the approved interrupted cohort")
    all_old = [row for policy in POLICIES for row in rows[policy]]
    old_ids = {row.get("session_id") for row in all_old}
    old_workspaces = {Path(row["workspace"]).resolve() for row in all_old if row.get("workspace")}
    workspace_root = (original / "workspaces").resolve(strict=True)
    candidates = {task: sorted(path.resolve() for path in workspace_root.glob("baf-" + task.replace(".", "-") + "-*")
                               if path.is_dir() and not path.is_symlink() and path.resolve() not in old_workspaces)
                  for task in ("B3.2", "B3.3")}
    if len(candidates["B3.2"]) != 1 or len(candidates["B3.3"]) != 2:
        raise ValueError("Unrecorded workspace counts differ from the three paid attempts")
    metadata = load(evidence / "server-history-metadata.json")
    if len(metadata) != 3 or len({item["session_id"] for item in metadata}) != 3:
        raise ValueError("Require exactly three distinct recovered server sessions")
    resource = load(evidence / "resource-check.json")
    resources = resource.get("workspaces", [])
    if (resource.get("remote_mount_helpers") != 0
            or {value.get("workspace") for value in resources} != {item["workspace"] for item in metadata}
            or any(value.get("remaining_container_ids") != [] or value.get("mount_present") is not False for value in resources)):
        raise ValueError("Resource reconciliation does not confirm all three sessions are clean")
    metadata.sort(key=lambda item: (item["created_at"], item["session_id"]))
    recovered, sidecars, evidence_files = [], [], []
    repeat_counter = {"B3.2": 3, "B3.3": 1}
    known_tokens = sum(row.get("tokens", 0) for row in rows["verify-final"])
    charged = max(sum(budget_charge(row, RESERVE) for row in rows["verify-final"]),
                  max(row.get("campaign_budget_charged", 0) for row in rows["verify-final"]))
    for item in metadata:
        sid = item["session_id"]
        if sid in old_ids or item.get("status") != "closed":
            raise ValueError("Recovered session duplicates an original or is not closed")
        path = evidence / (sid + ".full-events.json")
        captured = load(path)
        events = captured.get("events")
        if captured.get("capture_error") or not events or captured.get("session_id") != sid:
            raise ValueError("Missing or failed full SSE capture")
        users = [message for message in item["messages"] if message["role"] == "user"]
        if len(users) != 1 or users[0]["run_id"] != captured["run_id"] or users[0]["task_id"] != captured["task"]:
            raise ValueError("History and SSE task/run binding mismatch")
        task = captured["task"]
        case = next(case for case in cases() if case["id"] == task)
        if sha(prompt(case).encode()) != users[0]["text_sha256"]:
            raise ValueError("Recovered task prompt differs from the frozen fixture")
        repeat = repeat_counter[task]
        repeat_counter[task] += 1
        if (task, repeat) not in EXPECTED_SLOTS:
            raise ValueError("Unexpected recovered task/repetition")
        for seq, event in enumerate(events, 1):
            if event.get("seq") != seq or event.get("session_id") != sid or event.get("run_id") != captured["run_id"] or event.get("trace_id") != captured["run_id"]:
                raise ValueError("Noncontiguous/mismatched recovered events")
        finals = [event for event in events if event["type"] == "result"]
        models = [event for event in events if event["type"] == "model"]
        if len(finals) != 1 or finals[0] is not events[-1] or finals[0].get("outcome") != "cancelled" or not models:
            raise ValueError("Expected one real terminal cancellation and actual live model observations")
        if any(event.get("provider") != "live" or event.get("model") != manifest["model"]["id"] or event.get("harness_policy") != "verify-final" for event in models):
            raise ValueError("Unexpected observed provider/model/policy")
        final = finals[0]
        if type(final.get("tokens")) is not int or final["tokens"] != sum(event.get("tokens", 0) for event in models):
            raise ValueError("Recovered terminal usage differs from model-event usage")
        known_tokens += final["tokens"]
        charged += max(final["tokens"], RESERVE)
        recovery = {"kind": "collector_sigterm", "added_after_collection_loss": True,
                    "outcome_scope": "Controller interruption, not evidence of model incapability",
                    "server_session_created_at": item["created_at"], "server_workspace": item["workspace"],
                    "server_duration_ms": final.get("duration_ms"),
                    "sse_source": "recovery/" + path.name, "sse_source_sha256": sha(path.read_bytes()),
                    "repeat_label_recovered": task == "B3.3",
                    "historical_repeat_session_binding_known": task == "B3.2",
                    "repeat_label_rule": "B3.2 sole remaining slot; B3.3 new bookkeeping labels by server(created_at,session_id), not asserted historical mapping",
                    "candidate_workspace_paths": [str(value) for value in candidates[task]],
                    "workspace_session_binding_known": task == "B3.2",
                    "missing_metrics": ["duration_ms", "generation_ms"],
                    "usage_note": "Known successful model responses only; last in-flight response unobserved, so reserve at least four million"}
        row = {"task": task, "repeat": repeat, "pair_label": manifest["pair_label"], "pass": False,
               "reason": "Collector SIGTERM interrupted collection; actual server cancellation recovered, no attempt retried",
               "error_kind": "transport", "workspace": str(candidates[task][0]) if task == "B3.2" else None,
               "session_id": sid, "run_id": captured["run_id"], "trace_id": captured["run_id"],
               "harness_policy": "verify-final", "model": {"provider": "live", "model": manifest["model"]["id"]},
               "quality_evaluation": True, "tokens": final["tokens"], "usage_partial": True,
               "event_cursor": len(events), "model_calls": final.get("model_calls"), "tool_calls": final.get("tool_calls"),
               "model_responses_observed": len(models),
               "model_phases": {phase: sum(event.get("phase") == phase for event in models) for phase in sorted({event["phase"] for event in models if event.get("phase")})},
               "campaign_tokens": known_tokens, "campaign_budget_charged": charged, "recovery": recovery}
        row = attach_record(manifest, row)
        validate_record_manifest(row, manifest)
        recovered.append(row)
        sidecars.append({"pair_label": row["pair_label"], "task": task, "repeat": repeat,
                         "session_id": sid, "run_id": row["run_id"], "events": events, "recovery": recovery})
        evidence_files.append(path)
    if sum(row["tokens"] for row in recovered) != 137111:
        raise ValueError("Known recovered usage differs from the approved 137111-token evidence")
    validate_records(rows["verify-final"] + recovered, set(manifest["tasks"]), 3, [manifest["pair_label"]])
    report = analyze(all_old + recovered, manifests)
    verify_report = next(pair for pair in report["pairs"] if pair["pair_label"] == manifest["pair_label"])
    if verify_report["observed_runs"] != 26 or verify_report["missing_runs"] != 91:
        raise ValueError("Derived cohort does not preserve exactly 26 known /91 unstarted verify slots")
    source_files = [original / name for name in ("baseline.jsonl", "baseline.events.jsonl", "plan-execute.jsonl", "plan-execute.events.jsonl", "verify-final.jsonl", "verify-final.events.jsonl", "budget.json", "campaign.lock", "prior-campaign.json")]
    source_files += list((original / "manifests").glob("*.json")) + list((original / "pilot").glob("*.jsonl"))
    originals = {str(path.relative_to(original)): path.read_bytes() for path in source_files if path.is_file()}
    proof = {"kind": "derived_continuation_without_retries", "applied": bool(args.apply),
             "original": str(original), "output": str(output), "frozen_root": str(frozen),
             "original_file_sha256": {name: sha(raw) for name, raw in originals.items()},
             "recovered": recovered, "known_recovered_tokens": 137111,
             "additional_conservative_reservation": 12000000,
             "verify_observed": 26, "verify_remaining_unstarted": 91,
             "original_raw_preserved": True, "runtime_source_changed": False,
             "warning": "B3.3 repeat labels are newly assigned bookkeeping labels; historical workspace/session mapping unknown. Missing client durations are omitted."}
    if args.apply:
        output.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix="." + output.name + "-", dir=output.parent))
        try:
            for name, raw in originals.items():
                target = staging / ("recovery/original-campaign.lock" if name == "campaign.lock" else name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            for name, values in (("verify-final.jsonl", recovered), ("verify-final.events.jsonl", sidecars)):
                with (staging / name).open("ab") as file:
                    for value in values:
                        file.write((json.dumps(value, ensure_ascii=False) + "\n").encode())
            (staging / "workspaces").symlink_to(workspace_root, target_is_directory=True)
            for path in evidence.iterdir():
                if path.is_file() and not path.is_symlink() and path.suffix in (".json", ".jsonl"):
                    shutil.copy2(path, staging / "recovery" / path.name)
            shutil.copy2(Path(__file__), staging / "recovery" / Path(__file__).name)
            (staging / "recovery/reconciliation.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
            for path in source_files:
                if path.is_file() and path.read_bytes() != originals[str(path.relative_to(original))]:
                    raise ValueError("Original evidence changed during reconciliation")
            verify_snapshot(manifest, frozen)
            staging.rename(output)
        except BaseException:
            shutil.rmtree(staging)
            raise
    print(json.dumps(proof, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
