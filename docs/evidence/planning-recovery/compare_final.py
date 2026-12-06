"""Data-only descriptive comparison: sealed HE328 and three-phase BAF234.

No runtime imports, candidate execution, provider/Docker calls or input writes.
Partial runs retain every planned denominator; --require-complete refuses them.
Epoch helpers preserve the independent planning-full reader's receipt checks.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent/'planning-full'))
from aggregate_full import aggregate as he_union, original_phase
from aggregate_recovery import aggregate as baf_union
from analyze_results import checker_pass, quality, strict_outcome, timing, validate_rows
from audit_experiment import (MODES, budget, campaign_read, check, decode, digest,
                              encode, planned_order, read, safe_name)

BAF_BASES = [f'B{g}.{v}' for g in range(1,9) for v in range(1,5)] + [f'B9.{v}' for v in range(1,4)] + [f'C{v}' for v in range(1,5)]
HE_BASES = [f'HumanEval/{n}' for n in range(164)]
TIMING_DEFINITION = ('Saved collector result.duration_ms: workspace/runtime setup, generation, model/tools, '
    'synchronous transcripts, runtime cleanup and snapshot/events/plan persistence. Excludes independent grading, '
    'subsequent campaign.finish, summary/report, batch cleanup and between-batch gaps. '
    'Not Harness terminal duration, model-only latency or campaign wall-clock. Median uses all finite nonnegative '
    'finished durations; p95 nearest rank ceil(0.95*N); missing durations remain unknown. No pooled epoch speed ratio.')

def journal_rows(raw):
    check(not raw or raw.endswith(b'\n'), 'Need a complete journal record boundary')
    return [decode(line) for line in raw.splitlines()]

def accounting_for(events, handles):
    """Derive costs from already independently validated journal settlements."""
    calls = {}
    for event in events:
        if event.get('handle') not in handles:
            continue
        if event['type'] == 'request_started':
            calls[event['ticket']] = {'reserve_tokens': event['reserve_tokens'], 'usage': None}
        elif event['type'] == 'request_finished':
            check(event['ticket'] in calls and calls[event['ticket']]['usage'] is None,
                  'Settlement lacks a unique selected request')
            calls[event['ticket']]['usage'] = event['usage']
    result = budget(calls)
    result['partial_reported_overlap_tokens'] = (result['known_tokens'] + result['held_tokens']
                                                - result['charged_tokens'])
    result['unsettled_calls'] = sum(call['usage'] is None for call in calls.values())
    return result

def checker_outcome(row):
    if row is None or row['grade'] is None:
        return None
    return checker_pass(row)

def paired(rows, keys, outcome):
    index = {(row['mode'], row['key']): row for row in rows}
    counts = Counter(planned_pairs=len(keys), resolved_pairs=0, candidate_wins=0,
                     reference_wins=0, ties_both_pass=0, ties_both_fail=0, unresolved_pairs=0)
    cells = []
    for key in keys:
        left, right = (outcome(index.get((mode, key))) for mode in MODES)
        label = ('unresolved_pairs' if left is None or right is None else 'candidate_wins'
                 if right and not left else 'reference_wins' if left and not right
                 else 'ties_both_pass' if left else 'ties_both_fail')
        counts[label] += 1
        counts['resolved_pairs'] += label != 'unresolved_pairs'
        cells.append({'key': key, 'reference': left, 'candidate': right, 'comparison': label})
    counts['ties'] = counts['ties_both_pass'] + counts['ties_both_fail']
    return {'counts': dict(counts), 'cells': cells}

def epoch_binding(manifest, raw, stop_raw, resume_raw, quiescent_raw):
    """Bind epochs by immutable journal prefix, never by outcome or wall time."""
    benchmark = manifest['settings']['benchmark']
    check(benchmark in ('humaneval', 'baf'), 'Unknown epoch benchmark')
    boundary_count = 38 if benchmark == 'humaneval' else 100
    expected_status = 'stopped_between_batches' if benchmark == 'humaneval' else 'controller_failed'
    stop, resume, quiet = map(decode, (stop_raw, resume_raw, quiescent_raw))
    snapshot = stop['snapshot']
    n = snapshot['bytes']
    check(type(n) is int and 0 <= n <= len(raw), 'Invalid stop prefix length')
    prefix = raw[:n]
    check(stop['valid_journal_prefix'] is True and stop['benchmark'] == benchmark
          and stop['manifest_fingerprint'] == manifest['manifest_fingerprint']
          and stop['started'] == stop['finished'] == stop['graded'] == boundary_count
          and not stop['unfinished_handles'] and not stop['unsettled_tickets']
          and snapshot['incomplete_tail_bytes'] == 0
          and digest(prefix) == snapshot['sha256'] == snapshot['complete_prefix_sha256']
          and resume['journal_prefix_sha256'] == snapshot['sha256'],
          'Stop/resume receipt does not bind the exact benchmark-specific closed prefix')
    events = journal_rows(prefix)
    starts = [event for event in events if event['type'] == 'solution_started']
    handles = {event['handle'] for event in starts}
    check(len(events) == snapshot['events'] and len(starts) == len(handles) == boundary_count
          and events[-1]['event_fingerprint'] == snapshot['last_event_fingerprint']
          and {event['handle'] for event in events if event['type'] == 'solution_finished'} == handles
          and {event['handle'] for event in events if event['type'] == 'grade_finished'} == handles,
          'Stop receipt event/handle counts differ from original bytes')
    schedule = planned_order(manifest)
    check([(event['mode'], event['task']) for event in starts] == schedule[:boundary_count],
          'Stop prefix differs from the frozen benchmark-specific first slots')
    expected_next = [{'mode': mode, 'task': key} for mode, key in schedule[boundary_count:boundary_count + 2]]
    check(resume['native_started'] == boundary_count and resume['native_never_started'] == len(schedule) - boundary_count
          and resume['next_slots'] == expected_next and resume['settings_changed'] is False
          and resume['retried_started_slots'] is False and resume['proxy_completion_probe_calls'] == 0
          and resume['budget_grants'] == stop['budget']['budget_grants'] == 0
          and type(resume['source_commit']) is str and len(resume['source_commit']) == 40
          and all(character in '0123456789abcdef' for character in resume['source_commit']),
          'Resume declaration changed schedule, source/settings or calls')
    check(quiet['operator_status'] == expected_status
          and quiet['public_proxy_metadata_matches_frozen'] is True
          and quiet['source_matches_frozen'] is True
          and quiet['source_files'] == len(manifest['settings']['source_sha256'])
          and quiet['provider_completion_calls'] == 0 and quiet['processes_killed'] is False
          and quiet['profiles_changed'] is False and quiet['container']['running'] is True
          and not quiet['container']['exec_ids']
          and quiet['container']['image'] == manifest['settings']['model_proxy']['image_id']
          and quiet['container']['id'] == manifest['settings']['model_proxy']['container_id'],
          'Quiescent receipt does not establish the declared unchanged zero-call check')
    check(datetime.fromisoformat(quiet['captured_at_utc']) <= datetime.fromisoformat(resume['captured_at_utc']),
          'Quiescent check must precede declared resume')
    return handles, {'benchmark': benchmark, 'pre_resume_native_attempts': boundary_count, 'journal_prefix_bytes': n,
                     'journal_prefix_sha256': digest(prefix), 'stop_receipt_sha256': digest(stop_raw),
                     'resume_receipt_sha256': digest(resume_raw), 'quiescent_receipt_sha256': digest(quiescent_raw),
                     'source_commit_declared': resume['source_commit'],
                     'scope': 'Receipt-bound administrative chronology, not proof of failure root cause or authorization'}

def terminal_record(root, row):
    """Read terminal metadata only, never candidate code or model content."""
    result = row['result']
    if result is None:
        return {'source': 'not_finished', 'kind': None, 'category': None, 'terminal_sha256': None}
    name = result.get('events_path')
    if name is None:
        return {'source': 'result_without_event_path', 'kind': result.get('error_kind'),
                'category': None, 'terminal_sha256': None}
    check(type(name) is str, 'Invalid terminal event path')
    parts = safe_name(name)
    check(tuple(parts) == ('runs', row['handle'], 'events.json'), 'Unexpected terminal event location')
    raw = campaign_read(root, root.joinpath(*parts))
    events = decode(raw)
    check(type(events) is list, 'Expected a saved event list')
    finals = [event for event in events if type(event) is dict and event.get('type') == 'result'
              and event.get('run_id') == result.get('run_id')]
    check(len(finals) == 1, 'Finished run lacks a unique matching terminal event')
    final = finals[0]
    check(final.get('session_id') == result.get('session_id')
          and final.get('outcome') == result.get('outcome')
          and (final.get('error') or {}).get('kind') == result.get('error_kind'),
          'Terminal metadata differs from saved result')
    error = final.get('error') or {}
    details = error.get('details') or {}
    check(type(error) is dict and type(details) is dict, 'Malformed terminal error metadata')
    return {'source': 'saved_terminal_event', 'event_seq': final['seq'],
            'kind': error.get('kind'), 'category': details.get('category'),
            'usage_complete': details.get('usage_complete'),
            'request_maybe_sent': details.get('request_maybe_sent'),
            'finish_reason': details.get('finish_reason'), 'http_status': details.get('http_status'), 'terminal_sha256': digest(raw)}


def outcome(row, metric):
    if metric == 'strict':
        return strict_outcome(row)
    if row is None or row['grade'] is None:
        return None
    if metric == 'checker':
        return checker_pass(row)
    check(metric in ('base', 'plus'), 'Unknown outcome metric')
    return bool(row['candidate'] is not None and not row['grade'].get('error')
                and row['grade'].get(metric+'_pass') is True)


def policy_metrics(rows, planned):
    check(len(rows) <= planned, 'Observed policy rows exceed frozen denominator')
    result = quality(rows, planned)
    for metric in ('strict', 'checker', 'base', 'plus'):
        observed = [outcome(row, metric) for row in rows]
        passed = sum(value is True for value in observed)
        resolved = sum(value is not None for value in observed)
        result[metric] = {'passed': passed, 'resolved': resolved, 'planned': planned,
                          'unresolved': planned-resolved, 'failed': resolved-passed,
                          'fraction_planned_lower': passed/planned,
                          'fraction_planned_upper': (passed+planned-resolved)/planned}
    return result


def load_phase(root, label, keys=None):
    root = Path(root)
    blobs = {name: campaign_read(root, root/(name+'.json' if name != 'events' else 'events.jsonl'))
             for name in ('manifest', 'summary', 'events')}
    manifest, summary = decode(blobs['manifest']), decode(blobs['summary'])
    rows = validate_rows(summary, set(manifest['task_ids']))
    check(summary['manifest_fingerprint'] == manifest['manifest_fingerprint'], 'Phase manifest/summary differs')
    keys = list(manifest['task_ids'] if keys is None else keys)
    check(all(row['key'] in keys for row in rows), 'Selected prefix omitted an observed row')
    events = journal_rows(blobs['events'])
    return {'label': label, 'root': root, 'manifest': manifest, 'summary': summary,
            'keys': keys, 'rows': rows, 'events': events,
            'hashes': {name: digest(raw) for name, raw in blobs.items()}, 'blobs': blobs}


def assert_stable(phases):
    for phase in phases:
        for name, sha in phase['hashes'].items():
            filename = name+'.json' if name != 'events' else 'events.jsonl'
            check(digest(campaign_read(phase['root'], phase['root']/filename)) == sha,
                  'Inputs advanced while reporting; use a stable between-batch snapshot')


def phase_table(phase, *, label=None, selected=None, keys=None):
    rows = phase['rows'] if selected is None else selected
    keys = phase['keys'] if keys is None else keys
    result = {'phase': label or phase['label'], 'planned_solutions': 2*len(keys), 'policies': {}}
    for mode in MODES:
        chosen = [row for row in rows if row['mode'] == mode]
        costs = accounting_for(phase['events'], {row['handle'] for row in chosen})
        costs['active_unsettled_calls'] = costs.pop('unsettled_calls')
        costs['settled_incomplete_calls'] = costs['unknown_calls']-costs['active_unsettled_calls']
        result['policies'][mode] = {'quality': policy_metrics(chosen, len(keys)),
                                    'tokens': costs, 'timing': timing(chosen)}
    return result


def benchmark_table(name, phases, bases, repeats):
    full_keys = [f'{base}@{repeat}' for base in bases for repeat in range(1,repeats+1)]
    planned_owner, rows, handles = {}, [], set()
    tickets = set()
    for phase in phases:
        for key in phase['keys']:
            check(key in full_keys and key not in planned_owner, 'Duplicate/foreign planned key across phases')
            planned_owner[key] = phase['label']
        for row in phase['rows']:
            check(row['handle'] not in handles, 'Attempt handle reused across phases')
            handles.add(row['handle']); rows.append(row)
        for event in phase['events']:
            if event['type'] == 'request_started':
                check(event['ticket'] not in tickets, 'RPC ticket reused across phases')
                tickets.add(event['ticket'])
    check(set(planned_owner) == set(full_keys), 'Phase union does not cover the entire frozen benchmark')
    index = {(row['mode'], row['key']): row for row in rows}
    check(len(index) == len(rows), 'Duplicate observed slot; never choose the better retry')
    cost = {key: 0 for key in ('charged_tokens','known_tokens','held_tokens','unknown_calls','model_calls_started','unsettled_calls')}
    for phase in phases:
        current = accounting_for(phase['events'], {row['handle'] for row in phase['rows']})
        for key in cost:
            cost[key] += current[key]
        for key in ('charged_tokens','known_tokens','held_tokens','unknown_calls','model_calls_started'):
            check(current[key] == phase['summary']['budget'][key], 'Recomputed phase costs differ from saved summary')
    cost['active_unsettled_calls'] = cost.pop('unsettled_calls')
    cost['settled_incomplete_calls'] = cost['unknown_calls']-cost['active_unsettled_calls']
    cost['partial_reported_overlap_tokens'] = cost['known_tokens']+cost['held_tokens']-cost['charged_tokens']
    check(cost['partial_reported_overlap_tokens'] >= 0, 'Known/held accounting inconsistency')
    matrix = []
    for base in bases:
        entry = {'task': base, 'policies': {}, 'repeats': []}
        for mode in MODES:
            chosen = [row for row in rows if row['mode'] == mode and row['task'] == base]
            entry['policies'][mode] = policy_metrics(chosen, repeats)
        for repeat in range(1,repeats+1):
            key = f'{base}@{repeat}'
            entry['repeats'].append({'key': key, 'phase': planned_owner[key], 'policies': {
                mode: {metric: outcome(index.get((mode,key)), metric) for metric in ('strict','checker','base','plus')}
                for mode in MODES}})
        matrix.append(entry)
    failures, taxonomy = [], Counter()
    for phase in phases:
        for row in phase['rows']:
            strict = outcome(row, 'strict')
            if strict is None or strict:
                continue
            terminal = terminal_record(phase['root'], row)
            runtime_ok = (row['result']['generation_success'] is True and row['result']['cleanup_ok'] is True
                          and row['result'].get('outcome','success') == 'success')
            category = ('checker_failure' if runtime_ok else 'runtime_failure_with_checker_pass'
                        if checker_pass(row) else 'runtime_failure')
            item = {'phase': phase['label'], 'mode': row['mode'], 'key': row['key'], 'handle': row['handle'],
                    'classification': category, 'terminal': terminal,
                    'checker': outcome(row,'checker'), 'base': outcome(row,'base'), 'plus': outcome(row,'plus')}
            failures.append(item)
            taxonomy[(phase['label'],row['mode'],category,terminal.get('kind'),terminal.get('category'),terminal.get('finish_reason'))] += 1
    resolved = sum(outcome(row,'strict') is not None for row in rows)
    complete = (len(rows) == 2*len(full_keys) and all(row['result'] is not None and row['grade'] is not None for row in rows)
                and cost['active_unsettled_calls'] == 0)
    return {'benchmark': name, 'complete': complete, 'planned_solutions': 2*len(full_keys),
            'started': len(rows), 'finished': sum(row['result'] is not None for row in rows),
            'graded': sum(row['grade'] is not None for row in rows), 'never_started': 2*len(full_keys)-len(rows),
            'unresolved_strict': 2*len(full_keys)-resolved,
            'policies': {mode: policy_metrics([row for row in rows if row['mode']==mode],len(full_keys)) for mode in MODES},
            'paired': {metric: paired(rows,full_keys,lambda row,metric=metric:outcome(row,metric))
                       for metric in ('strict','checker','base','plus')},
            'budget': cost, 'phase_tables': [phase_table(phase) for phase in phases],
            'metric_semantics': ('BAF uses its independent checker; stored base/plus fields are aliases, not independent HumanEval tests.' if name == 'baf' else 'HumanEval Base and Plus are distinct saved-code test suites; strict additionally requires successful generation/cleanup.'),
            'matrix': matrix, 'strict_failures': failures,
            'failure_taxonomy': [{'phase': key[0], 'mode': key[1], 'classification': key[2], 'kind': key[3],
                                  'category': key[4], 'finish_reason': key[5], 'count': count}
                                 for key,count in taxonomy.items()]}


def derive(*, he_native, recovery, source_root, old_source_root,
           he_boundary_audit, he_resume_receipt, he_quiescent_receipt, require_complete=False):
    source_root, old_source_root = Path(source_root), Path(old_source_root)
    he = he_union(Path(he_native), source_root=old_source_root, require_complete=True)
    baf = baf_union(Path(recovery), source_root=source_root, old_source_root=old_source_root,
                    require_complete=require_complete)
    he_new = load_phase(he_native, 'HE_native')
    he_pilot_root = old_source_root.joinpath(*safe_name(he['original_receipts']['archive_root']))
    he_old = load_phase(he_pilot_root, 'HE_historical_pilot')
    baf_new = load_phase(recovery, 'BAF_recovery_VM_epoch')
    refs = baf_new['manifest']['settings']['reuse_refs']
    baf_old = load_phase(source_root.joinpath(*safe_name(refs[0]['archive_root'])), 'BAF_historical_pilot')
    baf_stop = load_phase(source_root.joinpath(*safe_name(refs[1]['archive_root'])), 'BAF_original_stop100', refs[1]['task_ids'])
    phases = [he_old, he_new, baf_old, baf_stop, baf_new]
    check(he_new['hashes']['manifest'] == he['native_audit']['manifest_file_sha256']
          and he_new['hashes']['summary'] == he['native_audit']['summary']['sha256']
          and he_new['hashes']['events'] == he['native_audit']['snapshot']['sha256'], 'HE moved after independent audit')
    check(baf_new['hashes']['manifest'] == baf['native_audit']['manifest_file_sha256']
          and baf_new['hashes']['summary'] == baf['native_audit']['summary']['sha256']
          and baf_new['hashes']['events'] == baf['native_audit']['snapshot']['sha256'], 'Recovery moved after independent audit')
    pre_handles, boundary = epoch_binding(he_new['manifest'], he_new['blobs']['events'],
        read(Path(he_boundary_audit)), read(Path(he_resume_receipt)), read(Path(he_quiescent_receipt)))
    he_table = benchmark_table('humaneval', [he_old,he_new], HE_BASES, 1)
    baf_table = benchmark_table('baf', [baf_old,baf_stop,baf_new], BAF_BASES, 3)
    pre_keys = list(dict.fromkeys(row['key'] for row in he_new['rows'] if row['handle'] in pre_handles))
    post_keys = [key for key in he_new['keys'] if key not in pre_keys]
    he_table['phase_tables'] = [phase_table(he_old),
        phase_table(he_new,label='HE_native_pre_quiescent',selected=[r for r in he_new['rows'] if r['handle'] in pre_handles],keys=pre_keys),
        phase_table(he_new,label='HE_native_post_quiescent',selected=[r for r in he_new['rows'] if r['handle'] not in pre_handles],keys=post_keys)]
    he_table['epoch_boundary'] = boundary
    for table, audited, cap in ((he_table,he['combined_budget'],6_000_000),(baf_table,baf['combined_budget'],9_000_000)):
        for key in ('charged_tokens','known_tokens','held_tokens','unknown_calls','model_calls_started'):
            check(table['budget'][key] == audited[key], 'Derived full accounting differs from independent union')
        check(table['budget']['charged_tokens'] <= cap, 'Benchmark allocation exceeded')
        table['budget']['authorized_limit'] = cap
    check(he_table['complete'] == he['full_complete'] and baf_table['complete'] == baf['full_complete'], 'Completion differs from independent audits')
    complete = he_table['complete'] and baf_table['complete']
    check(not require_complete or complete, 'Incomplete cohort: retain all planned denominators; no final completion claim')
    global_cost = {key: he_table['budget'][key]+baf_table['budget'][key] for key in (
        'charged_tokens','known_tokens','held_tokens','unknown_calls','model_calls_started','active_unsettled_calls','settled_incomplete_calls')}
    global_cost.update(authorized_limit=15_000_000,scope='Funding only; HE and BAF quality is never pooled')
    check(global_cost['charged_tokens'] <= global_cost['authorized_limit'], 'Combined authorized allocation exceeded')
    assert_stable(phases)
    return {'analysis':'planning-recovery-final-comparison-v1','created_at_utc':datetime.now(timezone.utc).isoformat(),
            'helper_sha256':digest(read(Path(__file__),1048576)), 'status':'COMPLETE' if complete else 'PARTIAL',
            'full_complete':complete,'quality_conclusions_finalized':False,'benchmarks':{'humaneval':he_table,'baf':baf_table},
            'global_budget':global_cost, 'input_hashes': {phase['label']: {
                'manifest_fingerprint':phase['manifest']['manifest_fingerprint'],
                'source_fingerprint':phase['manifest']['settings']['source_fingerprint'],**phase['hashes']} for phase in phases},
            'audit_bindings': {'humaneval_manifest':he['native_audit']['manifest_fingerprint'],
                              'recovery_manifest':baf['native_audit']['manifest_fingerprint']},
            'timing_definition':TIMING_DEFINITION,
            'limitations': ['Sealed multi-phase extension, not fresh uniform generation or leaderboard/pass@k evidence.',
                'All FAILs, unknown reservations and fixed planned denominators retained; no best-of retry selection.',
                'Operational failures and correct saved candidates are reported separately; no causal superiority claim.',
                'VM reboot, external provider incidents and administrative timing epochs remain confounds.',
                'Admission reservations are conservative bookkeeping, not authoritative provider billing.',
                'Saved grades are inspected as data; candidates, graders and reference implementations are not executed.'],
            'paid_calls':0,'docker_calls':0,'candidate_execution':False,'input_mutations':False}


def render(report):
    lines=['# Сравнение planning v1 и v2','', '**'+report['status']+'**. Сохранённые результаты; без повторной генерации или проверки кода.','']
    lines+=['|Набор|Проверено / запланировано|Ещё не начато|v1 strict / planned|v2 strict / planned|', '|---|---:|---:|---:|---:|']
    for name,title in (('humaneval','HumanEval+'),('baf','BAF')):
        t=report['benchmarks'][name];a,b=(t['policies'][mode]['strict'] for mode in MODES)
        lines.append(f"|{title}|{t['graded']}/{t['planned_solutions']}|{t['never_started']}|{a['passed']}/{a['planned']}|{b['passed']}/{b['planned']}|")
    lines+=['','Strict PASS = успешная генерация + cleanup + PASS независимого checker сохранённого кандидата. Base/Plus ниже относятся к сохранённому коду; правильный файл при runtime FAIL не становится strict PASS. Неполная выборка сохраняет знаменатель и unresolved, без вывода о преимуществе. В частичном BAF числители strict / planned — нижние границы подтверждённых PASS по запланированным попыткам, а не accuracy на меньшем числе уже наблюдённых. Base/Plus — наборы HumanEval; для BAF используется собственный checker, а внутренние aliases base/plus не являются дополнительными независимыми проверками.','', '## Качество и парные исходы','', '|Набор|Политика|Strict|Checker (HE: Plus)|HE Base|Unresolved strict|','|---|---|---:|---:|---:|---:|']
    for name in ('humaneval','baf'):
        t=report['benchmarks'][name]
        for mode in MODES:
            p=t['policies'][mode];lines.append(f"|{name}|{mode}|{p['strict']['passed']}/{p['strict']['planned']}|{p['checker']['passed']}/{p['checker']['planned']}|{str(p['base']['passed'])+'/'+str(p['base']['planned']) if name == 'humaneval' else '—'}|{p['strict']['unresolved']}|")
    lines.append('')
    for name in ('humaneval','baf'):
        t=report['benchmarks'][name]
        for metric in ('strict','checker'):
            p=t['paired'][metric]['counts'];lines.append(f"\n{name}, {metric}: обе PASS {p['ties_both_pass']}; обе FAIL {p['ties_both_fail']}; только v1 PASS {p['reference_wins']}; только v2 PASS {p['candidate_wins']}; unresolved пар {p['unresolved_pairs']}.")
    lines+=['','## Токены и RPC','', '|Набор|Известные токены|Held|Admission charge / limit|RPC|Settled incomplete|Active unsettlement|','|---|---:|---:|---:|---:|---:|---:|']
    for name in ('humaneval','baf'):
        b=report['benchmarks'][name]['budget'];lines.append(f"|{name}|{b['known_tokens']:,}|{b['held_tokens']:,}|{b['charged_tokens']:,}/{b['authorized_limit']:,}|{b['model_calls_started']}|{b['settled_incomplete_calls']}|{b['active_unsettled_calls']}|")
    b=report['global_budget'];lines+=['',f"Общий funding charge: {b['charged_tokens']:,}/{b['authorized_limit']:,}; известное usage {b['known_tokens']:,}, held {b['held_tokens']:,}. Объединяется только бюджет, не качество HE и BAF. Held не является доказанным счётом провайдера; известное partial usage может перекрываться с резервом, оно не прибавляется повторно.",'','## Время и стоимость по фазам','', 'Collector duration: подготовка workspace/runtime, генерация/model/tools, синхронные transcripts, runtime cleanup и сохранение snapshot/events/plan. Без независимого grading, campaign.finish, summary и batch cleanup; это не terminal duration Harness и не model-only latency. Все finished исходы, median и nearest-rank p95; отсутствующее время не заменяется нулём. Фазы/эпохи не объединяются в speed ratio. Длительности ошибок HTTP 503 не характеризуют скорость решения задач; их N и фаза показаны отдельно.','', '|Фаза|Политика|N времени / неизвестно|Median, s|p95, s|Known tokens|Held|Charge|RPC|','|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for name in ('humaneval','baf'):
        for phase in report['benchmarks'][name]['phase_tables']:
            for mode,p in phase['policies'].items():
                tm,b=p['timing'],p['tokens']; med='—' if tm['median_ms'] is None else f"{tm['median_ms']/1000:.3f}";p95='—' if tm['p95_ms_nearest_rank'] is None else f"{tm['p95_ms_nearest_rank']/1000:.3f}"
                lines.append(f"|{phase['phase']}|{mode}|{tm['N']} / {tm['unknown_finished']}|{med}|{p95}|{b['known_tokens']:,}|{b['held_tokens']:,}|{b['charged_tokens']:,}|{b['model_calls_started']}|")
    recovery_phase = next(p for p in report['benchmarks']['baf']['phase_tables'] if p['phase']=='BAF_recovery_VM_epoch')
    recovery_started = sum(p['quality']['started'] for p in recovery_phase['policies'].values())
    recovery_503 = sum(f['phase']=='BAF_recovery_VM_epoch' and f['terminal'].get('http_status')==503
                       for f in report['benchmarks']['baf']['strict_failures'])
    if recovery_started and recovery_started==recovery_503:
        ns=' / '.join(str(recovery_phase['policies'][m]['timing']['N']) for m in MODES)
        lines+=['',f'Recovery N времени v1 / v2 = {ns}: все эти наблюдения завершились HTTP 503, поэтому их нельзя интерпретировать как latency успешного решения.']
    lines+=['','В BAF таблице 0/3 означает ноль подтверждённых PASS из трёх запланированных; колонка unresolved отличает незапущенные попытки от FAIL. HTTP 503 в recovery относится к операционным FAIL, а не к доказанным ошибкам сгенерированного кода; их точное число и удержанные резервы сохранены выше и в JSON.','', '## BAF: все 39 задач × 3 повтора','', '|Задача|v1 strict / 3|v1 checker / 3|v2 strict / 3|v2 checker / 3|Unresolved strict v1 / v2|','|---|---:|---:|---:|---:|---:|']
    for row in report['benchmarks']['baf']['matrix']:
        a,b=(row['policies'][mode] for mode in MODES);lines.append(f"|{row['task']}|{a['strict']['passed']}/3|{a['checker']['passed']}/3|{b['strict']['passed']}/3|{b['checker']['passed']}/3|{a['strict']['unresolved']} / {b['strict']['unresolved']}|")
    lines+=['','<details><summary>HumanEval+: все 164 задачи, один кандидат на политику</summary>','', '|Задача|v1 strict|v1 Base / Plus|v2 strict|v2 Base / Plus|','|---|---|---|---|---|']
    cell=lambda v:'PASS' if v is True else 'FAIL' if v is False else 'UNRESOLVED'
    for row in report['benchmarks']['humaneval']['matrix']:
        a,b=(row['repeats'][0]['policies'][mode] for mode in MODES);lines.append(f"|{row['task']}|{cell(a['strict'])}|{cell(a['base'])} / {cell(a['plus'])}|{cell(b['strict'])}|{cell(b['base'])} / {cell(b['plus'])}|")
    lines+=['','</details>','','## Ошибки и ограничения','', '|Набор / фаза|Политика|Класс|Terminal kind / category / finish_reason|Попыток|','|---|---|---|---|---:|']
    for name in ('humaneval','baf'):
        for item in report['benchmarks'][name]['failure_taxonomy']:
            lines.append(f"|{name} / {item['phase']}|{item['mode']}|{item['classification']}|{item['kind']} / {item['category']} / {item['finish_reason']}|{item['count']}|")
    lines+=['']+['- '+line for line in report['limitations']]+['','Архив HE: [raw manifest](final-raw/humaneval/raw/manifest.json), [independent audit](final-raw/humaneval/audit.json), [union](final-raw/humaneval/union.json), [fresh-checkout portability](humaneval-portable-full-audit.json). Partial recovery: [stop4 audit](stop4-audit.json), [union](stop4-union.json). Реальный walkthrough: [B6.1](trace-walkthrough.md). Проверки pinned-контекста: [43 offline checks](final-pins-offline.json), [12 export tests](export-tests.json); это отдельные проверки, не новый полный прогон исторических 681 tests. Методика: [compare_final.py](compare_final.py). Полные per-repeat статусы, hashes и парные исходы — в [comparison-metrics.json](comparison-metrics.json). Дополнительных model/Docker/candidate calls при анализе: 0.']
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('he-native','recovery','source-root','old-source-root','he-boundary-audit','he-resume-receipt','he-quiescent-receipt','output','markdown'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--require-complete',action='store_true')
    args=parser.parse_args()
    try:
        check(not args.output.exists() and not args.markdown.exists(), 'Derived outputs already exist; preserve historical snapshots')
        values=vars(args).copy();output,markdown=values.pop('output'),values.pop('markdown')
        result=derive(**values)
        with output.open('x') as stream:json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
        with markdown.open('x') as stream:stream.write(render(result))
    except (ValueError,OSError,KeyError,TypeError,UnicodeError,RecursionError) as exc:parser.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
