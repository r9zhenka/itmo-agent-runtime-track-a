"""Archive a completed campaign byte-for-byte; do not copy secret/workspace paths."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--public-config',type=Path,required=True)
    args=parser.parse_args()
    if (args.campaign/'campaign.lock').exists(): parser.error('Controller must finish before archival')
    matrix=json.loads((args.campaign/'matrix.json').read_text())
    if matrix.get('cp3_coverage_complete') is not True: parser.error('Require completed matrix')
    keys=[]
    for policy in ('baseline','plan-execute','verify-final'):
        rows=[json.loads(line) for line in (args.campaign/(policy+'.jsonl')).read_text().splitlines()]
        if len(rows)!=117: parser.error('Require117 rows per policy')
        keys.extend((r['pair_label'],r['task'],r['repeat']) for r in rows)
    if len(set(keys))!=351: parser.error('Require351 unique observations')
    sources={name:args.campaign/name for name in ('baseline.jsonl','baseline.events.jsonl','plan-execute.jsonl','plan-execute.events.jsonl','verify-final.jsonl','verify-final.events.jsonl','matrix.json','matrix.md','budget.json','prior-campaign.json')}
    for folder in ('manifests','pilot','recovery','authorization'):
        root=args.campaign/folder
        if not root.is_dir() or root.is_symlink(): parser.error('Require original directory: '+folder)
        for path in root.rglob('*'):
            if path.is_symlink(): parser.error('Refuse symlink in public archive')
            if path.is_file(): sources[str(path.relative_to(args.campaign))]=path
    sources['config.json']=args.public_config
    if args.output.exists(): parser.error('Refuse existing archive destination')
    blobs={name:path.read_bytes() for name,path in sources.items()}
    args.output.mkdir(parents=True)
    hashes={}
    for name,data in sorted(blobs.items()):
        dest=args.output/name;dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as file: file.write(data)
        hashes[name]=hashlib.sha256(data).hexdigest()
        if hashlib.sha256(sources[name].read_bytes()).hexdigest()!=hashes[name]:
            raise ValueError('Campaign changed while archiving: '+name)
    audit={'archived_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'source_output':str(args.campaign.resolve()),'files':len(hashes),'bytes':sum(map(len,blobs.values())),'sha256':hashes,'observations':351,'candidate_workspaces_copied':False,'private_env_copied':False,'model_requests':0}
    (args.output/'archive-sha256.json').write_text(json.dumps(audit,indent=2)+'\n')
    print(json.dumps({key:audit[key] for key in ('files','bytes','observations','model_requests')}))


if __name__=='__main__': main()
