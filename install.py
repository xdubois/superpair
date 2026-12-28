"""Register launchers and two scoped SSH aliases in the current user's session."""
from pathlib import Path
import os
import subprocess
import tempfile

from workspace import ROOT, STATE, ROLES, IP, ssh_config

APP_ID = "ch.local.AIWorkspace"
INCLUDE = "Include ~/.local/share/ai-workspace/ssh.conf\nHost *\n"


def write(path, content, mode=0o600):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        f.write(content)
    os.chmod(f.name, mode)
    os.replace(f.name, path)


def desktop_entry():
    executable = str(ROOT / "ai").replace("%", "%%")
    return f"""[Desktop Entry]
Type=Application
Name=AI Workspace
Comment=Bureau et terminaux de la machine de développement
Exec="{executable}" gui
Icon={ROOT}/assets/workspace.svg
Terminal=false
Categories=Development;
Actions=Desktop;Terminal;

[Desktop Action Desktop]
Name=Ouvrir le bureau
Exec="{executable}" desktop

[Desktop Action Terminal]
Name=Terminal SSH
Exec=ptyxis --new-window -- "{executable}" ssh
"""


def install():
    home = Path.home()
    for user in ROLES.values():
        if not (STATE / user).is_file():
            raise SystemExit("Clé manquante. Créer la VM avant l’installation.")
    # Keep the initial host pin even if the address is reused later.
    if not (STATE / "known_hosts").is_file():
        raise SystemExit("Établir la première connexion avec ./ai ssh avant l’installation.")
    write(STATE / "ssh.conf", ssh_config())
    path = home / ".ssh/config"
    if path.is_symlink():
        raise SystemExit("Configuration SSH symbolique. Ajouter manuellement " + INCLUDE)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    original = path.read_text() if path.exists() else ""
    if not original.startswith(INCLUDE):
        for alias in ROLES:
            options = subprocess.check_output(["ssh", "-T", "-G", alias], text=True)
            if f"hostname {alias}\n" not in options:
                raise SystemExit(f"Alias existant, configuration préservée ({alias}).")
        if original:
            backup = STATE / "ssh-config.before"
            if not backup.exists():
                write(backup, original)
        write(path, INCLUDE + original)
    for alias, user in ROLES.items():
        options = subprocess.check_output(["ssh", "-T", "-G", alias], text=True).splitlines()
        if not {f"hostname {IP}", f"user {user}", "forwardagent no"}.issubset(options):
            raise SystemExit(f"Configuration inattendue pour {alias}. Vérifier ssh -G {alias}.")
    launcher = home / ".local/share/applications" / (APP_ID + ".desktop")
    write(launcher, desktop_entry(), 0o644)
    subprocess.run(["desktop-file-validate", launcher], check=True)
    link = home / ".local/bin/ai-box"
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.exists() and not link.is_symlink():
        link.symlink_to(ROOT / "ai")
    elif link.resolve() != ROOT / "ai":
        raise SystemExit("La commande ai-box est déjà utilisée.")
    print(launcher)
