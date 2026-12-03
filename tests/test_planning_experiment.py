"""Preregistered controller tests with no Docker, SSH, model or candidate execution."""
from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from external_benchmarks.campaign import CampaignError
from external_benchmarks.planning_campaign import PlanningCampaign
from runtime.common import Fault
from scripts import planning_experiment as runner


class FakeGuard:
    entered=[]
    exited=[]
    wrapped_calls=[]
    exit_failure=False
    engine=object()

    def __init__(self,root,manifest,*,allowed_images):
        self.root=Path(root);self.manifest=manifest;self.allowed=allowed_images;self.active=False

    def __enter__(self):
        self.active=True;self.entered.append(self);return self

    def wrap_model(self,proxy):
        def invoke(op,**args):
            if not self.active:raise AssertionError('model reached proxy without live guard')
            self.wrapped_calls.append(self.manifest['manifest_fingerprint'])
            return proxy(op,**args)
        return invoke

    def __exit__(self,*args):
        self.exited.append(self)
        if self.exit_failure:raise Fault('sandbox','fixture cleanup uncertain',503)
        self.active=False


class PlanningExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        FakeGuard.entered=[];FakeGuard.exited=[];FakeGuard.wrapped_calls=[];FakeGuard.exit_failure=False
        self.hashes={'scripts/planning_experiment.py':'b'*64,'runtime/harness.py':'c'*64}
        self.patches=ExitStack();self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.object(runner,'source_hashes',return_value=self.hashes))
        self.patches.enter_context(patch('external_benchmarks.experiment_guard.ExperimentGuard',FakeGuard))
        self.generated=[];self.graded=[];self.workspaces=[]

    def args(self,benchmark='baf',budget=None,batch=1):
        return SimpleNamespace(benchmark=benchmark,campaign=self.root/benchmark,seed=42,model=runner.MODEL,
                               token_budget=budget if budget is not None else runner.CAPS[benchmark],
                               dataset=Path('/unused-pinned-data'),max_new_solutions=batch)

    def tasks(self,benchmark='baf'):
        if benchmark=='baf':return runner.task_data('baf',None)
        all_tasks={f'HumanEval/{i}':{'task_id':f'HumanEval/{i}','prompt':f'def f_{i}(x):\n    """Return x."""\n',
                                    'entry_point':f'f_{i}','canonical_solution':'HIDDEN_NOT_FOR_MODEL','plus_input':[[123]]}
                   for i in range(164)}
        with patch.object(runner,'load_dataset',return_value=all_tasks):
            return runner.task_data('humaneval',Path('/unused'))

    def manifest(self,args,tasks):
        observed={'model':runner.MODEL,'mode':'live','image_id':'sha256:'+'d'*64,
                  'server_extra_sha256':'e'*64,'applied_parameters':{'temperature':0,'max_tokens':4096}}
        return runner.public_manifest(args,tasks,observed,runner.SANDBOX_IMAGE,runner.GRADER_IMAGE)

    def proxy(self,op,**args):
        return {'message':{'role':'assistant','content':'synthetic fixture only'},
                'usage':{'total_tokens':7},'usage_complete':True,'provider':'offline-test'}

    def generate(self,**args):
        self.assertFalse(args['workspace'].exists())
        args['workspace'].mkdir();(args['workspace']/'output.txt').write_text('fixed fixture')
        self.workspaces.append(args['workspace'].parent)
        self.generated.append((args['policy'],args['task'].get('id',args['task'].get('task_id'))))
        args['model']('complete',messages=[{'role':'user','content':'public fixture'}],tools=[])
        args['artifact_dir'].mkdir(parents=True)
        events=args['artifact_dir']/'events.json';events.write_text('[]')
        plan=args['artifact_dir']/'plan.json';plan.write_text('{"plan":null}')
        metadata={'generation_success':True,'cleanup_ok':True,'outcome':'success','duration_ms':100,
                  'events_path':str(events),'plan_path':str(plan),'model_calls':1,'tool_calls':0}
        return metadata,json.dumps({'format':'workspace-v1','files':{'output.txt':'Zml4ZWQgZml4dHVyZQ=='}})

    def grade(self,**args):
        self.graded.append(args['task'].get('id',args['task'].get('task_id')))
        events=Path(args['events_path'])
        campaign=events.parents[2]
        journal=[json.loads(line) for line in (campaign/'events.jsonl').read_text().splitlines()]
        self.assertEqual(journal[-1]['type'],'solution_finished')
        descriptor=journal[-1]['candidate']
        self.assertTrue((campaign/'candidates'/descriptor['path']).is_file())
        self.assertEqual(json.loads(args['artifact_json'])['format'],'workspace-v1')
        return {'pass':True,'passed':True,'base_pass':True,'plus_pass':True}

    def run_with_fixtures(self,args,tasks,manifest,proxy=None,generator=None):
        with patch.object(runner,'generate_task',side_effect=generator or self.generate), \
                patch.object(runner,'grade_task',side_effect=self.grade),redirect_stdout(io.StringIO()):
            return runner.run(args,tasks,proxy or self.proxy,manifest)

    def test_live_flag_and_allocations_are_rejected_before_any_probe(self):
        for argv in (['run','--benchmark','baf','--campaign',str(self.root/'x')],
                     ['run','--benchmark','baf','--campaign',str(self.root/'x'),'--execute-live','--token-budget','3000001'],
                     ['plan','--benchmark','humaneval','--campaign',str(self.root/'x'),'--token-budget','2000001']):
            with self.subTest(argv=argv),patch('sys.argv',['planning_experiment',*argv]), \
                    patch.object(runner,'model_proxy',side_effect=AssertionError('network/probe')), \
                    patch.object(runner,'task_data',side_effect=AssertionError('dataset read')):
                with self.assertRaises(SystemExit) as caught:runner.main()
                self.assertEqual(caught.exception.code,2)

    def test_baf_and_humaneval_fixed_cohorts_and_balanced_schedule(self):
        for benchmark,slots,repeats in (('baf',72,3),('humaneval',40,1)):
            args=self.args(benchmark);tasks=self.tasks(benchmark);manifest=self.manifest(args,tasks)
            schedule=runner.schedule(manifest)
            self.assertEqual(len(schedule),slots)
            self.assertEqual(len(set(schedule)),slots)
            self.assertEqual(manifest['settings']['repeats'],repeats)
            self.assertEqual(manifest['settings']['agent_max_steps'],16)
            self.assertEqual(manifest['settings']['guard_profile'],runner.GUARD_PROFILE)
            bases=manifest['settings']['base_task_order']
            for index,base in enumerate(bases):
                for repeat in range(1,repeats+1):
                    expected=runner.MODES if (index*repeats+repeat-1)%2==0 else list(reversed(runner.MODES))
                    self.assertEqual([mode for mode,key in schedule if key==f'{base}@{repeat}'],expected)
            first_modes=[schedule[index][0] for index in range(0,len(schedule),2)]
            self.assertEqual(first_modes.count(runner.MODES[0]),slots//4)
            self.assertNotIn('HIDDEN_NOT_FOR_MODEL',json.dumps(manifest))
            if benchmark=='humaneval':
                self.assertTrue(all(set(task)=={'task_id','prompt','entry_point'} for task in tasks.values()))
                self.assertNotIn('HIDDEN_NOT_FOR_MODEL',json.dumps(tasks))
            bad=SimpleNamespace(**vars(args));bad.token_budget=runner.CAPS[benchmark]+1
            with self.assertRaises(ValueError):self.manifest(bad,tasks)

    def test_new_clone_images_can_be_frozen_but_existing_campaign_cannot_change_them(self):
        args=self.args();tasks=self.tasks();original=self.manifest(args,tasks)
        alternative=runner.public_manifest(args,tasks,original['settings']['model_proxy'],
                                           'sha256:'+'1'*64,'sha256:'+'2'*64)
        self.assertEqual(alternative['settings']['sandbox_image'],'sha256:'+'1'*64)
        self.assertEqual(alternative['settings']['grader_image'],'sha256:'+'2'*64)
        self.assertNotEqual(alternative['manifest_fingerprint'],original['manifest_fingerprint'])
        with PlanningCampaign(args.campaign,original):pass
        with self.assertRaises(CampaignError):
            with PlanningCampaign(args.campaign,alternative):pass
        for invalid in ('project-a-sandbox:latest','sha256:'+'A'*64,'sha256:abc',None):
            with self.subTest(image=invalid),self.assertRaises(ValueError):
                runner.public_manifest(args,tasks,original['settings']['model_proxy'],invalid,runner.GRADER_IMAGE)
        new_root=self.root/'new-clone'
        with PlanningCampaign(new_root,alternative) as new_campaign:
            self.assertEqual(new_campaign.manifest['settings']['sandbox_image'],'sha256:'+'1'*64)

    def test_plan_only_probes_metadata_and_freezes_zero_paid_intents(self):
        tasks=self.tasks()
        proxy=Mock(side_effect=AssertionError('complete called during plan'))
        observed={'model':runner.MODEL,'image_id':'sha256:'+'d'*64,'server_extra_sha256':'e'*64}
        argv=['planning_experiment','plan','--benchmark','baf','--campaign',str(self.root/'plan')]
        with patch('sys.argv',argv),patch.object(runner,'model_proxy',return_value=(proxy,observed)), \
                patch.object(runner,'task_data',return_value=tasks), \
                patch.object(runner,'image_id',side_effect=[runner.SANDBOX_IMAGE,runner.GRADER_IMAGE]),redirect_stdout(io.StringIO()):
            runner.main()
        proxy.assert_not_called()
        self.assertEqual((self.root/'plan/events.jsonl').read_bytes(),b'')
        self.assertEqual(len(json.loads((self.root/'plan/manifest.json').read_text())['task_ids']),36)
        self.assertEqual(FakeGuard.entered,[])

    def test_batch_finish_precedes_grade_and_scratch_waits_for_guard_exit(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        original_exit=FakeGuard.__exit__
        def guarded_exit(guard,*args):
            self.assertTrue(all(path.exists() for path in self.workspaces))
            return original_exit(guard,*args)
        with patch.object(FakeGuard,'__exit__',guarded_exit):
            summary=self.run_with_fixtures(args,tasks,manifest)
        self.assertEqual(len(self.generated),1)
        self.assertEqual(len(self.graded),1)
        self.assertEqual(len(FakeGuard.wrapped_calls),1)
        self.assertEqual(summary['stop_reason'],'requested_batch_complete')
        self.assertEqual(summary['planned_solutions'],72)
        self.assertEqual(summary['never_started'],71)
        self.assertEqual(summary['budget']['known_tokens'],7)
        self.assertTrue(all(not path.exists() for path in self.workspaces))
        receipts=list((args.campaign/'scratch-cleanup').glob('*.json'))
        self.assertTrue(json.loads(receipts[0].read_text())['guard_context_completed'])
        self.assertEqual(len(summary['matrix']),36)
        self.assertEqual(set(summary['repeats']),{'1','2','3'})
        self.assertEqual(len((args.campaign/'attempts.jsonl').read_text().splitlines()),1)

    def test_guard_cleanup_uncertainty_preserves_scratch_and_marks_failure(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        FakeGuard.exit_failure=True
        try:
            with self.assertRaises(Fault):self.run_with_fixtures(args,tasks,manifest)
            self.assertTrue(all(path.exists() for path in self.workspaces))
            summary=json.loads((args.campaign/'summary.json').read_text())
            self.assertEqual(summary['stop_reason'],'guard_or_controller_failure')
            receipt=json.loads(next((args.campaign/'scratch-cleanup').glob('*.json')).read_text())
            self.assertFalse(receipt['guard_context_completed'])
            self.assertTrue(all(not item['removed'] for item in receipt['workspaces']))
        finally:
            for path in self.workspaces:shutil.rmtree(path,ignore_errors=True)

    def test_orphan_and_source_mismatch_block_new_calls_before_guard(self):
        for orphan in (True,False):
            args=self.args();args.campaign=self.root/('orphan' if orphan else 'drift')
            tasks=self.tasks();manifest=self.manifest(args,tasks)
            with PlanningCampaign(args.campaign,manifest) as campaign:
                if orphan:
                    handle=campaign.begin(*runner.schedule(manifest)[0]);campaign.begin_call(handle,130000)
            patches=patch.object(runner,'source_hashes',return_value={'different':'f'*64}) if not orphan else ExitStack()
            with patches,self.assertRaises((ValueError,CampaignError)):
                self.run_with_fixtures(args,tasks,manifest)
            self.assertEqual(self.generated,[])
            self.assertEqual(FakeGuard.entered,[])
            summary=json.loads((args.campaign/'summary.json').read_text())
            self.assertEqual(summary['planned_solutions'],72)
            self.assertEqual(summary['budget']['charged_tokens'],130000 if orphan else 0)

    def test_insufficient_budget_preserves_all_denominators_and_no_model_calls(self):
        args=self.args(budget=100)
        tasks=self.tasks();manifest=self.manifest(args,tasks)
        summary=self.run_with_fixtures(args,tasks,manifest)
        self.assertEqual(summary['stop_reason'],'budget_stop')
        self.assertEqual(summary['never_started'],72)
        self.assertEqual(summary['budget']['model_calls_started'],0)
        self.assertEqual(self.generated,[])
        self.assertTrue(all(data['planned']==36 for data in summary['modes'].values()))

    def test_finished_artifacts_resume_grading_without_regeneration(self):
        args=self.args(budget=100);tasks=self.tasks();manifest=self.manifest(args,tasks)
        with PlanningCampaign(args.campaign,manifest) as campaign:
            mode,key=runner.schedule(manifest)[0];handle=campaign.begin(mode,key)
            directory=args.campaign/'runs'/handle;directory.mkdir(parents=True)
            (directory/'events.json').write_text('[]')
            campaign.finish(handle,{'generation_success':True,'cleanup_ok':True,'outcome':'success',
                                    'events_path':f'runs/{handle}/events.json'},json.dumps({'format':'workspace-v1','files':{}}))
        summary=self.run_with_fixtures(args,tasks,manifest)
        self.assertEqual(self.generated,[])
        self.assertEqual(len(self.graded),1)
        self.assertEqual(summary['never_started'],71)
        self.assertEqual(summary['budget']['model_calls_started'],0)
        self.assertEqual(summary['modes'][mode]['passed'],1)

    def test_settled_unknown_failure_is_retained_and_next_batch_uses_new_key(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        def failed(**args):
            self.generated.append((args['policy'],args['task']['id']))
            try:args['model']('complete',messages=[],tools=[])
            except Fault:pass
            return {'generation_success':False,'cleanup_ok':True,'outcome':'error','error_kind':'model'},None
        def unavailable(*args,**kwargs):
            raise Fault('model','synthetic transport failure',502,details={'request_maybe_sent':True,'usage_complete':False})
        first=self.run_with_fixtures(args,tasks,manifest,proxy=unavailable,generator=failed)
        self.assertEqual(first['budget']['held_tokens'],130000)
        self.assertEqual(first['budget']['unknown_calls'],1)
        second=self.run_with_fixtures(args,tasks,manifest)
        self.assertEqual(second['budget']['charged_tokens'],130007)
        self.assertEqual(second['never_started'],70)
        self.assertEqual(len(set(self.generated)),2)

    def test_budget_denial_inside_attempt_halts_without_next_admission(self):
        args=self.args(budget=130000,batch=None);tasks=self.tasks();manifest=self.manifest(args,tasks)
        def exhausted(**options):
            result,artifact=self.generate(**options)
            try:options['model']('complete',messages=[],tools=[])
            except Fault as exc:
                self.assertEqual(exc.kind,'budget')
                self.assertEqual(exc.status,429)
                self.assertEqual(exc.details,{'request_maybe_sent':False})
            return result,artifact
        summary=self.run_with_fixtures(args,tasks,manifest,generator=exhausted)
        self.assertEqual(summary['stop_reason'],'budget_stop')
        self.assertEqual(len(self.generated),1)
        self.assertEqual(summary['budget']['model_calls_started'],1)
        self.assertEqual(summary['budget']['known_tokens'],7)
        self.assertFalse(summary['attempts'][0]['result']['generation_success'])
        self.assertEqual(summary['attempts'][0]['result']['error_kind'],'budget')

    def test_quota_fault_and_latch_never_admit_model_callback(self):
        args=self.args(budget=100);tasks=self.tasks();manifest=self.manifest(args,tasks)
        proxy=Mock(side_effect=AssertionError('rejected admission reached model callback'))
        with PlanningCampaign(args.campaign,manifest) as campaign:
            handle=campaign.begin(*runner.schedule(manifest)[0])
            model=runner.BatchModel(campaign,handle,proxy)
            for _ in range(2):
                with self.assertRaises(Fault) as rejected:
                    model('complete',messages=[],tools=[])
                self.assertEqual(rejected.exception.kind,'budget')
                self.assertEqual(rejected.exception.status,429)
                self.assertEqual(rejected.exception.details,{'request_maybe_sent':False})
            self.assertTrue(model.budget_denied)
            self.assertEqual(model.calls,0)
            self.assertEqual(campaign.budget()['model_calls_started'],0)
            self.assertEqual(campaign.budget()['charged_tokens'],0)
        proxy.assert_not_called()

    def test_oversized_request_budget_fault_stops_before_proxy_or_ticket(self):
        args=self.args(batch=None);tasks=self.tasks();manifest=self.manifest(args,tasks)
        proxy=Mock(side_effect=AssertionError('oversized request reached provider'))
        def oversized(**options):
            try:options['model']('complete',messages=[{'role':'user','content':'x'*100001}],tools=[])
            except Fault as exc:self.assertEqual(exc.kind,'budget')
            with self.assertRaises(Fault) as blocked:
                options['model']('complete',messages=[],tools=[])
            self.assertEqual(blocked.exception.kind,'budget')
            self.assertEqual(blocked.exception.details,{'request_maybe_sent':False})
            return {'generation_success':False,'cleanup_ok':True,'outcome':'error','error_kind':'budget'},None
        summary=self.run_with_fixtures(args,tasks,manifest,proxy=proxy,generator=oversized)
        self.assertEqual(summary['stop_reason'],'budget_stop')
        self.assertEqual(summary['never_started'],71)
        self.assertEqual(summary['budget']['model_calls_started'],0)
        proxy.assert_not_called()

    def test_frozen_manifest_mismatch_never_reaches_guard_or_generation(self):
        args=self.args();tasks=self.tasks();manifest=self.manifest(args,tasks)
        with PlanningCampaign(args.campaign,manifest):pass
        changed=dict(manifest);changed.pop('manifest_fingerprint');changed['dataset_sha256']='f'*64
        with self.assertRaises(CampaignError):self.run_with_fixtures(args,tasks,changed)
        self.assertEqual(FakeGuard.entered,[])
        self.assertEqual(self.generated,[])


if __name__=='__main__':unittest.main()
