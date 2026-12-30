"""Mount only the VirtioFS devices attached to this VM. Never receive host paths."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import tempfile

FR = os.environ.get("AIBOX_LANG") == "fr"
BEGIN = "# BEGIN AI WORKSPACE\n"
END = "# END AI WORKSPACE\n"
HOME = Path("/home/superpair")
MNT = Path("/mnt")
POLICY = Path("/etc/superpair-mounts.json")
FSTAB = Path("/etc/fstab")
SSHD = Path("/etc/ssh/sshd_config")
LOGIN = Path("/etc/ssh/superpair.pub")
UNIT = Path("/etc/systemd/system/superpair-mounts.service")
BOOT = """[Unit]
Description=Mount SuperPair shared folders
After=local-fs.target
Before=systemd-user-sessions.service display-manager.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/lib/aibox/shares.py --boot

[Install]
WantedBy=multi-user.target
"""


def invalid():
    raise ValueError("Montage incorrect" if FR else "Invalid mount")


def validate(folders):
    if not isinstance(folders, list) or len(folders) > 16:
        invalid()
    targets = {}
    for folder in folders:
        tag = folder["tag"]
        path = folder["target"]
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", tag)
                or type(folder["readonly"]) is not bool or type(folder["allow_nonempty"]) is not bool
                or not path.startswith((str(HOME) + "/", str(MNT) + "/")) or not path.isprintable()
                or len(path.encode()) >= 4096 or any(part in ("", ".", "..") or len(part.encode()) > 255
                                                    for part in path.split("/")[1:])):
            invalid()
        target = Path(path)
        if tag in targets or any(p.is_relative_to(target) or target.is_relative_to(p) for p in targets.values()):
            invalid()
        targets[tag] = target


def write(path, text, mode=0o600):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        temp.write(text)
        os.fchmod(temp.fileno(), mode)
    os.replace(temp.name, path)


@contextmanager
def destination(path):
    # Keep every lookup relative to an open directory. Even a concurrent rename
    # cannot redirect the privileged mount through a symlink in the user's home.
    in_home = path.is_relative_to(HOME)
    base = HOME if in_home else MNT
    user = pwd.getpwnam("superpair") if in_home else None
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(base, flags)
    try:
        for part in path.relative_to(base).parts:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if user:
                    os.setegid(user.pw_gid)
                    os.seteuid(user.pw_uid)
                try:
                    os.mkdir(part, 0o700 if user else 0o755, dir_fd=fd)
                finally:
                    if user:
                        os.seteuid(0)
                        os.setegid(0)
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if os.readlink(f"/proc/self/fd/{fd}") != str(path):
            invalid()
        yield fd
    finally:
        os.close(fd)


def attach(folder, *, login_key=None):
    path = Path(folder["target"])
    tag = folder["tag"]
    mode = "ro" if folder["readonly"] else "rw"
    with destination(path) as fd:
        if os.path.ismount(path):
            active = subprocess.check_output(["findmnt", "-n", "-M", str(path), "-o", "FSTYPE,SOURCE,OPTIONS"],
                                             text=True).split()
            if (len(active) == 3 and active[:2] == ["virtiofs", tag]
                    and {mode, "nosuid", "nodev"} <= set(active[2].split(","))):
                return
            raise ValueError(f"Montage en conflit ({path})" if FR else f"Conflicting mount ({path})")
        if not folder["allow_nonempty"]:
            with os.scandir(fd) as files:
                if next(files, None):
                    raise ValueError(f"Dossier non vide ({path}). Autorisez le masquage dans Dossiers partagés." if FR else
                                     f"Non-empty folder ({path}). Allow a non-empty destination in Shared folders.")
        ssh = path == HOME / ".ssh"
        previous = ssh and LOGIN.is_file()
        if ssh:
            if login_key is not None:
                ssh_login(login_key)
            elif not previous or f"AuthorizedKeysFile {LOGIN}\n" not in SSHD.read_text():
                invalid()
        try:
            subprocess.run(["mount", "-i", "-n", "--no-canonicalize", "-t", "virtiofs", "-o",
                            mode + ",nosuid,nodev", tag, f"/proc/self/fd/{fd}"], pass_fds=[fd], check=True)
        except (OSError, subprocess.CalledProcessError):
            if ssh and not previous:
                ssh_login(None)
            raise


def ssh_login(key):
    # A share on ~/.ssh would hide the login key and make the host's own
    # authorized_keys control VM logins. Scope the override to superpair only.
    cfg, keys = SSHD, LOGIN
    block = f"\n# SuperPair shared SSH directory\nMatch User superpair\n    AuthorizedKeysFile {keys}\n"
    if key is None and not keys.exists():
        return
    original = cfg.read_text()
    previous = keys.read_text() if keys.exists() else None
    text = original.replace(block, "")
    if key is not None:
        if not re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]{68}(?: [^\r\n]*)?", key):
            invalid()
        write(keys, " ".join(key.split()[:2]) + "\n", 0o644)
        text += block
    if text != original:
        mode = cfg.stat().st_mode & 0o777
        write(cfg, text, mode)
        try:
            subprocess.run(["sshd", "-t"], check=True)
            subprocess.run(["systemctl", "reload", "ssh"], check=True)
        except Exception:
            write(cfg, original, mode)
            if previous is None:
                keys.unlink(missing_ok=True)
            else:
                write(keys, previous, 0o644)
            raise
    if key is None and block in original:
        keys.unlink(missing_ok=True)


def split(text):
    if BEGIN not in text and END not in text:
        return text, "", ""
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise ValueError("Section fstab gérée incorrecte" if FR else "Invalid managed fstab section")
    before, rest = text.split(BEGIN)
    managed, after = rest.split(END)
    return before, managed, after


def entries(folders):
    rows = {}
    for folder in folders:
        tag = folder["tag"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", tag) or type(folder["readonly"]) is not bool:
            invalid()
        mode = "ro" if folder["readonly"] else "rw"
        rows[tag] = f"{tag} /mnt/{tag} virtiofs {mode},nofail,nosuid,nodev 0 0\n"
    return rows


def sync(payload):
    folders = payload["folders"]
    validate(folders)
    # Device changes require a cold boot. Keep the simple /mnt/<tag> rows
    # already used by existing guests. Never place user-controlled paths in fstab.
    simple = [f for f in folders if f["target"] == "/mnt/" + f["tag"] and not f["allow_nonempty"]]
    custom = [f for f in folders if f not in simple]
    fstab = FSTAB
    original = fstab.read_text()
    before, managed, after = split(original)
    previous = {line.split()[0]: line + "\n" for line in managed.splitlines() if line.strip()}
    rows = entries(simple)
    for tag, line in previous.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", tag):
            invalid()
        target = MNT / tag
        if line != rows.get(tag) and not target.is_symlink() and target.is_mount():
            subprocess.run(["umount", target], check=True)

    needs_key = any(f["target"] == str(HOME / ".ssh") for f in custom)
    if not needs_key:
        ssh_login(None)
    elif not payload.get("login_key"):
        invalid()
    for folder in folders:
        attach(folder, login_key=payload.get("login_key"))
    body = BEGIN + "".join(rows.values()) + END if rows else ""
    updated = before.rstrip("\n") + "\n" + body + after
    if updated != original:
        write(fstab, updated, fstab.stat().st_mode & 0o777)
        subprocess.run(["systemctl", "daemon-reload"], check=True)
    if custom:
        write(POLICY, json.dumps(custom))
        write(UNIT, BOOT, 0o644)
        subprocess.run(["systemctl", "enable", UNIT.name], check=True)
    elif UNIT.exists():
        subprocess.run(["systemctl", "disable", UNIT.name], check=True)
        POLICY.unlink(missing_ok=True)
        UNIT.unlink()


def main():
    if os.geteuid() != 0 or not Path("/etc/aibox-guest").is_file():
        raise SystemExit("Cette VM n’est pas gérée par SuperPair" if FR else "Not a SuperPair guest")
    if sys.argv[1:] == ["--boot"]:
        folders = json.loads(POLICY.read_text())
        validate(folders)
        # A removed device can still be in the last boot policy until the host
        # synchronizes over SSH. It must not prevent unrelated mounts.
        failed = False
        for folder in folders:
            try:
                attach(folder)
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                print(error, file=sys.stderr)
                failed = True
        return int(failed)
    sync(json.load(sys.stdin))


if __name__ == "__main__":
    sys.exit(main())
