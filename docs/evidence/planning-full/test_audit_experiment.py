"""Synthetic evidence-only auditor checks, never provider/candidate execution."""
import base64
import copy
import json
import math
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

from audit_experiment import (AuditError, BAF_IDS, MODES, audit, decode, digest, encode,
                              frozen_manifest, planned_order, response_usage)


class AuditExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/'campaign'
        self.root.mkdir()
        self.source = Path(self.temp.name)/'source'
        self.source.mkdir()
        (self.source/'fixture.py').write_text('trusted fixture only\n')
        bases=sorted(BAF_IDS,key=lambda b:(digest(f'planning-full-ab-v1:42:baf:{b}'.encode()),b))
        self.manifest = {'campaign_id':'audit-fixture','phase':'planning-full-ab-v1',
            'task_ids':[f'{b}@{n}' for b in bases for n in range(1,4)],'modes':MODES,'seed':42,'model':'deepseek-ai/DeepSeek-V4.1-Flash-1017',
            'dataset_sha256':'a'*64,'settings':{'benchmark':'baf','repeats':3,'base_task_order':bases,
                'parallel':1,'call_reservation':130000,'max_request_bytes':100000,'agent_max_steps':16,
                'source_sha256':{'fixture.py':digest((self.source/'fixture.py').read_bytes())}},'token_budget':9000000}
        self.protocol(self.manifest,bases)
        self.partition(self.manifest,bases[:12],2345848)
        self.freeze()
        (self.root/'candidates').mkdir()
        self.events = []
        self.order = planned_order(self.manifest)
        (self.root/'events.jsonl').write_bytes(b'')

    @staticmethod
    def protocol(m,bases):
        s=m['settings']
        s.update(agent_run_timeout_s=600,generation={'temperature':0,'max_tokens':4096})
        s['source_fingerprint']=digest(encode(s['source_sha256']))
        s['checker_source_sha256']=dict(s['source_sha256'])
        s['checker_fingerprint']=digest(encode(s['checker_source_sha256']))
        s['fixtures']={b:{'prompt_sha256':'a'*64} for b in bases}
        s['fixture_fingerprint']=digest(encode(s['fixtures']))
        m['dataset_sha256']=(s['fixture_fingerprint'] if s['benchmark']=='baf' else
                            '42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f')

    @staticmethod
    def partition(m,reused_bases,charge):
        s=m['settings'];full=list(m['task_ids']);repeat=s['repeats']
        reused=[k for k in full if k.rsplit('@',1)[0] in set(reused_bases)]
        ref={'archive_root':'docs/evidence/planning-v2/'+s['benchmark'],'manifest_fingerprint':'d'*64,
             'manifest_sha256':'e'*64,'journal_sha256':'f'*64,'summary_sha256':'a'*64,
             'export_sha256':'b'*64,'audit_sha256':'c'*64,'task_ids':reused,
             'charged_tokens':charge,'known_tokens':charge-130000,'held_tokens':130000,
             'unknown_calls':1,'model_calls':20,'compatibility':{'same_model':True},
             'compatibility_sha256':digest(encode({'same_model':True}))}
        s.update(full_task_ids=full,reuse_task_ids=reused,initial_total_token_budget=m['token_budget'],
                 reused_charge_tokens=charge,reuse_refs=[ref])
        s['base_task_order']=[b for b in s['base_task_order'] if b not in set(reused_bases)]
        m['task_ids']=[k for k in full if k not in set(reused)]
        m['token_budget']-=charge

    def freeze(self):
        body = {k:v for k,v in self.manifest.items() if k != 'manifest_fingerprint'}
        self.manifest['manifest_fingerprint'] = digest(encode(body))
        (self.root/'manifest.json').write_bytes(encode(self.manifest)+b'\n')

    def event(self, kind, handle=None, **fields):
        row = {'seq':len(self.events)+1,'type':kind,'time':1.0,'handle':handle,
               'manifest_fingerprint':self.manifest['manifest_fingerprint'],
               'previous':self.events[-1]['event_fingerprint'] if self.events else None,**fields}
        if handle is None: row.pop('handle')
        row['event_fingerprint'] = digest(encode(row))
        self.events.append(row)
        (self.root/'events.jsonl').write_bytes(b''.join(encode(e)+b'\n' for e in self.events))

    def start(self,index=0):
        mode, task = self.order[index]
        handle = f'{index+1:032x}'
        self.event('solution_started',handle,mode=mode,task=task)
        return handle

    def finish(self, handle, *, artifact=True, success=True, cleanup=True):
        descriptor = None
        if artifact:
            code = "raise RuntimeError('NEVER_EXECUTE')"
            raw = encode({'format':'workspace-v1','files':{'solution.py':base64.b64encode(code.encode()).decode()}})
            sha = digest(raw)
            descriptor = {'path':sha+'.json','sha256':sha,'bytes':len(raw)}
            (self.root/'candidates'/descriptor['path']).write_bytes(raw)
        self.event('solution_finished',handle,result={'generation_success':success,'cleanup_ok':cleanup,
                   'outcome':'success' if success else 'error','duration_ms':1},candidate=descriptor)
        return descriptor

    def grade(self,handle,passed=True,**extra):
        self.event('grade_finished',handle,grade={'passed':passed,**extra})

    def request(self,handle,ticket='a'*32,reserve=130000):
        self.event('request_started',handle,ticket=ticket,reserve_tokens=reserve)
        return ticket

    def settle(self,handle,ticket='a'*32,complete=True,total=10):
        self.event('request_finished',handle,ticket=ticket,
                   usage={'complete':complete,'input_tokens':None,'output_tokens':None,'total_tokens':total})

    def minimal_complete_summary(self):
        # Fixed successful data fixture; expected aggregates are constructed from
        # known counts rather than calling the auditor's statistics implementation.
        started=[e for e in self.events if e['type']=='solution_started']
        for index in range(len(started),len(self.order)):
            handle=self.start(index);self.finish(handle);self.grade(handle)
        def stats(n):
            return {'planned':n,'started':n,'finished':n,'graded':n,'checker_passed':n,'passed':n,
                    'unresolved':0,'pass_fraction_planned_lower':1.0,'pass_fraction_planned_upper':1.0,
                    'reported_tokens':0,'charged_tokens':0,'held_tokens':0,'unknown_calls':0,'model_calls':0,
                    'duration_N':n,'median_duration_ms':1,'p95_duration_ms':1}
        n=len(self.manifest['task_ids']); fullstats=stats(n)
        z=1.959963984540054
        center=(1+z*z/(2*n))/(1+z*z/n)
        half=z*math.sqrt(z*z/(4*n*n))/(1+z*z/n)
        core={k:fullstats[k] for k in ('planned','started','finished','graded','checker_passed','passed','unresolved',
                                      'pass_fraction_planned_lower','pass_fraction_planned_upper')}
        core.update(strict_passed=n,wilson_95=[max(0,center-half),min(1,center+half)])
        exported=[]
        by_handle={}
        for event in self.events:by_handle.setdefault(event['handle'],{})[event['type']]=event
        for handle,events in by_handle.items():
            event,end,grade=(events[k] for k in ('solution_started','solution_finished','grade_finished'))
            base,repeat=event['task'].rsplit('@',1)
            exported.append({'manifest_fingerprint':self.manifest['manifest_fingerprint'],'model':'deepseek-ai/DeepSeek-V4.1-Flash-1017',
                             'handle':handle,'mode':event['mode'],'key':event['task'],'task':base,'repeat':int(repeat),
                             'result':end['result'],'candidate':end['candidate'],'grade':grade['grade']})
        bases=self.manifest['settings']['base_task_order']; repeats=self.manifest['settings']['repeats']
        value={'phase':'planning-full-ab-v1','benchmark':'baf','manifest_fingerprint':self.manifest['manifest_fingerprint'],
               'dataset_sha256':self.manifest['dataset_sha256'],'model':'deepseek-ai/DeepSeek-V4.1-Flash-1017','seed':42,
               'settings':self.manifest['settings'],'planned_solutions':2*n,'never_started':0,'complete':True,
               'native_complete':True,'full_planned_solutions':234,'reused_solutions':72,'reused_charge_tokens':2345848,
               'initial_total_token_budget':9000000,'combined_charged_tokens':2345848,'combined_effective_token_budget':9000000,
               'budget':{'token_budget':6654152,'initial_token_budget':6654152,'granted_tokens':0,'budget_grants':0,
                         'charged_tokens':0,'known_tokens':0,'held_tokens':0,'unknown_calls':0,'model_calls_started':0,'within_cap':True},
               'modes':{mode:core for mode in MODES},'performance':{mode:fullstats for mode in MODES},'attempts':exported,
               'matrix':[{'key':key,'task':key.rsplit('@',1)[0],'repeat':int(key.rsplit('@',1)[1]),
                          'modes':{mode:stats(1) for mode in MODES}} for key in self.manifest['task_ids']],
               'tasks':{base:{mode:stats(repeats) for mode in MODES} for base in bases},
               'repeats':{str(i):{mode:stats(len(bases)) for mode in MODES} for i in range(1,repeats+1)}}
        (self.root/'summary.json').write_bytes(encode(value)+b'\n')
        return value

    def test_complete_and_partial_counts_preserve_all_denominators(self):
        first = self.start();self.finish(first);self.grade(first)
        partial = audit(self.root,source_root=self.source)
        self.assertEqual(partial['planned_solutions'],162)
        self.assertEqual(partial['modes'][MODES[0]]['passed'],1)
        self.assertEqual(partial['modes'][MODES[1]]['unresolved'],81)
        self.assertFalse(partial['complete'])
        second = self.start(1);self.finish(second);self.grade(second)
        self.minimal_complete_summary()
        final = audit(self.root,source_root=self.source,require_complete=True)
        self.assertTrue(final['complete'])
        self.assertTrue(final['summary']['aligned_with_snapshot'])
        self.assertEqual(final['artifacts']['observations_checked'],162)
        self.assertFalse(final['candidate_execution'])
        self.assertEqual(final['paid_calls_by_auditor'],0)
        self.assertNotIn('base_passed',final['modes'][MODES[0]])

    def test_generic_checker_pass_does_not_promote_runtime_or_cleanup_failure(self):
        first = self.start();self.finish(first,success=False);self.grade(first)
        second = self.start(1);self.finish(second,cleanup=False);self.grade(second)
        result = audit(self.root)
        self.assertEqual([result['modes'][m]['checker_passed'] for m in MODES],[1,1])
        self.assertEqual([result['modes'][m]['passed'] for m in MODES],[0,0])
        self.assertEqual(result['planned_solutions'],162)

    def test_missing_artifact_never_passes_and_grade_requires_persisted_result(self):
        handle = self.start();self.grade(handle)
        with self.assertRaises(AuditError):audit(self.root)
        self.events = self.events[:1];self.finish(handle,artifact=False,success=False);self.grade(handle)
        with self.assertRaisesRegex(AuditError,'Missing candidate'):audit(self.root)

    def test_unknown_usage_retains_reserve_and_next_rpc_same_attempt_rejected(self):
        handle = self.start();self.request(handle);self.settle(handle,complete=False,total=7)
        result = audit(self.root)
        self.assertEqual((result['budget']['known_tokens'],result['budget']['held_tokens']),(7,130000))
        self.request(handle,'b'*32)
        with self.assertRaisesRegex(AuditError,'unfinished/unknown'):audit(self.root)

    def test_new_solution_after_orphan_and_duplicate_slots_are_rejected(self):
        self.start();self.start(1)
        with self.assertRaisesRegex(AuditError,'unfinished'):audit(self.root)
        self.events = self.events[:1]
        handle = self.events[0]['handle'];self.finish(handle,success=False,artifact=False);self.grade(handle,False)
        self.event('solution_started','f'*32,mode=MODES[0],task=self.order[0][1])
        with self.assertRaisesRegex(AuditError,'Duplicate'):audit(self.root)

    def test_budget_rejects_unreserved_calls_but_keeps_oversized_reported_usage(self):
        handle=self.start();self.request(handle);self.settle(handle,total=6654153)
        result=audit(self.root)
        self.assertFalse(result['budget']['within_cap'])
        self.assertEqual(result['budget']['known_tokens'],6654153)
        self.request(handle,'b'*32)
        with self.assertRaisesRegex(AuditError,'over experiment cap'):audit(self.root)

    def grant(self,old=6654152,new=7654152,reference='docs/approval.json',sha='c'*64):
        self.event('budget_granted',previous_cap=old,new_cap=new,
                   approval_reference=reference,approval_sha256=sha)

    def test_grant_preserves_manifest_and_future_admission_cap(self):
        manifest_before=(self.root/'manifest.json').read_bytes()
        handle=self.start();self.request(handle);self.settle(handle,total=6654151)
        self.finish(handle);self.grade(handle)
        self.grant()
        second=self.start(1);self.request(second,'b'*32)
        report=audit(self.root)
        self.assertEqual(report['budget']['token_budget'],7654152)
        self.assertEqual(report['budget']['initial_token_budget'],6654152)
        self.assertEqual(report['budget']['granted_tokens'],1000000)
        self.assertEqual(report['budget']['budget_grants'],1)
        self.assertEqual(report['budget_grants'][0]['seq'],6)
        self.assertEqual((self.root/'manifest.json').read_bytes(),manifest_before)
        self.assertEqual(report['manifest_fingerprint'],self.manifest['manifest_fingerprint'])

    def test_later_grant_cannot_forgive_old_over_cap_admission(self):
        handle=self.start();self.request(handle);self.settle(handle,total=6654151)
        self.request(handle,'b'*32);self.settle(handle,'b'*32,total=1)
        self.finish(handle);self.grade(handle);self.grant()
        with self.assertRaisesRegex(AuditError,'over experiment cap'):audit(self.root)

    def test_grants_reject_unfinished_wrong_prior_duplicate_and_nonpublic_approval(self):
        self.start();self.grant()
        with self.assertRaisesRegex(AuditError,'unfinished'):audit(self.root)
        self.events=[];self.grant(old=8000000)
        with self.assertRaisesRegex(AuditError,'chronological'):audit(self.root)
        self.events=[];self.grant();self.grant(old=7654152,new=8654152)
        with self.assertRaisesRegex(AuditError,'Duplicate'):audit(self.root)
        self.events=[];self.grant(reference='line\nbreak')
        with self.assertRaisesRegex(AuditError,'approval reference'):audit(self.root)
        self.events=[];self.grant();self.events[-1]['handle']='f'*32
        row=self.events[-1];row.pop('event_fingerprint');row['event_fingerprint']=digest(encode(row))
        (self.root/'events.jsonl').write_bytes(encode(row)+b'\n')
        with self.assertRaisesRegex(AuditError,'grant fields'):audit(self.root)

    def test_usage_matches_saved_response_and_missing_response_is_explicit(self):
        handle=self.start();self.request(handle);self.settle(handle,total=10)
        folder=self.root/'transcripts'/handle;folder.mkdir(parents=True)
        (folder/'001-request.json').write_bytes(encode({'v':0,'op':'complete','messages':[],'tools':[]}))
        result=audit(self.root)
        self.assertEqual(result['transcripts']['requests_checked'],1)
        self.assertEqual(result['transcripts']['complete_usage_without_response_tickets'],['a'*32])
        (folder/'001-response.json').write_bytes(encode({'usage':{'total_tokens':10},'message':{'content':'x'}}))
        self.assertEqual(audit(self.root)['transcripts']['responses_checked'],1)
        (folder/'001-response.json').write_bytes(encode({'usage':{'total_tokens':9}}))
        with self.assertRaisesRegex(AuditError,'raw saved response'):audit(self.root)
        expected=response_usage({'usage':{'prompt_tokens':3,'completion_tokens':4,'total_tokens':6}})
        self.assertEqual(expected,{'complete':False,'input_tokens':None,'output_tokens':None,'total_tokens':7})

    def test_journal_hash_torn_prefix_and_manifest_tamper_are_detected(self):
        self.start();path=self.root/'events.jsonl';raw=path.read_bytes()
        path.write_bytes(raw+b'{"torn":')
        partial=audit(self.root)
        self.assertEqual(partial['snapshot']['incomplete_tail_bytes'],8)
        with self.assertRaises(AuditError):audit(self.root,source_root=self.source,require_complete=True)
        path.write_bytes(raw.replace(b'plan-execute',b'plan-tamper!',1))
        with self.assertRaisesRegex(AuditError,'hash chain'):audit(self.root)
        bad=copy.deepcopy(self.manifest);bad['token_budget']=5000001
        with self.assertRaises(AuditError):frozen_manifest(encode(bad))

    def test_artifact_paths_bad_base64_links_and_source_drift_fail_closed(self):
        handle=self.start();descriptor=self.finish(handle);self.grade(handle)
        path=self.root/'candidates'/descriptor['path'];raw=path.read_bytes()
        other=Path(self.temp.name)/'outside';other.write_bytes(raw)
        path.unlink();path.symlink_to(other)
        with self.assertRaises((AuditError,OSError)):audit(self.root)
        path.unlink();os.link(other,path)
        with self.assertRaises(AuditError):audit(self.root)
        path.unlink();path.write_bytes(raw)
        (self.source/'fixture.py').write_text('source changed')
        with self.assertRaisesRegex(AuditError,'source hash'):audit(self.root,source_root=self.source)
        bad={'format':'workspace-v1','files':{'../escape.py':'eA=='}}
        raw=encode(bad);sha=digest(raw);(self.root/'candidates'/(sha+'.json')).write_bytes(raw)
        self.events=self.events[:1]
        self.event('solution_finished',handle,result={'generation_success':True,'cleanup_ok':True},
                   candidate={'path':sha+'.json','sha256':sha,'bytes':len(raw)})
        with self.assertRaisesRegex(AuditError,'Unsafe relative'):audit(self.root)

    def test_summary_is_compared_with_replay_and_complete_requires_source(self):
        first=self.start();self.finish(first);self.grade(first)
        second=self.start(1);self.finish(second);self.grade(second)
        value=self.minimal_complete_summary()
        with self.assertRaisesRegex(AuditError,'source-root'):audit(self.root,require_complete=True)
        value['modes'][MODES[0]]['passed']=0
        (self.root/'summary.json').write_bytes(encode(value))
        result=audit(self.root,source_root=self.source)
        self.assertFalse(result['summary']['aligned_with_snapshot'])
        with self.assertRaisesRegex(AuditError,'Summary'):audit(self.root,source_root=self.source,require_complete=True)

    def test_cli_creates_new_output_and_refuses_to_overwrite_it(self):
        output = Path(self.temp.name)/'audit.json'
        command = [sys.executable,str(Path(__file__).with_name('audit_experiment.py')),
                   '--campaign',str(self.root),'--source-root',str(self.source),'--output',str(output)]
        first = subprocess.run(command,capture_output=True,text=True,timeout=10)
        self.assertEqual(first.returncode,0,first.stderr)
        original = output.read_bytes()
        self.assertTrue(decode(original)['valid_journal_prefix'])
        second = subprocess.run(command,capture_output=True,text=True,timeout=10)
        self.assertEqual(second.returncode,2)
        self.assertEqual(output.read_bytes(),original)

    def test_first_policy_alternates_by_expanded_task_repeat_slot(self):
        value = copy.deepcopy(self.manifest)
        value['settings']['repeats'] = 3
        value['settings']['base_task_order'] = ['B4.2','C1']
        value['task_ids'] = [f'{base}@{n}' for base in ('B4.2','C1') for n in range(1,4)]
        order = planned_order(value)
        self.assertEqual(order, [
            (MODES[0],'B4.2@1'),(MODES[1],'B4.2@1'),
            (MODES[1],'B4.2@2'),(MODES[0],'B4.2@2'),
            (MODES[0],'B4.2@3'),(MODES[1],'B4.2@3'),
            (MODES[1],'C1@1'),(MODES[0],'C1@1'),
            (MODES[0],'C1@2'),(MODES[1],'C1@2'),
            (MODES[1],'C1@3'),(MODES[0],'C1@3')])

    def test_full_membership_baf_and_all_164_humaneval_tasks(self):
        self.assertEqual(len(planned_order(frozen_manifest(encode(self.manifest)))),162)
        body=copy.deepcopy(self.manifest);body.pop('manifest_fingerprint')
        s=body['settings'];s.update(benchmark='humaneval',repeats=1)
        bases=sorted((f'HumanEval/{n}' for n in range(164)),key=lambda b:(digest(f'planning-full-ab-v1:42:humaneval:{b}'.encode()),b))
        s['base_task_order']=bases;body['task_ids']=[f'{b}@1' for b in bases];body['token_budget']=6000000
        self.protocol(body,bases)
        self.partition(body,bases[:20],610218)
        body['manifest_fingerprint']=digest(encode(body))
        self.assertEqual(len(planned_order(frozen_manifest(encode(body)))),288)
        for badkey in ('HumanEval/164@1','HumanEval/01@1'):
            bad=copy.deepcopy(body);bad.pop('manifest_fingerprint');bad['task_ids'][0]=badkey
            bad['manifest_fingerprint']=digest(encode(bad))
            with self.assertRaises(AuditError):frozen_manifest(encode(bad))
        bad=copy.deepcopy(body);bad.pop('manifest_fingerprint');bad['task_ids'].pop()
        bad['manifest_fingerprint']=digest(encode(bad))
        with self.assertRaises(AuditError):frozen_manifest(encode(bad))

    def test_reuse_requires_exact_partition_all_repeats_and_retained_charges(self):
        self.assertEqual(len(frozen_manifest(encode(self.manifest))['task_ids']),81)
        for mutate in (lambda x:x['settings']['reuse_task_ids'].pop(),
                       lambda x:x.update(token_budget=9000000),
                       lambda x:x['settings'].update(reuse_refs=[]),
                       lambda x:x['task_ids'].append(x['settings']['reuse_task_ids'][0]),
                       lambda x:x['settings']['reuse_refs'][0].update(charged_tokens=2345847),
                       lambda x:x['settings']['reuse_refs'][0].update(compatibility_sha256='0'*64)):
            bad=copy.deepcopy(self.manifest);bad.pop('manifest_fingerprint');mutate(bad)
            bad['manifest_fingerprint']=digest(encode(bad))
            with self.assertRaises(AuditError):frozen_manifest(encode(bad))


if __name__=='__main__':
    unittest.main()
