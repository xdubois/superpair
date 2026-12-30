"""Provision through the two machine-specific SSH identities, without forwarding credentials."""
import io
import json
import re
import shlex
import subprocess
import sys
import tarfile

from .i18n import _, LANGUAGE
from . import activity, config, graphics, machines, packages
from . import workspace as ws

LIB = "/usr/local/lib/aibox"


def selected(cfg, target=None):
    """Only the CLI selection belongs in the guest's scheduled CLI allowlist."""
    enabled = {key for key, active in cfg["agents"].items() if active}
    if target is not None:
        if target not in enabled:
            raise ValueError(_("Select this agent or app in the machine settings before updating it."))
        enabled = {target}
    cli = ",".join(key for key in config.CLI_AGENTS if key in enabled) or "none"
    apps = [key for key in config.DESKTOP_APPS if key in enabled]
    return cli, apps


def frequency(cfg):
    setting = cfg["updates"]
    return setting["channel"] if setting["enabled"] else "off"


def command(name, *args, admin=False):
    user = "ops" if admin else "superpair"
    alias = next(k for k, v in ws.aliases(name).items() if v == user)
    prefix = ("sudo", "-n") if admin else ()
    # Set the language only for this operation. Interactive guest sessions keep their own locale.
    cmd = (*prefix, "env", f"AIBOX_LANG={LANGUAGE}", f"LANGUAGE={LANGUAGE}", *args)
    return ws.ssh(alias, shlex.join(cmd), name=name)


def user_command(name, argv, *, cwd=None, tty=False):
    """SSH sends a single string to the guest's Bash. Quote each argument once."""
    command = shlex.join(["exec", "--", *argv])
    if cwd is not None:
        command = shlex.join(["cd", "--", cwd]) + " && " + command
    alias = next(host for host, user in ws.aliases(name).items() if user == "superpair")
    return ws.ssh(alias, command, name=name, tty=tty)


def run(name, *args, admin=False, data=None):
    argv = command(name, *args, admin=admin)
    if len(args) >= 5 and args[:2] == ("bash", LIB + "/post-install.sh") and args[4] == "install":
        return run_install(argv, args[2].split(","), args[5:])
    subprocess.run(argv, input=data if data is not None else b"", check=True)


def run_install(argv, selected_cli, desktop_apps):
    # The desktop packages install in a single apt transaction. Only accept
    # known progress markers from SSH, never put raw guest output in the log.
    apps = [config.AGENT_LABELS[key] for key in desktop_apps]
    activity.stage(_("Installing {tool}").format(tool=", ".join(apps)) if apps else
                   _("Installing agents and apps"), "agents")
    markers = {f"::superpair-agent::{key}": config.AGENT_LABELS[key] for key in config.CLI_AGENTS
               if key in selected_cli}
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          text=True, errors="replace") as process:
        for line in process.stdout:
            tool = markers.get(line.rstrip("\r\n"))
            if tool:
                activity.stage(_("Installing {tool}").format(tool=tool), "agents")
            else:
                sys.stdout.write(line)
        if process.wait():
            raise subprocess.CalledProcessError(process.returncode, argv)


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
    cli, apps = selected(cfg, agent)
    deploy(cfg["name"])
    run(cfg["name"], "bash", LIB + "/post-install.sh", cli, frequency(cfg), mode, *apps, admin=True)


def valid_version(key, value):
    pattern = r"[0-9][a-zA-Z0-9.+:~-]{0,79}" if key in config.DESKTOP_APPS else r"[0-9]+\.[0-9]+\.[0-9]+"
    return isinstance(value, str) and len(value) <= 80 and re.fullmatch(pattern, value) is not None


def inventory(cfg, target=None):
    # Inventory must work before the next sync deploys scripts to the guest.
    script = (ws.ROOT / "guest/agent-list.sh").read_text()
    keys = (target,) if target else config.AGENTS
    argv = command(cfg["name"], "bash", "/dev/stdin", *([target] if target else []))
    raw = subprocess.check_output(argv, input=script, text=True,
                                  timeout=25 * len(set(keys) & set(config.CLI_AGENTS)) + 10)
    info = json.loads(raw)
    if not isinstance(info, dict) or set(info) != set(keys):
        raise RuntimeError(_("Unexpected agent inventory response."))
    result = []
    for key in keys:
        installed = info[key] is not None
        version = None if info[key] is False else info[key]
        if version is not None and not valid_version(key, version):
            raise RuntimeError(_("Unknown version."))
        result.append(dict(name=key, installed=installed, version=version, enabled=cfg["agents"][key]))
    return result


def check_updates(cfg, rows):
    """Enrich inventory on request only. A failed check must not hide installed versions."""
    # A published version is useful even before selecting or installing an app.
    targets = {row["name"] for row in rows}
    for row in rows:
        row.update(latest=None, update_available=None)
    if not targets:
        return
    catalog = packages.load()
    request = {
        "registries": catalog["registries"],
        "agents": {k: v for k, v in catalog["agents"].items() if k in targets},
        "apps": {k: v for k, v in catalog["desktop_repositories"].items() if k in targets},
    }
    # Stream the current probe over the superpair connection even on VMs created before this feature.
    argv = command(cfg["name"], "/usr/bin/python3", "-I", "-", json.dumps(request))
    try:
        raw = subprocess.check_output(argv, input=(ws.ROOT / "guest/available.py").read_text(),
                                      stderr=subprocess.DEVNULL, timeout=30, text=True)
        versions = json.loads(raw)
    except (OSError, ValueError, subprocess.SubprocessError):
        return
    if not isinstance(versions, dict):
        return
    for row in rows:
        key = row["name"]
        latest = versions.get(key)
        if key not in targets or not valid_version(key, latest):
            continue
        if not row["version"]:
            row["latest"] = latest
            continue
        comparison = subprocess.run(["dpkg", "--compare-versions", latest, "gt", row["version"]],
                                    stderr=subprocess.DEVNULL)
        if comparison.returncode in (0, 1):
            row.update(latest=latest, update_available=comparison.returncode == 0)


def version_status(row):
    """Display the same version information in the CLI and the software panel."""
    current = row.get("version")
    text = current or (_("Version unavailable") if row.get("installed") else _("Not installed"))
    if "update_available" not in row:
        return text
    if not row.get("latest"):
        return text + " · " + _("Update check unavailable")
    if not current:
        return text + " · " + _("Available: {version}").format(version=row["latest"])
    if row["update_available"]:
        return _("{current} → {latest} · Update available").format(current=current, latest=row["latest"])
    return text + " · " + _("Up to date")


def sync_shares(name):
    # Only sync actual VirtioFS devices. Unapplied YAML edits must stay pending.
    shares = machines.inspect(name)["shared_folders"]
    folders = []
    for share in shares:
        folders.append(dict(tag=config.share_tag(share), target=config.share_target(share["target"]),
                            readonly=share["readonly"], allow_nonempty=share.get("allow_nonempty", False)))
    payload = {"folders": folders}
    if any(folder["target"] == config.GUEST_HOME + "/.ssh" for folder in folders):
        # Only the VM's own public login key. Never read keys from the shared folder.
        payload["login_key"] = (ws.state_dir(name) / "superpair.pub").read_text().strip()
    run(name, "python3", "-I", LIB + "/shares.py", admin=True, data=json.dumps(payload).encode())


def start(name, *, connect=False, pending=True):
    ws.start(name)
    state = ws.state_dir(name)
    actions = [task for task in ("grow", "shares") if pending and (state / task).is_file()]
    if connect or actions:
        activity.stage(_("Waiting for SSH"), "connect")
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
    cli, apps = selected(cfg)
    if graphics.accelerated(ws.virsh("dumpxml", name)):
        activity.stage(_("3D acceleration"), "checks")
        run(name, "bash", "-se", "--", data=(ws.ROOT / "guest/check-3d.sh").read_bytes())
    else:
        print(_("Software rendering"))
    activity.stage(_("Guest checks"), "checks")
    run(name, "bash", "-se", "--", cli, access, *apps, data=(ws.ROOT / "guest/check.sh").read_bytes())


def setup(cfg):
    name = cfg["name"]
    activity.stage("cloud-init", "connect")
    run(name, "cloud-init", "status", "--wait", admin=True)
    deploy(name)
    steps = {
        "network": _("Network"),
        "system": _("System"),
        "apps": _("Applications · VS Code, Firefox"),
        "desktop": _("Desktop"),
        "tools": _("Development tools"),
        "path": _("Shell configuration"),
    }
    for step, title in steps.items():
        activity.stage(title, {"network": "connect", "path": "tools"}.get(step, step))
        print(f"→ {title}", flush=True)
        run(name, "bash", f"{LIB}/{step}.sh", admin=step not in ("tools", "path"))
    sync_shares(name)
    cli, apps = selected(cfg)
    run(name, "bash", LIB + "/post-install.sh", cli, frequency(cfg), "install", *apps, admin=True)
    check(cfg)
