"""Seal the closed original BAF100 prefix; no runtime/ledger imports or execution.

Safe-copy primitives are copied from independently reviewed export_native.py
SHA3558fc8e5addad05ba15300db8d15f310d312adc182c4430f2a80a2162576baf.
This is a partial-cohort seal, never a fabricated full/finalizer completion.
"""
import argparse
import base64
from contextlib import ExitStack
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'planning-full'))
from aggregate_full import aggregate
from audit_experiment import check, decode, digest, encode, planned_order, read, safe_name

PARENT_FP = '9e0bb27195ba500ecbdb631a665b55ad34b7fdecbdf95fe2e7b3beb4c0d8448d'
PREFIX_SHA = '146fa90f75af3be0b49f3fe1bf8f6e7bcd8c18d1675ea4916d5d957b5166f4e4'
PREFIX_BYTES = 872048
PREFIX_EVENTS = 1780
ARCHIVE_ROOT = 'docs/evidence/planning-recovery/stop100'


MAX_FILE = 64 * 1024 * 1024

MAX_TOTAL = 1024 * 1024 * 1024

MAX_ENTRIES = 50000

PATTERNS = {
    'bearer_header': rb'(?i)\bbearer[ \t]+[A-Za-z0-9._~+/=-]{16,}',
    'private_key': rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----',
    'api_key_assignment': rb'''(?i)(?:api[_-]?key|access[_-]?token|client[_-]?token|password|secret)["']?\s*[:=]\s*["'][^"'\r\n]{12,}["']''',
    'provider_token_prefix': rb'\b(?:sk-[A-Za-z0-9_-]{20,}|github_pat_[A-Za-z0-9_]{20,}|ghp_[A-Za-z0-9]{20,})\b',
}

def identity(info):
    return tuple(getattr(info, field) for field in ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns'))

def check_root(path):
    path = Path(path).absolute()
    check(path.resolve() == path and path.is_dir()
          and not any(parent.is_symlink() for parent in (path, *path.parents)), 'Require existing nonsymlink directory')
    return path

def scan_content(raw):
    """Bounded raw/JSON/JSONL/string/bundle scan; emit categories, never values."""
    check(type(raw) is bytes and len(raw) <= MAX_FILE, 'Oversized scanner input')
    counts = {name: 0 for name in PATTERNS}
    nodes = normalized_bytes = bundle_bytes = 0

    def scan(data):
        for name, pattern in PATTERNS.items():
            counts[name] += len(re.findall(pattern, data))

    def scanner_pairs(pairs):
        # Model tool text can contain duplicate keys. Preserve EVERY occurrence
        # for scanning instead of rejecting the raw evidence or using last-wins.
        value = {}
        duplicate = False
        for key, item in pairs:
            duplicate = duplicate or key in value
            value[key] = item
        return [[key, item] for key, item in pairs] if duplicate else value

    def parse_scanner_json(data):
        # Tolerance is local to content scanning, never audit/manifest decoding.
        return json.loads(data, object_pairs_hook=scanner_pairs)

    def documents(data):
        # JSONL is not one JSON document. Log/text records that are not JSON
        # remain covered by raw scanning rather than being rejected as ExtraData.
        try:
            return [parse_scanner_json(data)]
        except (json.JSONDecodeError, UnicodeError):
            parsed = []
            for line in data.splitlines():
                if line.lstrip()[:1] not in (b'{', b'[', b'"'):
                    continue
                try:
                    parsed.append(parse_scanner_json(line))
                except (json.JSONDecodeError, UnicodeError):
                    continue
            return parsed

    def visit(value, depth):
        nonlocal nodes, normalized_bytes, bundle_bytes
        nodes += 1
        check(nodes <= 500000 and depth <= 64, 'Normalized scanner structure bound exceeded')
        if type(value) is str:
            data = value.encode('utf-8')
            normalized_bytes += len(data)
            check(normalized_bytes <= 2 * MAX_FILE, 'Normalized scanner byte bound exceeded')
            scan(data)
            # Tool arguments and content may themselves be serialized JSON.
            if data.lstrip()[:1] in (b'{', b'[', b'"'):
                for nested in documents(data):
                    visit(nested, depth + 1)
        elif type(value) is list:
            for item in value:
                visit(item, depth + 1)
        elif type(value) is dict:
            if value.get('format') == 'workspace-v1':
                check(type(value.get('files')) is dict, 'Malformed workspace bundle')
                for encoded in value['files'].values():
                    check(type(encoded) is str and len(encoded) <= 2 * 1048576, 'Oversized encoded bundle entry')
                    decoded = base64.b64decode(encoded, validate=True)
                    bundle_bytes += len(decoded)
                    check(bundle_bytes <= 1048576, 'Oversized decoded workspace bundle')
                    scan(decoded)
                    # A bundled JSON file may contain escaped string content.
                    if decoded.lstrip()[:1] in (b'{', b'[', b'"'):
                        for nested in documents(decoded):
                            visit(nested, depth + 1)
            for key, item in value.items():
                visit(key, depth + 1)
                visit(item, depth + 1)

    scan(raw)
    if raw.lstrip()[:1] in (b'{', b'[', b'"'):
        for value in documents(raw):
            visit(value, 0)
    check(not any(counts.values()), 'Credential-pattern scan rejected content; category counts=' + json.dumps(counts, sort_keys=True))
    return counts

def write_bytes(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, 'wb', closefd=False) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)

def snapshot(root, *, destination=None, exclude_writer_lock=True, incomplete_marker=False):
    """Bounded fd-relative walk: reject links/special files; optionally copy bytes."""
    root = check_root(root)
    if destination is not None:
        check(not destination.exists() and not destination.is_symlink(), 'Copy destination already exists')
        destination.mkdir(mode=0o700)
        if incomplete_marker:
            write_bytes(destination / '_INCOMPLETE', b'Partial seal not ready until export.json exists and marker is absent.\n')
    files, directories, identities, excluded = [], [], {}, []
    total = 0
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        def visit(directory_fd, parts):
            nonlocal total
            before = os.fstat(directory_fd)
            identities['/'.join(parts) + '/'] = identity(before)
            for name in sorted(os.listdir(directory_fd)):
                relative = '/'.join((*parts, name))
                safe_name(relative)
                check(len(files) + len(directories) < MAX_ENTRIES, 'Archive entry bound exceeded')
                info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                check(not stat.S_ISLNK(info.st_mode), 'Refuse symlink in export tree')
                if not parts and name == '.writer.lock' and exclude_writer_lock:
                    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Writer lock is not a regular single-link file')
                    excluded.append(relative)
                    continue
                if stat.S_ISDIR(info.st_mode):
                    directories.append(relative)
                    if destination is not None:
                        destination.joinpath(*parts, name).mkdir(mode=0o700)
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory_fd)
                    try:
                        check(identity(os.fstat(child)) == identity(info), 'Directory changed before opening')
                        visit(child, (*parts, name))
                    finally:
                        os.close(child)
                else:
                    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_FILE,
                          'Refuse special, hardlinked or oversized export file')
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory_fd)
                    try:
                        check(identity(os.fstat(fd)) == identity(info), 'File changed before opening')
                        with os.fdopen(fd, 'rb', closefd=False) as stream:
                            raw = stream.read(info.st_size + 1)
                        check(len(raw) == info.st_size and identity(os.fstat(fd)) == identity(info), 'File changed during export read')
                    finally:
                        os.close(fd)
                    total += len(raw)
                    check(total <= MAX_TOTAL, 'Archive byte bound exceeded')
                    scan_content(raw)
                    identities[relative] = identity(info)
                    files.append({'path': relative, 'bytes': len(raw), 'sha256': digest(raw)})
                    if destination is not None:
                        write_bytes(destination.joinpath(*parts, name), raw)
            check(identity(os.fstat(directory_fd)) == identity(before), 'Directory changed during export traversal')
        visit(root_fd, ())
    finally:
        os.close(root_fd)
    return {'file_index': files, 'directories': sorted(directories), 'identities': identities,
            'files': len(files), 'bytes': total, 'excluded': excluded}

def content_equal(left, right):
    return (left['file_index'] == right['file_index'] and left['directories'] == right['directories']
            and left['files'] == right['files'] and left['bytes'] == right['bytes'])

def lock_campaign(stack, path):
    root = check_root(path)
    fd = os.open(root / '.writer.lock', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
              'Require an operator-owned existing single-link writer lock')
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BaseException:
        os.close(fd)
        raise
    stack.callback(os.close, fd)
    return (root / '.writer.lock', info.st_dev, info.st_ino)

def validate_prefix(union, manifest, audit_raw, journal_raw):
    receipt = decode(audit_raw)
    audit = union['native_audit']
    check(manifest['manifest_fingerprint'] == PARENT_FP
          and receipt['manifest_fingerprint'] == audit['manifest_fingerprint'] == PARENT_FP,
          'Unexpected original BAF parent identity')
    for proof in (receipt, audit):
        check(proof['valid_journal_prefix'] is True and proof['benchmark'] == 'baf'
              and proof['started'] == proof['finished'] == proof['graded'] == 100
              and proof['planned_solutions'] == 162 and type(proof['never_started']) is list and len(proof['never_started']) == 62
              and proof['complete'] is False and not proof['unfinished_handles']
              and not proof['unsettled_tickets'] and proof['snapshot']['bytes'] == PREFIX_BYTES
              and proof['snapshot']['events'] == PREFIX_EVENTS
              and proof['snapshot']['sha256'] == proof['snapshot']['complete_prefix_sha256'] == PREFIX_SHA
              and proof['snapshot']['incomplete_tail_bytes'] == 0,
              'Parent is not the exact closed partial100/162 prefix')
    check(len(journal_raw) == PREFIX_BYTES and digest(journal_raw) == PREFIX_SHA,
          'Original journal bytes differ from the pinned stop')
    check(receipt['budget'] == audit['budget'] and receipt['budget']['charged_tokens'] == 2169502
          and receipt['budget']['known_tokens'] == 2039502 and receipt['budget']['held_tokens'] == 130000
          and receipt['budget']['unknown_calls'] == 1 and receipt['budget']['budget_grants'] == 0,
          'Stop accounting changed or unknown reserve was dropped')
    check(audit['source'] == {'manifest_files':106,'checked':True,'inventory_checked':True}
          and len(manifest['settings']['source_sha256']) == 106,
          'Original source106 must independently verify')
    check(union['full_complete'] is False and union['native_solutions'] == 100
          and union['started'] == 172 and union['full_planned_solutions'] == 234
          and union['reused_solutions'] == 72 and union['never_started'] == 62,
          'Original pilot plus stop coverage differs')
    events = [decode(line) for line in journal_raw.splitlines()]
    observed = [{'mode':e['mode'],'key':e['task']} for e in events if e['type']=='solution_started']
    schedule = [{'mode':mode,'key':key} for mode,key in planned_order(manifest)]
    check(len(schedule)==162 and observed == schedule[:100], 'Stopped attempts are not the exact fixed schedule prefix')
    keys = list(dict.fromkeys(item['key'] for item in observed))
    check(len(keys)==50 and len(schedule[100:])==62, 'Wrong key/repeat partition')
    return receipt, schedule, keys


def seal(parent_campaign, *, old_source_root, destination, audit_receipt):
    parent_campaign, old_source_root = check_root(parent_campaign), check_root(old_source_root)
    destination = Path(destination).absolute()
    root = Path(__file__).resolve().parents[3]
    check(destination == root / ARCHIVE_ROOT and not destination.exists() and not destination.is_symlink(),
          'Destination must be the NEW recovery stop100 archive')
    check_root(destination.parent)
    with ExitStack() as stack:
        lock_path, device, inode = lock_campaign(stack,parent_campaign)
        manifest_raw = read(parent_campaign/'manifest.json',1048576)
        manifest = decode(manifest_raw)
        journal_raw = read(parent_campaign/'events.jsonl')
        audit_raw = read(Path(audit_receipt))
        union = aggregate(parent_campaign,source_root=old_source_root,require_complete=False)
        audit, schedule, keys = validate_prefix(union,manifest,audit_raw,journal_raw)
        original = snapshot(parent_campaign)
        check(not {'audit.json','export.json','_INCOMPLETE'} & {item['path'] for item in original['file_index']},
              'Native raw files collide with seal metadata')
        copied = snapshot(parent_campaign,destination=destination,incomplete_marker=True)
        check(original==copied, 'Parent changed while copying')
        # The operational marker is auxiliary, never part of the raw inventory.
        saved=snapshot(destination,exclude_writer_lock=False)
        marker=destination/'_INCOMPLETE'
        marker_rows=[item for item in saved['file_index'] if item['path']=='_INCOMPLETE']
        check(len(marker_rows)==1,'Missing incomplete marker')
        saved['file_index']=[item for item in saved['file_index'] if item['path']!='_INCOMPLETE']
        saved['files']-=1
        saved['bytes']-=marker_rows[0]['bytes']
        check(content_equal(original,saved),'Copied raw bytes differ')
        write_bytes(destination/'audit.json',audit_raw)
        check(snapshot(parent_campaign)==original,'Original raw tree changed during sealing')
        check(read(parent_campaign/'manifest.json')==manifest_raw and read(parent_campaign/'events.jsonl')==journal_raw
              and read(Path(audit_receipt))==audit_raw,'Original proof inputs changed')
        info=os.stat(lock_path,follow_symlinks=False)
        check((info.st_dev,info.st_ino)==(device,inode),'Original writer lock replaced')
        parent_ref={'archive_root':ARCHIVE_ROOT,'manifest_fingerprint':PARENT_FP,
                    'manifest_sha256':digest(manifest_raw),'journal_sha256':PREFIX_SHA,
                    'audit_sha256':digest(audit_raw),'schedule_sha256':digest(encode(schedule))}
        stop_ref={'kind':'stop100','phase':'planning-full-ab-v1','archive_root':ARCHIVE_ROOT,
                  'manifest_fingerprint':PARENT_FP,'manifest_sha256':digest(manifest_raw),
                  'journal_sha256':PREFIX_SHA,'summary_sha256':digest(read(parent_campaign/'summary.json')),
                  'audit_sha256':digest(audit_raw),'task_ids':keys,
                  **{key:audit['budget'][key] for key in ('charged_tokens','known_tokens','held_tokens','unknown_calls')},
                  'model_calls':audit['budget']['model_calls_started']}
        result={'seal':'planning-baf-stop100-v1','seal_complete':True,'complete':False,
                'captured_at_utc':datetime.now(timezone.utc).isoformat(),'manifest_fingerprint':PARENT_FP,
                'closed_started':100,'native_planned':162,'full_union_started':172,'full_union_planned':234,
                'source_fingerprint':manifest['settings']['source_fingerprint'],'source_files':106,
                'parent_ref':parent_ref,'stop_ref_base':stop_ref,
                **{key:value for key,value in original.items() if key!='identities'},
                'files_identical_to_source':True,'input_mutations':False,'paid_calls':0,
                'docker_calls':0,'candidate_execution':False,
                'content_pattern_scan':{key:0 for key in PATTERNS},
                'scan_limit':'Bounded raw/JSON/JSONL/decoded-bundle patterns; not a credential-safety attestation',
                'auxiliary_files':['audit.json','export.json'],
                'scope':'Closed partial prefix; old FAILs and held130000 remain; no regenerated or imported model events'}
        write_bytes(destination/'export.json',json.dumps(result,indent=2,allow_nan=False).encode()+b'\n')
        marker.unlink()
        return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent-campaign',type=Path,required=True)
    parser.add_argument('--old-source-root',type=Path,required=True)
    parser.add_argument('--destination',type=Path,required=True)
    parser.add_argument('--audit-receipt',type=Path,required=True)
    args=parser.parse_args()
    try:
        result=seal(args.parent_campaign,old_source_root=args.old_source_root,destination=args.destination,audit_receipt=args.audit_receipt)
        print(json.dumps({'seal_complete':result['seal_complete'],'complete':False,'files':result['files']}))
    except (ValueError,OSError,KeyError,TypeError,UnicodeError,RecursionError) as exc:
        parser.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
