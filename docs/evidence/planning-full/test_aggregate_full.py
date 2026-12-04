"""Data-only union regressions: sealed old files are read, never modified/executed."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import aggregate_full
from aggregate_full import aggregate, compatibility, original_phase, pair_counts
from audit_experiment import AuditError, BAF_IDS, MODES, decode, digest, encode

ROOT=Path(__file__).resolve().parents[3]
MODEL='deepseek-ai/DeepSeek-V4.1-Flash-1017'


class FullUnionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'native';self.root.mkdir()
        # Explicitly bypass only local source-file verification in synthetic
        # fixture tests. The production auditor has no test/skip-source flag.
        self.source_patch=patch('audit_experiment.source_check',return_value={
            'checked':True,'inventory_checked':True,'manifest_files':102})
        self.source_patch.start();self.addCleanup(self.source_patch.stop)

    def fixture(self,benchmark='baf'):
        archive=ROOT/'docs/evidence/planning-v2'/benchmark
        old=decode((archive/'manifest.json').read_bytes())
        previous=decode((archive/'summary.json').read_bytes())
        s=copy.deepcopy(old['settings']);repeats=3 if benchmark=='baf' else 1
        expected=BAF_IDS if benchmark=='baf' else {f'HumanEval/{n}' for n in range(164)}
        bases=sorted(expected,key=lambda b:(digest(f'planning-full-ab-v1:42:{benchmark}:{b}'.encode()),b))
        full=[f'{b}@{i}' for b in bases for i in range(1,repeats+1)]
        reused=set(old['task_ids']);remaining=[key for key in full if key not in reused]
        s['base_task_order']=[b for b in bases if f'{b}@1' not in reused]
        for base in expected:s['fixtures'].setdefault(base,{'prompt_sha256':'a'*64})
        s['fixture_fingerprint']=digest(encode(s['fixtures']))
        total=9000000 if benchmark=='baf' else 6000000;cost=previous['budget']['charged_tokens']
        s.update(full_task_ids=full,reuse_task_ids=[key for key in full if key in reused],
                 initial_total_token_budget=total,reused_charge_tokens=cost)
        comp=compatibility(old['settings'],s)
        s['reuse_refs']=[{'archive_root':f'docs/evidence/planning-v2/{benchmark}',
            'manifest_fingerprint':old['manifest_fingerprint'],**aggregate_full.PILOT_SEALS[benchmark],
            'task_ids':old['task_ids'],'charged_tokens':cost,'known_tokens':previous['budget']['known_tokens'],
            'held_tokens':previous['budget']['held_tokens'],'unknown_calls':previous['budget']['unknown_calls'],
            'model_calls':previous['budget']['model_calls_started'],'compatibility':comp,
            'compatibility_sha256':digest(encode(comp))}]
        self.m={'campaign_id':'union-fixture','phase':'planning-full-ab-v1','task_ids':remaining,
                'modes':MODES,'seed':42,'model':MODEL,'dataset_sha256':
                s['fixture_fingerprint'] if benchmark=='baf' else old['dataset_sha256'],
                'settings':s,'token_budget':total-cost}
        self.m['manifest_fingerprint']=digest(encode(self.m))
        (self.root/'manifest.json').write_bytes(encode(self.m)+b'\n')
        (self.root/'events.jsonl').write_bytes(b'')
        def stats(n):
            return {'planned':n,'started':0,'finished':0,'graded':0,'checker_passed':0,'passed':0,
                    'unresolved':n,'pass_fraction_planned_lower':0.0,'pass_fraction_planned_upper':1.0,
                    'reported_tokens':0,'charged_tokens':0,'held_tokens':0,'unknown_calls':0,'model_calls':0,
                    'duration_N':0,'median_duration_ms':None,'p95_duration_ms':None}
        n=len(remaining);metrics=stats(n)
        core={k:metrics[k] for k in ('planned','started','finished','graded','checker_passed','passed','unresolved',
                                    'pass_fraction_planned_lower','pass_fraction_planned_upper')}
        core.update(strict_passed=0,wilson_95=None)
        self.summary={'phase':self.m['phase'],'benchmark':benchmark,'manifest_fingerprint':self.m['manifest_fingerprint'],
             'dataset_sha256':self.m['dataset_sha256'],'model':MODEL,'seed':42,'settings':s,
             'planned_solutions':2*n,'never_started':2*n,'complete':False,'native_complete':False,
             'full_planned_solutions':2*len(full),'reused_solutions':2*len(reused),'reused_charge_tokens':cost,
             'initial_total_token_budget':total,'combined_charged_tokens':cost,'combined_effective_token_budget':total,
             'budget':{'token_budget':total-cost,'initial_token_budget':total-cost,'granted_tokens':0,'budget_grants':0,
                       'charged_tokens':0,'known_tokens':0,'held_tokens':0,'unknown_calls':0,'model_calls_started':0,'within_cap':True},
             'modes':{mode:core for mode in MODES},'performance':{mode:metrics for mode in MODES},'attempts':[],
             'matrix':[{'key':key,'task':key.rsplit('@',1)[0],'repeat':int(key.rsplit('@',1)[1]),
                        'modes':{mode:stats(1) for mode in MODES}} for key in remaining],
             'tasks':{base:{mode:stats(repeats) for mode in MODES} for base in s['base_task_order']},
             'repeats':{str(i):{mode:stats(len(s['base_task_order'])) for mode in MODES} for i in range(1,repeats+1)}}
        self.save_summary()
        return previous

    def save_summary(self):
        (self.root/'summary.json').write_bytes(encode(self.summary)+b'\n')

    def test_partial_baf_union_preserves_old_failure_and_held_tokens(self):
        self.fixture()
        before=(self.root/'manifest.json').read_bytes()
        report=aggregate(self.root,source_root=ROOT)
        self.assertFalse(report['full_complete']);self.assertFalse(report['native_complete'])
        self.assertEqual((report['full_planned_solutions'],report['started'],report['never_started']),(234,72,162))
        self.assertEqual(report['combined_budget']['charged_tokens'],2345848)
        self.assertEqual(report['combined_budget']['held_tokens'],130000)
        self.assertEqual(report['combined_budget']['unknown_calls'],1)
        self.assertEqual(report['combined_budget']['token_budget'],9000000)
        self.assertEqual(report['policies'][MODES[0]]['quality']['strict_passed'],35)
        self.assertEqual(report['policies'][MODES[0]]['quality']['checker_passed'],36)
        self.assertEqual(report['policies'][MODES[1]]['quality']['strict_passed'],36)
        self.assertEqual(len(report['preserved_original_strict_failures']),1)
        self.assertEqual(report['paired']['planned_pairs'],117)
        self.assertEqual(report['paired']['unresolved_pairs'],81)
        self.assertEqual(report['phases'][1]['policies'][MODES[0]]['timing']['N'],0)
        self.assertEqual((self.root/'manifest.json').read_bytes(),before)
        self.assertEqual(report['paid_calls'],0);self.assertFalse(report['candidate_execution'])
        with self.assertRaisesRegex(AuditError,'incomplete'):
            aggregate(self.root,source_root=ROOT,require_complete=True)

    def test_humaneval_union_has_full164_denominator_and_distinct_checks(self):
        old=self.fixture('humaneval')
        report=aggregate(self.root,source_root=ROOT)
        self.assertEqual((report['full_planned_solutions'],report['reused_solutions'],report['never_started']),(328,40,288))
        self.assertEqual(report['paired']['planned_pairs'],164)
        self.assertEqual(report['paired']['unresolved_pairs'],144)
        self.assertEqual(report['combined_budget']['charged_tokens'],610218)
        for mode in MODES:
            self.assertEqual(report['policies'][mode]['quality']['strict_passed'],old['modes'][mode]['strict_passed'])
            self.assertEqual(report['policies'][mode]['humaneval_checks']['base_pass']['observed'],20)
            self.assertEqual(report['policies'][mode]['humaneval_checks']['plus_pass']['observed'],20)

    def test_later_grant_only_adds_native_authorization_without_rewriting_old_costs(self):
        self.fixture()
        raw_manifest=(self.root/'manifest.json').read_bytes()
        initial=self.m['token_budget']
        event={'seq':1,'type':'budget_granted','time':1.0,'manifest_fingerprint':self.m['manifest_fingerprint'],
               'previous':None,'previous_cap':initial,'new_cap':initial+1000000,
               'approval_reference':'docs/explicit-additional-approval.json','approval_sha256':'a'*64}
        event['event_fingerprint']=digest(encode(event))
        (self.root/'events.jsonl').write_bytes(encode(event)+b'\n')
        self.summary['budget'].update(token_budget=initial+1000000,granted_tokens=1000000,budget_grants=1)
        self.summary['combined_effective_token_budget']=10000000;self.save_summary()
        report=aggregate(self.root,source_root=ROOT)
        self.assertEqual(report['combined_budget']['token_budget'],10000000)
        self.assertEqual(report['combined_budget']['charged_tokens'],2345848)
        self.assertEqual(report['combined_budget']['held_tokens'],130000)
        self.assertEqual(report['combined_budget']['initial_token_budget'],9000000)
        self.assertEqual((self.root/'manifest.json').read_bytes(),raw_manifest)

    def test_seal_reference_and_actual_original_byte_changes_fail_closed(self):
        self.fixture()
        bad=copy.deepcopy(self.m);bad['settings']['reuse_refs'][0]['journal_sha256']='0'*64
        with self.assertRaisesRegex(AuditError,'seal/reference'):
            original_phase(ROOT,bad)
        actual=aggregate_full.campaign_read
        def changed(root,path,*args):
            raw=actual(root,path,*args)
            return raw+b' ' if path.name=='summary.json' else raw
        with patch.object(aggregate_full,'campaign_read',side_effect=changed):
            with self.assertRaisesRegex(AuditError,'seal/reference'):original_phase(ROOT,self.m)

    def test_source_model_and_reused_fixture_drift_reject_comparability(self):
        self.fixture()
        old=decode((ROOT/'docs/evidence/planning-v2/baf/manifest.json').read_bytes())['settings']
        for mutate in (lambda s:s['source_sha256'].update({'runtime/harness.py':'0'*64}),
                       lambda s:s['model_proxy'].update(applied_parameters={'temperature':1,'max_tokens':4096}),
                       lambda s:s['fixtures'].update({next(iter(old['fixtures'])):{'prompt_sha256':'0'*64}}),
                       lambda s:s.update(controller_python='different-python')):
            changed=copy.deepcopy(self.m['settings']);mutate(changed)
            with self.assertRaises(AuditError):compatibility(old,changed)

    def test_union_does_not_promote_incomplete_native_summary_or_missing_pairs(self):
        self.fixture()
        self.summary['modes'][MODES[0]]['passed']=1;self.save_summary()
        with self.assertRaisesRegex(AuditError,'missing/stale'):aggregate(self.root,source_root=ROOT)
        pairs=pair_counts([],['B4.2@1','C1@1'])
        self.assertEqual(pairs['unresolved_pairs'],2)
        self.assertEqual(pairs['ties'],0)
        self.assertEqual(pairs['resolved_pairs'],0)


if __name__=='__main__':unittest.main()
