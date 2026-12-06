"""Descriptive statistics for saved planning A/B summaries, without execution.

No runtime/ledger imports, model/Docker calls, candidate reads, or input writes.
This is a summary-level analysis; use audit_experiment.py for journal/provenance
validation. Paired quality is not pooled across benchmarks. No bootstrap or
inferential CI: repeated fixed fixtures are not independent sampled base tasks.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import statistics

MODES = ('plan-execute', 'plan-execute-v2')
MAX_READ = 64 * 1024 * 1024
MODEL = 'deepseek-ai/DeepSeek-V4.1-Flash-1017'
INITIAL_CAPS = {'baf':9_000_000,'humaneval':6_000_000}
BAF_IDS = {f'B{g}.{n}' for g in range(1,9) for n in range(1,5)} | {f'B9.{n}' for n in range(1,4)} | {f'C{n}' for n in range(1,5)}


class AnalysisError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise AnalysisError(message)


def unique(pairs):
    value = {}
    for key, item in pairs:
        check(key not in value, 'Duplicate JSON field')
        value[key] = item
    return value


def decode(raw):
    def invalid(_):
        raise AnalysisError('Nonfinite JSON data')
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_READ,
              'Summary must be a bounded single-link regular file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(info.st_size)
        check(len(raw) == info.st_size, 'Summary changed while reading')
        return raw
    finally:
        os.close(fd)


def nonnegative(value):
    return type(value) is int and 0 <= value <= 1_000_000_000


def accounting(performance):
    fields = ('reported_tokens','charged_tokens','held_tokens','unknown_calls','model_calls')
    check(type(performance) is dict and all(nonnegative(performance.get(k)) for k in fields),
          'Invalid per-policy accounting fields')
    values = {key:performance[key] for key in fields}
    known, charged, held = (values[k] for k in ('reported_tokens','charged_tokens','held_tokens'))
    check(charged >= max(known,held) and charged <= known+held,
          'Accounting cannot erase known usage or double-add partial usage')
    check(values['unknown_calls'] <= values['model_calls'], 'Unknown calls exceed total calls')
    if values['unknown_calls'] == 0:
        check(held == 0 and charged == known, 'Complete usage has unexpected reservation')
    values['partial_reported_overlap_tokens'] = known+held-charged
    values['scope'] = 'Counts from the saved summary, checked for consistency; RPC journal is audited separately'
    return values


def checker_pass(row):
    grade = row['grade']
    return bool(grade is not None and row['candidate'] is not None and grade['passed'] is True
                and grade.get('pass',True) is True and not grade.get('error'))


def strict_outcome(row):
    """None means not determined, not a fabricated failure or paired tie."""
    if row is None or row['result'] is None:
        return None
    result = row['result']
    if row['grade'] is not None:
        return bool(checker_pass(row) and result['generation_success'] is True and result['cleanup_ok'] is True
                    and result.get('outcome','success') == 'success')
    if (result['generation_success'] is False or result['cleanup_ok'] is False
            or result.get('outcome') in ('error','failed','cancelled','budget_exhausted')):
        return False
    return None


def quality(rows, planned):
    passed = sum(strict_outcome(r) is True for r in rows)
    failed = sum(strict_outcome(r) is False for r in rows)
    return {'planned':planned,'started':len(rows),'finished':sum(r['result'] is not None for r in rows),
            'graded':sum(r['grade'] is not None for r in rows),'checker_passed':sum(checker_pass(r) for r in rows),
            'strict_passed':passed,'strict_failed_known':failed,'unresolved':planned-passed-failed,
            'never_started':planned-len(rows),'strict_fraction_planned_lower':passed/planned,
            'strict_fraction_planned_upper':(planned-failed)/planned}


def timing(rows):
    known, unknown_finished = [], 0
    for row in rows:
        if row['result'] is None:
            continue
        value = row['result'].get('duration_ms')
        if value is None:
            unknown_finished += 1
        else:
            check(type(value) in (int,float) and math.isfinite(value) and value >= 0, 'Invalid saved duration')
            known.append(value)
    ordered = sorted(known)
    return {'N':len(known),'unknown_finished':unknown_finished,
            'median_ms':statistics.median(known) if known else None,
            'p95_ms_nearest_rank':ordered[max(0,math.ceil(.95*len(ordered))-1)] if ordered else None,
            'sum_known_ms':sum(known),
            'scope':'Saved per-attempt duration; all outcomes included, not experiment wall-clock or model-only time'}


def equal_number(left, right):
    if left is None or right is None:
        return left is right
    return type(left) in (int,float) and type(right) in (int,float) and math.isclose(left,right,rel_tol=1e-12,abs_tol=1e-12)


def validate_rows(summary, keys):
    rows = summary.get('attempts')
    check(type(rows) is list, 'Summary needs exported attempts')
    seen_keys, seen_handles, validated = set(), set(), []
    for row in rows:
        check(type(row) is dict and row.get('mode') in MODES and row.get('key') in keys,
              'Unplanned summary attempt')
        base, repeat = row['key'].rsplit('@',1)
        check(row.get('task') == base and type(row.get('repeat')) is int and row['repeat'] == int(repeat),
              'Attempt base/repeat differs from frozen key')
        check(type(row.get('handle')) is str and re.fullmatch('[0-9a-f]{32}',row['handle'])
              and row['handle'] not in seen_handles and (row['mode'],row['key']) not in seen_keys,
              'Duplicate or malformed attempt identity')
        check(row.get('manifest_fingerprint') == summary['manifest_fingerprint'] and row.get('model') == summary['model'],
              'Attempt provenance differs from summary')
        seen_handles.add(row['handle']);seen_keys.add((row['mode'],row['key']))
        result, grade, candidate = row.get('result'),row.get('grade'),row.get('candidate')
        check(result is None or type(result) is dict, 'Invalid result metadata')
        if result is not None:
            check(type(result.get('generation_success')) is bool and type(result.get('cleanup_ok')) is bool,
                  'Generation and cleanup success must be explicit booleans')
        check(grade is None or result is not None and type(grade) is dict and type(grade.get('passed')) is bool,
              'Grading must follow a finished result with explicit passed boolean')
        if candidate is not None:
            check(type(candidate) is dict and set(candidate) == {'path','sha256','bytes'}
                  and type(candidate['sha256']) is str and re.fullmatch('[0-9a-f]{64}',candidate['sha256'])
                  and candidate['path'] == candidate['sha256']+'.json' and nonnegative(candidate['bytes'])
                  and candidate['bytes'] <= 1_048_576, 'Invalid saved candidate descriptor')
        check(grade is None or not grade['passed'] or candidate is not None, 'Missing candidate was marked PASS')
        validated.append(row)
    return validated


def analyze_summary(summary):
    check(type(summary) is dict and summary.get('phase') == 'planning-full-ab-v1'
          and summary.get('benchmark') in ('baf','humaneval') and type(summary.get('settings')) is dict,
          'Expected a new planning-full-ab-v1 summary; historical campaigns stay separate')
    check(type(summary.get('manifest_fingerprint')) is str and re.fullmatch('[0-9a-f]{64}',summary['manifest_fingerprint'])
          and summary.get('model')==MODEL, 'Invalid public experiment provenance')
    settings = summary['settings']
    bases, repeats = settings.get('base_task_order'),settings.get('repeats')
    benchmark=summary['benchmark']
    expected_repeats=3 if benchmark=='baf' else 1
    expected_bases=BAF_IDS if benchmark=='baf' else {f'HumanEval/{n}' for n in range(164)}
    check(type(bases) is list and bases and all(type(b) is str and b in expected_bases for b in bases)
          and len(set(bases))==len(bases) and type(repeats) is int and repeats==expected_repeats,
          'Invalid full benchmark task/repeat dimensions')
    seed=summary.get('seed')
    check(type(seed) is int and seed==42,'Invalid frozen seed')
    rank=lambda b:(hashlib.sha256(f'planning-full-ab-v1:{seed}:{benchmark}:{b}'.encode()).hexdigest(),b)
    ordered=sorted(expected_bases,key=rank)
    full=[f'{b}@{n}' for b in ordered for n in range(1,repeats+1)]
    check(settings.get('full_task_ids')==full,'Full cohort missing, reordered or invalid')
    reused=settings.get('reuse_task_ids')
    check(type(reused) is list and all(type(k) is str for k in reused)
          and len(reused)==len(set(reused)) and set(reused)<=set(full),'Invalid reused task keys')
    reuse_bases={k.rsplit('@',1)[0] for k in reused}
    check(len(reuse_bases)==(12 if benchmark=='baf' else 20) and set(reused)=={f'{b}@{n}' for b in reuse_bases for n in range(1,repeats+1)},'Reuse must retain all repeats')
    keys=[f'{base}@{repeat}' for base in bases for repeat in range(1,repeats+1)]
    check(keys==[k for k in full if k not in set(reused)] and summary.get('planned_solutions')==2*len(keys),
          'Wrong remaining/full planned denominator')
    refs=settings.get('reuse_refs',[])
    charge=settings.get('reused_charge_tokens',0)
    total=settings.get('initial_total_token_budget',INITIAL_CAPS[benchmark])
    check(type(refs) is list and len(refs)==1 and type(refs[0]) is dict and nonnegative(charge) and bool(charge)==bool(reused)
          and type(total) is int and total==INITIAL_CAPS[benchmark] and charge<total,'Invalid retained phase budget declarations')
    rows = validate_rows(summary,set(keys))
    check(summary.get('never_started') == 2*len(keys)-len(rows), 'Never-started count differs from attempts')
    structural_complete = len(rows) == 2*len(keys) and all(r['result'] is not None and r['grade'] is not None for r in rows)
    check(type(summary.get('complete')) is bool and summary['complete'] == structural_complete,
          'Summary completeness differs from persisted attempts')
    by_key = {(r['mode'],r['key']):r for r in rows}
    paired = {'reference_policy':MODES[0],'candidate_policy':MODES[1],'planned_pairs':len(keys),
              'resolved_pairs':0,'candidate_wins':0,'reference_wins':0,'ties_both_pass':0,'ties_both_fail':0,
              'unresolved_pairs':0,'cells':[]}
    for key in keys:
        reference, candidate = (strict_outcome(by_key.get((mode,key))) for mode in MODES)
        if reference is None or candidate is None:
            label='unresolved';paired['unresolved_pairs']+=1
        elif candidate and not reference:
            label='candidate_win';paired['candidate_wins']+=1
        elif reference and not candidate:
            label='reference_win';paired['reference_wins']+=1
        elif reference:
            label='tie_both_pass';paired['ties_both_pass']+=1
        else:
            label='tie_both_fail';paired['ties_both_fail']+=1
        if label!='unresolved':paired['resolved_pairs']+=1
        paired['cells'].append({'key':key,'reference_strict':reference,'candidate_strict':candidate,'comparison':label})
    paired['ties']=paired['ties_both_pass']+paired['ties_both_fail']
    paired['scope']='Wins/losses/ties use only pairs with two determined strict outcomes; unresolved pairs remain explicit'
    policies = {}
    for mode in MODES:
        selected = [r for r in rows if r['mode']==mode]
        q, t = quality(selected,len(keys)),timing(selected)
        stored = summary.get('modes',{}).get(mode,{})
        mapping = {'planned':'planned','started':'started','finished':'finished','graded':'graded',
                   'checker_passed':'checker_passed','passed':'strict_passed','strict_passed':'strict_passed','unresolved':'unresolved',
                   'pass_fraction_planned_lower':'strict_fraction_planned_lower','pass_fraction_planned_upper':'strict_fraction_planned_upper'}
        for old, new in mapping.items():
            check(old in stored and equal_number(stored[old],q[new]), 'Aggregate mode quality differs from attempt rows: '+mode+'.'+old)
        performance = summary.get('performance',{}).get(mode,{})
        costs = accounting(performance)
        check(performance.get('duration_N') == t['N'] and equal_number(performance.get('median_duration_ms'),t['median_ms'])
              and equal_number(performance.get('p95_duration_ms'),t['p95_ms_nearest_rank']), 'Saved timing aggregate differs from rows')
        policies[mode] = {'quality':q,'tokens':costs,'timing':t}
        if benchmark=='humaneval':
            checks={}
            for field in ('base_pass','plus_pass'):
                observed=[r for r in selected if r['grade'] is not None and field in r['grade']]
                check(all(type(r['grade'][field]) is bool for r in observed),'HumanEval base/plus status must be boolean')
                checks[field]={'observed':len(observed),'checker_passed':sum(r['candidate'] is not None and r['grade'][field] for r in observed),
                               'strict_passed':sum(r['candidate'] is not None and r['grade'][field]
                                  and r['result']['generation_success'] and r['result']['cleanup_ok']
                                  and r['result'].get('outcome','success')=='success' for r in observed),
                               'unobserved':len(keys)-len(observed)}
            policies[mode]['humaneval_checks']=checks
    global_budget = summary.get('budget')
    check(type(global_budget) is dict, 'Missing global accounting')
    for global_key, per_policy in (('known_tokens','reported_tokens'),('charged_tokens','charged_tokens'),('held_tokens','held_tokens'),
                                   ('unknown_calls','unknown_calls'),('model_calls_started','model_calls')):
        check(nonnegative(global_budget.get(global_key)) and global_budget[global_key] == sum(policies[m]['tokens'][per_policy] for m in MODES),
              'Global accounting differs from per-policy totals: '+global_key)
    check(type(global_budget.get('token_budget')) is int and 1 <= global_budget['token_budget'] <= 1_000_000_000
          and global_budget.get('initial_token_budget')==total-charge
          and nonnegative(global_budget.get('granted_tokens'))
          and nonnegative(global_budget.get('budget_grants'))
          and (global_budget['granted_tokens']==0)==(global_budget['budget_grants']==0)
          and global_budget['token_budget']==global_budget['initial_token_budget']+global_budget['granted_tokens']
          and type(global_budget.get('within_cap')) is bool
          and global_budget['within_cap'] == (global_budget['charged_tokens']<=global_budget['token_budget']), 'Invalid cap/completeness accounting')
    for name,value in (('native_complete',summary['complete']),('full_planned_solutions',2*len(full)),
                       ('reused_solutions',2*len(reused)),('reused_charge_tokens',charge),
                       ('initial_total_token_budget',total),('combined_charged_tokens',charge+global_budget['charged_tokens']),
                       ('combined_effective_token_budget',charge+global_budget['token_budget'])):
        check(summary.get(name)==value,'Combined/native scope metadata differs: '+name)
    tasks = []
    for base in bases:
        per_policy = {mode:quality([r for r in rows if r['mode']==mode and r['task']==base],repeats) for mode in MODES}
        tasks.append({'task':base,'planned_repeats_per_policy':repeats,'policies':per_policy,
                      'strict_pass_difference_candidate_minus_reference':per_policy[MODES[1]]['strict_passed']-per_policy[MODES[0]]['strict_passed']})
    return {'benchmark':summary['benchmark'],'manifest_fingerprint':summary['manifest_fingerprint'],
            'source_fingerprint':settings.get('source_fingerprint'),'model':summary['model'],'seed':summary.get('seed'),
            'comparison_scope':settings.get('comparison_scope'),'complete':summary['complete'],'stop_reason':summary.get('stop_reason'),
            'phase':summary['phase'],'planned_solutions':2*len(keys),
            'full_planned_solutions':2*len(full),'reused_solutions':2*len(reused),
            'reuse_content_verified':False,'native_scope_only':True,'started':len(rows),'never_started':summary['never_started'],
            'accounting':dict(global_budget),'policies':policies,'paired':paired,'per_task':tasks,
            'confidence_intervals':None,
            'limitations':['Descriptive fixed-task comparison, not a causal superiority claim.',
                          'Repeats of the same fixture are not independent sampled tasks; no bootstrap/CI or significance claim is made.',
                          'Unresolved pairs are excluded from win/tie/loss counts, while all planned slots remain in quality denominators.',
                          'Known and held tokens can overlap on partial usage; charged tokens are not known+held or a provider invoice.',
                          'Token counts come from saved summaries; separate independent journal audit is required.',
                          'Timing includes saved durations for all outcomes; failures and missing durations can affect comparisons.',
                          'Candidates are neither read nor executed and correctness is not independently regraded here.',
                          'Native results do not become a full union without separately verified original reused phase receipts.',
                          'Budget grants are summary assertions; chronological admission and approval hashes require the journal auditor.']}


def analyze_paths(paths):
    reports, seen = [],set()
    for path in paths:
        raw = read(path)
        result = analyze_summary(decode(raw))
        check(result['manifest_fingerprint'] not in seen, 'Duplicate experiment summary input')
        seen.add(result['manifest_fingerprint'])
        result['input_summary'] = {'path':str(Path(path)),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
        reports.append(result)
    check(reports,'At least one summary is required')
    totals = {key:sum(r['accounting'][key] for r in reports) for key in
              ('known_tokens','charged_tokens','held_tokens','unknown_calls','model_calls_started')}
    totals.update(planned_solutions=sum(r['planned_solutions'] for r in reports),
                  started=sum(r['started'] for r in reports),never_started=sum(r['never_started'] for r in reports),
                  sum_recorded_admission_caps=sum(r['accounting']['token_budget'] for r in reports))
    return {'analysis':'planning-full-ab-descriptive-v1','created_at_utc':datetime.now(timezone.utc).isoformat(),
            'experiments':reports,'combined_operational_totals':totals,'quality_is_not_pooled':True,
            'model_calls_by_analyzer':0,'candidate_execution':False,'input_mutations':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary',type=Path,action='append',required=True)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    try:
        result=analyze_paths(args.summary)
        if args.output:
            with args.output.open('x') as stream:
                json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
        else:print(json.dumps(result,indent=2,allow_nan=False))
    except (AnalysisError,OSError,ValueError,KeyError,TypeError,UnicodeError,RecursionError) as exc:
        parser.exit(2,str(exc)+'\n')


if __name__=='__main__':
    main()
