"""Experiment-scoped deadline and process-loss cleanup; no live model."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from external_benchmarks.experiment_guard import GuardedDocker, reap_once, read_manifest, PROFILE
from external_benchmarks.planning_campaign import PlanningCampaign
from external_benchmarks.campaign import CampaignError
from runtime.common import Fault


FP = 'a' * 64
IMAGE = 'sha256:' + 'b' * 64


def row(identifier, experiment=FP, guard='v1', deadline='120'):
    return {'Id': identifier, 'Labels': {'project-a.experiment': experiment,
            'project-a.guard': guard, 'project-a.deadline': deadline}}


class ExperimentGuardTests(unittest.TestCase):
    def test_guard_accepts_legacy_manifest_and_rejects_hash_and_unknown_phase_drift(self):
        value=PlanningCampaign.validate_manifest({'campaign_id':'legacy-guard','phase':'planning-ab-v1',
            'task_ids':['B6.1@1'],'modes':['plan-execute','plan-execute-v2'],'seed':42,
            'model':'synthetic','dataset_sha256':'a'*64,'settings':{'benchmark':'baf','repeats':1,
            'guard_profile':PROFILE},'token_budget':1000})
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);path=root/'manifest.json';path.write_text(json.dumps(value))
            self.assertEqual(read_manifest(root),value)
            value['token_budget']=1001;path.write_text(json.dumps(value))
            with self.assertRaises(CampaignError):read_manifest(root)
            value.pop('manifest_fingerprint');value['phase']='unknown';path.write_text(json.dumps(value))
            with self.assertRaises(CampaignError):read_manifest(root)

    def test_deadline_reaper_ignores_other_experiments_and_lookalike_labels(self):
        engine = Mock()
        engine.request.return_value = [row('expired'), row('running', deadline='200'),
                                       row('foreign', experiment='c' * 64), row('lookalike', guard='no')]
        removed = reap_once(engine, FP, now=150)
        self.assertEqual(removed, [{'type': 'experiment_reaped', 'container': 'expired', 'reason': 'deadline'}])
        engine.remove.assert_called_once_with('expired')

    def test_parent_loss_removes_only_owned_container_even_before_deadline(self):
        engine = Mock()
        engine.request.return_value = [row('owned', deadline='200'), row('foreign', experiment='d' * 64)]
        removed = reap_once(engine, FP, parent_lost=True, now=150)
        self.assertEqual(removed[0]['reason'], 'controller_closed')
        engine.remove.assert_called_once_with('owned')

    def test_invalid_unbounded_and_nonfinite_deadlines_are_reaped(self):
        engine = Mock()
        engine.request.return_value = [row('nan', deadline='nan'), row('unbounded', deadline='999999'),
                                       row('bad', deadline='invalid')]
        self.assertEqual({r['container'] for r in reap_once(engine, FP, now=150)}, {'nan', 'unbounded', 'bad'})

    def test_config_is_detached_pinned_and_guarded_without_modifying_resource_profile(self):
        backend = Mock()
        backend.request.return_value = {'Id': 'container'}
        health = Mock()
        engine = GuardedDocker(backend, FP, [IMAGE], health)
        config = {'Image': IMAGE, 'Labels': {'project-a.instance': 'test'},
                  'HostConfig': {'NetworkMode': 'none', 'ReadonlyRootfs': True}}
        original = copy.deepcopy(config)
        with patch('external_benchmarks.experiment_guard.time.time', return_value=100):
            self.assertEqual(engine.create(config), 'container')
        self.assertEqual(config, original)
        health.assert_called_once_with()
        actual = backend.request.call_args.args[2]
        self.assertEqual(actual['HostConfig'], original['HostConfig'])
        self.assertEqual(actual['Labels']['project-a.experiment'], FP)
        self.assertEqual(float(actual['Labels']['project-a.deadline']), 230)

    def test_orphan_guard_cannot_remove_new_batch_of_same_experiment(self):
        engine = Mock()
        old, new = row("old", deadline="200"), row("new", deadline="200")
        old["Labels"]["project-a.experiment.guard"] = "1" * 32
        new["Labels"]["project-a.experiment.guard"] = "2" * 32
        engine.request.return_value = [old, new]
        removed = reap_once(engine, FP, generation="1" * 32, parent_lost=True, now=150)
        self.assertEqual([r["container"] for r in removed], ["old"])
        engine.remove.assert_called_once_with("old")

    def test_ambiguous_create_prevents_clean_shutdown_shortcut(self):
        backend = Mock()
        backend.request.side_effect = Fault("sandbox", "Docker reply lost", 503)
        engine = GuardedDocker(backend, FP, [IMAGE])
        with self.assertRaises(Fault):
            engine.create({"Image": IMAGE})
        self.assertFalse(engine.settled_creates())
        self.assertEqual(engine.creates_inflight, 0)

    def test_wrong_image_owner_or_dead_guard_creates_no_container(self):
        for configuration in ({'Image': 'unpinned:latest'},
                              {'Image': IMAGE, 'Labels': {'project-a.experiment': 'd' * 64}}):
            backend = Mock()
            engine = GuardedDocker(backend, FP, [IMAGE])
            with self.assertRaises(Fault):
                engine.create(configuration)
            backend.request.assert_not_called()
        backend = Mock()
        engine = GuardedDocker(backend, FP, [IMAGE], Mock(side_effect=Fault('sandbox', 'Gone', 503)))
        with self.assertRaises(Fault):
            engine.create({'Image': IMAGE})
        backend.request.assert_not_called()


if __name__ == '__main__':
    unittest.main()
