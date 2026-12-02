"""Explicitly authorized 200M continuation; measured frozen code stays unchanged.

Invoke this absolute FILE, not -m, from the frozen working directory. Prepare is
read-only unless --apply. Only run invokes the original measured campaign code.
"""
import argparse
import datetime
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

VERSION = "cp3-budget-authorization-v1"
NEW_CAP = 200_000_000
OLD_CAP = 100_000_000
PRIOR_CHARGE = 96_415_844
POLICIES = ("baseline", "plan-execute", "verify-final")


def read(path):
    return json.loads(Path(path).read_bytes())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def authorization(value, campaign_id):
    if (value.get("schema_version") != 1 or value.get("authorized_by") != "user"
            or type(value.get("authorized_cap")) is not int or value["authorized_cap"] != NEW_CAP
            or value.get("previous_cap") != OLD_CAP or value.get("campaign_id") != campaign_id
            or not isinstance(value.get("authorization_text"), str) or not value["authorization_text"].strip()
            or not isinstance(value.get("authorization_context"), str) or not value["authorization_context"].strip()):
        raise ValueError("Require explicit user authorization for this campaign's total cap200M, previously100M")
    stamp = datetime.datetime.fromisoformat(value["authorized_at"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Authorization timestamp needs its timezone")
    return value


def load_frozen(root):
    """Refuse cached MAIN packages rather than silently mixing two versions."""
    root = Path(root).resolve()
    for name, module in list(sys.modules.items()):
        if name.split(".")[0] in ("scripts", "baf", "runtime", "client") and getattr(module, "__file__", None):
            if not Path(module.__file__).resolve().is_relative_to(root):
                raise ValueError("Run adapter as an absolute standalone file; MAIN package is already imported: " + name)
    sys.path.insert(0, str(root))
    modules = [importlib.import_module(name) for name in
               ("scripts.cp3_campaign", "scripts.cp3_experiment", "scripts.summarize_benchmark")]
    if any(not Path(module.__file__).resolve().is_relative_to(root) for module in modules):
        raise ValueError("Imported modules are outside the measured frozen checkout")
    return modules


def snapshot(source, frozen, auth, libraries):
    campaign, experiment, summary = libraries
    manifests = [read(source / "manifests" / (policy + ".json")) for policy in POLICIES]
    experiment.validate_manifests(manifests)
    authorization(auth, manifests[0]["campaign_id"])
    if (source / "campaign.lock").exists():
        raise ValueError("Source still has an active/ambiguous lock; reconcile before continuation")
    all_rows, prefix, missing = [], {}, {}
    for policy, manifest in zip(POLICIES, manifests):
        experiment.verify_snapshot(manifest, frozen)
        path = source / (policy + ".jsonl")
        rows = summary.load_records([path])
        summary.validate_records(rows, set(manifest["tasks"]), 3, [manifest["pair_label"]])
        for row in rows:
            experiment.validate_record_manifest(row, manifest)
        all_rows.extend(rows)
        done = {(row["task"], row["repeat"]) for row in rows}
        missing[policy] = [{"task": task, "repeat": repeat} for task in manifest["tasks"] for repeat in (1, 2, 3)
                           if (task, repeat) not in done]
        for suffix in (".jsonl", ".events.jsonl"):
            raw = (source / (policy + suffix)).read_bytes()
            if raw and not raw.endswith(b"\n"):
                raise ValueError("Input ends with an incomplete JSONL line")
            prefix[policy + suffix] = {"bytes": len(raw), "sha256": digest(raw)}
    if [len(missing[policy]) for policy in POLICIES] != [0, 0, 63] or len(all_rows) != 288:
        raise ValueError("Require exactly the approved288 recorded/63 unstarted cohort")
    budget = read(source / "budget.json")
    if budget != {"token_budget": OLD_CAP, "initial_charged": 255337}:
        raise ValueError("Original100M budget/carry changed")
    paths = [source / (policy + ".jsonl") for policy in POLICIES]
    paths += [path for path in (source / "pilot").glob("*.jsonl") if ".events." not in path.name]
    charged = budget["initial_charged"] + sum(campaign.charged_file(path) for path in paths)
    if charged != PRIOR_CHARGE:
        raise ValueError("Prior conservative charge differs from the approved96,415,844")
    return {"version": VERSION, "campaign_id": manifests[0]["campaign_id"], "source_output": str(source),
            "frozen_root": str(frozen), "measured_source_fingerprint": manifests[0]["source_fingerprint"],
            "controller_adapter_sha256": digest(Path(__file__).read_bytes()),
            "previous_cap": OLD_CAP, "authorized_cap": NEW_CAP, "prior_charged": charged,
            "initial_charged": budget["initial_charged"], "remaining_global_headroom": NEW_CAP - charged,
            "recorded_attempts": 288, "remaining_attempts": 63, "remaining": missing,
            "preserved_prefixes": prefix, "authorization": auth,
            "measured_code_changes": False, "rerun_completed_attempts": False}


def prepare(source, output, proof, auth_path):
    if output.exists() or output.is_symlink() or output.resolve().is_relative_to(source):
        raise ValueError("Authorized output must be new and outside the stopped source output")
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="." + output.name + "-", dir=output.parent))
    try:
        for name in ("manifests", "pilot", "recovery"):
            if (source / name).is_dir():
                shutil.copytree(source / name, stage / name, symlinks=True)
        for path in source.iterdir():
            if path.is_file() and path.suffix in (".json", ".jsonl", ".md", ".log"):
                shutil.copy2(path, stage / path.name)
        (stage / "workspaces").symlink_to((source / "workspaces").resolve(strict=True), target_is_directory=True)
        history = stage / "authorization"
        history.mkdir()
        shutil.copy2(source / "budget.json", history / "previous-budget-100m.json")
        shutil.copy2(auth_path, history / "user-authorization.json")
        shutil.copy2(Path(__file__), history / "controller-adapter.py")
        (stage / "budget.json").write_text(json.dumps({"token_budget": NEW_CAP, "initial_charged": proof["initial_charged"]}, indent=2) + "\n")
        (history / "continuation.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
        check_prefixes(stage, proof)
        stage.rename(output)
    except BaseException:
        shutil.rmtree(stage)
        raise


def check_prefixes(output, proof):
    for name, item in proof["preserved_prefixes"].items():
        raw = (output / name).read_bytes()[:item["bytes"]]
        if len(raw) != item["bytes"] or digest(raw) != item["sha256"]:
            raise ValueError("An original raw/event prefix changed: " + name)
    if read(output / "budget.json") != {"token_budget": NEW_CAP, "initial_charged": proof["initial_charged"]}:
        raise ValueError("New budget must keep prior initial charge and explicitly authorized cap")
    previous = read(output / "authorization/previous-budget-100m.json")
    if previous != {"token_budget": OLD_CAP, "initial_charged": proof["initial_charged"]}:
        raise ValueError("Historical100M budget was not preserved")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("prepare", "run", "analyze"), required=True)
    parser.add_argument("--apply", action="store_true", help="Only prepare: create the derived directory; otherwise dry-run")
    parser.add_argument("--frozen-root", required=True)
    parser.add_argument("--source-output", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--authorization", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--ssh-host", default="project-a-ubuntu")
    parser.add_argument("--ssh-config")
    parser.add_argument("--server-repo", default="/home/bebra/itmo-agent-runtime-track-a")
    args = parser.parse_args()
    try:
        frozen, source, output = Path(args.frozen_root).resolve(), Path(args.source_output).resolve(), Path(args.output).resolve()
        libraries = load_frozen(frozen)
        auth = read(args.authorization)
        proof = snapshot(source, frozen, auth, libraries)
        if args.phase == "prepare":
            if args.apply:
                prepare(source, output, proof, Path(args.authorization))
            print(json.dumps({"phase": "prepare", "applied": args.apply, "output": str(output), **proof}, ensure_ascii=False, indent=2))
            return 0
        saved = read(output / "authorization/continuation.json")
        if saved != proof:
            raise ValueError("Continuation authorization/provenance changed since preparation")
        check_prefixes(output, proof)
        config = read(args.config)
        if config["campaign_id"] != proof["campaign_id"]:
            raise ValueError("Public config campaign differs from preserved cohort")
        campaign = libraries[0].Campaign(argparse.Namespace(phase=args.phase, config=str(Path(args.config).resolve()),
                    output=str(output), model=config["model"]["id"], token_budget=NEW_CAP,
                    initial_charged=proof["initial_charged"], ssh_host=args.ssh_host,
                    ssh_config=args.ssh_config, server_repo=args.server_repo), root=frozen)
        if campaign.args.token_budget != NEW_CAP:
            raise ValueError("Unchanged library clamped cap unexpectedly; refusing to start")
        # The frozen CLI's100M parser is intentionally NOT invoked. This versioned,
        # explicit authorization layer enforces the new total cap; agent code,
        # benchmark subprocess, all measured budgets and old checkpoints stay intact.
        return campaign.run()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
