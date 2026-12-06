"""BAF's sealed stop-100 recovery ledger; data validation, never execution.

The new journal contains only the 62 untouched slots. Historical admissions and
unknown reservations remain in their two original archives, never imported.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import threading

from .campaign import CampaignError, canonical, fingerprint, public_data, unique_object
from .full_planning_campaign import FullPlanningCampaign, MODEL, REUSE_REF_FIELDS
from .planning_campaign import PlanningCampaign, MODES
from .planning_reuse import PILOT_SEALS

PHASE = 'planning-recovery-ab-v1'
PARENT_FINGERPRINT = '9e0bb27195ba500ecbdb631a665b55ad34b7fdecbdf95fe2e7b3beb4c0d8448d'
STOP_JOURNAL_SHA256 = '146fa90f75af3be0b49f3fe1bf8f6e7bcd8c18d1675ea4916d5d957b5166f4e4'
STOP_SEALS = {
    'manifest_sha256': 'ca7441c065b69e2864793149ac2398f6a01f7adbdbcbe1bf01f4b55a21c1594e',
    'journal_sha256': STOP_JOURNAL_SHA256,
    'summary_sha256': '164a0ed5481c6be57e5afa0ab024a889a78f6b7f3157865fd7cbdd1338aa26a5',
    'export_sha256': 'ee949d3d1200cb24558b896dd4280764fdd36dd530af9d4c7c253ffb44aa8559',
    'audit_sha256': '9f300ffc8b9b3c53c7995c6a433cacc09c772928df37ed3e071b9feb3a6cb264',
}
OLD_CID = '17c0283ddc7b3e84b9c797f4c936932b861757d05ac86737917180e2a73b6698'
NEW_CID = '9fade1bfa0ab86b4c0a71afd75c82e2df403505a0d25ef1e5e256941ec297f9f'
NATIVE_CAP = 4_484_650
HISTORICAL_CHARGE = 4_515_350
TOTAL_CAP = 9_000_000
TRANSITION_PATH = 'docs/evidence/planning-recovery/vm-transition-final.json'
TRANSITION_SHA256 = '7cea114e419bb5d1e21d0729dda7694316db3f45a5c9a036c7f0c517d8d0ec1f'
CHANGED_FILES = frozenset(('external_benchmarks/experiment_guard.py', 'scripts/planning_experiment.py'))
ADDED_FILES = frozenset(('external_benchmarks/recovery_planning_campaign.py',
                         'scripts/recovery_planning_experiment.py', 'scripts/recovery_planning_supervisor.py'))
REF_FIELDS = REUSE_REF_FIELDS | {'kind', 'phase'}
PARENT_REF_FIELDS = frozenset(('archive_root', 'manifest_fingerprint', 'manifest_sha256',
                               'journal_sha256', 'audit_sha256', 'schedule_sha256'))
PROFILE_FIELDS = ('benchmark', 'repeats', 'fixtures', 'fixture_fingerprint', 'checker_source_sha256',
                  'checker_fingerprint', 'generation', 'sandbox_image', 'grader_image', 'sandbox_profile',
                  'grader_profile', 'controller_python', 'controller_system', 'controller_kernel',
                  'controller_architecture', 'parallel', 'agent_max_steps', 'agent_run_timeout_s',
                  'guard_profile', 'max_request_bytes', 'call_reservation', 'dataset_version', 'evalplus_version')
MAX_FILE_BYTES = 64 * 1024 * 1024


def _check(condition, message):
    if not condition:
        raise CampaignError('Planning recovery: ' + message)


def _sha(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _path(value):
    _check(type(value) is str and value and len(value) <= 4096 and value.isprintable()
           and not value.startswith('/') and '\\' not in value and ':' not in value
           and all(p not in ('', '.', '..', '.git', '.env') and not p.startswith('.env.')
                   for p in value.split('/')), 'Unsafe evidence/source path')
    return Path(*value.split('/'))


def _parent_schedule(parent):
    output = []
    for index, base in enumerate(parent['settings']['base_task_order']):
        for repeat in range(1, 4):
            order = list(MODES) if (index*3+repeat-1) % 2 == 0 else list(reversed(MODES))
            output.extend({'mode': mode, 'key': f'{base}@{repeat}'} for mode in order)
    _check(len(output) == 162 and len({(r['mode'], r['key']) for r in output}) == 162,
           'Original native schedule differs')
    return output


def _parent(value):
    parent = FullPlanningCampaign.validate_manifest(value)
    _check(parent['manifest_fingerprint'] == PARENT_FINGERPRINT
           and parent['settings']['benchmark'] == 'baf'
           and parent['token_budget'] == 6_654_152
           and len(parent['settings']['source_sha256']) == 106, 'Original parent identity differs')
    return parent


def _source_comparison(previous, current):
    old, new = previous['source_sha256'], current.get('source_sha256')
    _check(type(new) is dict, 'Missing current source inventory')
    _check(len(new) == 109 and set(new)-set(old) == ADDED_FILES
           and set(old) <= set(new), 'Recovery source inventory must be original 106 plus three exact files')
    for name, sha in new.items():
        _path(name)
        _check(_sha(sha), 'Malformed source digest')
    changed = {name for name in old if old[name] != new[name]}
    _check(changed <= CHANGED_FILES, 'Protected runtime/adapter/metering/checker source changed')
    _check(fingerprint(new) == current['source_fingerprint'], 'Current source fingerprint differs')
    return {'changed': {name: {'previous': old[name], 'current': new[name]} for name in sorted(changed)},
            'added': {name: new[name] for name in sorted(ADDED_FILES)},
            'unchanged_parent_files': len(old)-len(changed)}


def _profiles(previous, current):
    _check(all(name in previous and current.get(name) == previous[name] for name in PROFILE_FIELDS),
           'Measured fixture, model-call, resource or controller profile changed')
    before, after = previous['model_proxy'], current.get('model_proxy')
    _check(type(after) is dict and set(after) == set(before)
           and before.get('container_id') == OLD_CID and after.get('container_id') == NEW_CID
           and all(after[k] == v for k, v in before.items() if k != 'container_id')
           and after.get('health') == 'ok' and after.get('mode') == 'live'
           and after.get('model') == MODEL, 'Only the declared actual proxy CID transition is permitted')
    _source_comparison(previous, current)


def recovery_compatibility(parent_manifest, current_settings):
    parent = _parent(parent_manifest)
    _profiles(parent['settings'], current_settings)
    return {'version': 'planning-recovery-compat-v1',
            'parent_manifest_fingerprint': parent['manifest_fingerprint'],
            'source_comparison': _source_comparison(parent['settings'], current_settings),
            'collector_changes_scope': 'guard phase dispatch; schedule dispatch and recovery-only summary denominators',
            'previous_proxy_container_id': OLD_CID, 'current_proxy_container_id': NEW_CID,
            'model_profile': current_settings['model_proxy'],
            'fixture_fingerprint': current_settings['fixture_fingerprint'],
            'sandbox_profile_sha256': fingerprint(current_settings['sandbox_profile']),
            'grader_profile_sha256': fingerprint(current_settings['grader_profile']),
            'vm_transition': {'path': TRANSITION_PATH, 'sha256': TRANSITION_SHA256},
            'limitation': 'Separate VM/container operational epoch; no pooled timing or unchanged-infrastructure claim'}


def _refs(settings, parent, schedule):
    refs, pref = settings.get('reuse_refs'), settings.get('parent_ref')
    _check(type(refs) is list and len(refs) == 2 and type(pref) is dict
           and set(pref) == PARENT_REF_FIELDS, 'Two sealed references and original parent reference are required')
    expected_kinds = [('pilot', 'planning-ab-v1'), ('stop100', 'planning-full-ab-v1')]
    for ref, (kind, phase) in zip(refs, expected_kinds):
        _check(type(ref) is dict and set(ref) == REF_FIELDS and ref['kind'] == kind
               and ref['phase'] == phase, 'Unexpected historical reference schema/order')
        _path(ref['archive_root'])
        for name in ('manifest_fingerprint', 'manifest_sha256', 'journal_sha256', 'summary_sha256',
                     'export_sha256', 'audit_sha256', 'compatibility_sha256'):
            _check(_sha(ref[name]), 'Malformed historical seal')
        _check(type(ref['compatibility']) is dict
               and fingerprint(ref['compatibility']) == ref['compatibility_sha256'], 'Compatibility self hash differs')
        for name in ('charged_tokens', 'known_tokens', 'held_tokens', 'unknown_calls', 'model_calls'):
            _check(type(ref[name]) is int and ref[name] >= 0, 'Historical accounting requires nonnegative integers')
    _check(all(ref['compatibility'] == recovery_compatibility(parent, settings) for ref in refs),
           'Historical references do not bind the actual recovery transition')
    pilot, stop = refs
    _check(all(stop[key] == sha for key, sha in STOP_SEALS.items()), 'Stop archive seals cannot be replaced by a newly hashed receipt')
    original_pilot = parent['settings']['reuse_refs'][0]
    for name in REUSE_REF_FIELDS-{'compatibility', 'compatibility_sha256'}:
        _check(pilot[name] == original_pilot[name], 'Original pilot evidence/accounting was replaced')
    expected_keys = list(dict.fromkeys(r['key'] for r in schedule[:100]))
    _check(stop['archive_root'] == 'docs/evidence/planning-recovery/stop100'
           and stop['manifest_fingerprint'] == parent['manifest_fingerprint']
           and stop['journal_sha256'] == STOP_JOURNAL_SHA256 and stop['task_ids'] == expected_keys,
           'Stop reference must bind the exact original 100 closed slots')
    _check((stop['charged_tokens'], stop['known_tokens'], stop['held_tokens'], stop['unknown_calls'], stop['model_calls'])
           == (2_169_502, 2_039_502, 130_000, 1, 740), 'Stop-100 accounting differs')
    _check(sum(ref['charged_tokens'] for ref in refs) == HISTORICAL_CHARGE
           and sum(ref['held_tokens'] for ref in refs) == 260_000, 'Historical charges/unknown holds were erased or duplicated')
    _check(pref == {'archive_root': stop['archive_root'], 'manifest_fingerprint': stop['manifest_fingerprint'],
                   'manifest_sha256': stop['manifest_sha256'], 'journal_sha256': stop['journal_sha256'],
                   'audit_sha256': stop['audit_sha256'], 'schedule_sha256': fingerprint(schedule)},
           'Parent reference or original schedule differs')


def validate_manifest(value):
    required = {'campaign_id', 'phase', 'task_ids', 'modes', 'seed', 'model', 'dataset_sha256', 'settings', 'token_budget'}
    _check(type(value) is dict and set(value)-{'manifest_fingerprint'} == required, 'Invalid manifest fields')
    body = dict(value)
    claimed = body.pop('manifest_fingerprint', None)
    public_data(body)
    _check(type(body['campaign_id']) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', body['campaign_id'])
           and body['phase'] == PHASE and body['modes'] == list(MODES)
           and type(body['seed']) is int and body['seed'] == 42 and body['model'] == MODEL
           and type(body['token_budget']) is int and body['token_budget'] == NATIVE_CAP
           and type(body['settings']) is dict, 'Recovery identity/cap differs')
    settings = body['settings']
    parent = _parent(settings.get('parent_manifest'))
    original = _parent_schedule(parent)
    tail = original[100:]
    keys = list(dict.fromkeys(row['key'] for row in tail))
    _check(len(keys) == 31 and keys[0] == 'B8.3@3' and body['task_ids'] == keys
           and settings.get('recovery_schedule') == tail, 'Recovery must preserve exact untouched keys and original tail order')
    _check(body['dataset_sha256'] == parent['dataset_sha256']
           and settings.get('full_task_ids') == parent['settings']['full_task_ids']
           and settings.get('initial_total_token_budget') == TOTAL_CAP
           and type(settings.get('allocated_experiment_cap')) is int
           and settings['allocated_experiment_cap'] == NATIVE_CAP
           and settings.get('reused_charge_tokens') == HISTORICAL_CHARGE
           and settings.get('reuse_task_ids') == [key for key in settings['full_task_ids'] if key not in keys],
           'Full coverage partition or available historical funding differs')
    _profiles(parent['settings'], settings)
    _refs(settings, parent, original)
    detached = json.loads(canonical(body), object_pairs_hook=unique_object)
    digest = fingerprint(detached)
    _check(claimed is None or claimed == digest, 'Manifest self hash differs')
    return {**detached, 'manifest_fingerprint': digest}


def make_manifest(parent_manifest, current_settings, sealed_refs, *, campaign_id):
    parent = _parent(parent_manifest)
    _check(type(current_settings) is dict and type(sealed_refs) is dict
           and set(sealed_refs) == {'parent_ref', 'reuse_refs'}, 'Invalid public recovery inputs')
    settings = json.loads(canonical(parent['settings']))
    settings.update(json.loads(canonical(current_settings)))
    tail = _parent_schedule(parent)[100:]
    keys = list(dict.fromkeys(row['key'] for row in tail))
    settings.update(parent_manifest=parent, parent_ref=sealed_refs['parent_ref'], reuse_refs=sealed_refs['reuse_refs'],
                    recovery_schedule=tail, full_task_ids=parent['settings']['full_task_ids'],
                    reuse_task_ids=[key for key in parent['settings']['full_task_ids'] if key not in keys],
                    reused_charge_tokens=HISTORICAL_CHARGE, initial_total_token_budget=TOTAL_CAP,
                    allocated_experiment_cap=NATIVE_CAP,
                    base_task_order=list(dict.fromkeys(key.rsplit('@', 1)[0] for key in keys)),
                    comparison_scope='Sealed pilot72 + original closed100 + new untouched62; three explicit operational/source phases, never retries',
                    order_method='EXACT original parent native schedule[100:]; preserve task IDs, repeat numbers and first-policy parity')
    return validate_manifest({'campaign_id': campaign_id, 'phase': PHASE, 'task_ids': keys, 'modes': list(MODES),
                              'seed': 42, 'model': MODEL, 'dataset_sha256': parent['dataset_sha256'],
                              'settings': settings, 'token_budget': NATIVE_CAP})


def recovery_schedule(manifest):
    manifest = validate_manifest(manifest)
    return [(row['mode'], row['key']) for row in manifest['settings']['recovery_schedule']]


def _read(root, name):
    path = root / _path(name)
    _check(not any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)), 'Evidence follows a symlink')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        _check(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= MAX_FILE_BYTES,
               'Evidence must be a bounded single-link regular file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(MAX_FILE_BYTES+1)
        after = os.fstat(fd)
        _check(len(raw) == before.st_size and (before.st_ino, before.st_mtime_ns, before.st_size)
               == (after.st_ino, after.st_mtime_ns, after.st_size), 'Evidence changed during read')
        return raw
    finally:
        os.close(fd)


def _decode(raw):
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=lambda _: (_ for _ in ()).throw(CampaignError('Nonfinite evidence')))


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _replay(archive, manifest, journal, cls):
    """Read-only replay without the constructor/writer, using frozen ledger semantics."""
    ledger = cls.__new__(cls)
    ledger.manifest, ledger.root, ledger.artifacts = manifest, archive, archive/'candidates'
    ledger.lock, ledger.closed = threading.RLock(), False
    ledger.attempts, ledger.calls, ledger.keys, ledger.events = {}, {}, {}, []
    ledger.owned_attempts, ledger.owned_calls = set(), set()
    _check(not journal or journal.endswith(b'\n'), 'Incomplete sealed journal tail')
    for line in journal.splitlines():
        _check(len(line) <= 2*1_048_576, 'Oversized sealed journal event')
        ledger._accept(_decode(line))
    _check(all(a['result'] is not None and a['grade'] is not None for a in ledger.attempts.values())
           and all(c['usage'] is not None for c in ledger.calls.values()), 'Historical work is not fully closed/settled')
    return ledger


def verify_sealed_refs(manifest, source_root):
    """Verify every archived byte plus profile/source bindings before paid admission.

    Only bounded regular data files are read; candidates are hashed, never run.
    """
    manifest = validate_manifest(manifest)
    root = Path(source_root).resolve()
    settings = manifest['settings']
    inventory = set()
    for directory in ('runtime', 'client', 'baf', 'external_benchmarks', 'scripts'):
        base = root/directory
        _check(base.is_dir() and not base.is_symlink(), 'Missing/unsafe execution source directory')
        inventory.update(path.relative_to(root).as_posix() for path in base.rglob('*.py') if path.is_file())
    inventory.update(path.relative_to(root).as_posix() for path in (root/'contracts').glob('*.json') if path.is_file())
    for pattern in ('*Dockerfile', '*compose*.yml', '*compose*.yaml'):
        inventory.update(path.relative_to(root).as_posix() for path in root.glob(pattern) if path.is_file())
    _check(inventory == set(settings['source_sha256']), 'Execution source inventory changed after freeze')
    for name, sha in settings['source_sha256'].items():
        _check(_digest(_read(root, name)) == sha, 'Current frozen execution source differs')
    transition_raw = _read(root, TRANSITION_PATH)
    _check(_digest(transition_raw) == TRANSITION_SHA256, 'Factual VM transition receipt changed')
    transition = _decode(transition_raw)
    _check(transition.get('parent_manifest_fingerprint') == PARENT_FINGERPRINT
           and transition.get('parent_journal_sha256') == STOP_JOURNAL_SHA256
           and transition.get('old_proxy') == settings['parent_manifest']['settings']['model_proxy']
           and transition.get('new_proxy') == settings['model_proxy']
           and transition.get('changed_public_proxy_fields') == ['container_id']
           and transition.get('generation_completion_calls_during_recovery_checks') == 0
           and transition.get('remaining_recovery_cap') == NATIVE_CAP
           and transition.get('budget_grants') == 0, 'Factual transition/profiles do not match recovery manifest')
    checked, records = 0, []
    for ref in settings['reuse_refs']:
        archive_name = ref['archive_root']
        archive = root/_path(archive_name)
        auxiliary = {'export_sha256': archive_name+'/export.json', 'audit_sha256': archive_name+'/audit.json'}
        if ref['kind'] == 'pilot':
            auxiliary = {'export_sha256': 'docs/evidence/planning-v2/export-baf.json',
                         'audit_sha256': 'docs/evidence/planning-v2/audit-baf-final.json'}
        names = {'manifest_sha256': archive_name+'/manifest.json', 'journal_sha256': archive_name+'/events.jsonl',
                 'summary_sha256': archive_name+'/summary.json', **auxiliary}
        blobs = {key: _read(root, name) for key, name in names.items()}
        _check(all(_digest(raw) == ref[key] for key, raw in blobs.items()), 'Historical metadata seal differs')
        if ref['kind'] == 'pilot':
            _check({key: _digest(raw) for key, raw in blobs.items()} == PILOT_SEALS['baf'], 'Original pilot seals differ')
        old = _decode(blobs['manifest_sha256'])
        old = (PlanningCampaign if ref['kind'] == 'pilot' else FullPlanningCampaign).validate_manifest(old)
        _check(old['manifest_fingerprint'] == ref['manifest_fingerprint'], 'Historical manifest identity differs')
        if ref['kind'] == 'stop100':
            _check(old == settings['parent_manifest'], 'Embedded original parent differs from sealed bytes')
        export, audit, summary = (_decode(blobs[key]) for key in ('export_sha256', 'audit_sha256', 'summary_sha256'))
        _check(export.get('files_identical_to_source') is True and type(export.get('file_index')) is list,
               'Historical export is not a complete byte receipt')
        indexed, byte_count = set(), 0
        for entry in export['file_index']:
            _check(type(entry) is dict and set(entry) == {'path', 'bytes', 'sha256'}
                   and type(entry['bytes']) is int and entry['bytes'] >= 0 and _sha(entry['sha256']), 'Invalid historical file index')
            name = entry['path']; _path(name)
            _check(name not in indexed, 'Duplicate historical file index')
            indexed.add(name)
            raw = _read(root, archive_name+'/'+name)
            _check(len(raw) == entry['bytes'] and _digest(raw) == entry['sha256'], 'Historical artifact/transcript bytes differ')
            byte_count += len(raw); checked += 1
        _check(export.get('files') == len(indexed) and export.get('bytes') == byte_count, 'Export counts differ')
        actual_files, actual_dirs = set(), set()
        for directory, dirs, files in os.walk(archive, followlinks=False):
            for name in dirs:
                path = Path(directory)/name
                _check(not path.is_symlink() and path.is_dir(), 'Unsafe historical directory')
                actual_dirs.add(path.relative_to(archive).as_posix())
            for name in files:
                path = Path(directory)/name
                _check(not path.is_symlink(), 'Unsafe historical file')
                actual_files.add(path.relative_to(archive).as_posix())
        if ref['kind'] == 'pilot':
            _check(actual_files == indexed, 'Pilot archive has missing or unindexed files')
        if ref['kind'] == 'stop100':
            _check(export.get('seal') == 'planning-baf-stop100-v1' and export.get('seal_complete') is True
                   and export.get('complete') is False and export.get('closed_started') == 100
                   and export.get('parent_ref') == settings['parent_ref'], 'Stop export is not an honestly partial closed prefix')
            _check(actual_files == indexed|{'export.json', 'audit.json'}
                   and type(export.get('directories')) is list and len(set(export['directories'])) == len(export['directories'])
                   and actual_dirs == set(export['directories']), 'Stop archive has missing or unindexed files/directories')
        cls = PlanningCampaign if ref['kind'] == 'pilot' else FullPlanningCampaign
        ledger = _replay(archive, old, blobs['journal_sha256'], cls)
        expected_slots = ({(mode, key) for key in ref['task_ids'] for mode in MODES})
        _check(set(ledger.keys) == expected_slots and len(ledger.attempts) == (72 if ref['kind'] == 'pilot' else 100),
               'Historical slot coverage differs')
        budget = ledger.budget()
        for refkey, key in (('charged_tokens', 'charged_tokens'), ('known_tokens', 'known_tokens'),
                            ('held_tokens', 'held_tokens'), ('unknown_calls', 'unknown_calls'), ('model_calls', 'model_calls_started')):
            _check(ref[refkey] == budget[key], 'Historical journal accounting differs')
        _check(summary.get('budget') == budget and audit.get('budget') == budget
               and audit.get('valid_journal_prefix') is True and not audit.get('unfinished_handles')
               and not audit.get('unsettled_tickets') and audit.get('snapshot', {}).get('sha256') == ref['journal_sha256']
               and audit.get('manifest_file_sha256') == ref['manifest_sha256']
               and audit.get('summary', {}).get('sha256') == ref['summary_sha256'], 'Historical audit/summary disagrees with replay/seals')
        records.append({'kind': ref['kind'], 'files_checked': len(indexed), 'bytes_checked': byte_count,
                        'closed_slots': len(ledger.attempts), 'charged_tokens': budget['charged_tokens']})
    return {'verified': True, 'source_files_checked': 109, 'historical_files_checked': checked,
            'references': records, 'paid_calls': 0, 'candidate_execution': False, 'input_mutations': False}


class RecoveryPlanningCampaign(PlanningCampaign):
    validate_manifest = staticmethod(validate_manifest)

    def budget(self):
        values = super().budget()
        return {**values, 'initial_token_budget': NATIVE_CAP, 'granted_tokens': 0, 'budget_grants': 0}

    def _accept(self, event):
        if isinstance(event, dict) and event.get('type') == 'solution_started':
            order = [(row['mode'], row['key']) for row in self.manifest['settings']['recovery_schedule']]
            expected = order[len(self.keys)] if len(self.keys) < len(order) else None
            _check((event.get('mode'), event.get('task')) == expected
                   and all(a['result'] is not None and a['grade'] is not None for a in self.attempts.values()),
                   'Recovery journal must preserve exact sequential tail admissions')
        if isinstance(event, dict) and event.get('type') == 'request_started':
            attempt = self.attempts.get(event.get('handle'))
            _check(type(event.get('reserve_tokens')) is int and event['reserve_tokens'] == 130_000
                   and attempt is not None and len(attempt['calls']) < 16,
                   'Recovery freezes 130000 reservations and at most 16 model calls per solution')
        return super()._accept(event)

    def begin(self, mode, task):
        with self.lock:
            self.assert_safe_to_continue()
            _check(all(a['grade'] is not None for a in self.attempts.values()), 'Prior recovery slot is not graded')
            order = [(row['mode'], row['key']) for row in self.manifest['settings']['recovery_schedule']]
            expected = order[len(self.keys)] if len(self.keys) < len(order) else None
            _check((mode, task) == expected, 'Recovery must follow the original exact tail schedule without retries')
            return super().begin(mode, task)

    def summary(self):
        result = super().summary()
        budget = result['budget']
        result.update(phase=PHASE, ledger_scope='Recovery 62 only; historical 172 outcomes/admissions stay sealed separately',
                      native_complete=result['complete'], full_planned_solutions=234, reused_solutions=172,
                      reused_charge_tokens=HISTORICAL_CHARGE, initial_total_token_budget=TOTAL_CAP,
                    allocated_experiment_cap=NATIVE_CAP,
                      combined_charged_tokens=HISTORICAL_CHARGE+budget['charged_tokens'],
                      combined_effective_token_budget=TOTAL_CAP,
                      historical_held_tokens=260_000,
                      combined_held_tokens=260_000+budget['held_tokens'])
        return result
