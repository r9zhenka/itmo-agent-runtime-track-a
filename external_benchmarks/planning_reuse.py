"""Read-only binding of the committed pilot evidence to a full coverage extension.

No generated code, Docker, provider or campaign writer is invoked. Old records
stay in their original phase and are never replayed as new model admissions.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .campaign import CampaignError, canonical, fingerprint, unique_object

ROOT = Path(__file__).resolve().parents[1]
PILOT_SEALS = {'baf': {'audit_sha256': '72d933bff892e6a928e2e5e998895a9651ad09b1d02b4ac22c11cf62c600a377',
         'export_sha256': 'e5486bcdba77292f6b1c7cb30b62053d04c5d1e1ed271cec178c1dc202e23f55',
         'journal_sha256': 'f8fe3c90d9aec3c472ecf864858158588f39c4e7c883bce63908c15f85feaeda',
         'manifest_sha256': '4821fd8313476eeac95fb65d12f6853791b46858e6923ab0d4b04d0ee0b8fe7c',
         'summary_sha256': '4ac8873f9359320a226b806349437d06f0da7b32444f4531cdaca54ece758be2'},
 'humaneval': {'audit_sha256': '5248f2b76450704fba2aa1e01d64ad979ad64a10c911437f35bac2a419ca5974',
               'export_sha256': '914843b87c84f628dea98f9ea487a058613f385397a2d7779153f0d0c46819b0',
               'journal_sha256': 'd968469113232703826bf3cbe9e3527c1ce4259d1b4d90114d972de23d847e28',
               'manifest_sha256': '9e5a8b04ad9b7afc79974ec34aa7ed71bb98e09804e1bd12603d3d3b451360e6',
               'summary_sha256': '81221f26f6afa7e822529336bdccf47278e67cca53170fa1cfaa1f9b36258bc3'}}
PILOT_FINGERPRINTS = {
    'baf': '3d03b1270990dd23582f9df5c898fbeb29983b96fc00d4d00088dd981c641c75',
    'humaneval': 'b9e9eb0d8d7fff9bb61a0f407d59f4f657f6027d49f74dd2bb596a8842f87175',
}
COLLECTOR_FILES = frozenset(('external_benchmarks/campaign.py',
    'external_benchmarks/experiment_guard.py', 'scripts/planning_experiment.py'))
ADDED_FILES = frozenset(('external_benchmarks/full_planning_campaign.py',
    'external_benchmarks/planning_reuse.py', 'scripts/full_planning_experiment.py',
    'scripts/full_planning_supervisor.py'))
MODEL_FIELDS = ('image_id', 'compose_project', 'service', 'mode', 'model',
    'base_parameters', 'applied_parameters', 'ephemeral_model_proxy',
    'server_extra_sha256', 'applied_extra_sha256')
CONTROLLER_FIELDS = ('controller_python', 'controller_system', 'controller_kernel', 'controller_architecture')
MAX_BYTES = 64 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise CampaignError('Pilot reuse: ' + message)


def safe_relative(value):
    require(type(value) is str and value and not value.startswith('/')
            and chr(92) not in value and chr(0) not in value, 'unsafe relative path')
    parts = value.split('/')
    require(all(p not in ('', '.', '..', '.git', '.env') and not p.startswith('.env.') for p in parts),
            'unsafe path component')
    return Path(*parts)


def read(path):
    path = Path(path)
    require(path.is_relative_to(ROOT), 'input escaped the source checkout')
    require(not any(p.is_symlink() for p in [path, *path.parents] if p.is_relative_to(ROOT)),
            'symlink evidence path')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_BYTES,
                'input must be a bounded single-link regular file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(info.st_size)
        after = os.fstat(fd)
        require(len(raw) == info.st_size and (info.st_size, info.st_mtime_ns, info.st_ino) ==
                (after.st_size, after.st_mtime_ns, after.st_ino), 'input changed during read')
        return raw
    finally:
        os.close(fd)


def decode(raw):
    def invalid(_):
        raise CampaignError('Pilot reuse: nonfinite metadata')
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _compatibility(previous, current):
    old_sources, new_sources = previous['source_sha256'], current['source_sha256']
    require(set(old_sources).issubset(new_sources), 'a measured source file was removed')
    additions = set(new_sources) - set(old_sources)
    require(additions.issubset(ADDED_FILES), 'unapproved new execution source')
    protected = {p:v for p,v in old_sources.items() if p not in COLLECTOR_FILES}
    require(all(new_sources[p] == v for p,v in protected.items()),
            'runtime, tools, fixtures, checker or image-building source changed')
    changes = {p:{'previous':old_sources[p], 'current':new_sources[p]}
               for p in COLLECTOR_FILES if old_sources.get(p) != new_sources.get(p)}
    for field in ('sandbox_image', 'grader_image', 'sandbox_profile', 'grader_profile', *CONTROLLER_FIELDS):
        require(previous[field] == current[field], 'environment/profile drift: ' + field)
    before, observed = previous['model_proxy'], current['model_proxy']
    require(all(before.get(k) == observed.get(k) for k in MODEL_FIELDS), 'observable model profile changed')
    require(observed.get('health') == 'ok' and observed.get('mode') == 'live', 'model proxy is not healthy/live')
    old_fixtures = previous['fixtures']
    require(all(current['fixtures'].get(key) == value for key,value in old_fixtures.items()),
            'a reused prompt or fixture changed')
    require(fingerprint(old_fixtures) == previous['fixture_fingerprint'], 'old fixture fingerprint differs')
    return {'version':'planning-pilot-compat-v1', 'source_phase':'planning-ab-v1',
            'protected_source_files':len(protected), 'protected_source_fingerprint':fingerprint(protected),
            'collector_changes':changes, 'added_source_files':{p:new_sources[p] for p in sorted(additions)},
            'model_profile':{k:observed[k] for k in MODEL_FIELDS},
            'previous_proxy_container_id':before.get('container_id'),
            'current_proxy_container_id':observed.get('container_id'),
            'sandbox_image':current['sandbox_image'], 'grader_image':current['grader_image'],
            'sandbox_profile_sha256':fingerprint(current['sandbox_profile']),
            'grader_profile_sha256':fingerprint(current['grader_profile']),
            'controller':{k:current[k] for k in CONTROLLER_FIELDS},
            'fixture_fingerprint':fingerprint(old_fixtures)}


def build_reuse(benchmark, archive, current_settings, full_task_ids):
    require(benchmark in PILOT_SEALS, 'unknown benchmark')
    original = Path(archive)
    if not original.is_absolute():
        original = ROOT / original
    require(not any(p.is_symlink() for p in [original, *original.parents] if p.is_relative_to(ROOT)),
            'archive path follows a symlink')
    archive = original.resolve()
    expected = ROOT / 'docs/evidence/planning-v2' / benchmark
    require(archive == expected, 'only the committed pilot archive is reusable')
    base = archive.parent
    paths = {'manifest_sha256':archive/'manifest.json', 'journal_sha256':archive/'events.jsonl',
             'summary_sha256':archive/'summary.json', 'export_sha256':base/f'export-{benchmark}.json',
             'audit_sha256':base/f'audit-{benchmark}-final.json'}
    raw = {key:read(path) for key,path in paths.items()}
    actual = {key:digest(value) for key,value in raw.items()}
    require(actual == PILOT_SEALS[benchmark], 'committed pilot seal mismatch; do not rewrite evidence')
    manifest, summary, export, audit = (decode(raw[key]) for key in
        ('manifest_sha256','summary_sha256','export_sha256','audit_sha256'))
    require(manifest['manifest_fingerprint'] == PILOT_FINGERPRINTS[benchmark]
            and manifest['phase'] == 'planning-ab-v1'
            and manifest['settings']['benchmark'] == benchmark, 'old phase or benchmark mismatch')
    body = {k:v for k,v in manifest.items() if k != 'manifest_fingerprint'}
    require(fingerprint(body) == manifest['manifest_fingerprint'], 'old manifest self hash mismatch')
    require(summary['complete'] is True and audit['complete'] is True
            and audit['valid_journal_prefix'] is True
            and audit['summary']['aligned_with_snapshot'] is True
            and not audit['unfinished_handles'] and not audit['unsettled_tickets'], 'pilot is not complete and audited')
    require(summary['budget'] == audit['budget'], 'pilot budget differs from audit')
    for item in export['file_index']:
        path = archive / safe_relative(item['path'])
        content = read(path)
        require(len(content) == item['bytes'] and digest(content) == item['sha256'],
                'archived artifact/transcript differs from its committed export')
    require(len(export['file_index']) == export['files'] and export['files_identical_to_source'] is True,
            'invalid original export inventory')
    for path,value in current_settings['source_sha256'].items():
        require(digest(read(ROOT/safe_relative(path))) == value, 'current source drift: ' + path)
    compatibility = _compatibility(manifest['settings'], current_settings)
    old_keys = manifest['task_ids']
    require(len(set(full_task_ids)) == len(full_task_ids) and set(old_keys).issubset(full_task_ids),
            'old tasks do not fit the full cohort')
    rows = summary['attempts']
    require({(a['mode'],a['key']) for a in rows} ==
            {(mode,key) for mode in manifest['modes'] for key in old_keys}, 'old paired result coverage differs')
    costs = summary['budget']
    reference = {'archive_root':archive.relative_to(ROOT).as_posix(),
        'manifest_fingerprint':manifest['manifest_fingerprint'], **actual, 'task_ids':list(old_keys),
        'charged_tokens':costs['charged_tokens'], 'known_tokens':costs['known_tokens'],
        'held_tokens':costs['held_tokens'], 'unknown_calls':costs['unknown_calls'],
        'model_calls':costs['model_calls_started'], 'compatibility':compatibility,
        'compatibility_sha256':fingerprint(compatibility)}
    reused = set(old_keys)
    return {'reuse_task_ids':[key for key in full_task_ids if key in reused],
            'reused_charge_tokens':costs['charged_tokens'], 'reuse_refs':[reference]}


def verify_reuse(manifest):
    settings = manifest['settings']
    refs = settings['reuse_refs']
    require(type(refs) is list and len(refs) == 1, 'one sealed pilot reference is required')
    expected = build_reuse(settings['benchmark'], refs[0]['archive_root'], settings, settings['full_task_ids'])
    require(all(settings.get(key) == value for key,value in expected.items()),
            'frozen reuse binding differs from actual original evidence')
    return expected
