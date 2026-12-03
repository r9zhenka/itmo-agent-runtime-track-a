"""Regrade archived fixed candidates with official EvalPlus, without model calls.

This produces a NEW checker report. It never changes campaign journal/results,
reruns generation, imports candidates on the host, or recovers missing responses.
The adjacent independent auditor validates the complete original journal first.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError('Unsafe archive file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit or len(data) != info.st_size:
            raise ValueError('Archive file changed or exceeds bound')
        return data
    finally:
        os.close(fd)


def load_auditor():
    path = Path(__file__).with_name('audit_pilot.py')
    spec = importlib.util.spec_from_file_location('humaneval_saved_candidate_auditor', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inputs(args):
    if args.output.exists() or args.output.is_symlink():
        raise ValueError('Output already exists; refuse unnecessary repeat grading')
    auditor = load_auditor()
    audited = auditor.audit(args.campaign, source_root=args.source_root, require_complete=True)
    manifest_raw = read(args.campaign / 'manifest.json', 1_048_576)
    summary_raw = read(args.campaign / 'summary.json', 16_777_216)
    journal_raw = read(args.campaign / 'events.jsonl', 67_108_864)
    if (digest(manifest_raw) != audited['manifest_file_sha256']
            or digest(summary_raw) != audited['summary']['sha256']
            or digest(journal_raw) != audited['snapshot']['sha256']):
        raise ValueError('Original campaign changed since independent validation')
    manifest, summary = auditor.decode(manifest_raw), auditor.decode(summary_raw)
    rows = [row for row in summary['attempts'] if row['mode'] == args.mode]
    if len(rows) != 20 or {row['task'] for row in rows} != set(manifest['task_ids']):
        raise ValueError('Require complete frozen 20-task mode')
    candidates = []
    for row in rows:
        descriptor, source = row['candidate'], ''
        if descriptor is not None:
            sha = descriptor['sha256']
            if not isinstance(sha, str) or not re.fullmatch('[0-9a-f]{64}', sha) or descriptor['path'] != sha + '.py':
                raise ValueError('Unsafe candidate artifact identity')
            raw = read(args.campaign / 'candidates' / descriptor['path'], 65_536)
            if digest(raw) != sha or len(raw) != descriptor['bytes']:
                raise ValueError('Archived candidate changed')
            source = raw.decode('utf-8')
        candidates.append({'task_id': row['task'], 'source': source})
    return manifest, audited, candidates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign', required=True, type=Path)
    parser.add_argument('--dataset', required=True, type=Path)
    parser.add_argument('--mode', required=True, choices=('one-shot', 'plan-execute'))
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--image', default='project-a-evalplus:0.3.1')
    args = parser.parse_args()
    manifest, audited, candidates = inputs(args)
    # Reserve output exclusively BEFORE expensive Docker work. On interruption
    # an empty file is explicit incomplete evidence; never silently regrade it.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        sys.path.insert(0, str(args.source_root.resolve()))
        from external_benchmarks.humaneval_grader import HumanEvalGrader
        result = HumanEvalGrader(image=args.image).grade(args.dataset, candidates, task_ids=manifest['task_ids'])
        result.update(mode=args.mode, original_manifest_fingerprint=manifest['manifest_fingerprint'],
                      original_grader_image=manifest['settings']['grader_image'], live_model_calls=0,
                      original_journal_sha256=audited['snapshot']['sha256'],
                      original_summary_sha256=audited['summary']['sha256'],
                      independent_auditor_sha256=audited['auditor_code_sha256'],
                      regrade_helper_sha256=digest(read(Path(__file__), 1_048_576)),
                      checked_at=datetime.now(timezone.utc).isoformat(),
                      scope='Fresh official code regrading of archived 20 candidates; not regeneration/reproduction of provider failures')
        with os.fdopen(fd, 'w', closefd=False) as stream:
            json.dump(result, stream, indent=2, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    print(json.dumps({'mode': args.mode, 'base_passed': result['base_passed'],
                      'plus_passed': result['plus_passed'], 'live_model_calls': 0}))


if __name__ == '__main__':
    main()
