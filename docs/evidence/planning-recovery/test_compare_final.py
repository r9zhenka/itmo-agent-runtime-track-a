"""Small data-only regressions; no runtime, model, Docker or candidate execution."""
import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import compare_final as c


def row(mode='plan-execute', key='B1.1@1', handle='h', success=True, duration=100):
    return {'mode':mode,'key':key,'task':key.split('@')[0],'repeat':int(key.split('@')[1]),'handle':handle,
            'candidate':{'path':'unused.json'},'result':{'generation_success':success,'cleanup_ok':True,
            'outcome':'success' if success else 'error','duration_ms':duration},
            'grade':{'passed':True,'base_pass':True,'plus_pass':True}}

class CompareTests(unittest.TestCase):
    def test_partial_keeps_fixed_denominator(self):
        q=c.policy_metrics([row()],3)
        self.assertEqual((q['strict']['passed'],q['strict']['unresolved'],q['strict']['planned']),(1,2,3))
        self.assertEqual(q['strict']['fraction_planned_lower'],1/3)
        self.assertIsNone(c.outcome(None,'strict'))

    def test_correct_artifact_does_not_erase_runtime_failure(self):
        r=row(success=False)
        self.assertFalse(c.outcome(r,'strict'))
        self.assertTrue(c.outcome(r,'checker'))
        self.assertTrue(c.outcome(r,'plus'))

    def test_unresolved_is_not_failed_pair(self):
        p=c.paired([row()],['B1.1@1'],lambda r:c.outcome(r,'strict'))['counts']
        self.assertEqual((p['unresolved_pairs'],p['ties_both_fail'],p['reference_wins']),(1,0,0))

    def test_partial_usage_not_double_charged_and_unsettled_distinct(self):
        events=[{'type':'request_started','handle':'h','ticket':'t1','reserve_tokens':130000},
                {'type':'request_finished','handle':'h','ticket':'t1','usage':{'complete':False,'total_tokens':250,'input_tokens':250,'output_tokens':0}},
                {'type':'request_started','handle':'h','ticket':'t2','reserve_tokens':130000}]
        b=c.accounting_for(events,{'h'})
        self.assertEqual((b['charged_tokens'],b['known_tokens'],b['held_tokens']),(260000,250,260000))
        self.assertEqual((b['unknown_calls'],b['unsettled_calls'],b['partial_reported_overlap_tokens']),(2,1,250))

    def test_duplicate_settlement_rejected(self):
        e=[{'type':'request_started','handle':'h','ticket':'t','reserve_tokens':130000},
           {'type':'request_finished','handle':'h','ticket':'t','usage':{'complete':True,'total_tokens':1,'input_tokens':1,'output_tokens':0}}]
        with self.assertRaises(ValueError):c.accounting_for(e+[e[1]],{'h'})

    def test_missing_time_not_zero_nearest_rank(self):
        rows=[row(duration=v,handle=str(i)) for i,v in enumerate(range(1,21))]+[row(duration=None)]
        t=c.timing(rows)
        self.assertEqual((t['N'],t['unknown_finished'],t['median_ms'],t['p95_ms_nearest_rank']),(20,1,10.5,19))

    def test_duplicate_phase_keys_rejected(self):
        phase={'keys':['B1.1@1'],'rows':[],'events':[],'label':'a'}
        with self.assertRaises(ValueError):c.benchmark_table('baf',[phase,dict(phase,label='b')],['B1.1'],1)

    def test_handle_reuse_rejected(self):
        a={'keys':['B1.1@1'],'rows':[row()],'events':[],'label':'a'}
        b={'keys':['B1.2@1'],'rows':[row(key='B1.2@1')],'events':[],'label':'b'}
        with self.assertRaises(ValueError):c.benchmark_table('baf',[a,b],['B1.1','B1.2'],1)

    def test_ticket_reuse_rejected(self):
        ev={'type':'request_started','ticket':'t','handle':'h','reserve_tokens':130000}
        a={'keys':['B1.1@1'],'rows':[],'events':[ev],'label':'a'}
        b={'keys':['B1.2@1'],'rows':[],'events':[ev],'label':'b'}
        with self.assertRaises(ValueError):c.benchmark_table('baf',[a,b],['B1.1','B1.2'],1)

if __name__=='__main__':unittest.main()
