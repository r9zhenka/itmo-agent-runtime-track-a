"""Versioned planning A/B ledger; durable metadata/artifacts, never paid execution.

Uses Campaign's single-writer/hash-chain protocol without changing the original
HumanEval pilot schema or cap. The token cap is admission accounting, not billing
attestation. Unknown usage retains its reservation and lost slots are not retried.
"""
import hashlib
import json
import os
import math
import re

from .campaign import (Campaign, CampaignError, UnsafeResume, MAX_CODE_BYTES,
                       canonical, fingerprint, public_data, unique_object, _regular)

PLANNING_CAP = 5_000_000
PHASE = "planning-ab-v1"
MODES = ("plan-execute", "plan-execute-v2")
MAX_SLOTS_PER_MODE = 117
BAF_IDS = frozenset([f"B{group}.{variant}" for group in range(1, 9) for variant in range(1, 5)]
                    + [f"B9.{variant}" for variant in range(1, 4)]
                    + [f"C{number}" for number in range(1, 5)])


def validate_manifest(value):
    required = {'campaign_id', 'phase', 'task_ids', 'modes', 'seed', 'model',
                'dataset_sha256', 'settings', 'token_budget'}
    if type(value) is not dict or set(value) - {'manifest_fingerprint'} != required:
        raise CampaignError('Invalid planning A/B manifest fields')
    value = dict(value)
    claimed = value.pop('manifest_fingerprint', None)
    if (type(value['campaign_id']) is not str
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', value['campaign_id'])
            or value['phase'] != PHASE or value['modes'] != list(MODES)
            or type(value['token_budget']) is not int or not 1 <= value['token_budget'] <= PLANNING_CAP
            or type(value['seed']) is not int or not 0 <= value['seed'] < 2**63
            or type(value['model']) is not str or not value['model'].strip() or len(value['model']) > 256
            or type(value['dataset_sha256']) is not str or not re.fullmatch(r'[0-9a-f]{64}', value['dataset_sha256'])
            or type(value['settings']) is not dict):
        raise CampaignError('Invalid planning A/B identity, modes or admission cap')
    settings, tasks = value['settings'], value['task_ids']
    benchmark, repeats = settings.get('benchmark'), settings.get('repeats')
    if (benchmark not in ('baf', 'humaneval') or type(repeats) is not int
            or not 1 <= repeats <= MAX_SLOTS_PER_MODE or type(tasks) is not list
            or not 1 <= len(tasks) <= MAX_SLOTS_PER_MODE
            or any(type(task) is not str for task in tasks) or len(set(tasks)) != len(tasks)):
        raise CampaignError('Freeze a bounded benchmark and unique task@repeat keys')
    bases = {}
    for task in tasks:
        match = re.fullmatch(r'(.+)@([1-9][0-9]{0,2})', task)
        if match is None:
            raise CampaignError('Task key requires a base ID and positive repeat')
        base, repeat = match[1], int(match[2])
        valid = base in BAF_IDS if benchmark == 'baf' else bool(
            re.fullmatch(r'HumanEval/(0|[1-9][0-9]{0,2})', base)
            and int(base.split('/')[1]) < 164)
        if not valid or not 1 <= repeat <= repeats:
            raise CampaignError('Unknown benchmark task ID or repeat outside frozen range')
        bases.setdefault(base, set()).add(repeat)
    if any(numbers != set(range(1, repeats + 1)) for numbers in bases.values()):
        raise CampaignError('Every selected task must include all frozen repeats')
    public_data(value)
    # Detach nested task/settings containers from the caller before freezing.
    value = json.loads(canonical(value), object_pairs_hook=unique_object)
    digest = fingerprint(value)
    if claimed is not None and claimed != digest:
        raise CampaignError('Manifest self fingerprint mismatch')
    return {**value, 'manifest_fingerprint': digest}


def _invalid_constant(_):
    raise CampaignError('Candidate bundle requires finite JSON')


def _bundle(text):
    if type(text) is not str:
        raise CampaignError('Candidate bundle must be JSON text')
    try:
        raw = text.encode('utf-8')
        if len(raw) > MAX_CODE_BYTES:
            raise CampaignError('Candidate bundle exceeds artifact byte limit')
        parsed = json.loads(text, object_pairs_hook=unique_object, parse_constant=_invalid_constant)
        if type(parsed) is not dict:
            raise CampaignError('Candidate bundle must be a JSON object')
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, CampaignError):
            raise
        raise CampaignError('Candidate bundle must be valid UTF-8 JSON data') from None
    return text


class PlanningCampaign(Campaign):
    validate_manifest = staticmethod(validate_manifest)
    candidate_suffix = '.json'

    def _assert_no_orphans(self):
        if self.closed:
            raise CampaignError('Campaign writer is closed')
        if (any(attempt['result'] is None and handle not in self.owned_attempts
                for handle, attempt in self.attempts.items())
                or any(call['usage'] is None and ticket not in self.owned_calls
                       for ticket, call in self.calls.items())):
            raise UnsafeResume('Unfinished inherited work requires administrative reconciliation; never retry it')

    def assert_safe_to_continue(self):
        """Check between batches; even owned unfinished work must be resolved."""
        with self.lock:
            self._assert_no_orphans()
            if (any(attempt['result'] is None for attempt in self.attempts.values())
                    or any(call['usage'] is None for call in self.calls.values())):
                raise UnsafeResume('Unfinished work cannot be ignored before continuing a batch')

    def begin(self, mode, task):
        with self.lock:
            self._assert_no_orphans()
            return super().begin(mode, task)

    def begin_call(self, handle, reserve_tokens):
        with self.lock:
            self._assert_no_orphans()
            return super().begin_call(handle, reserve_tokens)

    def _read_candidate(self, value):
        if (type(value) is not dict or set(value) != {'path', 'sha256', 'bytes'}
                or type(value['sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', value['sha256'])
                or value['path'] != value['sha256'] + self.candidate_suffix
                or type(value['bytes']) is not int or not 0 <= value['bytes'] <= MAX_CODE_BYTES):
            raise CampaignError('Invalid candidate bundle descriptor')
        fd = os.open(self.artifacts / value['path'], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            _regular(fd)
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                raw = stream.read(MAX_CODE_BYTES + 1)
            if len(raw) != value['bytes'] or hashlib.sha256(raw).hexdigest() != value['sha256']:
                raise CampaignError('Candidate bundle differs from durable result')
            try:
                text = raw.decode('utf-8')
            except UnicodeError:
                raise CampaignError('Candidate bundle is not UTF-8') from None
            return _bundle(text)
        finally:
            os.close(fd)

    def finish(self, handle, result, code=None):
        if code is not None:
            _bundle(code)
        public_data(result)
        detached = json.loads(canonical(result), object_pairs_hook=unique_object)
        return super().finish(handle, detached, code)

    def record_grade(self, handle, grade):
        public_data(grade)
        detached = json.loads(canonical(grade), object_pairs_hook=unique_object)
        return super().record_grade(handle, detached)

    @staticmethod
    def _validate_grade(attempt, grade):
        if type(grade) is not dict or type(grade.get('passed')) is not bool:
            raise CampaignError('Grade must explicitly report passed as a boolean')
        if grade['passed'] and attempt.get('candidate') is None:
            raise CampaignError('A missing candidate cannot pass grading')
        public_data(grade)

    def summary(self):
        with self.lock:
            modes, denominator = {}, len(self.manifest['task_ids'])
            def checker_pass(attempt):
                grade = attempt['grade']
                return bool(grade is not None and attempt.get('candidate') is not None
                            and grade['passed'] is True and grade.get('pass', True) is True
                            and not grade.get('error'))
            for mode in self.manifest['modes']:
                rows = [row for row in self.attempts.values() if row['mode'] == mode]
                graded = [row for row in rows if row['grade'] is not None]
                passed = sum(checker_pass(row) and row['result'].get('generation_success') is True
                             and row['result'].get('cleanup_ok') is True
                             and row['result'].get('outcome', 'success') == 'success' for row in graded)
                failed_without_grade = sum(row['result'] is not None and row['grade'] is None
                    and (row['result'].get('generation_success') is False
                         or row['result'].get('cleanup_ok') is False
                         or row['result'].get('outcome') in ('error', 'failed', 'cancelled', 'budget_exhausted'))
                    for row in rows)
                resolved = len(graded) + failed_without_grade
                unresolved = denominator - resolved
                interval = None
                if resolved == denominator:
                    rate, z = passed / denominator, 1.959963984540054
                    scale = 1 + z*z/denominator
                    center = (rate + z*z/(2*denominator))/scale
                    half = z*math.sqrt(rate*(1-rate)/denominator + z*z/(4*denominator**2))/scale
                    interval = [max(0, center-half), min(1, center+half)]
                modes[mode] = {'planned': denominator, 'started': len(rows),
                               'finished': sum(row['result'] is not None for row in rows), 'graded': len(graded),
                               'checker_passed': sum(checker_pass(row) for row in graded),
                               'passed': passed, 'strict_passed': passed, 'unresolved': unresolved,
                               'pass_fraction_planned_lower': passed/denominator,
                               'pass_fraction_planned_upper': (passed+unresolved)/denominator,
                               'wilson_95': interval}
            complete = (len(self.attempts) == len(self.manifest['modes'])*denominator
                        and all(row['result'] is not None and row['grade'] is not None for row in self.attempts.values())
                        and all(call['usage'] is not None for call in self.calls.values()))
            return {'phase': PHASE, 'benchmark': self.manifest['settings']['benchmark'],
                    'manifest_fingerprint': self.manifest['manifest_fingerprint'],
                    'dataset_sha256': self.manifest['dataset_sha256'], 'model': self.manifest['model'],
                    'seed': self.manifest['seed'], 'settings': self.manifest['settings'],
                    'budget': self.budget(), 'planned_solutions': len(self.manifest['modes'])*denominator,
                    'never_started': len(self.remaining()), 'complete': complete, 'modes': modes}
