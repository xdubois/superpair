"""Provision per-user secrets and a fresh, independent libvirt domain."""
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import uuid

import yaml
from .i18n import _
from . import activity, config, graphics
from .workspace import (ROOT, aliases, pool_path, state_dir, start, ssh_config, virsh,
                       domain_xml, network_xml, filter_xml)


def run(*args, **kwargs):
    subprocess.run(args, check=True, capture_output=True, **kwargs)


def progress(title):
    activity.stage(title)
    if sys.stderr.isatty():
        print(f"→ {title}", file=sys.stderr, flush=True)


def cloud_data(keys, password_hash, cfg=None):
    cfg = cfg or config.load()
    users = []
    for user in aliases(cfg["name"]).values():
        entry = dict(name=user, shell="/bin/bash", ssh_authorized_keys=[keys[user]])
        if user == "ops":
            entry.update(lock_passwd=True, sudo="ALL=(ALL) NOPASSWD:ALL")
        else:
            entry.update(lock_passwd=False, passwd=password_hash, gecos="SuperPair")
            if user == "dev" and cfg["security"]["dev_sudo"] is True:
                entry["sudo"] = "ALL=(ALL) NOPASSWD:ALL"
        users.append(entry)
    setup = dict(users=users, disable_root=True, ssh_pwauth=False, ssh_deletekeys=True,
                 timezone="Europe/Zurich", growpart={"mode": "auto", "devices": ["/"]},
                 resize_rootfs=True, chpasswd={"expire": False})
    net = cfg["network"]
    network = {"version": 2, "ethernets": {"uplink": {
        "match": {"macaddress": net["mac"]}, "dhcp4": False, "dhcp6": False, "accept-ra": False,
        "addresses": [net["ip"] + "/24"], "routes": [{"to": "default", "via": net["gateway"]}],
        "nameservers": {"addresses": [net["gateway"]]}}}}
    return {"user-data": "#cloud-config\n" + yaml.safe_dump(setup),
            "meta-data": yaml.safe_dump({"instance-id": str(uuid.uuid4()), "local-hostname": cfg["name"]}),
            "network-config": yaml.safe_dump(network)}


def seed(directory, cfg):
    name = cfg["name"]
    state = state_dir(name)
    keys = {}
    for user in aliases(name).values():
        key = state / user
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name + "-" + user, "-f", key)
        keys[user] = key.with_suffix(".pub").read_text().strip()
    password = secrets.token_hex(10)
    (state / "desktop-password").write_text(password + "\n")
    (state / "ssh.conf").write_text(ssh_config(cfg))
    hashed = subprocess.check_output(["openssl", "passwd", "-6", "-stdin"],
                                     input=password + "\n", text=True).strip()
    data = cloud_data(keys, hashed, cfg)
    for file, value in data.items():
        (directory / file).write_text(value)
    run("genisoimage", "-quiet", "-output", "seed.iso", "-volid", "cidata",
        "-joliet", "-rock", *data, cwd=directory)


def templates(directory, cfg, node):
    from . import machines
    domain = machines.configure_xml(graphics.enable(domain_xml(cfg), node), cfg)
    for typ, xml in [("network", network_xml(cfg)), ("nwfilter", filter_xml(cfg)), ("domain", domain)]:
        path = directory / (typ + ".xml")
        path.write_text(xml)
        run("virt-xml-validate", path, typ)


def upload(file, fmt, cfg):
    name = cfg["name"]
    capacity = f'{cfg["resources"]["disk"]}GiB' if fmt == "qcow2" else str(file.stat().st_size)
    virsh("vol-create-as", name, file.name, capacity, "--allocation", "0", "--format", fmt)
    expected = f"{pool_path(name)}/{file.name}"
    if virsh("vol-path", file.name, "--pool", name) != expected:
        raise RuntimeError(_("The system volume does not belong to this machine."))
    virsh("vol-upload", "--pool", name, file.name, str(file))


def preflight(cfg):
    name = cfg["name"]
    if not Path("/dev/kvm").is_char_device():
        raise RuntimeError(_("Check virtualization in the firmware and the KVM kernel modules."))
    for cmd in ("list", "net-list", "pool-list", "nwfilter-list"):
        args = ["--all", "--name"] if cmd != "nwfilter-list" else []
        if name in virsh(cmd, *args).split():
            raise RuntimeError(_("{name} already exists ({cmd}). Creation canceled.").format(name=name, cmd=cmd))
    state = state_dir(name)
    if state.is_symlink() or state.exists():
        raise RuntimeError(
            _("Local state already exists in {state}. Do not overwrite the keys.").format(state=state))
    network = ipaddress.ip_network(cfg["network"]["ip"] + "/24", strict=False)
    routes = json.loads(subprocess.check_output(["ip", "-j", "-4", "route"]))
    for route in routes:
        dst = route.get("dst", "default")
        if dst != "default" and network.overlaps(ipaddress.ip_network(dst, strict=False)):
            raise RuntimeError(_("Subnet {network} overlaps route {dst}.").format(network=network, dst=dst))


def create(cfg):
    config.validate(cfg)
    name = cfg["name"]
    state = state_dir(name)
    progress(_("Checking host requirements"))
    preflight(cfg)
    node = graphics.preferred_node(cfg)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        templates(directory, cfg, node)
        progress(_("Preparing Ubuntu image"))
        try:
            base = subprocess.check_output([ROOT / "scripts/image.sh"], text=True, stderr=subprocess.PIPE).strip()
        except subprocess.CalledProcessError:
            raise RuntimeError(_("Could not download or verify the Ubuntu image. Check your connection and retry.")) from None
        disk = directory / "system.qcow2"
        shutil.copyfile(base, disk)
        disk.chmod(0o600)
        run("qemu-img", "resize", "-f", "qcow2", disk, f'{cfg["resources"]["disk"]}G')
        run("qemu-img", "check", "-f", "qcow2", disk)
        old_mask = os.umask(0o077)
        try:
            state.mkdir(parents=True, mode=0o700)
            seed(directory, cfg)
            (state / "base-image").write_text(Path(base).name + "\n")
        finally:
            os.umask(old_mask)
        progress(_("Storage"))
        virsh("pool-define-as", name, "dir", "--target", pool_path(name))
        virsh("pool-build", name)
        virsh("pool-start", name)
        virsh("pool-autostart", name)
        upload(disk, "qcow2", cfg)
        upload(directory / "seed.iso", "raw", cfg)
        progress(_("Network"))
        virsh("net-define", str(directory / "network.xml"))
        virsh("net-start", name)
        virsh("net-autostart", name)
        virsh("nwfilter-define", str(directory / "nwfilter.xml"))
        virsh("define", str(directory / "domain.xml"), "--validate")
        (state / "pending-setup").touch(mode=0o600)
        progress(_("Starting VM…"))
        start(name)
