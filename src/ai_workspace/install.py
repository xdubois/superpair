"""Install the local launchers and scoped SSH configuration. No root access."""
from pathlib import Path
import os
import subprocess
import tempfile

from .i18n import _
from .workspace import ROOT, aliases, ssh_config, state_dir

APP_ID = "dev.superpair.SuperPair"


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
Name=SuperPair
Comment=Open your Ubuntu desktop and coding agents
Comment[fr]=Ouvrir le bureau Ubuntu et les agents de code
Exec="{executable}" gui
Icon={ROOT}/assets/workspace.svg
Terminal=false
Categories=Development;
Keywords=spair;terminal;Ubuntu;VM;AI;
Actions=Desktop;Terminal;

[Desktop Action Desktop]
Name=Open Desktop
Name[fr]=Ouvrir le bureau
Exec="{executable}" desktop

[Desktop Action Terminal]
Name=Open Terminal
Name[fr]=Ouvrir un terminal
Exec=x-terminal-emulator -e "{executable}" shell
"""


def ssh_include(name):
    return f"Include ~/{state_dir(name).relative_to(Path.home())}/ssh.conf\nHost *\n"


def ssh_without_machine(name):
    """Remove only the exact two lines installed for this machine, never restore an old config."""
    path = Path.home() / ".ssh/config"
    if path.is_symlink() or path.parent.is_symlink() or (path.exists() and not path.is_file()):
        raise RuntimeError(_("Check the SSH configuration on this computer before deleting this VM."))
    original = path.read_bytes().decode("utf8") if path.exists() else ""
    block = ssh_include(name)
    edited = ("\n" + original).replace("\n" + block, "\n", 1)[1:]
    if block.splitlines()[0] in edited:
        raise RuntimeError(_("Check the SSH configuration on this computer before deleting this VM."))
    return original, edited


def remove_ssh(name, change):
    if ssh_without_machine(name) != change:
        raise RuntimeError(_("The SSH configuration changed during deletion."))
    original, edited = change
    if original != edited:
        write(Path.home() / ".ssh/config", edited)


def install_ssh(cfg):
    name = cfg["name"]
    directory = state_dir(name)
    roles = aliases(name)
    for user in roles.values():
        if not (directory / user).is_file():
            raise RuntimeError(_("Missing key. Create the VM before installing the shortcuts."))
    if not (directory / "known_hosts").is_file():
        raise RuntimeError(_("Connect with spair -m {machine} shell before installing shortcuts.").format(machine=name))
    include = ssh_include(name)
    path = Path.home() / ".ssh/config"
    if path.is_symlink():
        raise RuntimeError(
            _("The SSH config is a symbolic link. Add the following lines manually.") + "\n" + include)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    original = path.read_text() if path.exists() else ""
    if include not in original:
        for alias in roles:
            options = subprocess.check_output(["ssh", "-T", "-G", alias], text=True)
            if f"hostname {alias}\n" not in options:
                raise RuntimeError(
                    _("The alias {alias} already exists. The configuration is unchanged.").format(alias=alias))
        backup = directory / "ssh-config.before"
        if original and not backup.exists():
            write(backup, original)
    write(directory / "ssh.conf", ssh_config(cfg))
    if include not in original:
        write(path, include + original)
    for alias, user in roles.items():
        options = subprocess.check_output(["ssh", "-T", "-G", alias], text=True).splitlines()
        if not {f'hostname {cfg["network"]["ip"]}', f"user {user}", "forwardagent no"}.issubset(options):
            raise RuntimeError(_("Unexpected settings for {alias}. Check ssh -G {alias}.").format(alias=alias))


def launcher():
    if ROOT == Path("/usr/lib/superpair"):
        return  # System launchers already installed by the Debian package.
    home = Path.home()
    links = [home / ".local/bin" / name for name in ("spair", "superpair")]
    for link in links:
        if (link.exists() or link.is_symlink()) and link.resolve() != ROOT / "ai":
            raise RuntimeError(_("The command {command} is already in use.").format(command=link.name))
    target = home / ".local/share/applications" / (APP_ID + ".desktop")
    write(target, desktop_entry(), 0o644)
    subprocess.run(["desktop-file-validate", target], check=True)
    for link in links:
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.is_symlink():
            link.symlink_to(ROOT / "ai")
    print(target)
