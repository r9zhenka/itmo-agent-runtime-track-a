"""HumanEval report/protocol integration without network, Docker or model calls."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from external_benchmarks.campaign import Campaign
from scripts.humaneval import oneshot,grade_attempt,write_summary,public_manifest,main,run


def manifest():
    return {'campaign_id':'fixture','phase':'pilot','task_ids':['HumanEval/'+str(i) for i in range(20)],
            'modes':['one-shot','plan-execute'],'seed':42,'model':'fixture-model',
            'dataset_sha256':'a'*64,'settings':{},'token_budget':1_000_000}


class HumanEvalCliTests(unittest.TestCase):
    def test_no_live_execution_without_explicit_flag(self):
        with patch('sys.argv',['humaneval','run','--campaign','unreachable']),patch('scripts.humaneval.proxies',side_effect=AssertionError('network')):
            with self.assertRaises(SystemExit) as caught:main()
        self.assertEqual(caught.exception.code,2)

    def test_oneshot_public_prompt_only_and_no_tools(self):
        seen=[]
        class Model:
            calls=1
            def __call__(self,op,**args):
                seen.append((op,args));return {'message':{'role':'assistant','content':'```python\ndef f(x):\n return x+1\n```'}}
        task={'prompt':'def f(x):\n """Add one."""\n','entry_point':'f','canonical_solution':'NEVER_CANONICAL','plus_input':'NEVER_HIDDEN'}
        result,code=oneshot(task,Model())
        self.assertTrue(result['generation_success']);self.assertTrue(result['cleanup_ok'])
        self.assertEqual(seen[0][1]['tools'],[])
        self.assertNotIn('NEVER_',json.dumps(seen))
        self.assertIn('return x+1',code)

    def test_one_wrong_first_candidate_never_chooses_later_one(self):
        class Model:
            calls=1
            def __call__(self,*args,**kwargs):return {'message':{'content':'```python\ninvalid ?\n```\n```python\ndef f(x): return x\n```'}}
        result,code=oneshot({'prompt':'f','entry_point':'f'},Model())
        self.assertFalse(result['generation_success']);self.assertIsNone(code)

    def test_missing_candidate_is_failed_without_docker_and_denominator_stays20(self):
        with tempfile.TemporaryDirectory() as tmp,Campaign(tmp,manifest()) as campaign:
            handle=campaign.begin('one-shot','HumanEval/0')
            campaign.finish(handle,{'generation_success':False,'cleanup_ok':True,'outcome':'error','duration_ms':1},None)
            grader=SimpleNamespace(grade=lambda *a,**kw: self.fail('Docker called'))
            grade_attempt(campaign,handle,grader,Path('/unused'))
            summary=write_summary(campaign)
            self.assertFalse(campaign.attempts[handle]['grade']['plus_pass'])
            self.assertEqual(summary['modes']['one-shot']['planned'],20)
            self.assertEqual(summary['modes']['one-shot']['unresolved'],19)
            self.assertFalse(summary['complete'])
            self.assertTrue((Path(tmp)/'report.md').exists())

    def test_grade_runs_only_after_durable_artifact_and_is_not_generation_feedback(self):
        with tempfile.TemporaryDirectory() as tmp,Campaign(tmp,manifest()) as campaign:
            handle=campaign.begin('one-shot','HumanEval/0')
            code='def f(x): return x\n'
            campaign.finish(handle,{'generation_success':True,'cleanup_ok':True,'outcome':'success'},code)
            observed=[]
            def grade(dataset,candidates,*,task_ids):
                observed.append(candidates)
                self.assertEqual(campaign.candidate_code(handle),code)
                self.assertIsNotNone(campaign.attempts[handle]['result'])
                return {'results':[{'task_id':'HumanEval/0','base_pass':True,'plus_pass':True,'pass':True}]}
            grade_attempt(campaign,handle,SimpleNamespace(grade=grade),Path('/dataset'))
            self.assertEqual(len(observed),1)
            grade_attempt(campaign,handle,SimpleNamespace(grade=lambda *a,**kw:self.fail('regrade')),Path('/dataset'))
            self.assertEqual(campaign.summary()['modes']['one-shot']['passed'],1)


    def test_orphan_started_attempt_blocks_resume_before_any_new_model_or_grade(self):
        for pending_call in (False, True):
            with self.subTest(pending_call=pending_call), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)/'campaign'
                frozen=manifest()
                frozen['settings']={'grader_image':'offline-fixture','source_sha256':{}}
                with Campaign(root,frozen) as campaign:
                    handle=campaign.begin('plan-execute','HumanEval/0')
                    if pending_call:
                        campaign.begin_call(handle,130000)
                args=SimpleNamespace(campaign=root,client_env='/unused',dataset=Path('/unused'))
                model=lambda *a,**kw:self.fail('paid model call after orphan restart')
                grader=SimpleNamespace(grade=lambda *a,**kw:self.fail('grade before reconciliation'))
                with patch('scripts.humaneval.settings',return_value={'CLIENT_TOKEN':'offline'}), \
                        patch('scripts.humaneval.HumanEvalGrader',return_value=grader):
                    with self.assertRaisesRegex(ValueError,'manual reconciliation'):
                        run(args,{},model,None,frozen)
                summary=json.loads((root/'summary.json').read_text())
                self.assertFalse(summary['complete'])
                self.assertEqual(summary['planned_solutions'],40)
                self.assertEqual(summary['never_started'],39)
                self.assertEqual(summary['budget']['charged_tokens'],130000 if pending_call else 0)
                self.assertEqual(summary['budget']['unknown_calls'],1 if pending_call else 0)

    def test_finished_artifact_grade_recovery_never_regenerates_any_solution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'campaign'
            frozen=manifest()
            frozen['settings']={'grader_image':'offline-fixture','source_sha256':{}}
            with Campaign(root,frozen) as campaign:
                for mode,task in list(campaign.remaining()):
                    handle=campaign.begin(mode,task)
                    positive=mode=='one-shot' and task=='HumanEval/0'
                    campaign.finish(handle,{'generation_success':positive,'cleanup_ok':True,
                                             'outcome':'success' if positive else 'error'},
                                    'def f(x): return x\n' if positive else None)
            observed=[]
            def grade(dataset,candidates,*,task_ids):
                observed.append((candidates,task_ids))
                return {'results':[{'task_id':task_ids[0],'base_pass':True,'plus_pass':True,'pass':True}]}
            args=SimpleNamespace(campaign=root,client_env='/unused',dataset=Path('/unused'))
            with patch('scripts.humaneval.settings',return_value={'CLIENT_TOKEN':'offline'}), \
                    patch('scripts.humaneval.HumanEvalGrader',return_value=SimpleNamespace(grade=grade)), \
                    redirect_stdout(io.StringIO()):
                run(args,{},lambda *a,**kw:self.fail('regenerated completed solution'),None,frozen)
            self.assertEqual(len(observed),1)
            summary=json.loads((root/'summary.json').read_text())
            self.assertTrue(summary['complete'])
            self.assertEqual(summary['planned_solutions'],40)
            self.assertEqual(summary['never_started'],0)
            self.assertEqual(summary['budget']['model_calls_started'],0)
            self.assertEqual(summary['modes']['one-shot']['passed'],1)
            self.assertEqual(summary['modes']['plan-execute']['passed'],0)


if __name__=='__main__':unittest.main()
