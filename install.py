"""Install the local launchers and scoped SSH configuration. No root access."""
from pathlib import Path
import os
import subprocess
import tempfile

from workspace import ROOT, aliases, ssh_config, state_dir

APP_ID = "ch.local.AIWorkspace"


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


def install_ssh(cfg):
    name = cfg["name"]
    directory = state_dir(name)
    roles = aliases(name)
    for user in roles.values():
        if not (directory / user).is_file():
            raise RuntimeError("Clé manquante. Créer la VM avant l’installation.")
    if not (directory / "known_hosts").is_file():
        raise RuntimeError("Établir la première connexion avec aibox ssh avant l’installation.")
    include = f"Include ~/{directory.relative_to(Path.home())}/ssh.conf\nHost *\n"
    path = Path.home() / ".ssh/config"
    if path.is_symlink():
        raise RuntimeError("Configuration SSH symbolique. Ajouter manuellement " + include)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    original = path.read_text() if path.exists() else ""
    if include not in original:
        for alias in roles:
            options = subprocess.check_output(["ssh", "-T", "-G", alias], text=True)
            if f"hostname {alias}\n" not in options:
                raise RuntimeError(f"Alias existant, configuration préservée ({alias}).")
        backup = directory / "ssh-config.before"
        if original and not backup.exists():
            write(backup, original)
    write(directory / "ssh.conf", ssh_config(cfg))
    if include not in original:
        write(path, include + original)
    for alias, user in roles.items():
        options = subprocess.check_output(["ssh", "-T", "-G", alias], text=True).splitlines()
        if not {f'hostname {cfg["network"]["ip"]}', f"user {user}", "forwardagent no"}.issubset(options):
            raise RuntimeError(f"Configuration inattendue pour {alias}. Vérifier ssh -G {alias}.")


def launcher():
    if ROOT == Path("/usr/lib/ai-workspace"):
        return  # System launchers already installed by the Debian package.
    home = Path.home()
    target = home / ".local/share/applications" / (APP_ID + ".desktop")
    write(target, desktop_entry(), 0o644)
    subprocess.run(["desktop-file-validate", target], check=True)
    for command in ("aibox", "ai-box"):
        link = home / ".local/bin" / command
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.exists() and not link.is_symlink():
            link.symlink_to(ROOT / "ai")
        elif link.resolve() != ROOT / "ai":
            raise RuntimeError(f"La commande {command} est déjà utilisée.")
    print(target)
