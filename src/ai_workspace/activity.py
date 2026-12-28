"""Private per-machine activity. Never tee process output or log user arguments."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import re
import stat
import subprocess

from .i18n import _
from .workspace import log_path as path

LIMIT = 256 * 1024
_machine = ContextVar("machine", default=None)


def stage(text):
    name = _machine.get()
    if name:
        record(name, "·", text)


def clean(text):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = re.sub(r"[^\S \n]|[\x00-\x08\x0e-\x1f\x7f]", " ", text)
    text = re.sub(r"(?i)\b(?:password|token|api[_-]?key|authorization|secret|bearer)\b[^\n]*",
                  "[redacted]", text)
    text = re.sub(r"(?i)https?://\S+|(?<![a-zA-Z0-9])[a-fA-F0-9]{20,}(?![a-zA-Z0-9])|"
                  r"\b(?:sk-|gh[pousr]_|github_pat_|AIza)[\w-]+", "[redacted]", text)
    return text.replace(str(Path.home()) + "/", "~/")


def record(name, event, detail=""):
    """Best effort, bounded writes even when several CLI commands run concurrently."""
    try:
        file = path(name)
        file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if file.parent.is_symlink():
            return
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        detail = " ".join(clean(detail[:4096]).split())[:1024]
        line = f"{stamp}  {event}  {detail}".rstrip() + "\n"
        fd = os.open(file, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(fd, "a+b", buffering=0) as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                return
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.fchmod(fd, 0o600)
            if os.fstat(fd).st_size >= LIMIT:
                stream.seek(-(LIMIT // 2), os.SEEK_END)
                tail = stream.read().partition(b"\n")[2]
                stream.truncate(0)
                stream.write(tail)
            stream.write(line.encode())
    except (OSError, ValueError):
        pass


@contextmanager
def operation(name, action, op=None):
    # Allow only fixed command names. In particular never persist password,
    # editor or interactive SSH sessions, YAML, arguments, notes or output.
    if action in ("config", "agents", "snapshot", "shares", "gpu"):
        if op not in ("apply", "sync", "update", "create", "restore", "delete", "set", "retry"):
            yield
            return
        action += " " + op
    elif action not in ("create", "bootstrap", "setup", "start", "stop", "check", "desktop", "install"):
        yield
        return
    record(name, action + "  started")
    token = _machine.set(name)
    try:
        yield
    except Exception as error:
        if isinstance(error, subprocess.CalledProcessError):
            detail = f"exit {error.returncode}"
            if isinstance(error.cmd, list) and error.cmd:
                detail = f"{Path(error.cmd[0]).name} · {detail}"
        elif isinstance(error, (RuntimeError, OSError)):
            detail = str(error)
        elif isinstance(error, ValueError):
            detail = _("Check the YAML settings.")
        else:
            detail = type(error).__name__
        record(name, action + "  failed", detail)
        raise
    else:
        record(name, action + "  done")
    finally:
        _machine.reset(token)


def tail(file, count):
    if file.is_symlink() or not file.is_file():
        return []
    with file.open("rb") as stream:
        stream.seek(max(0, os.fstat(stream.fileno()).st_size - LIMIT))
        if stream.tell():
            stream.readline(LIMIT)
        return stream.read(LIMIT).decode(errors="replace").splitlines()[-count:]
