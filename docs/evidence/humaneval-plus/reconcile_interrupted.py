"""Close ONE verified orphan one-shot attempt as administrative failure, never retry.

Default: validate and emit a read-only plan. --apply also requires an explicit
operator confirmation and recent public process-stop evidence. This script never
calls a provider, SSH, Docker, generated code, or grading. It appends only the
three normal Campaign bookkeeping events, retaining unknown RPC reservation.
Remote process absence is operator evidence, not a cryptographic attestation.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

LIMIT = 64 * 1024 * 1024


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode()


def unique(pairs):
    value = {}
    for key, item in pairs:
        check(key not in value, 'Duplicate JSON field')
        value[key] = item
    return value


def read(path, limit=LIMIT):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
              'Require bounded single-link regular file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(limit + 1)
        check(len(raw) <= limit and len(raw) == info.st_size, 'Input changed or exceeds limit')
        return raw
    finally:
        os.close(fd)


def decode(raw):
    def invalid(_):
        raise ValueError('Nonfinite JSON')
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def save_new(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        raw = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False).encode() + b'\n'
        with os.fdopen(fd, 'wb', closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    directory = os.open(Path(path).parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def source_check(source_root, frozen):
    check(isinstance(frozen, dict) and frozen, 'Missing frozen source hashes')
    for name, expected in frozen.items():
        path = Path(name)
        check(not path.is_absolute() and '..' not in path.parts, 'Unsafe frozen source path')
        current = source_root / path
        check(current.resolve().is_relative_to(source_root), 'Source escaped frozen root')
        check(digest(read(current)) == expected, 'Frozen source bytes differ: ' + name)
    return digest(canonical(frozen))


def local_controllers():
    found = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdecimal() or int(entry.name) == os.getpid():
            continue
        try:
            words = (entry / 'cmdline').read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            raise ValueError('Cannot inspect all local processes; run with adequate read permission') from None
        is_script = any(word == b'scripts.humaneval' or word.endswith(b'/scripts/humaneval.py') for word in words)
        if is_script and b'run' in words:
            found.append(int(entry.name))
    return sorted(found)


def reconcile(args):
    root, source_root = args.campaign.resolve(), args.source_root.resolve()
    check(args.campaign.is_dir() and not args.campaign.is_symlink(), 'Campaign must already be a real directory')
    # No constructor-created files/directories even in the default dry plan.
    for name in ('manifest.json', 'events.jsonl', '.writer.lock'):
        read(root / name)
    check((root / 'candidates').is_dir() and not (root / 'candidates').is_symlink(), 'Missing real candidate directory')
    manifest = decode(read(root / 'manifest.json'))
    check(manifest.get('manifest_fingerprint') == args.expected_manifest_fingerprint, 'Unexpected manifest fingerprint')
    source_fp = source_check(source_root, manifest['settings']['source_sha256'])
    proof_raw = read(args.proof, 1_048_576)
    proof = decode(proof_raw)
    expected = {'campaign_root': str(root), 'manifest_fingerprint': args.expected_manifest_fingerprint,
                'journal_sha256': args.expected_journal_sha256, 'source_fingerprint': source_fp,
                'controller_processes': 0, 'bridge_exec_processes': 0, 'grader_containers': 0}
    check(isinstance(proof, dict), 'Proof must be a JSON object')
    for key, value in expected.items():
        check(type(proof.get(key)) is type(value) and proof[key] == value, 'Process/source proof mismatch: ' + key)
    checked = datetime.fromisoformat(proof['checked_at'].replace('Z', '+00:00'))
    check(checked.tzinfo is not None, 'Proof timestamp needs timezone')
    age = (datetime.now(timezone.utc) - checked).total_seconds()
    check(0 <= age <= 900, 'Process-stop evidence must be fresh (at most 15 minutes)')
    # Import only frozen trusted Campaign code after validating its exact bytes.
    sys.path.insert(0, str(source_root))
    from external_benchmarks.campaign import Campaign, public_data
    public_data(proof)
    applied_path = Path(str(args.receipt) + '.applied.json')
    check(not args.receipt.exists() and not applied_path.exists(), 'Receipt output already exists')
    with Campaign(root, manifest) as campaign:  # exclusive nonblocking flock; full journal replay/validation
        prefix = read(root / 'events.jsonl')
        check(digest(prefix) == args.expected_journal_sha256, 'Journal changed since evidence capture')
        check(not local_controllers(), 'A local paid controller still exists')
        source_check(source_root, manifest['settings']['source_sha256'])
        pending_attempts = [h for h, a in campaign.attempts.items() if a['result'] is None]
        pending_calls = [t for t, c in campaign.calls.items() if c['usage'] is None]
        check(pending_attempts == [args.handle] and pending_calls == [args.ticket], 'Orphan is not the unique unfinished attempt/RPC')
        attempt, call = campaign.attempts[args.handle], campaign.calls[args.ticket]
        check(attempt['mode'] == 'one-shot' and attempt['calls'] == [args.ticket]
              and call['handle'] == args.handle and attempt['grade'] is None,
              'Only one-call one-shot administrative failure is supported')
        check(call['reserve_tokens'] == manifest['settings']['call_reservation'], 'Unexpected frozen reservation')
        check(all(a['result'] is not None and a['grade'] is not None
                  for h, a in campaign.attempts.items() if h != args.handle), 'Other attempts remain unresolved')
        before = campaign.budget()
        result = {'generation_success': False, 'cleanup_ok': True, 'outcome': 'error',
                  'error_kind': 'controller_interrupted', 'administrative_reconciliation': True,
                  'provider_outcome_unknown': True, 'usage_complete': False, 'duration_unknown': True,
                  'model_calls': 1, 'tool_calls': 0}
        grade = {'base_pass': False, 'plus_pass': False, 'passed': False,
                 'error': 'controller_interrupted', 'not_evaluated': True}
        plan = {'checked_at': datetime.now(timezone.utc).isoformat(), 'applied': False,
                'campaign_root': str(root), 'manifest_fingerprint': campaign.manifest['manifest_fingerprint'],
                'source_fingerprint': source_fp, 'proof_path': str(args.proof.resolve()), 'proof_sha256': digest(proof_raw),
                'operator_confirmation': args.confirm_controller_and_bridge_stopped,
                'journal_prefix_sha256': digest(prefix), 'journal_prefix_bytes': len(prefix),
                'journal_prefix_events': len(campaign.events), 'orphan_handle': args.handle,
                'orphan_ticket': args.ticket, 'mode': attempt['mode'], 'task': attempt['task'],
                'reservation_retained': call['reserve_tokens'], 'budget_before': before,
                'never_started_before': len(campaign.remaining()), 'intended_result': result, 'intended_grade': grade,
                'model_calls_issued_by_reconciliation': 0, 'candidate_executed': False,
                'provider_request_retried': False, 'remote_process_absence_is_operator_evidence': True}
        if not args.apply:
            save_new(args.receipt, plan)
            return plan
        check(args.confirm_controller_and_bridge_stopped, '--apply requires --confirm-controller-and-bridge-stopped')
        # Persist immutable public intent BEFORE journal mutation. No API capable
        # of admitting/generating work is called anywhere in this tool.
        save_new(args.receipt, plan)
        campaign.owned_attempts.add(args.handle)
        campaign.owned_calls.add(args.ticket)
        campaign.finish_call(args.ticket, None)  # unknown usage preserves full reservation
        campaign.finish(args.handle, result, None)  # no candidate fabricated/recovered
        campaign.record_grade(args.handle, grade)  # administrative FAIL; no grader execution
        suffix = read(root / 'events.jsonl')
        check(suffix.startswith(prefix), 'Original journal prefix changed')
        check(campaign.budget() == before, 'Administrative failure unexpectedly changed budget')
        check(len(campaign.events) == plan['journal_prefix_events'] + 3, 'Unexpected journal event count')
        receipt = {**plan, 'applied': True, 'journal_after_sha256': digest(suffix),
                   'journal_after_bytes': len(suffix), 'journal_after_events': len(campaign.events),
                   'budget_after': campaign.budget(), 'never_started_after': len(campaign.remaining()),
                   'original_journal_prefix_preserved': True,
                   'appended_types': [e['type'] for e in campaign.events[-3:]]}
        save_new(applied_path, receipt)
        return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign', required=True, type=Path)
    p.add_argument('--source-root', required=True, type=Path)
    p.add_argument('--handle', required=True)
    p.add_argument('--ticket', required=True)
    p.add_argument('--proof', required=True, type=Path)
    p.add_argument('--expected-manifest-fingerprint', required=True)
    p.add_argument('--expected-journal-sha256', required=True)
    p.add_argument('--receipt', required=True, type=Path)
    p.add_argument('--confirm-controller-and-bridge-stopped', action='store_true')
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    try:
        receipt = reconcile(args)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        p.exit(2, str(exc) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
