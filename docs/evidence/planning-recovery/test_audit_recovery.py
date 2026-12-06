"""Synthetic recovery replay/union tests; no runtime imports or execution."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import audit_recovery as reader
from aggregate_recovery import pair_counts, union_rows

ROOT=Path(__file__).resolve().parents[3]


def fixture():
    # Real sealed public parent metadata, never candidate/test execution.
    parent=json.loads((ROOT/'docs/evidence/planning-recovery/stop100/manifest.json').read_text())
    seal=json.loads((ROOT/'docs/evidence/planning-recovery/stop100/export.json').read_text())
    s=copy.deepcopy(parent['settings']);old=s['source_sha256'];new=dict(old)
    added={'external_benchmarks/recovery_planning_campaign.py','scripts/recovery_planning_experiment.py','scripts/recovery_planning_supervisor.py'}
    allowed={'external_benchmarks/experiment_guard.py','scripts/planning_experiment.py'}
    for name in added:new[name]='a'*64
    for name in allowed:new[name]='b'*64
    s.update(source_sha256=new,source_fingerprint=reader.digest(reader.encode(new)))
    s['model_proxy']['container_id']='9fade1bfa0ab86b4c0a71afd75c82e2df403505a0d25ef1e5e256941ec297f9f'
    schedule=[{'mode':mode,'key':key} for mode,key in reader.original_audit.planned_order(parent)]
    tail=schedule[100:];keys=list(dict.fromkeys(row['key'] for row in tail))
    s.update(parent_manifest=parent,parent_ref=seal['parent_ref'],recovery_schedule=tail,
             reuse_task_ids=[key for key in s['full_task_ids'] if key not in keys],reused_charge_tokens=4515350,
             allocated_experiment_cap=4484650,
             base_task_order=list(dict.fromkeys(key.rsplit('@',1)[0] for key in keys)))
    changed={name:{'previous':old[name],'current':new[name]} for name in sorted(allowed)}
    compat={'version':'planning-recovery-compat-v1','parent_manifest_fingerprint':parent['manifest_fingerprint'],
            'source_comparison':{'changed':changed,'added':{name:new[name] for name in sorted(added)},'unchanged_parent_files':104},
            'collector_changes_scope':'guard phase dispatch; schedule dispatch and recovery-only summary denominators',
            'previous_proxy_container_id':parent['settings']['model_proxy']['container_id'],
            'current_proxy_container_id':s['model_proxy']['container_id'],'model_profile':s['model_proxy'],
            'fixture_fingerprint':s['fixture_fingerprint'],
            'sandbox_profile_sha256':reader.digest(reader.encode(s['sandbox_profile'])),
            'grader_profile_sha256':reader.digest(reader.encode(s['grader_profile'])),
            'vm_transition':{'path':'docs/evidence/planning-recovery/vm-transition-final.json','sha256':'7cea114e419bb5d1e21d0729dda7694316db3f45a5c9a036c7f0c517d8d0ec1f'},
            'limitation':'Separate VM/container operational epoch; no pooled timing or unchanged-infrastructure claim'}
    pilot=copy.deepcopy(parent['settings']['reuse_refs'][0]);pilot.update(kind='pilot',phase='planning-ab-v1')
    stop=copy.deepcopy(seal['stop_ref_base']);stop['export_sha256']=reader.digest((ROOT/'docs/evidence/planning-recovery/stop100/export.json').read_bytes())
    for ref in (pilot,stop):ref.update(compatibility=compat,compatibility_sha256=reader.digest(reader.encode(compat)))
    s['reuse_refs']=[pilot,stop]
    m={'campaign_id':'SYNTHETIC-reader-fixture','phase':'planning-recovery-ab-v1','task_ids':keys,
       'modes':reader.MODES,'seed':42,'model':reader.MODEL,'dataset_sha256':parent['dataset_sha256'],
       'settings':s,'token_budget':4484650}
    m['manifest_fingerprint']=reader.digest(reader.encode(m));return m


def reseal(m):
    m['manifest_fingerprint']=reader.digest(reader.encode({key:value for key,value in m.items() if key!='manifest_fingerprint'}))
    return reader.encode(m)


class RecoveryReaderTests(unittest.TestCase):
    def test_exact_tail_partial_repeat_and_historical_reserves(self):
        m=reader.frozen_manifest(reader.encode(fixture()))
        self.assertEqual(len(reader.planned_order(m)),62)
        self.assertEqual(m['task_ids'][0],'B8.3@3')
        self.assertEqual(sum(key.endswith('@1') for key in m['task_ids']),10)
        self.assertEqual(sum(key.endswith('@2') for key in m['task_ids']),10)
        self.assertEqual(sum(key.endswith('@3') for key in m['task_ids']),11)
        self.assertEqual(sum(ref['held_tokens'] for ref in m['settings']['reuse_refs']),260000)

    def test_native_allocated_cap_cannot_inherit_parent_allowance(self):
        m=fixture()
        self.assertEqual(m['settings']['allocated_experiment_cap'],4484650)
        self.assertEqual(m['settings']['parent_manifest']['settings']['allocated_experiment_cap'],9000000)
        self.assertEqual(m['settings']['parent_manifest']['token_budget'],6654152)
        m['settings']['allocated_experiment_cap']=6654152
        with self.assertRaises(reader.AuditError):reader.frozen_manifest(reseal(m))

    def test_changed_core_model_budget_or_reordered_tail_rejected(self):
        for kind in ('core','model','cap','schedule','reserve','reseal'):
            m=fixture()
            if kind=='core':m['settings']['source_sha256']['runtime/harness.py']='c'*64
            elif kind=='model':m['settings']['model_proxy']['applied_parameters']['temperature']=1
            elif kind=='cap':m['token_budget']+=1
            elif kind=='schedule':m['settings']['recovery_schedule'].reverse()
            elif kind=='reseal':m['settings']['reuse_refs'][1]['export_sha256']='c'*64
            else:m['settings']['reuse_refs'][1]['held_tokens']=0
            with self.subTest(kind=kind),self.assertRaises(reader.AuditError):reader.frozen_manifest(reseal(m))

    def journal(self,root,m,types):
        events=[];previous=None
        mode,key=reader.planned_order(m)[0];handle='1'*32
        for index,(kind,fields) in enumerate(types,1):
            event={'seq':index,'type':kind,'time':1.0,'manifest_fingerprint':m['manifest_fingerprint'],
                   'previous':previous,'handle':handle,**fields}
            if kind=='solution_started':event.update(mode=mode,task=key)
            event['event_fingerprint']=reader.digest(reader.encode(event));previous=event['event_fingerprint'];events.append(event)
        (root/'manifest.json').write_bytes(reader.encode(m))
        (root/'events.jsonl').write_bytes(b''.join(reader.encode(event)+b'\n' for event in events))

    def test_replay_settled_unknown_retains_charge_and_missing_response(self):
        m=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.journal(root,m,[('solution_started',{}),('request_started',{'ticket':'2'*32,'reserve_tokens':130000}),
                ('request_finished',{'ticket':'2'*32,'usage':{'complete':False,'input_tokens':None,'output_tokens':None,'total_tokens':0}}),
                ('solution_finished',{'result':{'generation_success':False,'cleanup_ok':True,'outcome':'error','duration_ms':1},'candidate':None}),
                ('grade_finished',{'grade':{'passed':False}})])
            result=reader.audit(root)
            self.assertEqual(result['started'],1);self.assertEqual(result['budget']['held_tokens'],130000)
            self.assertEqual(result['budget']['unknown_calls'],1)
            self.assertEqual(result['unsettled_tickets'],[])
            self.assertEqual(len(result['transcripts']['response_absent_tickets']),1)
            self.assertFalse(result['complete'])

    def test_no_next_rpc_after_unknown_and_no_budget_grants(self):
        m=fixture()
        cases=[('unknown',[('solution_started',{}),('request_started',{'ticket':'2'*32,'reserve_tokens':130000}),
            ('request_finished',{'ticket':'2'*32,'usage':{'complete':False,'input_tokens':None,'output_tokens':None,'total_tokens':0}}),
            ('request_started',{'ticket':'3'*32,'reserve_tokens':130000})]),
            ('grant',[('budget_granted',{'previous_cap':4484650,'new_cap':9000000})])]
        for label,events in cases:
            with self.subTest(label=label),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);self.journal(root,m,events)
                with self.assertRaises(reader.AuditError):reader.audit(root)

    def test_hashchain_tamper_rejected(self):
        m=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.journal(root,m,[('solution_started',{})])
            (root/'events.jsonl').write_bytes((root/'events.jsonl').read_bytes().replace(b'"time":1.0',b'"time":2.0'))
            with self.assertRaises(reader.AuditError):reader.audit(root)

    def test_union_preserves_three_phases_denominator_and_partial_overlap(self):
        def phase(key,charge,known,held):
            rows=[]
            for mode in reader.MODES:
                rows.append({'mode':mode,'key':key,'task':key.rsplit('@',1)[0], 'handle':mode+key,
                             'candidate':{'synthetic':True},'grade':{'passed':True},
                             'result':{'generation_success':True,'cleanup_ok':True,'outcome':'success','duration_ms':charge}})
            return {'manifest_fingerprint':key,'attempts':rows,'budget':{'charged_tokens':charge,'known_tokens':known,
                    'held_tokens':held,'unknown_calls':int(held>0),'model_calls_started':1},
                    'performance':{mode:{'synthetic':True} for mode in reader.MODES}}
        phases=[phase('B1.1@1',130000,50,130000),phase('B1.2@1',10,10,0),phase('B1.3@1',20,20,0)]
        result=union_rows(phases,['B1.1@1','B1.2@1','B1.3@1','B1.4@1'])
        self.assertEqual(result['never_started'],2)
        self.assertEqual(result['strict_paired']['unresolved_pairs'],1)
        self.assertEqual(result['combined_budget']['partial_reported_overlap_tokens'],50)
        self.assertEqual([row['phase'] for row in result['phase_tables']],['historical_pilot','original_stop100','recovery_epoch'])
        self.assertNotIn('timing',result['combined_budget'])
        phases[-1]['attempts'].append(phases[0]['attempts'][0])
        with self.assertRaises(ValueError):union_rows(phases,['B1.1@1','B1.2@1','B1.3@1','B1.4@1'])


if __name__=='__main__':unittest.main()
