"""Native session stores. Also runs over SSH as superpair with isolated system Python.

An archive member must match a known session layout on both read and write.
No whole agent homes, command lines from archives, or shared database replacement.
"""
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import zipfile

FORMAT = "ai-workspace/history/1"
MAX_FILES = 100_000
MAX_TOTAL = 8 * 1024**3
MAX_FILE = 1024**3
MAX_LINE = 64 * 1024**2
MAX_OPENCODE = 128 * 1024**2
UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
HEX = r"[0-9a-f]{64}"
OC_ID = r"ses_[a-zA-Z0-9_-]{8,80}"
OC_DIR = ".local/share/opencode"
VIBE = ".vibe/logs/session"
AGY = ".gemini/antigravity-cli"

# (agent, session identity, anchor). Auxiliary records belong to the same
# identity as their parent. Only anchors count as sessions.
RULES = (
    ("codex", rf"\.codex/(?:sessions/\d{{4}}/\d\d/\d\d|archived_sessions)/"
              rf"rollout-\d{{4}}-\d\d-\d\dT\d\d-\d\d-\d\d-({UUID})\.jsonl(?:\.zst)?", True),
    ("claude", rf"\.claude/projects/-[^/]+/({UUID})\.jsonl", True),
    ("claude", rf"\.claude/projects/-[^/]+/({UUID})/subagents/agent-[\w-]+\.(?:jsonl|meta\.json)", False),
    ("claude", rf"\.claude/projects/-[^/]+/({UUID})/tool-results/[\w.-]+\.txt", False),
    ("vibe", rf"\.vibe/logs/session/unified/({UUID}|child-[a-f0-9-]+)/CURRENT", True),
    ("vibe", rf"\.vibe/logs/session/unified/({UUID}|child-[a-f0-9-]+)/"
             r"(?:(?:meta|listing-summary|client-event-id-ceiling|context-breakdown)\.json|"
             rf"chunks/{HEX}\.json(?:\.gz)?|tool-calls\.jsonl|"
             r"(?:history-index|tool-results)/[\w.-]+\.json|journal/\d+\.jsonl|"
             r"generations/\d+/(?:checkpoint|runtime-state|projection-state|manifest)\.json)", False),
    ("vibe", r"\.vibe/logs/session/(session_\d{8}_\d{6}_[0-9a-f]+)/messages\.jsonl", True),
    ("vibe", r"\.vibe/logs/session/(session_\d{8}_\d{6}_[0-9a-f]+)/"
             r"(?:meta\.json|agents/[\w.-]+/(?:messages\.jsonl|meta\.json))", False),
    ("vibe", rf"\.vibe/logs/session/(plugins)/(?:manifests|blobs)/[a-f0-9]{{2}}/{HEX}", False),
    ("opencode", rf"\.local/share/opencode/sessions/({OC_ID})\.json", True),
    ("gemini", rf"\.gemini/antigravity-cli/conversations/({UUID})\.(?:db|pb)", True),
    ("gemini", rf"\.gemini/antigravity-cli/brain/({UUID})/\.system_generated/logs/transcript\.jsonl", False),
)
ROOTS = {
    "codex": (".codex/sessions", ".codex/archived_sessions"),
    "claude": (".claude/projects",),
    "vibe": (VIBE,),
    "gemini": (AGY + "/conversations", AGY + "/brain"),
}


def identify(name):
    if len(name) > 1024 or "\\" in name or any(ord(c) < 32 for c in name):
        return None
    if any(part in ("", ".", "..") or len(part.encode()) > 255 for part in name.split("/")):
        return None
    for agent, pattern, anchor in RULES:
        match = re.fullmatch(pattern, name)
        if match:
            return agent, match[1], anchor


def require(ok):
    if not ok:
        raise ValueError("history")


@contextmanager
def parent(home, name, *, create=False):
    """Traverse relative to the home directory without following links."""
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(home, flags)
    try:
        for component in name.split("/")[:-1]:
            if create:
                try:
                    os.mkdir(component, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def source(home, name):
    with parent(home, name) as fd:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(Path(name).name, flags, dir_fd=fd), "rb") as file:
            info = os.fstat(file.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid())
            if name.startswith(VIBE + "/plugins/blobs/"):
                # Vibe hardlinks unpacked plugin files to their content-addressed blobs.
                require(info.st_size <= MAX_FILE and hashlib.file_digest(file, "sha256").hexdigest() == Path(name).name)
                file.seek(0)
            else:
                require(info.st_nlink == 1)
            yield file


def index(home, selected):
    groups = defaultdict(list)
    for agent in selected:
        for root in ROOTS.get(agent, ()):
            try:
                with parent(home, root + "/_"):
                    pass
            except FileNotFoundError:
                continue
            for folder, _, names in os.walk(home / root, onerror=raise_error):
                for basename in names:
                    name = str((Path(folder) / basename).relative_to(home))
                    item = identify(name)
                    if item:
                        groups[item[:2]].append(name)
    return groups


def raise_error(exc):
    raise exc


@contextmanager
def database(home, name):
    # Use SQLite's snapshot semantics, including committed WAL pages.
    with source(home, name):
        db = sqlite3.connect((home / name).as_uri() + "?mode=ro", uri=True)
        try:
            yield db
        finally:
            db.close()


class OpenCodeError(RuntimeError):
    """The native OpenCode CLI or its v2 store is unavailable."""


def opencode_ids(home):
    try:
        with database(home, OC_DIR + "/opencode.db") as db:
            ids = {row[0] for row in db.execute("SELECT id FROM session_v2")}
    except FileNotFoundError:
        return set()
    except sqlite3.Error:
        raise OpenCodeError from None
    require(all(re.fullmatch(OC_ID, sid) for sid in ids))
    return ids


def opencode(home, tmp, *args, output=subprocess.DEVNULL):
    binary = next((p for p in (home / ".local/bin/opencode", home / ".opencode/bin/opencode")
                   if os.access(p, os.X_OK)), None) or shutil.which("opencode", path="/usr/local/bin:/usr/bin")
    if not binary:
        raise OpenCodeError
    # Avoid inheriting a remote server, project plugins or an unrelated XDG location.
    env = dict(HOME=str(home), PATH="/usr/local/bin:/usr/bin:/bin", LANG="C.UTF-8",
               OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1",
               OPENCODE_DISABLE_DEFAULT_PLUGINS="1")
    try:
        subprocess.run([binary, "--standalone", "session", *args], env=env, cwd=tmp,
                       stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                       timeout=90, check=True)
    except (OSError, subprocess.SubprocessError):
        raise OpenCodeError from None


def add_file(archive, name, file):
    before = os.fstat(file.fileno())
    require(before.st_size <= MAX_FILE)
    with archive.open(name, "w", force_zip64=True) as dest:
        shutil.copyfileobj(file, dest, 256 * 1024)
    after = os.fstat(file.fileno())
    require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns))
    return before.st_size


def export(home, selected, output):
    groups = index(home, selected)
    if not any(name.endswith("/CURRENT") for names in groups.values() for name in names):
        groups.pop(("vibe", "plugins"), None)
    if "opencode" in selected:
        for sid in opencode_ids(home):
            groups["opencode", sid] = [f"{OC_DIR}/sessions/{sid}.json"]
    total = 0
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        archive.writestr("manifest.json", json.dumps({"format": FORMAT, "home": str(home)}))
        for (agent, sid), names in groups.items():
            anchors = sum(identify(name)[2] for name in names)
            if not anchors and sid != "plugins":
                continue
            require(anchors <= 1)
            for name in names:
                require(len(archive.filelist) < MAX_FILES)
                if agent == "opencode":
                    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as file:
                        opencode(home, tmp, "export", sid, output=file)
                        require(file.tell() <= MAX_OPENCODE)
                        file.seek(0)
                        require(json.load(file)["info"]["id"] == sid)
                        file.seek(0)
                        total += add_file(archive, name, file)
                elif name.endswith(".db"):
                    with database(home, name) as db, tempfile.TemporaryDirectory() as tmp:
                        copy = Path(tmp) / "conversation.db"
                        backup = sqlite3.connect(copy)
                        try:
                            db.backup(backup)
                        finally:
                            backup.close()
                        with copy.open("rb") as file:
                            total += add_file(archive, name, file)
                else:
                    with source(home, name) as file:
                        total += add_file(archive, name, file)
                require(total <= MAX_TOTAL)


def check_vibe(archive, current, members):
    """A valid ZIP can still lack a chunk needed to reopen a Vibe session."""
    root = current.removesuffix("CURRENT")
    require(archive.getinfo(current).file_size <= MAX_LINE)
    generation = json.loads(archive.read(current))["generation"]
    require(re.fullmatch(r"\d+", generation))
    folder = root + "generations/" + generation + "/"
    manifest = archive.getinfo(folder + "manifest.json")
    require(manifest.file_size <= MAX_LINE)
    data = json.loads(archive.read(manifest))
    archive.getinfo(root + data["recovery_journal_segment"]["path"])
    for part in ("checkpoint", "runtime_state", "projection_state"):
        record = data[part]
        archive.getinfo(folder + record["path"])
        for digest in record.get("chunks") or ():
            require(re.fullmatch(HEX, digest))
            name = root + "chunks/" + digest + ".json"
            require(name in members or name + ".gz" in members)


def inspect(archive):
    """Check the whole directory before publishing even a single file."""
    infos = archive.infolist()
    require(0 < len(infos) <= MAX_FILES)
    require(sum(info.file_size for info in infos) <= MAX_TOTAL + 4096)
    members = {i.filename for i in infos}
    require(len(members) == len(infos))
    groups = defaultdict(list)
    for info in infos:
        require(info.filename == info.orig_filename and info.file_size <= MAX_FILE)
        require(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
        require(not (info.flag_bits & 1) and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG))
        if info.filename == "manifest.json":
            require(info.file_size <= 4096)
            continue
        item = identify(info.filename)
        require(item)
        groups[item[:2]].append(info.filename)
    manifest = json.loads(archive.read("manifest.json"))
    require(manifest["format"] == FORMAT and valid_directory(manifest["home"]))
    for (agent, sid), names in groups.items():
        require(sum(identify(n)[2] for n in names) == (0 if sid == "plugins" else 1))
        if agent == "opencode":
            require(archive.getinfo(names[0]).file_size <= MAX_OPENCODE)
            data = json.loads(archive.read(names[0]))
            require(data["info"]["id"] == sid and isinstance(data["messages"], list))
            require(valid_directory(data["info"]["location"]["directory"]))
        if agent == "claude":
            require(len({n.split("/")[2] for n in names}) == 1)
        if agent == "vibe":
            for name in names:
                if name.endswith("/CURRENT"):
                    check_vibe(archive, name, members)
        if sid == "plugins":
            require(any(n.endswith("/CURRENT") for n in archive.namelist()))
            for name in names:
                if "/blobs/" in name:
                    with archive.open(name) as blob:
                        require(hashlib.file_digest(blob, "sha256").hexdigest() == Path(name).name)
    require(archive.testzip() is None)
    return manifest["home"], groups


def valid_directory(path):
    return (isinstance(path, str) and path.startswith("/") and path != "/" and
            str(Path(path)) == path and ".." not in Path(path).parts and "\0" not in path)


def mapped(path, mappings):
    if valid_directory(path):
        for old, new in mappings:
            if Path(path).is_relative_to(old):
                return str(Path(new) / Path(path).relative_to(old))
    return path


def claude_project(path):
    return re.sub(r"[^a-zA-Z0-9]", "-", path)


def lines(stream):
    """Also bound the expanded size of a compressed Codex rollout."""
    total = 0
    while line := stream.readline(MAX_LINE + 1):
        total += len(line)
        require(len(line) <= MAX_LINE and total <= MAX_FILE)
        yield line


def claude_folder(archive, names, mappings):
    anchor = next(n for n in names if identify(n)[2])
    folder = anchor.split("/")[2]
    # Encoded folder names cannot distinguish e.g. /work/app from /work-app.
    # Match an actual cwd before moving the transcript and its auxiliary files.
    if mappings:
        with archive.open(anchor) as file:
            for line in lines(file):
                if b'"cwd"' in line:
                    cwd = json.loads(line).get("cwd")
                    if valid_directory(cwd) and claude_project(cwd) == folder:
                        return claude_project(mapped(cwd, mappings))
    return folder


def copy_session(src, dst, name, mappings):
    # Never replace paths in prompts, answers, commands, or tool results.
    if not mappings or not name.endswith((".jsonl", ".jsonl.zst")) or not name.startswith((".claude/", ".codex/")):
        shutil.copyfileobj(src, dst, 256 * 1024)
        return
    if name.endswith(".zst"):
        from compression import zstd
        with zstd.open(src, "rb") as reader, zstd.open(dst, "wb") as writer:
            copy_session(reader, writer, name[:-4], mappings)
        return
    for line in lines(src):
        if b'"cwd"' in line:
            obj = json.loads(line)
            record = obj.get("payload") if name.startswith(".codex/") else obj
            if isinstance(record, dict) and "cwd" in record:
                path = mapped(record["cwd"], mappings)
                if path != record["cwd"]:
                    record["cwd"] = path
                    line = (json.dumps(obj, ensure_ascii=False) + "\n").encode()
        dst.write(line)


def publish(home, name, stream, mappings, *, overwrite=False):
    """Write privately and publish a complete file in the same directory."""
    with parent(home, name, create=True) as fd:
        temp = ".aibox-" + os.urandom(12).hex()
        flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW
        with os.fdopen(os.open(temp, flags, 0o600, dir_fd=fd), "w+b") as file:
            try:
                copy_session(stream, file, name, mappings)
                file.flush()
                try:
                    os.link(temp, Path(name).name, src_dir_fd=fd, dst_dir_fd=fd)
                except FileExistsError:
                    if overwrite:
                        # Only the guest worker can replace regular session files.
                        with source(home, name):
                            os.replace(temp, Path(name).name, src_dir_fd=fd, dst_dir_fd=fd)
                        temp = None
                        return
                    # An interrupted restore may already have written a sidecar.
                    # Only reuse it if its contents are identical.
                    require(not identify(name)[2])
                    file.seek(0)
                    with source(home, name) as other:
                        require(hashlib.file_digest(file, "sha256").digest() ==
                                hashlib.file_digest(other, "sha256").digest())
            finally:
                if temp is not None:
                    os.unlink(temp, dir_fd=fd)


def restore(home, selected, archive, mappings=(), *, guest=False):
    old_home, groups = inspect(archive)
    paths = list(mappings)
    if old_home != str(home):
        paths.append((old_home, str(home)))
    existing = {key: n for key, names in index(home, selected).items() for n in names if identify(n)[2]}
    if "opencode" in selected and any(a == "opencode" for a, _ in groups):
        existing.update({("opencode", sid): None for sid in opencode_ids(home)})
    results = {a: [0, 0] for a in selected}
    for key, names in sorted(groups.items(), key=lambda item: item[0][1] != "plugins"):
        agent, sid = key
        if agent not in selected:
            continue
        overwrite = guest and agent in ("codex", "claude", "vibe") and sid != "plugins"
        if key in existing and not overwrite:
            results[agent][1] += 1
            continue
        if sid == "plugins" and not any((guest or k not in existing) and n.endswith("/CURRENT")
                                       for k, files in groups.items() for n in files):
            continue
        if agent == "opencode":
            with tempfile.TemporaryDirectory() as tmp:
                file = Path(tmp) / "session.json"
                data = archive.read(names[0])
                file.write_bytes(data)
                directory = mapped(json.loads(data)["info"]["location"]["directory"], paths)
                require(valid_directory(directory))
                # OpenCode requires a real directory even before the project is cloned.
                if not Path(directory).is_dir():
                    directory = str(home)
                opencode(home, tmp, "import", str(file), "--directory", directory)
                require(sid in opencode_ids(home))
        else:
            targets = names
            if agent == "claude":
                folder = claude_folder(archive, names, paths)
                targets = ["/".join([".claude/projects", folder, *n.split("/")[3:]]) for n in names]
            # Keep an ID already present in another project or archive location.
            if key in existing and existing[key] not in targets:
                results[agent][1] += 1
                continue
            for name, target in sorted(zip(names, targets), key=lambda pair: identify(pair[0])[2]):
                require(identify(target) == identify(name))
                with archive.open(name) as file:
                    publish(home, target, file, paths, overwrite=overwrite)
        if sid != "plugins":
            results[agent][0] += 1
    return results


def worker():
    """Run only on an existing managed VM. Only counts go back over SSH."""
    import pwd
    require(pwd.getpwuid(os.getuid()).pw_name == "superpair" and Path("/etc/aibox-guest").is_file())
    os.umask(0o077)
    op, keys, mapping = sys.argv[1:]
    selected = keys.split(",")
    if op == "export":
        export(Path.home(), selected, sys.stdout.buffer)
        return
    require(op == "import")
    with tempfile.TemporaryFile() as file:
        shutil.copyfileobj(sys.stdin.buffer, file, 256 * 1024)
        file.seek(0)
        with zipfile.ZipFile(file) as archive:
            result = restore(Path.home(), selected, archive, json.loads(mapping), guest=True)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        worker()
    except OpenCodeError:
        sys.exit(os.EX_UNAVAILABLE)
