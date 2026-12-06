"""Recovery supervision tests, no child, Docker, SSH or model is started."""
from pathlib import Path
from contextlib import redirect_stdout
import io
import json
import os
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import recovery_planning_supervisor as supervisor


class RecoverySupervisorTests(unittest.TestCase):
    def test_incomplete_budget_stop_is_terminal_without_grant_or_retry(self):
        self.assertEqual(supervisor.classify_batch(2,{'complete':False,'stop_reason':'budget_stop'}),'budget_stopped')
        self.assertEqual(supervisor.classify_batch(2,{'complete':True,'stop_reason':'budget_stop'}),'recovery_complete')
        self.assertEqual(supervisor.classify_batch(1,{'complete':True,'stop_reason':None}),'controller_failed')

    def test_only_clean_requested_batch_continues(self):
        self.assertEqual(supervisor.classify_batch(0,{'complete':False,'stop_reason':'requested_batch_complete'}),'continue')
        for code,reason in ((0,None),(0,'source_drift'),(2,'cleanup_failed'),(2,'service_preflight_failed'),(1,'requested_batch_complete')):
            self.assertNotIn(supervisor.classify_batch(code,{'complete':False,'stop_reason':reason}),('continue','recovery_complete'))
        self.assertEqual(supervisor.classify_batch(0,None),'summary_missing')

    def test_child_binds_new_phase_archive_roots_fixed_native_cap_and_batch_two(self):
        args=SimpleNamespace(ssh_host='configured-alias',ssh_config=Path('/public/config'),project='configured-project',batch_size=2)
        manifest={'settings':{'parent_ref':{'archive_root':'docs/evidence/planning-recovery/stop100'},
            'reuse_refs':[{'archive_root':'docs/evidence/planning-v2/baf'}],
            'sandbox_image':'sha256:'+'a'*64,'grader_image':'sha256:'+'b'*64}}
        argv=supervisor.child_arguments(Path('/new-campaign'),manifest,args)
        self.assertIn('scripts.recovery_planning_experiment',argv)
        self.assertIn('--execute-live',argv)
        self.assertEqual(argv[argv.index('--token-budget')+1],'4484650')
        self.assertEqual(argv[argv.index('--max-new-solutions')+1],'2')
        self.assertEqual(argv[argv.index('--parent-campaign')+1],str(supervisor.ROOT/'docs/evidence/planning-recovery/stop100'))
        self.assertNotIn('grant-budget',argv)

    def test_preflight_failure_never_starts_child_and_persists_review_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);campaign=root/'campaign';campaign.mkdir();state=root/'state'
            before=Path.cwd()
            try:
                with patch.object(supervisor,'ROOT',root),patch.object(supervisor,'load_manifest',return_value={'manifest_fingerprint':'a'*64}), \
                        patch.object(supervisor.pilot,'verify_snapshot',side_effect=ValueError('changed source')), \
                        patch.object(supervisor,'verify_sealed_refs') as seal,patch.object(supervisor.subprocess,'Popen') as spawn,redirect_stdout(io.StringIO()):
                    code=supervisor.main(['--execute-live','--campaign',str(campaign),'--state-dir',str(state)])
                self.assertEqual(code,1);spawn.assert_not_called();seal.assert_not_called()
                self.assertEqual(json.loads((state/'status.json').read_text())['status'],'halted_for_review')
            finally:os.chdir(before)

    def test_inherited_running_state_is_ambiguous_and_never_automatically_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);campaign=root/'campaign';campaign.mkdir();state=root/'state';state.mkdir()
            (state/'status.json').write_text(json.dumps({'status':'running'}));before=Path.cwd()
            try:
                with patch.object(supervisor,'ROOT',root),patch.object(supervisor,'public_json',side_effect=json.loads), \
                        patch.object(supervisor,'read_public',side_effect=lambda path,*a:path.read_bytes()), \
                        patch.object(supervisor,'load_manifest') as load,patch.object(supervisor.subprocess,'Popen') as spawn,redirect_stdout(io.StringIO()):
                    code=supervisor.main(['--execute-live','--campaign',str(campaign),'--state-dir',str(state)])
                self.assertEqual(code,1);load.assert_not_called();spawn.assert_not_called()
                self.assertEqual(json.loads((state/'status.json').read_text())['status'],'halted_for_review')
            finally:os.chdir(before)


if __name__=='__main__':unittest.main()
