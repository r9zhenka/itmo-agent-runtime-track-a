"""Independent three-ledger union: pilot72 + closed stop100 + untouched tail62.

Stdlib and independent evidence readers only. No runtime/campaign imports,
Docker/model/grader/candidate execution, old-data changes or synthetic retries.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from audit_recovery import audit, frozen_manifest
from seal_stop100 import validate_prefix, snapshot
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'planning-full'))
from aggregate_full import aggregate as original_union, original_phase
from analyze_results import quality, strict_outcome, checker_pass, timing
from audit_experiment import check, decode, digest, encode, read, safe_name, MODES


def verify_archive(root, manifest):
    ref=manifest['settings']['reuse_refs'][1]
    archive=root.joinpath(*safe_name(ref['archive_root']))
    blobs={key:read(archive/name) for key,name in [('manifest_sha256','manifest.json'),('journal_sha256','events.jsonl'),
           ('summary_sha256','summary.json'),('export_sha256','export.json'),('audit_sha256','audit.json')]}
    check(all(digest(raw)==ref[key] for key,raw in blobs.items()),'Sealed stop metadata changed')
    seal=decode(blobs['export_sha256'])
    check(seal['seal']=='planning-baf-stop100-v1' and seal['seal_complete'] is True and seal['complete'] is False
          and seal['parent_ref']==manifest['settings']['parent_ref'],'Partial seal identity/binding differs')
    current=snapshot(archive,exclude_writer_lock=False)
    actual={item['path']:item for item in current['file_index']}
    index={item['path']:item for item in seal['file_index']}
    check(len(index)==len(seal['file_index'])==seal['files'] and sum(item['bytes'] for item in index.values())==seal['bytes']
          and set(actual)==set(index)|{'audit.json','export.json'}
          and all(actual[name]==entry for name,entry in index.items())
          and current['directories']==seal['directories'],'Missing, extra or mutated sealed raw files/directories')
    check(decode(blobs['manifest_sha256'])==manifest['settings']['parent_manifest'],'Embedded parent differs from original bytes')
    return archive,blobs,seal


def pair_counts(rows,keys,checker=False):
    index={(r['mode'],r['key']):r for r in rows}
    def outcome(row):
        if row is None or checker and row['grade'] is None:return None
        return checker_pass(row) if checker else strict_outcome(row)
    result=dict(planned_pairs=len(keys),resolved_pairs=0,candidate_wins=0,reference_wins=0,
                ties_both_pass=0,ties_both_fail=0,unresolved_pairs=0)
    for key in keys:
        left,right=(outcome(index.get((mode,key))) for mode in MODES)
        name=('unresolved_pairs' if left is None or right is None else 'candidate_wins' if right and not left
              else 'reference_wins' if left and not right else 'ties_both_pass' if left else 'ties_both_fail')
        result[name]+=1;result['resolved_pairs']+=name!='unresolved_pairs'
    return result


def union_rows(phases,full_keys):
    rows=[row for phase in phases for row in phase['attempts']]
    check(len({(row['mode'],row['key']) for row in rows})==len(rows),'Historical/native slots overlap; no retry/cherry-pick is allowed')
    check(all(row['key'] in full_keys and row['mode'] in MODES for row in rows),'Unexpected full-cohort slot')
    sums={key:sum(phase['budget'][key] for phase in phases) for key in
          ('charged_tokens','known_tokens','held_tokens','unknown_calls','model_calls_started')}
    sums['partial_reported_overlap_tokens']=sums['known_tokens']+sums['held_tokens']-sums['charged_tokens']
    return {'full_planned_solutions':2*len(full_keys),'started':len(rows),'never_started':2*len(full_keys)-len(rows),
            'policies':{mode:quality([row for row in rows if row['mode']==mode],len(full_keys)) for mode in MODES},
            'strict_paired':pair_counts(rows,full_keys),'checker_paired':pair_counts(rows,full_keys,True),
            'combined_budget':sums,
            'phase_tables':[{'phase':label,'manifest_fingerprint':phase['manifest_fingerprint'],
                'policies':{mode:{'quality':quality([row for row in phase['attempts'] if row['mode']==mode],planned),
                                  'timing':timing([row for row in phase['attempts'] if row['mode']==mode]),
                                  'tokens':phase['performance'][mode]} for mode in MODES}}
                for label,phase,planned in zip(('historical_pilot','original_stop100','recovery_epoch'),phases,(36,50,31))],
            'per_task':[{'task':base,'policies':{mode:quality([row for row in rows if row['task']==base and row['mode']==mode],3) for mode in MODES}}
                        for base in dict.fromkeys(key.rsplit('@',1)[0] for key in full_keys)]}


def aggregate(campaign,*,source_root,old_source_root,require_complete=False):
    root,old_root,campaign=Path(source_root).resolve(),Path(old_source_root).resolve(),Path(campaign)
    native=audit(campaign,source_root=root,require_complete=require_complete)
    check(native['summary']['present'] and native['summary']['aligned_with_snapshot'],'Recovery summary absent/stale')
    raw=read(campaign/'manifest.json');manifest=frozen_manifest(raw)
    summary_raw=read(campaign/'summary.json');summary=decode(summary_raw)
    check(digest(raw)==native['manifest_file_sha256'] and digest(summary_raw)==native['summary']['sha256']
          and digest(read(campaign/'events.jsonl'))==native['snapshot']['sha256'],'Native inputs moved after audit')
    archive,blobs,seal=verify_archive(root,manifest)
    # Original106 is checked from its explicit unchanged checkout, never from new109.
    previous=original_union(archive,source_root=old_root,require_complete=False)
    validate_prefix(previous,manifest['settings']['parent_manifest'],blobs['audit_sha256'],blobs['journal_sha256'])
    parent=manifest['settings']['parent_manifest']
    pilot_m,pilot,pilot_rows,pilot_receipt=original_phase(root,parent)
    check(pilot_receipt==previous['original_receipts'],'Pilot bytes differ between original/new source roots')
    stop=decode(blobs['summary_sha256'])
    refs=manifest['settings']['reuse_refs']
    for ref,phase in zip(refs,[pilot,stop]):
        check(ref['task_ids']==(pilot_m['task_ids'] if ref['kind']=='pilot' else seal['stop_ref_base']['task_ids']),
              'Historical keyset changed')
        for key in ('charged_tokens','known_tokens','held_tokens','unknown_calls'):
            check(ref[key]==phase['budget'][key],'Historical costs lost or counted twice')
    check(pilot['budget']['held_tokens']+stop['budget']['held_tokens']==260000,'Historical unknown reserves lost')
    full=manifest['settings']['full_task_ids']
    check(set(pilot_m['task_ids']).isdisjoint(seal['stop_ref_base']['task_ids'])
          and not (set(manifest['task_ids']) & (set(pilot_m['task_ids'])|set(seal['stop_ref_base']['task_ids'])))
          and set(full)==set(pilot_m['task_ids'])|set(seal['stop_ref_base']['task_ids'])|set(manifest['task_ids']),
          'Three-phase key partition overlaps or omits planned slots')
    result=union_rows([pilot,stop,summary],full)
    complete=native['complete'] and result['started']==234
    check(not require_complete or complete,'Full three-phase union remains incomplete')
    check(result['combined_budget']['charged_tokens']==4515350+native['budget']['charged_tokens']
          and result['combined_budget']['charged_tokens']<=9000000,'Three-phase cap/charge mismatch')
    check(digest(read(campaign/'events.jsonl'))==native['snapshot']['sha256']
          and digest(read(campaign/'summary.json'))==digest(summary_raw),'Recovery inputs moved while aggregating')
    return {'aggregate':'independent-planning-recovery-three-phase-v1','captured_at_utc':datetime.now(timezone.utc).isoformat(),
            'full_complete':complete,'native_complete':native['complete'],'benchmark':'baf',
            'model':manifest['model'],'manifest_fingerprint':manifest['manifest_fingerprint'],
            'native_audit':native,'original_stop_audit':previous['native_audit'],'pilot_receipts':pilot_receipt,
            'stop_seal_sha256':refs[1]['export_sha256'],**result,
            'timing_policy':'Three separate operational phases; no pooled speed ratio or unchanged-infrastructure claim',
            'limitations':['Fixed repeated tasks, not independent sampled tasks or causal policy superiority.',
                          'Original FAILs and unknown holds retained; no model events imported into recovery.',
                          'VM restart/new proxy CID is an explicit epoch; preserved model/profile hashes do not erase temporal confounds.',
                          'No candidate/reference/grade rerun; saved grades are read as data. Admission charge is not an invoice.'],
            'paid_calls':0,'docker_calls':0,'candidate_execution':False,'input_mutations':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign',type=Path,required=True)
    parser.add_argument('--source-root',type=Path,required=True)
    parser.add_argument('--old-source-root',type=Path,required=True)
    parser.add_argument('--require-complete',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try:
        result=aggregate(args.campaign,source_root=args.source_root,old_source_root=args.old_source_root,require_complete=args.require_complete)
        with args.output.open('x') as stream:json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
    except (ValueError,OSError,KeyError,TypeError,UnicodeError,RecursionError) as exc:parser.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
