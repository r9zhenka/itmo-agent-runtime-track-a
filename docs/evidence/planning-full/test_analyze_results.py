"""Synthetic summary analysis tests; no model, Docker, candidate or ledger use."""
import copy
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import unittest

from analyze_results import AnalysisError, MODES, analyze_paths, analyze_summary, timing


def candidate():
    return {'path':'b'*64+'.json','sha256':'b'*64,'bytes':42}


def row(mode, key, index, passed, duration=1):
    base, repeat=key.rsplit('@',1)
    return {'manifest_fingerprint':'a'*64,'model':'deepseek-ai/DeepSeek-V4.1-Flash-1017','handle':f'{index:032x}',
            'mode':mode,'key':key,'task':base,'repeat':int(repeat),
            'result':{'generation_success':True,'cleanup_ok':True,'outcome':'success','duration_ms':duration},
            'candidate':candidate(),'grade':{'passed':passed}}


def summary(rows=None, bases=None, repeats=3, costs=None):
    benchmark='humaneval' if bases and bases[0].startswith('HumanEval/') else 'baf'
    repeats=1 if benchmark=='humaneval' else 3
    expected=({f'HumanEval/{n}' for n in range(164)} if benchmark=='humaneval' else
              {f'B{g}.{n}' for g in range(1,9) for n in range(1,5)}|{f'B9.{n}' for n in range(1,4)}|{f'C{n}' for n in range(1,5)})
    bases=sorted(expected,key=lambda b:(hashlib.sha256(f'planning-full-ab-v1:42:{benchmark}:{b}'.encode()).hexdigest(),b))
    full=[f'{b}@{n}' for b in bases for n in range(1,repeats+1)]
    reuse_bases=[b for b in bases if b not in ('B4.2','C1','HumanEval/163')][:(12 if benchmark=='baf' else 20)]
    reused=[k for k in full if k.rsplit('@',1)[0] in set(reuse_bases)]
    bases=[b for b in bases if b not in set(reuse_bases)]
    reuse_charge=2345848 if benchmark=='baf' else 610218
    if rows is None:
        config=[(False,True),(True,False),(True,True),(False,False),(True,None),(None,None)]
        rows=[];identifier=1
        for key, pair in zip([f'{b}@{n}' for b in ('B4.2','C1') for n in range(1,4)],config):
            for mode, passed in zip(MODES,pair):
                if passed is not None:
                    rows.append(row(mode,key,identifier,passed,identifier*10));identifier+=1
    if costs is None:
        costs={m:{'reported_tokens':0,'charged_tokens':0,'held_tokens':0,'unknown_calls':0,'model_calls':0} for m in MODES}
    planned=len(bases)*repeats
    modes={};performance={}
    for mode in MODES:
        selected=[r for r in rows if r['mode']==mode]
        done=[r for r in selected if r['result'] is not None]
        checked=[r for r in done if r['grade'] is not None]
        codepass=lambda r:r['grade'] is not None and r['candidate'] is not None and r['grade']['passed'] is True and r['grade'].get('pass',True) is True and not r['grade'].get('error')
        passed=sum(codepass(r) and r['result']['generation_success'] is True and r['result']['cleanup_ok'] is True and r['result'].get('outcome','success')=='success' for r in checked)
        knownfail=sum((r['grade'] is not None and not (codepass(r) and r['result']['generation_success'] and r['result']['cleanup_ok'] and r['result'].get('outcome','success')=='success'))
                      or r['grade'] is None and (not r['result']['generation_success'] or not r['result']['cleanup_ok'] or r['result'].get('outcome')=='error') for r in done)
        modes[mode]={'planned':planned,'started':len(selected),'finished':len(done),'graded':len(checked),
                     'checker_passed':sum(codepass(r) for r in checked),'passed':passed,'strict_passed':passed,
                     'unresolved':planned-passed-knownfail,'pass_fraction_planned_lower':passed/planned,
                     'pass_fraction_planned_upper':(planned-knownfail)/planned}
        values=sorted(r['result']['duration_ms'] for r in done if r['result'].get('duration_ms') is not None)
        performance[mode]={**costs[mode],'duration_N':len(values),'median_duration_ms':statistics.median(values) if values else None,
                           'p95_duration_ms':values[__import__('math').ceil(.95*len(values))-1] if values else None}
    budget={name:sum(costs[m][field] for m in MODES) for name,field in (
        ('known_tokens','reported_tokens'),('charged_tokens','charged_tokens'),('held_tokens','held_tokens'),
        ('unknown_calls','unknown_calls'),('model_calls_started','model_calls'))}
    cap=6000000 if benchmark=='humaneval' else 9000000
    budget.update(token_budget=cap-reuse_charge,initial_token_budget=cap-reuse_charge,granted_tokens=0,budget_grants=0,within_cap=budget['charged_tokens']<=cap-reuse_charge)
    return {'phase':'planning-full-ab-v1','benchmark':benchmark,'manifest_fingerprint':'a'*64,'model':'deepseek-ai/DeepSeek-V4.1-Flash-1017','seed':42,
            'settings':{'base_task_order':bases,'repeats':repeats,'comparison_scope':'synthetic fixed-task fixture',
                        'full_task_ids':full,'reuse_task_ids':reused,'initial_total_token_budget':cap,
                        'reused_charge_tokens':reuse_charge,'reuse_refs':[{'public_fixture':True}]},
            'native_complete':len(rows)==2*planned and all(r['result'] is not None and r['grade'] is not None for r in rows),
            'full_planned_solutions':2*len(full),'reused_solutions':2*len(reused),'reused_charge_tokens':reuse_charge,
            'initial_total_token_budget':cap,'combined_charged_tokens':reuse_charge+budget['charged_tokens'],
            'combined_effective_token_budget':reuse_charge+budget['token_budget'],
            'planned_solutions':2*planned,'never_started':2*planned-len(rows),'attempts':rows,'modes':modes,'performance':performance,
            'budget':budget,'complete':len(rows)==2*planned and all(r['result'] is not None and r['grade'] is not None for r in rows)}


class AnalyzeResultsTests(unittest.TestCase):
    def test_exact_paired_wins_losses_ties_and_unresolved(self):
        result=analyze_summary(summary())
        paired=result['paired']
        self.assertEqual({k:paired[k] for k in ('planned_pairs','resolved_pairs','candidate_wins','reference_wins','ties_both_pass','ties_both_fail','ties','unresolved_pairs')},
                         {'planned_pairs':81,'resolved_pairs':4,'candidate_wins':1,'reference_wins':1,'ties_both_pass':1,'ties_both_fail':1,'ties':2,'unresolved_pairs':77})
        self.assertEqual(result['planned_solutions'],162)
        self.assertEqual(result['never_started'],153)
        self.assertEqual(result['policies'][MODES[0]]['quality']['strict_fraction_planned_lower'],3/81)
        self.assertEqual(result['policies'][MODES[1]]['quality']['strict_fraction_planned_lower'],2/81)
        c1=next(r for r in result['per_task'] if r['task']=='C1')
        self.assertEqual(c1['policies'][MODES[0]]['strict_fraction_planned_lower'],1/3)
        self.assertEqual(c1['policies'][MODES[1]]['strict_fraction_planned_lower'],0/3)
        self.assertIsNone(result['confidence_intervals'])

    def test_runtime_failure_never_becomes_primary_pass_even_with_checker_pass(self):
        first=row(MODES[0],'B4.2@1',1,True);first['result']['generation_success']=False;first['result']['outcome']='error'
        second=row(MODES[1],'B4.2@1',2,True);second['result']['cleanup_ok']=False
        result=analyze_summary(summary([first,second],['B4.2'],1))
        self.assertEqual(result['paired']['ties_both_fail'],1)
        for policy in result['policies'].values():
            self.assertEqual(policy['quality']['checker_passed'],1)
            self.assertEqual(policy['quality']['strict_passed'],0)

    def test_partial_usage_overlap_is_not_double_added_and_timing_N_is_explicit(self):
        rows=[row(MODES[0],'B4.2@1',1,False,None),row(MODES[1],'B4.2@1',2,True,50)]
        costs={MODES[0]:{'reported_tokens':7,'charged_tokens':130000,'held_tokens':130000,'unknown_calls':1,'model_calls':1},
               MODES[1]:{'reported_tokens':20,'charged_tokens':20,'held_tokens':0,'unknown_calls':0,'model_calls':1}}
        result=analyze_summary(summary(rows,['B4.2'],1,costs))
        self.assertEqual(result['accounting']['known_tokens'],27)
        self.assertEqual(result['accounting']['charged_tokens'],130020)
        self.assertEqual(result['policies'][MODES[0]]['tokens']['partial_reported_overlap_tokens'],7)
        self.assertEqual(result['policies'][MODES[0]]['timing']['N'],0)
        self.assertEqual(result['policies'][MODES[0]]['timing']['unknown_finished'],1)
        self.assertIsNone(result['policies'][MODES[0]]['timing']['median_ms'])

    def test_pending_and_never_started_pairs_are_not_false_ties(self):
        pending=row(MODES[0],'B4.2@1',1,False);pending.update(result=None,grade=None,candidate=None)
        result=analyze_summary(summary([pending],['B4.2'],1))
        self.assertEqual(result['never_started'],161)
        self.assertEqual(result['paired']['resolved_pairs'],0)
        self.assertEqual(result['paired']['unresolved_pairs'],81)
        self.assertEqual(result['paired']['ties'],0)
        self.assertEqual(result['policies'][MODES[0]]['quality']['strict_fraction_planned_upper'],1)

    def test_known_runtime_failure_without_grade_is_resolved_false(self):
        first=row(MODES[0],'B4.2@1',1,False);first['grade']=None;first['result']['generation_success']=False
        second=row(MODES[1],'B4.2@1',2,True)
        result=analyze_summary(summary([first,second],['B4.2'],1))
        self.assertFalse(result['complete'])
        self.assertEqual(result['paired']['candidate_wins'],1)
        self.assertEqual(result['policies'][MODES[0]]['quality']['unresolved'],80)

    def test_timing_p95_uses_nearest_rank_and_rejects_invalid_values(self):
        rows=[row(MODES[0],f'B4.2@{i}',i,True,i) for i in range(1,21)]
        result=timing(rows)
        self.assertEqual((result['N'],result['median_ms'],result['p95_ms_nearest_rank']),(20,10.5,19))
        for bad in (True,-1,'1',float('nan'),float('inf')):
            rows[0]['result']['duration_ms']=bad
            with self.assertRaises(AnalysisError):timing(rows)

    def test_duplicate_foreign_or_missing_candidate_rows_are_rejected(self):
        value=summary();value['attempts'].append(copy.deepcopy(value['attempts'][0]))
        with self.assertRaises(AnalysisError):analyze_summary(value)
        for mutate in (lambda r:r.update(manifest_fingerprint='c'*64),lambda r:r.update(task='wrong'),
                       lambda r:r.update(candidate=None),lambda r:r['result'].update(generation_success=1)):
            value=summary();passing=next(r for r in value['attempts'] if r['grade']['passed']);mutate(passing)
            with self.assertRaises(AnalysisError):analyze_summary(value)

    def test_wrong_aggregate_accounting_quality_and_timing_cannot_silently_pass(self):
        for mutate in (lambda s:s['modes'][MODES[0]].update(passed=99),
                       lambda s:s['budget'].update(known_tokens=1),
                       lambda s:s['performance'][MODES[0]].update(charged_tokens=1),
                       lambda s:s['performance'][MODES[0]].update(duration_N=99),
                       lambda s:s.update(never_started=0),lambda s:s.update(complete=True)):
            value=summary();mutate(value)
            with self.assertRaises(AnalysisError):analyze_summary(value)

    def test_empty_experiment_preserves_full_denominator_and_absent_timings(self):
        result=analyze_summary(summary([],['B4.2'],3))
        self.assertEqual(result['never_started'],162)
        self.assertEqual(result['paired']['unresolved_pairs'],81)
        for mode in MODES:
            self.assertEqual(result['policies'][mode]['quality']['unresolved'],81)
            self.assertEqual(result['policies'][mode]['timing']['N'],0)
            self.assertIsNone(result['policies'][mode]['timing']['p95_ms_nearest_rank'])

    def test_multiple_experiments_only_pool_operational_accounting(self):
        with tempfile.TemporaryDirectory() as tmp:
            first,second=summary(),summary([],['HumanEval/0'],1)
            second.update(benchmark='humaneval',manifest_fingerprint='c'*64)
            paths=[]
            for i,value in enumerate((first,second)):
                p=Path(tmp)/f'{i}.json';p.write_text(json.dumps(value));paths.append(p)
            before=[p.read_bytes() for p in paths]
            result=analyze_paths(paths)
            self.assertTrue(result['quality_is_not_pooled'])
            self.assertNotIn('passed',result['combined_operational_totals'])
            self.assertEqual(result['combined_operational_totals']['planned_solutions'],450)
            self.assertEqual([p.read_bytes() for p in paths],before)
            with self.assertRaises(AnalysisError):analyze_paths([paths[0],paths[0]])

    def test_humaneval_164_denominator_and_base_plus_are_separate(self):
        first=row(MODES[0],'HumanEval/163@1',1,False)
        first['grade'].update(base_pass=True,plus_pass=False)
        second=row(MODES[1],'HumanEval/163@1',2,True)
        second['grade'].update(base_pass=True,plus_pass=True)
        result=analyze_summary(summary([first,second],['HumanEval/0'],1))
        self.assertEqual(result['planned_solutions'],288)
        self.assertEqual(result['full_planned_solutions'],328)
        self.assertEqual(result['paired']['planned_pairs'],144)
        self.assertEqual(result['paired']['candidate_wins'],1)
        checks=result['policies'][MODES[0]]['humaneval_checks']
        self.assertEqual(checks['base_pass']['checker_passed'],1)
        self.assertEqual(checks['plus_pass']['checker_passed'],0)
        self.assertEqual(checks['base_pass']['unobserved'],143)
        first['grade']['base_pass']=1
        with self.assertRaises(AnalysisError):analyze_summary(summary([first,second],['HumanEval/0'],1))

    def test_full_cohort_cannot_silently_drop_tasks_or_change_repeats(self):
        for mutate in (lambda s:s['settings']['base_task_order'].pop(),
                       lambda s:s['settings'].update(repeats=1),
                       lambda s:s['budget'].update(initial_token_budget=9000001),
                       lambda s:s['budget'].update(granted_tokens=1000),
                       lambda s:s['settings'].update(reuse_task_ids=['B4.2@1'])):
            value=summary();mutate(value)
            with self.assertRaises(AnalysisError):analyze_summary(value)

    def test_cli_output_is_new_and_does_not_read_or_execute_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'summary.json';source.write_text(json.dumps(summary()))
            output=Path(tmp)/'analysis.json';raw=source.read_bytes()
            command=[sys.executable,str(Path(__file__).with_name('analyze_results.py')),'--summary',str(source),'--output',str(output)]
            first=subprocess.run(command,capture_output=True,text=True,timeout=10)
            self.assertEqual(first.returncode,0,first.stderr)
            report=json.loads(output.read_text())
            self.assertFalse(report['candidate_execution']);self.assertEqual(report['model_calls_by_analyzer'],0)
            self.assertEqual(report['experiments'][0]['input_summary']['sha256'],hashlib.sha256(raw).hexdigest())
            before=output.read_bytes();second=subprocess.run(command,capture_output=True,text=True,timeout=10)
            self.assertEqual(second.returncode,2)
            self.assertEqual(output.read_bytes(),before);self.assertEqual(source.read_bytes(),raw)


if __name__=='__main__':
    unittest.main()
