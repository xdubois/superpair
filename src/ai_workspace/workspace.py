"""Local machine definition. No credentials in the project directory."""
import os
from email.parser import Parser
from pathlib import Path
import subprocess
import time
from xml.sax.saxutils import quoteattr

from . import ROOT, config
from .i18n import _

NAME = config.DEFAULT_NAME
URI = "qemu:///system"
ACCESS_NS = "urn:ai-workspace:access:1"
with (ROOT / "packaging/control").open(encoding="utf-8") as _control:
    _metadata = Parser().parse(_control)
VERSION = _metadata["Version"]
HOMEPAGE = _metadata["Homepage"]
STATE = Path.home() / ".local/share/ai-workspace"


def state_dir(name=NAME):
    return STATE / "machines" / config.valid_name(name)


def pending_step(name, status):
    """Only recovery for a known installation stage is actionable."""
    directory = state_dir(name)
    if status == "missing":
        return "partial" if directory.exists() or directory.is_symlink() else None
    for step in ("setup", "install", "sync"):
        if (directory / ("pending-" + step)).is_file():
            return step
    return None


def log_path(name):
    # Creating the credentials directory before provisioning would block preflight.
    return STATE / "logs" / (config.valid_name(name) + ".log")


def aliases(name=NAME):
    stem = "ai" if name == NAME else "ai-" + config.valid_name(name)
    return {stem: "superpair", stem + "-admin": "ops"}


def pool_path(name):
    return f"/var/lib/libvirt/images/{config.valid_name(name)}"


def cache_dir():
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ai-workspace"


def locations(name):
    pool = Path(pool_path(name))
    return {
        "config": str(config.path(name)),
        "active": str(config.BASE / "active"),
        "state": str(state_dir(name)),
        "log": str(log_path(name)),
        "disk": str(pool / "system.qcow2"),
        "seed": str(pool / "seed.iso"),
        "cache": str(cache_dir()),
        "libvirt": URI,
    }


def virsh(*args, check=True):
    query = args[0] in ("list", "net-list", "pool-list", "nwfilter-list", "domstate", "dumpxml", "domblkinfo", "domstats")
    result = subprocess.run(["virsh", "-c", URI, *args], text=True,
                            env={**os.environ, "LC_ALL": "C"}, capture_output=True, timeout=10 if query else None)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or _("virsh {command} failed").format(command=args[0]))
    return result.stdout.strip()


def state(name=NAME):
    return virsh("domstate", name)


def start(name=NAME):
    from . import graphics
    from . import machines
    machines.verify_start(name)
    status = state(name)
    if status == "shut off":
        if name not in virsh("net-list", "--name").splitlines():
            virsh("net-start", name)
        graphics.start(name, graphics.mode(config.load(name)))
        return
    graphics.accelerated(virsh("dumpxml", name))
    if status == "paused":
        virsh("resume", name)
    elif status != "running":
        raise RuntimeError(_("Cannot start the VM in its current state ({status}).").format(status=status))


def ssh(role, *args, name=NAME, tty=None):
    options = [] if tty is None else ["-t" if tty else "-T"]
    return ["ssh", "-F", str(state_dir(name) / "ssh.conf"), *options, role, *args]


def wait_ssh(name=NAME, timeout=160):
    command = ssh(next(iter(aliases(name))), "true", name=name)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not subprocess.run(command, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL).returncode:
            return
        time.sleep(2)
    raise RuntimeError(_("SSH is unavailable. Open the console with spair -m {machine} desktop.").format(machine=name))


def ssh_config(cfg=None):
    cfg = cfg or config.load()
    name = cfg["name"]
    directory = state_dir(name)
    return "".join(f"""Host {alias}
    HostName {cfg["network"]["ip"]}
    User {user}
    IdentityFile "{directory}/{user}"
    UserKnownHostsFile "{directory}/known_hosts"
    HostKeyAlias {name}
    IdentitiesOnly yes
    IdentityAgent none
    ForwardAgent no
    ForwardX11 no
    BatchMode yes
    ConnectTimeout 4
    StrictHostKeyChecking accept-new
    ServerAliveInterval 30
""" for alias, user in aliases(name).items())


def network_xml(cfg=None):
    cfg = cfg or config.load()
    gw = cfg["network"]["gateway"]
    bridge = "virbr-ai" if cfg["name"] == NAME else "virbr-ai" + gw.split(".")[2]
    return f"""<network>
  <name>{cfg["name"]}</name>
  <bridge name="{bridge}" stp="off"/>
  <forward mode="nat"/>
  <ip address="{gw}" netmask="255.255.255.0"/>
</network>"""


def filter_xml(cfg=None):
    cfg = cfg or config.load()
    gw = cfg["network"]["gateway"]
    # clean-traffic validates source MAC/IP/ARP and excludes IPv6 and other L2 traffic.
    rules = ['<filterref filter="clean-traffic"/>']

    def rule(action, direction, priority, protocol):
        rules.append(f'<rule action="{action}" direction="{direction}" priority="{priority}">'
                     f'<{protocol}/></rule>')

    rule("accept", "in", 10, f'tcp srcipaddr="{gw}" dstportstart="22"')
    for protocol in ("udp", "tcp"):
        rule("accept", "out", 20, f'{protocol} dstipaddr="{gw}" dstportstart="53"')
    for cidr in ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
                 "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/3"):
        net, prefix = cidr.split("/")
        rule("drop", "out", 100, f'all dstipaddr="{net}" dstipmask="{prefix}"')
    for port in (80, 443, 22):
        rule("accept", "out", 200, f'tcp dstportstart="{port}"')
    rule("accept", "out", 200, 'udp dstportstart="123"')
    rule("drop", "inout", 1000, "all")
    return f'<filter name="{cfg["name"]}" chain="root">' + "\n".join(rules) + "</filter>"


def domain_xml(cfg=None):
    cfg = cfg or config.load()
    name = cfg["name"]
    resources = cfg["resources"]
    network = cfg["network"]
    clipboard = "yes" if cfg["security"]["clipboard"] else "no"
    file_transfer = "yes" if cfg["security"]["file_transfer"] else "no"
    dev_sudo = "yes" if cfg["security"]["dev_sudo"] is True else "no"
    pool = pool_path(name)
    return f"""<domain type="kvm">
  <name>{name}</name>
  <title>SuperPair · {name}</title>
  <metadata><aibox:access xmlns:aibox="{ACCESS_NS}" dev_sudo="{dev_sudo}"/></metadata>
  <memory unit="GiB">{resources["memory"]}</memory>
  <vcpu>{resources["cpu"]}</vcpu>
  <os><type arch="x86_64" machine="q35">hvm</type><boot dev="hd"/></os>
  <features><acpi/><apic/></features>
  <cpu mode="host-passthrough"/>
  <clock offset="utc"/>
  <devices>
    <disk type="file" device="disk">
      <driver name="qemu" type="qcow2" discard="unmap"/>
      <source file={quoteattr(pool + '/system.qcow2')}/>
      <target dev="vda" bus="virtio"/>
    </disk>
    <disk type="file" device="cdrom">
      <driver name="qemu" type="raw"/>
      <source file={quoteattr(pool + '/seed.iso')}/>
      <target dev="sda" bus="sata"/><readonly/>
    </disk>
    <interface type="network">
      <mac address="{network["mac"]}"/><source network="{name}"/><model type="virtio"/>
      <filterref filter="{name}"><parameter name="IP" value="{network["ip"]}"/></filterref>
    </interface>
    <graphics type="spice">
      <listen type="none"/><clipboard copypaste="{clipboard}"/><filetransfer enable="{file_transfer}"/>
    </graphics>
    <video><model type="virtio" heads="1" primary="yes"/></video>
    <input type="tablet" bus="usb"/>
    <channel type="spicevmc"><target type="virtio" name="com.redhat.spice.0"/></channel>
    <serial type="pty"><target port="0"/></serial>
    <console type="pty"><target type="serial" port="0"/></console>
    <rng model="virtio"><backend model="random">/dev/urandom</backend></rng>
  </devices>
</domain>"""
