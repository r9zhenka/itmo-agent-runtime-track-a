"""Byte-export a COMPLETE paid recovery62 or historical HumanEval288 campaign.

Stdlib and independent data-only readers only. No runtime/ledger imports, Docker,
SSH, provider, candidate or grader execution. Native raw files are copied into
NEW/raw; audit/union/export receipts live beside raw, avoiding self references.
The independent audits require the appropriate unchanged source109/source106.
verify needs only the copied archive; rerun quality audits separately with source.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from seal_stop100 import (check_root, snapshot, content_equal, lock_campaign,
                          write_bytes, scan_content, PATTERNS)
from audit_recovery import audit as recovery_audit
from aggregate_recovery import aggregate as recovery_union
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'planning-full'))
from audit_experiment import audit as full_audit, check, decode, digest, read
from aggregate_full import aggregate as full_union

PINS = {
    'recovery': {
        'phase': 'planning-recovery-ab-v1', 'benchmark': 'baf', 'native_slots': 62,
        'full_slots': 234, 'historical_slots': 172, 'source_files': 109,
        'source_commit': 'def62d09ecc81fb712ef5d56a071b5c732192973',
        'source_fingerprint': '72fe69444c288019d5c148c7bd03b2e76824064585a70b92fecf31758e5c4885',
        'manifest_fingerprint': '50025a821ef808b5fe1b9b1d02d67812c896fcc7d96fc1ad09b28e85e9444138',
        'manifest_sha256': '920963cc64ff6fbf18e9c8cdeec908971f7621dfdb0d78f2a2e8a088d190cc19'},
    'humaneval': {
        'phase': 'planning-full-ab-v1', 'benchmark': 'humaneval', 'native_slots': 288,
        'full_slots': 328, 'historical_slots': 40, 'source_files': 106,
        'source_commit': 'beab3df93859fe83bd086f219f7113858e1f5404',
        'source_fingerprint': '02d00ab7565c7b0ad1ac68f80e913714432baa11190133104b82741d0ff29542',
        'manifest_fingerprint': '85bb86e379b1bfea21afc0147f763575563a3aa64b0503cc043da6a04e887963',
        'manifest_sha256': '8230793f5c7bd2c3b11bcdc8ae838e068b891da42e287268b7de2417e70d7707'},
}
AUXILIARY = {'audit.json', 'union.json', 'export.json'}
EXPORT_ROOT = Path(__file__).resolve().parent
HELPER_PATHS = (Path(__file__).resolve(), *(Path(__file__).resolve().parent/name for name in
    ('seal_stop100.py','audit_recovery.py','aggregate_recovery.py')),
    *(Path(__file__).resolve().parents[1]/'planning-full'/name for name in
    ('audit_experiment.py','aggregate_full.py','analyze_results.py')))
HE_CONTEXT = ('monitor-stop-38-audit.json', 'operational-resume-1796469225565981529.json',
              'operational-quiescent-check.json')


def encoded(value):
    return json.dumps(value, sort_keys=True, indent=2, allow_nan=False).encode() + b'\n'


def metadata(campaign):
    return {name: read(Path(campaign) / name) for name in ('manifest.json', 'events.jsonl', 'summary.json')}


def validate_metadata(kind, blobs, audit, union):
    pin = PINS[kind]
    manifest = decode(blobs['manifest.json'])
    check(digest(blobs['manifest.json']) == pin['manifest_sha256']
          and manifest['manifest_fingerprint'] == pin['manifest_fingerprint']
          and manifest['phase'] == pin['phase'] and manifest['settings']['benchmark'] == pin['benchmark']
          and manifest['settings']['source_fingerprint'] == pin['source_fingerprint']
          and len(manifest['settings']['source_sha256']) == pin['source_files'], 'Unexpected paid manifest/source identity')
    check(audit['phase'] == pin['phase'] and audit['benchmark'] == pin['benchmark']
          and audit['manifest_fingerprint'] == pin['manifest_fingerprint']
          and audit['valid_journal_prefix'] is True and audit['complete'] is True
          and audit['planned_solutions'] == audit['started'] == audit['finished'] == audit['graded'] == pin['native_slots']
          and not audit['never_started'] and not audit['unfinished_handles'] and not audit['unsettled_tickets']
          and audit['snapshot']['incomplete_tail_bytes'] == 0,
          'Need every native slot finished/graded and all RPC settlements; incomplete exports are forbidden')
    check(audit['source'] == {'manifest_files': pin['source_files'], 'checked': True, 'inventory_checked': True},
          'Appropriate frozen execution source must be independently verified')
    check(audit['manifest_file_sha256'] == digest(blobs['manifest.json'])
          and audit['snapshot']['sha256'] == digest(blobs['events.jsonl'])
          and audit['summary']['present'] is True and audit['summary']['aligned_with_snapshot'] is True
          and audit['summary']['sha256'] == digest(blobs['summary.json']), 'Native audit does not bind the exact raw metadata')
    check(union['benchmark'] == pin['benchmark'] and union['full_complete'] is True
          and union['native_complete'] is True and union['started'] == pin['full_slots']
          and union['full_planned_solutions'] == pin['full_slots'] and union['never_started'] == 0
          and union['native_audit']['manifest_file_sha256'] == audit['manifest_file_sha256']
          and union['native_audit']['snapshot']['sha256'] == audit['snapshot']['sha256']
          and union['native_audit']['summary']['sha256'] == audit['summary']['sha256'],
          'Full historical/native union is incomplete or belongs to another snapshot')
    return manifest


def audits(kind, campaign, source_root, old_source_root):
    if kind == 'recovery':
        check(old_source_root is not None, 'Recovery union requires an explicit unchanged source106 checkout')
        native = recovery_audit(campaign, source_root=source_root, require_complete=True)
        union = recovery_union(campaign, source_root=source_root, old_source_root=old_source_root, require_complete=True)
    else:
        check(old_source_root is None, 'HumanEval uses its source106 via --source-root; no recovery root is needed')
        native = full_audit(campaign, source_root=source_root, require_complete=True)
        union = full_union(campaign, source_root=source_root, require_complete=True)
    return native, union


def no_overlap(destination, inputs):
    for path in inputs:
        check(not destination.is_relative_to(path) and not path.is_relative_to(destination),
              'Output must not overlap the raw campaign or a source checkout')


def export_campaign(kind, campaign, *, source_root, destination, old_source_root=None):
    check(kind in PINS, 'Unknown completed campaign kind')
    campaign, source_root = check_root(campaign), check_root(source_root)
    if old_source_root is not None:
        old_source_root = check_root(old_source_root)
    destination = Path(destination).absolute()
    check(check_root(destination.parent) == destination.parent and not destination.exists() and not destination.is_symlink(),
          'Destination must be NEW under an existing nonsymlink directory')
    check(destination.is_relative_to(EXPORT_ROOT), 'Export destination must remain under NEW planning-recovery evidence')
    # Evidence may live inside its source checkout; only output/campaign overlap
    # is forbidden. Audited source inventory deliberately excludes docs/results.
    no_overlap(destination, [campaign])
    check(all(not destination.is_relative_to(source_root/name) for name in
              ('runtime','client','baf','external_benchmarks','scripts','contracts')),
          'Output cannot enter frozen execution-source packages')
    if old_source_root is not None:
        check(all(not destination.is_relative_to(old_source_root/name) for name in
                  ('runtime','client','baf','external_benchmarks','scripts','contracts')),
              'Output cannot enter old execution-source packages')
    with ExitStack() as stack:
        lock_path, device, inode = lock_campaign(stack, campaign)
        helper_hashes = {str(path.relative_to(Path(__file__).resolve().parents[3])):digest(read(path,1048576)) for path in HELPER_PATHS}
        before_metadata = metadata(campaign)
        context_root = check_root(source_root/'docs/evidence/planning-full') if kind == 'humaneval' else None
        context = {name: read(context_root/name) for name in HE_CONTEXT} if context_root else {}
        for raw in context.values(): scan_content(raw)
        native, union = audits(kind, campaign, source_root, old_source_root)
        validate_metadata(kind, before_metadata, native, union)
        check(metadata(campaign) == before_metadata, 'Raw metadata moved during complete-ledger auditing')
        before = snapshot(campaign)
        # All gates above must pass BEFORE any destination exists.
        destination.mkdir(mode=0o700)
        write_bytes(destination/'_INCOMPLETE', b'Not an archive until export.json exists AND this marker is absent.\n')
        copied = snapshot(campaign, destination=destination/'raw')
        check(copied == before, 'Original tree changed between inventory and copying')
        saved = snapshot(destination/'raw', exclude_writer_lock=False)
        check(content_equal(saved, before), 'Copied raw bytes differ')
        check(snapshot(campaign) == before and metadata(campaign) == before_metadata,
              'Original raw tree changed during export')
        info = os.stat(lock_path, follow_symlinks=False)
        check((info.st_dev,info.st_ino) == (device,inode), 'Writer lock was replaced')
        # Source/root/profile drift during copying must invalidate the new output.
        final_native, final_union = audits(kind, campaign, source_root, old_source_root)
        validate_metadata(kind, before_metadata, final_native, final_union)
        check(snapshot(campaign) == before and metadata(campaign) == before_metadata,
              'Raw inputs changed during final re-audit')
        for name, raw in context.items():
            check(read(context_root/name) == raw, 'Historical timing context changed during export')
        audit_bytes, union_bytes = encoded(final_native), encoded(final_union)
        scan_content(audit_bytes); scan_content(union_bytes)
        write_bytes(destination/'audit.json', audit_bytes)
        write_bytes(destination/'union.json', union_bytes)
        if context:
            (destination/'context').mkdir(mode=0o700)
            for name,raw in context.items():write_bytes(destination/'context'/name, raw)
        check(all(digest(read(path,1048576)) == helper_hashes[str(path.relative_to(Path(__file__).resolve().parents[3]))]
                  for path in HELPER_PATHS), 'Independent helper code changed during export')
        result = {'exporter':'planning-completed-native-byte-export-v1',
            'exporter_code_sha256':digest(read(Path(__file__),1048576)), 'helper_sha256':helper_hashes,
            'captured_at_utc':datetime.now(timezone.utc).isoformat(), 'complete':True, 'kind':kind,
            **PINS[kind], 'raw_subdir':'raw',
            'file_index':before['file_index'], 'directories':before['directories'],
            'files':before['files'], 'bytes':before['bytes'], 'excluded':before['excluded'],
            'auxiliary':{'audit.json':{'bytes':len(audit_bytes),'sha256':digest(audit_bytes)},
                         'union.json':{'bytes':len(union_bytes),'sha256':digest(union_bytes)}},
            'context':{name:{'bytes':len(raw),'sha256':digest(raw)} for name,raw in context.items()},
            'source_writer_lock':'Existing shared nonblocking native writer lock held throughout audits/copy',
            'files_identical_to_source':True, 'source_raw_modified':False,
            'content_pattern_scan':{key:0 for key in PATTERNS},
            'scan_limit':'Bounded raw/JSON/JSONL/decoded workspace patterns; no complete credential-safety guarantee',
            'native_budget':final_native['budget'], 'combined_budget':final_union['combined_budget'],
            'paid_calls':0, 'docker_calls':0, 'candidate_execution':False,
            'immutability_scope':'Byte-verified snapshot, not an OS tamper-proof or independently rerun grading claim',
            'portable_verification':'verify checks all copied bytes/auxiliary receipts; fresh quality audits additionally need unchanged source and historical archives'}
        scan_content(encoded(result))
        write_bytes(destination/'export.json', encoded(result))
        (destination/'_INCOMPLETE').unlink()
        return result


def verify_archive(archive):
    archive = check_root(archive)
    check(not (archive/'_INCOMPLETE').exists(), 'Incomplete export marker remains')
    raw_receipt = read(archive/'export.json')
    receipt = decode(raw_receipt)
    check(receipt['exporter'] == 'planning-completed-native-byte-export-v1' and receipt['complete'] is True
          and receipt['kind'] in PINS and receipt['raw_subdir'] == 'raw', 'Invalid complete export receipt')
    expected_context = set(HE_CONTEXT) if receipt['kind'] == 'humaneval' else set()
    check(set(receipt['context']) == expected_context, 'Missing or unexpected historical timing context')
    check(set(os.listdir(archive)) == AUXILIARY | {'raw'} | ({'context'} if expected_context else set()),
          'Missing or unexpected archive root entries')
    if expected_context:
        check(check_root(archive/'context') == archive/'context' and set(os.listdir(archive/'context')) == expected_context,
              'Unexpected timing-context tree')
        for name,proof in receipt['context'].items():
            raw = read(archive/'context'/name)
            check(set(proof)=={'bytes','sha256'} and len(raw)==proof['bytes'] and digest(raw)==proof['sha256'],
                  'Historical timing-context SHA/length differs')
            scan_content(raw)
    for name,value in PINS[receipt['kind']].items():
        check(receipt[name] == value, 'Export identity differs from preregistration')
    original = {key:receipt[key] for key in ('file_index','directories','files','bytes')}
    current = snapshot(archive/'raw', exclude_writer_lock=False)
    check(content_equal(current, original), 'Raw archive byte index differs')
    check(receipt['excluded'] == ['.writer.lock'] and receipt['files_identical_to_source'] is True
          and receipt['source_raw_modified'] is False, 'Unexpected exclusion or source-identity claim')
    check(set(receipt['auxiliary']) == {'audit.json','union.json'}, 'Unexpected auxiliary receipt paths')
    auxiliary = {}
    for name,proof in receipt['auxiliary'].items():
        raw = read(archive/name)
        check(set(proof) == {'bytes','sha256'} and len(raw) == proof['bytes'] and digest(raw) == proof['sha256'],
              'Auxiliary receipt hash/length differs')
        scan_content(raw)
        auxiliary[name] = decode(raw)
    validate_metadata(receipt['kind'],metadata(archive/'raw'),auxiliary['audit.json'],auxiliary['union.json'])
    scan_content(raw_receipt)
    return {'verified':True, 'kind':receipt['kind'], 'complete':True,
            'export_receipt_sha256':digest(raw_receipt), 'files':current['files'],'bytes':current['bytes'],
            'candidate_execution':False,'paid_calls':0,'docker_calls':0,
            'scope':'Portable internal byte/receipt consistency; authenticity comes from externally committed receipt hashes, not this verifier'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    command=sub.add_parser('export')
    command.add_argument('--kind',choices=tuple(PINS),required=True)
    command.add_argument('--campaign',type=Path,required=True)
    command.add_argument('--source-root',type=Path,required=True)
    command.add_argument('--old-source-root',type=Path)
    command.add_argument('--destination',type=Path,required=True)
    sub.add_parser('verify').add_argument('--archive',type=Path,required=True)
    args=parser.parse_args()
    try:
        if args.action=='export':
            result=export_campaign(args.kind,args.campaign,source_root=args.source_root,
                                   old_source_root=args.old_source_root,destination=args.destination)
            result={'complete':result['complete'],'kind':result['kind'],'files':result['files'],'destination':str(args.destination)}
        else:result=verify_archive(args.archive)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError,OSError,KeyError,TypeError,UnicodeError,RecursionError) as exc:
        parser.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
