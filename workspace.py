"""Local machine definition. No credentials in the project directory."""
import os
from pathlib import Path
import subprocess
import time

NAME = "ai-workspace"
URI = "qemu:///system"
IP = "192.168.241.2"
GW = "192.168.241.1"
MAC = "52:54:00:af:41:02"
DISK_GIB = 20
RAM_GIB = 20
VCPUS = 8
POOL = f"/var/lib/libvirt/images/{NAME}"
ROOT = Path(__file__).resolve().parent
STATE = Path.home() / ".local/share" / NAME
ROLES = {"ai": "dev", "ai-admin": "ops"}


def virsh(*args, check=True):
    return subprocess.run(["virsh", "-c", URI, *args], check=check, text=True,
                          env={**os.environ, "LC_ALL": "C"}, stdout=subprocess.PIPE).stdout.strip()


def state():
    return virsh("domstate", NAME)


def start():
    status = state()
    if status == "shut off":
        if NAME not in virsh("net-list", "--name").splitlines():
            virsh("net-start", NAME)
        virsh("start", NAME)
    elif status == "paused":
        virsh("resume", NAME)
    elif status != "running":
        raise RuntimeError(f"État de la VM incompatible avec le démarrage ({status}).")


def ssh(role, *args):
    return ["ssh", "-F", str(STATE / "ssh.conf"), role, *args]


def wait_ssh(timeout=160):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not subprocess.run(ssh("ai", "true"), stderr=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL).returncode:
            return
        time.sleep(2)
    raise RuntimeError("SSH indisponible. Consulter la console avec ./ai desktop.")


def ssh_config():
    return "".join(f"""Host {alias}
    HostName {IP}
    User {user}
    IdentityFile "{STATE}/{user}"
    UserKnownHostsFile "{STATE}/known_hosts"
    HostKeyAlias {NAME}
    IdentitiesOnly yes
    IdentityAgent none
    ForwardAgent no
    ForwardX11 no
    BatchMode yes
    ConnectTimeout 4
    StrictHostKeyChecking accept-new
    ServerAliveInterval 30
""" for alias, user in ROLES.items())


def network_xml():
    return f"""<network>
  <name>{NAME}</name>
  <bridge name="virbr-ai" stp="off"/>
  <forward mode="nat"/>
  <ip address="{GW}" netmask="255.255.255.0"/>
</network>"""


def filter_xml():
    # clean-traffic validates source MAC/IP/ARP and excludes IPv6 and other L2 traffic.
    rules = ['<filterref filter="clean-traffic"/>']

    def rule(action, direction, priority, protocol):
        rules.append(f'<rule action="{action}" direction="{direction}" priority="{priority}">'
                     f'<{protocol}/></rule>')

    rule("accept", "in", 10, f'tcp srcipaddr="{GW}" dstportstart="22"')
    for protocol in ("udp", "tcp"):
        rule("accept", "out", 20, f'{protocol} dstipaddr="{GW}" dstportstart="53"')
    for cidr in ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
                 "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/3"):
        net, prefix = cidr.split("/")
        rule("drop", "out", 100, f'all dstipaddr="{net}" dstipmask="{prefix}"')
    for port in (80, 443, 22):
        rule("accept", "out", 200, f'tcp dstportstart="{port}"')
    rule("accept", "out", 200, 'udp dstportstart="123"')
    rule("drop", "inout", 1000, "all")
    return f'<filter name="{NAME}" chain="root">' + "\n".join(rules) + "</filter>"


def domain_xml():
    return f"""<domain type="kvm">
  <name>{NAME}</name>
  <title>AI Workspace</title>
  <memory unit="GiB">{RAM_GIB}</memory>
  <vcpu>{VCPUS}</vcpu>
  <os><type arch="x86_64" machine="q35">hvm</type><boot dev="hd"/></os>
  <features><acpi/><apic/></features>
  <cpu mode="host-passthrough"/>
  <clock offset="utc"/>
  <devices>
    <disk type="file" device="disk">
      <driver name="qemu" type="qcow2" discard="unmap"/>
      <source file="{POOL}/system.qcow2"/>
      <target dev="vda" bus="virtio"/>
    </disk>
    <disk type="file" device="cdrom">
      <driver name="qemu" type="raw"/>
      <source file="{POOL}/seed.iso"/>
      <target dev="sda" bus="sata"/><readonly/>
    </disk>
    <interface type="network">
      <mac address="{MAC}"/><source network="{NAME}"/><model type="virtio"/>
      <filterref filter="{NAME}"><parameter name="IP" value="{IP}"/></filterref>
    </interface>
    <graphics type="spice">
      <listen type="none"/><clipboard copypaste="no"/><filetransfer enable="no"/>
    </graphics>
    <video><model type="virtio" heads="1" primary="yes"/></video>
    <input type="tablet" bus="usb"/>
    <channel type="spicevmc"><target type="virtio" name="com.redhat.spice.0"/></channel>
    <serial type="pty"><target port="0"/></serial>
    <console type="pty"><target type="serial" port="0"/></console>
    <rng model="virtio"><backend model="random">/dev/urandom</backend></rng>
  </devices>
</domain>"""
