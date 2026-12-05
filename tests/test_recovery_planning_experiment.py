"""Recovery CLI/dispatch/bookkeeping regressions; no Docker, SSH or provider."""
import copy
from contextlib import redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from external_benchmarks.campaign import CampaignError
from external_benchmarks import recovery_planning_campaign as ledger
from external_benchmarks.experiment_guard import PROFILE, read_manifest
from scripts import planning_experiment as pilot
from scripts import recovery_planning_experiment as cli


class RecoveryCLIUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_run_requires_explicit_execute_and_rejects_grants_or_changed_cap_before_probe(self):
        base = ['run', '--campaign', str(cli.ROOT/'results/UNCREATED-RECOVERY-TEST'),
                '--parent-campaign', str(cli.ROOT/'docs/evidence/planning-recovery/stop100')]
        for suffix in ([], ['--execute-live', '--token-budget', '4484651']):
            with patch.object(pilot, 'model_proxy') as probe, redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error: cli.main(base+suffix)
                self.assertEqual(error.exception.code, 2); probe.assert_not_called()
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):cli.parser().parse_args(['grant-budget'])

    def test_current_metadata_is_detached_with109_source_files_and_exact_new_cid(self):
        parent = {'settings': {'generation': {'temperature':0,'max_tokens':4096}}}
        original = copy.deepcopy(parent)
        args = SimpleNamespace(benchmark='baf',seed=42,model=cli.MODEL,token_budget=cli.NATIVE_CAP)
        observed = {'container_id':cli.PROXY_CONTAINER,'model':cli.MODEL}
        hashes = {f'fixture/{n}.py':'a'*64 for n in range(109)}
        with patch.object(pilot,'source_hashes',return_value=hashes), \
                patch.object(pilot,'fixture_metadata',return_value={'B8.3':{'prompt_sha256':'b'*64}}), \
                patch.object(pilot,'sandbox_profile',return_value={'same':True}), \
                patch.object(pilot,'grader_profile',return_value={'same':True}):
            settings=cli.current_settings(parent,args,{},observed,pilot.SANDBOX_IMAGE,pilot.GRADER_IMAGE)
            self.assertEqual(len(settings['source_sha256']),109)
            self.assertEqual(settings['generation'],original['settings']['generation'])
            self.assertEqual(parent,original)
            with self.assertRaises(CampaignError):
                cli.current_settings(parent,args,{},dict(observed,container_id='wrong'),pilot.SANDBOX_IMAGE,pilot.GRADER_IMAGE)

    def test_binding_uses_sealed_export_original_pilot_and_current_compatibility(self):
        args=SimpleNamespace(parent_campaign=cli.ROOT/'docs/evidence/planning-recovery/stop100',
                             pilot_campaign=cli.ROOT/'docs/evidence/planning-v2/baf')
        parent={'settings':{'reuse_refs':[{'archive_root':'docs/evidence/planning-v2/baf','charged_tokens':2345848}]}}
        export={'seal_complete':True,'closed_started':100,'parent_ref':{'preserved':True},
                'stop_ref_base':{'kind':'stop100','phase':'planning-full-ab-v1','charged_tokens':2169502}}
        raw=json.dumps(export).encode();compat={'source_transition':'fixture only'}
        with patch.object(cli,'load_parent',return_value=parent), patch.object(cli,'read_public',return_value=raw), \
                patch.object(ledger,'recovery_compatibility',return_value=compat):
            binding=cli.sealed_binding(args,{'current':'settings'})
        self.assertEqual(binding['parent_ref'],export['parent_ref'])
        self.assertEqual(binding['reuse_refs'][0]['kind'],'pilot')
        self.assertEqual(binding['reuse_refs'][1]['export_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(binding['reuse_refs'][0]['charged_tokens']+binding['reuse_refs'][1]['charged_tokens'],4515350)
        self.assertNotIn('compatibility',parent['settings']['reuse_refs'][0])

    def test_run_verifies_bytes_and_snapshot_before_reusing_unchanged_standard_runner(self):
        args=SimpleNamespace(campaign=self.root/'new');manifest={'manifest_fingerprint':'fixture'};events=[]
        with patch.object(cli,'verify_sealed_refs',side_effect=lambda *a,**k:events.append('sealed')), \
                patch.object(pilot,'verify_snapshot',side_effect=lambda *a:events.append('source')), \
                patch.object(cli,'assert_batch_state',side_effect=lambda *a:events.append('state')), \
                patch.object(pilot,'run',side_effect=lambda *a,**k:events.append(k['campaign_type']) or {'done':True}):
            result=cli.run(args,{},object(),manifest)
        self.assertEqual(events,['sealed','source','state',ledger.RecoveryPlanningCampaign])
        self.assertEqual(result,{'done':True})
        with patch.object(cli,'verify_sealed_refs',side_effect=CampaignError('changed seal')), patch.object(pilot,'run') as run:
            with self.assertRaises(CampaignError):cli.run(args,{},object(),manifest)
            run.assert_not_called()

    def test_closed_controller_halt_is_not_automatically_resumed(self):
        (self.root/'summary.json').write_text('{}');manifest={'manifest_fingerprint':'a'*64}
        for reason in ('budget_stop','service_preflight_failed','guard_or_controller_failure'):
            raw=json.dumps({'phase':cli.PHASE,'manifest_fingerprint':'a'*64,'stop_reason':reason}).encode()
            with patch.object(cli,'read_public',return_value=raw):
                with self.assertRaisesRegex(CampaignError,'stopped for review'):cli.assert_batch_state(self.root,manifest)

    def test_exact_recovery_schedule_dispatch_does_not_reset_first_policy_parity(self):
        expected=[('plan-execute-v2','B8.3@3'),('plan-execute','B8.3@3')]
        with patch.object(ledger,'recovery_schedule',return_value=expected) as schedule:
            self.assertEqual(pilot.schedule({'phase':cli.PHASE}),expected)
            schedule.assert_called_once()
        legacy={'phase':'planning-full-ab-v1','settings':{'base_task_order':['B8.3'],'repeats':3},
                'modes':list(pilot.MODES),'task_ids':['B8.3@1','B8.3@2','B8.3@3']}
        self.assertEqual(pilot.schedule(legacy)[0],('plan-execute','B8.3@1'))
        self.assertEqual(pilot.schedule(legacy)[2],('plan-execute-v2','B8.3@2'))

    def test_guard_dispatches_recovery_without_weakening_legacy_validator(self):
        value={'phase':cli.PHASE,'settings':{'guard_profile':PROFILE}}
        (self.root/'manifest.json').write_text(json.dumps(value))
        with patch.object(ledger.RecoveryPlanningCampaign,'validate_manifest',return_value=value) as validate:
            self.assertEqual(read_manifest(self.root),value);validate.assert_called_once_with(value)

    def fake_campaign(self,phase,keys,bases):
        class Fixture:
            def summary(self):return {'scope':'fixture','budget':self.budget(),'complete':False}
            def budget(self):return {'charged_tokens':0,'token_budget':4484650,'known_tokens':0,'held_tokens':0,'unknown_calls':0}
        campaign=Fixture();campaign.root=self.root
        campaign.manifest={'phase':phase,'task_ids':keys,'modes':list(pilot.MODES),
                           'model':'fixture','manifest_fingerprint':'b'*64,
                           'settings':{'repeats':3,'base_task_order':bases,'comparison_scope':'synthetic bookkeeping only'}}
        campaign.attempts={};campaign.calls={}
        for index,mode in enumerate(pilot.MODES):
            campaign.attempts[str(index)]={'task':keys[0],'mode':mode,'calls':[],
                'candidate':{'path':'a'*64+'.json','sha256':'a'*64,'bytes':1},
                'result':{'generation_success':True,'cleanup_ok':True,'outcome':'success','duration_ms':1},
                'grade':{'passed':True}}
        return campaign

    def test_recovery_partial_base_and_repeat_denominators_use_only_declared_tail_keys(self):
        bases=['B8.3',*[f'B{n//4+1}.{n%4+1}' for n in range(10)]]
        keys=['B8.3@3',*[f'{base}@{n}' for base in bases[1:] for n in range(1,4)]]
        result=pilot.write_summary(self.fake_campaign(cli.PHASE,keys,bases))
        self.assertEqual([result['tasks']['B8.3'][m]['planned'] for m in pilot.MODES],[1,1])
        self.assertEqual([result['repeats'][str(n)][pilot.MODES[0]]['planned'] for n in (1,2,3)],[10,10,11])
        self.assertEqual(result['tasks']['B8.3'][pilot.MODES[0]]['passed'],1)
        self.assertEqual(result['tasks']['B8.3'][pilot.MODES[0]]['pass_fraction_planned_lower'],1.0)
        self.assertEqual(result['performance'][pilot.MODES[0]]['planned'],31)
        self.assertEqual(sum(row['modes'][pilot.MODES[0]]['planned'] for row in result['matrix']),31)

    def test_old_full_cohort_denominators_keep_original_behavior(self):
        bases=['B8.3','B7.1'];keys=[f'{b}@{n}' for b in bases for n in range(1,4)]
        for phase in ('planning-ab-v1','planning-full-ab-v1'):
            result=pilot.write_summary(self.fake_campaign(phase,keys,bases))
            self.assertEqual(result['tasks']['B8.3'][pilot.MODES[0]]['planned'],3)
            self.assertEqual(result['tasks']['B8.3'][pilot.MODES[0]]['pass_fraction_planned_lower'],1/3)
            self.assertEqual([result['repeats'][str(n)][pilot.MODES[0]]['planned'] for n in (1,2,3)],[2,2,2])


if __name__=='__main__':unittest.main()
