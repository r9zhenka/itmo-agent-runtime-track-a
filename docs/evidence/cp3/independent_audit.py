"""Independent data-only CP3 arithmetic audit (standard library only).

Never imports runtime/scorers or executes candidates, commands, models or Docker.
Safe to run while raw files grow: only newline-terminated snapshots are counted.
"""
import argparse
import datetime
import hashlib
import json
import math
from pathlib import Path

POLICIES = ("baseline", "plan-execute", "verify-final")
TASKS = [f"B{group}.{variant}" for group in range(1, 9) for variant in range(1, 5)] + [f"B9.{i}" for i in (1, 2, 3)] + [f"C{i}" for i in (1, 2, 3, 4)]
BASIS = {"C1": ["B2", "B1", "B7", "B4", "B5"], "C2": ["B2", "B8", "B7", "B3"],
         "C3": ["B1", "B6", "B5", "B4"], "C4": ["B2", "B8", "B7", "B9", "B3"]}
UNCERTAIN = {"model", "timeout", "transport", "unknown"}
REPEATS = 3
RESERVE = 4_000_000


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field: " + key)
        result[key] = value
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))


def load_snapshot(path):
    path = Path(path)
    if not path.is_file():
        return [], {"path": str(path), "exists": False, "complete_lines": 0}
    raw = path.read_bytes()
    prefix = raw if raw.endswith(b"\n") else raw[:raw.rfind(b"\n") + 1]
    rows = [decode(line) for line in prefix.splitlines() if line.strip()]
    return rows, {"path": str(path), "exists": True, "complete_lines": len(rows),
                  "captured_bytes": len(raw), "used_bytes": len(prefix),
                  "trailing_bytes_ignored": len(raw) - len(prefix),
                  "used_prefix_sha256": hashlib.sha256(prefix).hexdigest()}


def stats(values):
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    return {"n": n, "median": ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2,
            "p95": ordered[math.ceil(0.95 * n) - 1], "min": ordered[0], "max": ordered[-1],
            "p95_method": "nearest rank"}


def unknown_usage(row):
    model = row.get("model")
    return (row.get("usage_partial") is True or not model or "tokens" not in row
            or row.get("error_kind") in UNCERTAIN or (model.get("provider") == "live" and row.get("tokens") == 0))


def charge(row):
    uncertain = bool(row.get("usage_partial") or not row.get("model") or row.get("error_kind") in UNCERTAIN)
    return max(row.get("tokens", 0), RESERVE if uncertain else 0)


def summary(rows, tasks):
    expected = len(tasks) * REPEATS
    repeat_rows = [{"repeat": repeat, "observed": sum(row["repeat"] == repeat for row in rows),
                    "passed": sum(row["pass"] for row in rows if row["repeat"] == repeat)} for repeat in (1, 2, 3)]
    rates = [value["passed"] / len(tasks) for value in repeat_rows if value["observed"] == len(tasks)]
    mean = sum(rates) / len(rates) if rates else None
    spread = ({"n": len(rates), "mean": mean,
               "population_stddev": math.sqrt(sum((value - mean) ** 2 for value in rates) / len(rates)),
               "range": max(rates) - min(rates)} if rates else None)
    passed = sum(row["pass"] for row in rows)
    return {"expected_runs": expected, "observed_runs": len(rows), "passed": passed,
            "failed": len(rows) - passed, "missing_runs": expected - len(rows), "complete": len(rows) == expected,
            "pass_rate_observed": passed / len(rows) if rows else None,
            "pass_rate_expected_lower_bound": passed / expected,
            "reported_tokens_total": sum(row.get("tokens", 0) for row in rows),
            "usage_partial_runs": sum(row.get("usage_partial") is True for row in rows),
            "usage_unknown_runs": sum(unknown_usage(row) for row in rows),
            "duration_ms": stats([row["duration_ms"] for row in rows if "duration_ms" in row]),
            "generation_ms": stats([row["generation_ms"] for row in rows if "generation_ms" in row]),
            "missing_duration_runs": sum("duration_ms" not in row for row in rows),
            "repeat_results": [{**value, "pass_rate_observed": value["passed"] / value["observed"] if value["observed"] else None,
                                "complete": value["observed"] == len(tasks)} for value in repeat_rows],
            "complete_repeat_rate_spread": spread}


def validate(rows, manifest):
    seen = set()
    for row in rows:
        key = (row.get("task"), row.get("repeat"))
        if key in seen or key[0] not in TASKS or type(key[1]) is not int or key[1] not in (1, 2, 3):
            raise ValueError("Duplicate/unexpected attempt: " + repr(key))
        seen.add(key)
        if type(row.get("pass")) is not bool or type(row.get("tokens", 0)) is not int or row.get("tokens", 0) < 0:
            raise ValueError("Invalid verdict/token data")
        for field in ("duration_ms", "generation_ms"):
            if field in row and (type(row[field]) not in (int, float) or not math.isfinite(row[field]) or row[field] < 0):
                raise ValueError("Invalid timing data")
        for field in ("pair_label", "campaign_id", "manifest_fingerprint", "source_fingerprint",
                      "fixture_fingerprint", "checker_fingerprint", "environment_fingerprint"):
            if row.get(field) != manifest[field]:
                raise ValueError("Raw/manifest mismatch: " + field)
        model = row.get("model")
        if model:
            if model.get("provider") != "live" or model.get("model") != manifest["model"]["id"] or row.get("quality_evaluation") is not True:
                raise ValueError("Unexpected live provenance")
            if row.get("harness_policy") != manifest["harness"]["config"].get("policy", "baseline"):
                raise ValueError("Unexpected observed harness policy")
        elif row["pass"] or row.get("quality_evaluation"):
            raise ValueError("Unverified model cannot claim successful quality evidence")
        if row.get("manifest_error") or row.get("events_archive_error"):
            raise ValueError("Invalid source/archive evidence")


def compare_matrix(audit, matrix):
    """Compare selected output fields only; leave timestamps/formatting out."""
    differences = []
    matrix_pairs = {pair["pair_label"]: pair for pair in matrix["pairs"]}
    for label, actual in audit["pairs"].items():
        expected = matrix_pairs.get(label)
        if expected is None:
            differences.append(label + ": missing matrix pair")
            continue
        for group, measured in [(None, actual), *actual["baf"].items()]:
            target = expected if group is None else expected["baf"].get(group, {})
            prefix = label + ("/" + group if group else "")
            for key in ("expected_runs", "observed_runs", "passed", "failed", "missing_runs", "reported_tokens_total", "usage_unknown_runs", "pass_rate_observed"):
                if target.get(key) != measured[key]:
                    differences.append(prefix + ": " + key)
            for key in ("duration_ms", "generation_ms", "complete_repeat_rate_spread"):
                observed_stats, target_stats = measured[key], target.get(key)
                if observed_stats is None or target_stats is None:
                    if observed_stats != target_stats:
                        differences.append(prefix + ": " + key)
                else:
                    for name, value in observed_stats.items():
                        other = target_stats.get(name)
                        equal = (math.isclose(value, other, rel_tol=1e-12, abs_tol=1e-12)
                                 if type(value) in (int, float) and type(other) in (int, float) else value == other)
                        if not equal:
                            differences.append(prefix + ": " + key + "/" + name)
        matrix_basis = {(row["pair_label"], row["composite"]): row for row in matrix.get("basis_analysis", [])}
        for composite, value in actual["basis"].items():
            row = matrix_basis.get((label, composite))
            if row is None or row.get("status") != value["status"]:
                differences.append(label + "/" + composite + ": basis status")
    return differences


def authorized_limit(path, campaign_id):
    """Independent authorization validation; historical default remains100M."""
    if path is None:
        return 100_000_000, None
    source = Path(path)
    raw = source.read_bytes()
    value = decode(raw)
    if (value.get("schema_version") != 1 or value.get("authorized_by") != "user"
            or value.get("campaign_id") != campaign_id or value.get("previous_cap") != 100_000_000
            or type(value.get("authorized_cap")) is not int or value["authorized_cap"] != 200_000_000
            or not isinstance(value.get("authorization_text"), str) or not value["authorization_text"].strip()
            or not isinstance(value.get("authorization_context"), str) or not value["authorization_context"].strip()):
        raise ValueError("Explicit matching user authorization is required to audit a200M cap")
    stamp = datetime.datetime.fromisoformat(value["authorized_at"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Authorization timestamp needs its timezone")
    return value["authorized_cap"], {"version": "independent-budget-authorization-v1",
                                    "path": str(source), "sha256": hashlib.sha256(raw).hexdigest(),
                                    "record": value}


def audit(campaign, inputs=None, authorization=None):
    campaign = Path(campaign)
    manifests = {policy: decode((campaign / "manifests" / (policy + ".json")).read_text()) for policy in POLICIES}
    for manifest in manifests.values():
        body = {key: value for key, value in manifest.items() if key != "manifest_fingerprint"}
        if digest(body) != manifest["manifest_fingerprint"] or set(manifest["tasks"]) != set(TASKS) or manifest["repeats"] != 3:
            raise ValueError("Manifest integrity/coverage error")
    for field in ("campaign_id", "source_fingerprint", "fixture_fingerprint", "checker_fingerprint", "environment_fingerprint"):
        if len({manifest[field] for manifest in manifests.values()}) != 1:
            raise ValueError("Non-comparable manifests: " + field)
    expected_by_label = {manifest["pair_label"]: manifest for manifest in manifests.values()}
    combined, snapshots = [], []
    paths = [Path(path) for path in inputs] if inputs else [campaign / (policy + ".jsonl") for policy in POLICIES]
    for path in paths:
        rows, snapshot = load_snapshot(path)
        snapshots.append(snapshot)
        combined.extend(rows)
    if any(row.get("pair_label") not in expected_by_label for row in combined):
        raise ValueError("Unknown pair label")
    pairs = {}
    for label, manifest in expected_by_label.items():
        rows = [row for row in combined if row["pair_label"] == label]
        validate(rows, manifest)
        result = summary(rows, TASKS)
        groups = {task.split(".")[0] for task in TASKS}
        result["baf"] = {group: summary([row for row in rows if row["task"].split(".")[0] == group],
                                        [task for task in TASKS if task.split(".")[0] == group]) for group in sorted(groups)}
        result["basis"] = {}
        for composite, basis in BASIS.items():
            c = summary([row for row in rows if row["task"] == composite], [composite])
            parts = [result["baf"][group] for group in basis]
            complete = c["complete"] and all(part["complete"] for part in parts)
            all_basis_pass = all(part["failed"] == 0 for part in parts) if complete else None
            status = ("inconclusive_missing_data" if not complete else
                      "basis_not_perfect" if not all_basis_pass else
                      "observed_counterexample" if c["failed"] else "compatible_on_tested_tasks")
            result["basis"][composite] = {"decomposition": basis, "status": status,
                                           "all_basis_pass": all_basis_pass,
                                           "composite": c,
                                           "weakest_basis_rate": min(part["pass_rate_observed"] for part in parts) if complete else None}
        result["policy"] = manifest["harness"]["config"].get("policy", "baseline")
        result["failed_attempts"] = [{key: row.get(key) for key in ("task", "repeat", "error_kind", "reason", "tokens", "usage_partial", "trace_id")} for row in rows if not row["pass"]]
        pairs[label] = result
    budget = decode((campaign / "budget.json").read_text())
    cap, authority = authorized_limit(authorization, next(iter(manifests.values()))["campaign_id"])
    ledger = []
    # Always use ORIGINAL campaign raw for budget; regrading cannot undo usage.
    for path in [campaign / (policy + ".jsonl") for policy in POLICIES] + sorted((campaign / "pilot").glob("*.jsonl")):
        if ".events." in path.name:
            continue
        rows, snap = load_snapshot(path)
        checkpoint = max([row.get("campaign_budget_charged", 0) for row in rows] or [0])
        charged = max(sum(charge(row) for row in rows), checkpoint)
        ledger.append({"path": str(path), "attempts": len(rows), "reported_tokens": sum(row.get("tokens", 0) for row in rows),
                       "usage_partial_runs": sum(row.get("usage_partial") is True for row in rows),
                       "recomputed_charge": sum(charge(row) for row in rows), "max_saved_checkpoint": checkpoint,
                       "charged": charged, "used_prefix_sha256": snap.get("used_prefix_sha256")})
    conservative_charge = budget["initial_charged"] + sum(row["charged"] for row in ledger)
    return {"audited_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "method": {"implementation": "Independent standard-library arithmetic; no production analyzer imports",
                       "expected": "39 task IDs specified explicitly, 3 repeats, 117 attempts per pair",
                       "spread": "sqrt(sum((complete_repeat_rate - mean)^2)/N); range=max-min",
                       "median": "middle sorted value, or arithmetic mean of middle two",
                       "p95": "sorted[ceil(0.95*N)-1]",
                       "budget": "initial_charged + sum(max(sum(max(known_tokens,4000000 if uncertain else 0)),max_saved_checkpoint)) over original scored/pilot files",
                       "scope": "Snapshot of newline-terminated input records; partial campaign remains partial"},
            "complete": all(pair["complete"] for pair in pairs.values()), "observed_runs": len(combined),
            "pairs": pairs, "input_snapshots": snapshots,
            "budget": {"authorized_limit": cap, "authorization": authority, "configured_limit": budget["token_budget"],
                       "initial_charged": budget["initial_charged"], "ledger": ledger,
                       "conservative_charged": conservative_charge,
                       "remaining_conservative_headroom": budget["token_budget"] - conservative_charge,
                       "within_configured_and_authorized_limit": conservative_charge <= budget["token_budget"] <= cap,
                       "note": "Unknown usage prevents an exact bill. Charges shown are conservative scheduling reservations, not actual provider tokens."}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--input", nargs="+", help="Optional corrected JSONL; budget still uses original raw")
    parser.add_argument("--matrix", help="Optional production matrix JSON to compare independently")
    parser.add_argument("--output", required=True)
    parser.add_argument("--authorization", help="Explicit user authorization JSON for a new total cap; default100M unchanged")
    args = parser.parse_args()
    report = audit(args.campaign, args.input, args.authorization)
    if args.matrix:
        report["matrix_comparison"] = {"path": args.matrix, "differences": compare_matrix(report, decode(Path(args.matrix).read_text()))}
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"complete": report["complete"], "observed_runs": report["observed_runs"],
                      "pairs": {key: {name: value[name] for name in ("observed_runs", "passed", "reported_tokens_total", "usage_partial_runs")} for key, value in report["pairs"].items()},
                      "conservative_charged": report["budget"]["conservative_charged"],
                      "matrix_differences": report.get("matrix_comparison", {}).get("differences")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
