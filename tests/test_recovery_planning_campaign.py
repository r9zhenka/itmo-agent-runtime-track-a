"""Offline recovery contracts; synthetic public metadata, no measured outcomes."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from external_benchmarks.campaign import BudgetExceeded, CampaignError, UnsafeResume, fingerprint
from external_benchmarks.full_planning_campaign import FullPlanningCampaign, MODEL
from external_benchmarks.planning_campaign import BAF_IDS, MODES, PlanningCampaign
from external_benchmarks import recovery_planning_campaign as recovery


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def inputs():
    pilot_bases = {'B4.2', 'B6.1', 'B6.2', 'B6.3', 'B7.2', 'B7.3', 'B8.2', 'B9.2', 'C1', 'C2', 'C3', 'C4'}
    order = sorted(BAF_IDS, key=lambda name: (sha('planning-full-ab-v1:42:baf:'+name), name))
    full = [f'{base}@{n}' for base in order for n in range(1, 4)]
    reused = [key for key in full if key.rsplit('@', 1)[0] in pilot_bases]
    paths = {'runtime/core.py', 'baf/checker.py', *recovery.CHANGED_FILES}
    paths.update(f'runtime/synthetic_{n:03}.py' for n in range(102))
    sources = {name: sha(name) for name in sorted(paths)}
    fixtures = {base: {'prompt_sha256': sha(base)} for base in sorted(BAF_IDS)}
    profile = {'image_id': 'sha256:'+'c'*64, 'compose_project': 'project-a-cp1', 'service': 'llm-proxy',
               'container_id': recovery.OLD_CID, 'health': 'ok', 'mode': 'live', 'model': MODEL,
               'base_parameters': {'max_tokens': 2048, 'temperature': None},
               'applied_parameters': {'max_tokens': 4096, 'temperature': 0}, 'ephemeral_model_proxy': True,
               'server_extra_sha256': 'd'*64, 'applied_extra_sha256': 'e'*64}
    compat = {'scope': 'synthetic historical metadata, not an actual campaign'}
    pilot = {'archive_root': 'docs/evidence/planning-v2/baf', 'manifest_fingerprint': 'a'*64,
             'manifest_sha256': 'b'*64, 'journal_sha256': 'c'*64, 'summary_sha256': 'd'*64,
             'export_sha256': 'e'*64, 'audit_sha256': 'f'*64, 'task_ids': reused,
             'charged_tokens': 2_345_848, 'known_tokens': 2_215_848, 'held_tokens': 130_000,
             'unknown_calls': 1, 'model_calls': 598, 'compatibility': compat, 'compatibility_sha256': fingerprint(compat)}
    settings = {'benchmark': 'baf', 'repeats': 3, 'full_task_ids': full, 'reuse_task_ids': reused,
                'initial_total_token_budget': 9_000_000, 'reused_charge_tokens': 2_345_848, 'reuse_refs': [pilot],
                'generation': {'temperature': 0, 'max_tokens': 4096}, 'agent_max_steps': 16,
                'agent_run_timeout_s': 600, 'parallel': 1, 'call_reservation': 130000, 'max_request_bytes': 100000,
                'source_sha256': sources, 'source_fingerprint': fingerprint(sources), 'fixtures': fixtures,
                'fixture_fingerprint': fingerprint(fixtures), 'checker_source_sha256': {'baf/checker.py': sources['baf/checker.py']},
                'checker_fingerprint': fingerprint({'baf/checker.py': sources['baf/checker.py']}),
                'model_proxy': profile, 'sandbox_image': 'sha256:'+'1'*64, 'grader_image': 'sha256:'+'2'*64,
                'sandbox_profile': {'user': '1000:1000', 'network': 'none', 'readonly': True},
                'grader_profile': {'user': '1000:1000', 'network': 'none', 'readonly': True},
                'controller_python': '3.14.10', 'controller_system': 'Linux', 'controller_kernel': 'synthetic',
                'controller_architecture': 'x86_64', 'guard_profile': 'experiment-label-deadline-parent-pipe-v1',
                'dataset_version': 'source-pinned-baf', 'evalplus_version': None,
                'base_task_order': [base for base in order if base not in pilot_bases]}
    parent = FullPlanningCampaign.validate_manifest({'campaign_id': 'synthetic-parent', 'phase': 'planning-full-ab-v1',
                'task_ids': [key for key in full if key not in reused], 'modes': list(MODES), 'seed': 42,
                'model': MODEL, 'dataset_sha256': fingerprint(fixtures), 'settings': settings, 'token_budget': 6_654_152})
    current = copy.deepcopy(settings)
    for name in recovery.CHANGED_FILES:
        current['source_sha256'][name] = sha(name+' RECOVERY')
    for name in recovery.ADDED_FILES:
        current['source_sha256'][name] = sha(name)
    current['source_fingerprint'] = fingerprint(current['source_sha256'])
    current['model_proxy']['container_id'] = recovery.NEW_CID
    return parent, current


def result(success=True):
    return {'generation_success': success, 'cleanup_ok': True, 'outcome': 'success' if success else 'error'}


class RecoveryCampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)/'recovery'
        self.parent, self.current = inputs()
        # Production pins the real parent; these synthetic tests replace only that
        # trust anchor, never claim to be an attestation of paid/real archives.
        anchor = patch.object(recovery, 'PARENT_FINGERPRINT', self.parent['manifest_fingerprint'])
        anchor.start(); self.addCleanup(anchor.stop)
        schedule = recovery._parent_schedule(self.parent)
        compat = recovery.recovery_compatibility(self.parent, self.current)
        pilot = copy.deepcopy(self.parent['settings']['reuse_refs'][0])
        pilot.update(kind='pilot', phase='planning-ab-v1', compatibility=compat, compatibility_sha256=fingerprint(compat))
        stop = {'kind': 'stop100', 'phase': 'planning-full-ab-v1', 'archive_root': 'docs/evidence/planning-recovery/stop100',
                'manifest_fingerprint': self.parent['manifest_fingerprint'], **recovery.STOP_SEALS,
                'task_ids': list(dict.fromkeys(row['key'] for row in schedule[:100])),
                'charged_tokens': 2_169_502, 'known_tokens': 2_039_502, 'held_tokens': 130_000,
                'unknown_calls': 1, 'model_calls': 740, 'compatibility': compat, 'compatibility_sha256': fingerprint(compat)}
        pref = {'archive_root': stop['archive_root'], 'manifest_fingerprint': stop['manifest_fingerprint'],
                'manifest_sha256': stop['manifest_sha256'], 'journal_sha256': stop['journal_sha256'],
                'audit_sha256': stop['audit_sha256'], 'schedule_sha256': fingerprint(schedule)}
        self.binding = {'parent_ref': pref, 'reuse_refs': [pilot, stop]}
        self.manifest = recovery.make_manifest(self.parent, self.current, self.binding, campaign_id='synthetic-recovery')

    def finish(self, campaign, handle, success=True):
        campaign.finish(handle, result(success), '{"format":"workspace-v1","files":{}}' if success else None)
        campaign.record_grade(handle, {'passed': success})

    def test_exact_tail_first_policy_repeat_and_no_imported_costs(self):
        expected = [(r['mode'], r['key']) for r in recovery._parent_schedule(self.parent)[100:]]
        self.assertEqual(recovery.recovery_schedule(self.manifest), expected)
        self.assertEqual(expected[:2], [('plan-execute', 'B8.3@3'), ('plan-execute-v2', 'B8.3@3')])
        self.assertEqual(len(expected), 62)
        self.assertEqual(len(self.manifest['task_ids']), 31)
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            self.assertEqual(campaign.events, [])
            self.assertEqual(campaign.budget()['charged_tokens'], 0)
            self.assertEqual(campaign.budget()['held_tokens'], 0)
            s = campaign.summary()
            self.assertEqual((s['planned_solutions'], s['reused_solutions'], s['full_planned_solutions']), (62, 172, 234))
            self.assertEqual(s['combined_charged_tokens'], 4_515_350)
            self.assertEqual(s['historical_held_tokens'], 260_000)
            self.assertEqual(s['combined_effective_token_budget'], 9_000_000)
            self.assertFalse(hasattr(campaign, 'grant_budget'))

    def test_allocated_cap_is_current_native_and_stale_or_raised_metadata_is_rejected(self):
        for stale in (6_654_152, 9_000_000):
            current = copy.deepcopy(self.current); current['allocated_experiment_cap'] = stale
            manifest = recovery.make_manifest(self.parent, current, self.binding, campaign_id='synthetic-cap')
            self.assertEqual(manifest['settings']['allocated_experiment_cap'], 4_484_650)
            self.assertEqual(manifest['token_budget'], 4_484_650)
            manifest.pop('manifest_fingerprint'); manifest['settings']['allocated_experiment_cap'] = stale
            with self.subTest(stale=stale), self.assertRaises(CampaignError): recovery.validate_manifest(manifest)

    def test_settings_and_sealed_inputs_detached_immutable_and_self_hashed(self):
        before = copy.deepcopy(self.manifest)
        self.parent['settings']['model_proxy']['container_id'] = '0'*64
        self.current['generation']['max_tokens'] = 1
        self.binding['reuse_refs'][1]['held_tokens'] = 0
        self.assertEqual(recovery.validate_manifest(self.manifest), before)
        self.manifest['settings']['parent_ref']['audit_sha256'] = '0'*64
        with self.assertRaises(CampaignError): recovery.validate_manifest(self.manifest)

    def test_invalid_tail_profiles_sources_references_and_caps_rejected(self):
        mutations = [lambda m:m.update(token_budget=6_654_152), lambda m:m.update(seed=True),
            lambda m:m.update(phase='planning-full-ab-v1'), lambda m:m['task_ids'].reverse(),
            lambda m:m['task_ids'].__setitem__(0, 'B8.3@1'),
            lambda m:m['settings']['recovery_schedule'].reverse(),
            lambda m:m['settings']['recovery_schedule'][0].update(mode='plan-execute-v2'),
            lambda m:m['settings']['model_proxy'].update(container_id=recovery.OLD_CID),
            lambda m:m['settings']['model_proxy']['applied_parameters'].update(max_tokens=8192),
            lambda m:m['settings'].update(agent_max_steps=17), lambda m:m['settings'].update(parallel=2),
            lambda m:m['settings'].update(reused_charge_tokens=4_385_350),
            lambda m:m['settings']['reuse_refs'][1].update(held_tokens=0),
            lambda m:m['settings']['reuse_refs'][1].update(journal_sha256='0'*64),
            lambda m:m['settings']['parent_ref'].update(schedule_sha256='0'*64),
            lambda m:m['settings']['source_sha256'].update({'runtime/core.py': '0'*64}),
            lambda m:m['settings']['source_sha256'].update({'scripts/unapproved.py': '0'*64}),
            lambda m:m['settings']['reuse_refs'][1].update(archive_root='../escape')]
        for mutate in mutations:
            m = copy.deepcopy(self.manifest); m.pop('manifest_fingerprint'); mutate(m)
            with self.subTest(mutate=mutate), self.assertRaises(CampaignError): recovery.validate_manifest(m)

    def test_stop_metadata_cannot_be_resealed_under_a_new_manifest_hash(self):
        for name in recovery.STOP_SEALS:
            value = copy.deepcopy(self.manifest); value.pop('manifest_fingerprint')
            value['settings']['reuse_refs'][1][name] = '0'*64
            if name in value['settings']['parent_ref']:
                value['settings']['parent_ref'][name] = '0'*64
            with self.subTest(name=name), self.assertRaisesRegex(CampaignError, 'Stop archive seals'):
                recovery.validate_manifest(value)

    def test_in_order_admission_failure_retained_and_reopen_never_retries(self):
        order = recovery.recovery_schedule(self.manifest)
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            with self.assertRaises(CampaignError): campaign.begin(*order[1])
            h = campaign.begin(*order[0])
            with self.assertRaises(UnsafeResume): campaign.begin(*order[1])
            t = campaign.begin_call(h, 130000); campaign.finish_call(t, None)
            with self.assertRaises(UnsafeResume): campaign.begin_call(h, 130000)
            self.finish(campaign, h, False)
            prefix = (self.root/'events.jsonl').read_bytes()
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            campaign.assert_safe_to_continue()
            with self.assertRaises(CampaignError): campaign.begin(*order[0])
            h = campaign.begin(*order[1]); t = campaign.begin_call(h, 130000)
            campaign.finish_call(t, {'total_tokens': 17, 'complete': True}); self.finish(campaign, h)
            self.assertEqual(campaign.budget()['charged_tokens'], 130017)
            self.assertEqual(campaign.budget()['unknown_calls'], 1)
            self.assertTrue((self.root/'events.jsonl').read_bytes().startswith(prefix))
            self.assertEqual(campaign.summary()['modes']['plan-execute']['passed'], 0)
            self.assertEqual(campaign.summary()['modes']['plan-execute']['planned'], 31)

    def test_hard_remaining_cap_and_unknown_reservations_survive_reopen(self):
        order = recovery.recovery_schedule(self.manifest)
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            for slot in order[:34]:
                h = campaign.begin(*slot); t = campaign.begin_call(h, 130000)
                campaign.finish_call(t, None); self.finish(campaign, h, False)
            h = campaign.begin(*order[34])
            with self.assertRaises(BudgetExceeded): campaign.begin_call(h, 130000)
            self.finish(campaign, h, False)
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            self.assertEqual(campaign.budget()['token_budget'], 4_484_650)
            self.assertEqual(campaign.budget()['charged_tokens'], 4_420_000)
            self.assertEqual(campaign.budget()['held_tokens'], 4_420_000)
            self.assertEqual(campaign.summary()['combined_charged_tokens'], 8_935_350)
            self.assertEqual(len(campaign.remaining()), 27)
            with self.assertRaises(CampaignError): campaign._append('budget_granted', new_cap=9_000_000)

    def test_orphan_and_ambiguous_fsync_block_all_new_work(self):
        order = recovery.recovery_schedule(self.manifest)
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            h = campaign.begin(*order[0]); campaign.begin_call(h, 130000)
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            with self.assertRaises(UnsafeResume): campaign.assert_safe_to_continue()
            with self.assertRaises(UnsafeResume): campaign.begin(*order[1])
            self.assertEqual(campaign.budget()['held_tokens'], 130000)
        other = Path(self.tmp.name)/'fsync'
        with recovery.RecoveryPlanningCampaign(other, self.manifest) as campaign:
            with patch('external_benchmarks.campaign.os.fsync', side_effect=OSError('synthetic disk failure')):
                with self.assertRaises(OSError): campaign.begin(*order[0])
            self.assertTrue(campaign.closed)
        with recovery.RecoveryPlanningCampaign(other, self.manifest) as campaign:
            with self.assertRaises(UnsafeResume): campaign.assert_safe_to_continue()

    def test_runtime_verifier_rejects_unindexed_execution_source_before_evidence(self):
        source = Path(self.tmp.name)/'source'; source.mkdir()
        for name in ('runtime', 'client', 'baf', 'external_benchmarks', 'scripts', 'contracts'):
            (source/name).mkdir()
        for name in self.current['source_sha256']:
            p = source/name; p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(name+' RECOVERY' if name in recovery.CHANGED_FILES else name)
        (source/'runtime/unfrozen.py').write_text('unexpected')
        with self.assertRaisesRegex(CampaignError, 'inventory changed'):
            recovery.verify_sealed_refs(self.manifest, source)
        (source/'runtime/unfrozen.py').unlink(); (source/'runtime/core.py').write_text('changed')
        with self.assertRaisesRegex(CampaignError, 'source differs'):
            recovery.verify_sealed_refs(self.manifest, source)

    def test_safe_reader_rejects_escape_symlink_and_hardlink(self):
        root = Path(self.tmp.name)/'data'; root.mkdir(); (root/'ok').write_text('public')
        self.assertEqual(recovery._read(root, 'ok'), b'public')
        for name in ('../outside', '/outside', 'docs/.env/key', 'a\\b'):
            with self.subTest(name=name), self.assertRaises(CampaignError): recovery._read(root, name)
        (root/'link').symlink_to(root/'ok')
        with self.assertRaises(CampaignError): recovery._read(root, 'link')
        import os
        os.link(root/'ok', root/'hard')
        with self.assertRaises(CampaignError): recovery._read(root, 'hard')

    def test_replay_rejects_reordered_slot_even_with_valid_hash_chain(self):
        order = recovery.recovery_schedule(self.manifest)
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            h = campaign.begin(*order[0]); self.finish(campaign, h, False)
        path = self.root/'events.jsonl'
        events = [json.loads(line) for line in path.read_text().splitlines()]
        events[0].update(mode=order[1][0], task=order[1][1])
        for i, event in enumerate(events):
            event.pop('event_fingerprint'); event['previous'] = events[i-1]['event_fingerprint'] if i else None
            event['event_fingerprint'] = fingerprint(event)
        path.write_text(''.join(json.dumps(event)+'\n' for event in events))
        with self.assertRaisesRegex(CampaignError, 'sequential tail'):
            recovery.RecoveryPlanningCampaign(self.root, self.manifest)

    def test_call_reservation_and_sixteen_call_bound_are_durable(self):
        with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
            h = campaign.begin(*recovery.recovery_schedule(self.manifest)[0])
            prefix = (self.root/'events.jsonl').read_bytes()
            with self.assertRaises(CampaignError): campaign.begin_call(h, 1)
            self.assertEqual((self.root/'events.jsonl').read_bytes(), prefix)
            for _ in range(16):
                t = campaign.begin_call(h, 130000); campaign.finish_call(t, {'total_tokens': 1, 'complete': True})
            prefix = (self.root/'events.jsonl').read_bytes()
            with self.assertRaises(CampaignError): campaign.begin_call(h, 130000)
            self.assertEqual((self.root/'events.jsonl').read_bytes(), prefix)
            self.assertEqual(campaign.budget()['charged_tokens'], 16)
            self.finish(campaign, h, False)

    def test_legacy_validators_not_relaxed_and_no_external_commands(self):
        for cls in (PlanningCampaign, FullPlanningCampaign):
            with self.assertRaises(CampaignError): cls.validate_manifest(self.manifest)
        with patch('subprocess.run', side_effect=AssertionError('No external execution permitted')):
            with recovery.RecoveryPlanningCampaign(self.root, self.manifest) as campaign:
                h = campaign.begin(*recovery.recovery_schedule(self.manifest)[0]); self.finish(campaign, h, False)
                self.assertEqual(campaign.summary()['planned_solutions'], 62)


if __name__ == '__main__': unittest.main()
