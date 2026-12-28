"""Provision through the two machine-specific SSH identities, without forwarding credentials."""
import io
import json
import re
import shlex
import subprocess
import tarfile

from .i18n import _, LANGUAGE
from . import activity, config, machines, packages
from . import workspace as ws

LIB = "/usr/local/lib/aibox"


def selected(cfg):
    return ",".join(agent for agent in config.AGENTS if cfg["agents"][agent]) or "none"


def frequency(cfg):
    setting = cfg["updates"]
    return setting["channel"] if setting["enabled"] else "off"


def command(name, *args, admin=False):
    user = "ops" if admin else "dev"
    alias = next(k for k, v in ws.aliases(name).items() if v == user)
    prefix = ("sudo", "-n") if admin else ()
    # Set the language only for this operation. Interactive guest sessions keep their own locale.
    cmd = (*prefix, "env", f"AIBOX_LANG={LANGUAGE}", f"LANGUAGE={LANGUAGE}", *args)
    return ws.ssh(alias, shlex.join(cmd), name=name)


def run(name, *args, admin=False, data=None):
    subprocess.run(command(name, *args, admin=admin), input=data, check=True)


def bundle():
    # Never send an entire checkout or the user's state directory to the VM.
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        files = {"packages.json": json.dumps(packages.load()).encode()}
        for file in sorted((ws.ROOT / "guest").iterdir()):
            if file.suffix not in (".sh", ".py") or not file.is_file() or file.is_symlink():
                continue
            files[file.name] = file.read_bytes()
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def deploy(name):
    # The admin connection is bound to the dedicated host key and VM network.
    install = f"""set -eu
test -b /dev/vda
test "$(hostname -s)" = {shlex.quote(name)}
test ! -L {LIB}
install -d -m 0755 -o root -g root {LIB}
exec 9>/run/aibox-update.lock
flock -w 240 9
touch /etc/aibox-guest
tar --extract --no-same-owner --no-same-permissions --directory={LIB} --file=-
chmod 0644 {LIB}/*.sh {LIB}/*.py {LIB}/packages.json
"""
    run(name, "bash", "-c", install, admin=True, data=bundle())


def agents(cfg, mode, agent=None):
    name = cfg["name"]
    if agent is not None and (agent not in config.AGENTS or not cfg["agents"][agent]):
        raise ValueError(_("Select this agent in the machine settings before updating it."))
    deploy(name)
    run(name, "bash", LIB + "/post-install.sh", agent or selected(cfg), frequency(cfg), mode, admin=True)


def inventory(cfg):
    # Inventory must work before the next sync deploys scripts to the guest.
    script = (ws.ROOT / "guest/agent-list.sh").read_text()
    raw = subprocess.check_output(command(cfg["name"], "bash", "/dev/stdin"), input=script,
                                  timeout=25 * len(config.AGENTS) + 10, text=True)
    info = json.loads(raw)
    expected = set(config.AGENTS) | set(packages.DESKTOP_PACKAGES.values())
    if not isinstance(info, dict) or set(info) != expected:
        raise RuntimeError(_("Unexpected agent inventory response."))
    result = []
    for key in config.AGENTS:
        version = info[key]
        if version is not None and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(version)):
            raise RuntimeError(_("Unknown version."))
        row = dict(name=key, installed=bool(version), version=version, enabled=cfg["agents"][key])
        if key in packages.DESKTOP_PACKAGES:
            package = packages.DESKTOP_PACKAGES[key]
            desktop = info[package]
            if desktop is not None and (not isinstance(desktop, str)
                                        or not re.fullmatch(r"[0-9][a-zA-Z0-9.+:~-]{0,79}", desktop)):
                raise RuntimeError(_("Unknown version."))
            row.update(desktop_package=package, desktop_version=desktop)
        result.append(row)
    return result


def sync_shares(name):
    # Only sync actual VirtioFS devices. Unapplied YAML edits must stay pending.
    shares = machines.inspect(name)["shared_folders"]
    tags = []
    for share in shares:
        tag = re.fullmatch(r"/mnt/([A-Za-z0-9][A-Za-z0-9_-]{0,31})", share["target"])
        if not tag:
            raise ValueError(_("Unmanaged mount point."))
        tags.append(dict(tag=tag.group(1), readonly=share["readonly"]))
    run(name, "python3", "-I", LIB + "/shares.py", admin=True, data=json.dumps(tags).encode())


def start(name, *, connect=False, pending=True):
    ws.start(name)
    state = ws.state_dir(name)
    actions = [task for task in ("grow", "shares") if pending and (state / task).is_file()]
    if connect or actions:
        activity.stage(_("Waiting for SSH"))
        ws.wait_ssh(name)
    if actions:
        deploy(name)
    for task in actions:
        if task == "grow":
            run(name, "bash", LIB + "/grow.sh", admin=True)
        else:
            sync_shares(name)
        (state / task).unlink(missing_ok=True)


def check(cfg):
    name = cfg["name"]
    access = "sudo" if cfg["security"]["dev_sudo"] else "standard"
    for script, args in [("check-3d", []), ("check", [selected(cfg), access])]:
        activity.stage(_("3D acceleration") if script == "check-3d" else _("Guest checks"))
        data = (ws.ROOT / "guest" / (script + ".sh")).read_bytes()
        run(name, "bash", "-se", "--", *args, data=data)


def setup(cfg):
    name = cfg["name"]
    activity.stage("cloud-init")
    run(name, "cloud-init", "status", "--wait", admin=True)
    deploy(name)
    steps = {
        "network": _("Network"),
        "system": _("System"),
        "apps": _("Applications"),
        "desktop": _("Desktop"),
        "tools": _("Development tools"),
        "path": _("Shell configuration"),
    }
    for step, title in steps.items():
        activity.stage(title)
        print(f"→ {title}", flush=True)
        run(name, "bash", f"{LIB}/{step}.sh", admin=step not in ("tools", "path"))
    sync_shares(name)
    activity.stage(_("Installing agents"))
    run(name, "bash", LIB + "/post-install.sh", selected(cfg), frequency(cfg), "install", admin=True)
    check(cfg)
