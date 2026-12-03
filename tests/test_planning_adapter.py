"""Explicit trusted fixture engines only; no provider/Docker/candidate generation."""
import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from baf.cases import cases
from external_benchmarks.planning_adapter import (MAX_RAW_BYTES, generate_task, grade_task,
    restore_workspace, snapshot_workspace)
from tests.support import FixtureProcessEngine
from tests.test_harness_policies import answer, tool


def plan(revision, status):
    return tool('write_plan', {'revision': revision, 'items': [
        {'id': 'work', 'content': 'Read and write the requested port', 'status': status}]})


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.workspace = self.root / 'work'
        self.workspace.mkdir()

    def test_roundtrip_preserves_bytes_in_fresh_data_only_directory(self):
        (self.workspace / 'nested').mkdir()
        (self.workspace / 'nested' / 'данные.bin').write_bytes(b'\x00\xff\r\n')
        raw = snapshot_workspace(self.workspace)
        parsed = json.loads(raw)
        self.assertEqual(parsed['format'], 'workspace-v1')
        self.assertEqual(base64.b64decode(parsed['files']['nested/данные.bin']), b'\x00\xff\r\n')
        restored = restore_workspace(raw, self.root / 'restored')
        self.assertEqual((restored / 'nested' / 'данные.bin').read_bytes(), b'\x00\xff\r\n')
        with self.assertRaises(FileExistsError):
            restore_workspace(raw, restored)

    def test_root_rename_cannot_switch_file_reads_to_a_replacement_tree(self):
        (self.workspace / 'answer.txt').write_bytes(b'original tree')
        original_scandir = os.scandir
        swapped = False
        def swap_root(directory):
            nonlocal swapped
            scan = original_scandir(directory)
            if not swapped:
                swapped = True
                self.workspace.rename(self.root / 'original')
                self.workspace.mkdir()
                (self.workspace / 'answer.txt').write_bytes(b'replacement tree')
            return scan
        with patch('external_benchmarks.planning_adapter.os.scandir', side_effect=swap_root):
            artifact = snapshot_workspace(self.workspace)
        self.assertEqual(base64.b64decode(json.loads(artifact)['files']['answer.txt']), b'original tree')

    def test_links_special_files_git_and_env_fail_without_reading_them(self):
        for kind in ('symlink', 'directory-symlink', 'hardlink', 'fifo', '.git', '.env'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                work = root / 'work'
                work.mkdir()
                outside = root / 'outside'
                outside.write_text('must not be archived')
                if kind == 'symlink': (work / 'link').symlink_to(outside)
                elif kind == 'directory-symlink': (work / 'link').symlink_to(root, target_is_directory=True)
                elif kind == 'hardlink': os.link(outside, work / 'link')
                elif kind == 'fifo': os.mkfifo(work / 'pipe')
                else: (work / kind).mkdir()
                with self.assertRaises(ValueError): snapshot_workspace(work)

    def test_directory_entries_are_bounded_even_without_regular_files(self):
        (self.workspace / 'one').mkdir()
        (self.workspace / 'two').mkdir()
        with patch('external_benchmarks.planning_adapter.MAX_ENTRIES', 1):
            with self.assertRaisesRegex(ValueError, 'entry limit'):
                snapshot_workspace(self.workspace)

    def test_snapshot_bounds_and_restore_rejects_traversal_duplicates_or_collision(self):
        (self.workspace / 'big').write_bytes(b'a' * (MAX_RAW_BYTES + 1))
        with self.assertRaises(ValueError): snapshot_workspace(self.workspace)
        (self.workspace / 'big').unlink()
        for index in range(257): (self.workspace / str(index)).write_bytes(b'')
        with self.assertRaises(ValueError): snapshot_workspace(self.workspace)
        invalid = [
            '{"format":"workspace-v1","files":{"../outside":""}}',
            '{"format":"workspace-v1","files":{".env":""}}',
            '{"format":"workspace-v1","files":{"a":"","a/b":""}}',
            '{"format":"workspace-v1","files":{"a":"","a":""}}',
            '{"format":"workspace-v1","files":{"a":"!!!"}}',
        ]
        for number, artifact in enumerate(invalid):
            with self.subTest(artifact=artifact), self.assertRaises(ValueError):
                restore_workspace(artifact, self.root / f'bad-{number}')
            self.assertFalse((self.root / f'bad-{number}').exists())


class PlanningAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = FixtureProcessEngine()
        self.addCleanup(self.engine.close)
        self.case = cases()[0]

    def generate(self, policy='plan-execute-v2', model=None, **kwargs):
        responses = ([answer('Inspect, write, check')] if policy == 'plan-execute' else [])
        responses += [tool('ReadFile', {'path': 'config/app.yaml'})]
        if policy.endswith('v2'): responses += [plan(0, 'in_progress')]
        responses += [tool('WriteFile', {'path': 'answer.txt', 'content': '8137\n'}),
                      tool('ReadFile', {'path': 'answer.txt'})]
        if policy.endswith('v2'): responses += [plan(1, 'completed')]
        responses += [answer('Done')]
        queue = iter(responses)
        return generate_task(benchmark='baf', task=self.case, policy=policy,
            workspace=self.root / 'workspace', artifact_dir=self.root / 'artifacts',
            model=model or (lambda *a, **k: next(queue)), engine=self.engine,
            sandbox_image='trusted-fixture-only', **kwargs)

    def test_actual_harness_both_policies_cleanup_before_snapshot_then_independent_grade(self):
        for policy in ('plan-execute', 'plan-execute-v2'):
            with self.subTest(policy=policy), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                original = snapshot_workspace
                def after_cleanup(workspace):
                    self.assertFalse(self.engine.containers)
                    self.assertTrue(self.engine.created)
                    return original(workspace)
                with patch('external_benchmarks.planning_adapter.snapshot_workspace', side_effect=after_cleanup):
                    result, artifact = self.generate(policy)
                self.assertTrue(result['generation_success'], result)
                self.assertTrue(result['cleanup_ok'])
                self.assertEqual(result['policy'], policy)
                self.assertLessEqual(result['model_calls'], 16)
                self.assertTrue(result['instance'].startswith('planning-'))
                self.assertFalse(self.engine.containers)
                grade = grade_task(benchmark='baf', task=self.case, artifact_json=artifact,
                    events_path=result['events_path'], engine=self.engine,
                    sandbox_image='trusted-fixture-only', grader_image='unused')
                self.assertTrue(grade['passed'], grade)
                plan_record = json.loads(Path(result['plan_path']).read_text())['plan']
                self.assertEqual(plan_record is not None, policy.endswith('v2'))
                configs = self.engine.created
                self.assertTrue(all(config['HostConfig']['NetworkMode'] == 'none' for config in configs))

    def test_generation_never_invokes_a_grader_and_failed_run_may_return_snapshot(self):
        with patch('external_benchmarks.planning_adapter.HumanEvalGrader') as grader, patch(
                'external_benchmarks.planning_adapter.check') as checker:
            result, artifact = self.generate(model=lambda *a, **k: answer('Premature'))
        grader.assert_not_called()
        checker.assert_not_called()
        self.assertFalse(result['generation_success'])
        self.assertEqual(result['error_kind'], 'step_limit')
        self.assertTrue(result['cleanup_ok'])
        self.assertIsInstance(artifact, str)

    def test_unsafe_generated_artifact_fails_after_cleanup_and_is_not_graded(self):
        original = snapshot_workspace
        def unsafe(workspace):
            (Path(workspace) / 'escape').symlink_to('/not-read')
            return original(workspace)
        with patch('external_benchmarks.planning_adapter.snapshot_workspace', side_effect=unsafe):
            result, artifact = self.generate()
        self.assertFalse(result['generation_success'])
        self.assertTrue(result['cleanup_ok'])
        self.assertEqual(result['error_kind'], 'artifact')
        self.assertIsNone(artifact)

    def test_cleanup_failure_never_reads_candidate(self):
        original = self.engine.cleanup
        def cleanup(instance):
            original(instance)
            raise RuntimeError('simulated cleanup uncertainty')
        with patch.object(self.engine, 'cleanup', side_effect=cleanup), patch(
                'external_benchmarks.planning_adapter.snapshot_workspace') as snapshot:
            result, artifact = self.generate()
        snapshot.assert_not_called()
        self.assertFalse(result['cleanup_ok'])
        self.assertFalse(result['generation_success'])
        self.assertEqual(result['error_kind'], 'cleanup')
        self.assertIsNone(artifact)

    def test_foreign_git_worktree_source_path_is_rejected_before_any_model_call(self):
        repo = self.root / 'foreign'
        repo.mkdir()
        (repo / '.git').write_text('gitdir: fake-unused')
        model = Mock()
        with self.assertRaisesRegex(ValueError, 'protected source'):
            generate_task(benchmark='baf', task=self.case, policy='plan-execute',
                workspace=repo / 'runtime' / 'new', artifact_dir=self.root / 'artifacts',
                model=model, engine=self.engine, sandbox_image='unused')
        model.assert_not_called()

    def test_preflight_refuses_existing_workspace_and_source_locations_before_model(self):
        model = Mock()
        (self.root / 'workspace').mkdir()
        with self.assertRaises(ValueError): self.generate(model=model)
        model.assert_not_called()

    def test_humaneval_generation_only_uses_public_prompt_and_grade_only_saved_source(self):
        task = {'task_id': 'HumanEval/0', 'prompt': 'def identity(x):\n    """Return x."""\n',
                'entry_point': 'identity', 'canonical_solution': 'PRIVATE_ORACLE_MARKER',
                'base_input': ['PRIVATE_TEST_MARKER']}
        responses = iter([answer('plan'), tool('WriteFile', {'path': 'solution.py',
                           'content': 'def identity(x):\n    return x\n'}), answer('Done')])
        seen = []
        def model(op, **args):
            seen.append(json.dumps(args))
            return next(responses)
        result, artifact = generate_task(benchmark='humaneval', task=task, policy='plan-execute',
            workspace=self.root / 'work', artifact_dir=self.root / 'artifacts', model=model,
            engine=self.engine, sandbox_image='trusted-fixture-only')
        self.assertTrue(result['generation_success'], result)
        self.assertNotIn('PRIVATE_ORACLE_MARKER', ''.join(seen))
        self.assertNotIn('PRIVATE_TEST_MARKER', ''.join(seen))
        self.assertEqual(set(json.loads(artifact)['files']), {'solution.py'})
        with patch('external_benchmarks.planning_adapter.HumanEvalGrader') as grader:
            grader.return_value.grade.return_value = {'checker': 'evalplus', 'image_id': 'pinned',
                'dataset_sha256': 'pinned', 'results': [{'pass': True, 'base_pass': True, 'plus_pass': True}]}
            grade = grade_task(benchmark='humaneval', task=task, artifact_json=artifact,
                events_path=result['events_path'], engine=self.engine, sandbox_image='unused',
                grader_image='evalplus-pinned', dataset=self.root / 'official.jsonl')
        self.assertTrue(grade['passed'])
        grader.return_value.grade.assert_called_once_with(self.root / 'official.jsonl',
            [{'task_id': 'HumanEval/0', 'source': 'def identity(x):\n    return x\n'}], task_ids=['HumanEval/0'])
