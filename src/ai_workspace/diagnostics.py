"""Read-only host and guest diagnostics shared by the CLI and GTK."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree

from . import activity, config, graphics, machines, remote
from .i18n import _
from . import workspace as ws

ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError, ElementTree.ParseError)
TOOLS = ("virsh", "virt-manager", "qemu-system-x86_64", "qemu-img", "ssh", "x-terminal-emulator",
         "genisoimage", "virt-xml-validate", "gpgv")
# Do not run third-party binaries, contact providers or request guest admin access for doctor.
GUEST = """set -eu
test "$(id -un)" = superpair
test "$(hostname -s)" = "$1"
echo connected
systemctl is-active --quiet gdm && echo desktop
systemctl is-active --quiet spice-vdagentd.socket && test -S /run/spice-vdagentd/spice-vdagent-sock && echo spice
test -f /etc/aibox-guest && echo setup
df -Pk / | awk 'NR==2 {print "disk=" $4}'
for agent in codex claude vibe opencode agy; do
    if test -x "$HOME/.local/bin/$agent"; then echo "$agent"; fi
done
if test -x /usr/bin/chatgpt && test -s /usr/share/applications/chatgpt.desktop; then echo chatgpt; fi
if test -x /usr/bin/claude-desktop && test -s /usr/share/applications/com.anthropic.Claude.desktop; then
    echo claude-desktop
fi
if test -x /usr/bin/antigravity-app && test -s /usr/share/applications/antigravity-app.desktop; then
    echo antigravity-app
fi
"""
JOURNAL = ("journalctl", "--no-pager", "-b", "-o", "short-iso", "--quiet",
           "-u", "cloud-final", "-u", "cloud-init", "-u", "gdm", "-u", "gdm3",
           "-u", "spice-vdagentd", "-u", "aibox-update", "-u", "systemd-networkd")


def _ssh(command, *, data=None):
    # Diagnostics must never accept a new host key or wait for an interactive prompt.
    result = subprocess.run([command[0], "-T", "-o", "StrictHostKeyChecking=yes",
                             "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", *command[1:]],
                            input=data or "", text=True, capture_output=True, timeout=9, errors="replace")
    if result.returncode:
        raise RuntimeError(_("SSH failed. Check the console and the saved host key."))
    return result.stdout


def _guest(name, cfg, add):
    try:
        flags = _ssh(remote.command(name, "bash", "-s", "--", name), data=GUEST).splitlines()
        if "connected" not in flags:
            raise RuntimeError(_("Check the VM name and SSH identity."))
    except ERRORS as exc:
        add("ssh", _("SSH connection"), "error", str(exc))
        return
    add("ssh", _("SSH connection"))
    if "setup" not in flags:
        add("setup", _("Guest setup"), "warning", _("Finish setup with spair -m {machine} setup.").format(machine=name))
        return
    add("desktop", _("Ubuntu desktop"), "ok" if "desktop" in flags else "error",
        "" if "desktop" in flags else _("Check the guest boot log for display errors."))
    add("spice", _("Desktop sharing"), "ok" if "spice" in flags else "warning",
        "" if "spice" in flags else _("SPICE is unavailable. Run spair -m {machine} setup.").format(machine=name))
    free = next((s[5:] for s in flags if s.startswith("disk=") and s[5:].isdigit()), "")
    if free and len(free) < 18:
        gib = int(free) / 1024**2
        add("free", _("Guest disk space"), "warning" if gib < 2 else "ok",
            _("{free:.1f} GiB free").format(free=gib))
    if cfg:
        missing = [key for key, enabled in cfg["agents"].items()
                   if enabled and ("agy" if key == "gemini" else key) not in flags]
        add("agents", _("Selected agents and apps"), "warning" if missing else "ok",
            _("Missing tools ({agents}). Run spair -m {machine} agents sync.").format(machine=name, agents=", ".join(missing)) if missing else "")


def doctor(name):
    """Report independent failures even if configuration or libvirt is unavailable."""
    config.valid_name(name)
    checks = []

    def add(key, title, status="ok", detail=""):
        checks.append(dict(id=key, title=title, status=status, detail=activity.clean(detail)[:800]))

    cfg = None
    try:
        cfg = config.validate(config.load(name))
        add("config", _("Machine settings"))
    except ERRORS as exc:
        add("config", _("Machine settings"), "error", str(exc).partition("\n")[0] or _("Check the YAML settings."))

    missing = [tool for tool in TOOLS if not shutil.which(tool)]
    add("tools", _("Host tools"), "error" if missing else "ok", ", ".join(missing))
    kvm = Path("/dev/kvm").is_char_device()
    add("kvm", _("Hardware virtualization"), "ok" if kvm else "error",
        "" if kvm else _("Check virtualization in the firmware and the KVM kernel modules."))
    try:
        mode = graphics.mode(cfg) if cfg else "auto"
        cards = graphics.candidates(mode)
        add("gpu", _("Graphics card"), "ok", cards[0]["label"] if cards else _("Software rendering"))
    except ERRORS as exc:
        add("gpu", _("Graphics card"), "error", str(exc))

    try:
        names = ws.virsh("list", "--all", "--name").splitlines()
    except ERRORS as exc:
        add("libvirt", _("Virtualization service"), "error",
            _("Check access to qemu:///system. {error}").format(error=str(exc)))
        return checks
    add("libvirt", _("Virtualization service"))
    progress = activity.current_installation(name)
    if progress:
        index, total, title = progress
        add("installing", _("Installation in progress"), "running",
            _("Step {number} of {total} · {title}").format(number=index, total=total, title=title))
        # Some guest files, services and agents are deliberately missing until
        # setup finishes. Do not offer a concurrent recovery or sync.
        add("guest", _("Guest checks"), "skip", _("Wait for installation to finish."))
        return checks
    if name not in names:
        if ws.state_dir(name).exists():
            add("domain", _("Virtual machine"), "error", _("VM missing. Check libvirt before reusing its files."))
        else:
            add("domain", _("Virtual machine"), "skip", _("Not created yet."))
        return checks
    try:
        current = machines.inspect(name)
        state = current["state"]
        states = {"shut off": _("Stopped"), "running": _("Running"), "paused": _("Paused")}
        add("domain", _("Virtual machine"), "ok" if state in ("running", "shut off") else "warning",
            states.get(state, state))
        if not current["accel3d"]:
            add("3d", _("3D acceleration"), "skip", _("Software rendering"))
        if cfg:
            machines.require_dev_sudo(cfg, current["dev_sudo"])
            changes = machines.diff(cfg, current)
            if changes:
                add("diff", _("Pending settings"), "warning", ", ".join(sorted(changes)))
    except ERRORS + (KeyError, AttributeError, TypeError) as exc:
        add("definition", _("VM configuration"), "error", str(exc))
        return checks
    for key, title, cmd in (("network", _("Network"), "net-list"), ("pool", _("Storage"), "pool-list")):
        try:
            active = name in ws.virsh(cmd, "--name").splitlines()
            add(key, title, "ok" if active else "warning",
                "" if active else _("Inactive. Check the service in virt-manager."))
        except ERRORS as exc:
            add(key, title, "error", str(exc))
    state_dir = ws.state_dir(name)
    ready = all((state_dir / item).is_file() for item in ("ssh.conf", "known_hosts", "superpair", "ops"))
    add("credentials", _("SSH files"), "ok" if ready else "error",
        "" if ready else _("Missing SSH files. Check spair -m {machine} paths.").format(machine=name))
    pending = ws.pending_step(name, state)
    if pending:
        advice = {
            "setup": _("Finish setup with spair -m {machine} setup."),
            "install": _("Install host shortcuts with spair -m {machine} install."),
            "sync": _("Apply the saved selection with spair -m {machine} agents sync."),
        }
        add("pending", _("Incomplete installation"), "warning", advice[pending].format(machine=name))
    if state == "running" and ready:
        _guest(name, cfg, add)
    else:
        add("guest", _("Guest checks"), "skip", _("Requires a running VM and SSH."))
    return checks


def _libvirt(name, count):
    # Prefer the per-domain QEMU log. Only include diagnostics, never its full launch command.
    file = Path("/var/log/libvirt/qemu") / (name + ".log")
    try:
        lines = activity.tail(file, 3000)
    except PermissionError:
        lines = []
    if lines:
        return [line for line in lines if re.search(r"error|failed|warning|shutting down|starting up|"
                                                     r"qemu-system-\S+: |EGL_", line, re.I)
                and not line.startswith(("-", " ", "/"))][-count:]
    # Non-root Ubuntu users can sometimes read the service journal instead.
    journal = subprocess.run(["journalctl", "--no-pager", "--quiet", "-o", "short-iso",
                              "-u", "libvirtd", "-u", "virtqemud", "-n", "2000"],
                             text=True, capture_output=True, timeout=6, errors="replace")
    # Avoid leaking entries for similarly named VMs.
    match = re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])")
    lines = [line for line in journal.stdout.splitlines() if match.search(line)]
    if not lines:
        raise RuntimeError(_("No readable libvirt events for this VM. Check the activity log first."))
    return lines[-count:]


def logs(name, source, count):
    config.valid_name(name)
    if not 1 <= count <= 500:
        raise ValueError(_("Choose between 1 and 500 lines."))
    if source == "app":
        lines = activity.tail(activity.path(name), count)
    elif source == "libvirt":
        machines.verify_domain(name)
        lines = _libvirt(name, count)
    elif source == "guest":
        machines.verify_domain(name)
        if ws.state(name) != "running":
            raise RuntimeError(_("Start the VM to read its boot log."))
        command = remote.command(name, *JOURNAL, "-n", str(count), admin=True)
        lines = _ssh(command).splitlines()[-count:]
    else:
        raise ValueError(source)
    return [activity.clean(line[:4096]) for line in lines]


def display(checks):
    return "\n".join(f'[{item["status"]}] {item["title"]}' +
                     (" · " + item["detail"] if item["detail"] else "") for item in checks)


def cli(name, args):
    result = {"machine": name, "version": ws.VERSION}
    try:
        if args.action == "doctor":
            checks = doctor(name)
            result.update(checks=checks, ok=not any(c["status"] == "error" for c in checks))
            output = display(checks)
        else:
            lines = logs(name, args.source, args.lines)
            result.update(source=args.source, lines=lines, ok=True)
            output = "\n".join(lines) or _("No events yet.")
    except ERRORS as exc:
        result.update(ok=False, error=activity.clean(str(exc)))
        output = result["error"]
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(output, file=sys.stderr if "error" in result else sys.stdout)
    return 0 if result["ok"] else 1
