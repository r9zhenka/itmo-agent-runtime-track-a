"""Synthetic data-only planning ledger checks; no provider/grader execution."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from external_benchmarks.campaign import BudgetExceeded, Campaign, CampaignError, UnsafeResume
from external_benchmarks.planning_campaign import (BAF_IDS, MODES, PHASE, PlanningCampaign,
                                                    validate_manifest)


def manifest(benchmark='baf', repeats=1, bases=None, cap=5_000_000):
    if bases is None:
        bases = ['B4.2', 'B5.4'] if benchmark == 'baf' else ['HumanEval/0', 'HumanEval/163']
    return {'campaign_id': 'planning-ledger-fixture', 'phase': PHASE,
            'task_ids': [f'{task}@{repeat}' for task in bases for repeat in range(1, repeats+1)],
            'modes': list(MODES), 'seed': 42, 'model': 'offline-fixture',
            'dataset_sha256': 'a'*64, 'settings': {'benchmark': benchmark, 'repeats': repeats},
            'token_budget': cap}


def result(success=True, cleanup=True, outcome='success'):
    return {'generation_success': success, 'cleanup_ok': cleanup, 'outcome': outcome}


def bundle(text='data, never executed'):
    return json.dumps({'files': [{'path': 'solution.py', 'content': text}]})


def known(tokens):
    return {'complete': True, 'total_tokens': tokens}


class PlanningCampaignTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/'campaign'

    def test_manifest_is_versioned_bounded_and_freezes_task_repeat_keys(self):
        full = manifest(repeats=3, bases=sorted(BAF_IDS))
        self.assertEqual(len(full['task_ids']), 117)
        frozen = validate_manifest(full)
        self.assertEqual(validate_manifest(frozen), frozen)
        self.assertEqual(validate_manifest(manifest('humaneval'))['settings']['benchmark'], 'humaneval')
        invalid = []
        for key, value in (('phase','pilot'), ('token_budget',5_000_001), ('token_budget',True),
                           ('token_budget',0), ('seed',False), ('seed',-1), ('model',' '),
                           ('dataset_sha256','z'*64), ('modes',list(reversed(MODES))),
                           ('task_ids',[]), ('task_ids',['B4.2']), ('task_ids',['B4.2@01']),
                           ('task_ids',['B4.2@0']), ('task_ids',['B4.2@2']), ('task_ids',['B9.4@1']),
                           ('task_ids',['B10.1@1']), ('task_ids',['C5@1']),
                           ('task_ids',['B4.2@1','B4.2@1']), ('task_ids',[1])):
            invalid.append({**manifest(),key:value})
        for settings in ({'benchmark':'other','repeats':1},{'benchmark':'baf','repeats':True},
                         {'benchmark':'baf','repeats':0},{'benchmark':'baf','repeats':118},
                         {'benchmark':'baf'}, {'benchmark':'baf','repeats':1,'api_key':'not-a-secret-fixture'}):
            invalid.append({**manifest(),'settings':settings})
        invalid.extend([manifest(repeats=3,bases=['B4.2']) | {'task_ids':['B4.2@1','B4.2@3']},
                        manifest('humaneval',bases=['HumanEval/164']), manifest('humaneval',bases=['HumanEval/01']),
                        manifest('humaneval',bases=['B4.2']), full | {'task_ids':full['task_ids']+['C1@4']},
                        frozen | {'model':'changed'}, manifest() | {'extra':'field'}])
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(CampaignError):
                validate_manifest(value)
        with PlanningCampaign(self.root, manifest()) as campaign:
            self.assertEqual(campaign.summary()['planned_solutions'], 4)
        with self.assertRaises(CampaignError):
            PlanningCampaign(self.root, {**manifest(),'seed':43})

    def test_frozen_nested_manifest_does_not_alias_the_callers_containers(self):
        value = manifest()
        original = copy.deepcopy(value)
        with PlanningCampaign(self.root, value) as campaign:
            value['task_ids'].append('C4@1')
            value['settings']['repeats'] = 99
            value['settings']['new'] = 'external edit'
            self.assertEqual(campaign.manifest['task_ids'], original['task_ids'])
            self.assertEqual(campaign.manifest['settings'], original['settings'])
            with self.assertRaises(CampaignError):campaign.begin(MODES[0], 'C4@1')
            self.assertEqual(campaign.summary()['planned_solutions'], 4)
        with PlanningCampaign(self.root, original) as reopened:
            self.assertEqual(reopened.manifest['task_ids'], original['task_ids'])

    def test_old_humaneval_schema_cap_and_py_artifacts_stay_unchanged(self):
        old = {'campaign_id':'old-fixture','phase':'pilot','task_ids':[f'HumanEval/{i}' for i in range(20)],
               'modes':['oneshot','agent'],'seed':42,'model':'offline','dataset_sha256':'b'*64,
               'settings':{},'token_budget':1_000_000}
        with Campaign(self.root, old) as campaign:
            handle = campaign.begin('agent','HumanEval/0')
            descriptor = campaign.finish(handle, result(), 'def f(): return 1\n')
            self.assertTrue(descriptor['path'].endswith('.py'))
            campaign.record_grade(handle, {'base_pass':True,'plus_pass':True})
            self.assertEqual(campaign.summary()['modes']['agent']['passed'], 1)
        for bad in (old | {'token_budget':1_000_001}, old | {'task_ids':['HumanEval/0']}, manifest()):
            with self.assertRaises(CampaignError):
                Campaign(Path(self.temp.name)/'bad', bad)

    def test_5m_admission_reserves_all_inflight_and_never_erases_known_spend(self):
        value = manifest(repeats=3, bases=sorted(BAF_IDS)[:13])
        with PlanningCampaign(self.root, value) as campaign:
            handles = [campaign.begin(MODES[0], task) for task in value['task_ids']]
            for handle in handles[:38]:
                campaign.begin_call(handle, 130_000)
            self.assertEqual(campaign.budget()['charged_tokens'], 4_940_000)
            self.assertEqual(campaign.budget()['unknown_calls'], 38)
            with self.assertRaises(BudgetExceeded):
                campaign.begin_call(handles[-1], 130_000)
            with self.assertRaises(CampaignError):
                campaign.begin_call(handles[-1], 1_000_001)
            ticket = campaign.attempts[handles[0]]['calls'][0]
            campaign.finish_call(ticket, known(200_001))
            self.assertEqual(campaign.budget()['charged_tokens'], 5_010_001)
            self.assertFalse(campaign.budget()['within_cap'])
            with self.assertRaises(BudgetExceeded):
                campaign.begin_call(handles[-1], 1)

    def test_parallel_budget_admission_is_atomic_under_shared_ledger_lock(self):
        with PlanningCampaign(self.root, manifest(cap=130_000)) as campaign:
            handles = [campaign.begin(mode,'B4.2@1') for mode in MODES]
            barrier, winners, failures = threading.Barrier(2), [], []
            def reserve(handle):
                barrier.wait(3)
                try:winners.append(campaign.begin_call(handle,130_000))
                except BudgetExceeded:failures.append('budget')
            threads = [threading.Thread(target=reserve,args=(h,)) for h in handles]
            for thread in threads:thread.start()
            for thread in threads:thread.join(4)
            self.assertTrue(all(not t.is_alive() for t in threads))
            self.assertEqual((len(winners),failures),(1,['budget']))
            self.assertEqual(campaign.budget()['charged_tokens'],130_000)

    def test_json_artifact_is_durable_before_generic_grade_and_never_executes(self):
        sentinel = Path(self.temp.name)/'must-not-exist'
        text = bundle(f'__import__("pathlib").Path({str(sentinel)!r}).write_text("executed")')
        with PlanningCampaign(self.root, manifest()) as campaign:
            handle = campaign.begin(MODES[0],'B4.2@1')
            with self.assertRaises(CampaignError):campaign.record_grade(handle,{'passed':True})
            descriptor = campaign.finish(handle,result(),text)
            self.assertEqual(descriptor,{'path':hashlib.sha256(text.encode()).hexdigest()+'.json',
                                         'sha256':hashlib.sha256(text.encode()).hexdigest(),'bytes':len(text.encode())})
            self.assertEqual((campaign.artifacts/descriptor['path']).read_text(),text)
            self.assertEqual(campaign.candidate_code(handle),text)
            self.assertEqual(campaign.events[-1]['type'],'solution_finished')
            for grade in ({'passed':1},{'pass':True},{'passed':True,'secret':'fixture'}):
                with self.assertRaises(CampaignError):campaign.record_grade(handle,grade)
            campaign.record_grade(handle,{'passed':True,'checker':'fixture'})
            campaign.record_grade(handle,{'passed':True,'checker':'fixture'})
            summary = campaign.summary()['modes'][MODES[0]]
            self.assertEqual((summary['checker_passed'],summary['passed']),(1,1))
            self.assertNotIn('base_passed',summary)
            self.assertNotIn('candidate_code_plus_pass',summary)
        with PlanningCampaign(self.root, manifest()) as reopened:
            self.assertEqual(reopened.candidate_code(handle),text)
            reopened.assert_safe_to_continue()
        self.assertFalse(sentinel.exists())

    def test_persisted_result_and_grade_are_detached_from_external_edits(self):
        with PlanningCampaign(self.root, manifest()) as campaign:
            handle = campaign.begin(MODES[0], 'B4.2@1')
            metadata, grade = result(), {'passed': True, 'details': {'checked': True}}
            campaign.finish(handle, metadata, bundle())
            campaign.record_grade(handle, grade)
            metadata['generation_success'] = False
            grade['passed'] = False
            grade['details']['checked'] = False
            self.assertTrue(campaign.attempts[handle]['result']['generation_success'])
            self.assertTrue(campaign.attempts[handle]['grade']['passed'])
            self.assertTrue(campaign.attempts[handle]['grade']['details']['checked'])
            self.assertEqual(campaign.summary()['modes'][MODES[0]]['passed'], 1)
        with PlanningCampaign(self.root, manifest()) as reopened:
            self.assertEqual(reopened.summary()['modes'][MODES[0]]['passed'], 1)

    def test_invalid_json_bundle_never_finishes_or_creates_artifact(self):
        with PlanningCampaign(self.root, manifest()) as campaign:
            handle = campaign.begin(MODES[0],'B4.2@1')
            for code in ('not JSON','[]','"text"','{"x":NaN}','{"x":1,"x":2}',42,'\ud800','{"x":"'+'x'*1_048_576+'"}'):
                with self.subTest(code=repr(code)[:50]),self.assertRaises(CampaignError):
                    campaign.finish(handle,result(),code)
            self.assertIsNone(campaign.attempts[handle]['result'])
            self.assertEqual(list(campaign.artifacts.iterdir()),[])
            campaign.finish(handle,result(False),None)
            with self.assertRaises(CampaignError):campaign.record_grade(handle,{'passed':True})
            campaign.record_grade(handle,{'passed':False,'error':'missing_candidate'})

    def test_summary_keeps_failures_and_all_planned_slots_in_denominator(self):
        value = manifest(bases=['B4.2','B5.4','C1'])
        with PlanningCampaign(self.root,value) as campaign:
            for task, metadata, grade in (
                ('B4.2@1',result(False),{'passed':True}),
                ('B5.4@1',result(True,False),{'passed':True}),
                ('C1@1',result(),{'passed':True,'error':{'kind':'grader_cleanup'}})):
                handle=campaign.begin(MODES[0],task);campaign.finish(handle,metadata,bundle());campaign.record_grade(handle,grade)
            for task, metadata, artifact in (('B4.2@1',result(),bundle()),('B5.4@1',result(False,True,'error'),None)):
                handle=campaign.begin(MODES[1],task);campaign.finish(handle,metadata,artifact)
                if artifact:campaign.record_grade(handle,{'passed':True})
            summary=campaign.summary()
            self.assertFalse(summary['complete'])
            self.assertEqual(summary['planned_solutions'],6)
            self.assertEqual(summary['never_started'],1)
            first,second=(summary['modes'][m] for m in MODES)
            self.assertEqual((first['planned'],first['checker_passed'],first['passed'],first['unresolved']),(3,2,0,0))
            self.assertIsNotNone(first['wilson_95'])
            self.assertEqual((second['planned'],second['checker_passed'],second['passed'],second['unresolved']),(3,1,1,1))
            self.assertEqual(second['pass_fraction_planned_lower'],1/3)
            self.assertEqual(second['pass_fraction_planned_upper'],2/3)
            self.assertIsNone(second['wilson_95'])

    def test_reopen_orphans_block_even_never_started_paid_slots(self):
        with PlanningCampaign(self.root,manifest()) as campaign:
            handle=campaign.begin(MODES[0],'B4.2@1');ticket=campaign.begin_call(handle,130_000)
            with self.assertRaises(UnsafeResume):campaign.assert_safe_to_continue()
        with PlanningCampaign(self.root,manifest()) as reopened:
            for action in (reopened.assert_safe_to_continue,
                           lambda:reopened.begin(MODES[1],'B5.4@1'),
                           lambda:reopened.begin_call(handle,130_000),
                           lambda:reopened.finish_call(ticket,None)):
                with self.assertRaises(UnsafeResume):action()
            self.assertEqual(reopened.budget()['charged_tokens'],130_000)
            self.assertEqual(reopened.budget()['unknown_calls'],1)
            self.assertEqual(len(reopened.remaining()),3)
            self.assertIsNone(reopened.attempts[handle]['result'])

    def test_settled_unknown_failed_slot_stays_failed_and_can_only_start_untouched(self):
        with PlanningCampaign(self.root,manifest()) as campaign:
            handle=campaign.begin(MODES[0],'B4.2@1');ticket=campaign.begin_call(handle,130_000)
            campaign.finish_call(ticket,None);campaign.finish(handle,result(False,True,'error'),None)
            campaign.record_grade(handle,{'passed':False,'error':'provider_unknown'})
        with PlanningCampaign(self.root,manifest()) as reopened:
            reopened.assert_safe_to_continue()
            self.assertEqual(reopened.budget()['charged_tokens'],130_000)
            self.assertEqual(reopened.budget()['known_tokens'],0)
            self.assertEqual(reopened.budget()['unknown_calls'],1)
            with self.assertRaises(UnsafeResume):reopened.begin(MODES[0],'B4.2@1')
            new=reopened.begin(MODES[1],'B5.4@1');reopened.finish(new,result(),bundle());reopened.record_grade(new,{'passed':True})
            self.assertEqual(reopened.summary()['modes'][MODES[0]]['passed'],0)

    def test_flock_hash_chain_torn_write_and_ambiguous_fsync_fail_closed(self):
        with PlanningCampaign(self.root,manifest()) as campaign:
            with self.assertRaises(CampaignError):PlanningCampaign(self.root,manifest())
            handle=campaign.begin(MODES[0],'B4.2@1')
            with patch('external_benchmarks.campaign.os.fsync',side_effect=OSError('fixture failure')):
                with self.assertRaises(OSError):campaign.begin_call(handle,130_000)
            with self.assertRaises(CampaignError):campaign.begin_call(handle,130_000)
        with PlanningCampaign(self.root,manifest()) as reopened:
            self.assertEqual(reopened.budget()['charged_tokens'],130_000)
            with self.assertRaises(UnsafeResume):reopened.assert_safe_to_continue()
        path=self.root/'events.jsonl';original=path.read_bytes()
        for raw in (original+b'{"seq":',original.replace(b'plan-execute',b'plan-tamper!',1)):
            path.write_bytes(raw)
            with self.assertRaises(CampaignError):PlanningCampaign(self.root,manifest())
        path.write_bytes(original)

    def test_artifact_paths_symlinks_hardlinks_and_fifo_are_rejected_without_execution(self):
        with PlanningCampaign(self.root,manifest()) as campaign:
            handle=campaign.begin(MODES[0],'B4.2@1');desc=campaign.finish(handle,result(),bundle())
            artifact=campaign.artifacts/desc['path'];raw=artifact.read_bytes()
            for bad in ({**desc,'path':'../'+desc['path']},{**desc,'path':desc['sha256']+'.py'},
                        {**desc,'bytes':True}):
                with self.assertRaises(CampaignError):campaign._read_candidate(bad)
            other=Path(self.temp.name)/'outside';other.write_bytes(raw)
            artifact.unlink();artifact.symlink_to(other)
            with self.assertRaises(OSError):campaign._read_candidate(desc)
            artifact.unlink();os.link(other,artifact)
            with self.assertRaises(CampaignError):campaign._read_candidate(desc)
            artifact.unlink();os.mkfifo(artifact)
            with self.assertRaises(CampaignError):campaign._read_candidate(desc)
            artifact.unlink();artifact.write_bytes(raw)
        artifact.write_bytes(b'{"tampered":true}')
        with self.assertRaises(CampaignError):PlanningCampaign(self.root,manifest())

    def test_complete_generic_summary_has_no_humaneval_specific_grade_aliases(self):
        for benchmark in ('baf','humaneval'):
            root=Path(self.temp.name)/benchmark;value=manifest(benchmark,bases=['B4.2'] if benchmark=='baf' else ['HumanEval/0'])
            with PlanningCampaign(root,value) as campaign:
                for mode in MODES:
                    handle=campaign.begin(mode,value['task_ids'][0]);campaign.finish(handle,result(),bundle());campaign.record_grade(handle,{'passed':True})
                summary=campaign.summary()
                self.assertTrue(summary['complete'])
                self.assertEqual(summary['never_started'],0)
                self.assertEqual(summary['planned_solutions'],2)
                for row in summary['modes'].values():
                    self.assertEqual((row['planned'],row['checker_passed'],row['passed']),(1,1,1))
                    self.assertFalse(any('base_pass' in k or 'plus_pass' in k for k in row))


if __name__ == '__main__':
    unittest.main()
