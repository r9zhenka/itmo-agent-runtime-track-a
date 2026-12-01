"""Run three fixed-budget harness policies against one model over SSH/FUSE.

Only public manifests/observations are stored. An interrupted controller leaves a
lock requiring manual reconciliation; missing records are not assumed unexecuted.
"""
import argparse
import copy
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

from baf.cases import cases
from scripts.benchmark import budget_charge
from scripts.cp3_experiment import (analyze, comparison_markdown, fingerprint,
                                    freeze_manifest, load_json, public_metadata,
                                    validate_manifest, validate_manifests, verify_snapshot)
from scripts.measure_common import save_report
from scripts.summarize_benchmark import load_records

POLICIES = ("baseline", "plan-execute", "verify-final")
PILOT_TASKS = ("B1.1", "B6.1")
DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
RESERVE = 4_000_000


def ssh_command(host, repo, command, config=None):
    if not isinstance(host, str) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", host):
        raise ValueError("Use a safe SSH alias or user@hostname")
    if not isinstance(repo, str) or not repo.startswith("/") or any(char in repo for char in "\n\r\x00"):
        raise ValueError("Server repository path must be absolute and single-line")
    if config is not None and any(char in str(config) for char in "\n\r\x00"):
        raise ValueError("SSH config path must be single-line")
    return ["ssh", *(["-F", str(config)] if config else []), "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10", host,
            "cd -- " + shlex.quote(repo) + " && " + command]


def policy_command(policy):
    if policy not in POLICIES:
        raise ValueError("Unknown harness policy")
    return "HARNESS_POLICY=" + shlex.quote(policy) + " docker compose up --no-deps --force-recreate -d --wait harness"


# The remote subprocess prints only explicitly selected nonsecret environment
# values, hashes and image IDs. Never print docker inspect/config/env wholesale.
PROBE_SCRIPT = r'''
import hashlib,json,subprocess
from pathlib import Path
from scripts.cp3_experiment import fingerprint,source_hashes,public_metadata

def inside(service,code):
    output=subprocess.check_output(['docker','compose','exec','-T',service,'python3','-c',code],text=True)
    return json.loads(output)

def image(service):
    cid=subprocess.check_output(['docker','compose','ps','-q',service],text=True).strip()
    return subprocess.check_output(['docker','inspect','--format','{{.Image}}',cid],text=True).strip()

harness=inside('harness',"import json,os,urllib.request; h=json.load(urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=5)); print(json.dumps({'policy':h['policy'],'max_steps':int(os.getenv('MAX_STEPS','16')),'run_timeout':float(os.getenv('RUN_TIMEOUT','600'))}))")
model=inside('llm-proxy',"import json,os; p=json.loads(os.getenv('LLM_EXTRA_JSON') or '{}'); p.setdefault('max_tokens',2048); print(json.dumps({'id':os.getenv('LLM_MODEL'),'mode':os.getenv('LLM_MODE'),'parameters':p}))")
public_metadata(model)
service=image('harness')
sandbox=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}','project-a-sandbox:cp1'],text=True).strip()
print(json.dumps({'source_fingerprint':fingerprint(source_hashes(Path.cwd())),'harness':harness,'model':model,'images':{'service':service,'harness':service,'llm-proxy':image('llm-proxy'),'sandbox':sandbox}}))
'''


def charged_file(path, reserve=RESERVE):
    path = Path(path)
    if not path.is_file() or not path.stat().st_size:
        return 0
    rows = load_records([path])
    checkpoints = [row.get("campaign_budget_charged", 0) for row in rows]
    if any(type(value) is not int or value < 0 for value in checkpoints):
        raise ValueError("Invalid saved campaign budget checkpoint")
    return max([sum(budget_charge(row, reserve) for row in rows), *checkpoints])


def invocation_budget(total, paths, current, reserve=RESERVE):
    """Runner includes current file's prior usage itself: subtract only others."""
    current = Path(current).resolve()
    return total - sum(charged_file(path, reserve) for path in paths if Path(path).resolve() != current)


def pair_config(base, policy, model):
    if policy not in POLICIES:
        raise ValueError("Unknown harness policy")
    config = copy.deepcopy(base)
    if config.get("model", {}).get("id") != model:
        raise ValueError("Requested model differs from public base config")
    if config.get("tasks", [case["id"] for case in cases()]) != [case["id"] for case in cases()] or config.get("repeats", 3) != 3:
        raise ValueError("Scored campaign must include all 39 tasks with three repeats")
    config["pair_label"] = "custom-" + policy + "+" + model
    config["harness"]["config"]["policy"] = policy
    if config["harness"]["config"].get("max_steps") != 16:
        raise ValueError("All three policies must share the fixed 16-call budget")
    if config["environment"].get("transport") != "ssh-fuse":
        raise ValueError("Campaign requires the declared ssh-fuse transport")
    return config


def assert_runtime(observed, manifest, policy=None):
    public_metadata(observed)
    if observed.get("source_fingerprint") != manifest["source_fingerprint"]:
        raise ValueError("Local and remote source fingerprints differ; sync/build before the campaign")
    harness, model = observed.get("harness", {}), observed.get("model", {})
    if policy is not None and harness.get("policy") != policy:
        raise ValueError("Actual harness policy differs from requested policy")
    if (harness.get("max_steps") != manifest["harness"]["config"]["max_steps"]
            or harness.get("run_timeout") != manifest["environment"]["run_timeout"]):
        raise ValueError("Actual harness limits differ from frozen config")
    parameters = dict(manifest["model"]["parameters"])
    parameters.setdefault("max_tokens", 2048)
    if model.get("mode") != "live" or model.get("id") != manifest["model"]["id"] or model.get("parameters") != parameters:
        raise ValueError("Actual live model or parameters differ from frozen config")
    for name, digest in manifest["environment"]["images"].items():
        if observed.get("images", {}).get(name) != digest:
            raise ValueError("Actual Docker image differs from frozen config: " + name)


class Campaign:
    def __init__(self, args, root=None, execute=None):
        self.args = args
        self.root = Path(root or Path(__file__).resolve().parents[1])
        self.execute = execute or subprocess.run
        self.output = Path(args.output).resolve()
        if Path(args.config).suffix != ".json":
            raise ValueError("Use a public JSON config, never .env")
        self.initial_charged = getattr(args, "initial_charged", 0)
        if type(self.initial_charged) is not int or self.initial_charged < 0:
            raise ValueError("Initial charged usage must be nonnegative")
        budget_path = self.output / "budget.json"
        if budget_path.exists():
            budget = load_json(budget_path)
            self.initial_charged = max(self.initial_charged, budget["initial_charged"])
            self.args.token_budget = min(self.args.token_budget, budget["token_budget"])
        self.base = load_json(args.config)
        public_metadata(self.base)
        # Validate transport/host/path before any SSH or provider operation.
        ssh_command(args.ssh_host, args.server_repo, "true", args.ssh_config)
        self.configs = {policy: pair_config(self.base, policy, args.model) for policy in POLICIES}
        self.all_paths = ([self.output / (policy + ".jsonl") for policy in POLICIES]
                          + [self.pilot_path(policy, task) for policy in POLICIES for task in PILOT_TASKS])

    def pilot_path(self, policy, task):
        return self.output / "pilot" / (policy + "-" + task + ".jsonl")

    def remote(self, command):
        result = self.execute(ssh_command(self.args.ssh_host, self.args.server_repo, command, self.args.ssh_config),
                              capture_output=True, text=True, timeout=180, check=False)
        if result.returncode:
            raise RuntimeError("Remote preparation failed; inspect SSH/Compose locally (exit " + str(result.returncode) + ")")
        return result.stdout

    def probe(self):
        value = json.loads(self.remote("python3 -c " + shlex.quote(PROBE_SCRIPT)))
        public_metadata(value)
        grader = self.execute(["docker", "image", "inspect", "--format", "{{.Id}}", "project-a-sandbox:cp1"],
                              capture_output=True, text=True, timeout=15, check=False)
        if grader.returncode:
            raise RuntimeError("Prepare the local Docker grading image before the campaign")
        value["images"]["grader"] = grader.stdout.strip()
        return value

    def manifests(self):
        values = []
        for policy in POLICIES:
            path = self.output / "manifests" / (policy + ".json")
            if path.exists():
                manifest = validate_manifest(load_json(path))
                verify_snapshot(manifest, self.root)
                for key, value in self.configs[policy].items():
                    if manifest.get(key) != value:
                        raise ValueError("Existing manifest differs from config; choose a new campaign directory")
            else:
                manifest = freeze_manifest(self.root, self.configs[policy])
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("x", encoding="utf-8") as file:
                    json.dump(manifest, file, ensure_ascii=False, indent=2)
                    file.write("\n")
            values.append(manifest)
        validate_manifests(values)
        return values

    def benchmark(self, policy, manifest, task=None):
        pilot = task is not None
        path = self.pilot_path(policy, task) if pilot else self.output / (policy + ".jsonl")
        if pilot and path.is_file() and path.stat().st_size:
            rows = load_records([path])
            if len(rows) != 1 or rows[0].get("task") != task or rows[0].get("repeat") != 1:
                raise ValueError("Existing pilot is ambiguous; reconcile it instead of rerunning")
            return 0 if rows[0].get("pass") else 1
        if not pilot and path.is_file() and path.stat().st_size:
            rows = load_records([path])
            from scripts.cp3_experiment import validate_record_manifest
            from scripts.summarize_benchmark import validate_records
            validate_records(rows, set(manifest["tasks"]), manifest["repeats"], [manifest["pair_label"]])
            for row in rows:
                validate_record_manifest(row, manifest)
            if len(rows) == len(manifest["tasks"]) * manifest["repeats"]:
                return 0 if all(row["pass"] for row in rows) else 1
        budget = invocation_budget(self.args.token_budget - self.initial_charged, self.all_paths, path)
        if budget - charged_file(path) < RESERVE:
            print("Global campaign budget headroom exhausted.", flush=True)
            return 2
        command = [sys.executable, "-m", "scripts.benchmark", "--ssh-host", self.args.ssh_host,
                   "--server-repo", self.args.server_repo, "--root", str(self.output / "workspaces"),
                   "--pair", ("pilot-" if pilot else "") + manifest["pair_label"],
                   "--repeats", "1" if pilot else str(manifest["repeats"]),
                   "--parallel", "1" if pilot else str(manifest["environment"]["parallel"]),
                   "--output", str(path), "--events-output", str(path.with_suffix(".events.jsonl")),
                   "--token-budget", str(budget), "--run-token-reserve", str(RESERVE)]
        if self.args.ssh_config:
            command.extend(["--ssh-config", self.args.ssh_config])
        if pilot:
            command.extend(["--task", task])
        else:
            command.extend(["--manifest", str(self.output / "manifests" / (policy + ".json"))])
            if path.is_file() and path.stat().st_size:
                command.append("--resume")
        result = self.execute(command, cwd=str(self.root), check=False)
        if result.returncode not in (0, 1, 2, 3):
            raise RuntimeError("Benchmark was interrupted; preserve campaign.lock and reconcile in-flight attempts")
        return result.returncode

    def analyze(self):
        manifests = [validate_manifest(load_json(self.output / "manifests" / (policy + ".json"))) for policy in POLICIES]
        paths = [self.output / (policy + ".jsonl") for policy in POLICIES]
        report = analyze(load_records([path for path in paths if path.is_file()]), manifests)
        save_report(self.output / "matrix.json", report)
        (self.output / "matrix.md").write_text(comparison_markdown(report), encoding="utf-8")
        return report

    def run(self):
        if self.args.phase == "analyze":
            report = self.analyze()
            return 0 if report["cp3_coverage_complete"] else 2
        self.output.mkdir(parents=True, exist_ok=True)
        save_report(self.output / "budget.json", {"token_budget": self.args.token_budget,
                                                "initial_charged": self.initial_charged})
        lock = self.output / "campaign.lock"
        try:
            with lock.open("x", encoding="utf-8") as file:
                json.dump({"phase": self.args.phase,
                           "recovery": "If this process died, check remote sessions/processes and paid attempts before removing this lock."}, file)
        except FileExistsError:
            raise ValueError("Campaign lock exists: reconcile any in-flight attempts before manually removing it") from None
        normal_exit = False
        original_policy = None
        try:
            manifests = (self.manifests() if self.args.phase == "run" else
                         [freeze_manifest(self.root, self.configs[policy]) for policy in POLICIES])
            initial = self.probe()
            assert_runtime(initial, manifests[0])
            original_policy = initial["harness"]["policy"]
            if original_policy not in POLICIES:
                raise ValueError("Cannot restore unknown original harness policy")
            status = 0
            for policy, manifest in zip(POLICIES, manifests):
                verify_snapshot(manifest, self.root)
                self.remote(policy_command(policy))
                assert_runtime(self.probe(), manifest, policy)
                tasks = PILOT_TASKS if self.args.phase == "pilot" else (None,)
                for task in tasks:
                    code = self.benchmark(policy, manifest, task)
                    if code in (2, 3):
                        normal_exit = True
                        return code
                    status = max(status, code)  # A failed scored case is retained; continue other pairs.
                verify_snapshot(manifest, self.root)
            if self.args.phase == "run":
                report = self.analyze()
                if not report["cp3_coverage_complete"]:
                    status = 2
            normal_exit = True
            return status
        finally:
            # A killed child can still own active commands. Do not change policy,
            # delete the marker or blindly resume until those effects are audited.
            if normal_exit:
                if original_policy is not None:
                    self.remote(policy_command(original_policy))
                lock.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-host", required=True)
    parser.add_argument("--ssh-config")
    parser.add_argument("--server-repo", required=True)
    parser.add_argument("--config", required=True, help="Public base pair config; never .env")
    parser.add_argument("--output", required=True)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--token-budget", type=int, default=100_000_000)
    parser.add_argument("--initial-charged", type=int, default=0, help="Previously charged manual pilot tokens included in the global budget")
    parser.add_argument("--phase", choices=("pilot", "run", "analyze"), required=True)
    args = parser.parse_args()
    if not RESERVE <= args.token_budget <= 100_000_000:
        parser.error("Campaign token budget must be between the per-run reserve and the authorized 100 million upper bound")
    try:
        return Campaign(args).run()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
