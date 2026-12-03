"""Pinned official HumanEval+ importer. Never imports or executes task code."""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import urllib.request

DATASET_VERSION = "v0.1.10"
EVALPLUS_VERSION = "0.3.1"
DATASET_URL = "https://github.com/evalplus/humanevalplus_release/releases/download/v0.1.10/HumanEvalPlus.jsonl.gz"
GZIP_SHA256 = "272720b90ac375502c8ed23cd791c2a93dfb22a911641a494da74a426c09f101"
JSONL_SHA256 = "42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f"
FULL_COUNT = 164
TASK_FIELDS = ("task_id", "prompt", "entry_point", "canonical_solution", "base_input", "plus_input", "atol", "contract")
MAX_DATASET_BYTES = 16 * 1024 * 1024


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key")
        value[key] = item
    return value


def invalid_constant(value):
    raise ValueError("Non-finite JSON constant")


def task_number(identifier):
    if not isinstance(identifier, str) or not re.fullmatch(r"HumanEval/(0|[1-9][0-9]{0,2})", identifier):
        raise ValueError("Invalid HumanEval task ID")
    number = int(identifier.split("/")[1])
    if not 0 <= number < FULL_COUNT:
        raise ValueError("Unknown HumanEval task ID")
    return number


def read_dataset_bytes(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Dataset must be a single-link regular file")
        with os.fdopen(fd, "rb", closefd=False) as source:
            data = source.read(MAX_DATASET_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_DATASET_BYTES:
        raise ValueError("Dataset exceeds size bound")
    return data


def parse_dataset(data, *, require_full=True):
    if len(data) > MAX_DATASET_BYTES:
        raise ValueError("Dataset exceeds size bound")
    tasks = {}
    for line in data.splitlines():
        if not line.strip():
            continue
        task = json.loads(line, object_pairs_hook=unique_object, parse_constant=invalid_constant)
        if not isinstance(task, dict) or not set(TASK_FIELDS) <= set(task) or set(task) - set(TASK_FIELDS) - {"test"}:
            raise ValueError("Invalid HumanEval+ fields")
        identifier = task["task_id"]
        task_number(identifier)
        if identifier in tasks:
            raise ValueError("Duplicate HumanEval+ task")
        if (any(not isinstance(task[key], str) for key in ("prompt", "entry_point", "canonical_solution", "contract"))
                or not task["prompt"] or not task["canonical_solution"]
                or not task["entry_point"].isidentifier()
                or any(not isinstance(task[key], list) or not task[key]
                       or any(not isinstance(inp, list) for inp in task[key]) for key in ("base_input", "plus_input"))
                or type(task["atol"]) not in (int, float) or not math.isfinite(task["atol"]) or task["atol"] < 0
                or "test" in task and not isinstance(task["test"], str)):
            raise ValueError("Invalid HumanEval+ task values")
        tasks[identifier] = task
    if not tasks or require_full and set(tasks) != {f"HumanEval/{number}" for number in range(FULL_COUNT)}:
        raise ValueError("Require all164 pinned HumanEval+ task IDs" if require_full else "Empty dataset")
    return dict(sorted(tasks.items(), key=lambda item: task_number(item[0])))


def load_dataset(path, *, require_full=True, expected_sha256=None):
    data = read_dataset_bytes(path)
    if expected_sha256 is not None and sha256(data) != expected_sha256:
        raise ValueError("Dataset SHA256 differs from expected provenance")
    return parse_dataset(data, require_full=require_full)


def pilot_task_ids(tasks, count=20, seed=42):
    if type(count) is not int or not 1 <= count <= len(tasks) or type(seed) is not int:
        raise ValueError("Invalid deterministic pilot selection")
    for identifier in tasks:
        task_number(identifier)
    ranked = sorted(tasks, key=lambda identifier: (sha256(f"humanevalplus-pilot-v1:{seed}:{identifier}".encode()), identifier))
    return sorted(ranked[:count], key=task_number)


def prepare_dataset(output_dir):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / "HumanEvalPlus-v0.1.10.jsonl"
    archive = output / "HumanEvalPlus-v0.1.10.jsonl.gz"
    if archive.exists():
        compressed = read_dataset_bytes(archive)
    else:
        with urllib.request.urlopen(DATASET_URL, timeout=30) as response:
            compressed = response.read(MAX_DATASET_BYTES + 1)
    if sha256(compressed) != GZIP_SHA256:
        raise ValueError("Official gzip release hash changed; do not silently upgrade")
    with gzip.GzipFile(fileobj=__import__("io").BytesIO(compressed)) as source:
        data = source.read(MAX_DATASET_BYTES + 1)
    if sha256(data) != JSONL_SHA256:
        raise ValueError("Official decompressed release hash changed")
    tasks = parse_dataset(data)
    for path, payload in ((archive, compressed), (target, data)):
        if path.exists():
            if read_dataset_bytes(path) != payload:
                raise ValueError("Refuse to replace a different dataset artifact")
        else:
            with path.open("xb") as destination:
                destination.write(payload)
            path.chmod(0o444)
    manifest = {"dataset": "HumanEval+", "dataset_version": DATASET_VERSION,
                "evalplus_version": EVALPLUS_VERSION, "source_url": DATASET_URL,
                "gzip_sha256": GZIP_SHA256, "dataset_sha256": JSONL_SHA256,
                "dataset_path": str(target.resolve()), "task_count": FULL_COUNT,
                "required_task_fields": list(TASK_FIELDS), "source_extra_fields": ["test"],
                "full_task_ids": list(tasks), "pilot_task_ids": pilot_task_ids(tasks),
                "pilot_selection": {"count": 20, "seed": 42, "method": "sha256-ranked humanevalplus-pilot-v1:{seed}:{task_id}; numeric output order"}}
    manifest_path = output / "manifest.json"
    encoded = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    if manifest_path.exists() and manifest_path.read_bytes() != encoded:
        raise ValueError("Refuse to replace different dataset manifest")
    if not manifest_path.exists():
        with manifest_path.open("xb") as destination:
            destination.write(encoded)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="results/humaneval-plus/data")
    print(json.dumps(prepare_dataset(parser.parse_args().output_dir), indent=2))
