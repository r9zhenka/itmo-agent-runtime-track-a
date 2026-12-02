"""Host-written leases, visible through the manager's read-only workspace bind.

No credentials or user files are stored here. A dead helper cannot renew a lease.
"""
import json
import math
import os
import re
import stat
import time
import uuid
from pathlib import Path

from .common import Fault

PREFIX = "remote-"
CONTROL = ".remote-control"
TTL = 10


def lease_name(workspace):
    parts = Path(workspace).parts
    if parts and parts[0] == CONTROL:
        raise Fault("validation", "Mount control directory is not a workspace")
    if parts and parts[0].startswith(PREFIX):
        if len(parts) != 1 or not re.fullmatch(r"remote-[0-9a-f]{32}", workspace):
            raise Fault("validation", "Use the exact remote workspace returned by the mount helper")
        return workspace
    return None


def check_lease(root, workspace, mode, owner=None, strict=False, trusted_uid=0):
    if strict:
        return read_owned_lease(root, workspace, mode, owner, trusted_uid)
    name = lease_name(workspace)
    if name is None:
        return
    try:
        value = json.loads((Path(root) / CONTROL / (name + ".json")).read_text())
        expires = value["expires"]
        if (not isinstance(expires, (int, float)) or not math.isfinite(expires)
                or expires <= time.time() or value["mode"] != mode):
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError):
        raise Fault("transport", "Client folder disconnected or mount lease expired; reconnect the folder", 503) from None


def write_lease(root, workspace, mode, expires):
    if lease_name(workspace) is None:
        raise ValueError("Not a remote workspace")
    directory = Path(root) / CONTROL
    directory.mkdir(mode=0o755, exist_ok=True)
    if directory.is_symlink():
        raise ValueError("Mount control directory cannot be a symlink")
    directory.chmod(0o755)
    target = directory / (workspace + ".json")
    temp = target.with_suffix(".tmp")
    with temp.open("w") as file:
        json.dump({"mode": mode, "expires": expires}, file)
    # The manager runs as root with all capabilities dropped; metadata is public,
    # so it must be readable without CAP_DAC_OVERRIDE. No tokens live here.
    os.chmod(temp, 0o644)
    os.replace(temp, target)


def multiuser_mode():
    value = os.getenv("MULTIUSER_MODE", "0")
    if value not in ("0", "1"):
        raise ValueError("MULTIUSER_MODE must be 0 or 1")
    return value == "1"


def _owned_value(value, workspace, mode, owner, live=True):
    fields = {"v", "workspace", "owner", "uid", "gid", "mode", "expires"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("Invalid owned lease fields")
    if (type(value["v"]) is not int or value["v"] != 1
            or value["workspace"] != workspace or value["owner"] != owner
            or not isinstance(owner, str) or not owner.strip() or len(owner) > 128
            or any(ord(char) < 32 for char in owner)
            or mode not in ("ro", "rw") or value["mode"] != mode
            or any(type(value[key]) is not int or not 0 < value[key] < 4294967295
                   for key in ("uid", "gid"))
            or type(value["expires"]) not in (int, float)
            or not math.isfinite(value["expires"])
            or live and value["expires"] <= time.time()):
        raise ValueError("Invalid owned lease binding")
    return value


def _trusted(info, trusted_uid, directory=False):
    if (type(trusted_uid) is not int or trusted_uid < 0 or info.st_uid != trusted_uid
            or info.st_mode & 0o022):
        raise ValueError("Untrusted lease metadata")
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Lease directory is not a directory")
    elif (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
          or stat.S_IMODE(info.st_mode) != 0o644):
        raise ValueError("Lease must be a trusted single-link regular 0644 file")


def _open_control(root, trusted_uid, create=False):
    path = Path(root)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Lease root must be an absolute trusted path")
    # Pin every component, not just the final directory: O_NOFOLLOW on a full
    # pathname alone would still follow a symlink in one of its parents.
    root_fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
            os.close(root_fd)
            root_fd = child
    except BaseException:
        os.close(root_fd)
        raise
    try:
        _trusted(os.fstat(root_fd), trusted_uid, directory=True)
        if create:
            try:
                os.mkdir(CONTROL, 0o755, dir_fd=root_fd)
            except FileExistsError:
                pass
        control_fd = os.open(CONTROL, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                             dir_fd=root_fd)
        try:
            _trusted(os.fstat(control_fd), trusted_uid, directory=True)
        except BaseException:
            os.close(control_fd)
            raise
        return control_fd
    finally:
        os.close(root_fd)


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate lease field")
        value[key] = item
    return value


def read_owned_lease(root, workspace, mode, owner, trusted_uid=0):
    """Read a broker-authored lease, pinned to trusted directory descriptors.

    trusted_uid is an explicit fixture injection; no environment or request may
    change the production trust anchor 0. Neither credentials nor paths are public.
    """
    if lease_name(workspace) is None:
        raise Fault("validation", "Strict mode requires an opaque remote workspace ID", 403)
    try:
        directory = _open_control(root, trusted_uid)
        try:
            fd = os.open(workspace + ".json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
            try:
                _trusted(os.fstat(fd), trusted_uid)
                with os.fdopen(fd, "rb", closefd=False) as source:
                    data = source.read(4097)
                if len(data) > 4096:
                    raise ValueError("Lease exceeds metadata limit")
            finally:
                os.close(fd)
        finally:
            os.close(directory)
        return _owned_value(json.loads(data, object_pairs_hook=_unique_object),
                            workspace, mode, owner)
    except (OSError, ValueError, TypeError, KeyError):
        raise Fault("transport", "Client folder disconnected or owned mount lease unavailable; reconnect the folder", 503) from None


def write_owned_lease(root, workspace, owner, uid, gid, mode, expires, *, trusted_uid=0):
    """Atomically publish public broker metadata; expires=0 revokes a lease."""
    if lease_name(workspace) is None:
        raise ValueError("Not an opaque remote workspace")
    value = _owned_value({"v": 1, "workspace": workspace, "owner": owner,
                          "uid": uid, "gid": gid, "mode": mode, "expires": expires},
                         workspace, mode, owner, live=False)
    directory = _open_control(root, trusted_uid, create=True)
    temp = "." + workspace + "." + uuid.uuid4().hex + ".tmp"
    try:
        target = workspace + ".json"
        try:
            _trusted(os.stat(target, dir_fd=directory, follow_symlinks=False), trusted_uid)
        except FileNotFoundError:
            pass
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb", closefd=False) as destination:
                destination.write(json.dumps(value, allow_nan=False).encode())
                destination.flush()
            os.fchmod(fd, 0o644)
            _trusted(os.fstat(fd), trusted_uid)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temp, target, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temp, dir_fd=directory)
        except FileNotFoundError:
            pass
        os.close(directory)
