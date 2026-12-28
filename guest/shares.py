"""Guest-side mount policy. Input contains mount tags only, never host paths."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

FR = os.environ.get("AIBOX_LANG") == "fr"
BEGIN = "# BEGIN AI WORKSPACE\n"
END = "# END AI WORKSPACE\n"


def entries(folders):
    rows = {}
    for folder in folders:
        tag = folder["tag"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", tag) or type(folder["readonly"]) is not bool:
            raise ValueError("Montage incorrect" if FR else "Invalid mount")
        mode = "ro" if folder["readonly"] else "rw"
        rows[tag] = f"{tag} /mnt/{tag} virtiofs {mode},nofail,nosuid,nodev 0 0\n"
    return rows


def split(text):
    if BEGIN not in text and END not in text:
        return text, "", ""
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise ValueError("Section fstab gérée incorrecte" if FR else "Invalid managed fstab section")
    before, rest = text.split(BEGIN)
    managed, after = rest.split(END)
    return before, managed, after


def main():
    if os.geteuid() != 0 or not Path("/etc/aibox-guest").is_file():
        raise SystemExit("Cette VM n’est pas gérée par AI Workspace" if FR else "Not an AI Workspace guest")
    rows = entries(json.load(sys.stdin))
    file = Path("/etc/fstab")
    before, managed, after = split(file.read_text())
    previous = {line.split()[0]: line + "\n" for line in managed.splitlines() if line.strip()}
    for tag, line in previous.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", tag):
            raise ValueError("Ancien identifiant de partage incorrect" if FR else "Invalid previous tag")
        target = f"/mnt/{tag}"
        if line != rows.get(tag) and os.path.ismount(target):
            subprocess.run(["umount", target], check=True)
    for tag in rows:
        target = Path("/mnt") / tag
        if target.resolve() != target:
            raise ValueError("La cible du montage est un lien symbolique" if FR else "Symbolic link at mount target")
        if target.exists() and tag not in previous and (os.path.ismount(target) or any(target.iterdir())):
            raise ValueError(f"Cible déjà utilisée ({target})" if FR else f"Mount target already used ({target})")
        target.mkdir(mode=0o755, exist_ok=True)
    body = BEGIN + "".join(rows.values()) + END if rows else ""
    updated = before.rstrip("\n") + "\n" + body + after
    if updated != file.read_text():
        with tempfile.NamedTemporaryFile(mode="w", dir="/etc", delete=False) as temp:
            temp.write(updated)
        os.chmod(temp.name, file.stat().st_mode & 0o777)
        os.replace(temp.name, file)
        subprocess.run(["systemctl", "daemon-reload"], check=True)
    for tag in rows:
        target = f"/mnt/{tag}"
        if not os.path.ismount(target):
            subprocess.run(["mount", target], check=True)


if __name__ == "__main__":
    main()
