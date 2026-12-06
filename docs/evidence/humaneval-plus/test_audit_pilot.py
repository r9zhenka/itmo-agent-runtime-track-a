"""Synthetic data-only auditor regressions, outside the frozen benchmark sources."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from audit_pilot import (AuditError, DATASET_SHA256, audit, digest, encode, planned_order)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        tasks = [f'HumanEval/{i}' for i in range(164)]
        selected = sorted(tasks,key=lambda t:(digest(f'humanevalplus-pilot-v1:42:{t}'.encode()),t))[:20]
        self.manifest = {'campaign_id':'auditor-offline-fixture','phase':'pilot','seed':42,'model':'synthetic',
                         'dataset_sha256':DATASET_SHA256,'modes':['one-shot','plan-execute'],
                         'task_ids':sorted(selected,key=lambda t:int(t.split('/')[1])), 'token_budget':1000000,
                         'settings':{'dataset_version':'v0.1.10','evalplus_version':'0.3.1',
                                     'call_reservation':130000,'max_request_bytes':100000,
                                     'generation':{'temperature':0,'max_tokens':4096},'parallel':1,'agent_max_steps':16,
                                     'source_sha256':{'fixture.py':'b'*64},
                                     'mode_order':'alternate first mode by frozen task index; paired sequential'}}
        self.manifest['manifest_fingerprint'] = digest(encode(self.manifest))
        (self.root/'manifest.json').write_bytes(encode(self.manifest)+b'\n')
        (self.root/'candidates').mkdir()
        self.events = []
        self.order = planned_order(self.manifest)

    def event(self,kind,handle,**fields):
        event = {'seq':len(self.events)+1,'type':kind,'handle':handle,'time':1.0,
                 'previous':self.events[-1]['event_fingerprint'] if self.events else None,
                 'manifest_fingerprint':self.manifest['manifest_fingerprint'],**fields}
        event['event_fingerprint'] = digest(encode(event))
        self.events.append(event)
        (self.root/'events.jsonl').write_bytes(b''.join(encode(e)+b'\n' for e in self.events))

    def start(self,index=0):
        mode,task = self.order[index]
        handle = f'{index+1:032x}'
        self.event('solution_started',handle,mode=mode,task=task)
        return handle

    def finish(self,handle,code=None,success=False):
        descriptor = None
        if code is not None:
            raw = code.encode()
            sha = hashlib.sha256(raw).hexdigest()
            descriptor = {'path':sha+'.py','sha256':sha,'bytes':len(raw)}
            (self.root/'candidates'/descriptor['path']).write_bytes(raw)
        self.event('solution_finished',handle,result={'generation_success':success,'cleanup_ok':True,
                   'outcome':'success' if success else 'error','duration_ms':1},candidate=descriptor)
        return descriptor

    def grade(self,handle,passed=False):
        self.event('grade_finished',handle,grade={'base_pass':passed,'plus_pass':passed,'pass':passed})

    def test_candidate_is_only_hashed_never_executed_and_denominator_is40(self):
        handle = self.start()
        self.finish(handle,"raise RuntimeError('AUDITOR_MUST_NEVER_EXECUTE_CANDIDATE')\n",True)
        self.grade(handle,True)
        result = audit(self.root)
        self.assertEqual(result['planned_solutions'],40)
        self.assertEqual(result['modes']['one-shot']['passed'],1)
        self.assertFalse(result['complete'])
        self.assertFalse(result['candidate_execution'])

    def test_duplicate_key_and_parallel_unfinished_start_rejected(self):
        handle = self.start()
        self.event('solution_started','f'*32,mode=self.order[0][0],task=self.order[0][1])
        with self.assertRaises(AuditError):
            audit(self.root)
        self.events = self.events[:1]
        self.start(1)
        with self.assertRaisesRegex(AuditError,'unfinished'):
            audit(self.root)

    def test_settlement_without_rpc_intent_and_grade_before_result_rejected(self):
        handle = self.start()
        self.event('request_finished',handle,ticket='f'*32,
                   usage={'complete':True,'input_tokens':None,'output_tokens':None,'total_tokens':0})
        with self.assertRaisesRegex(AuditError,'intent'):
            audit(self.root)
        self.events = self.events[:1]
        self.grade(handle,False)
        with self.assertRaisesRegex(AuditError,'Grading preceded'):
            audit(self.root)

    def test_unknown_usage_cannot_be_retried_in_same_solution(self):
        handle = self.start()
        self.event('request_started',handle,ticket='a'*32,reserve_tokens=130000)
        self.event('request_finished',handle,ticket='a'*32,
                   usage={'complete':False,'input_tokens':None,'output_tokens':None,'total_tokens':3})
        self.event('request_started',handle,ticket='b'*32,reserve_tokens=130000)
        with self.assertRaisesRegex(AuditError,'unfinished/unknown'):
            audit(self.root)

    def test_every_unknown_call_is_counted_against_global_cap(self):
        for index in range(8):
            handle = self.start(index)
            ticket = f'{index+101:032x}'
            self.event('request_started',handle,ticket=ticket,reserve_tokens=130000)
            if index == 7:
                break
            self.event('request_finished',handle,ticket=ticket,
                       usage={'complete':False,'input_tokens':None,'output_tokens':None,'total_tokens':0})
            self.finish(handle)
            self.grade(handle)
        with self.assertRaisesRegex(AuditError,'headroom'):
            audit(self.root)

    def test_candidate_hash_and_unsafe_filename_rejected(self):
        handle = self.start()
        descriptor = self.finish(handle,'fixture data')
        (self.root/'candidates'/descriptor['path']).write_text('changed')
        with self.assertRaisesRegex(AuditError,'hash/length'):
            audit(self.root)
        self.events = self.events[:1]
        self.event('solution_finished',handle,result={},candidate={**descriptor,'path':'../escape.py'})
        with self.assertRaisesRegex(AuditError,'Unsafe candidate'):
            audit(self.root)

    def test_raw_success_partial_usage_cannot_be_falsely_settled_as_complete(self):
        handle = self.start()
        self.event('request_started',handle,ticket='a'*32,reserve_tokens=130000)
        self.event('request_finished',handle,ticket='a'*32,
                   usage={'complete':True,'input_tokens':None,'output_tokens':None,'total_tokens':7})
        folder = self.root/'transcripts'/handle
        folder.mkdir(parents=True)
        (folder/'001-response.json').write_text(json.dumps({'usage':{'total_tokens':7},'usage_complete':False}))
        with self.assertRaisesRegex(AuditError,'raw response usage'):
            audit(self.root)

    def test_torn_tail_is_explicit_and_complete_audit_rejects_it(self):
        self.start()
        with (self.root/'events.jsonl').open('ab') as stream:
            stream.write(b'{"partial":')
        result = audit(self.root)
        self.assertEqual(result['snapshot']['incomplete_tail_bytes'],11)
        with self.assertRaisesRegex(AuditError,'incomplete'):
            audit(self.root,require_complete=True)

    def test_full_failed_cohort_has40_denominator_and_summary_mismatch_is_fatal(self):
        for index in range(40):
            handle = self.start(index)
            self.finish(handle)
            self.grade(handle)
        result = audit(self.root)
        self.assertTrue(result['complete'])
        self.assertEqual(result['finished'],40)
        rows = []
        for index,(mode,task) in enumerate(self.order):
            rows.append({'handle':f'{index+1:032x}','mode':mode,'task':task,
                         'result':{'generation_success':False,'cleanup_ok':True,'outcome':'error','duration_ms':1},
                         'candidate':None,'grade':{'base_pass':False,'plus_pass':False,'pass':False}})
        summary = {'manifest_fingerprint':self.manifest['manifest_fingerprint'],'planned_solutions':40,
                   'attempts':rows,
                   'never_started':0,'complete':True,'budget':result['budget'],'modes':result['modes'],
                   'performance':{mode:{'reported_tokens':0,'model_calls':0,'median_duration_ms':1}
                                  for mode in self.manifest['modes']}}
        (self.root/'summary.json').write_text(json.dumps(summary))
        self.assertTrue(audit(self.root,require_complete=True)['summary']['aligned_with_snapshot'])
        summary['modes']['one-shot']['passed'] = 1
        (self.root/'summary.json').write_text(json.dumps(summary))
        with self.assertRaisesRegex(AuditError,'disagrees'):
            audit(self.root,require_complete=True)


if __name__ == '__main__':
    unittest.main()
