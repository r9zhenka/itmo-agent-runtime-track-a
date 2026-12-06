"""Durable, single-writer HumanEval+ pilot admissions; never replay paid work.

The cap is a local admission invariant. A caller must supply a proven upper bound
for EACH RPC, including input/output/serialization overhead, before sending it.
Unknown usage keeps its reservation; it is not evidence of actual billed spend.
Results/artifacts precede grading. This module never executes code or calls APIs.
"""
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import threading
import time
import uuid

PILOT_CAP = 1_000_000
MAX_CODE_BYTES = 1_048_576


class CampaignError(ValueError):
    pass


class BudgetExceeded(CampaignError):
    pass


class UnsafeResume(CampaignError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode('utf-8')


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise CampaignError('Duplicate JSON field')
        value[key] = item
    return value


def public_data(value):
    """Reject credential/endpoint configuration, without printing its value."""
    if isinstance(value, dict):
        forbidden = {'api_key', 'authorization', 'headers', 'endpoint', 'base_url',
                     'provider_url', 'password', 'secret', 'access_token', 'client_token'}
        if any(str(key).lower() in forbidden for key in value):
            raise CampaignError('Campaign metadata must not contain credentials/endpoints')
        for item in value.values():
            public_data(item)
    elif isinstance(value, list):
        for item in value:
            public_data(item)
    try:
        if len(canonical(value)) > MAX_CODE_BYTES:
            raise CampaignError('Campaign metadata exceeds size limit')
    except (TypeError, ValueError, OverflowError) as exc:
        if isinstance(exc, CampaignError):
            raise
        raise CampaignError('Campaign metadata must be finite JSON data') from None


def validate_manifest(value):
    required = {'campaign_id', 'phase', 'task_ids', 'modes', 'seed', 'model',
                'dataset_sha256', 'settings', 'token_budget'}
    if not isinstance(value, dict) or set(value) - {'manifest_fingerprint'} != required:
        raise CampaignError('Invalid frozen campaign manifest fields')
    value = dict(value)
    claimed = value.pop('manifest_fingerprint', None)
    if (not isinstance(value['campaign_id'], str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', value['campaign_id'])
            or value['phase'] != 'pilot'
            or type(value['token_budget']) is not int or not 1 <= value['token_budget'] <= PILOT_CAP
            or type(value['seed']) is not int or not 0 <= value['seed'] < 2**63
            or not isinstance(value['model'], str) or not value['model'].strip() or len(value['model']) > 256
            or not isinstance(value['dataset_sha256'], str)
            or not re.fullmatch(r'[0-9a-f]{64}', value['dataset_sha256'])
            or not isinstance(value['settings'], dict)):
        raise CampaignError('Invalid pilot manifest; full campaign is not authorized')
    tasks, modes = value['task_ids'], value['modes']
    if (not isinstance(tasks, list) or len(tasks) != 20
            or any(not isinstance(task, str) or not re.fullmatch(r'HumanEval/(0|[1-9][0-9]{0,2})', task)
                   or int(task.split('/')[1]) >= 164 for task in tasks) or len(set(tasks)) != 20
            or not isinstance(modes, list) or len(modes) != 2
            or any(not isinstance(mode, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', mode) for mode in modes)
            or len(set(modes)) != 2):
        raise CampaignError('Pilot must freeze 20 distinct task IDs and two distinct modes')
    public_data(value)
    digest = fingerprint(value)
    if claimed is not None and claimed != digest:
        raise CampaignError('Manifest self fingerprint mismatch')
    return {**value, 'manifest_fingerprint': digest}


def usage_data(value):
    if value is None:
        return {'complete': False, 'input_tokens': None, 'output_tokens': None, 'total_tokens': 0}
    if not isinstance(value, dict) or set(value) - {'complete', 'input_tokens', 'output_tokens', 'total_tokens'}:
        raise CampaignError('Usage must contain normalized public token counts')
    if type(value.get('complete')) is not bool:
        raise CampaignError('Usage completeness must be explicit')
    for key in ('input_tokens', 'output_tokens', 'total_tokens'):
        if key in value and value[key] is not None and (type(value[key]) is not int or not 0 <= value[key] <= 1_000_000_000):
            raise CampaignError('Usage counts must be bounded nonnegative integers')
    left, right = value.get('input_tokens'), value.get('output_tokens')
    total = value.get('total_tokens')
    if total is None:
        if value['complete'] and (left is None or right is None):
            raise CampaignError('Complete usage requires total or both input/output counts')
        total = (left or 0) + (right or 0)
    if left is not None and right is not None and total != left + right:
        raise CampaignError('Usage total disagrees with input/output counts')
    if total < max(left or 0, right or 0):
        raise CampaignError('Usage total cannot erase known usage')
    return {'complete': value['complete'], 'input_tokens': left, 'output_tokens': right, 'total_tokens': total}


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _regular(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise CampaignError('Campaign files must be single-link regular files')


class Campaign:
    validate_manifest = staticmethod(validate_manifest)
    candidate_suffix = ".py"

    def __init__(self, root, manifest):
        self.manifest = self.validate_manifest(manifest)
        self.root = Path(root)
        self.lock = threading.RLock()
        self.lock_fd = self.journal_fd = None
        self.closed = False
        self.attempts, self.calls, self.keys = {}, {}, {}
        self.events = []
        self.owned_attempts, self.owned_calls = set(), set()
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            if self.root.is_symlink() or not self.root.is_dir():
                raise CampaignError('Campaign root must be a real directory')
            self.lock_fd = os.open(self.root / '.writer.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            _regular(self.lock_fd)
            try:
                fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise CampaignError('Campaign already has an active writer') from None
            self.artifacts = self.root / 'candidates'
            self.artifacts.mkdir(exist_ok=True)
            if self.artifacts.is_symlink() or not self.artifacts.is_dir():
                raise CampaignError('Candidate artifact directory must be real')
            self._manifest_file()
            path = self.root / 'events.jsonl'
            self.journal_fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            _regular(self.journal_fd)
            with os.fdopen(os.dup(self.journal_fd), 'rb') as stream:
                for line in stream:
                    if not line.endswith(b'\n') or len(line) > 2 * MAX_CODE_BYTES:
                        raise CampaignError('Incomplete/oversized journal record: do not resume paid work')
                    event = json.loads(line, object_pairs_hook=unique_object)
                    self._accept(event)
            _sync_dir(self.root)
        except BaseException:
            self.close()
            raise

    def _manifest_file(self):
        path = self.root / 'manifest.json'
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                _regular(fd)
                with os.fdopen(fd, 'rb', closefd=False) as stream:
                    raw = stream.read(MAX_CODE_BYTES + 1)
                if len(raw) > MAX_CODE_BYTES or self.validate_manifest(json.loads(raw, object_pairs_hook=unique_object)) != self.manifest:
                    raise CampaignError('Frozen manifest differs; use a new campaign directory')
            finally:
                os.close(fd)
        else:
            try:
                data = canonical(self.manifest) + b'\n'
                with os.fdopen(fd, 'wb', closefd=False) as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(fd)
                _sync_dir(self.root)
            finally:
                os.close(fd)

    def _accept(self, event):
        if not isinstance(event, dict):
            raise CampaignError('Malformed campaign journal event')
        body = {key: value for key, value in event.items() if key != 'event_fingerprint'}
        if (event.get('event_fingerprint') != fingerprint(body)
                or event.get('seq') != len(self.events) + 1
                or event.get('previous') != (self.events[-1]['event_fingerprint'] if self.events else None)
                or event.get('manifest_fingerprint') != self.manifest['manifest_fingerprint']):
            raise CampaignError('Journal identity/hash chain mismatch')
        kind = event.get('type')
        handle = event.get('handle')
        if kind == 'solution_started':
            key = (event.get('mode'), event.get('task'))
            if (handle in self.attempts or key in self.keys or key[0] not in self.manifest['modes']
                    or key[1] not in self.manifest['task_ids']):
                raise CampaignError('Duplicate or unplanned solution admission')
            self.keys[key] = handle
            self.attempts[handle] = {'mode': key[0], 'task': key[1], 'calls': [], 'result': None, 'grade': None}
        elif kind == 'request_started':
            ticket = event.get('ticket')
            attempt = self.attempts.get(handle)
            amount = event.get('reserve_tokens')
            if (attempt is None or attempt['result'] is not None or ticket in self.calls
                    or type(amount) is not int or not 1 <= amount <= PILOT_CAP
                    or any(self.calls[t]['usage'] is None or not self.calls[t]['usage']['complete'] for t in attempt['calls'])
                    or self.budget()['charged_tokens'] + amount > self.effective_token_budget()):
                raise CampaignError('Invalid or over-budget model admission')
            self.calls[ticket] = {'handle': handle, 'reserve_tokens': amount, 'usage': None}
            attempt['calls'].append(ticket)
        elif kind == 'request_finished':
            call = self.calls.get(event.get('ticket'))
            if call is None or call['handle'] != handle or call['usage'] is not None:
                raise CampaignError('Duplicate or unknown model settlement')
            call['usage'] = usage_data(event.get('usage'))
        elif kind == 'solution_finished':
            attempt = self.attempts.get(handle)
            if (attempt is None or attempt['result'] is not None
                    or any(self.calls[t]['usage'] is None for t in attempt['calls'])):
                raise CampaignError('Solution completion has unfinished RPC or duplicate result')
            if not isinstance(event.get('result'), dict):
                raise CampaignError('Solution result must be public JSON metadata')
            public_data(event['result'])
            candidate = event.get('candidate')
            if candidate is not None:
                self._read_candidate(candidate)
            attempt['result'], attempt['candidate'] = event['result'], candidate
        elif kind == 'grade_finished':
            attempt = self.attempts.get(handle)
            if attempt is None or attempt['result'] is None or attempt['grade'] is not None:
                raise CampaignError('Grading must follow one persisted solution result')
            self._validate_grade(attempt, event.get('grade'))
            attempt['grade'] = event['grade']
        else:
            raise CampaignError('Unknown journal event type')
        self.events.append(event)

    def _append(self, kind, **fields):
        if self.closed:
            raise CampaignError('Campaign writer is closed')
        event = {'seq': len(self.events) + 1, 'type': kind, 'time': time.time(),
                 'manifest_fingerprint': self.manifest['manifest_fingerprint'],
                 'previous': self.events[-1]['event_fingerprint'] if self.events else None, **fields}
        event['event_fingerprint'] = fingerprint(event)
        raw = canonical(event) + b'\n'
        # Validate on a temporary replay before any append, then restore memory.
        # The actual state transition happens only after a complete fsynced write.
        old_attempts, old_calls, old_keys, old_events = self.attempts, self.calls, self.keys, self.events
        self.attempts, self.calls = json.loads(json.dumps(self.attempts)), json.loads(json.dumps(self.calls))
        self.keys, self.events = dict(self.keys), list(self.events)
        try:
            self._accept(event)
        finally:
            self.attempts, self.calls, self.keys, self.events = old_attempts, old_calls, old_keys, old_events
        try:
            offset = 0
            while offset < len(raw):
                offset += os.write(self.journal_fd, raw[offset:])
            os.fsync(self.journal_fd)
        except BaseException:
            self.closed = True  # Never issue another call after ambiguous local persistence.
            raise
        self._accept(event)
        return event

    def _current(self, handle):
        if handle not in self.owned_attempts:
            raise UnsafeResume('Only never-started solutions may start/continue paid work after reopening')
        attempt = self.attempts[handle]
        if attempt['result'] is not None:
            raise CampaignError('Solution already finished')
        return attempt

    def begin(self, mode, task):
        with self.lock:
            if (mode, task) in self.keys:
                raise UnsafeResume('Solution already started; never regenerate an ambiguous candidate')
            if mode not in self.manifest['modes'] or task not in self.manifest['task_ids']:
                raise CampaignError('Unplanned solution key')
            handle = uuid.uuid4().hex
            self._append('solution_started', handle=handle, mode=mode, task=task)
            self.owned_attempts.add(handle)
            return handle

    def begin_call(self, handle, reserve_tokens):
        with self.lock:
            attempt = self._current(handle)
            if type(reserve_tokens) is not int or not 1 <= reserve_tokens <= PILOT_CAP:
                raise CampaignError('Each RPC needs a positive bounded token reservation')
            if any(self.calls[t]['usage'] is None or not self.calls[t]['usage']['complete'] for t in attempt['calls']):
                raise UnsafeResume('A pending/unknown RPC must never be retried or continued')
            if self.budget()['charged_tokens'] + reserve_tokens > self.effective_token_budget():
                raise BudgetExceeded('Pilot token admission cap reached; no RPC was admitted')
            ticket = uuid.uuid4().hex
            self._append('request_started', handle=handle, ticket=ticket, reserve_tokens=reserve_tokens)
            self.owned_calls.add(ticket)
            return ticket

    def finish_call(self, ticket, usage=None):
        with self.lock:
            call = self.calls.get(ticket)
            if call is None or ticket not in self.owned_calls:
                raise UnsafeResume('Cannot settle an orphan RPC using guessed usage')
            normalized = usage_data(usage)
            if call['usage'] is not None:
                if call['usage'] != normalized:
                    raise CampaignError('RPC already settled with different usage')
                return
            self._append('request_finished', handle=call['handle'], ticket=ticket, usage=normalized)

    def _read_candidate(self, value):
        if (not isinstance(value, dict) or set(value) != {'path', 'sha256', 'bytes'}
                or not isinstance(value['sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', value['sha256'])
                or value['path'] != value['sha256'] + self.candidate_suffix
                or type(value['bytes']) is not int or not 0 <= value['bytes'] <= MAX_CODE_BYTES):
            raise CampaignError('Invalid candidate artifact descriptor')
        fd = os.open(self.artifacts / value['path'], os.O_RDONLY | os.O_NOFOLLOW)
        try:
            _regular(fd)
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                raw = stream.read(MAX_CODE_BYTES + 1)
            raw.decode('utf-8')
            if len(raw) != value['bytes'] or hashlib.sha256(raw).hexdigest() != value['sha256']:
                raise CampaignError('Candidate artifact differs from durable result')
            return raw.decode('utf-8')
        finally:
            os.close(fd)

    def finish(self, handle, result, code=None):
        with self.lock:
            self._current(handle)
            if not isinstance(result, dict):
                raise CampaignError('Solution result must be public JSON metadata')
            public_data(result)
            descriptor = None
            if code is not None:
                if not isinstance(code, str):
                    raise CampaignError('Candidate code must be UTF-8 text')
                raw = code.encode('utf-8')
                if len(raw) > MAX_CODE_BYTES:
                    raise CampaignError('Candidate exceeds artifact byte limit')
                digest = hashlib.sha256(raw).hexdigest()
                descriptor = {'path': digest + self.candidate_suffix, 'sha256': digest, 'bytes': len(raw)}
                try:
                    fd = os.open(self.artifacts / descriptor['path'], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                except FileExistsError:
                    self._read_candidate(descriptor)
                else:
                    try:
                        with os.fdopen(fd, 'wb', closefd=False) as stream:
                            stream.write(raw)
                            stream.flush()
                            os.fsync(fd)
                        _sync_dir(self.artifacts)
                    finally:
                        os.close(fd)
            self._append('solution_finished', handle=handle, result=result, candidate=descriptor)
            return descriptor

    @staticmethod
    def _validate_grade(attempt, grade):
        if (not isinstance(grade, dict) or type(grade.get('base_pass')) is not bool
                or type(grade.get('plus_pass')) is not bool):
            raise CampaignError('Grade must explicitly report base_pass and plus_pass booleans')
        if grade['plus_pass'] and attempt.get('candidate') is None:
            raise CampaignError('A missing candidate cannot pass code grading')
        public_data(grade)

    def record_grade(self, handle, grade):
        with self.lock:
            attempt = self.attempts.get(handle)
            if attempt is None or attempt['result'] is None:
                raise CampaignError('Persist candidate/result before grading')
            self._validate_grade(attempt, grade)
            if attempt['grade'] is not None:
                if attempt['grade'] != grade:
                    raise CampaignError('Solution already graded differently')
                return
            self._append('grade_finished', handle=handle, grade=grade)

    def remaining(self):
        with self.lock:
            return [(mode, task) for mode in self.manifest['modes'] for task in self.manifest['task_ids']
                    if (mode, task) not in self.keys]

    def candidate_code(self, handle):
        with self.lock:
            candidate = self.attempts[handle].get('candidate')
            return self._read_candidate(candidate) if candidate else None

    def effective_token_budget(self):
        """Immutable manifest cap by default; versioned subclasses may extend it."""
        return self.manifest['token_budget']

    def budget(self):
        with self.lock:
            known = held = unknown = charged = 0
            for call in self.calls.values():
                usage = call['usage']
                reported = usage['total_tokens'] if usage else 0
                known += reported
                if usage is not None and usage['complete']:
                    charged += reported
                else:
                    amount = max(call['reserve_tokens'], reported)
                    charged += amount
                    held += amount
                    unknown += 1
            cap = self.effective_token_budget()
            return {'token_budget': cap, 'charged_tokens': charged,
                    'known_tokens': known, 'held_tokens': held, 'unknown_calls': unknown,
                    'model_calls_started': len(self.calls), 'within_cap': charged <= cap}

    def summary(self):
        with self.lock:
            modes = {}
            for mode in self.manifest['modes']:
                rows = [attempt for attempt in self.attempts.values() if attempt['mode'] == mode]
                graded = [row for row in rows if row['grade'] is not None]
                def code_pass(row):
                    criterion = row['grade']
                    return (criterion['base_pass'] and criterion['plus_pass']
                            and criterion.get('pass', True) is True
                            and criterion.get('passed', True) is True and not criterion.get('error'))
                candidate_passed = sum(code_pass(row) for row in graded)
                passed = sum(code_pass(row) and row['result'].get('generation_success') is True
                             and row['result'].get('cleanup_ok') is True for row in graded)
                failed_without_grade = sum(row['result'] is not None and row['grade'] is None
                                           and (row['result'].get('generation_success') is False
                                                or row['result'].get('cleanup_ok') is False
                                                or row['result'].get('outcome') in ('error', 'failed', 'cancelled', 'budget_exhausted')) for row in rows)
                denominator = len(self.manifest['task_ids'])
                resolved = len(graded) + failed_without_grade
                uncertainty = denominator - resolved
                interval = None
                if resolved == denominator:
                    rate, z = passed / denominator, 1.959963984540054
                    center = (rate + z*z/(2*denominator)) / (1+z*z/denominator)
                    half = z * math.sqrt(rate*(1-rate)/denominator + z*z/(4*denominator**2)) / (1+z*z/denominator)
                    interval = [max(0, center-half), min(1, center+half)]
                modes[mode] = {'planned': denominator, 'started': len(rows),
                               'finished': sum(row['result'] is not None for row in rows), 'graded': len(graded),
                               'passed': passed, 'candidate_code_plus_pass': candidate_passed,
                               'unresolved': uncertainty,
                               'pass_fraction_planned_lower': passed/denominator,
                               'pass_fraction_planned_upper': (passed+uncertainty)/denominator,
                               'wilson_95': interval}
            return {'manifest_fingerprint': self.manifest['manifest_fingerprint'],
                    'dataset_sha256': self.manifest['dataset_sha256'], 'model': self.manifest['model'],
                    'seed': self.manifest['seed'], 'settings': self.manifest['settings'], 'budget': self.budget(),
                    'planned_solutions': len(self.manifest['modes']) * len(self.manifest['task_ids']),
                    'never_started': len(self.remaining()), 'modes': modes}

    def close(self):
        with getattr(self, 'lock', threading.RLock()):
            for attribute in ('journal_fd', 'lock_fd'):
                fd = getattr(self, attribute, None)
                if fd is not None:
                    os.close(fd)
                    setattr(self, attribute, None)
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
