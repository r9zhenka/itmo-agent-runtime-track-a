"""Independent stdlib-only recovery-tail audit (old reader replay preserved). No writer/runtime imports.

Reads bounded data, never executes candidates, calls providers, opens Docker, or
changes the experiment. A partial live capture audits only its complete journal
prefix. --require-complete also requires source verification and aligned summary.
"""
import argparse
import base64
import binascii
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import statistics
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"planning-full"))
import audit_experiment as original_audit

CAP = 1_000_000_000
MODEL = 'deepseek-ai/DeepSeek-V4.1-Flash-1017'
HE_DATASET_SHA256 = '42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f'
INITIAL_CAPS = {'baf': 9_000_000, 'humaneval': 6_000_000}
MAX_READ = 64 * 1024 * 1024
MODES = ['plan-execute', 'plan-execute-v2']
BAF_IDS = {f'B{g}.{n}' for g in range(1,9) for n in range(1,5)} | {f'B9.{n}' for n in range(1,4)} | {f'C{n}' for n in range(1,5)}


class AuditError(ValueError):
    pass


def check(value, message):
    if not value:
        raise AuditError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, 'Duplicate JSON field')
        result[key] = value
    return result


def decode(raw):
    def invalid(_):
        raise AuditError('Nonfinite JSON')
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def read(path, limit=MAX_READ):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
              'Require bounded single-link regular input')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(info.st_size)
        check(len(raw) == info.st_size, 'Input shrank while reading snapshot')
        return raw
    finally:
        os.close(fd)


def campaign_read(root, path, limit=MAX_READ):
    resolved_root = root.resolve()
    check(path.resolve().is_relative_to(resolved_root), 'Evidence path escaped campaign root')
    check(not any(parent.is_symlink() for parent in path.parents
                  if parent != root and parent.resolve().is_relative_to(resolved_root)),
          'Evidence parent is symlink')
    return read(path,limit)


def integer(value, minimum=0, maximum=1_000_000_000):
    return type(value) is int and minimum <= value <= maximum


def safe_name(name):
    check(type(name) is str and name and len(name.encode('utf-8')) <= 4096
          and not name.startswith('/') and '\\' not in name and '\x00' not in name,
          'Unsafe relative artifact/source path')
    parts = name.split('/')
    check(len(parts) <= 32 and all(p not in ('', '.', '..', '.git', '.env') and not p.startswith('.env.') for p in parts),
          'Unsafe relative artifact/source components')
    return parts


def public(value):
    if type(value) is dict:
        forbidden = {'api_key','authorization','headers','endpoint','base_url','provider_url','password','secret','access_token','client_token'}
        check(not any(str(k).lower() in forbidden for k in value), 'Public metadata contains credential/endpoint fields')
        for item in value.values():
            public(item)
    elif type(value) is list:
        for item in value:
            public(item)
    check(len(encode(value)) <= 1_048_576, 'Metadata exceeds byte bound')


def frozen_manifest(raw):
    m = decode(raw)
    fields = {'campaign_id','phase','task_ids','modes','seed','model','dataset_sha256','settings','token_budget','manifest_fingerprint'}
    check(type(m) is dict and set(m) == fields, 'Unexpected manifest fields')
    body = {k:v for k,v in m.items() if k != 'manifest_fingerprint'}
    check(digest(encode(body)) == m['manifest_fingerprint'], 'Manifest fingerprint mismatch')
    check(type(m['campaign_id']) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',m['campaign_id'])
          and m['phase'] == 'planning-recovery-ab-v1' and m['modes'] == MODES
          and integer(m['token_budget'],1,CAP) and type(m['seed']) is int and m['seed']==42
          and m['model']==MODEL
          and type(m['dataset_sha256']) is str and re.fullmatch('[0-9a-f]{64}',m['dataset_sha256'])
          and type(m['settings']) is dict, 'Invalid experiment identity, policies or cap')
    s, keys = m['settings'], m['task_ids']
    validate_cohort(s, keys, m['seed'], m['token_budget'])
    check(all(type(s.get(k)) is int and s[k]==v for k,v in
              (('parallel',1),('call_reservation',130000),('max_request_bytes',100000),('agent_max_steps',16)))
          and type(s.get('agent_run_timeout_s')) in (int,float) and s['agent_run_timeout_s']==600
          and type(s.get('generation')) is dict and set(s['generation'])=={'temperature','max_tokens'}
          and type(s['generation']['temperature']) in (int,float) and s['generation']['temperature']==0
          and type(s['generation']['max_tokens']) is int and s['generation']['max_tokens']==4096,
          'Frozen scheduling/admission settings differ from experiment protocol')
    sources = s.get('source_sha256')
    check(type(sources) is dict and sources, 'Missing frozen source hashes')
    for name, sha in sources.items():
        safe_name(name)
        check(type(sha) is str and re.fullmatch('[0-9a-f]{64}',sha), 'Invalid source fingerprint')
    for mapping, fp in (('source_sha256','source_fingerprint'),('fixtures','fixture_fingerprint'),
                        ('checker_source_sha256','checker_fingerprint')):
        check(type(s.get(mapping)) is dict and s[mapping] and digest(encode(s[mapping])) == s.get(fp), 'Declared metadata fingerprint differs: '+fp)
    expected_bases=BAF_IDS if s['benchmark']=='baf' else {f'HumanEval/{n}' for n in range(164)}
    check(set(s['fixtures'])==expected_bases, 'Frozen public fixture metadata does not cover the full benchmark')
    if s['benchmark']=='humaneval':
        check(m['dataset_sha256']==HE_DATASET_SHA256,'HumanEval dataset version/hash differs')
    if s['benchmark'] == 'baf' and 'fixtures' in s:
        check(m['dataset_sha256'] == digest(encode(s['fixtures'])), 'BAF fixture/dataset identity differs')
    public(body)
    return m


def validate_cohort(s, keys, seed, initial_cap):
    parent=original_audit.frozen_manifest(encode(s.get('parent_manifest')))
    check(parent['manifest_fingerprint']=='9e0bb27195ba500ecbdb631a665b55ad34b7fdecbdf95fe2e7b3beb4c0d8448d', 'Wrong pinned original parent')
    before=parent['settings']
    schedule=[{'mode':mode,'key':key} for mode,key in original_audit.planned_order(parent)]
    tail=schedule[100:]
    expected=list(dict.fromkeys(row['key'] for row in tail))
    check(len(schedule)==162 and len(tail)==62 and len(expected)==31 and expected[0]=='B8.3@3'
          and keys==expected and s.get('recovery_schedule')==tail and s.get('benchmark')=='baf'
          and s.get('full_task_ids')==before['full_task_ids']
          and s.get('reuse_task_ids')==[key for key in before['full_task_ids'] if key not in expected]
          and s.get('base_task_order')==list(dict.fromkeys(key.rsplit('@',1)[0] for key in expected)),
          'Recovery is not the exact untouched original tail/partial-repeat cohort')
    check(initial_cap==4484650 and type(s.get('allocated_experiment_cap')) is int
          and s['allocated_experiment_cap']==4484650 and s.get('initial_total_token_budget')==9000000
          and s.get('reused_charge_tokens')==4515350,'Recovery funding erased old charges')
    added={'external_benchmarks/recovery_planning_campaign.py','scripts/recovery_planning_experiment.py','scripts/recovery_planning_supervisor.py'}
    allowed={'external_benchmarks/experiment_guard.py','scripts/planning_experiment.py'}
    old,new=before['source_sha256'],s.get('source_sha256',{})
    check(len(old)==106 and len(new)==109 and set(new)-set(old)==added and set(old)<=set(new)
          and all(new[name]==sha for name,sha in old.items() if name not in allowed), 'Recovery changed protected core/generation/checker source')
    profile=('benchmark','repeats','fixtures','fixture_fingerprint','checker_source_sha256','checker_fingerprint',
             'generation','sandbox_image','grader_image','sandbox_profile','grader_profile','controller_python',
             'controller_system','controller_kernel','controller_architecture','parallel','agent_max_steps',
             'agent_run_timeout_s','guard_profile','max_request_bytes','call_reservation','dataset_version','evalplus_version')
    check(all(name in before and s.get(name)==before[name] for name in profile),'Recovery changed measured resources/parameters/fixtures')
    a,b=before['model_proxy'],s.get('model_proxy',{})
    check(set(a)==set(b) and a['container_id']=='17c0283ddc7b3e84b9c797f4c936932b861757d05ac86737917180e2a73b6698'
          and b['container_id']=='9fade1bfa0ab86b4c0a71afd75c82e2df403505a0d25ef1e5e256941ec297f9f'
          and all(b[name]==value for name,value in a.items() if name!='container_id'), 'Undeclared proxy/profile transition')
    refs=s.get('reuse_refs')
    fields={'kind','phase','archive_root','manifest_fingerprint','manifest_sha256','journal_sha256','summary_sha256',
            'export_sha256','audit_sha256','task_ids','charged_tokens','known_tokens','held_tokens','unknown_calls','model_calls','compatibility','compatibility_sha256'}
    check(type(refs)is list and len(refs)==2,'Need two historical references')
    for ref,kind,phase in zip(refs,['pilot','stop100'],['planning-ab-v1','planning-full-ab-v1']):
        check(type(ref)is dict and set(ref)==fields and ref['kind']==kind and ref['phase']==phase,'Bad historical reference schema')
        safe_name(ref['archive_root'])
        for name in ('manifest_fingerprint','manifest_sha256','journal_sha256','summary_sha256','export_sha256','audit_sha256','compatibility_sha256'):
            check(type(ref[name])is str and re.fullmatch('[0-9a-f]{64}',ref[name]),'Bad historical seal')
        check(type(ref['compatibility'])is dict and digest(encode(ref['compatibility']))==ref['compatibility_sha256'],'Bad compatibility self hash')
    changed={name:{'previous':old[name],'current':new[name]} for name in sorted(allowed) if old[name]!=new[name]}
    expected_compat={'version':'planning-recovery-compat-v1','parent_manifest_fingerprint':parent['manifest_fingerprint'],
        'source_comparison':{'changed':changed,'added':{name:new[name] for name in sorted(added)},'unchanged_parent_files':106-len(changed)},
        'collector_changes_scope':'guard phase dispatch; schedule dispatch and recovery-only summary denominators',
        'previous_proxy_container_id':a['container_id'],'current_proxy_container_id':b['container_id'],
        'model_profile':b,'fixture_fingerprint':s['fixture_fingerprint'],
        'sandbox_profile_sha256':digest(encode(s['sandbox_profile'])),'grader_profile_sha256':digest(encode(s['grader_profile'])),
        'vm_transition':{'path':'docs/evidence/planning-recovery/vm-transition-final.json','sha256':'7cea114e419bb5d1e21d0729dda7694316db3f45a5c9a036c7f0c517d8d0ec1f'},
        'limitation':'Separate VM/container operational epoch; no pooled timing or unchanged-infrastructure claim'}
    check(all(ref['compatibility']==expected_compat for ref in refs),'Compatibility does not describe the actual source/profile/CID delta')
    pilot,stop=refs
    for name,value in before['reuse_refs'][0].items():
        if name not in ('compatibility','compatibility_sha256'):check(pilot[name]==value,'Original pilot was changed')
    check(stop['archive_root']=='docs/evidence/planning-recovery/stop100' and stop['manifest_fingerprint']==parent['manifest_fingerprint']
          and stop['journal_sha256']=='146fa90f75af3be0b49f3fe1bf8f6e7bcd8c18d1675ea4916d5d957b5166f4e4'
          and stop['export_sha256']=='ee949d3d1200cb24558b896dd4280764fdd36dd530af9d4c7c253ffb44aa8559'
          and stop['audit_sha256']=='9f300ffc8b9b3c53c7995c6a433cacc09c772928df37ed3e071b9feb3a6cb264'
          and stop['task_ids']==list(dict.fromkeys(row['key'] for row in schedule[:100]))
          and (stop['charged_tokens'],stop['known_tokens'],stop['held_tokens'],stop['unknown_calls'],stop['model_calls'])==(2169502,2039502,130000,1,740), 'Stop100 ref differs')
    check(sum(ref['charged_tokens'] for ref in refs)==4515350 and sum(ref['held_tokens'] for ref in refs)==260000,'Historical reserves lost')
    check(s.get('parent_ref')=={'archive_root':stop['archive_root'],'manifest_fingerprint':stop['manifest_fingerprint'],
          'manifest_sha256':stop['manifest_sha256'],'journal_sha256':stop['journal_sha256'],
          'audit_sha256':stop['audit_sha256'],'schedule_sha256':digest(encode(schedule))},'Wrong parent binding')
    return before['full_task_ids'],s['reuse_task_ids']


def planned_order(m):
    return [(row['mode'],row['key']) for row in m['settings']['recovery_schedule']]


def normalized_usage(value):
    check(type(value) is dict and set(value) == {'complete','input_tokens','output_tokens','total_tokens'}, 'Invalid usage fields')
    check(type(value['complete']) is bool and integer(value['total_tokens']), 'Invalid usage completeness/total')
    left, right, total = value['input_tokens'], value['output_tokens'], value['total_tokens']
    check(all(v is None or integer(v) for v in (left,right)) and total >= max(left or 0,right or 0), 'Invalid split usage')
    if left is not None and right is not None:
        check(total == left+right, 'Split token counts disagree')
    return value


def response_usage(response):
    raw = response.get('usage')
    valid = {k:v for k,v in raw.items() if k in ('prompt_tokens','completion_tokens','total_tokens') and integer(v)} if type(raw) is dict else {}
    value = {'complete':False,'input_tokens':None,'output_tokens':None,'total_tokens':0}
    if not valid:
        return value
    total, subtotal = valid.get('total_tokens'), valid.get('prompt_tokens',0)+valid.get('completion_tokens',0)
    value['total_tokens'] = max(total or 0,subtotal)
    if total is None or total < subtotal:
        return value
    if 'prompt_tokens' in valid and 'completion_tokens' in valid:
        if total != subtotal:
            return value
        value.update(input_tokens=valid['prompt_tokens'],output_tokens=valid['completion_tokens'])
    value['complete'] = response.get('usage_complete') is not False
    return value


def budget(calls):
    known = held = charged = unknown = 0
    for call in calls.values():
        usage = call['usage']
        reported = usage['total_tokens'] if usage else 0
        known += reported
        if usage is not None and usage['complete']:
            charged += reported
        else:
            retained = max(call['reserve_tokens'],reported)
            charged += retained
            held += retained
            unknown += 1
    return {'charged_tokens':charged,'known_tokens':known,'held_tokens':held,
            'unknown_calls':unknown,'model_calls_started':len(calls)}


def candidate(root, descriptor):
    check(type(descriptor) is dict and set(descriptor) == {'path','sha256','bytes'}, 'Invalid bundle descriptor')
    sha = descriptor['sha256']
    check(type(sha) is str and re.fullmatch('[0-9a-f]{64}',sha) and descriptor['path'] == sha+'.json'
          and integer(descriptor['bytes'],0,1_048_576), 'Unsafe bundle path/length')
    raw = campaign_read(root,root/'candidates'/descriptor['path'],1_048_576)
    check(digest(raw) == sha and len(raw) == descriptor['bytes'], 'Bundle hash/length mismatch')
    bundle = decode(raw)
    check(type(bundle) is dict and set(bundle) == {'format','files'} and bundle['format'] == 'workspace-v1'
          and type(bundle['files']) is dict and len(bundle['files']) <= 256, 'Invalid workspace-v1 bundle')
    total = 0
    names = set(bundle['files'])
    for name, value in bundle['files'].items():
        parts = safe_name(name)
        check(type(value) is str, 'Invalid base64 artifact field')
        try:
            data = base64.b64decode(value,validate=True)
        except (ValueError,binascii.Error):
            raise AuditError('Invalid base64 artifact data') from None
        total += len(data)
        check(total <= 524288, 'Decoded bundle exceeds byte bound')
        check(not any('/'.join(parts[:i]) in names for i in range(1,len(parts))), 'Artifact parent/file conflict')
    return {'sha256':sha,'files':len(names),'raw_bytes':total}


def checker_pass(row):
    grade = row['grade']
    return bool(grade is not None and row['candidate'] is not None and grade['passed'] is True
                and grade.get('pass',True) is True and not grade.get('error'))


def strict_pass(row):
    result = row['result'] or {}
    return bool(checker_pass(row) and result.get('generation_success') is True
                and result.get('cleanup_ok') is True and result.get('outcome','success') == 'success')


def statistics_for(rows, calls, planned):
    finished = [r for r in rows if r['result'] is not None]
    graded = [r for r in rows if r['grade'] is not None]
    passed = sum(strict_pass(r) for r in graded)
    failed = sum(r['grade'] is None and (r['result'].get('generation_success') is False
                 or r['result'].get('cleanup_ok') is False
                 or r['result'].get('outcome') in ('error','failed','cancelled','budget_exhausted')) for r in finished)
    unresolved = planned-len(graded)-failed
    selected = {t:calls[t] for r in rows for t in r['calls']}
    costs = budget(selected)
    times = [r['result']['duration_ms'] for r in finished if type(r['result'].get('duration_ms')) in (int,float)
             and math.isfinite(r['result']['duration_ms']) and r['result']['duration_ms'] >= 0]
    ordered = sorted(times)
    return {'planned':planned,'started':len(rows),'finished':len(finished),'graded':len(graded),
            'checker_passed':sum(checker_pass(r) for r in graded),'passed':passed,'unresolved':unresolved,
            'pass_fraction_planned_lower':passed/planned,'pass_fraction_planned_upper':(passed+unresolved)/planned,
            'reported_tokens':costs['known_tokens'],'charged_tokens':costs['charged_tokens'],'held_tokens':costs['held_tokens'],
            'unknown_calls':costs['unknown_calls'],'model_calls':costs['model_calls_started'],
            'duration_N':len(times),'median_duration_ms':statistics.median(times) if times else None,
            'p95_duration_ms':ordered[max(0,math.ceil(.95*len(ordered))-1)] if ordered else None}


def mode_metrics(rows, calls, denominator):
    result = statistics_for(rows,calls,denominator)
    interval = None
    if result['unresolved'] == 0:
        n, z, rate = denominator, 1.959963984540054, result['passed']/denominator
        scale = 1+z*z/n
        center = (rate+z*z/(2*n))/scale
        half = z*math.sqrt(rate*(1-rate)/n+z*z/(4*n*n))/scale
        interval = [max(0,center-half),min(1,center+half)]
    return {**result,'strict_passed':result['passed'],'wilson_95':interval}


def source_check(m, source_root):
    mapping = m['settings']['source_sha256']
    result = {'manifest_files':len(mapping),'checked':False,'inventory_checked':False}
    if source_root is None:
        return result
    source_root = Path(source_root).resolve()
    for name, expected in mapping.items():
        path = source_root.joinpath(*safe_name(name))
        check(path.resolve().is_relative_to(source_root), 'Source path escaped source root')
        check(not any(parent.is_symlink() for parent in path.parents if parent != source_root and parent.is_relative_to(source_root)), 'Source parent is symlink')
        check(digest(read(path,4*1048576)) == expected, 'Frozen source hash differs: '+name)
    if any(name in mapping for name in ('scripts/planning_experiment.py','scripts/full_planning_experiment.py')):
        selected = []
        for name in ('runtime','client','baf','external_benchmarks','scripts'):
            base = source_root/name
            check(not base.is_symlink(),'Source package is symlink')
            selected.extend(base.rglob('*.py'))
        selected.extend((source_root/'contracts').glob('*.json'))
        for pattern in ('*Dockerfile','*compose*.yml','*compose*.yaml'):
            selected.extend(source_root.glob(pattern))
        actual = {p.relative_to(source_root).as_posix() for p in selected if p.is_file()}
        check(actual == set(mapping),'Source inventory added/dropped files')
        result['inventory_checked'] = True
    result['checked'] = True
    return result


def same(left, right):
    if type(left) in (int,float) and type(right) in (int,float):
        return math.isclose(left,right,rel_tol=1e-12,abs_tol=1e-12)
    if type(left) is dict and type(right) is dict:
        return set(left) == set(right) and all(same(left[k],right[k]) for k in left)
    if type(left) is list and type(right) is list:
        return len(left) == len(right) and all(same(a,b) for a,b in zip(left,right))
    return type(left) is type(right) and left == right


def audit(root, *, source_root=None, require_complete=False):
    root = Path(root)
    check(root.is_dir() and not root.is_symlink(), 'Campaign root must be a real directory')
    manifest_raw = read(root/'manifest.json',1048576)
    m = frozen_manifest(manifest_raw)
    planned = planned_order(m)
    raw = read(root/'events.jsonl')
    cut = raw.rfind(b'\n')+1
    prefix, tail = raw[:cut],raw[cut:]
    attempts, calls, keys, previous, count = {},{},set(),None,0
    artifacts = []
    effective_cap, grants, approval_refs, approval_hashes = m['token_budget'], [], set(), set()
    for line in prefix.splitlines():
        check(len(line) <= 2*1048576,'Oversized journal record')
        event = decode(line)
        check(type(event) is dict,'Journal event is not an object')
        body = {k:v for k,v in event.items() if k != 'event_fingerprint'}
        count += 1
        check(event.get('event_fingerprint') == digest(encode(body)) and type(event.get('seq')) is int and event.get('seq') == count
              and event.get('previous') == previous and event.get('manifest_fingerprint') == m['manifest_fingerprint']
              and type(event.get('time')) in (int,float) and math.isfinite(event['time']) and event['time']>=0,
              'Journal identity/sequence/hash chain mismatch')
        previous = event['event_fingerprint']
        handle, kind = event.get('handle'),event.get('type')
        check(kind != 'budget_granted', 'Recovery has no authorized budget extensions')
        check(type(handle) is str and re.fullmatch('[0-9a-f]{32}',handle),'Invalid solution handle')
        if kind == 'solution_started':
            key = (event.get('mode'),event.get('task'))
            check(key in planned and key not in keys and handle not in attempts,'Duplicate/unplanned solution key')
            check(key == planned[len(attempts)],'Frozen paired schedule changed')
            check(all(a['result'] is not None for a in attempts.values()),'New solution followed unfinished inherited work')
            keys.add(key)
            attempts[handle] = {'mode':key[0],'task':key[1],'calls':[],'result':None,'candidate':None,'grade':None}
        elif kind == 'request_started':
            check(handle in attempts and attempts[handle]['result'] is None,'RPC lacks active solution intent')
            attempt = attempts[handle]
            ticket, reserve = event.get('ticket'),event.get('reserve_tokens')
            check(type(ticket) is str and re.fullmatch('[0-9a-f]{32}',ticket) and ticket not in calls,'Invalid/duplicate RPC ticket')
            check(type(reserve) is int and reserve == m['settings'].get('call_reservation',130000),'RPC reservation differs from frozen amount')
            check(all(calls[t]['usage'] is not None and calls[t]['usage']['complete'] for t in attempt['calls']),
                  'RPC followed unfinished/unknown usage in the same attempt')
            check(len(attempt['calls']) < m['settings'].get('agent_max_steps',16),'Model call limit exceeded')
            check(budget(calls)['charged_tokens']+reserve <= effective_cap,'RPC admitted over experiment cap')
            calls[ticket] = {'handle':handle,'reserve_tokens':reserve,'usage':None,'index':len(attempt['calls'])+1}
            attempt['calls'].append(ticket)
        elif kind == 'request_finished':
            ticket = event.get('ticket')
            check(ticket in calls and calls[ticket]['handle'] == handle and calls[ticket]['usage'] is None,'Settlement lacks unique preceding RPC intent')
            calls[ticket]['usage'] = normalized_usage(event.get('usage'))
        elif kind == 'solution_finished':
            check(handle in attempts and attempts[handle]['result'] is None,'Duplicate/unstarted solution completion')
            attempt = attempts[handle]
            check(all(calls[t]['usage'] is not None for t in attempt['calls']),'Solution finished with unfinished RPC')
            check(type(event.get('result')) is dict,'Solution result must be metadata')
            public(event['result'])
            descriptor = event.get('candidate')
            if descriptor is not None:
                artifacts.append(candidate(root,descriptor))
            attempt.update(result=event['result'],candidate=descriptor)
        elif kind == 'grade_finished':
            check(handle in attempts and attempts[handle]['result'] is not None and attempts[handle]['grade'] is None,'Grade preceded candidate/result or repeated')
            grade = event.get('grade')
            check(type(grade) is dict and type(grade.get('passed')) is bool,'Grade needs explicit passed boolean')
            check(not grade['passed'] or attempts[handle]['candidate'] is not None,'Missing candidate cannot pass')
            public(grade)
            attempts[handle]['grade'] = grade
        else:
            raise AuditError('Unknown journal record type')
    costs = {'token_budget':effective_cap,'initial_token_budget':m['token_budget'],
             'granted_tokens':effective_cap-m['token_budget'],'budget_grants':len(grants),**budget(calls)}
    costs['within_cap'] = costs['charged_tokens'] <= effective_cap
    modes = {mode:mode_metrics([a for a in attempts.values() if a['mode'] == mode],calls,len(m['task_ids'])) for mode in MODES}
    complete = (not tail and len(attempts) == len(planned) and all(a['result'] is not None and a['grade'] is not None for a in attempts.values())
                and all(c['usage'] is not None for c in calls.values()))
    transcripts = {'requests_checked':0,'responses_checked':0,'missing_request_tickets':[],
                   'response_absent_tickets':[],'complete_usage_without_response_tickets':[],
                   'responses_ahead_of_snapshot':[],'response_usage_differences':[]}
    for ticket, call in calls.items():
        folder = root/'transcripts'/call['handle']
        request_path, response_path = folder/f"{call['index']:03}-request.json",folder/f"{call['index']:03}-response.json"
        if request_path.exists() or request_path.is_symlink():
            request = decode(campaign_read(root,request_path,1048576))
            check(type(request) is dict and set(request) == {'v','op','messages','tools'} and request['v'] == 0
                  and request['op'] == 'complete' and type(request['messages']) is list and type(request['tools']) is list,
                  'Malformed raw model request')
            check(len(json.dumps(request,ensure_ascii=True,allow_nan=False).encode()) <= m['settings'].get('max_request_bytes',100000),
                  'Raw request exceeded frozen byte bound')
            transcripts['requests_checked'] += 1
        else:
            transcripts['missing_request_tickets'].append(ticket)
        if response_path.exists() or response_path.is_symlink():
            response = decode(campaign_read(root,response_path,6*1048576))
            check(type(response) is dict,'Malformed raw model response')
            if call['usage'] is None:
                transcripts['responses_ahead_of_snapshot'].append(ticket)
            elif response_usage(response) != call['usage']:
                transcripts['response_usage_differences'].append(ticket)
            transcripts['responses_checked'] += 1
        else:
            transcripts['response_absent_tickets'].append(ticket)
            if call['usage'] is not None and call['usage']['complete']:
                transcripts['complete_usage_without_response_tickets'].append(ticket)
    check(not transcripts['response_usage_differences'],'Journal usage differs from raw saved response')
    sources = source_check(m,source_root)
    if source_root is not None:
        transition_path=Path(source_root)/'docs/evidence/planning-recovery/vm-transition-final.json'
        transition_raw=campaign_read(Path(source_root),transition_path)
        check(digest(transition_raw)=='7cea114e419bb5d1e21d0729dda7694316db3f45a5c9a036c7f0c517d8d0ec1f','Actual VM transition receipt changed')
        transition=decode(transition_raw)
        check(transition['parent_manifest_fingerprint']==m['settings']['parent_ref']['manifest_fingerprint']
              and transition['parent_journal_sha256']==m['settings']['parent_ref']['journal_sha256']
              and transition['old_proxy']==m['settings']['parent_manifest']['settings']['model_proxy']
              and transition['new_proxy']==m['settings']['model_proxy']
              and transition['generation_completion_calls_during_recovery_checks']==0
              and transition['agent_vm_configuration_mutations'] is True
              and transition['observed_after_reboot']['runc_process_count']==0
              and transition['observed_after_reboot']['problematic_runtime_unit']=='disabled','Transition receipt differs from measured profile')
    summary_report = {'present':False,'aligned_with_snapshot':None,'differences':[]}
    summary_path = root/'summary.json'
    if summary_path.exists() or summary_path.is_symlink():
        summary_raw = read(summary_path)
        summary = decode(summary_raw)
        differences = []
        expected_global = {'phase':m['phase'],'benchmark':m['settings']['benchmark'],'manifest_fingerprint':m['manifest_fingerprint'],
                           'dataset_sha256':m['dataset_sha256'],'model':m['model'],'seed':m['seed'],'settings':m['settings'],
                           'planned_solutions':len(planned),'never_started':len(planned)-len(attempts),'complete':complete,'budget':costs,
                           'native_complete':complete,'full_planned_solutions':2*len(m['settings']['full_task_ids']),
                           'reused_solutions':2*len(m['settings']['reuse_task_ids']),
                           'reused_charge_tokens':m['settings']['reused_charge_tokens'],
                           'initial_total_token_budget':m['settings']['initial_total_token_budget'],
                           'combined_charged_tokens':costs['charged_tokens']+m['settings']['reused_charge_tokens'],
                           'combined_effective_token_budget':costs['token_budget']+m['settings']['reused_charge_tokens']}
        expected_global.update(historical_held_tokens=260000,combined_held_tokens=260000+costs['held_tokens'])
        for name,value in expected_global.items():
            if not same(summary.get(name),value):differences.append(name)
        for mode, metrics in modes.items():
            for name in ('planned','started','finished','graded','checker_passed','passed','strict_passed','unresolved',
                         'pass_fraction_planned_lower','pass_fraction_planned_upper','wilson_95'):
                if not same(summary.get('modes',{}).get(mode,{}).get(name),metrics[name]):differences.append('modes.'+mode+'.'+name)
            expected = statistics_for([a for a in attempts.values() if a['mode'] == mode],calls,len(m['task_ids']))
            if not same(summary.get('performance',{}).get(mode),expected):differences.append('performance.'+mode)
        exported = []
        for handle, row in attempts.items():
            base,repeat = row['task'].rsplit('@',1)
            exported.append({'manifest_fingerprint':m['manifest_fingerprint'],'model':m['model'],'handle':handle,
                             'mode':row['mode'],'key':row['task'],'task':base,'repeat':int(repeat),
                             'result':row['result'],'candidate':row['candidate'],'grade':row['grade']})
        if not same(summary.get('attempts'),exported):differences.append('attempts')
        matrix = []
        bases = list(dict.fromkeys(k.rsplit('@',1)[0] for k in m['task_ids']))
        for key in m['task_ids']:
            base,repeat = key.rsplit('@',1)
            matrix.append({'key':key,'task':base,'repeat':int(repeat),'modes':{
                mode:statistics_for([a for a in attempts.values() if a['task'] == key and a['mode'] == mode],calls,1) for mode in MODES}})
        tasks = {base:{mode:statistics_for([a for a in attempts.values() if a['task'].rsplit('@',1)[0] == base and a['mode'] == mode],calls,sum(key.rsplit('@',1)[0]==base for key in m['task_ids'])) for mode in MODES} for base in bases}
        repeats = {str(n):{mode:statistics_for([a for a in attempts.values() if a['task'].endswith('@'+str(n)) and a['mode'] == mode],calls,sum(key.endswith('@'+str(n)) for key in m['task_ids'])) for mode in MODES} for n in range(1,m['settings']['repeats']+1)}
        for name,value in (('matrix',matrix),('tasks',tasks),('repeats',repeats)):
            if not same(summary.get(name),value):differences.append(name)
        summary_report = {'present':True,'sha256':digest(summary_raw),'aligned_with_snapshot':not differences,'differences':differences}
    if require_complete:
        check(complete,'Experiment is incomplete; all preregistered slots remain in denominator')
        check(sources['checked'],'Final audit requires --source-root')
        check(summary_report['present'] and summary_report['aligned_with_snapshot'],'Summary missing or disagrees with journal replay')
    return {'auditor':'independent-stdlib-planning-recovery-ab-v1','auditor_code_sha256':digest(read(Path(__file__),1048576)),
            'captured_at_utc':datetime.now(timezone.utc).isoformat(),'valid_journal_prefix':True,
            'manifest_fingerprint':m['manifest_fingerprint'],'manifest_file_sha256':digest(manifest_raw),
            'phase':m['phase'],'benchmark':m['settings']['benchmark'],'dataset_sha256':m['dataset_sha256'],'model':m['model'],
            'snapshot':{'bytes':len(raw),'sha256':digest(raw),'complete_prefix_sha256':digest(prefix),'events':count,
                        'last_event_fingerprint':previous,'incomplete_tail_bytes':len(tail)},
            'planned_solutions':len(planned),'started':len(attempts),'finished':sum(a['result'] is not None for a in attempts.values()),
            'graded':sum(a['grade'] is not None for a in attempts.values()),'complete':complete,'budget':costs,'budget_grants':grants,'modes':modes,
            'cohort':{'native_task_keys':len(m['task_ids']),'full_task_keys':len(m['settings'].get('full_task_ids',m['task_ids'])),
                      'reused_task_keys':len(m['settings'].get('reuse_task_ids',[])),
                      'reuse_content_verified':False,'scope':'Native journal only; referenced older phases require an independent union audit'},
            'source':sources,'artifacts':{'observations_checked':len(artifacts),'files':sum(a['files'] for a in artifacts),
                                        'decoded_bytes':sum(a['raw_bytes'] for a in artifacts)},
            'transcripts':transcripts,'summary':summary_report,
            'never_started':[{'mode':mode,'task':task} for mode,task in planned if (mode,task) not in keys],
            'unfinished_handles':[h for h,a in attempts.items() if a['result'] is None],
            'unsettled_tickets':[t for t,c in calls.items() if c['usage'] is None],
            'limitations':['Process restarts are not journal events; process-level no-resume attestation is unavailable.',
                          'Missing responses do not erase known usage or held reservations. A complete-zero settlement without response may reflect a proven-unsent bridge failure; this data alone cannot prove why.',
                          'Artifact hashing validates saved data, not correctness or a fresh independent grader execution.',
                          'Admission reservations are not authoritative provider billing.',
                          'Budget approval references are operator assertions with immutable hashes, not cryptographic proof of user authorization.',
                          'Reuse declarations preserve old charges; this native audit does not attest referenced old phase contents or source comparability.'],
            'candidate_execution':False,'paid_calls_by_auditor':0,'journal_mutated':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign',required=True,type=Path)
    parser.add_argument('--source-root',type=Path)
    parser.add_argument('--require-complete',action='store_true')
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.campaign,source_root=args.source_root,require_complete=args.require_complete)
        if args.output:
            with args.output.open('x') as stream:
                json.dump(result,stream,indent=2,allow_nan=False)
                stream.write('\n')
        else:
            print(json.dumps(result,indent=2,allow_nan=False))
    except (AuditError,OSError,ValueError,KeyError,TypeError,UnicodeError,RecursionError) as exc:
        parser.exit(2,str(exc)+'\n')


if __name__ == '__main__':
    main()
