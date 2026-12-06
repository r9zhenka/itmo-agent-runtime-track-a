"""Data-only pilot accounting tests; no candidate execution/provider calls."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from external_benchmarks.campaign import (BudgetExceeded, Campaign, CampaignError,
                                           UnsafeResume, usage_data, validate_manifest)


def manifest():
    return {'campaign_id': 'humaneval-pilot-fixture', 'phase': 'pilot',
            'task_ids': [f'HumanEval/{i}' for i in range(20)], 'modes': ['oneshot', 'agent'],
            'seed': 17, 'model': 'offline-fixture', 'dataset_sha256': 'a' * 64,
            'settings': {'source_sha256': 'b' * 64, 'max_model_calls': 16}, 'token_budget': 1_000_000}


def known(tokens):
    return {'total_tokens': tokens, 'complete': True}


def result(success=True, cleanup=True):
    return {'generation_success': success, 'cleanup_ok': cleanup, 'model_calls': 1, 'tool_calls': 0}


def grade(passed=True):
    return {'base_pass': passed, 'plus_pass': passed, 'pass': passed}


class HumanEvalCampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'campaign'

    def test_manifest_freezes_pilot_dataset_model_tasks_and_settings(self):
        expected = manifest()
        with Campaign(self.root, expected) as campaign:
            self.assertEqual(len(campaign.remaining()), 40)
            self.assertEqual(campaign.summary()['planned_solutions'], 40)
        for field, change in (('seed', 18), ('model', 'other'), ('dataset_sha256', 'c' * 64),
                              ('settings', {'max_model_calls': 15})):
            different = copy.deepcopy(expected)
            different[field] = change
            with self.subTest(field=field), self.assertRaises(CampaignError):
                Campaign(self.root, different)
        frozen = json.loads((self.root / 'manifest.json').read_text())
        frozen['model'] = 'tampered'
        with self.assertRaises(CampaignError):
            validate_manifest(frozen)
        for key, value in (('phase','full'), ('token_budget',1_000_001), ('token_budget',True),
                           ('task_ids',expected['task_ids'] * 2), ('modes',['same','same'])):
            bad = {**expected, key: value}
            with self.subTest(key=key), self.assertRaises(CampaignError):
                validate_manifest(bad)
        bad = copy.deepcopy(expected)
        bad['settings']['api_key'] = 'never-record-this'
        with self.assertRaises(CampaignError):
            validate_manifest(bad)

    def test_durable_intent_precedes_rpc_and_all_inflight_reserve_budget(self):
        with Campaign(self.root, manifest()) as campaign:
            handles = [campaign.begin(mode, 'HumanEval/0') for mode in ('oneshot','agent')]
            with patch('external_benchmarks.campaign.os.fsync', wraps=os.fsync) as sync:
                first = campaign.begin_call(handles[0], 600_000)
                self.assertGreater(sync.call_count, 0)
            events = [json.loads(line) for line in (self.root / 'events.jsonl').read_text().splitlines()]
            self.assertEqual(events[-1]['type'], 'request_started')
            self.assertEqual(events[-1]['ticket'], first)
            with self.assertRaises(BudgetExceeded):
                campaign.begin_call(handles[1], 400_001)
            second = campaign.begin_call(handles[1], 400_000)
            self.assertEqual(campaign.budget()['charged_tokens'], 1_000_000)
            self.assertEqual(campaign.budget()['unknown_calls'], 2)
            campaign.finish_call(first, known(100))
            campaign.finish_call(first, known(100))
            self.assertEqual(campaign.budget()['charged_tokens'], 400_100)
            self.assertEqual(campaign.budget()['model_calls_started'], 2)
            campaign.finish_call(second, None)
            self.assertEqual(campaign.budget()['charged_tokens'], 400_100)
            self.assertEqual(campaign.budget()['unknown_calls'], 1)
            with self.assertRaises(UnsafeResume):
                campaign.begin_call(handles[1], 1)
            with self.assertRaises(CampaignError):
                campaign.finish_call(first, known(0))

    def test_agent_multi_call_settlement_and_candidate_persisted_before_grade(self):
        with Campaign(self.root, manifest()) as campaign:
            handle = campaign.begin('agent', 'HumanEval/0')
            for tokens in (13, 17, 21):
                ticket = campaign.begin_call(handle, 130_000)
                campaign.finish_call(ticket, {'input_tokens': tokens-3, 'output_tokens': 3,
                                              'total_tokens': tokens, 'complete': True})
            with self.assertRaises(CampaignError):
                campaign.record_grade(handle, grade())
            code = 'def candidate():\n    return 42\n'
            candidate = campaign.finish(handle, result(), code)
            self.assertEqual(candidate['sha256'], hashlib.sha256(code.encode()).hexdigest())
            self.assertEqual((self.root/'candidates'/candidate['path']).read_text(), code)
            self.assertEqual(campaign.candidate_code(handle), code)
            self.assertEqual(campaign.events[-1]['type'], 'solution_finished')
            campaign.record_grade(handle, grade())
            campaign.record_grade(handle, grade())
            self.assertEqual(campaign.events[-1]['type'], 'grade_finished')
            self.assertEqual(campaign.budget()['known_tokens'], 51)
            self.assertEqual(campaign.budget()['charged_tokens'], 51)
            self.assertEqual(campaign.summary()['modes']['agent']['passed'], 1)
            with self.assertRaises(UnsafeResume):
                campaign.begin('agent', 'HumanEval/0')
            with self.assertRaises(CampaignError):
                campaign.finish(handle, result(), 'different candidate')

    def test_restart_never_retries_started_or_unknown_and_keeps_full_denominator(self):
        with Campaign(self.root, manifest()) as campaign:
            pending = campaign.begin('agent', 'HumanEval/0')
            campaign.begin_call(pending, 130_000)
            failed = campaign.begin('oneshot', 'HumanEval/0')
            call = campaign.begin_call(failed, 130_000)
            campaign.finish_call(call, {'input_tokens': 7, 'complete': False})
            campaign.finish(failed, result(False))
            campaign.record_grade(failed, grade(False))
            self.assertEqual(campaign.budget()['charged_tokens'], 260_000)
        with Campaign(self.root, manifest()) as reopened:
            self.assertNotIn(('agent','HumanEval/0'), reopened.remaining())
            self.assertNotIn(('oneshot','HumanEval/0'), reopened.remaining())
            self.assertEqual(len(reopened.remaining()), 38)
            with self.assertRaises(UnsafeResume):
                reopened.begin_call(pending, 100)
            with self.assertRaises(UnsafeResume):
                reopened.begin('agent', 'HumanEval/0')
            summary = reopened.summary()
            self.assertEqual(summary['planned_solutions'], 40)
            self.assertEqual(summary['budget']['charged_tokens'], 260_000)
            self.assertEqual(summary['budget']['known_tokens'], 7)
            self.assertEqual(summary['budget']['unknown_calls'], 2)
            self.assertEqual(summary['modes']['oneshot']['planned'], 20)
            self.assertEqual(summary['modes']['oneshot']['unresolved'], 19)
            self.assertIsNone(summary['modes']['oneshot']['wilson_95'])
            untouched = reopened.begin('agent', 'HumanEval/1')
            reopened.finish(untouched, result(False), None)
            with self.assertRaises(CampaignError):
                reopened.record_grade(untouched, grade(True))

    def test_runtime_failure_and_cleanup_failure_do_not_turn_good_code_into_headline_pass(self):
        with Campaign(self.root, manifest()) as campaign:
            for task, metadata in (('HumanEval/0',result(False)), ('HumanEval/1',result(True,False))):
                handle = campaign.begin('agent', task)
                campaign.finish(handle, metadata, 'def f(): return 1\n')
                campaign.record_grade(handle, grade(True))
            summary = campaign.summary()['modes']['agent']
            self.assertEqual(summary['candidate_code_plus_pass'], 2)
            self.assertEqual(summary['passed'], 0)
            self.assertEqual(summary['pass_fraction_planned_lower'], 0)
            self.assertEqual(summary['planned'], 20)

    def test_extra_tests_alone_or_grader_cleanup_failure_cannot_count_as_plus_pass(self):
        with Campaign(self.root, manifest()) as campaign:
            invalid = ({'base_pass':False,'plus_pass':True,'pass':False},
                       {'base_pass':True,'plus_pass':True,'pass':False,'error':{'kind':'cleanup'}},
                       {'base_pass':True,'plus_pass':True,'pass':True,'passed':False})
            for i, observation in enumerate(invalid):
                handle = campaign.begin('agent', f'HumanEval/{i}')
                campaign.finish(handle, result(), 'def f(): return 1\n')
                campaign.record_grade(handle, observation)
            summary = campaign.summary()['modes']['agent']
            self.assertEqual(summary['candidate_code_plus_pass'], 0)
            self.assertEqual(summary['passed'], 0)
            self.assertEqual(summary['graded'], 3)
            self.assertEqual(summary['planned'], 20)

    def test_one_writer_torn_journal_tamper_and_artifact_tamper_fail_closed(self):
        with Campaign(self.root, manifest()) as campaign:
            with self.assertRaises(CampaignError):
                Campaign(self.root, manifest())
            handle = campaign.begin('oneshot', 'HumanEval/0')
            candidate = campaign.finish(handle, result(), 'def f(): return 0\n')
        artifact = self.root/'candidates'/candidate['path']
        artifact.write_text('tampered')
        with self.assertRaises(CampaignError):
            Campaign(self.root, manifest())
        artifact.write_text('def f(): return 0\n')
        path = self.root/'events.jsonl'
        original = path.read_bytes()
        path.write_bytes(original + b'{"type":"request_started"')
        with self.assertRaises(CampaignError):
            Campaign(self.root, manifest())
        path.write_bytes(original.replace(b'oneshot', b'tamper!', 1))
        with self.assertRaises(CampaignError):
            Campaign(self.root, manifest())

    def test_budget_admission_is_atomic_for_parallel_calls(self):
        with Campaign(self.root, manifest()) as campaign:
            handles = [campaign.begin(mode, 'HumanEval/0') for mode in ('oneshot','agent')]
            barrier = threading.Barrier(3)
            successes, errors = [], []
            def reserve(handle):
                barrier.wait(3)
                try:
                    successes.append(campaign.begin_call(handle, 600_000))
                except BudgetExceeded:
                    errors.append('budget')
            workers = [threading.Thread(target=reserve,args=(handle,)) for handle in handles]
            for worker in workers:
                worker.start()
            barrier.wait(3)
            for worker in workers:
                worker.join(3)
                self.assertFalse(worker.is_alive())
            self.assertEqual(len(successes), 1)
            self.assertEqual(errors, ['budget'])
            self.assertEqual(campaign.budget()['charged_tokens'], 600_000)

    def test_persistence_error_does_not_return_a_ticket_or_admit_again(self):
        with Campaign(self.root, manifest()) as campaign:
            handle = campaign.begin('oneshot','HumanEval/0')
            with patch('external_benchmarks.campaign.os.fsync', side_effect=OSError('fixture disk failure')):
                with self.assertRaises(OSError):
                    campaign.begin_call(handle, 130_000)
            with self.assertRaises(CampaignError):
                campaign.begin_call(handle, 130_000)
        with Campaign(self.root, manifest()) as reopened:
            # The failed fsync might still have reached disk: retain intent.
            self.assertEqual(reopened.budget()['charged_tokens'], 130_000)
            self.assertEqual(reopened.budget()['unknown_calls'], 1)

    def test_usage_validation_and_complete_over_reservation_never_hides_spend(self):
        for bad in ({'total_tokens':True,'complete':True}, {'complete':True},
                    {'input_tokens':3,'output_tokens':4,'total_tokens':6,'complete':True},
                    {'total_tokens':-1,'complete':False}, {'total_tokens':7}):
            with self.subTest(bad=bad), self.assertRaises(CampaignError):
                usage_data(bad)
        with Campaign(self.root, manifest()) as campaign:
            handle = campaign.begin('agent','HumanEval/0')
            ticket = campaign.begin_call(handle, 100)
            campaign.finish_call(ticket, known(1_000_001))
            self.assertEqual(campaign.budget()['charged_tokens'], 1_000_001)
            self.assertFalse(campaign.budget()['within_cap'])
            with self.assertRaises(BudgetExceeded):
                campaign.begin_call(handle, 1)


if __name__ == '__main__':
    unittest.main()
