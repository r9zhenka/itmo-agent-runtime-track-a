"""Seal ONLY the exact closed recovery4 prefix; never claim full completion.

Independent data readers plus reviewed copy/scanner primitives, no runtime,
provider/Docker/SSH/candidate/grader execution or historical writes.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from audit_recovery import audit
from aggregate_recovery import aggregate
from export_completed import PINS, metadata, encoded, HELPER_PATHS
from seal_stop100 import check_root, snapshot, content_equal, lock_campaign, write_bytes, scan_content, PATTERNS
from audit_experiment import check, decode, digest, read

PIN = PINS['recovery']
PREFIX_SHA = 'b07dd775c3b66feaa9f91c359d100661d3c7984c2d36072938eacc6556d6f8fa'
PREFIX_BYTES = 11325
PREFIX_EVENTS = 20
DESTINATION = Path(__file__).resolve().parent / 'final-raw/recovery-stop4'


def validate_stop(blobs, native, union):
    manifest = decode(blobs['manifest.json'])
    check(digest(blobs['manifest.json']) == PIN['manifest_sha256']
          and manifest['manifest_fingerprint'] == PIN['manifest_fingerprint']
          and manifest['phase'] == PIN['phase']
          and manifest['settings']['source_fingerprint'] == PIN['source_fingerprint']
          and len(manifest['settings']['source_sha256']) == 109, 'Wrong frozen paid recovery manifest/source109')
    check(len(blobs['events.jsonl']) == PREFIX_BYTES and digest(blobs['events.jsonl']) == PREFIX_SHA,
          'Not the exact original stop4 journal; cannot reseal another prefix')
    for proof in (native, union['native_audit']):
        check(proof['phase'] == PIN['phase'] and proof['benchmark'] == 'baf'
              and proof['manifest_fingerprint'] == PIN['manifest_fingerprint']
              and proof['valid_journal_prefix'] is True and proof['complete'] is False
              and proof['started'] == proof['finished'] == proof['graded'] == 4
              and proof['planned_solutions'] == 62 and len(proof['never_started']) == 58
              and not proof['unfinished_handles'] and not proof['unsettled_tickets']
              and proof['snapshot']['bytes'] == PREFIX_BYTES and proof['snapshot']['events'] == PREFIX_EVENTS
              and proof['snapshot']['sha256'] == proof['snapshot']['complete_prefix_sha256'] == PREFIX_SHA
              and proof['snapshot']['incomplete_tail_bytes'] == 0,
              'Need exact closed4/62, never_started58, no orphan/unsettled work')
        check(proof['source'] == {'manifest_files':109,'checked':True,'inventory_checked':True},
              'Frozen source109 was not verified')
        check(proof['budget']['charged_tokens'] == proof['budget']['held_tokens'] == 520000
              and proof['budget']['known_tokens'] == 0 and proof['budget']['unknown_calls'] == 4
              and proof['budget']['model_calls_started'] == 4
              and proof['budget']['token_budget'] == 4484650
              and proof['budget']['granted_tokens'] == proof['budget']['budget_grants'] == 0,
              'Stop4 unknown charges were erased, duplicated or changed')
        check(proof['manifest_file_sha256'] == digest(blobs['manifest.json'])
              and proof['summary']['present'] is True and proof['summary']['aligned_with_snapshot'] is True
              and proof['summary']['sha256'] == digest(blobs['summary.json']), 'Audit does not bind exact manifest/summary bytes')
    check(union['full_complete'] is False and union['native_complete'] is False
          and union['full_planned_solutions'] == 234 and union['started'] == 176 and union['never_started'] == 58
          and union['combined_budget']['charged_tokens'] == 5035350
          and union['combined_budget']['held_tokens'] == 780000
          and union['combined_budget']['unknown_calls'] == 6,
          'Three-phase partial coverage or retained historical reserves differ')


def fresh(campaign, source_root, old_source_root):
    native = audit(campaign, source_root=source_root, require_complete=False)
    union = aggregate(campaign, source_root=source_root, old_source_root=old_source_root, require_complete=False)
    return native, union


def seal(campaign, *, source_root, old_source_root, destination):
    campaign, source_root, old_source_root = map(check_root, (campaign, source_root, old_source_root))
    destination = Path(destination).absolute()
    check(destination == DESTINATION and not destination.exists() and not destination.is_symlink(),
          'Require NEW exact final-raw/recovery-stop4 destination')
    check_root(destination.parent)
    check(not destination.is_relative_to(campaign) and not campaign.is_relative_to(destination), 'Output overlaps original campaign')
    with ExitStack() as stack:
        lock_path, device, inode = lock_campaign(stack, campaign)
        helpers = (*HELPER_PATHS, Path(__file__).resolve())
        helper_hashes = {str(path.relative_to(Path(__file__).resolve().parents[3])):digest(read(path,1048576)) for path in helpers}
        blobs = metadata(campaign)
        native, union = fresh(campaign, source_root, old_source_root)
        validate_stop(blobs, native, union)
        check(metadata(campaign) == blobs, 'Raw metadata moved during audit')
        before = snapshot(campaign)
        destination.mkdir(mode=0o700)
        write_bytes(destination/'_INCOMPLETE', b'Closed partial seal not ready until export.json exists and this marker is absent.\n')
        copied = snapshot(campaign, destination=destination/'raw')
        check(copied == before and content_equal(snapshot(destination/'raw',exclude_writer_lock=False),before),
              'Copied raw bytes differ from original closed prefix')
        check(snapshot(campaign) == before and metadata(campaign) == blobs, 'Original raw tree changed during copy')
        native, union = fresh(campaign, source_root, old_source_root)
        validate_stop(blobs, native, union)
        check(snapshot(campaign) == before and metadata(campaign) == blobs, 'Original raw tree changed during final audit')
        info = os.stat(lock_path, follow_symlinks=False)
        check((info.st_dev,info.st_ino) == (device,inode), 'Writer lock was replaced')
        check(all(digest(read(path,1048576)) == helper_hashes[str(path.relative_to(Path(__file__).resolve().parents[3]))]
                  for path in helpers), 'Independent helper code changed')
        native_raw, union_raw = encoded(native), encoded(union)
        scan_content(native_raw);scan_content(union_raw)
        write_bytes(destination/'audit.json',native_raw);write_bytes(destination/'union.json',union_raw)
        receipt = {'seal':'planning-recovery-closed-stop4-v1','seal_complete':True,'complete':False,'full_complete':False,
            'captured_at_utc':datetime.now(timezone.utc).isoformat(), **PIN,
            'prefix_sha256':PREFIX_SHA,'prefix_bytes':PREFIX_BYTES,'prefix_events':PREFIX_EVENTS,
            'closed_started':4,'native_planned':62,'never_started':58,
            'full_union_started':176,'full_union_planned':234,
            'native_charge':520000,'native_held':520000,'native_unknown_calls':4,
            'raw_subdir':'raw','file_index':before['file_index'],'directories':before['directories'],
            'files':before['files'],'bytes':before['bytes'],'excluded':before['excluded'],
            'auxiliary':{'audit.json':{'bytes':len(native_raw),'sha256':digest(native_raw)},
                         'union.json':{'bytes':len(union_raw),'sha256':digest(union_raw)}},
            'helper_sha256':helper_hashes,'files_identical_to_source':True,'source_raw_modified':False,
            'content_pattern_scan':{key:0 for key in PATTERNS},
            'scan_limit':'Reviewed bounded raw/JSON/JSONL/decoded-bundle pattern scan, not a credential-safety guarantee',
            'scope':'Closed PARTIAL4/62, all original errors/unknown holds preserved; remaining58 untouched, no full score claim',
            'paid_calls':0,'docker_calls':0,'candidate_execution':False}
        scan_content(encoded(receipt));write_bytes(destination/'export.json',encoded(receipt))
        (destination/'_INCOMPLETE').unlink()
        return receipt


def verify(archive):
    archive = check_root(archive)
    check(set(os.listdir(archive)) == {'raw','audit.json','union.json','export.json'}, 'Missing, extra or incomplete seal entries')
    raw = read(archive/'export.json');receipt=decode(raw)
    check(receipt['seal'] == 'planning-recovery-closed-stop4-v1' and receipt['seal_complete'] is True
          and receipt['complete'] is False and receipt['full_complete'] is False, 'Not a closed PARTIAL stop4 seal')
    for key,value in PIN.items():check(receipt[key] == value, 'Wrong original paid recovery identity')
    check(receipt['prefix_sha256'] == PREFIX_SHA and receipt['prefix_bytes'] == PREFIX_BYTES
          and receipt['prefix_events'] == PREFIX_EVENTS and receipt['closed_started'] == 4
          and receipt['native_planned'] == 62 and receipt['never_started'] == 58
          and receipt['excluded'] == ['.writer.lock'], 'Wrong partial prefix/coverage/exclusions')
    current = snapshot(archive/'raw',exclude_writer_lock=False)
    original = {key:receipt[key] for key in ('file_index','directories','files','bytes')}
    check(content_equal(current,original), 'Raw partial seal bytes differ')
    check(set(receipt['auxiliary']) == {'audit.json','union.json'}, 'Unexpected auxiliary paths')
    proofs = {}
    for name,item in receipt['auxiliary'].items():
        data=read(archive/name)
        check(set(item)=={'bytes','sha256'} and len(data)==item['bytes'] and digest(data)==item['sha256'], 'Partial audit/union SHA differs')
        scan_content(data);proofs[name]=decode(data)
    validate_stop(metadata(archive/'raw'),proofs['audit.json'],proofs['union.json'])
    scan_content(raw)
    return {'verified':True,'seal_complete':True,'complete':False,'closed_started':4,'never_started':58,
            'files':current['files'],'export_receipt_sha256':digest(raw),'candidate_execution':False,'paid_calls':0,'docker_calls':0,
            'scope':'Portable byte consistency of the exact closed partial prefix; authenticity requires externally committed hashes'}


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    command=sub.add_parser('seal');command.add_argument('--campaign',type=Path,required=True)
    command.add_argument('--source-root',type=Path,required=True);command.add_argument('--old-source-root',type=Path,required=True)
    command.add_argument('--destination',type=Path,required=True)
    sub.add_parser('verify').add_argument('--archive',type=Path,required=True)
    args=parser.parse_args()
    try:
        if args.action=='seal':
            result=seal(args.campaign,source_root=args.source_root,old_source_root=args.old_source_root,destination=args.destination)
            result={key:result[key] for key in ('seal_complete','complete','closed_started','never_started','files')}
        else:result=verify(args.archive)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError,OSError,KeyError,TypeError,UnicodeError,RecursionError) as exc:parser.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
