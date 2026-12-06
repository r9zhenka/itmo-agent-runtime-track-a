"""Fresh BAF recovery phase for the EXACT 62 untouched parent-tail slots.

Completed pilot72 and stopped-parent100 outcomes remain sealed in their original
phases. plan probes metadata only; run requires --execute-live. There is no grant
or retry operation, and no old campaign/source/VM deployment is modified.
"""
import argparse
import copy
import hashlib
import json
import os
import stat
from pathlib import Path
import platform

from external_benchmarks.campaign import CampaignError, fingerprint, unique_object
from external_benchmarks.full_planning_campaign import FullPlanningCampaign
from external_benchmarks.recovery_planning_campaign import (
    RecoveryPlanningCampaign, make_manifest, verify_sealed_refs)
from scripts import planning_experiment as pilot
from scripts.full_planning_experiment import task_data

ROOT = Path(__file__).resolve().parents[1]
PHASE = 'planning-recovery-ab-v1'
MODEL = pilot.MODEL
NATIVE_CAP = 4_484_650
TOTAL_CAP = 9_000_000
PROXY_CONTAINER = '9fade1bfa0ab86b4c0a71afd75c82e2df403505a0d25ef1e5e256941ec297f9f'
PARENT_FINGERPRINT = '9e0bb27195ba500ecbdb631a665b55ad34b7fdecbdf95fe2e7b3beb4c0d8448d'


def read_public(path, limit=1048576):
    path = Path(path).absolute()
    if not path.is_relative_to(ROOT) or any(parent.is_symlink() for parent in (path, *path.parents)
                                           if parent.is_relative_to(ROOT)):
        raise CampaignError('Recovery metadata must be a nonsymlink public path in this checkout')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise CampaignError('Recovery metadata must be bounded single-link regular data')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(before.st_size + 1)
        after = os.fstat(fd)
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
        if len(raw) != before.st_size or any(getattr(before, name) != getattr(after, name) for name in fields):
            raise CampaignError('Recovery metadata changed while reading')
        return raw
    finally:
        os.close(fd)


def public_json(raw):
    return json.loads(raw, object_pairs_hook=unique_object,
                      parse_constant=lambda _: (_ for _ in ()).throw(CampaignError('Nonfinite recovery metadata')))


def load_manifest(campaign):
    return RecoveryPlanningCampaign.validate_manifest(public_json(read_public(Path(campaign) / 'manifest.json')))


def load_parent(path):
    path = Path(path).absolute()
    if path != ROOT / 'docs/evidence/planning-recovery/stop100':
        raise CampaignError('Use the NEW sealed stop100 archive, never the original mutable campaign')
    manifest = FullPlanningCampaign.validate_manifest(public_json(read_public(path / 'manifest.json')))
    if manifest['manifest_fingerprint'] != PARENT_FINGERPRINT or manifest['settings']['benchmark'] != 'baf':
        raise CampaignError('Recovery must bind the original BAF parent, never a regenerated campaign')
    return manifest


def sealed_binding(args, settings):
    from external_benchmarks.recovery_planning_campaign import recovery_compatibility
    parent = load_parent(args.parent_campaign)
    if args.pilot_campaign != ROOT / 'docs/evidence/planning-v2/baf':
        raise CampaignError('Use the committed original pilot archive')
    raw = read_public(args.parent_campaign / 'export.json', 4 * 1048576)
    export = public_json(raw)
    if export.get('seal_complete') is not True or export.get('closed_started') != 100:
        raise CampaignError('Stop100 must have a complete closed-prefix seal')
    compatibility = recovery_compatibility(parent, settings)
    pilot_ref = copy.deepcopy(parent['settings']['reuse_refs'][0])
    pilot_ref.update(kind='pilot', phase='planning-ab-v1')
    stop_ref = copy.deepcopy(export['stop_ref_base'])
    stop_ref['export_sha256'] = hashlib.sha256(raw).hexdigest()
    for ref in (pilot_ref, stop_ref):
        ref.update(compatibility=compatibility, compatibility_sha256=fingerprint(compatibility))
    return {'parent_ref': export['parent_ref'], 'reuse_refs': [pilot_ref, stop_ref]}


def current_settings(parent, args, tasks, observed, sandbox_image, grader_image):
    if (args.benchmark != 'baf' or args.seed != 42 or args.model != MODEL
            or type(args.token_budget) is not int or args.token_budget != NATIVE_CAP):
        raise CampaignError('Recovery freezes BAF, seed42, exact model and native cap4484650; no grant command')
    if observed.get('container_id') != PROXY_CONTAINER:
        raise CampaignError('Recovery proxy container differs from the explicitly recorded replacement')
    hashes = pilot.source_hashes()
    if len(hashes) != 109:
        raise CampaignError('Recovery requires the complete 109-file execution source inventory')
    fixtures = pilot.fixture_metadata('baf', tasks)
    checker = {name: sha for name, sha in hashes.items() if name.startswith('baf/') or name in (
        'external_benchmarks/humaneval_grader.py', 'external_benchmarks/humaneval_data.py', 'runtime/code_worker.py')}
    settings = copy.deepcopy(parent['settings'])
    settings.update(source_sha256=hashes, source_fingerprint=fingerprint(hashes),
        fixtures=fixtures, fixture_fingerprint=fingerprint(fixtures),
        checker_source_sha256=checker, checker_fingerprint=fingerprint(checker),
        model_proxy=observed, sandbox_image=sandbox_image, grader_image=grader_image,
        sandbox_profile=pilot.sandbox_profile(sandbox_image), grader_profile=pilot.grader_profile(grader_image),
        controller_python=platform.python_version(), controller_system=platform.system(),
        controller_kernel=platform.release(), controller_architecture=platform.machine(),
        comparison_scope='Exact 62 never-started parent-tail slots; separate sealed pilot72 + stop100 + recovery phase, not uniform fresh generation',
        stop_policy='Budget denial, cleanup failure, source drift, unsent service preflight or controller failure stops this phase for review; no retries or grants')
    return settings


def public_manifest(args, tasks, observed, sandbox_image, grader_image):
    parent = load_parent(args.parent_campaign)
    settings = current_settings(parent, args, tasks, observed, sandbox_image, grader_image)
    binding = sealed_binding(args, settings)
    manifest = make_manifest(parent, settings, binding, campaign_id=args.campaign.name)
    verify_sealed_refs(manifest, source_root=ROOT)
    return manifest


def assert_batch_state(campaign, manifest):
    summary_path = Path(campaign) / 'summary.json'
    if not summary_path.exists():
        journal = Path(campaign) / 'events.jsonl'
        if journal.exists() and read_public(journal, 64 * 1048576):
            raise CampaignError('Prior admissions without a summary require review; never infer safe continuation')
        return
    summary = public_json(read_public(summary_path, 64 * 1048576))
    if summary.get('phase') != PHASE or summary.get('manifest_fingerprint') != manifest['manifest_fingerprint']:
        raise CampaignError('Existing recovery summary differs from the frozen manifest')
    reason = summary.get('stop_reason')
    if reason not in (None, 'requested_batch_complete'):
        raise CampaignError('Recovery is stopped for review; no automatic resume, grant or retry: ' + str(reason))


def run(args, tasks, proxy, manifest):
    if (args.campaign / 'manifest.json').exists() and load_manifest(args.campaign) != manifest:
        raise CampaignError('Existing recovery campaign differs from reconstructed source, profile or sealed inputs')
    verify_sealed_refs(manifest, source_root=ROOT)
    pilot.verify_snapshot(manifest)
    assert_batch_state(args.campaign, manifest)
    return pilot.run(args, tasks, proxy, manifest, campaign_type=RecoveryPlanningCampaign)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    sub = result.add_subparsers(dest='action', required=True)
    for action in ('plan', 'run'):
        command = sub.add_parser(action)
        command.add_argument('--campaign', type=Path, required=True)
        command.add_argument('--parent-campaign', type=Path, required=True)
        command.add_argument('--pilot-campaign', type=Path, default=Path('docs/evidence/planning-v2/baf'))
        command.add_argument('--benchmark', choices=('baf',), default='baf')
        command.add_argument('--token-budget', type=int, default=NATIVE_CAP, help='Fixed remaining native allowance, excluding sealed old charges')
        command.add_argument('--seed', type=int, default=42)
        command.add_argument('--model', default=MODEL)
        command.add_argument('--dataset', type=Path, default=Path('.runtime/unused-baf-dataset'))
        command.add_argument('--ssh-host', default='project-a-ubuntu')
        command.add_argument('--ssh-config', default=str(Path.home() / '.ssh/config'))
        command.add_argument('--project', default='project-a-cp1')
        command.add_argument('--sandbox-image', default=pilot.SANDBOX_IMAGE)
        command.add_argument('--grader-image', default=pilot.GRADER_IMAGE)
        if action == 'run':
            command.add_argument('--execute-live', action='store_true', required=True)
            command.add_argument('--max-new-solutions', type=int, choices=(1, 2), default=2)
    sub.add_parser('summarize').add_argument('--campaign', type=Path, required=True)
    return result


def main(argv=None):
    command = parser()
    args = command.parse_args(argv)
    args.campaign = args.campaign.absolute()
    if args.campaign.resolve() != args.campaign or not args.campaign.is_relative_to(ROOT):
        command.error('Recovery campaign must be a nonsymlink path in this NEW checkout')
    if args.action == 'summarize':
        manifest = load_manifest(args.campaign)
        path = args.campaign / 'summary.json'
        reason = public_json(read_public(path, 64 * 1048576)).get('stop_reason') if path.exists() else None
        with RecoveryPlanningCampaign(args.campaign, manifest) as campaign:
            print(json.dumps(pilot.write_summary(campaign, stop_reason=reason), indent=2))
        return
    if args.seed != 42 or args.model != MODEL or args.token_budget != NATIVE_CAP:
        command.error('Recovery fixes seed42/exact DeepSeek/native4484650; no budget increases')
    args.parent_campaign = args.parent_campaign.absolute()
    args.pilot_campaign = args.pilot_campaign.absolute()
    tasks = task_data('baf', None)  # Full public fixtures only; graders/oracles stay out of prompts.
    proxy, observed = pilot.model_proxy(args)
    manifest = public_manifest(args, tasks, observed, pilot.image_id(args.sandbox_image), pilot.image_id(args.grader_image))
    if args.action == 'plan':
        if (args.campaign / 'manifest.json').exists() and load_manifest(args.campaign) != manifest:
            raise CampaignError('Existing recovery manifest differs')
        with RecoveryPlanningCampaign(args.campaign, manifest) as campaign:
            print(json.dumps({'manifest': campaign.manifest, 'planned_schedule': pilot.schedule(manifest),
                              'budget': campaign.budget(), 'scope': 'Metadata probes only; no model completions'}, indent=2))
        return
    result = run(args, tasks, proxy, manifest)
    if result.get('stop_reason') in ('budget_stop', 'cleanup_failed', 'service_preflight_failed'):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
