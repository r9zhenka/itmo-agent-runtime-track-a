"""Synthetic export/portable-verify only; no live campaigns or services are read."""
import base64
import copy
from contextlib import ExitStack
import fcntl
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import export_completed as exporter
from audit_experiment import AuditError, digest


class CompleteExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.source=self.root/'source';self.source.mkdir()
        self.old=self.root/'old';self.old.mkdir()
        self.evidence=self.root/'published';self.evidence.mkdir()
        self.scope=patch.object(exporter,'EXPORT_ROOT',self.evidence);self.scope.start();self.addCleanup(self.scope.stop)

    def fixture(self,kind='recovery'):
        pin=copy.deepcopy(exporter.PINS[kind]);campaign=self.source/'results'/kind;campaign.mkdir(parents=True)
        manifest={'phase':pin['phase'],'manifest_fingerprint':pin['manifest_fingerprint'],
                  'settings':{'benchmark':pin['benchmark'],'source_fingerprint':pin['source_fingerprint'],
                              'source_sha256':{f'fixture/{n}.py':'a'*64 for n in range(pin['source_files'])}}}
        raw_manifest=exporter.encoded(manifest);pin['manifest_sha256']=digest(raw_manifest)
        self.pins=patch.dict(exporter.PINS,{kind:pin});self.pins.start();self.addCleanup(self.pins.stop)
        files={'.writer.lock':b'','manifest.json':raw_manifest,'events.jsonl':b'{}\n','summary.json':b'{}',
               'attempts.jsonl':b'{}\n','report.md':b'Public synthetic report\n',
               'transcripts/h/001-request.json':b'{"messages":[]}',
               'candidates/data.json':exporter.encoded({'format':'workspace-v1','files':{'candidate.py':base64.b64encode(b"raise RuntimeError('NEVER_EXECUTE')").decode()}}),
               'runs/h/events.json':b'[]','.watchers/guard.jsonl':b'{}\n',
               'scratch-cleanup/a.json':b'{}','workspaces/unexpected-persisted-data.txt':b'public raw bytes'}
        for name,raw in files.items():
            path=campaign/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        (campaign/'empty').mkdir()
        if kind=='humaneval':
            context=self.source/'docs/evidence/planning-full';context.mkdir(parents=True)
            for name in exporter.HE_CONTEXT:(context/name).write_bytes(b'{"synthetic_context":true}')
        audit={'phase':pin['phase'],'benchmark':pin['benchmark'],'manifest_fingerprint':pin['manifest_fingerprint'],
            'valid_journal_prefix':True,'complete':True,'planned_solutions':pin['native_slots'],
            'started':pin['native_slots'],'finished':pin['native_slots'],'graded':pin['native_slots'],
            'never_started':[],'unfinished_handles':[],'unsettled_tickets':[],
            'source':{'manifest_files':pin['source_files'],'checked':True,'inventory_checked':True},
            'manifest_file_sha256':digest(raw_manifest),'snapshot':{'sha256':digest(files['events.jsonl']),'incomplete_tail_bytes':0},
            'summary':{'present':True,'aligned_with_snapshot':True,'sha256':digest(files['summary.json'])},
            'budget':{'charged_tokens':7,'held_tokens':0,'known_tokens':7}}
        union={'benchmark':pin['benchmark'],'full_complete':True,'native_complete':True,
               'started':pin['full_slots'],'full_planned_solutions':pin['full_slots'],'never_started':0,
               'native_audit':copy.deepcopy(audit),'combined_budget':{'charged_tokens':4515357,'held_tokens':260000}}
        return campaign,audit,union

    def perform(self,kind,campaign,audit,union,destination):
        with patch.object(exporter,'audits',return_value=(audit,union)):
            return exporter.export_campaign(kind,campaign,source_root=self.source,
                old_source_root=self.old if kind=='recovery' else None,destination=destination)

    def test_audit_dispatch_requires_complete_and_keeps_source106_and109_separate(self):
        with patch.object(exporter,'recovery_audit',return_value={'native':'recovery'}) as native, \
                patch.object(exporter,'recovery_union',return_value={'full':'baf'}) as union:
            self.assertEqual(exporter.audits('recovery',self.source,self.source,self.old),({'native':'recovery'},{'full':'baf'}))
            native.assert_called_once_with(self.source,source_root=self.source,require_complete=True)
            union.assert_called_once_with(self.source,source_root=self.source,old_source_root=self.old,require_complete=True)
        with patch.object(exporter,'full_audit',return_value={'native':'he'}) as native, \
                patch.object(exporter,'full_union',return_value={'full':'he'}) as union:
            exporter.audits('humaneval',self.source,self.old,None)
            native.assert_called_once_with(self.source,source_root=self.old,require_complete=True)
            union.assert_called_once_with(self.source,source_root=self.old,require_complete=True)

    def test_missing_recovery_old_source_is_rejected_before_readers(self):
        with patch.object(exporter,'recovery_audit') as native,self.assertRaises(AuditError):
            exporter.audits('recovery',self.source,self.source,None)
        native.assert_not_called()

    def test_copy_preserves_every_raw_file_and_is_portable_without_live_paths(self):
        campaign,audit,union=self.fixture();before=exporter.snapshot(campaign)
        destination=self.evidence/'RECOVERY'
        self.perform('recovery',campaign,audit,union,destination)
        self.assertFalse((destination/'_INCOMPLETE').exists())
        self.assertTrue(exporter.content_equal(exporter.snapshot(destination/'raw'),before))
        self.assertEqual(exporter.snapshot(campaign),before)
        self.assertFalse((destination/'raw/.writer.lock').exists())
        self.assertTrue((destination/'raw/workspaces/unexpected-persisted-data.txt').exists())
        # Original live/source trees can disappear; byte verification needs only
        # the copied data/receipts, never original results/.runtime paths.
        campaign.rename(campaign.with_name('moved-away'))
        report=exporter.verify_archive(destination)
        self.assertTrue(report['verified']);self.assertFalse(report['candidate_execution'])
        self.assertEqual(report['paid_calls'],0)

    def test_humaneval_preserves_all_three_external_epoch_receipts(self):
        campaign,audit,union=self.fixture('humaneval');destination=self.evidence/'HE'
        self.perform('humaneval',campaign,audit,union,destination)
        self.assertEqual(set(path.name for path in (destination/'context').iterdir()),set(exporter.HE_CONTEXT))
        self.assertTrue(exporter.verify_archive(destination)['verified'])
        (destination/'context'/exporter.HE_CONTEXT[0]).write_bytes(b'changed')
        with self.assertRaises(AuditError):exporter.verify_archive(destination)

    def test_incomplete_or_unsettled_gate_never_creates_destination(self):
        campaign,audit,union=self.fixture()
        for key,value in [('complete',False),('finished',61),('unsettled_tickets',['pending'])]:
            changed=copy.deepcopy(audit);changed[key]=value;destination=self.evidence/('FAIL-'+key)
            with self.assertRaises(AuditError):self.perform('recovery',campaign,changed,union,destination)
            self.assertFalse(destination.exists())
        union['full_complete']=False
        with self.assertRaises(AuditError):self.perform('recovery',campaign,audit,union,self.evidence/'INCOMPLETE-UNION')

    def test_existing_output_and_overlapping_source_are_refused(self):
        campaign,audit,union=self.fixture();destination=self.evidence/'existing';destination.mkdir()
        (destination/'keep').write_bytes(b'old')
        with self.assertRaises(AuditError):self.perform('recovery',campaign,audit,union,destination)
        self.assertEqual((destination/'keep').read_bytes(),b'old')
        with self.assertRaises(AuditError):self.perform('recovery',campaign,audit,union,campaign/'nested-output')

    def test_active_writer_prevents_any_audit_or_copy(self):
        campaign,audit,union=self.fixture();destination=self.evidence/'LOCKED'
        with (campaign/'.writer.lock').open('rb') as stream:
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(exporter,'audits') as reader,self.assertRaises(BlockingIOError):
                exporter.export_campaign('recovery',campaign,source_root=self.source,old_source_root=self.old,destination=destination)
            reader.assert_not_called()
        self.assertFalse(destination.exists())

    def test_copy_failure_retains_marker_and_no_complete_receipt(self):
        campaign,audit,union=self.fixture();destination=self.evidence/'PARTIAL'
        actual=exporter.snapshot
        def fail(path,**kwargs):
            if kwargs.get('destination') is not None:raise OSError('synthetic copy interruption')
            return actual(path,**kwargs)
        with patch.object(exporter,'snapshot',side_effect=fail),self.assertRaises(OSError):
            self.perform('recovery',campaign,audit,union,destination)
        self.assertTrue((destination/'_INCOMPLETE').exists())
        self.assertFalse((destination/'export.json').exists())

    def test_live_source_mutation_is_not_published_as_complete(self):
        campaign,audit,union=self.fixture();destination=self.evidence/'MUTATED';actual=exporter.snapshot;copied=False
        def mutate(path,**kwargs):
            nonlocal copied
            value=actual(path,**kwargs)
            if kwargs.get('destination') is not None and not copied:
                copied=True;(campaign/'report.md').write_bytes(b'concurrent change')
            return value
        with patch.object(exporter,'snapshot',side_effect=mutate),self.assertRaises(AuditError):
            self.perform('recovery',campaign,audit,union,destination)
        self.assertTrue((destination/'_INCOMPLETE').exists());self.assertFalse((destination/'export.json').exists())

    def test_archive_tamper_extra_files_and_markers_fail_verification(self):
        campaign,audit,union=self.fixture();destination=self.evidence/'TAMPER'
        self.perform('recovery',campaign,audit,union,destination)
        path=destination/'raw/report.md';original=path.read_bytes();path.write_bytes(b'changed')
        with self.assertRaises(AuditError):exporter.verify_archive(destination)
        path.write_bytes(original);(destination/'EXTRA').write_bytes(b'public')
        with self.assertRaises(AuditError):exporter.verify_archive(destination)
        (destination/'EXTRA').unlink();(destination/'_INCOMPLETE').write_bytes(b'not finished')
        with self.assertRaises(AuditError):exporter.verify_archive(destination)

    def test_secret_in_encoded_candidate_or_json_string_is_rejected_without_value(self):
        for raw in [exporter.encoded({'message':'api_key = "SYNTHETIC_PUBLIC_PLACEHOLDER_123456"'}),
                    exporter.encoded({'format':'workspace-v1','files':{'x':base64.b64encode(b'api_key = "SYNTHETIC_PUBLIC_PLACEHOLDER_123456"').decode()}})]:
            with self.assertRaises(AuditError) as error:exporter.scan_content(raw)
            self.assertNotIn('SYNTHETIC_PUBLIC_PLACEHOLDER_123456',str(error.exception))

    def test_link_or_fifo_in_raw_tree_fails_before_any_output(self):
        import os
        campaign,audit,union=self.fixture()
        for kind in ('symlink','fifo'):
            path=campaign/'unsafe'
            if kind=='symlink':path.symlink_to(campaign/'report.md')
            else:os.mkfifo(path)
            with self.assertRaises(AuditError):self.perform('recovery',campaign,audit,union,self.evidence/kind)
            self.assertFalse((self.evidence/kind).exists());path.unlink()


if __name__=='__main__':unittest.main()
