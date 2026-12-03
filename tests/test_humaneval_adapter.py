"""Offline adapter boundaries, fixed candidate writes only; no provider/Docker."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from external_benchmarks.agent_adapter import (BorrowedSandbox, CALL_RESERVATION, MAX_REQUEST_BYTES,
                                               MeteredModel, agent_request, normalized_usage, run_agent_task)
from external_benchmarks.campaign import BudgetExceeded, Campaign, UnsafeResume
from runtime.common import Fault


def manifest():
    return {'campaign_id': 'adapter-offline', 'phase': 'pilot', 'task_ids': [f'HumanEval/{i}' for i in range(20)],
            'modes': ['oneshot', 'agent'], 'seed': 5, 'model': 'offline-fixed-model',
            'dataset_sha256': 'a' * 64, 'settings': {'max_request_bytes': MAX_REQUEST_BYTES}, 'token_budget': 1_000_000}


class ClientFixture:
    def __init__(self, folder=None):
        self.session_id = 'pinned-manager-sid'
        self.workspace = 'remote-' + 'a' * 32
        self.folder = folder
        self.releases = []
        self.closed = 0

    def create(self, folder, mode):
        self.folder = Path(folder)
        self.mode = mode
        return self.session_id

    def release(self, sid):
        self.releases.append(sid)

    def close(self):
        self.closed += 1


class MeteredAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.campaign = Campaign(self.root/'campaign', manifest())
        self.addCleanup(self.campaign.close)

    def test_quota_denial_precedes_proxy_and_does_not_create_paid_ticket(self):
        prior = self.campaign.begin('oneshot', 'HumanEval/0')
        self.campaign.begin_call(prior, 900_000)
        handle = self.campaign.begin('agent', 'HumanEval/0')
        calls = []
        model = MeteredModel(self.campaign, handle, lambda *a, **kw: calls.append(kw))
        with self.assertRaises(BudgetExceeded):
            model('complete', messages=[], tools=[])
        self.assertEqual(calls, [])
        self.assertEqual(model.calls, 0)
        self.assertEqual(self.campaign.budget()['model_calls_started'], 1)
        self.assertEqual(self.campaign.budget()['charged_tokens'], 900_000)
        self.assertFalse((self.campaign.root/'transcripts'/handle).exists())

    def test_request_intent_is_durable_before_proxy_and_known_usage_settles(self):
        handle = self.campaign.begin('oneshot', 'HumanEval/0')
        def proxy(op, **args):
            events = [json.loads(line) for line in (self.campaign.root/'events.jsonl').read_text().splitlines()]
            self.assertEqual(events[-1]['type'], 'request_started')
            self.assertEqual(self.campaign.budget()['charged_tokens'], CALL_RESERVATION)
            self.assertTrue((self.campaign.root/'transcripts'/handle/'001-request.json').is_file())
            return {'message': {'role': 'assistant', 'content': 'done'},
                    'usage': {'prompt_tokens': 11, 'completion_tokens': 5, 'total_tokens': 16}}
        model = MeteredModel(self.campaign, handle, proxy)
        model('complete', messages=[{'role':'user','content':'fixture'}], tools=[])
        self.assertEqual(self.campaign.budget()['known_tokens'], 16)
        self.assertEqual(self.campaign.budget()['charged_tokens'], 16)
        self.assertEqual(self.campaign.budget()['unknown_calls'], 0)
        self.assertTrue((self.campaign.root/'transcripts'/handle/'001-response.json').is_file())

    def test_unknown_transport_failure_is_held_and_never_automatically_retried(self):
        handle = self.campaign.begin('agent', 'HumanEval/0')
        calls = []
        def proxy(*args, **kwargs):
            calls.append(1)
            raise Fault('transport','fixture failure',502,details={'usage':{'prompt_tokens':9},'usage_complete':False})
        model = MeteredModel(self.campaign, handle, proxy)
        with self.assertRaises(Fault):
            model('complete', messages=[], tools=[])
        self.assertEqual(self.campaign.budget()['charged_tokens'], CALL_RESERVATION)
        self.assertEqual(self.campaign.budget()['known_tokens'], 9)
        self.assertEqual(self.campaign.budget()['unknown_calls'], 1)
        with self.assertRaises(UnsafeResume):
            model('complete', messages=[], tools=[])
        self.assertEqual(len(calls), 1)
        self.campaign.finish(handle, {'generation_success':False, 'cleanup_ok':True, 'error_kind':'transport'})
        self.assertEqual(self.campaign.summary()['modes']['agent']['started'], 1)

    def test_success_response_explicit_partial_usage_keeps_reservation(self):
        handle = self.campaign.begin('oneshot', 'HumanEval/0')
        calls = []
        def proxy(*args, **kwargs):
            calls.append(1)
            return {'message':{'role':'assistant','content':'done'},
                    'usage':{'total_tokens':7}, 'usage_complete':False}
        model = MeteredModel(self.campaign, handle, proxy)
        model('complete', messages=[], tools=[])
        self.assertEqual(self.campaign.budget()['known_tokens'], 7)
        self.assertEqual(self.campaign.budget()['charged_tokens'], CALL_RESERVATION)
        self.assertEqual(self.campaign.budget()['unknown_calls'], 1)
        with self.assertRaises(UnsafeResume):
            model('complete', messages=[], tools=[])
        self.assertEqual(calls,[1])

    def test_proven_unsent_request_can_settle_zero_and_malformed_response_stays_unknown(self):
        handle = self.campaign.begin('oneshot', 'HumanEval/0')
        def unsent(*args, **kwargs):
            raise Fault('transport','not sent',502,details={'request_maybe_sent':False})
        with self.assertRaises(Fault):
            MeteredModel(self.campaign, handle, unsent)('complete', messages=[], tools=[])
        self.assertEqual(self.campaign.budget()['charged_tokens'], 0)
        other = self.campaign.begin('agent', 'HumanEval/0')
        model = MeteredModel(self.campaign, other, lambda *a, **kw: [])
        with self.assertRaises((Fault, ValueError, TypeError, AttributeError)):
            model('complete', messages=[], tools=[])
        call = self.campaign.calls[self.campaign.attempts[other]['calls'][0]]
        self.assertIsNotNone(call['usage'])
        self.assertFalse(call['usage']['complete'])
        self.campaign.finish(other, {'generation_success':False, 'cleanup_ok':True, 'error_kind':'model'})
        self.assertEqual(self.campaign.budget()['charged_tokens'], CALL_RESERVATION)

    def test_byte_limit_and_invalid_operation_are_rejected_before_admission(self):
        handle = self.campaign.begin('oneshot', 'HumanEval/0')
        calls = []
        model = MeteredModel(self.campaign, handle, lambda *a, **kw: calls.append(1))
        with self.assertRaises(Fault):
            model('complete', messages=[{'role':'user','content':'€' * (MAX_REQUEST_BYTES//3)}], tools=[])
        with self.assertRaises(Fault):
            model('other', messages=[], tools=[])
        with self.assertRaises(Fault):
            model('complete', messages=[], tools=[], hidden_tests='forbidden')
        self.assertEqual(calls, [])
        self.assertEqual(self.campaign.budget()['model_calls_started'], 0)

    def test_usage_normalization_never_erases_known_input_or_output(self):
        self.assertIsNone(normalized_usage(None))
        self.assertIsNone(normalized_usage({'total_tokens':True}))
        for usage in ({'prompt_tokens':100,'total_tokens':0},
                      {'completion_tokens':101,'total_tokens':4},
                      {'prompt_tokens':40,'completion_tokens':30,'total_tokens':20}):
            normalized = normalized_usage(usage)
            self.assertFalse(normalized['complete'])
            self.assertGreaterEqual(normalized['total_tokens'], max(usage.get('prompt_tokens',0),usage.get('completion_tokens',0)))
        self.assertEqual(normalized_usage({'prompt_tokens':4,'completion_tokens':3,'total_tokens':7}),
                         {'complete':True,'input_tokens':4,'output_tokens':3,'total_tokens':7})
        self.assertFalse(normalized_usage({'total_tokens':7},complete=False)['complete'])

    def test_actual_harness_plan_execute_routes_one_sid_and_snapshots_after_release(self):
        workspace = self.root/'workspace'
        workspace.mkdir()
        client = ClientFixture(workspace)
        generated = 'def add(a, b):\n    return a + b\n'
        routed = []
        def manager(op, **args):
            routed.append((op,args['session_id']))
            self.assertEqual(args['session_id'],'pinned-manager-sid')
            if op == 'exec':
                self.assertEqual(args['tool'],'WriteFile')
                (workspace/args['arguments']['path']).write_text(args['arguments']['content'])
                return {'v':0,'exit_code':0,'stdout':'','stderr':'','error':None}
            return {'v':0}
        task = {'task_id':'HumanEval/0','prompt':'def add(a, b):\n    """Return their sum."""\n',
                'canonical_solution':'HIDDEN_REFERENCE_SENTINEL', 'test':'HIDDEN_TEST_SENTINEL'}
        handle = self.campaign.begin('agent', task['task_id'])
        requests = []
        def proxy(op, **args):
            requests.append(args)
            serialized = json.dumps(args)
            self.assertNotIn('HIDDEN_REFERENCE_SENTINEL',serialized)
            self.assertNotIn('HIDDEN_TEST_SENTINEL',serialized)
            if len(requests) == 1:
                self.assertEqual(args['tools'],[])
                message = {'role':'assistant','content':'Plan: implement and inspect the function.'}
            elif len(requests) == 2:
                message = {'role':'assistant','content':None,'tool_calls':[{'id':'write','function':
                    {'name':'WriteFile','arguments':json.dumps({'path':'solution.py','content':generated})}}]}
            else:
                message = {'role':'assistant','content':'Saved the function.'}
            return {'message':message,'usage':{'prompt_tokens':11,'completion_tokens':5,'total_tokens':16},
                    'provider':'offline-fixture','model':'fixture'}
        metered = MeteredModel(self.campaign, handle, proxy)
        from external_benchmarks import agent_adapter
        original = agent_adapter.read_file
        def read_after_release(*args, **kwargs):
            self.assertEqual(client.releases,['pinned-manager-sid'])
            return original(*args, **kwargs)
        with patch.object(agent_adapter,'read_file',side_effect=read_after_release):
            outcome, code = run_agent_task(task, workspace, client, manager, metered, self.root/'artifacts',
                                            max_steps=6,run_timeout=2)
        self.assertTrue(outcome['generation_success'])
        self.assertTrue(outcome['cleanup_ok'])
        self.assertEqual(code,generated)
        self.assertEqual(len(requests),3)
        self.assertEqual(self.campaign.budget()['known_tokens'],48)
        self.assertFalse(any(op=='provision' for op,_ in routed))
        self.assertEqual((self.root/'artifacts'/'events.json').is_file(),True)
        self.assertTrue(all(sid=='pinned-manager-sid' for _,sid in routed))
        self.campaign.finish(handle,outcome,code)


class BorrowedSessionTests(unittest.TestCase):
    def sandbox(self):
        client = ClientFixture()
        calls = []
        sandbox = BorrowedSandbox(client,lambda op,**args: calls.append((op,args)) or {'v':0})
        return client,calls,sandbox

    def test_provision_is_local_binding_and_every_operation_stays_in_one_manager_session(self):
        client,calls,sandbox = self.sandbox()
        sandbox('provision',session_id='virtual',workspace=client.workspace,mode='rw')
        self.assertEqual(calls,[])
        for op in ('exec','start','events','collect','cancel'):
            sandbox(op,session_id='virtual',operation_id='fixture')
            self.assertEqual(calls[-1][1]['session_id'],'pinned-manager-sid')
        for op in ('exec','cancel','release'):
            with self.subTest(op=op),self.assertRaises(Fault):
                sandbox(op,session_id='foreign')
        with self.assertRaises(Fault):
            sandbox('unsupported',session_id='virtual')
        sandbox('release',session_id='virtual')
        sandbox('release',session_id='virtual')
        sandbox('cancel',session_id='virtual')
        self.assertEqual(client.releases,['pinned-manager-sid'])
        with self.assertRaises(Fault):
            sandbox('exec',session_id='virtual')

    def test_binding_cannot_be_repointed_by_mutating_remote_client(self):
        client,calls,sandbox = self.sandbox()
        sandbox('provision',session_id='virtual',workspace=client.workspace,mode='rw')
        client.session_id='other-manager-sid'
        for op in ('exec','cancel','release'):
            with self.subTest(op=op),self.assertRaises(Fault):
                sandbox(op,session_id='virtual')
        self.assertEqual(calls,[])
        self.assertEqual(client.releases,[])

    def test_foreign_workspace_ro_mode_and_prompt_hidden_data_boundary(self):
        client,calls,sandbox = self.sandbox()
        for workspace,mode in (('remote-'+'b'*32,'rw'),(client.workspace,'ro')):
            with self.subTest(mode=mode),self.assertRaises(Fault):
                sandbox('provision',session_id='virtual',workspace=workspace,mode=mode)
        self.assertEqual(calls,[])
        spec='def f(x):\n    """Return x."""\n'
        request=agent_request(spec)
        self.assertIn(spec,request)
        for hidden in ('canonical_solution','base_input','plus_input','HIDDEN_TEST_SENTINEL'):
            self.assertNotIn(hidden,request)


if __name__ == '__main__':
    unittest.main()
