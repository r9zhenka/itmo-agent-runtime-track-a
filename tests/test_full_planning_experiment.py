"""Offline full-extension CLI regressions: no Docker, SSH or paid model calls."""
from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from external_benchmarks.campaign import CampaignError, UnsafeResume, fingerprint
from external_benchmarks.full_planning_campaign import FullPlanningCampaign
from external_benchmarks.planning_campaign import PlanningCampaign
from external_benchmarks.humaneval_data import pilot_task_ids
from scripts import full_planning_experiment as full
from scripts import planning_experiment as pilot
from tests import test_planning_experiment as pilot_tests

FakeGuard=pilot_tests.FakeGuard


class FullPlanningExperimentTests(unittest.TestCase):
    def setUp(self):
        pilot_tests.PlanningExperimentTests.setUp(self)
        self.hashes['baf/cases.py']='e'*64

    proxy=pilot_tests.PlanningExperimentTests.proxy
    generate=pilot_tests.PlanningExperimentTests.generate
    grade=pilot_tests.PlanningExperimentTests.grade

    def args(self,benchmark='baf',batch=1):
        return SimpleNamespace(benchmark=benchmark,campaign=self.root/benchmark,
            reuse_campaign=Path('docs/evidence/planning-v2')/benchmark,
            token_budget=full.INITIAL_TOTAL_CAPS[benchmark],seed=42,model=full.MODEL,
            dataset=Path('/unused-pinned-data'),max_new_solutions=batch)

    def tasks(self,benchmark='baf'):
        if benchmark=='baf':return full.task_data(benchmark,None)
        loaded={f'HumanEval/{i}':dict(task_id=f'HumanEval/{i}',prompt=f'def f{i}(x):\n    """Return x."""\n',
                    entry_point=f'f{i}',canonical_solution='HIDDEN_ORACLE',plus_input=[[123]]) for i in range(164)}
        with patch.object(full,'load_dataset',return_value=loaded):return full.task_data(benchmark,Path('/unused'))

    def binding(self,args,settings,full_keys):
        bases=set(pilot.BAF_TASKS) if args.benchmark=='baf' else set(pilot_task_ids(
            {f'HumanEval/{i}':None for i in range(164)},count=20,seed=42))
        keys=[key for key in full_keys if key.rsplit('@',1)[0] in bases]
        charge=2_345_848 if args.benchmark=='baf' else 610_218
        held=130000 if args.benchmark=='baf' else 0
        compatibility={'offline_fixture':True}
        ref={'archive_root':f'docs/evidence/planning-v2/{args.benchmark}',
             **{name:'d'*64 for name in ('manifest_fingerprint','manifest_sha256','journal_sha256',
                  'summary_sha256','export_sha256','audit_sha256')},
             'task_ids':keys,'charged_tokens':charge,'known_tokens':charge-held,'held_tokens':held,
             'unknown_calls':1 if held else 0,'model_calls':1,'compatibility':compatibility,
             'compatibility_sha256':fingerprint(compatibility)}
        return dict(reuse_task_ids=keys,reused_charge_tokens=charge,reuse_refs=[ref])

    def manifest(self,args,tasks,images=None):
        observed={'model':full.MODEL,'mode':'live','health':'ok','image_id':'sha256:'+'e'*64,
                  'server_extra_sha256':'f'*64,'applied_parameters':{'temperature':0,'max_tokens':4096}}
        with patch.object(full,'reuse_binding',side_effect=self.binding):
            return full.public_manifest(args,tasks,observed,*(images or (pilot.SANDBOX_IMAGE,pilot.GRADER_IMAGE)))

    def run_fixture(self,args,tasks,manifest,generator=None,proxy=None,campaign_type=None):
        with patch('external_benchmarks.planning_reuse.verify_reuse') as verify, \
                patch.object(pilot,'generate_task',side_effect=generator or self.generate), \
                patch.object(pilot,'grade_task',side_effect=self.grade),redirect_stdout(io.StringIO()):
            if campaign_type is None:result=full.run(args,tasks,proxy or self.proxy,manifest)
            else:
                with patch.object(full,'FullPlanningCampaign',campaign_type):
                    result=full.run(args,tasks,proxy or self.proxy,manifest)
            verify.assert_called_once_with(manifest)
            return result

    def test_full_membership_public_inputs_remaining_order_and_budget_carry(self):
        for benchmark,fullkeys,nativekeys,cap in (('baf',117,81,6_654_152),('humaneval',164,144,5_389_782)):
            with self.subTest(benchmark=benchmark):
                args=self.args(benchmark);tasks=self.tasks(benchmark);manifest=self.manifest(args,tasks)
                settings=manifest['settings'];self.assertEqual(manifest['phase'],'planning-full-ab-v1')
                self.assertEqual(len(settings['full_task_ids']),fullkeys)
                self.assertEqual(len(manifest['task_ids']),nativekeys)
                self.assertEqual(manifest['token_budget'],cap)
                self.assertEqual(set(manifest['task_ids'])|set(settings['reuse_task_ids']),set(settings['full_task_ids']))
                self.assertFalse(set(manifest['task_ids'])&set(settings['reuse_task_ids']))
                bases=full.shuffled_tasks(benchmark,tasks)
                self.assertEqual(settings['base_task_order'],[base for base in bases if base+'@1' not in settings['reuse_task_ids']])
                schedule=pilot.schedule(manifest);self.assertEqual(len(schedule),nativekeys*2)
                for index in range(nativekeys):
                    pair=schedule[index*2:index*2+2]
                    self.assertEqual([mode for mode,key in pair],full.MODES if index%2==0 else list(reversed(full.MODES)))
                self.assertEqual(settings['generation'],{'temperature':0,'max_tokens':4096})
                self.assertEqual((settings['agent_max_steps'],settings['agent_run_timeout_s'],settings['parallel']),(16,600,1))
                if benchmark=='humaneval':
                    self.assertNotIn('HIDDEN_ORACLE',json.dumps(tasks))
                    self.assertTrue(all(set(task)=={'task_id','prompt','entry_point'} for task in tasks.values()))

    def test_bad_full_membership_and_fake_cap_model_seed_drift_rejected(self):
        args=self.args();tasks=self.tasks();bad_tasks=dict(tasks);bad_tasks.pop(next(iter(tasks)))
        with self.assertRaises(ValueError):self.manifest(args,bad_tasks)
        for field,value in (('token_budget',9_000_001),('token_budget',6_654_152),('model','wrong'),('seed',43)):
            changed=SimpleNamespace(**vars(args));setattr(changed,field,value)
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):self.manifest(changed,tasks)

    def test_live_flag_and_initial_cap_drift_fail_before_any_probe(self):
        common=['--benchmark','baf','--campaign',str(self.root/'never'),'--reuse-campaign','/unused']
        for argv in (['run',*common],['run',*common,'--execute-live','--token-budget','9000001'],
                     ['plan',*common,'--token-budget','6654152']):
            with self.subTest(argv=argv),patch.object(pilot,'model_proxy',side_effect=AssertionError('probe')), \
                    patch.object(full,'task_data',side_effect=AssertionError('dataset')):
                with self.assertRaises(SystemExit) as error:full.main(argv)
                self.assertEqual(error.exception.code,2)
        self.assertFalse((self.root/'never').exists())

    def test_plan_has_no_paid_intent_and_no_old_results_imported(self):
        args=self.args();tasks=self.tasks();proxy=Mock(side_effect=AssertionError('model called'))
        observed={'model':full.MODEL,'mode':'live','health':'ok','image_id':'sha256:'+'e'*64}
        with patch.object(full,'task_data',return_value=tasks),patch.object(full,'reuse_binding',side_effect=self.binding), \
                patch.object(pilot,'model_proxy',return_value=(proxy,observed)), \
                patch.object(pilot,'image_id',side_effect=[pilot.SANDBOX_IMAGE,pilot.GRADER_IMAGE]),redirect_stdout(io.StringIO()):
            full.main(['plan','--benchmark','baf','--campaign',str(args.campaign),'--reuse-campaign',str(args.reuse_campaign)])
        proxy.assert_not_called();self.assertEqual(FakeGuard.entered,[])
        self.assertEqual((args.campaign/'events.jsonl').read_bytes(),b'')
        manifest=full.load_manifest(args.campaign)
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            self.assertEqual(campaign.attempts,{})
            self.assertEqual(campaign.budget()['charged_tokens'],0)
            self.assertEqual(campaign.summary()['reused_charge_tokens'],2_345_848)

    def test_full_plan_and_audit_never_overwrite_old_pilot_manifest(self):
        args=self.args();tasks=self.tasks();observed={'model':pilot.MODEL}
        old=pilot.public_manifest(SimpleNamespace(**{**vars(args),'token_budget':3_000_000}),pilot.task_data('baf',None),observed,pilot.SANDBOX_IMAGE,pilot.GRADER_IMAGE)
        with PlanningCampaign(args.campaign,old):pass
        before={name:(args.campaign/name).read_bytes() for name in ('manifest.json','events.jsonl')}
        with self.assertRaises(CampaignError):
            with FullPlanningCampaign(args.campaign,self.manifest(args,tasks)):pass
        with patch.object(pilot,'model_proxy',side_effect=AssertionError('probe')):
            with self.assertRaises(CampaignError):full.main(['audit','--campaign',str(args.campaign)])
        self.assertEqual(before,{name:(args.campaign/name).read_bytes() for name in before})

    def test_generic_runner_injection_preserves_finish_before_grade_and_native_denominator(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks);opened=[]
        class Tracked(FullPlanningCampaign):
            def __init__(self,*values,**kwargs):opened.append(True);super().__init__(*values,**kwargs)
        summary=self.run_fixture(args,tasks,manifest,campaign_type=Tracked)
        self.assertEqual(opened,[True]);self.assertEqual(len(self.generated),1)
        self.assertEqual(summary['planned_solutions'],162)
        self.assertEqual(summary['full_planned_solutions'],234)
        self.assertEqual(summary['reused_solutions'],72)
        self.assertEqual(summary['budget']['known_tokens'],7)
        self.assertEqual(summary['combined_charged_tokens'],2_345_855)
        self.assertNotIn(summary['attempts'][0]['key'],manifest['settings']['reuse_task_ids'])
        self.assertEqual(len(self.graded),1)

    def test_failed_reuse_verification_stops_before_guard_or_new_admission(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        with FullPlanningCampaign(args.campaign,manifest):pass
        with patch('external_benchmarks.planning_reuse.verify_reuse',side_effect=CampaignError('sealed evidence changed')), \
                patch.object(pilot,'generate_task',side_effect=AssertionError('generation')):
            with self.assertRaises(CampaignError):full.run(args,tasks,self.proxy,manifest)
        self.assertEqual(FakeGuard.entered,[]);self.assertEqual((args.campaign/'events.jsonl').read_bytes(),b'')

    def test_settled_unknown_retains_hold_but_orphan_blocks_new_generation(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            handle=campaign.begin(*pilot.schedule(manifest)[0]);ticket=campaign.begin_call(handle,130000)
            campaign.finish_call(ticket,None)
            campaign.finish(handle,{'generation_success':False,'cleanup_ok':True,'outcome':'error','error_kind':'model'},None)
            campaign.record_grade(handle,{'passed':False})
        summary=self.run_fixture(args,tasks,manifest)
        self.assertEqual(summary['budget']['held_tokens'],130000)
        self.assertEqual(summary['budget']['charged_tokens'],130007)
        self.assertEqual(summary['combined_charged_tokens'],2_345_848+130007)
        self.assertEqual(summary['never_started'],160)
        args.campaign=self.root/'orphan';manifest=self.manifest(args,tasks)
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            handle=campaign.begin(*pilot.schedule(manifest)[0]);campaign.begin_call(handle,130000)
        generated=len(self.generated);guards=len(FakeGuard.entered)
        with self.assertRaises(UnsafeResume):self.run_fixture(args,tasks,manifest)
        self.assertEqual(len(self.generated),generated);self.assertEqual(len(FakeGuard.entered),guards)

    def test_generic_runner_headroom_uses_granted_effective_native_cap(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks);initial=manifest['token_budget']
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            handle=campaign.begin(*pilot.schedule(manifest)[0]);ticket=campaign.begin_call(handle,130000)
            campaign.finish_call(ticket,{'complete':True,'total_tokens':initial-100})
            campaign.finish(handle,{'generation_success':False,'cleanup_ok':True,'outcome':'error'},None)
            campaign.record_grade(handle,{'passed':False})
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            campaign.grant_budget(initial+130000,'offline-approval-fixture','a'*64,approved=True)
        summary=self.run_fixture(args,tasks,manifest)
        self.assertEqual(len(self.generated),1)
        self.assertEqual(summary['budget']['token_budget'],initial+130000)
        self.assertEqual(summary['budget']['charged_tokens'],initial-100+7)

    def test_budget_stop_cli_exit_two_preserves_failed_prefix_and_all_denominators(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        with FullPlanningCampaign(args.campaign,manifest) as campaign:
            handle=campaign.begin(*pilot.schedule(manifest)[0]);ticket=campaign.begin_call(handle,130000)
            campaign.finish_call(ticket,{'complete':True,'total_tokens':manifest['token_budget']-100})
            campaign.finish(handle,{'generation_success':False,'cleanup_ok':True,'outcome':'error'},None)
            campaign.record_grade(handle,{'passed':False})
        before=(args.campaign/'events.jsonl').read_bytes()
        with patch.object(full,'task_data',return_value=tasks),patch.object(full,'public_manifest',return_value=manifest), \
                patch.object(pilot,'model_proxy',return_value=(Mock(side_effect=AssertionError('paid call')),{})), \
                patch.object(pilot,'image_id',return_value=pilot.SANDBOX_IMAGE), \
                patch('external_benchmarks.planning_reuse.verify_reuse'),redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as stopped:
                full.main(['run','--benchmark','baf','--campaign',str(args.campaign),
                           '--reuse-campaign',str(args.reuse_campaign),'--execute-live'])
        self.assertEqual(stopped.exception.code,2)
        self.assertEqual((args.campaign/'events.jsonl').read_bytes(),before)
        summary=json.loads((args.campaign/'summary.json').read_text())
        self.assertEqual(summary['stop_reason'],'budget_stop')
        self.assertEqual(summary['planned_solutions'],162)
        self.assertEqual(summary['never_started'],161)

    def test_symlink_approval_refused_without_changing_ledger(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        with FullPlanningCampaign(args.campaign,manifest):pass
        proof=self.root/'actual-proof.json';proof.write_text('{}')
        link=self.root/'symlink-proof.json';link.symlink_to(proof)
        options=SimpleNamespace(campaign=args.campaign,approved=True,new_native_cap=None,
                                new_total_cap=9000100,approval_file=link)
        with self.assertRaises(OSError):full.grant_budget(options)
        self.assertEqual((args.campaign/'events.jsonl').read_bytes(),b'')

    def test_budget_approval_file_binds_native_and_total_without_generation(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        with FullPlanningCampaign(args.campaign,manifest):pass
        approval=self.root/'public-approval.json';new_total=9_000_100;native=new_total-2_345_848
        proof=dict(approved=True,campaign_id=manifest['campaign_id'],manifest_fingerprint=manifest['manifest_fingerprint'],
                   new_cap=native,new_total_token_budget=new_total,authorization_text='OFFLINE unit fixture; not a real grant')
        approval.write_text(json.dumps(proof));options=SimpleNamespace(campaign=args.campaign,approved=False,
            new_native_cap=None,new_total_cap=new_total,approval_file=approval)
        before=(args.campaign/'events.jsonl').read_bytes()
        with self.assertRaises(CampaignError):full.grant_budget(options)
        options.approved=True;proof['new_total_token_budget']+=1;approval.write_text(json.dumps(proof))
        with self.assertRaises(CampaignError):full.grant_budget(options)
        self.assertEqual((args.campaign/'events.jsonl').read_bytes(),before)
        proof['new_total_token_budget']=new_total;approval.write_text(json.dumps(proof))
        with patch.object(pilot,'model_proxy',side_effect=AssertionError('probe')), \
                patch.object(pilot,'generate_task',side_effect=AssertionError('generation')):
            summary=full.grant_budget(options)
        self.assertEqual(summary['budget']['token_budget'],native)
        self.assertEqual(summary['combined_effective_token_budget'],new_total)
        self.assertEqual(summary['budget']['budget_grants'],1)
        event=json.loads((args.campaign/'events.jsonl').read_text().splitlines()[0])
        self.assertEqual(event['approval_sha256'],hashlib.sha256(approval.read_bytes()).hexdigest())
        self.assertEqual(full.load_manifest(args.campaign),manifest)


if __name__=='__main__':unittest.main()
