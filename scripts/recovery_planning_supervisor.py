"""Fail-closed sequential two-attempt BAF recovery batches; no retries/grants.

This supervises only the NEW 62-slot recovery phase. Existing sealed pilot72 and
stop100 results are verified as data and never become new model admissions.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from external_benchmarks.recovery_planning_campaign import verify_sealed_refs
from scripts import planning_experiment as pilot
from scripts.recovery_planning_experiment import ROOT, PHASE, NATIVE_CAP, load_manifest, read_public, public_json
from scripts.full_planning_supervisor import compact


def classify_batch(code, summary):
    if summary is None:
        return 'summary_missing'
    reason = summary.get('stop_reason')
    if code == 2 and reason == 'budget_stop':
        return 'recovery_complete' if summary.get('complete') is True else 'budget_stopped'
    if code != 0:
        return 'controller_failed'
    if reason not in (None, 'requested_batch_complete'):
        return 'halted_for_review'
    if summary.get('complete') is True:
        return 'recovery_complete'
    return 'continue' if reason == 'requested_batch_complete' else 'halted_for_review'


def child_arguments(campaign, manifest, args):
    settings = manifest['settings']
    return [sys.executable, '-B', '-m', 'scripts.recovery_planning_experiment', 'run', '--execute-live',
        '--campaign', str(campaign), '--parent-campaign', str(ROOT / settings['parent_ref']['archive_root']),
        '--pilot-campaign', str(ROOT / settings['reuse_refs'][0]['archive_root']),
        '--benchmark', 'baf', '--token-budget', str(NATIVE_CAP), '--seed', '42',
        '--sandbox-image', settings['sandbox_image'], '--grader-image', settings['grader_image'],
        '--ssh-host', args.ssh_host, '--ssh-config', str(args.ssh_config), '--project', args.project,
        '--max-new-solutions', str(args.batch_size)]


def write_state(path, **fields):
    value = {'supervisor_pid': os.getpid(), 'updated_at_utc': datetime.now(timezone.utc).isoformat(), **fields}
    pilot._atomic_json(path, value)
    print(json.dumps(value, allow_nan=False), flush=True)


def read_summary(campaign):
    path = campaign / 'summary.json'
    return public_json(read_public(path, 64 * 1048576)) if path.exists() else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-live', action='store_true', required=True)
    parser.add_argument('--campaign', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path, default=Path('.runtime/planning-recovery'))
    parser.add_argument('--batch-size', type=int, choices=(1, 2), default=2)
    parser.add_argument('--ssh-host', default='project-a-ubuntu')
    parser.add_argument('--ssh-config', type=Path, default=Path.home() / '.ssh/config')
    parser.add_argument('--project', default='project-a-cp1')
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    args.campaign = args.campaign.absolute(); args.state_dir = args.state_dir.absolute()
    args.ssh_config = args.ssh_config.absolute()
    if any(not path.is_relative_to(ROOT) or path.resolve() != path for path in (args.campaign, args.state_dir)):
        parser.error('Recovery campaign/state must be nonsymlink paths in the NEW checkout')
    args.state_dir.mkdir(parents=True, exist_ok=True)
    status = args.state_dir / 'status.json'
    with (args.state_dir / 'supervisor.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if status.exists():
            inherited = public_json(read_public(status, 1048576))
            if inherited.get('status') not in ('stopped_between_batches', 'recovery_complete'):
                write_state(status, status='halted_for_review', reason='Inherited supervisor state needs explicit administrative review; no automatic child retry')
                return 1
        manifest = load_manifest(args.campaign)
        while True:
            # Verified again before every child. The child repeats this and
            # compares newly observed model/image/resource metadata to manifest.
            try:
                pilot.verify_snapshot(manifest)
                verify_sealed_refs(manifest, source_root=ROOT)
                previous = read_summary(args.campaign)
            except (ValueError, OSError, KeyError, TypeError):
                write_state(status, status='halted_for_review', reason='Frozen source, sealed archive or summary preflight failed')
                return 1
            if previous is not None:
                if (previous.get('phase') != PHASE or previous.get('manifest_fingerprint') != manifest['manifest_fingerprint']
                        or previous.get('planned_solutions') != 62):
                    write_state(status, status='summary_identity_mismatch'); return 1
                reason = previous.get('stop_reason')
                if previous.get('complete') is True and reason in (None, 'requested_batch_complete', 'budget_stop'):
                    write_state(status, status='recovery_complete', summary=compact(previous)); return 0
                if reason not in (None, 'requested_batch_complete'):
                    write_state(status, status='budget_stopped' if reason == 'budget_stop' else 'halted_for_review',
                                summary=compact(previous), next_action='Inspect preserved evidence; no automatic retries or grants')
                    return 2 if reason == 'budget_stop' else 1
            if (args.state_dir / 'stop-between-batches').exists():
                write_state(status, status='stopped_between_batches', summary=compact(previous)); return 0
            log = args.state_dir / ('baf-' + str(time.time_ns()) + '.log')
            with log.open('x') as output:
                child = subprocess.Popen(child_arguments(args.campaign, manifest, args), cwd=ROOT,
                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                    env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
                write_state(status, status='running', child_pid=child.pid, log=str(log), previous_summary=compact(previous))
                code = child.wait()
            current = read_summary(args.campaign)
            if current is not None and (current.get('phase') != PHASE
                    or current.get('manifest_fingerprint') != manifest['manifest_fingerprint']
                    or current.get('planned_solutions') != 62):
                write_state(status, status='summary_identity_mismatch', child_exit=code, log=str(log))
                return 1
            outcome = classify_batch(code, current)
            if outcome == 'continue':
                continue
            write_state(status, status=outcome, child_exit=code, log=str(log), summary=compact(current),
                        next_action=None if outcome == 'recovery_complete' else 'Inspect preserved evidence; no automatic retries or grants')
            return 0 if outcome == 'recovery_complete' else 2 if outcome == 'budget_stopped' else 1


if __name__ == '__main__':
    raise SystemExit(main())
