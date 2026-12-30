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
from .workspace import (ROOT, aliases, log_path, pool_path, state_dir, start, ssh_config, virsh,
                       domain_xml, network_xml, filter_xml)


def run(*args, **kwargs):
    subprocess.run(args, check=True, capture_output=True, **kwargs)


def progress(title, step):
    activity.stage(title, step)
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
            if user == "superpair" and cfg["security"]["dev_sudo"] is True:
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


def require_unallocated(*names):
    for cmd in ("list", "net-list", "pool-list", "nwfilter-list"):
        args = ["--all", "--name"] if cmd != "nwfilter-list" else []
        allocated = virsh(cmd, *args).split()
        for name in names:
            if name in allocated:
                raise RuntimeError(_("{name} already exists in libvirt.").format(name=name))
    for name in names:
        state = state_dir(name)
        if state.is_symlink() or state.exists():
            raise RuntimeError(
                _("Local state already exists in {state}. Do not overwrite the keys.").format(state=state))


def rename_draft(name, new_name):
    """Rename only saved settings, before any VM resources or credentials exist."""
    source, target = config.path(name), config.path(new_name)
    old_log, new_log = log_path(name), log_path(new_name)
    with config.save_lock():
        if not source.is_file():
            raise ValueError(_("Machine not found ({name}).").format(name=name))
        if any(path.is_symlink() or path.exists() for path in (target, new_log)):
            raise ValueError(_("This name is already in use. Choose another one."))
        require_unallocated(name, new_name)
        cfg = config.load(name)
        if (old_log.parent.is_symlink() or old_log.is_symlink()
                or (old_log.exists() and (not old_log.is_file() or old_log.stat().st_nlink != 1))):
            raise RuntimeError(_("Unexpected activity log. Rename canceled."))
        active = config.active_name() == name
        cfg["name"] = new_name
        config.write_private(target, config.dumps(cfg), new=True)
        linked = False
        try:
            if old_log.exists():
                os.link(old_log, new_log, follow_symlinks=False)
                linked = True
            if active:
                config.set_active(new_name)
            if linked:
                old_log.unlink()
            source.unlink()
        except (OSError, ValueError):
            if active and config.active_name() == new_name:
                config.set_active(name)
            if linked:
                if not old_log.exists():
                    os.link(new_log, old_log, follow_symlinks=False)
                new_log.unlink()
            target.unlink()
            raise


def preflight(cfg):
    name = cfg["name"]
    if not Path("/dev/kvm").is_char_device():
        raise RuntimeError(_("Check virtualization in the firmware and the KVM kernel modules."))
    require_unallocated(name)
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
    progress(_("Checking host requirements"), "host")
    preflight(cfg)
    node = graphics.preferred_node(cfg)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        templates(directory, cfg, node)
        progress(_("Preparing Ubuntu image"), "image")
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
            # Preparing the image can take minutes. A concurrent rename must
            # either win before this point or see the credentials directory.
            with config.save_lock():
                if not config.path(name).is_file() or config.load(name) != cfg:
                    raise RuntimeError(_("The file has changed. Review the settings before continuing."))
                state.mkdir(parents=True, mode=0o700)
            seed(directory, cfg)
            (state / "base-image").write_text(Path(base).name + "\n")
        finally:
            os.umask(old_mask)
        progress(_("Storage"), "storage")
        virsh("pool-define-as", name, "dir", "--target", pool_path(name))
        virsh("pool-build", name)
        virsh("pool-start", name)
        virsh("pool-autostart", name)
        upload(disk, "qcow2", cfg)
        upload(directory / "seed.iso", "raw", cfg)
        progress(_("Network"), "boot")
        virsh("net-define", str(directory / "network.xml"))
        virsh("net-start", name)
        virsh("net-autostart", name)
        virsh("nwfilter-define", str(directory / "nwfilter.xml"))
        virsh("define", str(directory / "domain.xml"), "--validate")
        (state / "pending-setup").touch(mode=0o600)
        progress(_("Starting VM…"), "boot")
        start(name)
