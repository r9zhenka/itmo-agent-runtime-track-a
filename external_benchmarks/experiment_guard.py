"""Independent cleanup for labelled experiment containers; no provider access.

A dedicated process watches a private parent pipe. EOF cleans this experiment's
containers even if its controller was killed. Immutable labels also bound each
container's lifetime. No unrelated instance or Compose service is selected.
"""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import threading
import time
from urllib.parse import quote
import uuid

from runtime.common import Fault
from runtime.docker_engine import Docker

PROFILE = 'experiment-label-deadline-parent-pipe-v1'
LABEL = 'project-a.experiment'
GENERATION_LABEL = 'project-a.experiment.guard'
MAX_TTL = 130
ORPHAN_GRACE = MAX_TTL + 15
CLEAN_GRACE = 1.0
SOURCE = Path(__file__).resolve().parents[1]


def owned_containers(engine, experiment, generation=None):
    labels = [f'{LABEL}={experiment}', 'project-a.guard=v1']
    if generation is not None:
        labels.append(f'{GENERATION_LABEL}={generation}')
    filters = quote(json.dumps({'label': labels}))
    records = engine.request('GET', '/containers/json?all=true&filters=' + filters)
    return [row for row in records if row.get('Labels', {}).get(LABEL) == experiment
            and row.get('Labels', {}).get('project-a.guard') == 'v1'
            and (generation is None or row.get('Labels', {}).get(GENERATION_LABEL) == generation)]


def reap_once(engine, experiment, *, generation=None, parent_lost=False, now=None):
    now = time.time() if now is None else now
    removed = []
    for row in owned_containers(engine, experiment, generation):
        labels = row['Labels']
        reason = 'controller_closed' if parent_lost else None
        if reason is None:
            try:
                deadline = float(labels['project-a.deadline'])
                if not math.isfinite(deadline) or deadline > now + MAX_TTL + 10:
                    reason = 'invalid_deadline'
                elif now >= deadline:
                    reason = 'deadline'
            except (KeyError, ValueError, TypeError):
                reason = 'invalid_deadline'
        if reason:
            engine.remove(row['Id'])
            removed.append({'type': 'experiment_reaped', 'container': row['Id'], 'reason': reason})
    return removed


class GuardedDocker(Docker):
    """A real Docker subtype so existing isolated graders keep their backend type."""
    def __init__(self, backend, experiment, allowed_images, health=None, *, generation=None):
        self.backend, self.experiment = backend, experiment
        self.generation = generation or uuid.uuid4().hex
        if not re.fullmatch("[0-9a-f]{32}", self.generation):
            raise ValueError("Invalid independent guard generation")
        self.allowed_images, self.health = frozenset(allowed_images), health
        self.create_lock = threading.Lock()
        self.creates_inflight, self.create_uncertain = 0, False
        self.socket_path = getattr(backend, 'socket_path', '/var/run/docker.sock')
        if (not re.fullmatch('[0-9a-f]{64}', experiment) or not self.allowed_images
                or any(not re.fullmatch('sha256:[0-9a-f]{64}', image) for image in self.allowed_images)):
            raise ValueError('Guard requires an experiment fingerprint and immutable image IDs')

    def request(self, *args, **kwargs):
        return self.backend.request(*args, **kwargs)

    def create(self, config):
        if self.health:
            self.health()
        config = copy.deepcopy(config)
        if config.get('Image') not in self.allowed_images:
            raise Fault('sandbox', 'Experiment image is outside the frozen allowlist', 503)
        labels = config.setdefault('Labels', {})
        if labels.get(LABEL) not in (None, self.experiment) or labels.get('project-a.guard') not in (None, 'v1'):
            raise Fault('sandbox', 'Experiment container ownership mismatch', 503)
        if labels.get(GENERATION_LABEL) not in (None, self.generation):
            raise Fault('sandbox', 'Experiment guard generation mismatch', 503)
        labels[LABEL], labels['project-a.guard'] = self.experiment, 'v1'
        labels[GENERATION_LABEL] = self.generation
        try:
            deadline = float(labels.get('project-a.deadline', time.time() + MAX_TTL))
            if not math.isfinite(deadline) or deadline <= time.time() or deadline > time.time() + MAX_TTL + 1:
                raise ValueError()
        except (TypeError, ValueError):
            raise Fault('sandbox', 'Invalid experiment container deadline', 503) from None
        labels['project-a.deadline'] = str(deadline)
        with self.create_lock:
            self.creates_inflight += 1
        try:
            return super().create(config)
        except BaseException:
            # A lost HTTP reply may conceal a container still being published
            # by Docker. The orphan reaper must stay through its deadline window.
            with self.create_lock:
                self.create_uncertain = True
            raise
        finally:
            with self.create_lock:
                self.creates_inflight -= 1

    def settled_creates(self):
        with self.create_lock:
            return self.creates_inflight == 0 and not self.create_uncertain


def read_manifest(root):
    from external_benchmarks.planning_campaign import PlanningCampaign
    path = root / 'manifest.json'
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        import stat
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1_048_576:
            raise ValueError('Unsafe experiment manifest')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(1_048_577)
        from external_benchmarks.campaign import unique_object
        value = json.loads(raw, object_pairs_hook=unique_object)
        if isinstance(value, dict) and value.get('phase') == 'planning-recovery-ab-v1':
            from external_benchmarks.recovery_planning_campaign import RecoveryPlanningCampaign
            manifest = RecoveryPlanningCampaign.validate_manifest(value)
        elif isinstance(value, dict) and value.get('phase') == 'planning-full-ab-v1':
            from external_benchmarks.full_planning_campaign import FullPlanningCampaign
            manifest = FullPlanningCampaign.validate_manifest(value)
        else:
            # Legacy validation remains strict, including rejection of unknown phases.
            manifest = PlanningCampaign.validate_manifest(value)
    finally:
        os.close(fd)
    if manifest['settings'].get('guard_profile') != PROFILE:
        raise ValueError('Manifest must bind the independent guard profile')
    return manifest


class ExperimentGuard:
    def __init__(self, campaign_root, manifest, *, allowed_images, backend=None):
        self.root, self.manifest = Path(campaign_root).resolve(), manifest
        self.fingerprint = manifest['manifest_fingerprint']
        self.backend = backend if backend is not None else Docker()
        self.generation = uuid.uuid4().hex
        self.engine = GuardedDocker(self.backend, self.fingerprint, allowed_images, self.check, generation=self.generation)
        self.process = self.log = None

    def check(self):
        if self.process is None or self.process.poll() is not None:
            raise Fault('sandbox', 'Independent experiment guard is unavailable; no new request admitted', 503,
                        details={'request_maybe_sent': False})

    def wrap_model(self, proxy):
        def guarded(op, **args):
            self.check()
            return proxy(op, **args)
        return guarded

    def __enter__(self):
        if read_manifest(self.root) != self.manifest:
            raise ValueError('Experiment manifest changed before watchdog startup')
        if owned_containers(self.backend, self.fingerprint):
            raise Fault('sandbox', 'Previous experiment containers remain; refuse new paid work', 503)
        directory = self.root / '.watchers'
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink():
            raise ValueError('Watchdog metadata directory must not be a symlink')
        nonce = uuid.uuid4().hex
        ready = directory / (nonce + '.ready.json')
        self.log = (directory / (nonce + '.jsonl')).open('xb')
        env = {'PATH': os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin'),
               'LANG': 'C.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        try:
            self.process = subprocess.Popen([sys.executable, '-B', '-m', 'external_benchmarks.experiment_guard',
                '--watch', '--campaign', str(self.root), '--ready', str(ready),
                '--socket', self.engine.socket_path, '--generation', self.generation], cwd=SOURCE, env=env,
                stdin=subprocess.PIPE, stdout=self.log, stderr=subprocess.STDOUT,
                start_new_session=True, close_fds=True)
            deadline = time.monotonic() + 12
            while not ready.exists():
                self.check()
                if time.monotonic() >= deadline:
                    raise Fault('sandbox', 'Experiment guard readiness timed out', 503)
                time.sleep(0.03)
            observed = json.loads(ready.read_text())
            if observed.get('experiment') != self.fingerprint or observed.get('generation') != self.generation:
                raise ValueError('Guard readiness ownership mismatch')
            self.check()
            return self
        except BaseException:
            self.__exit__(*sys.exc_info())
            raise

    def __exit__(self, exc_type, exc, traceback):
        failure = None
        try:
            if self.process is not None:
                if self.process.stdin is not None:
                    try:
                        # Only a live controller that knows every create settled
                        # and observes no owned containers may shorten the grace.
                        if self.engine.settled_creates() and not owned_containers(self.backend, self.fingerprint, self.generation):
                            self.process.stdin.write(b'clean\n')
                            self.process.stdin.flush()
                    except (Fault, OSError):
                        pass
                    finally:
                        try:
                            self.process.stdin.close()
                        except OSError:
                            pass
                try:
                    code = self.process.wait(timeout=20)
                    if code:
                        failure = 'Independent guard exited with an error'
                except subprocess.TimeoutExpired:
                    # Leave the separate reaper alive to finish cleanup. Never
                    # hide the uncertainty or continue to the next paid batch.
                    failure = 'Independent guard cleanup is still running'
            if owned_containers(self.backend, self.fingerprint, self.generation):
                failure = 'Experiment container cleanup could not be confirmed'
        finally:
            if self.log is not None:
                self.log.close()
        if failure:
            raise Fault('sandbox', failure, 503)
        return False


def watch(root, ready, socket, generation):
    if not re.fullmatch("[0-9a-f]{32}", generation):
        raise ValueError("Invalid watcher generation")
    manifest = read_manifest(root)
    experiment, engine = manifest['manifest_fingerprint'], Docker(socket)
    engine.ping()
    ready.write_text(json.dumps({'experiment': experiment, 'generation': generation, 'pid': os.getpid(), 'time': time.time()}) + '\n')
    with selectors.DefaultSelector() as selector:
        selector.register(sys.stdin.buffer, selectors.EVENT_READ)
        parent_lost, clean, close_after = False, False, None
        control = b''
        while True:
            if not parent_lost:
                for key, _ in selector.select(timeout=0.25):
                    data = os.read(key.fd, 4096)
                    if data:
                        control = (control + data)[:16]
                        clean = control == b'clean\n'
                    else:
                        parent_lost = True
                        close_after = time.monotonic() + (CLEAN_GRACE if clean else ORPHAN_GRACE)
            else:
                time.sleep(0.1)
            try:
                for record in reap_once(engine, experiment, generation=generation, parent_lost=parent_lost):
                    print(json.dumps(record), flush=True)
                if parent_lost and time.monotonic() >= close_after and not owned_containers(engine, experiment, generation):
                    return
            except (Fault, OSError, ValueError):
                # Retain authority to remove our containers after the parent is
                # gone; Docker recovery may take longer than the parent's wait.
                pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch', action='store_true', required=True)
    parser.add_argument('--campaign', required=True, type=Path)
    parser.add_argument('--ready', required=True, type=Path)
    parser.add_argument('--socket', default='/var/run/docker.sock')
    parser.add_argument('--generation', required=True)
    args = parser.parse_args()
    watch(args.campaign.resolve(), args.ready, args.socket, args.generation)


if __name__ == '__main__':
    main()
