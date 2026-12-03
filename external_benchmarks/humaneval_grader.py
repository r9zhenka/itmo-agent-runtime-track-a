"""Official EvalPlus in disposable Docker; host/offline imports are stdlib-only.

The oracle and candidate share a checker container under official EvalPlus.
This is not a tamper-proof oracle. Hidden inputs are grader-only during generation;
no API keys, Docker socket, host source tree or network enter the checker.
"""
import argparse
import contextlib
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import tempfile
import time
import uuid
from urllib.parse import quote

if __package__:
    from .humaneval_data import (EVALPLUS_VERSION, FULL_COUNT, JSONL_SHA256, load_dataset,
                                parse_dataset, pilot_task_ids, read_dataset_bytes, sha256, task_number, unique_object, invalid_constant)
else:  # Docker entrypoint; only this installed trusted module directory is used.
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from humaneval_data import (EVALPLUS_VERSION, FULL_COUNT, JSONL_SHA256, load_dataset,
                               parse_dataset, pilot_task_ids, read_dataset_bytes, sha256, task_number, unique_object, invalid_constant)

MAX_SOURCE_BYTES = 65536
GRADER_PROFILE_VERSION = "evalplus-container-v2-fsize256m"


def worker():
    """Runs only inside the resource-bounded grader image, never on the host."""
    if os.getuid() == 0:
        raise ValueError("EvalPlus checker must run non-root")
    request = json.loads(Path("/input/request.json").read_text())
    data = read_dataset_bytes("/trusted/humaneval.jsonl")
    if sha256(data) != JSONL_SHA256 or request["dataset_sha256"] != JSONL_SHA256:
        raise ValueError("Unpinned checker dataset")
    problems = parse_dataset(data)
    task = problems[request["task_id"]]
    if importlib.metadata.version("evalplus") != EVALPLUS_VERSION:
        raise ValueError("Unpinned EvalPlus package")
    # Canonical code and candidates execute only inside this checker container.
    # Per-task groundtruth avoids recomputing the other163 reference solutions.
    with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        from evalplus.evaluate import get_groundtruth, check_correctness
        oracle = get_groundtruth({task["task_id"]: task},
                                 hashlib.sha256((JSONL_SHA256 + task["task_id"]).encode()).hexdigest(), [])
        actual = check_correctness("humaneval", 0, task, request["source"], oracle[task["task_id"]],
                                   base_only=False, fast_check=False, identifier=request["nonce"])
    record = {"task_id": task["task_id"], "nonce": request["nonce"], "evalplus_version": EVALPLUS_VERSION,
              "source_sha256": sha256(request["source"].encode())}
    for part in ("base", "plus"):
        status, detail = actual[part]
        detail = [bool(value) for value in detail]
        record[part + "_status"] = status
        record[part + "_checked"] = len(detail)
        record[part + "_expected"] = len(task[part + "_input"])
        record[part + "_pass"] = status == "pass" and len(detail) == len(task[part + "_input"]) and all(detail)
    print(json.dumps(record, allow_nan=False))


class HumanEvalGrader:
    def __init__(self, image="project-a-evalplus:0.3.1", engine=None, wall_timeout=120):
        if type(wall_timeout) not in (int, float) or not 0 < wall_timeout <= 600:
            raise ValueError("Invalid grader wall timeout")
        if engine is None:
            from runtime.docker_engine import Docker
            engine = Docker()
        self.image, self.engine, self.wall_timeout = image, engine, wall_timeout

    def config(self, image, dataset, request, instance):
        return {"Image": image, "Cmd": [], "WorkingDir": "/tmp", "User": "1000:1000", "Tty": False,
                "Env": ["PATH=/usr/local/bin:/usr/bin:/bin", "HOME=/tmp", "XDG_CACHE_HOME=/tmp/cache",
                        "PYTHONDONTWRITEBYTECODE=1", "PYTHONUNBUFFERED=1", "OPENBLAS_NUM_THREADS=1",
                        "OMP_NUM_THREADS=1"],
                "Labels": {"project-a.instance": instance, "project-a.external-grader": "humanevalplus"},
                "HostConfig": {"NetworkMode": "none", "ReadonlyRootfs": True, "CapDrop": ["ALL"],
                    "SecurityOpt": ["no-new-privileges:true"], "Memory": 1073741824, "MemorySwap": 1073741824,
                    "NanoCpus": 1_000_000_000, "PidsLimit": 64, "Init": True,
                    "Ulimits": [{"Name": "nofile", "Soft": 128, "Hard": 128},
                                {"Name": "fsize", "Soft": 268435456, "Hard": 268435456}],
                    "Tmpfs": {"/tmp": "rw,nosuid,nodev,noexec,size=256m,mode=1777"},
                    "Mounts": [{"Type": "bind", "Source": str(dataset), "Target": "/trusted/humaneval.jsonl", "ReadOnly": True},
                               {"Type": "bind", "Source": str(request), "Target": "/input", "ReadOnly": True}],
                    "LogConfig": {"Type": "json-file", "Config": {"max-size": "1m", "max-file": "1"}}}}

    def grade(self, dataset_path, candidates, *, task_ids=None):
        data = read_dataset_bytes(dataset_path)
        if sha256(data) != JSONL_SHA256:
            raise ValueError("Grading requires the pinned full official HumanEval+ JSONL")
        tasks = parse_dataset(data)
        supplied = {}
        for candidate in candidates:
            if not isinstance(candidate, dict) or set(candidate) != {"task_id", "source"}:
                raise ValueError("Candidate records require exactly task_id and source")
            identifier, source = candidate["task_id"], candidate["source"]
            task_number(identifier)
            if identifier not in tasks or identifier in supplied or not isinstance(source, str) or len(source.encode()) > MAX_SOURCE_BYTES:
                raise ValueError("Unknown/duplicate candidate ID or invalid source")
            supplied[identifier] = source
        if task_ids is None:
            if not supplied:
                raise ValueError("Explicit task_ids required for missing candidates")
            selected = sorted(supplied, key=task_number)
        else:
            selected = list(task_ids)
            if not selected or len(set(selected)) != len(selected) or any(identifier not in tasks for identifier in selected):
                raise ValueError("Invalid selected task IDs")
            if set(supplied) - set(selected):
                raise ValueError("Candidates outside explicitly selected tasks")
            selected.sort(key=task_number)
        image = self.image
        if any(supplied.get(identifier, "").strip() for identifier in selected):
            self.engine.ping()
            image = self.engine.request("GET", "/images/" + quote(self.image, safe="") + "/json")["Id"]
        results = []
        with tempfile.TemporaryDirectory(prefix="humaneval-grader-") as temporary:
            root = Path(temporary)
            snapshot = root / "dataset.jsonl"
            snapshot.write_bytes(data)
            snapshot.chmod(0o444)
            for index, identifier in enumerate(selected):
                started, cid, instance = time.monotonic(), None, None
                task, source = tasks[identifier], supplied.get(identifier, "")
                record = {"task_id": identifier, "pass": False, "base_pass": False, "plus_pass": False,
                          "base_status": "not_evaluated", "plus_status": "not_evaluated",
                          "base_expected": len(task["base_input"]), "plus_expected": len(task["plus_input"]),
                          "base_checked": None, "plus_checked": None, "source_sha256": sha256(source.encode()), "error": None}
                try:
                    if not source.strip():
                        record["error"] = {"kind": "missing_candidate", "message": "No generated source for selected task"}
                        continue
                    directory = root / str(index)
                    directory.mkdir(mode=0o755)
                    directory.chmod(0o755)
                    request = {"task_id": identifier, "source": source, "nonce": uuid.uuid4().hex,
                               "dataset_sha256": JSONL_SHA256}
                    path = directory / "request.json"
                    path.write_text(json.dumps(request))
                    path.chmod(0o444)
                    instance = "humaneval-" + uuid.uuid4().hex
                    cid = self.engine.create(self.config(image, snapshot, directory, instance))
                    self.engine.start(cid)
                    while True:
                        if time.monotonic() - started > self.wall_timeout:
                            raise TimeoutError("EvalPlus container exceeded wall timeout")
                        state = self.engine.inspect(cid)
                        if time.monotonic() - started > self.wall_timeout:
                            raise TimeoutError("EvalPlus container exceeded wall timeout")
                        if not state["Running"]:
                            break
                        time.sleep(0.02)
                    logs = self.engine.logs(cid)
                    if time.monotonic() - started > self.wall_timeout:
                        raise TimeoutError("EvalPlus container exceeded wall timeout")
                    if state["ExitCode"] != 0 or state.get("OOMKilled"):
                        raise ValueError("EvalPlus checker process failed or exceeded memory")
                    if logs.get("truncated"):
                        raise ValueError("EvalPlus checker logs exceeded bound")
                    actual = json.loads(logs["stdout"], object_pairs_hook=unique_object, parse_constant=invalid_constant)
                    expected_keys = {"task_id", "nonce", "evalplus_version", "source_sha256"} | {
                        part + suffix for part in ("base", "plus") for suffix in ("_status", "_checked", "_expected", "_pass")}
                    if (not isinstance(actual, dict) or set(actual) != expected_keys or actual["task_id"] != identifier
                            or actual["nonce"] != request["nonce"] or actual["evalplus_version"] != EVALPLUS_VERSION
                            or actual["source_sha256"] != record["source_sha256"]):
                        raise ValueError("Invalid or mismatched EvalPlus response")
                    for part in ("base", "plus"):
                        n, checked, passed, status = (actual[part + "_expected"], actual[part + "_checked"],
                                                       actual[part + "_pass"], actual[part + "_status"])
                        if (type(n) is not int or n != record[part + "_expected"] or type(checked) is not int
                                or not 0 <= checked <= n or type(passed) is not bool
                                or status not in ("pass", "fail", "timeout")
                                or passed != (status == "pass" and checked == n)):
                            raise ValueError("Incomplete or malformed EvalPlus criterion")
                        record.update({part + suffix: actual[part + suffix] for suffix in ("_status", "_checked", "_pass")})
                    record["pass"] = record["base_pass"] and record["plus_pass"]
                except Exception as exc:
                    record["error"] = {"kind": "timeout" if isinstance(exc, TimeoutError) else "grader",
                                       "message": str(exc)[:300]}
                    record["pass"] = False
                finally:
                    if instance is not None:
                        try:
                            if cid is not None:
                                self.engine.remove(cid)
                            else:
                                # A failed create RPC can hide an actual container.
                                self.engine.cleanup(instance)
                        except Exception:
                            try:
                                self.engine.cleanup(instance)
                            except Exception:
                                pass
                            record["error"] = {"kind": "cleanup", "message": "Grader container cleanup failed"}
                            record["pass"] = False
                    record["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
                    results.append(record)
        passed = sum(record["pass"] for record in results)
        return {"checker": "evalplus", "evalplus_version": EVALPLUS_VERSION, "dataset_sha256": JSONL_SHA256,
                "dataset_total": FULL_COUNT, "selected_task_ids": selected, "grader_profile": GRADER_PROFILE_VERSION,
                "scope": "full" if len(selected) == FULL_COUNT else "pilot" if selected == pilot_task_ids(tasks) else "subset",
                "image_id": image, "base_passed": sum(record["base_pass"] and not record["error"] for record in results),
                "plus_passed": passed, "passed": passed, "results": results,
                "oracle_boundary": "Official oracle and candidate share checker container; not tamper-proof",
                "limits": {"wall_timeout_s": self.wall_timeout, "memory_bytes": 1073741824, "cpu_nano": 1000000000,
                           "pids": 64, "tmpfs_bytes": 268435456, "file_bytes": 268435456, "network": "none"}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    if not args.worker:
        parser.error("Use HumanEvalGrader from the trusted host; --worker is container-only")
    worker()
