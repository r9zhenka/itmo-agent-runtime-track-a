"""Executed INSIDE the sandbox, never by the harness or manager host."""
from bisect import bisect_right
import json
import os
import stat
import sys
from pathlib import Path



MAX_ENTRIES = 4096
MAX_DEPTH = 8
MAX_FILES = 128
MAX_MATCHES = 200
MAX_FILE_BYTES = 65536
MAX_OUTPUT_BYTES = 32768
MAX_MATCH_CHARS = 512


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def _fits(value):
    return len(_json(value).encode("utf-8")) + 1 <= MAX_OUTPUT_BYTES


def _bounded_result(state, collection):
    # Metadata counters can grow after the last emitted match. Recheck the final
    # JSON too, so digit growth cannot push stdout over its byte limit.
    if not _fits(state):
        state["truncated"] = True
        while state[collection] and not _fits(state):
            state[collection].pop()
        if not _fits(state):
            raise ValueError("Discovery metadata exceeds output byte limit")
    return state


def _path_parts(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value:
        raise ValueError("Expected a nonempty relative directory path up to 4096 characters")
    path = Path(value)
    if path.is_absolute() or any(part in ("..", ".git") for part in path.parts):
        raise ValueError("Path must stay in /work and outside .git")
    return path.parts


def _directory(root, parts):
    # Resolve each directory through pinned descriptors. Never follow a symlink
    # in the root, the requested path, or the scanned subtree.
    root = Path(root).absolute()
    fd = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in (*root.parts[1:], *parts):
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _children(fd, state):
    if state["entries_scanned"] >= MAX_ENTRIES:
        state["truncated"] = True
        return []
    names = []
    with os.scandir(fd) as entries:
        for entry in entries:
            if state["entries_scanned"] >= MAX_ENTRIES:
                state["truncated"] = True
                break
            state["entries_scanned"] += 1
            if entry.name != ".git":
                names.append(entry.name)
    return sorted(names)


def _entry(fd, name):
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except OSError:
        return None
    if stat.S_ISDIR(info.st_mode):
        return "directory"
    if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        return "file"
    return None


def _relative(parts):
    return "/".join(parts) if parts else "."


def list_files(args, root):
    if set(args) != {"path"}:
        raise ValueError("ListFiles accepts exactly path")
    parts = _path_parts(args["path"])
    state = {"path": _relative(parts), "entries": [], "entries_scanned": 0, "truncated": False}
    if not _fits(state):
        raise ValueError("Directory metadata exceeds output byte limit")
    fd = _directory(root, parts)
    try:
        names = _children(fd, state)
        for name in names:
            kind = _entry(fd, name)
            if kind is None:
                continue
            entry = {"path": _relative((*parts, name)), "type": kind}
            state["entries"].append(entry)
            if not _fits(state):
                state["entries"].pop()
                state["truncated"] = True
                break
    finally:
        os.close(fd)
    return _bounded_result(state, "entries")


def _excerpt(text, start, pattern):
    # One result per matching line, with a bounded excerpt that always includes
    # the entire literal pattern (including a multiline pattern, if supplied).
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start + len(pattern))
    if line_end < 0:
        line_end = len(text)
    left = max(line_start, start - (MAX_MATCH_CHARS - len(pattern)) // 2)
    right = min(line_end, left + MAX_MATCH_CHARS)
    starting_line_end = text.find("\n", start)
    if starting_line_end < 0:
        starting_line_end = len(text)
    return text[left:right], left > line_start or right < line_end, starting_line_end


def search_files(args, root):
    if set(args) != {"path", "pattern"}:
        raise ValueError("SearchFiles accepts exactly path and pattern")
    parts, pattern = _path_parts(args["path"]), args["pattern"]
    if not isinstance(pattern, str) or not 1 <= len(pattern) <= 200:
        raise ValueError("SearchFiles needs a literal pattern of 1..200 characters")
    pattern.encode("utf-8")
    state = {"path": _relative(parts), "pattern": pattern, "matches": [],
             "files_scanned": 0, "entries_scanned": 0, "truncated": False}
    if not _fits(state):
        raise ValueError("Search metadata exceeds output byte limit")

    def scan_file(directory, name, relative):
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except OSError:
            state["truncated"] = True
            return True
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return True
            if info.st_size > MAX_FILE_BYTES:
                state["truncated"] = True
                return True
            if state["files_scanned"] >= MAX_FILES:
                state["truncated"] = True
                return False
            state["files_scanned"] += 1
            with os.fdopen(fd, "rb", closefd=False) as file:
                content = file.read(MAX_FILE_BYTES + 1)
            if len(content) > MAX_FILE_BYTES:
                state["truncated"] = True
                return True
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                state["truncated"] = True
                return True
        finally:
            os.close(fd)
        newline_offsets = [index for index, char in enumerate(text) if char == "\n"]
        cursor = 0
        while True:
            found = text.find(pattern, cursor)
            if found < 0:
                return True
            if len(state["matches"]) >= MAX_MATCHES:
                state["truncated"] = True
                return False
            excerpt, clipped, line_end = _excerpt(text, found, pattern)
            match = {"path": _relative(relative), "line": bisect_right(newline_offsets, found-1) + 1,
                     "text": excerpt, "text_truncated": clipped}
            state["matches"].append(match)
            if not _fits(state):
                state["matches"].pop()
                state["truncated"] = True
                return False
            cursor = line_end + 1  # Allow multiline overlaps beginning on the next line.

    def walk(directory, relative, depth):
        try:
            names = _children(directory, state)
        except OSError:
            state["truncated"] = True
            return True
        for name in names:
            kind = _entry(directory, name)
            if kind == "file":
                if not scan_file(directory, name, (*relative, name)):
                    return False
            elif kind == "directory":
                if state["entries_scanned"] >= MAX_ENTRIES:
                    state["truncated"] = True
                    continue
                if depth + 1 >= MAX_DEPTH:
                    state["truncated"] = True
                    continue
                try:
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                except OSError:
                    state["truncated"] = True
                    continue
                try:
                    if not walk(child, (*relative, name), depth + 1):
                        return False
                finally:
                    os.close(child)
        return True

    directory = _directory(root, parts)
    try:
        walk(directory, parts, 0)
    finally:
        os.close(directory)
    return _bounded_result(state, "matches")


def execute(tool, args, root=Path("/work")):
    if tool in ("ListFiles", "SearchFiles"):
        result = list_files(args, root) if tool == "ListFiles" else search_files(args, root)
        sys.stdout.write(_json(result) + "\n")
        return
    if tool not in ("ReadFile", "WriteFile"):
        raise ValueError("Unknown file tool")
    root = Path(root).resolve()
    path = (root / args["path"]).resolve()
    if path == root or not path.is_relative_to(root) or ".git" in path.relative_to(root).parts:
        raise ValueError("Path must stay in /work and outside .git")
    if tool == "ReadFile":
        with path.open("rb") as file:
            content = file.read(65537)
        if len(content) > 65536:
            raise ValueError("ReadFile limit is 64 KiB; use a bounded shell command")
        sys.stdout.write(content.decode("utf-8"))
    elif tool == "WriteFile":
        path.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replacement avoids partially written text from this tool.
        tmp = path.with_name(path.name + ".agent-" + str(os.getpid()))
        try:
            tmp.write_text(args["content"], encoding="utf-8")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        print("written")


if __name__ == "__main__":
    execute(sys.argv[1], json.loads(sys.argv[2]))
