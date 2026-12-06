"""Local Docker generation and separate data-only grading for planning A/B.

The caller durably finishes its generation ledger BEFORE calling grade_task.
There is no provider selection, retry, live-request CLI or host code executor here.
A non-Docker engine is accepted only by explicit test injection, never a fallback.
"""
import base64
import binascii
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import uuid

from baf.artifacts import read_file
from baf.cases import check, prepare, prompt
from baf.code_evaluator import FunctionEvaluator
from runtime.common import Fault
from runtime.harness import Harness
from runtime.sandbox_manager import SandboxManager
from .agent_adapter import agent_request, write_json
from .humaneval_grader import HumanEvalGrader

MAX_ARTIFACT_BYTES = 1_048_576
MAX_RAW_BYTES = 524_288
MAX_FILES = 256
MAX_ENTRIES = 4096
MAX_EVENTS_BYTES = 32 * 1024 * 1024
POLICIES = ('plan-execute', 'plan-execute-v2')


def _parts(name):
    if (type(name) is not str or not name or len(name.encode('utf-8')) > 4096
            or name.startswith('/') or '\\' in name):
        raise ValueError('Invalid snapshot path')
    parts = name.split('/')
    if len(parts) > 32 or any(part in ('', '.', '..', '.git') or part == '.env'
                              or part.startswith('.env.') for part in parts):
        raise ValueError('Unsafe snapshot path')
    return parts


def snapshot_workspace(workspace):
    """Read bounded regular files through pinned directory descriptors only."""
    files, raw_size, entries = {}, 0, 0
    root = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    def visit(directory, prefix):
        nonlocal raw_size, entries
        with os.scandir(directory) as scan:
            for entry in scan:
                entries += 1
                if entries > MAX_ENTRIES:
                    raise ValueError('Workspace snapshot exceeds entry limit')
                name = '/'.join((*prefix, entry.name))
                parts = _parts(name)
                info = os.stat(entry.name, dir_fd=directory, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                    try:
                        opened = os.fstat(child)
                        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                            raise ValueError('Workspace directory changed during snapshot')
                        visit(child, tuple(parts))
                    finally:
                        os.close(child)
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    if len(files) >= MAX_FILES:
                        raise ValueError('Workspace snapshot exceeds file limit')
                    remaining = MAX_RAW_BYTES - raw_size
                    fd = os.open(entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                    try:
                        opened = os.fstat(fd)
                        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                                or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)):
                            raise ValueError('Workspace file changed during snapshot')
                        with os.fdopen(fd, 'rb', closefd=False) as stream:
                            data = stream.read(remaining + 1)
                        after = os.fstat(fd)
                        if (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_nlink) != (
                                opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns, 1):
                            raise ValueError('Workspace file changed during snapshot')
                        if len(data) > remaining:
                            raise ValueError('Workspace snapshot exceeds raw byte limit')
                    finally:
                        os.close(fd)
                    raw_size += len(data)
                    files[name] = base64.b64encode(data).decode('ascii')
                else:
                    raise ValueError('Workspace contains a link or nonregular artifact')
    try:
        visit(root, ())
    finally:
        os.close(root)
    artifact = json.dumps({'format': 'workspace-v1', 'files': files}, sort_keys=True,
                          ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    if len(artifact.encode()) > MAX_ARTIFACT_BYTES:
        raise ValueError('Encoded workspace snapshot exceeds limit')
    return artifact


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate artifact field')
        result[key] = value
    return result


def restore_workspace(artifact_json, destination):
    """Validate the entire file map before reconstructing a fresh private folder."""
    if type(artifact_json) is not str or len(artifact_json.encode()) > MAX_ARTIFACT_BYTES:
        raise ValueError('Invalid encoded workspace snapshot size')
    artifact = json.loads(artifact_json, object_pairs_hook=_unique)
    if (type(artifact) is not dict or set(artifact) != {'format', 'files'}
            or artifact['format'] != 'workspace-v1' or type(artifact['files']) is not dict
            or len(artifact['files']) > MAX_FILES):
        raise ValueError('Invalid workspace snapshot format')
    decoded, size = {}, 0
    for name, value in artifact['files'].items():
        _parts(name)
        if type(value) is not str:
            raise ValueError('Invalid artifact encoding')
        try:
            raw = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError('Invalid artifact encoding') from None
        size += len(raw)
        if size > MAX_RAW_BYTES:
            raise ValueError('Workspace snapshot exceeds raw byte limit')
        decoded[name] = raw
    for name in decoded:
        if any('/'.join(_parts(name)[:index]) in decoded for index in range(1, len(_parts(name)))):
            raise ValueError('Artifact file conflicts with a parent directory')
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, raw in decoded.items():
        path = destination.joinpath(*_parts(name))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return destination


def _validate_generation(benchmark, task, policy, workspace, artifact_dir, max_steps, run_timeout):
    if benchmark not in ('baf', 'humaneval') or policy not in POLICIES:
        raise ValueError('Unsupported planning experiment suite or policy')
    if type(max_steps) is not int or max_steps != 16 or run_timeout != 600:
        raise ValueError('Planning A/B requires exactly 16 model calls and a 600 second deadline')
    if not isinstance(task, dict) or not isinstance(task.get('prompt'), str):
        raise ValueError('Task must contain its public prompt')
    if benchmark == 'baf':
        if not all(key in task for key in ('id', 'fixture')) or not isinstance(task['fixture'], dict):
            raise ValueError('BAF requires a registered public fixture')
        for name, value in task['fixture'].items():
            _parts(name)
            if not isinstance(value, (str, bytes)):
                raise ValueError('Invalid public fixture bytes')
    if benchmark == 'humaneval' and not all(key in task for key in ('task_id', 'entry_point')):
        raise ValueError('HumanEval requires public task identity and entry point')
    workspace, artifact_dir = Path(workspace).absolute(), Path(artifact_dir).absolute()
    if workspace != workspace.resolve() or workspace.exists():
        raise ValueError('Workspace must be a fresh nonsymlink path')
    repository = Path(__file__).resolve().parents[1]
    allowed = ('results', 'workspaces', '.runtime')
    repositories = {repository, *(parent for parent in workspace.parents if (parent / '.git').exists())}
    protected = {'.git', 'runtime', 'client', 'baf', 'scripts', 'contracts', 'docs',
                 'external_benchmarks', 'tests', 'src', 'lib', 'bin'}
    for source in repositories:
        if workspace.is_relative_to(source):
            relative = workspace.relative_to(source).parts
            if (not relative or (source == repository and relative[0] not in allowed)
                    or relative[0] in protected):
                raise ValueError('Workspace must stay outside protected source directories')
    if artifact_dir.is_relative_to(workspace) or artifact_dir != artifact_dir.resolve():
        raise ValueError('Artifacts must stay outside the agent workspace without symlinks')
    if os.getuid() <= 0 or os.getgid() <= 0:
        raise ValueError('Run the trusted benchmark as a non-root Docker user')
    return workspace, artifact_dir


def generate_task(*, benchmark, task, policy, workspace, artifact_dir, model, engine,
                  sandbox_image, max_steps=16, run_timeout=600, instance=None):
    """Execute one attempt, clean it up, then return data; never invoke a grader.

    model is a MeteredModel (or an explicitly injected offline fixture callable).
    The optional instance lets the controller register a watchdog BEFORE the run.
    A returned candidate may exist after a failed generation: quality requires
    generation_success AND cleanup_ok AND the independent grade, not grade alone.
    """
    workspace, artifact_dir = _validate_generation(benchmark, task, policy, workspace,
                                                  artifact_dir, max_steps, run_timeout)
    instance = instance or 'planning-' + uuid.uuid4().hex
    if not isinstance(instance, str) or not re.fullmatch(r'planning-[a-zA-Z0-9_-]{1,64}', instance):
        raise ValueError('Invalid isolated planning instance label')
    started = time.monotonic()
    result = {'generation_success': False, 'cleanup_ok': False, 'outcome': 'error',
              'error_kind': None, 'model_calls': 0, 'tool_calls': 0, 'policy': policy,
              'instance': instance, 'events_path': str(artifact_dir / 'events.json'),
              'plan_path': str(artifact_dir / 'plan.json')}
    manager = harness = worker = None
    sid = run_id = None
    events, plan, artifact = [], None, None
    prepared = False
    try:
        workspace.parent.mkdir(parents=True, exist_ok=True)
        if benchmark == 'baf':
            prepare(task, workspace)
            request = prompt(task)
        else:
            workspace.mkdir(mode=0o700)
            (workspace / 'solution.py').write_text(task['prompt'])
            request = agent_request(task['prompt'])
        prepared = True
        engine.ping()
        manager = SandboxManager(engine, workspace.parent, workspace.parent, image=sandbox_image,
            uid=os.getuid(), gid=os.getgid(), instance=instance, allow_local_rw=True)
        harness = Harness(lambda op, **args: manager.dispatch({'v': 0, 'op': op, **args}),
            model, artifact_dir / 'metadata', policy=policy, max_steps=max_steps, run_timeout=run_timeout)
        sid = harness.create('create', workspace.name, 'rw')['session_id']
        run_id = harness.message(sid, 'attempt', request)['run_id']
        state = harness.session(sid)
        worker = state['current']['thread']
        worker.join(run_timeout + 150)
        if worker.is_alive():
            harness.cancel(sid)
            worker.join(150)
        if worker.is_alive():
            raise Fault('timeout', 'Agent worker did not finish; do not resume paid work', 504)
        events = list(state['events'])
        final = next(event for event in reversed(events) if event['type'] == 'result' and event['run_id'] == run_id)
        result.update(generation_success=final['outcome'] == 'success', outcome=final['outcome'],
            error_kind=(final.get('error') or {}).get('kind'), model_calls=final['model_calls'],
            tool_calls=final['tool_calls'], session_id=sid, run_id=run_id)
        if state['current'].get('plan_created'):
            plan = harness.plan_get(sid, run_id)['plan']
    except Exception as exc:
        result['error_kind'] = getattr(exc, 'kind', type(exc).__name__)
    finally:
        cleanup_errors = []
        if harness is not None and sid is not None:
            try:
                harness.release(sid)
            except Exception:
                cleanup_errors.append('release')
        if manager is not None:
            try:
                manager.close()
            except Exception:
                cleanup_errors.append('manager')
        try:
            engine.cleanup(instance)
        except Exception:
            cleanup_errors.append('containers')
        if worker is not None and worker.is_alive():
            cleanup_errors.append('worker')
        if harness is not None:
            if sid is not None:
                with harness.lock:
                    state = harness.session(sid)
                    events = list(state['events'])
                    current = state['current']
                    if current:
                        result.update(model_calls=current['model_calls'], tool_calls=current['tool_calls'],
                                      session_id=sid, run_id=current['id'])
                    if run_id is not None and current and current.get('plan_created'):
                        try:
                            plan = harness.plan_get(sid, run_id)['plan']
                        except Exception:
                            result.update(generation_success=False, error_kind='plan_archive', outcome='error')
            try:
                harness.close()
            except Exception:
                cleanup_errors.append('archive')
        result['cleanup_ok'] = not cleanup_errors
        if cleanup_errors:
            result.update(generation_success=False, error_kind='cleanup', outcome='error')
    # No process retains the writable folder when the artifact is read.
    if prepared and result['cleanup_ok']:
        try:
            artifact = snapshot_workspace(workspace)
        except (OSError, ValueError, UnicodeError, RecursionError):
            result.update(generation_success=False, error_kind='artifact', outcome='error')
    try:
        if len(json.dumps(events, ensure_ascii=True).encode()) > MAX_EVENTS_BYTES:
            raise ValueError('Event archive exceeds limit')
        write_json(artifact_dir / 'events.json', events)
        write_json(artifact_dir / 'plan.json', {'v': 0, 'plan': plan})
    except Exception:
        result.update(generation_success=False, error_kind='artifact_persistence', outcome='error')
        artifact = None
    result['duration_ms'] = round((time.monotonic() - started) * 1000, 3)
    return result, artifact


def grade_task(*, benchmark, task, artifact_json, events_path, engine, sandbox_image,
               grader_image, dataset=None):
    """Independent grade of already durable data, in a fresh directory/container."""
    try:
        if artifact_json is None:
            raise ValueError('Missing saved workspace artifact')
        with tempfile.TemporaryDirectory(prefix='planning-grade-') as temporary:
            workspace = restore_workspace(artifact_json, Path(temporary) / 'snapshot')
            if benchmark == 'baf':
                path = Path(events_path)
                events = json.loads(read_file(path.parent, path.name, MAX_EVENTS_BYTES), object_pairs_hook=_unique)
                if not isinstance(events, list):
                    raise ValueError('Invalid saved event archive')
                verdict = check(task, workspace, events,
                    code_evaluator=FunctionEvaluator(engine=engine, image=sandbox_image))
                passed = bool(verdict['pass'])
                return {**verdict, 'passed': passed, 'base_pass': passed, 'plus_pass': passed}
            if benchmark != 'humaneval' or dataset is None:
                raise ValueError('HumanEval grading requires its pinned dataset')
            source = read_file(workspace, 'solution.py').decode('utf-8')
            report = HumanEvalGrader(engine=engine, image=grader_image).grade(dataset,
                [{'task_id': task['task_id'], 'source': source}], task_ids=[task['task_id']])
            row = report['results'][0]
            return {**row, 'passed': row['pass'], 'checker': report['checker'],
                    'image_id': report['image_id'], 'dataset_sha256': report['dataset_sha256']}
    except (Fault, OSError, ValueError, TypeError, KeyError, UnicodeError) as exc:
        return {'pass': False, 'passed': False, 'base_pass': False, 'plus_pass': False,
                'error': {'kind': 'artifact' if isinstance(exc, ValueError) else 'grader',
                          'message': str(exc)[:300]}}
