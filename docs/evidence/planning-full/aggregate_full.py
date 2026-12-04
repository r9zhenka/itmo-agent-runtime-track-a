"""Independent read-only union of sealed pilot data and a new native campaign.

This tool imports only its sibling independent evidence readers and stdlib. It
never imports a runtime/ledger, executes a candidate, contacts a model or Docker,
or writes an input. --output creates a NEW report. Timing stays separated by
phase; the full union is not a fresh uniform experiment.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from audit_experiment import (AuditError, MODES, audit, budget, campaign_read, check,
                              decode, digest, encode, frozen_manifest, read, safe_name)
from analyze_results import (accounting, analyze_summary, checker_pass, quality,
                             strict_outcome, timing, validate_rows)

# Independently frozen original file bytes from the committed pilot archives;
# no seal or compatibility code is imported from the campaign implementation.
PILOT_SEALS = {
    'baf': {
        'manifest_sha256':'4821fd8313476eeac95fb65d12f6853791b46858e6923ab0d4b04d0ee0b8fe7c',
        'journal_sha256':'f8fe3c90d9aec3c472ecf864858158588f39c4e7c883bce63908c15f85feaeda',
        'summary_sha256':'4ac8873f9359320a226b806349437d06f0da7b32444f4531cdaca54ece758be2',
        'export_sha256':'e5486bcdba77292f6b1c7cb30b62053d04c5d1e1ed271cec178c1dc202e23f55',
        'audit_sha256':'72d933bff892e6a928e2e5e998895a9651ad09b1d02b4ac22c11cf62c600a377'},
    'humaneval': {
        'manifest_sha256':'9e5a8b04ad9b7afc79974ec34aa7ed71bb98e09804e1bd12603d3d3b451360e6',
        'journal_sha256':'d968469113232703826bf3cbe9e3527c1ce4259d1b4d90114d972de23d847e28',
        'summary_sha256':'81221f26f6afa7e822529336bdccf47278e67cca53170fa1cfaa1f9b36258bc3',
        'export_sha256':'914843b87c84f628dea98f9ea487a058613f385397a2d7779153f0d0c46819b0',
        'audit_sha256':'5248f2b76450704fba2aa1e01d64ad979ad64a10c911437f35bac2a419ca5974'}}
COLLECTOR_CHANGES = {'external_benchmarks/campaign.py',
                     'external_benchmarks/experiment_guard.py','scripts/planning_experiment.py'}
ADDITIONS = {'external_benchmarks/full_planning_campaign.py','external_benchmarks/planning_reuse.py',
             'scripts/full_planning_experiment.py','scripts/full_planning_supervisor.py'}
MODEL_FIELDS = ('image_id','compose_project','service','mode','model','base_parameters',
                'applied_parameters','ephemeral_model_proxy','server_extra_sha256','applied_extra_sha256')
CONTROLLER_FIELDS = ('controller_python','controller_system','controller_kernel','controller_architecture')


def compatibility(old, new):
    """Recompute observable compatibility; immutable old code need not equal collectors."""
    before, after = old['source_sha256'], new['source_sha256']
    check(set(before) <= set(after), 'Reused source file removed')
    added = set(after)-set(before)
    check(added <= ADDITIONS, 'Unapproved new execution source in reused comparison')
    protected = {p:v for p,v in before.items() if p not in COLLECTOR_CHANGES}
    check(all(after[p] == sha for p,sha in protected.items()), 'Protected runtime/tool/checker source changed')
    changes = {p:{'previous':before[p],'current':after[p]} for p in sorted(COLLECTOR_CHANGES)
               if before.get(p) != after.get(p)}
    for name in ('sandbox_image','grader_image','sandbox_profile','grader_profile',*CONTROLLER_FIELDS):
        check(old.get(name) == new.get(name) and name in old and name in new,
              'Reused environment/profile differs: '+name)
    a, b = old['model_proxy'], new['model_proxy']
    check(all(a.get(k) == b.get(k) for k in MODEL_FIELDS), 'Reused model settings differ')
    check(b.get('mode') == 'live' and b.get('health') == 'ok', 'Current model profile is not live/healthy')
    check(all(new['fixtures'].get(k) == value for k,value in old['fixtures'].items()), 'Reused prompt/fixture changed')
    fixture_hash = digest(encode(old['fixtures']))
    check(fixture_hash == old['fixture_fingerprint'], 'Original fixture self hash differs')
    return {'version':'planning-pilot-compat-v1','source_phase':'planning-ab-v1',
            'protected_source_files':len(protected),'protected_source_fingerprint':digest(encode(protected)),
            'collector_changes':changes,'added_source_files':{p:after[p] for p in sorted(added)},
            'model_profile':{k:b[k] for k in MODEL_FIELDS},
            'previous_proxy_container_id':a.get('container_id'),'current_proxy_container_id':b.get('container_id'),
            'sandbox_image':new['sandbox_image'],'grader_image':new['grader_image'],
            'sandbox_profile_sha256':digest(encode(new['sandbox_profile'])),
            'grader_profile_sha256':digest(encode(new['grader_profile'])),
            'controller':{k:new[k] for k in CONTROLLER_FIELDS},'fixture_fingerprint':fixture_hash}


def original_phase(source_root, manifest):
    source_root = Path(source_root).resolve()
    benchmark = manifest['settings']['benchmark']
    ref = manifest['settings']['reuse_refs'][0]
    expected_path = 'docs/evidence/planning-v2/'+benchmark
    check(ref['archive_root'] == expected_path, 'Only the committed original pilot archive is reusable')
    archive = source_root.joinpath(*safe_name(expected_path))
    base = archive.parent
    paths = {'manifest_sha256':archive/'manifest.json','journal_sha256':archive/'events.jsonl',
             'summary_sha256':archive/'summary.json','export_sha256':base/f'export-{benchmark}.json',
             'audit_sha256':base/f'audit-{benchmark}-final.json'}
    blobs = {key:campaign_read(source_root,path) for key,path in paths.items()}
    seals = {key:digest(raw) for key,raw in blobs.items()}
    check(seals == PILOT_SEALS[benchmark] and all(ref[key] == value for key,value in seals.items()),
          'Original archive seal/reference mismatch')
    old, summary, receipt, export = (decode(blobs[k]) for k in
        ('manifest_sha256','summary_sha256','audit_sha256','export_sha256'))
    check(digest(encode({k:v for k,v in old.items() if k!='manifest_fingerprint'})) == old['manifest_fingerprint'],
          'Original manifest self hash mismatch')
    check(old['phase'] == 'planning-ab-v1' and old['modes'] == MODES
          and old['settings']['benchmark'] == benchmark and old['model'] == manifest['model']
          and old['seed'] == manifest['seed'] and old['manifest_fingerprint'] == ref['manifest_fingerprint'],
          'Original phase/model/identity differs')
    if benchmark == 'humaneval':
        check(old['dataset_sha256'] == manifest['dataset_sha256'], 'HumanEval dataset changed')
    check(summary['complete'] is True and receipt['complete'] is True
          and receipt['valid_journal_prefix'] is True and receipt['summary']['aligned_with_snapshot'] is True
          and not receipt['unfinished_handles'] and not receipt['unsettled_tickets']
          and receipt['snapshot']['incomplete_tail_bytes'] == 0, 'Original phase is incomplete/unaudited')
    check(summary['budget'] == receipt['budget'], 'Original costs differ from original journal audit')
    check(receipt['snapshot']['sha256'] == seals['journal_sha256']
          and receipt['manifest_file_sha256'] == seals['manifest_sha256']
          and receipt['summary']['sha256'] == seals['summary_sha256'], 'Original audit does not bind original bytes')
    check(export['files_identical_to_source'] is True and export['complete'] is True
          and len(export['file_index']) == export['files'], 'Original export is incomplete')
    indexed=set(); exported_bytes=0
    for item in export['file_index']:
        name=item['path'];safe_name(name)
        check(name not in indexed, 'Duplicate original export path')
        indexed.add(name)
        raw=campaign_read(archive,archive.joinpath(*safe_name(name)))
        check(type(item['bytes']) is int and len(raw)==item['bytes'] and digest(raw)==item['sha256'],
              'Original saved artifact/transcript changed: '+name)
        exported_bytes+=len(raw)
    check(exported_bytes==export['bytes'], 'Original export byte count differs')
    check(set(old['task_ids'])==set(ref['task_ids'])==set(manifest['settings']['reuse_task_ids']),
          'Original task keys differ from reused partition')
    rows=validate_rows(summary,set(old['task_ids']))
    check(len(rows)==2*len(old['task_ids']) and {(r['mode'],r['key']) for r in rows}
          =={(mode,key) for mode in MODES for key in old['task_ids']}
          and all(r['result'] is not None and r['grade'] is not None for r in rows), 'Original paired coverage differs')
    costs=summary['budget']
    for key,oldkey in (('charged_tokens','charged_tokens'),('known_tokens','known_tokens'),('held_tokens','held_tokens'),
                       ('unknown_calls','unknown_calls'),('model_calls','model_calls_started')):
        check(ref[key]==costs[oldkey], 'Retained original costs differ: '+key)
    per_policy={mode:accounting(summary['performance'][mode]) for mode in MODES}
    for key,policykey in (('charged_tokens','charged_tokens'),('known_tokens','reported_tokens'),('held_tokens','held_tokens'),
                          ('unknown_calls','unknown_calls'),('model_calls_started','model_calls')):
        check(costs[key]==sum(per_policy[mode][policykey] for mode in MODES), 'Original policy accounting differs')
    actual_compat=compatibility(old['settings'],manifest['settings'])
    check(actual_compat==ref['compatibility'] and digest(encode(actual_compat))==ref['compatibility_sha256'],
          'Independent observable compatibility differs from declared receipt')
    return old,summary,rows,{'archive_root':expected_path,**seals,'exported_files_checked':len(indexed),
                            'exported_bytes_checked':exported_bytes,'compatibility':actual_compat}


def pair_counts(rows,keys):
    by_key={(r['mode'],r['key']):r for r in rows}
    result={'planned_pairs':len(keys),'resolved_pairs':0,'candidate_wins':0,'reference_wins':0,
            'ties_both_pass':0,'ties_both_fail':0,'unresolved_pairs':0}
    for key in keys:
        a,b=(strict_outcome(by_key.get((mode,key))) for mode in MODES)
        label=('unresolved_pairs' if a is None or b is None else 'candidate_wins' if b and not a
               else 'reference_wins' if a and not b else 'ties_both_pass' if a else 'ties_both_fail')
        result[label]+=1
        if label!='unresolved_pairs':result['resolved_pairs']+=1
    result['ties']=result['ties_both_pass']+result['ties_both_fail']
    return result


def phase_metrics(summary,rows):
    return {'phase':summary['phase'],'manifest_fingerprint':summary['manifest_fingerprint'],
            'source_fingerprint':summary['settings'].get('source_fingerprint'),
            'planned_solutions':summary['planned_solutions'],'complete':summary['complete'],
            'budget':summary['budget'],'policies':{
                mode:{'quality':quality([r for r in rows if r['mode']==mode],summary['planned_solutions']//2),
                      'timing':timing([r for r in rows if r['mode']==mode]),
                      'tokens':accounting(summary['performance'][mode])} for mode in MODES}}


def aggregate(campaign, *, source_root, require_complete=False):
    native_audit=audit(campaign,source_root=source_root,require_complete=require_complete)
    check(native_audit['summary']['present'] and native_audit['summary']['aligned_with_snapshot'],
          'Native summary missing/stale; capture a stable journal/summary snapshot')
    manifest=frozen_manifest(read(Path(campaign)/'manifest.json',1048576))
    native=decode(read(Path(campaign)/'summary.json'))
    native_analysis=analyze_summary(native)
    # Detect changes between the native audit and these later reads.
    check(digest(read(Path(campaign)/'manifest.json',1048576))==native_audit['manifest_file_sha256']
          and digest(read(Path(campaign)/'summary.json'))==native_audit['summary']['sha256']
          and digest(read(Path(campaign)/'events.jsonl'))==native_audit['snapshot']['sha256'],
          'Native capture changed while aggregating; retry a read-only stable snapshot')
    old,previous,old_rows,original=original_phase(source_root,manifest)
    native_rows=validate_rows(native,set(manifest['task_ids']))
    full=manifest['settings']['full_task_ids']
    check(not(set(old['task_ids']) & set(manifest['task_ids']))
          and set(old['task_ids'])|set(manifest['task_ids'])==set(full),'Full native/reused partition overlaps or omits keys')
    rows=old_rows+native_rows
    check(len({(r['mode'],r['key']) for r in rows})==len(rows), 'Duplicate full union attempt')
    combined={key:previous['budget'][key]+native['budget'][key] for key in
              ('charged_tokens','known_tokens','held_tokens','unknown_calls','model_calls_started')}
    combined.update(initial_token_budget=manifest['settings']['initial_total_token_budget'],
                    token_budget=previous['budget']['charged_tokens']+native['budget']['token_budget'],
                    granted_tokens=native['budget']['granted_tokens'],budget_grants=native['budget']['budget_grants'])
    check(combined['token_budget']==combined['initial_token_budget']+combined['granted_tokens'],
          'Full authorization or reused charge was double counted')
    combined['within_cap']=combined['charged_tokens']<=combined['token_budget']
    policies={mode:{'quality':quality([r for r in rows if r['mode']==mode],len(full))} for mode in MODES}
    if manifest['settings']['benchmark']=='humaneval':
        for mode in MODES:
            selected=[r for r in rows if r['mode']==mode]
            policies[mode]['humaneval_checks']={field:{
                'observed':sum(r['grade'] is not None and type(r['grade'].get(field)) is bool for r in selected),
                'checker_passed':sum(r['candidate'] is not None and r['grade'] is not None
                                     and r['grade'].get(field) is True for r in selected),
                'strict_passed':sum(r['candidate'] is not None and r['grade'] is not None
                                    and r['grade'].get(field) is True and r['result']['generation_success']
                                    and r['result']['cleanup_ok'] and r['result'].get('outcome','success')=='success' for r in selected)
            } for field in ('base_pass','plus_pass')}
    complete=native_audit['complete'] and len(rows)==2*len(full)
    check(not require_complete or complete,'Full union is incomplete')
    return {'aggregate':'independent-stdlib-planning-full-union-v1',
            'aggregator_code_sha256':digest(read(Path(__file__),1048576)),
            'captured_at_utc':datetime.now(timezone.utc).isoformat(),
            'benchmark':manifest['settings']['benchmark'],'model':manifest['model'],'seed':manifest['seed'],
            'full_complete':complete,'native_complete':native_audit['complete'],
            'full_planned_solutions':2*len(full),'started':len(rows),'never_started':2*len(full)-len(rows),
            'reused_solutions':len(old_rows),'native_solutions':len(native_rows),
            'policies':policies,'paired':pair_counts(rows,full),'combined_budget':combined,
            'phases':[phase_metrics(previous,old_rows),phase_metrics(native,native_rows)],
            'original_receipts':original,'native_audit':native_audit,
            'preserved_original_strict_failures':[{'mode':r['mode'],'key':r['key'],'handle':r['handle']}
                                                   for r in old_rows if strict_outcome(r) is False],
            'timing_policy':'Only phase-specific timings are reported; no pooled speed ratio across historical and new execution.',
            'limitations':['A sealed multi-phase extension, not fresh uniform full-cohort generation.',
                           'Observable compatibility excludes explicitly recorded collector changes and does not erase chronological/environment confounds.',
                           'Original failures and unknown token reservations are preserved, never retried or replaced.',
                           'Approval references do not cryptographically prove user authorization; known usage and admission holds are not an invoice.',
                           'Artifact bytes are hash checked as data; no candidates or graders are executed.'],
            'quality_is_not_pooled_across_benchmarks':True,'paid_calls':0,'candidate_execution':False,'input_mutations':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign',type=Path,required=True)
    parser.add_argument('--source-root',type=Path,required=True)
    parser.add_argument('--require-complete',action='store_true')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    try:
        report=aggregate(args.campaign,source_root=args.source_root,require_complete=args.require_complete)
        if args.output:
            with args.output.open('x') as stream:
                import json
                json.dump(report,stream,indent=2,allow_nan=False);stream.write('\n')
        else:
            import json
            print(json.dumps(report,indent=2,allow_nan=False))
    except (ValueError,OSError,KeyError,TypeError,UnicodeError,RecursionError) as exc:
        parser.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
