"""Freeze public experiment manifests and audit a three-pair live comparison.

This module never loads .env, calls a provider, or starts a container. A manifest
binds observations to declared settings; it is not remote runtime attestation.
"""
import argparse
import datetime
import hashlib
import json
import math
import re
from pathlib import Path
from urllib.parse import urlsplit

from baf.cases import cases
from baf.json_output import invalid_constant, unique_object
from scripts.measure_common import save_report
from scripts.summarize_benchmark import (escape, load_records, markdown_report,
                                         percent, summarize_campaign)

SCHEMA_VERSION = 1
HARNESS_POLICIES = {"baseline", "plan-execute", "verify-final"}
SECRET_KEYS = {"api_key", "llm_api_key", "client_token", "internal_token", "token",
               "password", "authorization", "cookie", "secret", "credentials", ".env"}
SOURCE_ROOTS = ("runtime", "client", "baf", "scripts", "contracts")
FIXTURE_NAMES = {"cases.py", "code_cases.py", "reasoning_cases.py", "synthesis_cases.py", "additional_cases.py"}


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def load_json(path):
    with Path(path).open(encoding="utf-8") as file:
        return json.load(file, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def public_metadata(value):
    """Reject obvious accidental credential inclusion, not arbitrary secret detection."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or key.lower() in SECRET_KEYS:
                raise ValueError("Secret fields are forbidden in experiment metadata")
            public_metadata(item)
    elif isinstance(value, list):
        for item in value:
            public_metadata(item)
    elif isinstance(value, str) and "://" in value:
        url = urlsplit(value)
        if url.username or url.password or url.query:
            raise ValueError("Credential-bearing/query URLs are forbidden in metadata")
    elif value is not None and not isinstance(value, (str, int, float, bool)):
        raise ValueError("Metadata must be JSON data")
    if type(value) is float and not math.isfinite(value):
        raise ValueError("Metadata numbers must be finite")


def source_hashes(root):
    """Hash allowlisted code/config files only; never walk workspaces or .env."""
    root = Path(root).resolve()
    paths = []
    for name in SOURCE_ROOTS:
        directory = root / name
        if directory.is_symlink():
            raise ValueError("Source roots must not be symlinks")
        if directory.is_dir():
            paths.extend(path for path in directory.rglob("*")
                         if path.suffix in (".py", ".json") and "__pycache__" not in path.parts)
    paths.extend(root.glob("*Dockerfile"))
    paths.extend(root.glob("*compose*.yml"))
    paths.extend(root.glob("*compose*.yaml"))
    result = {}
    for path in sorted(set(paths)):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Source files must not follow symlinks outside the snapshot")
        # A symlink parent must also not redirect the selected snapshot.
        if any(parent.is_symlink() for parent in path.parents if parent != root and parent.is_relative_to(root)):
            raise ValueError("Source parent directories must not be symlinks")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if "runtime/harness.py" not in result:
        raise ValueError("Snapshot is missing runtime/harness.py")
    return result


def component_hash(hashes, kind):
    if kind == "fixture":
        selected = {name: digest for name, digest in hashes.items()
                    if name.startswith("baf/") and Path(name).name in FIXTURE_NAMES}
    else:
        selected = {name: digest for name, digest in hashes.items()
                    if (name.startswith("baf/") and ("check" in name or Path(name).name in
                                                     ("code_evaluator.py", "artifacts.py", "json_output.py", "observations.py")))
                    or name == "runtime/code_worker.py"}
    if not selected:
        raise ValueError("Snapshot has no " + kind + " sources")
    return fingerprint(selected)


def validate_eligibility(model):
    if not isinstance(model, dict) or not isinstance(model.get("id"), str) or not model["id"].strip():
        raise ValueError("Model needs an exact id")
    if not isinstance(model.get("parameters"), dict):
        raise ValueError("Model parameters must be explicit JSON object")
    evidence = model.get("eligibility")
    if not isinstance(evidence, dict):
        raise ValueError("Model eligibility facts are required")
    try:
        datetime.date.fromisoformat(evidence["checked_at"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("Eligibility needs checked_at YYYY-MM-DD") from None
    if not isinstance(evidence.get("reference"), str) or not evidence["reference"].strip():
        raise ValueError("Eligibility needs a source reference")
    if evidence.get("basis") == "course-explicit":
        normalized = "".join(char for char in model["id"].lower() if char.isalnum())
        if not re.search(r"deepseekv?(?:41|40)flash", normalized):
            raise ValueError("Only the course's explicit DeepSeek Flash versions use course-explicit eligibility")
    elif evidence.get("basis") == "aa-index":
        score, baseline = evidence.get("score"), evidence.get("baseline_score")
        if (type(score) not in (int, float) or type(baseline) not in (int, float)
                or not math.isfinite(score) or not math.isfinite(baseline) or baseline < 0 or score < baseline):
            raise ValueError("AA score must meet the documented baseline score")
        if (not evidence.get("index_version")
                or evidence["index_version"] != evidence.get("baseline_index_version")):
            raise ValueError("AA comparison requires the same index version")
        if not evidence["reference"].startswith("https://artificialanalysis.ai/"):
            raise ValueError("AA eligibility needs its direct source URL")
    else:
        raise ValueError("Eligibility basis must be course-explicit or aa-index")


def seal_manifest(manifest):
    return {**manifest, "manifest_fingerprint": fingerprint(
        {key: value for key, value in manifest.items() if key != "manifest_fingerprint"})}


def freeze_manifest(root, config):
    if not isinstance(config, dict):
        raise ValueError("Experiment config must be an object")
    fields = {"campaign_id", "pair_label", "model", "harness", "environment", "tasks", "repeats"}
    if set(config) - fields:
        raise ValueError("Unknown config fields: " + ", ".join(sorted(set(config) - fields)))
    public_metadata(config)
    hashes = source_hashes(root)
    manifest = {"schema_version": SCHEMA_VERSION,
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                **config, "tasks": config.get("tasks", [case["id"] for case in cases()]),
                "repeats": config.get("repeats", 3), "source_hashes": hashes,
                "source_fingerprint": fingerprint(hashes),
                "fixture_fingerprint": component_hash(hashes, "fixture"),
                "checker_fingerprint": component_hash(hashes, "checker"),
                "environment_fingerprint": fingerprint(config.get("environment"))}
    manifest = seal_manifest(manifest)
    validate_manifest(manifest)
    return manifest


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported experiment manifest")
    public_metadata(manifest)
    expected = seal_manifest(manifest)["manifest_fingerprint"]
    if manifest.get("manifest_fingerprint") != expected:
        raise ValueError("Manifest fingerprint mismatch: metadata was changed after freezing")
    for key in ("campaign_id", "pair_label"):
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise ValueError("Manifest needs " + key)
    hashes = manifest.get("source_hashes")
    if not isinstance(hashes, dict) or not hashes or manifest.get("source_fingerprint") != fingerprint(hashes):
        raise ValueError("Manifest source fingerprint mismatch")
    for kind in ("fixture", "checker"):
        if manifest.get(kind + "_fingerprint") != component_hash(hashes, kind):
            raise ValueError("Manifest " + kind + " fingerprint mismatch")
    environment = manifest.get("environment")
    if not isinstance(environment, dict) or not environment:
        raise ValueError("Manifest needs explicit environment metadata")
    if manifest.get("environment_fingerprint") != fingerprint(environment):
        raise ValueError("Manifest environment fingerprint mismatch")
    required_environment = {"images", "resource_limits", "transport", "parallel", "run_timeout", "tool_timeout"}
    if not required_environment.issubset(environment):
        raise ValueError("Environment must declare images, resource_limits, transport, parallel, run_timeout and tool_timeout")
    images = environment["images"]
    if (not isinstance(images, dict) or not images
            or any(not isinstance(name, str) or not name or not isinstance(digest, str)
                   or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) for name, digest in images.items())):
        raise ValueError("Environment images must map names to immutable Docker sha256 IDs")
    if not isinstance(environment["resource_limits"], dict) or not environment["resource_limits"]:
        raise ValueError("Environment resource_limits must be an explicit nonempty object")
    if not isinstance(environment["transport"], str) or not environment["transport"].strip():
        raise ValueError("Environment transport must be explicit")
    if type(environment["parallel"]) is not int or not 1 <= environment["parallel"] <= 4:
        raise ValueError("Environment parallel must be an integer from 1 to 4")
    for key in ("run_timeout", "tool_timeout"):
        if (type(environment[key]) not in (int, float) or not math.isfinite(environment[key])
                or environment[key] <= 0):
            raise ValueError("Environment " + key + " must be finite and positive")
    harness = manifest.get("harness")
    if (not isinstance(harness, dict) or not isinstance(harness.get("config"), dict)
            or not all(isinstance(harness.get(key), str) and harness[key].strip()
                       for key in ("id", "version", "entrypoint"))
            or harness["entrypoint"] not in hashes):
        raise ValueError("Harness needs id, version, hashed entrypoint and explicit config")
    policy = harness["config"].get("policy", "baseline")
    if not isinstance(policy, str) or policy not in HARNESS_POLICIES:
        raise ValueError("Harness policy must be baseline, plan-execute or verify-final")
    tasks = manifest.get("tasks")
    registered = {case["id"] for case in cases()}
    if (not isinstance(tasks, list) or not tasks or len(tasks) != len(set(tasks))
            or any(not isinstance(task, str) or task not in registered for task in tasks)):
        raise ValueError("Manifest tasks must be unique registered task IDs")
    if type(manifest.get("repeats")) is not int or manifest["repeats"] < 1:
        raise ValueError("Manifest repeats must be positive")
    validate_eligibility(manifest.get("model"))
    return manifest


def pair_identity(manifest):
    harness = manifest["harness"]
    # Only the implemented algorithm policy distinguishes configurations of this
    # harness. Extra time/steps/context are budgets, not a new algorithm.
    return fingerprint({"harness_source": manifest["source_hashes"][harness["entrypoint"]],
                        "harness_policy": harness["config"].get("policy", "baseline"),
                        "model": manifest["model"]["id"]})


def validate_manifests(manifests, min_pairs=3):
    if len(manifests) < min_pairs:
        raise ValueError(f"Need at least {min_pairs} frozen pairs")
    labels, identities = set(), set()
    first = validate_manifest(manifests[0])
    comparable = ("campaign_id", "source_fingerprint", "fixture_fingerprint", "checker_fingerprint",
                  "environment_fingerprint", "tasks", "repeats")
    for item in manifests:
        validate_manifest(item)
        if item["pair_label"] in labels or pair_identity(item) in identities:
            raise ValueError("Duplicate actual pair: labels/ids/version strings do not establish different configurations")
        labels.add(item["pair_label"])
        identities.add(pair_identity(item))
        common_config = {key: value for key, value in item["harness"]["config"].items() if key != "policy"}
        first_config = {key: value for key, value in first["harness"]["config"].items() if key != "policy"}
        if common_config != first_config:
            raise ValueError("Non-comparable manifests differ in harness config beyond policy")
        for key in comparable:
            if item[key] != first[key]:
                raise ValueError("Non-comparable manifests differ in " + key)
    return {item["pair_label"]: item for item in manifests}


def verify_snapshot(manifest, root):
    """Preflight/after-run source check; runtime on a remote host needs its own check."""
    validate_manifest(manifest)
    current = source_hashes(root)
    if current != manifest["source_hashes"]:
        changed = sorted(name for name in set(current) | set(manifest["source_hashes"])
                         if current.get(name) != manifest["source_hashes"].get(name))
        raise ValueError("Frozen source snapshot changed: " + ", ".join(changed[:8]))
    return True


def record_metadata(manifest):
    harness = manifest["harness"]
    return {"campaign_id": manifest["campaign_id"], "manifest_fingerprint": manifest["manifest_fingerprint"],
            "harness": {"id": harness["id"], "version": harness["version"],
                        "config_fingerprint": fingerprint(harness["config"])},
            **{key: manifest[key] for key in ("source_fingerprint", "fixture_fingerprint",
                                             "checker_fingerprint", "environment_fingerprint")}}


def attach_record(manifest, record):
    """Called by the runner before writing each result, including failed requests."""
    validate_manifest(manifest)
    if record.get("pair_label") != manifest["pair_label"]:
        raise ValueError("Record pair label differs from manifest")
    if record.get("task") not in manifest["tasks"] or type(record.get("repeat")) is not int or not 1 <= record["repeat"] <= manifest["repeats"]:
        raise ValueError("Record task/repeat is outside frozen campaign")
    observed = record.get("model")
    if observed is not None:
        if not isinstance(observed, dict) or observed.get("provider") != "live" or observed.get("model") != manifest["model"]["id"]:
            raise ValueError("Observed provider/model differs from frozen live pair")
    elif record.get("pass") or record.get("quality_evaluation"):
        raise ValueError("Unknown model is allowed only for a failed unverified attempt")
    expected_policy = manifest["harness"]["config"].get("policy", "baseline")
    observed_policy = record.get("harness_policy")
    if (observed is not None or observed_policy is not None) and observed_policy != expected_policy:
        raise ValueError("Observed harness policy differs from frozen pair")
    metadata = record_metadata(manifest)
    for key, value in metadata.items():
        if key in record and record[key] != value:
            raise ValueError("Record metadata mismatch: " + key)
    return {**record, **metadata}


def validate_record_manifest(record, manifest):
    enriched = attach_record(manifest, record)
    if record.get("events_archive_error") or record.get("manifest_error"):
        raise ValueError("Observation has incomplete archive or invalid manifest evidence; preserve and reconcile it explicitly")
    for key in record_metadata(manifest):
        if record.get(key) != enriched[key]:
            raise ValueError("Record missing frozen metadata: " + key)


def basis_analysis(report, records, decompositions=None):
    decompositions = decompositions or {case["id"]: case["basis"] for case in cases()
                                       if case["id"].startswith("C")}
    result = []
    for pair in report["pairs"]:
        for composite, basis in decompositions.items():
            c = pair["tasks"].get(composite)
            groups = {group: pair["baf"].get(group) for group in dict.fromkeys(basis)}
            complete = bool(c and c["complete"] and all(value and value["complete"] for value in groups.values()))
            all_basis = (all(value["failed"] == 0 for value in groups.values()) if complete else None)
            composite_pass = c["failed"] == 0 if complete else None
            if not complete:
                status = "inconclusive_missing_data"
            elif all_basis:
                status = "compatible_on_tested_tasks" if composite_pass else "observed_counterexample"
            else:
                status = "basis_not_perfect"
            failures = [{key: row.get(key) for key in ("task", "repeat", "session_id", "run_id", "trace_id", "error_kind", "reason")}
                        for row in records if row["pair_label"] == pair["pair_label"] and not row["pass"]
                        and (row["task"] == composite or row["task"].split(".")[0] in groups)]
            result.append({"pair_label": pair["pair_label"], "composite": composite, "decomposition": basis,
                           "status": status, "complete": complete, "all_basis_pass": all_basis,
                           "composite_all_pass": composite_pass,
                           "weakest_basis_rate": min(value["pass_rate_observed"] for value in groups.values()) if complete else None,
                           "basis": {group: ({key: value[key] for key in ("passed", "failed", "observed_runs", "expected_runs", "pass_rate_observed")}
                                             if value else None) for group, value in groups.items()},
                           "composite_result": ({key: c[key] for key in ("passed", "failed", "observed_runs", "expected_runs", "pass_rate_observed")}
                                                if c else None), "failures_to_inspect": failures})
    return result


def analyze(records, manifests, min_pairs=3):
    index = validate_manifests(manifests, min_pairs)
    first = manifests[0]
    for row in records:
        if row.get("pair_label") not in index:
            raise ValueError("Record references unknown frozen pair")
        validate_record_manifest(row, index[row["pair_label"]])
    report = summarize_campaign(records, first["tasks"], first["repeats"], list(index))
    report["campaign_id"] = first["campaign_id"]
    report["manifests"] = {key: value["manifest_fingerprint"] for key, value in index.items()}
    report["comparability"] = {"validated": True, "distinct_pairs": len(index),
                               "source_fingerprint": first["source_fingerprint"],
                               "environment_fingerprint": first["environment_fingerprint"],
                               "scope": "Frozen declarations and bound observations; not remote runtime attestation"}
    report["cp3_coverage_complete"] = (report["complete"] and report["quality_evaluation"]
                                       and len(index) >= 3 and first["repeats"] >= 3
                                       and set(first["tasks"]) == {case["id"] for case in cases()})
    report["basis_analysis"] = basis_analysis(report, records)
    report["basis_method"] = ("Descriptive comparison on fixed tasks, not proof or causal identification. "
                              "No independent-probability assumption. Missing data is inconclusive. "
                              "Counterexample causes require reading execution traces.")
    return report


def comparison_markdown(report):
    lines = [markdown_report(report), "## Frozen comparison", "",
             "Campaign: `" + escape(report["campaign_id"]) + "`. Full CP3 live coverage: **"
             + str(report["cp3_coverage_complete"]) + "**.", "",
             "Hashes bind records to declared source/settings; they do not attest a remote deployment.", "",
             "## Basis and composite tasks", "",
             "| Pair | Composite | Basis chain | Weakest basis rate | Composite pass/observed/expected | Interpretation |",
             "|---|---|---|---|---|---|"]
    for row in report["basis_analysis"]:
        c = row["composite_result"]
        count = f"{c['passed']}/{c['observed_runs']}/{c['expected_runs']}" if c else "missing"
        lines.append("| " + " | ".join(escape(value) for value in (
            row["pair_label"], row["composite"], " → ".join(row["decomposition"]),
            percent(row["weakest_basis_rate"]), count, row["status"])) + " |")
    lines.extend(["", report["basis_method"], "",
                  "Three repeats describe observed variation, not statistical significance. "
                  "For three observations nearest-rank p95 is the maximum. "
                  "Repeat numbers across different tasks do not identify a shared execution chain.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("freeze", help="Create one immutable public pair manifest")
    freeze.add_argument("--config", required=True)
    freeze.add_argument("--root", default=".")
    freeze.add_argument("--output", required=True)
    audit = commands.add_parser("analyze", help="Audit bound live records and produce matrix/basis analysis")
    audit.add_argument("--manifest", nargs="+", required=True)
    audit.add_argument("--input", nargs="+", required=True)
    audit.add_argument("--output", default="results/cp3/matrix.json")
    audit.add_argument("--markdown", default="results/cp3/matrix.md")
    args = parser.parse_args()
    try:
        if args.command == "freeze":
            value = freeze_manifest(args.root, load_json(args.config))
            target = Path(args.output)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as file:
                json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)
                file.write("\n")
            print("Frozen manifest: " + str(target))
        else:
            report = analyze(load_records(args.input), [load_json(path) for path in args.manifest])
            save_report(args.output, report)
            target = Path(args.markdown)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(comparison_markdown(report), encoding="utf-8")
            print(f"{report['status']}: {report['observed_runs']} attempts; full CP3 coverage={report['cp3_coverage_complete']}")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
