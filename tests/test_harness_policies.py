"""Policy state transitions under identical budgets, without Docker or an LLM."""
import copy
import json
import tempfile
import threading
import unittest

from runtime.common import Fault
from runtime.harness import Harness, SYSTEM
from runtime.harness_policy import EXECUTE_REQUEST, PLAN_REQUEST, VERIFY_REQUEST


def answer(text="final"):
    return {"message": {"role": "assistant", "content": text}, "usage": {"total_tokens": 3},
            "provider": "test", "model": "controlled"}


def tool(name="ReadFile", arguments=None):
    arguments = {"path": "answer.txt"} if arguments is None else arguments
    return {"message": {"role": "assistant", "content": None, "tool_calls": [{
        "id": "call", "function": {"name": name, "arguments": json.dumps(arguments)}}]},
        "usage": {"total_tokens": 3}, "provider": "test", "model": "controlled"}


class HarnessPolicyTests(unittest.TestCase):
    def harness(self, model, policy="baseline", **kwargs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.operations = []
        def sandbox(op, **args):
            if op == 'exec':
                self.operations.append(args)
                return {'error': None, 'exit_code': 0, 'stdout': 'observed', 'duration_ms': 1}
            return {}
        harness = Harness(sandbox, model, tmp.name, policy=policy, **kwargs)
        self.addCleanup(harness.close)
        sid = harness.create('create', 'demo', 'rw')['session_id']
        return harness, sid

    def complete(self, harness, sid):
        harness.message(sid, 'message', 'real user request')
        thread = harness.session(sid)['current']['thread']
        thread.join(3)
        self.assertFalse(thread.is_alive())
        results = harness.collect(sid)['results']
        self.assertEqual(len(results), 1)
        return results[0]

    def test_unknown_policy_is_rejected_before_initializing_resources(self):
        with self.assertRaisesRegex(ValueError, 'HARNESS_POLICY'):
            Harness(None, None, '/do-not-create', policy='label-only')

    def test_baseline_preserves_original_model_context_and_final_behavior(self):
        observed = []
        def model(op, **args):
            observed.append(copy.deepcopy(args))
            return answer()
        harness, sid = self.harness(model)
        result = self.complete(harness, sid)
        self.assertEqual(observed[0]['messages'], [
            {'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': 'real user request'}])
        self.assertEqual(len(observed[0]['tools']), 3)
        self.assertEqual((result['outcome'], result['text'], result['model_calls'], result['tool_calls']),
                         ('success', 'final', 1, 0))
        self.assertEqual(harness.health()['policy'], 'baseline')
        event = next(e for e in harness.session(sid)['events'] if e['type'] == 'model')
        self.assertEqual((event['harness_policy'], event['phase']), ('baseline', 'execute'))

    def test_plan_has_no_tools_then_executes_and_archives_only_real_messages(self):
        observed = []
        responses = iter([answer('brief plan'), tool(), answer('completed')])
        def model(op, **args):
            observed.append(copy.deepcopy(args))
            return next(responses)
        harness, sid = self.harness(model, 'plan-execute')
        result = self.complete(harness, sid)
        self.assertEqual(observed[0]['tools'], [])
        self.assertEqual(observed[0]['messages'][-1]['content'], PLAN_REQUEST)
        self.assertEqual(observed[1]['messages'][-1]['content'], EXECUTE_REQUEST)
        self.assertTrue(observed[1]['tools'])
        self.assertEqual([m['role'] for m in observed[2]['messages']][-2:], ['assistant', 'tool'])
        self.assertEqual((result['model_calls'], result['tool_calls']), (3, 1))
        self.assertEqual([e['phase'] for e in harness.session(sid)['events'] if e['type'] == 'model'],
                         ['plan', 'execute', 'execute'])
        archive = harness.history_get(sid)['messages']
        self.assertEqual([(m['role'], m['text']) for m in archive],
                         [('user', 'real user request'), ('assistant', 'completed')])

    def test_planning_turn_cannot_execute_tools_or_accept_empty_plan(self):
        for response in (tool(), answer('   ')):
            with self.subTest(response=response):
                harness, sid = self.harness(lambda *a, **kw: response, 'plan-execute')
                result = self.complete(harness, sid)
                self.assertEqual((result['outcome'], result['error']['kind']), ('error', 'validation'))
                self.assertEqual(result['tool_calls'], 0)
                self.assertFalse(self.operations)

    def test_verification_candidate_is_not_final_until_successful_tool_then_final(self):
        observed = []
        responses = iter([answer('provisional'), tool(), answer('verified final')])
        harness = None
        def model(op, **args):
            observed.append(copy.deepcopy(args))
            self.assertEqual(harness.collect(sid)['results'], [])
            return next(responses)
        harness, sid = self.harness(model, 'verify-final')
        result = self.complete(harness, sid)
        self.assertEqual(observed[1]['messages'][-1]['content'], VERIFY_REQUEST)
        self.assertEqual([e['phase'] for e in harness.session(sid)['events'] if e['type'] == 'model'],
                         ['execute', 'verify', 'verify'])
        self.assertEqual((result['text'], result['model_calls'], result['tool_calls']), ('verified final', 3, 1))
        self.assertEqual([m['text'] for m in harness.history_get(sid)['messages']],
                         ['real user request', 'verified final'])

    def test_successful_tools_before_gate_do_not_satisfy_verification(self):
        responses = iter([tool(), answer('candidate'), answer('unchecked final')])
        harness, sid = self.harness(lambda *a, **kw: next(responses), 'verify-final')
        result = self.complete(harness, sid)
        self.assertEqual((result['outcome'], result['error']['kind']), ('error', 'validation'))
        self.assertEqual((result['model_calls'], result['tool_calls']), (3, 1))

    def test_failed_verification_tool_does_not_satisfy_gate_but_can_be_corrected(self):
        for corrected in (False, True):
            with self.subTest(corrected=corrected):
                responses = [answer('candidate'), tool()]
                if corrected:
                    responses.append(tool())
                responses.append(answer('final'))
                responses = iter(responses)
                harness, sid = self.harness(lambda *a, **kw: next(responses), 'verify-final')
                attempts = []
                def sandbox(op, **args):
                    if op != 'exec':
                        return {}
                    attempts.append(True)
                    return ({'error': {'kind': 'command', 'message': 'failed'}, 'exit_code': 1}
                            if len(attempts) == 1 else {'error': None, 'exit_code': 0})
                harness.sandbox = sandbox
                result = self.complete(harness, sid)
                self.assertEqual(result['outcome'], 'success' if corrected else 'error')
                self.assertEqual(result['tool_calls'], 2 if corrected else 1)

    def test_all_phases_share_exactly_sixteen_model_calls_and_same_tool_limits(self):
        for policy in ('baseline', 'plan-execute', 'verify-final'):
            with self.subTest(policy=policy):
                calls = []
                def model(op, **args):
                    calls.append(True)
                    if len(calls) == 1 and policy != 'baseline':
                        return answer('plan or candidate')
                    return tool()
                harness, sid = self.harness(model, policy, max_steps=16)
                result = self.complete(harness, sid)
                self.assertEqual(result['error']['kind'], 'step_limit')
                self.assertEqual((len(calls), result['model_calls']), (16, 16))
                self.assertEqual(result['tool_calls'], 16 if policy == 'baseline' else 15)
                self.assertTrue(all(0 < operation['timeout_s'] <= 30 for operation in self.operations))

    def test_failed_model_request_is_counted_without_successful_model_event(self):
        def model(*args, **kwargs):
            raise Fault('model', 'provider unavailable', 502)
        harness, sid = self.harness(model)
        result = self.complete(harness, sid)
        self.assertEqual((result['outcome'], result['model_calls'], result['tool_calls']), ('error', 1, 0))
        self.assertFalse(any(e['type'] == 'model' for e in harness.session(sid)['events']))

    def test_policy_phases_cannot_bypass_run_deadline(self):
        for policy in ('baseline', 'plan-execute', 'verify-final'):
            with self.subTest(policy=policy):
                def model(*args, **kwargs):
                    harness.session(sid)['current']['started'] -= 1000
                    return answer('too late')
                harness, sid = self.harness(model, policy)
                result = self.complete(harness, sid)
                self.assertEqual((result['outcome'], result['error']['kind']), ('error', 'timeout'))
                self.assertEqual((result['model_calls'], result['tool_calls']), (1, 0))

    def test_cancel_during_any_policy_model_call_has_only_one_terminal(self):
        for policy in ('baseline', 'plan-execute', 'verify-final'):
            with self.subTest(policy=policy):
                entered, resume = threading.Event(), threading.Event()
                def model(*args, **kwargs):
                    entered.set()
                    if not resume.wait(3):
                        raise AssertionError('cancel test synchronization timeout')
                    return tool()
                harness, sid = self.harness(model, policy)
                harness.message(sid, 'message', 'real user request')
                try:
                    self.assertTrue(entered.wait(3))
                    harness.cancel(sid)
                    result = harness.collect(sid)['results']
                    self.assertEqual(len(result), 1)
                    self.assertEqual((result[0]['outcome'], result[0]['model_calls'], result[0]['tool_calls']),
                                     ('cancelled', 1, 0))
                finally:
                    resume.set()
                    harness.session(sid)['current']['thread'].join(3)
                self.assertEqual(len(harness.collect(sid)['results']), 1)
                self.assertFalse(self.operations)
