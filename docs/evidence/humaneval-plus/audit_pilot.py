"""Independent data-only replay of the frozen HumanEval+ pilot journal.

No benchmark/runtime imports, candidate execution, Docker, SSH or provider calls.
An active append may leave a partial final line; only the complete captured prefix
is audited, with that limitation explicit. --require-complete rejects partial data
and stale/missing summaries. --output creates a NEW report, never overwrites one.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import statistics
import sys

DATASET_SHA256 = '42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f'
LIMIT = 1_000_000
MAX_READ = 64 * 1024 * 1024


class AuditError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise AuditError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(value).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, 'Duplicate JSON object field')
        result[key] = value
    return result


def decode(raw):
    def invalid(_):
        raise AuditError('Nonfinite JSON data')
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def read(path, limit=MAX_READ):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Input must be a single-link regular file')
        check(info.st_size <= limit, 'Input exceeds audit byte limit')
        # Fixed byte length: later appends do not enter this snapshot.
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(info.st_size)
        check(len(raw) == info.st_size, 'Input shrank during audit snapshot')
        return raw
    finally:
        os.close(fd)


def integer(value, minimum=0, maximum=1_000_000_000):
    return type(value) is int and minimum <= value <= maximum


def frozen_manifest(raw):
    manifest = decode(raw)
    fields = {'campaign_id', 'phase', 'task_ids', 'modes', 'seed', 'model', 'dataset_sha256',
              'settings', 'token_budget', 'manifest_fingerprint'}
    check(isinstance(manifest, dict) and set(manifest) == fields, 'Manifest fields differ from frozen pilot schema')
    body = {key: value for key, value in manifest.items() if key != 'manifest_fingerprint'}
    check(digest(encode(body)) == manifest['manifest_fingerprint'], 'Manifest fingerprint mismatch')
    check(manifest['phase'] == 'pilot' and integer(manifest['token_budget'], 1, LIMIT), 'Only the authorized <=1M pilot is auditable')
    check(manifest['dataset_sha256'] == DATASET_SHA256, 'Dataset is not the pinned official HumanEval+ release')
    check(manifest['modes'] == ['one-shot', 'plan-execute'], 'Expected the two frozen comparison modes')
    check(integer(manifest['seed'], 0, 2**63-1), 'Invalid pilot seed')
    tasks = [f'HumanEval/{i}' for i in range(164)]
    ranked = sorted(tasks, key=lambda task: (digest(f"humanevalplus-pilot-v1:{manifest['seed']}:{task}".encode()), task))
    expected = sorted(ranked[:20], key=lambda task: int(task.split('/')[1]))
    check(manifest['task_ids'] == expected, 'Pilot is not the deterministic 20-of-164 frozen selection')
    settings = manifest['settings']
    check(isinstance(settings, dict), 'Settings must be public frozen data')
    check(settings.get('dataset_version') == 'v0.1.10' and settings.get('evalplus_version') == '0.3.1', 'Unpinned dataset/checker version')
    check(settings.get('call_reservation') == 130000 and settings.get('max_request_bytes') == 100000, 'Reservation/request-byte assumptions changed')
    check(settings.get('generation') == {'temperature': 0, 'max_tokens': 4096}, 'Generation parameters changed')
    check(settings.get('parallel') == 1 and settings.get('agent_max_steps') == 16, 'Frozen policy/call limits changed')
    check(settings.get('mode_order') == 'alternate first mode by frozen task index; paired sequential', 'Unknown frozen mode order')
    source = settings.get('source_sha256')
    check(isinstance(source, dict) and source, 'Missing frozen source fingerprints')
    for name, value in source.items():
        check(isinstance(name, str) and not Path(name).is_absolute() and '..' not in Path(name).parts
              and isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value), 'Invalid source fingerprint record')
    return manifest


def planned_order(manifest):
    order = []
    for index, task in enumerate(manifest['task_ids']):
        modes = manifest['modes'] if index % 2 == 0 else list(reversed(manifest['modes']))
        order.extend((mode, task) for mode in modes)
    return order


def normalized_usage(value):
    check(isinstance(value, dict) and set(value) == {'complete', 'input_tokens', 'output_tokens', 'total_tokens'}, 'Invalid normalized usage fields')
    check(type(value['complete']) is bool and integer(value['total_tokens']), 'Invalid normalized total/completeness')
    left, right, total = value['input_tokens'], value['output_tokens'], value['total_tokens']
    check(all(part is None or integer(part) for part in (left, right)), 'Invalid split usage')
    check(total >= max(left or 0, right or 0), 'Usage erased known split count')
    if left is not None and right is not None:
        check(total == left + right, 'Split usage does not sum to total')
    return dict(value)


def budget(calls):
    known = held = charged = unknown = 0
    for call in calls.values():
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
    return {'charged_tokens': charged, 'known_tokens': known, 'held_tokens': held,
            'unknown_calls': unknown, 'model_calls_started': len(calls)}


def candidate(root, descriptor):
    check(isinstance(descriptor, dict) and set(descriptor) == {'path', 'sha256', 'bytes'}, 'Invalid candidate descriptor')
    sha = descriptor['sha256']
    check(isinstance(sha, str) and re.fullmatch('[0-9a-f]{64}', sha), 'Invalid candidate SHA')
    check(descriptor['path'] == sha + '.py' and integer(descriptor['bytes'], 0, 1048576), 'Unsafe candidate name/size')
    raw = read(root / 'candidates' / descriptor['path'], 1048576)
    check(digest(raw) == sha and len(raw) == descriptor['bytes'], 'Candidate artifact hash/length mismatch')
    raw.decode('utf-8')  # Data validation only. Never compile/import/execute it.


def valid_grade(value, has_candidate):
    check(isinstance(value, dict) and type(value.get('base_pass')) is bool
          and type(value.get('plus_pass')) is bool, 'Malformed grade criteria')
    check(not value['plus_pass'] or has_candidate, 'A missing candidate was marked as passing')
    return value


def code_pass(attempt):
    grade = attempt['grade']
    return (grade is not None and grade['base_pass'] and grade['plus_pass']
            and grade.get('pass', True) is True and grade.get('passed', True) is True
            and not grade.get('error'))


def strict_pass(attempt):
    result = attempt['result'] or {}
    return bool(code_pass(attempt) and result.get('generation_success') is True and result.get('cleanup_ok') is True)


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values) * fraction)-1)] if values else None


def mode_metrics(mode, attempts, calls):
    rows = [attempt for attempt in attempts.values() if attempt['mode'] == mode]
    finished = [attempt for attempt in rows if attempt['result'] is not None]
    graded = [attempt for attempt in rows if attempt['grade'] is not None]
    # A known runtime failure is already a strict failure even if grading awaits.
    known_failed = sum(attempt['grade'] is None and
                       (attempt['result'].get('generation_success') is False
                        or attempt['result'].get('cleanup_ok') is False
                        or attempt['result'].get('outcome') in ('error','failed','cancelled','budget_exhausted'))
                       for attempt in finished)
    unresolved = 20 - len(graded) - known_failed
    passed = sum(strict_pass(attempt) for attempt in graded)
    durations = [attempt['result']['duration_ms'] for attempt in finished
                 if type(attempt['result'].get('duration_ms')) in (int,float)
                 and math.isfinite(attempt['result']['duration_ms']) and attempt['result']['duration_ms'] >= 0]
    tickets = [ticket for attempt in rows for ticket in attempt['calls']]
    selected = {ticket: calls[ticket] for ticket in tickets}
    metrics = {'planned': 20, 'started': len(rows), 'finished': len(finished), 'graded': len(graded),
               'passed': passed, 'candidate_code_plus_pass': sum(bool(code_pass(attempt)) for attempt in graded),
               'unresolved': unresolved, 'pass_fraction_planned_lower': passed/20,
               'pass_fraction_planned_upper': (passed+unresolved)/20,
               'duration_N': len(durations), 'median_duration_ms': statistics.median(durations) if durations else None,
               'p95_duration_ms_nearest_rank': percentile(durations, .95), **budget(selected)}
    if unresolved == 0:
        z, n, rate = statistics.NormalDist().inv_cdf(.975), 20, passed/20
        factor = 1+z*z/n
        center = (rate+z*z/(2*n))/factor
        half = z*math.sqrt(rate*(1-rate)/n+z*z/(4*n*n))/factor
        metrics['wilson_95'] = [max(0,center-half),min(1,center+half)]
    else:
        metrics['wilson_95'] = None
    return metrics


def audit(root, *, source_root=None, require_complete=False):
    root = Path(root)
    manifest_raw = read(root / 'manifest.json', 1048576)
    manifest = frozen_manifest(manifest_raw)
    planned = planned_order(manifest)
    raw = read(root / 'events.jsonl')
    cut = raw.rfind(b'\n')+1
    prefix, tail = raw[:cut], raw[cut:]
    attempts, calls, keys, order = {}, {}, {}, []
    previous = None
    seq = 0
    for line in prefix.splitlines():
        event = decode(line)
        check(isinstance(event, dict), 'Journal event is not an object')
        body = {key:value for key,value in event.items() if key != 'event_fingerprint'}
        check(event.get('event_fingerprint') == digest(encode(body)), 'Journal event fingerprint mismatch')
        seq += 1
        check(event.get('seq') == seq and event.get('previous') == previous
              and event.get('manifest_fingerprint') == manifest['manifest_fingerprint'], 'Journal identity/sequence/hash chain mismatch')
        previous = event['event_fingerprint']
        handle, kind = event.get('handle'), event.get('type')
        check(isinstance(handle,str) and re.fullmatch('[0-9a-f]{32}',handle), 'Invalid solution handle')
        if kind == 'solution_started':
            key = (event.get('mode'),event.get('task'))
            check(key in planned and key not in keys and handle not in attempts, 'Duplicate/unplanned solution key or handle')
            check(key == planned[len(order)], 'Frozen alternating paired task/mode order changed')
            check(all(a['result'] is not None for a in attempts.values()),
                  'Another solution started while an older solution was unfinished despite frozen parallel=1')
            order.append(key)
            keys[key] = handle
            attempts[handle] = {'mode':key[0],'task':key[1],'calls':[],'result':None,'grade':None,'candidate':None}
        elif kind == 'request_started':
            check(handle in attempts and attempts[handle]['result'] is None, 'RPC lacks an active admitted solution')
            attempt = attempts[handle]
            ticket, amount = event.get('ticket'), event.get('reserve_tokens')
            check(isinstance(ticket,str) and re.fullmatch('[0-9a-f]{32}',ticket) and ticket not in calls, 'Duplicate/invalid model ticket')
            check(amount == manifest['settings']['call_reservation'], 'Per-RPC reservation differs from frozen settings')
            check(all(calls[t]['usage'] is not None and calls[t]['usage']['complete'] for t in attempt['calls']),
                  'Another RPC followed an unfinished/unknown RPC in the same solution')
            maximum = 1 if attempt['mode'] == 'one-shot' else 16
            check(len(attempt['calls']) < maximum, 'Frozen per-solution model call limit exceeded')
            check(budget(calls)['charged_tokens'] + amount <= manifest['token_budget'], 'RPC admitted without sufficient global conservative headroom')
            calls[ticket] = {'handle':handle,'reserve_tokens':amount,'usage':None,'index':len(attempt['calls'])+1}
            attempt['calls'].append(ticket)
        elif kind == 'request_finished':
            ticket = event.get('ticket')
            check(ticket in calls and calls[ticket]['handle'] == handle and calls[ticket]['usage'] is None,
                  'Settlement lacks a unique preceding RPC intent')
            calls[ticket]['usage'] = normalized_usage(event.get('usage'))
        elif kind == 'solution_finished':
            check(handle in attempts and attempts[handle]['result'] is None, 'Duplicate/unstarted solution completion')
            attempt = attempts[handle]
            check(all(calls[t]['usage'] is not None for t in attempt['calls']), 'Solution finished with an unsettled RPC')
            check(isinstance(event.get('result'),dict), 'Invalid solution result')
            descriptor = event.get('candidate')
            if descriptor is not None:
                candidate(root,descriptor)
            attempt.update(result=event['result'],candidate=descriptor)
        elif kind == 'grade_finished':
            check(handle in attempts and attempts[handle]['result'] is not None and attempts[handle]['grade'] is None,
                  'Grading preceded persisted candidate/result or repeated an existing grade')
            attempt = attempts[handle]
            grade = valid_grade(event.get('grade'),attempt['candidate'] is not None)
            if 'task_id' in grade:
                check(grade['task_id'] == attempt['task'], 'Grade task ID differs from candidate task')
            if 'source_sha256' in grade:
                expected_sha = attempt['candidate']['sha256'] if attempt['candidate'] is not None else digest(b'')
                check(grade['source_sha256'] == expected_sha, 'Graded source SHA differs from persisted candidate')
            attempt['grade'] = grade
        else:
            raise AuditError('Unknown journal record type')
        check(budget(calls)['charged_tokens'] <= manifest['token_budget'], 'Reported/held token accounting exceeded the authorized pilot cap')
    global_budget = {'token_budget':manifest['token_budget'],**budget(calls),'within_cap':True}
    modes = {mode:mode_metrics(mode,attempts,calls) for mode in manifest['modes']}
    complete = (not tail and len(attempts) == 40
                and all(a['result'] is not None and a['grade'] is not None for a in attempts.values())
                and not any(call['usage'] is None for call in calls.values()))
    transcripts = {'requests_checked':0,'responses_checked':0,'missing_request_tickets':[],
                   'complete_usage_without_response_tickets':[],'response_usage_differences':[]}
    for ticket,call in calls.items():
        folder = root/'transcripts'/call['handle']
        request_path = folder/f"{call['index']:03}-request.json"
        if request_path.exists():
            request = decode(read(request_path,1048576))
            check(isinstance(request,dict) and set(request) == {'v','op','messages','tools'}
                  and request['v'] == 0 and request['op'] == 'complete', 'Malformed saved model request')
            check(len(json.dumps(request,ensure_ascii=True,allow_nan=False).encode()) <= manifest['settings']['max_request_bytes'],
                  'Saved model request exceeded frozen serialization byte bound')
            transcripts['requests_checked'] += 1
        else:
            transcripts['missing_request_tickets'].append(ticket)
        response_path = folder/f"{call['index']:03}-response.json"
        if response_path.exists():
            response = decode(read(response_path,6*1048576))
            check(isinstance(response,dict), 'Malformed saved model response')
            raw_usage = response.get('usage')
            values = ({name:value for name,value in raw_usage.items()
                       if name in ('prompt_tokens','completion_tokens','total_tokens') and integer(value)}
                      if isinstance(raw_usage,dict) else {})
            if not values:
                expected = {'complete':False,'total_tokens':0}
            else:
                total = values.get('total_tokens')
                split = values.get('prompt_tokens',0)+values.get('completion_tokens',0)
                inconsistent = total is None or total < split or (all(k in values for k in ('prompt_tokens','completion_tokens')) and total != split)
                expected = {'complete':not inconsistent and response.get('usage_complete') is not False,
                            'total_tokens':max(total or 0,split)}
            observed = call['usage']
            if observed is not None and any(observed[key] != value for key,value in expected.items()):
                transcripts['response_usage_differences'].append(ticket)
            transcripts['responses_checked'] += 1
        elif call['usage'] is not None and call['usage']['complete']:
            transcripts['complete_usage_without_response_tickets'].append(ticket)
    check(not transcripts['response_usage_differences'], 'Journal settlement disagrees with saved raw response usage/completeness')
    source = {'manifest_files':len(manifest['settings']['source_sha256']),'checked':False}
    if source_root is not None:
        source_root = Path(source_root).resolve()
        for name, sha in manifest['settings']['source_sha256'].items():
            file = source_root/name
            check(file.resolve().is_relative_to(source_root), 'Source path escapes the source root')
            check(digest(read(file,4*1048576)) == sha, 'Frozen source fingerprint differs: ' + name)
        source['checked'] = True
    summary_report = {'present':False,'aligned_with_snapshot':None,'differences':[]}
    summary_path = root/'summary.json'
    if summary_path.exists():
        summary_raw = read(summary_path)
        summary = decode(summary_raw)
        differences = []
        for name,value in global_budget.items():
            if summary.get('budget',{}).get(name) != value:
                differences.append('budget.'+name)
        for mode,metrics in modes.items():
            for name in ('planned','started','finished','graded','passed','candidate_code_plus_pass','unresolved',
                         'pass_fraction_planned_lower','pass_fraction_planned_upper'):
                if summary.get('modes',{}).get(mode,{}).get(name) != metrics[name]:
                    differences.append('modes.'+mode+'.'+name)
            expected_ci = metrics['wilson_95']
            actual_ci = summary.get('modes',{}).get(mode,{}).get('wilson_95')
            if expected_ci is None:
                ci_matches = actual_ci is None
            else:
                ci_matches = (isinstance(actual_ci,list) and len(actual_ci) == 2
                              and all(type(a) in (int,float) and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12)
                                      for a,b in zip(actual_ci,expected_ci)))
            if not ci_matches:
                differences.append('modes.'+mode+'.wilson_95')
            perf = summary.get('performance',{}).get(mode,{})
            for name,expected in (('reported_tokens',metrics['known_tokens']),('model_calls',metrics['model_calls_started']),
                                  ('median_duration_ms',metrics['median_duration_ms'])):
                if perf.get(name) != expected:
                    differences.append('performance.'+mode+'.'+name)
        expected_rows = [{'handle':handle,'mode':attempt['mode'],'task':attempt['task'],
                          'result':attempt['result'],'candidate':attempt['candidate'],'grade':attempt['grade']}
                         for handle,attempt in attempts.items()]
        if summary.get('attempts') != expected_rows:
            differences.append('attempts')
        if summary.get('manifest_fingerprint') != manifest['manifest_fingerprint']:
            differences.append('manifest_fingerprint')
        if summary.get('planned_solutions') != 40:
            differences.append('planned_solutions')
        if summary.get('never_started') != 40-len(attempts):
            differences.append('never_started')
        if summary.get('complete') != complete:
            differences.append('complete')
        summary_report = {'present':True,'sha256':digest(summary_raw),'aligned_with_snapshot':not differences,'differences':differences}
    if require_complete:
        check(complete,'Pilot is incomplete; no final 40-solution audit is available')
        check(summary_report['present'] and summary_report['aligned_with_snapshot'], 'Final summary missing or disagrees with independent journal replay')
    missing = [{'mode':mode,'task':task} for mode,task in planned if (mode,task) not in keys]
    return {'auditor':'independent-stdlib-humanEvalPlus-pilot-v1',
            'auditor_code_sha256':digest(read(Path(__file__),1048576)),'valid_journal_prefix':True,
            'captured_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'scope':'20 deterministic HumanEval+ tasks x 2 modes; not full164, no leaderboard-rank claim',
            'manifest_fingerprint':manifest['manifest_fingerprint'],'manifest_file_sha256':digest(manifest_raw),
            'dataset_sha256':manifest['dataset_sha256'],'model':manifest['model'],'seed':manifest['seed'],
            'snapshot':{'bytes':len(raw),'sha256':digest(raw),'complete_prefix_sha256':digest(prefix),
                        'events':seq,'last_event_fingerprint':previous,'incomplete_tail_bytes':len(tail)},
            'planned_solutions':40,'started':len(attempts),'finished':sum(a['result'] is not None for a in attempts.values()),
            'graded':sum(a['grade'] is not None for a in attempts.values()),'complete':complete,
            'budget':global_budget,'modes':modes,'source':source,'transcripts':transcripts,
            'summary':summary_report,'never_started':missing,
            'unfinished_handles':[handle for handle,a in attempts.items() if a['result'] is None],
            'unsettled_tickets':[ticket for ticket,call in calls.items() if call['usage'] is None],
            'resume_evidence':'Unique solution keys and no next RPC after pending/unknown usage are verified. Process restart boundaries are not recorded in this journal; independent process-level no-resume attestation is unavailable.',
            'candidate_execution':False,'paid_calls_by_auditor':0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign',type=Path,required=True)
    parser.add_argument('--source-root',type=Path)
    parser.add_argument('--require-complete',action='store_true')
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.campaign,source_root=args.source_root,require_complete=args.require_complete)
    except (AuditError,OSError,ValueError,KeyError,TypeError,UnicodeError) as exc:
        print(json.dumps({'valid_journal_prefix':False,'error_type':type(exc).__name__,
                          'error':str(exc),'candidate_execution':False,'paid_calls_by_auditor':0}),file=sys.stderr)
        raise SystemExit(2) from None
    text = json.dumps(result,indent=2,allow_nan=False)+'\n'
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
    else:
        print(text,end='')


if __name__ == '__main__':
    main()
