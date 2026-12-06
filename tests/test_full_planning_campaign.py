"""Synthetic full/reuse/grant ledger checks; no model, Docker or old raw writes."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from external_benchmarks.campaign import (Campaign, CampaignError, BudgetExceeded, UnsafeResume,
                                          canonical, fingerprint)
from external_benchmarks.full_planning_campaign import (FullPlanningCampaign, INITIAL_TOTAL_CAPS,
                                                        MODEL, PHASE, validate_manifest)
from external_benchmarks.planning_campaign import BAF_IDS, MODES, PlanningCampaign


def manifest(benchmark='humaneval'):
    bases = sorted(BAF_IDS) if benchmark == 'baf' else [f'HumanEval/{n}' for n in range(164)]
    repeats = 3 if benchmark == 'baf' else 1
    full = [f'{base}@{n}' for base in bases for n in range(1,repeats+1)]
    reuse_count = 12 if benchmark == 'baf' else 20
    reused = [k for k in full if k.rsplit('@',1)[0] in bases[:reuse_count]]
    charge, known, held, unknown, calls = ((2345848,2215848,130000,1,598) if benchmark == 'baf'
                                          else (610218,610218,0,0,232))
    compatibility = {'scope':'synthetic compatibility metadata, not real acceptance'}
    ref = {'archive_root':f'docs/evidence/planning-v2/{benchmark}','manifest_fingerprint':'a'*64,
           'manifest_sha256':'b'*64,'journal_sha256':'c'*64,'summary_sha256':'d'*64,
           'export_sha256':'e'*64,'audit_sha256':'f'*64,'task_ids':list(reused),
           'charged_tokens':charge,'known_tokens':known,'held_tokens':held,'unknown_calls':unknown,'model_calls':calls,
           'compatibility':compatibility,'compatibility_sha256':fingerprint(compatibility)}
    sources = {'runtime/fixture.py':'b'*64}
    fixtures = {base:{'prompt_sha256':'c'*64} for base in bases}
    settings = {'benchmark':benchmark,'repeats':repeats,'full_task_ids':full,'reuse_task_ids':reused,
                'initial_total_token_budget':INITIAL_TOTAL_CAPS[benchmark],'reused_charge_tokens':charge,'reuse_refs':[ref],
                'generation':{'temperature':0,'max_tokens':4096},'agent_max_steps':16,'agent_run_timeout_s':600,
                'parallel':1,'call_reservation':130000,'max_request_bytes':100000,
                'source_sha256':sources,'source_fingerprint':fingerprint(sources),
                'fixtures':fixtures,'fixture_fingerprint':fingerprint(fixtures),
                'checker_source_sha256':sources,'checker_fingerprint':fingerprint(sources)}
    return {'campaign_id':'full-synthetic-'+benchmark,'phase':PHASE,'task_ids':[k for k in full if k not in reused],
            'modes':list(MODES),'seed':42,'model':MODEL,
            'dataset_sha256':fingerprint(fixtures) if benchmark=='baf' else '42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f',
            'settings':settings,'token_budget':INITIAL_TOTAL_CAPS[benchmark]-charge}


def result(success=True):
    return {'generation_success':success,'cleanup_ok':True,'outcome':'success' if success else 'error'}


def bundle():
    return '{"format":"workspace-v1","files":{}}'


class FullPlanningCampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)/'full'

    def test_full_partition_and_initial_caps_are_exact_without_imported_calls(self):
        for benchmark, native, complete, old, cap in (('humaneval',288,328,40,5389782),('baf',162,234,72,6654152)):
            with FullPlanningCampaign(Path(self.tmp.name)/benchmark,manifest(benchmark)) as campaign:
                campaign.assert_safe_to_continue()
                self.assertEqual(campaign.budget()['token_budget'],cap)
                self.assertEqual(campaign.budget()['initial_token_budget'],cap)
                self.assertEqual(campaign.budget()['budget_grants'],0)
                self.assertEqual(campaign.budget()['charged_tokens'],0)
                self.assertEqual(campaign.budget()['model_calls_started'],0)
                self.assertEqual(campaign.events,[])
                s=campaign.summary()
                self.assertEqual((s['planned_solutions'],s['full_planned_solutions'],s['reused_solutions']),(native,complete,old))
                self.assertEqual(s['phase'],PHASE)
                self.assertFalse(s['native_complete'])
                self.assertEqual(s['combined_charged_tokens'],manifest(benchmark)['settings']['reused_charge_tokens'])
                self.assertEqual(s['combined_effective_token_budget'],INITIAL_TOTAL_CAPS[benchmark])

    def test_invalid_cohorts_reuse_refs_profiles_and_arithmetic_fail_closed(self):
        mutations = [lambda m:m.update(phase='planning-ab-v1'),lambda m:m.update(seed=43),lambda m:m.update(model='other'),
            lambda m:m['settings']['generation'].update(temperature=1),lambda m:m['settings']['generation'].update(max_tokens=2048),
            lambda m:m['settings'].update(agent_max_steps=17),lambda m:m['settings'].update(agent_run_timeout_s=601),
            lambda m:m['settings'].update(parallel=True),lambda m:m['settings'].update(call_reservation=129999),
            lambda m:m['settings'].update(source_fingerprint='z'*64),lambda m:m['settings']['fixtures'].pop('HumanEval/163'),
            lambda m:m['settings']['full_task_ids'].pop(),lambda m:m['settings']['full_task_ids'].append('HumanEval/164@1'),
            lambda m:m['task_ids'].pop(),lambda m:m['task_ids'].append(m['settings']['reuse_task_ids'][0]),
            lambda m:m['task_ids'].reverse(),lambda m:m.update(token_budget=6000000),
            lambda m:m['settings'].update(repeats=True),lambda m:m['settings'].update(reuse_refs=[]),
            lambda m:m['settings']['reuse_refs'][0].update(archive_root='../outside'),
            lambda m:m['settings']['reuse_refs'][0].update(archive_root='/outside'),
            lambda m:m['settings']['reuse_refs'][0].update(archive_root='docs/.env/secret'),
            lambda m:m['settings']['reuse_refs'][0].update(extra='field'),
            lambda m:m['settings']['reuse_refs'][0].update(charged_tokens=1),
            lambda m:m['settings']['reuse_refs'][0].update(known_tokens=True),
            lambda m:m['settings']['reuse_refs'][0].update(compatibility_sha256='a'*64),
            lambda m:m['settings']['reuse_refs'][0]['task_ids'].pop(),
            lambda m:m['settings'].update(reuse_task_ids=['HumanEval/0@1']),
            lambda m:m['settings'].update(initial_total_token_budget=6000001)]
        for mutate in mutations:
            value=manifest();mutate(value)
            with self.subTest(mutate=mutate),self.assertRaises(CampaignError):validate_manifest(value)
        baf=manifest('baf');baf['settings']['reuse_task_ids'].pop()
        with self.assertRaises(CampaignError):validate_manifest(baf)
        value=validate_manifest(manifest());value['settings']['reused_charge_tokens']+=1
        with self.assertRaises(CampaignError):validate_manifest(value)

    def test_grant_requires_real_operator_confirmation_and_reopen_boundary(self):
        value=manifest()
        with FullPlanningCampaign(self.root,value) as campaign:
            cap=campaign.budget()['token_budget'];original=(self.root/'manifest.json').read_bytes()
            with self.assertRaises(CampaignError):campaign.grant_budget(cap+1000,'user-message:synthetic','1'*64)
            handle=campaign.begin(MODES[0],value['task_ids'][0]);ticket=campaign.begin_call(handle,130000)
            with self.assertRaises(UnsafeResume):campaign.grant_budget(cap+1000,'user-message:synthetic','1'*64,approved=True)
            campaign.finish_call(ticket,{'total_tokens':10,'complete':True});campaign.finish(handle,result(),bundle())
            campaign.record_grade(handle,{'passed':True})
            with self.assertRaises(UnsafeResume):campaign.grant_budget(cap+1000,'user-message:synthetic','1'*64,approved=True)
            prefix=(self.root/'events.jsonl').read_bytes()
        with FullPlanningCampaign(self.root,value) as reopened:
            event=reopened.grant_budget(cap+1000,'user-message:synthetic','1'*64,approved=True)
            self.assertNotIn('handle',event)
            self.assertEqual((event['previous_cap'],event['new_cap']),(cap,cap+1000))
            self.assertEqual(reopened.budget()['granted_tokens'],1000)
            self.assertEqual(reopened.budget()['budget_grants'],1)
            self.assertEqual((self.root/'manifest.json').read_bytes(),original)
            self.assertTrue((self.root/'events.jsonl').read_bytes().startswith(prefix))
            self.assertEqual(reopened.summary()['combined_effective_token_budget'],6001000)
        with FullPlanningCampaign(self.root,value) as replayed:
            self.assertEqual(replayed.budget()['token_budget'],cap+1000)
            self.assertEqual(replayed.budget()['charged_tokens'],10)
            self.assertEqual(replayed.events[-1]['type'],'budget_granted')
            self.assertEqual(replayed.summary()['modes'][MODES[0]]['passed'],1)

    def test_invalid_grants_duplicate_evidence_and_ungraded_state_are_atomic(self):
        value=manifest()
        with FullPlanningCampaign(self.root,value) as campaign:
            cap=campaign.budget()['token_budget']
            for target, ref, sha, approved in ((cap,'x','1'*64,True),(cap-1,'x','1'*64,True),
                (True,'x','1'*64,True),(1000000001,'x','1'*64,True),(cap+1,' ','1'*64,True),
                (cap+1,'x\n','1'*64,True),(cap+1,'x'*513,'1'*64,True),(cap+1,'x','notsha',True),
                (cap+1,'x','1'*64,1)):
                with self.assertRaises(CampaignError):campaign.grant_budget(target,ref,sha,approved=approved)
                self.assertEqual(campaign.budget()['token_budget'],cap)
                self.assertEqual(campaign.events,[])
            campaign.grant_budget(cap+100,'public-approval:one','1'*64,approved=True)
            for ref, sha in (('public-approval:one','2'*64),('public-approval:two','1'*64)):
                with self.assertRaises(CampaignError):campaign.grant_budget(cap+200,ref,sha,approved=True)
            self.assertEqual(campaign.budget()['budget_grants'],1)
            handle=campaign.begin(MODES[0],value['task_ids'][0]);campaign.finish(handle,result(False))
        with FullPlanningCampaign(self.root,value) as reopened:
            with self.assertRaises(CampaignError):reopened.grant_budget(cap+200,'public-approval:two','2'*64,approved=True)
            self.assertEqual(reopened.budget()['token_budget'],cap+100)

    def test_exhaustion_extension_allows_only_untouched_slots_and_keeps_unknown_charge(self):
        value=manifest()
        with FullPlanningCampaign(self.root,value) as campaign:
            cap=campaign.budget()['token_budget']
            for i,key in enumerate(value['task_ids'][:41]):
                h=campaign.begin(MODES[0],key);t=campaign.begin_call(h,130000)
                campaign.finish_call(t,None);campaign.finish(h,result(False));campaign.record_grade(h,{'passed':False})
            self.assertEqual(campaign.budget()['charged_tokens'],5330000)
            extra=campaign.begin(MODES[1],value['task_ids'][0])
            with self.assertRaises(BudgetExceeded):campaign.begin_call(extra,130000)
            campaign.finish(extra,result(False));campaign.record_grade(extra,{'passed':False})
        with FullPlanningCampaign(self.root,value) as reopened:
            reopened.grant_budget(cap+130000,'synthetic:approved-extra','3'*64,approved=True)
            self.assertEqual(reopened.budget()['held_tokens'],5330000)
            with self.assertRaises(UnsafeResume):reopened.begin(MODES[0],value['task_ids'][0])
            h=reopened.begin(MODES[1],value['task_ids'][1]);t=reopened.begin_call(h,130000)
            reopened.finish_call(t,{'total_tokens':2,'complete':True});reopened.finish(h,result(),bundle());reopened.record_grade(h,{'passed':True})
            self.assertEqual(reopened.budget()['charged_tokens'],5330002)
            self.assertEqual(reopened.summary()['modes'][MODES[0]]['passed'],0)

    def test_orphan_blocks_grant_and_all_new_paid_admissions(self):
        value=manifest()
        with FullPlanningCampaign(self.root,value) as campaign:
            h=campaign.begin(MODES[0],value['task_ids'][0]);campaign.begin_call(h,130000)
        with FullPlanningCampaign(self.root,value) as reopened:
            with self.assertRaises(UnsafeResume):reopened.grant_budget(value['token_budget']+130000,'synthetic:approval','4'*64,approved=True)
            with self.assertRaises(UnsafeResume):reopened.begin(MODES[1],value['task_ids'][1])
            with self.assertRaises(UnsafeResume):reopened.begin_call(h,130000)
            self.assertEqual(reopened.budget()['charged_tokens'],130000)
            self.assertEqual(reopened.budget()['budget_grants'],0)

    def test_ambiguous_grant_fsync_is_fail_closed_and_replay_does_not_double_apply(self):
        value=manifest()
        with FullPlanningCampaign(self.root,value) as campaign:
            target=value['token_budget']+130000
            with patch('external_benchmarks.campaign.os.fsync',side_effect=OSError('synthetic disk error')):
                with self.assertRaises(OSError):campaign.grant_budget(target,'synthetic:approval','5'*64,approved=True)
            self.assertTrue(campaign.closed)
            with self.assertRaises(CampaignError):campaign.begin(MODES[0],value['task_ids'][0])
        with FullPlanningCampaign(self.root,value) as reopened:
            self.assertEqual(reopened.budget()['token_budget'],target)
            self.assertEqual(reopened.budget()['budget_grants'],1)
            with self.assertRaises(CampaignError):reopened.grant_budget(target+1,'synthetic:approval','5'*64,approved=True)

    def test_later_grant_cannot_retroactively_authorize_over_cap_rpc(self):
        value=manifest();cap=value['token_budget'];events=[]
        def append(kind,**fields):
            e={'seq':len(events)+1,'type':kind,'time':1.0,'manifest_fingerprint':validate_manifest(value)['manifest_fingerprint'],
               'previous':events[-1]['event_fingerprint'] if events else None,**fields}
            e['event_fingerprint']=fingerprint(e);events.append(e)
        for i,key in enumerate(value['task_ids'][:6]):
            h=f'{i+1:032x}';append('solution_started',handle=h,mode=MODES[0],task=key)
            append('request_started',handle=h,ticket=f'{i+100:032x}',reserve_tokens=1000000)
            append('request_finished',handle=h,ticket=f'{i+100:032x}',usage={'complete':False,'input_tokens':None,'output_tokens':None,'total_tokens':0})
            append('solution_finished',handle=h,result=result(False),candidate=None);append('grade_finished',handle=h,grade={'passed':False})
        append('budget_granted',previous_cap=cap,new_cap=cap+2000000,approval_reference='synthetic:too-late',approval_sha256='6'*64)
        with FullPlanningCampaign(self.root,value):pass
        (self.root/'events.jsonl').write_bytes(b''.join(canonical(e)+b'\n' for e in events))
        with self.assertRaises(CampaignError):FullPlanningCampaign(self.root,value)

    def test_old_pilot_caps_and_event_names_remain_unchanged(self):
        old={'campaign_id':'old-fixture','phase':'pilot','task_ids':[f'HumanEval/{i}' for i in range(20)],
             'modes':['one','two'],'seed':42,'model':'offline','dataset_sha256':'a'*64,'settings':{},'token_budget':1000000}
        with Campaign(self.root,old) as campaign:
            self.assertEqual(campaign.effective_token_budget(),1000000)
            h=campaign.begin('one','HumanEval/0');t=campaign.begin_call(h,600000)
            h2=campaign.begin('two','HumanEval/0')
            with self.assertRaises(BudgetExceeded):campaign.begin_call(h2,400001)
            campaign.finish_call(t,None)
            with self.assertRaises(CampaignError):campaign._append('budget_granted',previous_cap=1000000,new_cap=2000000,
                approval_reference='synthetic:no-old-extension',approval_sha256='7'*64)
        for kind in (Campaign,PlanningCampaign):
            with self.assertRaises(CampaignError):kind(Path(self.tmp.name)/kind.__name__,manifest())

    def test_manifest_and_approval_descriptors_cannot_alias_caller_mutations(self):
        value=manifest()
        with FullPlanningCampaign(self.root,value) as campaign:
            value['settings']['reuse_refs'][0]['charged_tokens']=1
            value['settings']['reuse_task_ids'].clear()
            self.assertEqual(campaign.manifest['settings']['reused_charge_tokens'],610218)
            self.assertEqual(len(campaign.manifest['settings']['reuse_task_ids']),20)
            self.assertEqual(campaign.budget()['token_budget'],5389782)


if __name__=='__main__':
    unittest.main()
