"""Synthetic-only tests. No original campaign is copied or executed."""
import base64
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import seal_stop100 as sealer
from audit_experiment import AuditError, digest, encode, planned_order


class SealerTests(unittest.TestCase):
    def fixture(self):
        keys=[f'B{n//4+1}.{n%4+1}@{r}' for n in range(27) for r in (1,2,3)]
        manifest={'manifest_fingerprint':sealer.PARENT_FP,'task_ids':keys,
                  'settings':{'repeats':3,'source_sha256':{f'source{n}':'a'*64 for n in range(106)}}}
        schedule=planned_order(manifest)
        events=[{'type':'solution_started','mode':mode,'task':key} for mode,key in schedule[:100]]
        raw=b''.join(encode(event)+b'\n' for event in events)
        audit={'valid_journal_prefix':True,'benchmark':'baf','manifest_fingerprint':sealer.PARENT_FP,
               'started':100,'finished':100,'graded':100,'planned_solutions':162,'never_started':[{'mode':mode,'task':key} for mode,key in schedule[100:]],
               'complete':False,'unfinished_handles':[],'unsettled_tickets':[],
               'snapshot':{'bytes':len(raw),'events':len(events),'sha256':digest(raw),
                           'complete_prefix_sha256':digest(raw),'incomplete_tail_bytes':0},
               'budget':{'charged_tokens':2169502,'known_tokens':2039502,'held_tokens':130000,
                         'unknown_calls':1,'budget_grants':0},
               'source':{'manifest_files':106,'checked':True,'inventory_checked':True}}
        union={'native_audit':audit,'full_complete':False,'native_solutions':100,'started':172,
               'full_planned_solutions':234,'reused_solutions':72,'never_started':62}
        return manifest,raw,audit,union

    def validate(self,manifest,raw,audit,union):
        with patch.object(sealer,'PREFIX_SHA',digest(raw)),patch.object(sealer,'PREFIX_BYTES',len(raw)), \
             patch.object(sealer,'PREFIX_EVENTS',len(raw.splitlines())):
            return sealer.validate_prefix(union,manifest,encode(audit),raw)

    def test_closed_partial_is_not_full_completion_and_tail_keeps_partial_repeat(self):
        m,raw,a,u=self.fixture()
        _,schedule,keys=self.validate(m,raw,a,u)
        self.assertEqual(len(keys),50)
        self.assertEqual(len(schedule[100:]),62)
        self.assertEqual(schedule[100]['key'].rsplit('@',1)[1],'3')
        self.assertFalse(a['complete'])
        self.assertEqual(a['budget']['held_tokens'],130000)

    def test_wrong_counts_or_unsettled_or_complete_are_rejected(self):
        for key,value in [('started',99),('unsettled_tickets',['unknown']),('complete',True)]:
            m,raw,a,u=self.fixture();a[key]=value
            with self.assertRaises(AuditError):self.validate(m,raw,a,u)

    def test_dropped_unknown_reserve_or_source_drift_are_rejected(self):
        m,raw,a,u=self.fixture();a['budget']['held_tokens']=0
        with self.assertRaises(AuditError):self.validate(m,raw,a,u)
        m,raw,a,u=self.fixture();a['source']['manifest_files']=109
        with self.assertRaises(AuditError):self.validate(m,raw,a,u)

    def test_cherry_picked_same_size_prefix_rejected(self):
        m,raw,a,u=self.fixture()
        altered=[json.loads(line) for line in raw.splitlines()]
        altered[0],altered[1]=altered[1],altered[0]
        changed=b''.join(encode(event)+b'\n' for event in altered)
        a['snapshot'].update(sha256=digest(changed),complete_prefix_sha256=digest(changed))
        with self.assertRaises(AuditError):self.validate(m,changed,a,u)

    def test_safe_copy_preserves_all_raw_hidden_and_cleanup_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'source';root.mkdir()
            names=['.writer.lock','events.jsonl','manifest.json','summary.json','attempts.jsonl','report.md',
                   '.watchers/a.json','runs/a/events.json','transcripts/a/001-request.json',
                   'candidates/a.json','scratch-cleanup/a.json']
            for name in names:
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'{}')
            before=sealer.snapshot(root)
            copy=sealer.snapshot(root,destination=Path(tmp)/'copy')
            self.assertEqual(before,copy)
            self.assertTrue(sealer.content_equal(before,sealer.snapshot(Path(tmp)/'copy')))
            self.assertEqual(before['excluded'],['.writer.lock'])
            self.assertEqual(sealer.snapshot(root),before)

    def test_links_hardlinks_and_fifo_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);outside=root/'outside';outside.write_bytes(b'public')
            for kind in ('symlink','hardlink','fifo'):
                folder=root/kind;folder.mkdir();path=folder/'entry'
                if kind=='symlink':path.symlink_to(outside)
                elif kind=='hardlink':os.link(outside,path)
                else:os.mkfifo(path)
                with self.assertRaises(AuditError):sealer.snapshot(folder)
                path.unlink()

    def test_scanner_jsonl_duplicates_and_encoded_credential_no_value_leak(self):
        sealer.scan_content(b'{"tool":"workspace-v1"}\n{"tool":"next"}\n')
        sealer.scan_content(encode({'arguments':'{"path":"a","path":"b"}'}))
        token='abcdefghijklmnopqrstuv'
        assignment=json.dumps('api_key = "'+token+'"')
        for duplicate in ['{"code":'+assignment+',"code":"benign"}',
                          '{"code":"benign","code":'+assignment+'}']:
            raw=encode({'arguments':duplicate})
            with self.assertRaises(AuditError) as error:sealer.scan_content(raw)
            self.assertNotIn(token,str(error.exception))
        bundle=encode({'files':{'a':base64.b64encode(('api_key = "'+token+'"').encode()).decode()},'format':'workspace-v1'})
        with self.assertRaises(AuditError) as error:sealer.scan_content(bundle)
        self.assertNotIn(token,str(error.exception))

    def test_copy_failure_leaves_marker_before_any_raw_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'source';root.mkdir();(root/'raw.json').write_bytes(b'{}')
            target=Path(tmp)/'partial'
            real_write=sealer.write_bytes
            def interrupted(path,raw):
                if Path(path).name!='_INCOMPLETE':raise OSError('synthetic copy failure')
                real_write(path,raw)
            with patch.object(sealer,'write_bytes',side_effect=interrupted):
                with self.assertRaises(OSError):sealer.snapshot(root,destination=target,incomplete_marker=True)
            self.assertTrue((target/'_INCOMPLETE').is_file())
            self.assertFalse((target/'export.json').exists())
            self.assertFalse((target/'raw.json').exists())

    def test_active_writer_lock_prevents_shared_sealing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/'.writer.lock';path.write_bytes(b'')
            with path.open('rb') as stream,ExitStack() as stack:
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):sealer.lock_campaign(stack,root)


if __name__=='__main__':unittest.main()
