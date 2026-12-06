"""Full-cohort planning ledger with sealed reuse and append-only approved grants.

Old outcomes/RPCs stay in their original archives. This ledger admits only whole
remaining tasks and subtracts the frozen reused charge from its initial cap.
Approval references are public evidence, not cryptographic proof of user consent:
operator tooling must verify the actual user approval before calling grant_budget.
"""
import json
import math
from pathlib import PurePosixPath
import re

from .campaign import CampaignError, UnsafeResume, canonical, fingerprint, public_data
from .planning_campaign import PlanningCampaign, BAF_IDS, MODES

PHASE = 'planning-full-ab-v1'
MODEL = 'deepseek-ai/DeepSeek-V4.1-Flash-1017'
INITIAL_TOTAL_CAPS = {'baf': 9_000_000, 'humaneval': 6_000_000}
MAX_EFFECTIVE_CAP = 1_000_000_000
REUSE_REF_FIELDS = frozenset(('archive_root', 'manifest_fingerprint', 'manifest_sha256',
    'journal_sha256', 'summary_sha256', 'export_sha256', 'audit_sha256', 'task_ids',
    'charged_tokens', 'known_tokens', 'held_tokens', 'unknown_calls', 'model_calls',
    'compatibility', 'compatibility_sha256'))


def _check(condition, message):
    if not condition:
        raise CampaignError(message)


def _integer(value, minimum=0, maximum=MAX_EFFECTIVE_CAP):
    return type(value) is int and minimum <= value <= maximum


def _sha(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _archive_path(value):
    _check(type(value) is str and value and len(value) <= 4096 and value.isprintable()
           and '\\' not in value and ':' not in value, 'Reuse archive requires a safe repository-relative path')
    parts = value.split('/')
    _check(not PurePosixPath(value).is_absolute() and all(p not in ('', '.', '..', '.git', '.env')
           and not p.startswith('.env.') for p in parts), 'Unsafe reuse archive path')


def _keys(value, expected=None):
    _check(type(value) is list and value and all(type(k) is str for k in value)
           and len(value) == len(set(value)), 'Task keys must be distinct nonempty strings')
    if expected is not None:
        _check(set(value) == expected, 'Frozen full cohort differs from all required task/repeat keys')
    return set(value)


def validate_manifest(value):
    required = {'campaign_id', 'phase', 'task_ids', 'modes', 'seed', 'model',
                'dataset_sha256', 'settings', 'token_budget'}
    _check(type(value) is dict and set(value) - {'manifest_fingerprint'} == required,
           'Invalid full planning manifest fields')
    body = dict(value)
    claimed = body.pop('manifest_fingerprint', None)
    public_data(body)
    _check(type(body['campaign_id']) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', body['campaign_id'])
           and body['phase'] == PHASE and body['modes'] == list(MODES)
           and type(body['seed']) is int and body['seed'] == 42 and body['model'] == MODEL
           and _sha(body['dataset_sha256']) and type(body['settings']) is dict,
           'Invalid full planning identity or comparison modes')
    settings = body['settings']
    benchmark = settings.get('benchmark')
    _check(type(benchmark) is str and benchmark in INITIAL_TOTAL_CAPS, 'Unknown full benchmark')
    generation = settings.get('generation')
    _check(type(generation) is dict and set(generation) == {'temperature', 'max_tokens'}
           and type(generation['temperature']) in (int, float) and generation['temperature'] == 0
           and type(generation['max_tokens']) is int and generation['max_tokens'] == 4096,
           'Full comparison freezes temperature zero and max_tokens 4096')
    for name, expected in (('agent_max_steps', 16), ('parallel', 1),
                           ('call_reservation', 130000), ('max_request_bytes', 100000)):
        _check(type(settings.get(name)) is int and settings[name] == expected,
               'Full comparison control/admission limits differ')
    _check(type(settings.get('agent_run_timeout_s')) in (int, float)
           and settings['agent_run_timeout_s'] == 600, 'Full comparison freezes a 600 second run deadline')
    for name, fp in (('source_sha256', 'source_fingerprint'), ('fixtures', 'fixture_fingerprint'),
                     ('checker_source_sha256', 'checker_fingerprint')):
        _check(type(settings.get(name)) is dict and settings[name]
               and _sha(settings.get(fp)) and fingerprint(settings[name]) == settings[fp],
               'Full comparison metadata fingerprint mismatch')
    for name, sha in settings['source_sha256'].items():
        _archive_path(name)
        _check(_sha(sha), 'Invalid frozen source hash')
    _check(all(name in settings['source_sha256'] and settings['source_sha256'][name] == sha
               for name, sha in settings['checker_source_sha256'].items()), 'Checker source is outside the frozen source inventory')
    repeats = 3 if benchmark == 'baf' else 1
    bases = BAF_IDS if benchmark == 'baf' else {f'HumanEval/{n}' for n in range(164)}
    full_expected = {f'{base}@{n}' for base in bases for n in range(1, repeats+1)}
    _check(set(settings['fixtures']) == set(bases), 'Full fixture fingerprints must cover every benchmark base task')
    if benchmark == 'baf':
        _check(body['dataset_sha256'] == settings['fixture_fingerprint'], 'BAF dataset fingerprint differs from frozen fixtures')
    else:
        _check(body['dataset_sha256'] == '42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f',
               'Full HumanEval requires the pinned official v0.1.10 dataset')
    _check(type(settings.get('repeats')) is int and settings['repeats'] == repeats,
           'Full BAF requires three repeats; full HumanEval requires one')
    full = _keys(settings.get('full_task_ids'), full_expected)
    reused = _keys(settings.get('reuse_task_ids'))
    _check(reused <= full, 'Reused slots are outside the frozen full cohort')
    reused_bases = {key.rsplit('@', 1)[0] for key in reused}
    _check(len(reused_bases) == (12 if benchmark == 'baf' else 20)
           and reused == {f'{base}@{n}' for base in reused_bases for n in range(1, repeats+1)},
           'Reuse must preserve every repeat of exactly the sealed pilot base tasks')
    remaining = _keys(body['task_ids'], full-reused)
    _check(body['task_ids'] == [key for key in settings['full_task_ids'] if key not in reused],
           'Remaining native cohort must preserve frozen full ordering')
    _check(len(remaining) == (81 if benchmark == 'baf' else 144), 'Unexpected remaining cohort size')
    initial_total = settings.get('initial_total_token_budget')
    reused_charge = settings.get('reused_charge_tokens')
    _check(type(initial_total) is int and initial_total == INITIAL_TOTAL_CAPS[benchmark]
           and _integer(reused_charge, 1, initial_total-1), 'Invalid original authorization/reused charge')
    _check(type(body['token_budget']) is int and body['token_budget'] == initial_total-reused_charge,
           'Native initial budget must subtract the immutable reused charge')
    refs = settings.get('reuse_refs')
    _check(type(refs) is list and len(refs) == 1 and type(refs[0]) is dict
           and set(refs[0]) == REUSE_REF_FIELDS, 'Exactly one sealed public reuse reference is required')
    ref = refs[0]
    _archive_path(ref['archive_root'])
    for name in ('manifest_fingerprint', 'manifest_sha256', 'journal_sha256', 'summary_sha256',
                 'export_sha256', 'audit_sha256', 'compatibility_sha256'):
        _check(_sha(ref[name]), 'Invalid public reuse evidence hash')
    _check(_keys(ref['task_ids']) == reused, 'Reuse reference does not bind every reused task key')
    for name in ('charged_tokens', 'known_tokens', 'held_tokens', 'unknown_calls', 'model_calls'):
        _check(_integer(ref[name]), 'Invalid sealed reuse accounting')
    charged, known, held = ref['charged_tokens'], ref['known_tokens'], ref['held_tokens']
    _check(charged == reused_charge and max(known, held) <= charged <= known+held
           and ref['unknown_calls'] <= ref['model_calls'], 'Reuse accounting does not match the subtracted charge')
    if ref['unknown_calls'] == 0:
        _check(held == 0 and charged == known, 'Complete reused usage cannot retain unknown reservations')
    _check(type(ref['compatibility']) is dict and fingerprint(ref['compatibility']) == ref['compatibility_sha256'],
           'Reuse compatibility evidence fingerprint differs')
    public_data(body)
    detached = json.loads(canonical(body))
    digest = fingerprint(detached)
    _check(claimed is None or claimed == digest, 'Manifest self fingerprint mismatch')
    return {**detached, 'manifest_fingerprint': digest}


class FullPlanningCampaign(PlanningCampaign):
    validate_manifest = staticmethod(validate_manifest)

    def effective_token_budget(self):
        for event in reversed(self.events):
            if event.get('type') == 'budget_granted':
                return event['new_cap']
        return self.manifest['token_budget']

    def budget(self):
        values = super().budget()
        initial = self.manifest['token_budget']
        return {**values, 'initial_token_budget': initial,
                'granted_tokens': values['token_budget']-initial,
                'budget_grants': sum(e.get('type') == 'budget_granted' for e in self.events)}

    def _accept(self, event):
        _check(type(event) is dict, 'Malformed full campaign event')
        body = {key:value for key,value in event.items() if key != 'event_fingerprint'}
        _check(type(event.get('seq')) is int and event['seq'] == len(self.events)+1
               and event.get('previous') == (self.events[-1]['event_fingerprint'] if self.events else None)
               and event.get('manifest_fingerprint') == self.manifest['manifest_fingerprint']
               and event.get('event_fingerprint') == fingerprint(body)
               and type(event.get('time')) in (int,float) and math.isfinite(event['time']) and event['time'] >= 0,
               'Full campaign journal identity/hash chain mismatch')
        if event.get('type') != 'budget_granted':
            return super()._accept(event)
        fields = {'seq', 'type', 'time', 'manifest_fingerprint', 'previous', 'event_fingerprint',
                  'previous_cap', 'new_cap', 'approval_reference', 'approval_sha256'}
        _check(set(event) == fields, 'Budget grant has unexpected fields')
        previous_cap, new_cap = event['previous_cap'], event['new_cap']
        reference, sha = event['approval_reference'], event['approval_sha256']
        _check(type(reference) is str and reference.strip() and len(reference) <= 512
               and reference.isprintable() and _sha(sha), 'Budget grant requires public approval reference and SHA256')
        _check(_integer(previous_cap) and previous_cap == self.effective_token_budget()
               and _integer(new_cap, previous_cap+1) and new_cap >= self.budget()['charged_tokens'],
               'Budget grant must monotonically increase the current native cap')
        _check(all(a['result'] is not None and a['grade'] is not None for a in self.attempts.values())
               and all(c['usage'] is not None for c in self.calls.values()),
               'Budget grants require fully settled between-batch state')
        _check(not any(e.get('type') == 'budget_granted' and
                      (e['approval_reference'] == reference or e['approval_sha256'] == sha) for e in self.events),
               'Approval reference or hash was already used')
        public_data(body)
        self.events.append(event)

    def grant_budget(self, new_cap, approval_reference, approval_sha256, *, approved=False):
        """Append a grant only after separately obtained and verified user approval.

        new_cap is the NATIVE cap. The authorized total including reuse is
        new_cap + settings.reused_charge_tokens. This method never invokes a model.
        """
        with self.lock:
            if approved is not True:
                raise CampaignError('A budget request is not approval; explicit user approval confirmation is required')
            self.assert_safe_to_continue()
            if self.owned_attempts or self.owned_calls:
                raise UnsafeResume('Reopen the exclusive writer between batches before granting budget')
            return self._append('budget_granted', previous_cap=self.effective_token_budget(), new_cap=new_cap,
                                approval_reference=approval_reference, approval_sha256=approval_sha256)

    def summary(self):
        result = super().summary()
        reused_charge = self.manifest['settings']['reused_charge_tokens']
        result.update(phase=PHASE, ledger_scope='Native remaining cohort only; reused outcomes/RPCs stay in original archives',
                      native_complete=result['complete'],
                      full_planned_solutions=2*len(self.manifest['settings']['full_task_ids']),
                      reused_solutions=2*len(self.manifest['settings']['reuse_task_ids']),
                      reused_charge_tokens=reused_charge,
                      initial_total_token_budget=self.manifest['settings']['initial_total_token_budget'],
                      combined_charged_tokens=reused_charge+result['budget']['charged_tokens'],
                      combined_effective_token_budget=reused_charge+result['budget']['token_budget'])
        return result
