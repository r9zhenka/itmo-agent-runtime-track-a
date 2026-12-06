"""Reuse provenance, profile parity and readonly bounds; no provider or Docker."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from external_benchmarks import planning_reuse as reuse
from external_benchmarks.campaign import CampaignError


class PlanningReuseTests(unittest.TestCase):
    def profiles(self):
        value={'source_sha256':{'runtime/harness.py':'a'*64,'scripts/planning_experiment.py':'b'*64},
               'sandbox_image':'sha256:'+'c'*64,'grader_image':'sha256:'+'d'*64,
               'sandbox_profile':{'network':'none','memory':256},'grader_profile':{'network':'none'},
               'controller_python':'3.14.10','controller_system':'Linux','controller_kernel':'pinned-kernel',
               'controller_architecture':'x86_64','fixtures':{'B4.2':{'prompt_sha256':'e'*64}}}
        value['fixture_fingerprint']=reuse.fingerprint(value['fixtures'])
        value['model_proxy']={name:'fixed' for name in reuse.MODEL_FIELDS}
        value['model_proxy'].update(health='ok',mode='live',container_id='old',
            applied_parameters={'temperature':0,'max_tokens':4096})
        return value

    def test_unchanged_profiles_and_different_proxy_container_keep_explicit_provenance(self):
        before=self.profiles();current=copy.deepcopy(before);current['model_proxy']['container_id']='new'
        report=reuse._compatibility(before,current)
        self.assertEqual(report['protected_source_files'],1)
        self.assertEqual(report['previous_proxy_container_id'],'old')
        self.assertEqual(report['current_proxy_container_id'],'new')

    def test_only_collector_changes_and_named_new_modules_are_allowed(self):
        before=self.profiles();current=copy.deepcopy(before)
        current['source_sha256']['scripts/planning_experiment.py']='f'*64
        current['source_sha256']['scripts/full_planning_experiment.py']='1'*64
        report=reuse._compatibility(before,current)
        self.assertIn('scripts/planning_experiment.py',report['collector_changes'])
        self.assertIn('scripts/full_planning_experiment.py',report['added_source_files'])
        current['source_sha256']['runtime/alternate.py']='2'*64
        with self.assertRaises(CampaignError):reuse._compatibility(before,current)

    def test_runtime_model_checker_environment_and_fixture_drift_refuse_reuse(self):
        before=self.profiles()
        mutations=[lambda x:x['source_sha256'].__setitem__('runtime/harness.py','z'*64),
                   lambda x:x.__setitem__('sandbox_image','different'),
                   lambda x:x['grader_profile'].__setitem__('network','bridge'),
                   lambda x:x['model_proxy']['applied_parameters'].__setitem__('max_tokens',8192),
                   lambda x:x.__setitem__('controller_python','3.12.10'),
                   lambda x:x['fixtures']['B4.2'].__setitem__('prompt_sha256','0'*64)]
        for mutate in mutations:
            current=copy.deepcopy(before);mutate(current)
            with self.subTest(current=current),self.assertRaises(CampaignError):
                reuse._compatibility(before,current)

    def test_unsafe_paths_links_special_files_and_bounds_are_rejected(self):
        for value in ('../x','/tmp/x','a//b','.env','a/.git/x','a\\b',chr(0)):
            with self.subTest(value=value),self.assertRaises(CampaignError):reuse.safe_relative(value)
        with tempfile.TemporaryDirectory() as directory,patch.object(reuse,'ROOT',Path(directory)):
            root=Path(directory);source=root/'regular';source.write_bytes(b'example')
            (root/'link').symlink_to(source)
            with self.assertRaises(CampaignError):reuse.read(root/'link')
            os.link(source,root/'hard')
            with self.assertRaises(CampaignError):reuse.read(source)
            os.mkfifo(root/'fifo')
            with self.assertRaises(CampaignError):reuse.read(root/'fifo')
            fresh=root/'fresh';fresh.write_bytes(b'0123456789')
            with patch.object(reuse,'MAX_BYTES',9),self.assertRaises(CampaignError):reuse.read(fresh)

    def test_unknown_archive_or_mutated_seal_never_falls_back_to_unverified_summary(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(reuse,'ROOT',Path(directory)):
            root=Path(directory);archive=root/'docs/evidence/planning-v2/baf';archive.mkdir(parents=True)
            for path in (archive/'manifest.json',archive/'events.jsonl',archive/'summary.json',
                         archive.parent/'export-baf.json',archive.parent/'audit-baf-final.json'):
                path.write_text('{}')
            with self.assertRaisesRegex(CampaignError,'seal mismatch'):
                reuse.build_reuse('baf',archive,{},[])
            with self.assertRaises(CampaignError):reuse.build_reuse('baf',root/'foreign',{},[])

    def test_committed_baf_evidence_retains_failed_run_and_unknown_reservation(self):
        archive=reuse.ROOT/'docs/evidence/planning-v2/baf'
        old=json.loads((archive/'manifest.json').read_text())
        # The successful historical fixture is the sealed, UNCHANGED source
        # metadata. Current recovery source109 is a different permitted phase,
        # not an expansion of the old full-extension reuse allowlist.
        unchanged=copy.deepcopy(old['settings'])
        compatibility=reuse._compatibility(old['settings'],unchanged)
        self.assertEqual(compatibility['collector_changes'],{})
        self.assertEqual(compatibility['added_source_files'],{})
        metadata={'manifest_sha256':archive/'manifest.json',
                  'journal_sha256':archive/'events.jsonl','summary_sha256':archive/'summary.json',
                  'export_sha256':archive.parent/'export-baf.json','audit_sha256':archive.parent/'audit-baf-final.json'}
        self.assertEqual({name:hashlib.sha256(reuse.read(path)).hexdigest() for name,path in metadata.items()},
                         reuse.PILOT_SEALS['baf'])
        exported=json.loads((archive.parent/'export-baf.json').read_text())
        for item in exported['file_index']:
            raw=reuse.read(archive/reuse.safe_relative(item['path']))
            self.assertEqual((len(raw),hashlib.sha256(raw).hexdigest()),(item['bytes'],item['sha256']))
        summary=json.loads((archive/'summary.json').read_text())
        audit=json.loads((archive.parent/'audit-baf-final.json').read_text())
        self.assertEqual(summary['budget'],audit['budget'])
        self.assertEqual(summary['budget']['charged_tokens'],2345848)
        self.assertEqual(summary['budget']['held_tokens'],130000)
        self.assertEqual(summary['budget']['unknown_calls'],1)
        self.assertEqual(len(old['task_ids']),36)
        failed=[a for a in summary['attempts'] if not a['result']['generation_success']]
        self.assertEqual([(a['key'],a['mode']) for a in failed],[('C3@2','plan-execute')])
        self.assertTrue(failed[0]['grade']['passed'])

        paths=[]
        for package in ('runtime','client','baf','external_benchmarks','scripts'):
            paths.extend((reuse.ROOT/package).rglob('*.py'))
        paths.extend((reuse.ROOT/'contracts').glob('*.json'))
        paths.extend(reuse.ROOT.glob('*Dockerfile'))
        paths.extend(reuse.ROOT.glob('*compose*.yml'));paths.extend(reuse.ROOT.glob('*compose*.yaml'))
        current=copy.deepcopy(old['settings'])
        current['source_sha256']={p.relative_to(reuse.ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
        self.assertEqual(len(current['source_sha256']),109)
        with self.assertRaisesRegex(CampaignError,'unapproved new execution source'):
            reuse.build_reuse('baf',archive,current,old['task_ids'])


if __name__=='__main__':unittest.main()
