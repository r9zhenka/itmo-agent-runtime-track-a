"""Small synthetic closed-partial seal tests; no live raw files are copied."""
import copy
from contextlib import ExitStack
import fcntl
from pathlib import Path
import unittest
from unittest.mock import patch

import seal_recovery_stop4 as sealer
import export_completed as completed
from test_export_completed import CompleteExportTests
from audit_experiment import AuditError, digest


class StopFourSealTests(unittest.TestCase):
    def setUp(self):
        self.base=CompleteExportTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.campaign,self.audit,self.union=self.base.fixture()
        self.destination=self.base.evidence/'recovery-stop4'
        self.blobs=sealer.metadata(self.campaign)
        for name,value in [('PIN',completed.PINS['recovery']),('PREFIX_SHA',digest(self.blobs['events.jsonl'])),
                           ('PREFIX_BYTES',len(self.blobs['events.jsonl'])),('PREFIX_EVENTS',1),('DESTINATION',self.destination)]:
            context=patch.object(sealer,name,value);context.start();self.addCleanup(context.stop)
        self.audit.update(complete=False,started=4,finished=4,graded=4,never_started=[{}]*58)
        self.audit['snapshot'].update(bytes=len(self.blobs['events.jsonl']),events=1,
            complete_prefix_sha256=digest(self.blobs['events.jsonl']))
        self.audit['budget'].update(charged_tokens=520000,held_tokens=520000,known_tokens=0,unknown_calls=4,
            model_calls_started=4,token_budget=4484650,granted_tokens=0,budget_grants=0)
        self.union.update(full_complete=False,native_complete=False,started=176,never_started=58,native_audit=copy.deepcopy(self.audit))
        self.union['combined_budget'].update(charged_tokens=5035350,held_tokens=780000,unknown_calls=6)

    def perform(self):
        with patch.object(sealer,'fresh',return_value=(self.audit,self.union)):
            return sealer.seal(self.campaign,source_root=self.base.source,old_source_root=self.base.old,destination=self.destination)

    def test_exact_closed_partial_is_not_full_completion(self):
        sealer.validate_stop(self.blobs,self.audit,self.union)
        for field,value in [('complete',True),('graded',3),('never_started',[{}]*57),('unsettled_tickets',['pending'])]:
            changed=copy.deepcopy(self.audit);changed[field]=value
            with self.assertRaises(AuditError):sealer.validate_stop(self.blobs,changed,self.union)
        changed=copy.deepcopy(self.audit);changed['budget']['held_tokens']=0
        with self.assertRaises(AuditError):sealer.validate_stop(self.blobs,changed,self.union)
        wrong=dict(self.blobs);wrong['events.jsonl']+=b'{}\n'
        with self.assertRaises(AuditError):sealer.validate_stop(wrong,self.audit,self.union)

    def test_copy_and_portable_verify_preserve_raw_and_false_completion(self):
        before=sealer.snapshot(self.campaign);result=self.perform()
        self.assertTrue(result['seal_complete']);self.assertFalse(result['complete'])
        self.assertEqual(result['never_started'],58)
        self.assertTrue(sealer.content_equal(sealer.snapshot(self.destination/'raw'),before))
        self.assertEqual(sealer.snapshot(self.campaign),before)
        self.campaign.rename(self.campaign.with_name('moved-live-source'))
        verified=sealer.verify(self.destination)
        self.assertTrue(verified['verified']);self.assertFalse(verified['complete'])
        self.assertEqual(verified['closed_started'],4);self.assertEqual(verified['paid_calls'],0)

    def test_active_writer_blocks_before_audit_or_copy(self):
        with (self.campaign/'.writer.lock').open('rb') as stream:
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(sealer,'fresh') as reader,self.assertRaises(BlockingIOError):
                sealer.seal(self.campaign,source_root=self.base.source,old_source_root=self.base.old,destination=self.destination)
            reader.assert_not_called()
        self.assertFalse(self.destination.exists())

    def test_existing_destination_is_never_overwritten(self):
        self.destination.mkdir();path=self.destination/'keep';path.write_bytes(b'previous archive')
        with self.assertRaises(AuditError):self.perform()
        self.assertEqual(path.read_bytes(),b'previous archive')

    def test_failed_copy_keeps_marker_without_success_receipt(self):
        actual=sealer.snapshot
        def fail(path,**kwargs):
            if kwargs.get('destination') is not None:raise OSError('synthetic interrupted copy')
            return actual(path,**kwargs)
        with patch.object(sealer,'snapshot',side_effect=fail),self.assertRaises(OSError):self.perform()
        self.assertTrue((self.destination/'_INCOMPLETE').exists());self.assertFalse((self.destination/'export.json').exists())

    def test_raw_tamper_or_missing_auxiliary_fails_verification(self):
        self.perform();path=self.destination/'raw/report.md';original=path.read_bytes();path.write_bytes(b'changed')
        with self.assertRaises(AuditError):sealer.verify(self.destination)
        path.write_bytes(original);(self.destination/'audit.json').unlink()
        with self.assertRaises(AuditError):sealer.verify(self.destination)


if __name__=='__main__':unittest.main()
