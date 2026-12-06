"""Operator stop/review semantics, without running Docker, SSH or a model."""
from pathlib import Path
from types import SimpleNamespace
import unittest

from scripts.full_planning_supervisor import child_arguments,classify_batch,compact


class FullSupervisorTests(unittest.TestCase):
    def test_budget_exit_two_requests_approval_instead_of_treating_it_as_success(self):
        self.assertEqual(classify_batch(2,{'complete':False,'stop_reason':'budget_stop'}),'awaiting_budget_approval')
        self.assertEqual(classify_batch(2,{'complete':True,'stop_reason':'budget_stop'}),'experiment_complete')
        self.assertEqual(classify_batch(2,{'complete':False,'stop_reason':None}),'controller_failed')

    def test_no_retry_after_cleanup_source_or_unclassified_failure(self):
        for code,reason in ((1,'requested_batch_complete'),(2,'cleanup_failed'),
                            (2,'service_preflight_failed'),(0,'source_drift'),(0,'guard_or_controller_failure')):
            with self.subTest(code=code,reason=reason):
                self.assertNotIn(classify_batch(code,{'complete':True,'stop_reason':reason}),
                                 ('continue','experiment_complete'))
        self.assertEqual(classify_batch(0,None),'summary_missing')

    def test_only_clean_complete_or_requested_batch_continues(self):
        self.assertEqual(classify_batch(0,{'complete':True,'stop_reason':None}),'experiment_complete')
        self.assertEqual(classify_batch(0,{'complete':True,'stop_reason':'requested_batch_complete'}),'experiment_complete')
        self.assertEqual(classify_batch(0,{'complete':False,'stop_reason':'requested_batch_complete'}),'continue')
        self.assertEqual(classify_batch(0,{'complete':False,'stop_reason':None}),'halted_for_review')

    def test_child_keeps_initial_total_cap_and_pinned_profile_after_native_grant(self):
        manifest={'settings':{'benchmark':'humaneval','reuse_refs':[{'archive_root':'docs/evidence/planning-v2/humaneval'}],
                             'sandbox_image':'sha256:'+'a'*64,'grader_image':'sha256:'+'b'*64}}
        args=SimpleNamespace(dataset=Path('/data'),ssh_host='configured-alias',ssh_config=Path('/config'),
                             project='expected-project',batch_size=2)
        argv=child_arguments(Path('/campaign'),manifest,args)
        self.assertEqual(argv[argv.index('--token-budget')+1],'6000000')
        self.assertEqual(argv[argv.index('--sandbox-image')+1],'sha256:'+'a'*64)
        self.assertIn('--execute-live',argv)
        self.assertNotIn('grant-budget',argv)

    def test_status_contains_counts_not_raw_messages_or_attempt_payloads(self):
        result=compact({'complete':False,'planned_solutions':288,'attempts':[{'private':'payload'}],
                        'modes':{'plan-execute':{'planned':144,'graded':1,'passed':1,'raw':'payload'}}})
        self.assertNotIn('attempts',result)
        self.assertNotIn('raw',result['modes']['plan-execute'])


if __name__=='__main__':unittest.main()
