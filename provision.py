"""Provision per-user secrets and a fresh, independent libvirt domain."""
import ipaddress
import json
import os
from pathlib import Path
import pwd
import secrets
import sys
import shutil
import subprocess
import tempfile
import uuid

import yaml
from i18n import _
import config
import graphics
from workspace import (ROOT, aliases, pool_path, state_dir, start, ssh_config, virsh,
                       domain_xml, network_xml, filter_xml)


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def cloud_data(keys, password_hash, cfg=None):
    cfg = cfg or config.load()
    users = []
    for user in aliases(cfg["name"]).values():
        entry = dict(name=user, shell="/bin/bash", ssh_authorized_keys=[keys[user]])
        if user == "ops":
            entry.update(lock_passwd=True, sudo="ALL=(ALL) NOPASSWD:ALL")
        else:
            entry.update(lock_passwd=False, passwd=password_hash, gecos="AI Workspace")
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
    run("cloud-init", "schema", "--config-file", "user-data", cwd=directory)
    run("genisoimage", "-quiet", "-output", "seed.iso", "-volid", "cidata",
        "-joliet", "-rock", *data, cwd=directory)


def templates(directory, cfg, node):
    import machines
    domain = machines.configure_xml(graphics.enable(domain_xml(cfg), node), cfg)
    for typ, xml in [("network", network_xml(cfg)), ("nwfilter", filter_xml(cfg)), ("domain", domain)]:
        path = directory / (typ + ".xml")
        path.write_text(xml)
        run("virt-xml-validate", path, typ)


def _allow_traversal(directory, uid, *, confirmed=False):
    """Give only search permission to the Ubuntu QEMU account, never to 'other'."""
    if directory.is_symlink() or directory.stat().st_uid != os.getuid():
        raise ValueError(_("Unsupported home directory ({directory}).").format(directory=directory))
    raw = subprocess.check_output(["getfacl", "-cpnE", "--", str(directory)], text=True)
    acl = {line.rsplit(":", 1)[0]: line.rsplit(":", 1)[1]
           for line in raw.splitlines() if line.startswith(("user:", "group:", "other:", "mask:"))}
    user = f"user:{uid}"
    if user in acl:
        if "x" in acl[user] and "x" in acl["mask:"]:
            return
        raise RuntimeError(
            _("libvirt-qemu cannot traverse {directory}. Check the ACLs.").format(directory=directory))
    if "x" in acl["other:"] and not any(k.startswith("group:") and k != "group:" for k in acl):
        return
    mask = acl.get("mask:", acl["group:"])
    if "x" not in mask and any("x" in v for k, v in acl.items() if k not in ("user:", "other:")):
        raise RuntimeError(
            _("Custom ACL mask on {directory}. Check traversal permissions.").format(directory=directory))
    if directory == Path.home() and not confirmed:
        if not sys.stdin.isatty():
            raise RuntimeError(_("libvirt-qemu needs permission to traverse the home directory. "
                                 "Confirm with --allow-home-traversal or create the VM from the app."))
        message = _("Allow libvirt-qemu to traverse {directory} without listing its contents? "
                    "Existing permissions still apply to known paths. [y/N]").format(directory=directory)
        if input(message + " ").strip().lower() not in ("o", "oui", "y", "yes"):
            raise RuntimeError(_("Creation canceled. Home directory permissions are unchanged."))
    print(_("Granting libvirt-qemu traversal permission only on {directory}").format(directory=directory),
          file=sys.stderr)
    subprocess.run(["setfacl", "-n", "-m", f"u:{uid}:--x,m::{mask[:2]}x", "--", str(directory)], check=True)


def prepare_storage(name, *, allow_home_traversal=False):
    pool = Path(pool_path(name))
    pool.parent.mkdir(mode=0o700, exist_ok=True)
    if (pool.parent.resolve() != pool.parent or pool.parent.stat().st_uid != os.getuid()
            or pool.parent.stat().st_mode & 0o022):
        raise ValueError(_("Unsafe VM directory ({directory}).").format(directory=pool.parent))
    try:
        uid = pwd.getpwnam("libvirt-qemu").pw_uid
    except KeyError as exc:
        raise RuntimeError(_("The libvirt-qemu account is missing. Check libvirt-daemon-system.")) from exc
    pool.mkdir(mode=0o700)
    try:
        for directory in (Path.home(), pool.parent, pool):
            _allow_traversal(directory, uid, confirmed=allow_home_traversal)
    except Exception:
        pool.rmdir()
        raise
    return pool


def preflight(cfg):
    name = cfg["name"]
    run("kvm-ok")
    for cmd in ("list", "net-list", "pool-list", "nwfilter-list"):
        args = ["--all", "--name"] if cmd != "nwfilter-list" else []
        if name in virsh(cmd, *args).split():
            raise RuntimeError(_("{name} already exists ({cmd}). Creation canceled.").format(name=name, cmd=cmd))
    state = state_dir(name)
    if state.is_symlink() or (state.exists() and any(p.name != "profiles" for p in state.iterdir())):
        raise RuntimeError(
            _("Local state already exists in {state}. Do not overwrite the keys.").format(state=state))
    pool = Path(pool_path(name))
    if pool.exists() or pool.is_symlink():
        raise RuntimeError(_("The directory {pool} already exists. Creation canceled.").format(pool=pool))
    network = ipaddress.ip_network(cfg["network"]["ip"] + "/24", strict=False)
    routes = json.loads(subprocess.check_output(["ip", "-j", "-4", "route"]))
    for route in routes:
        dst = route.get("dst", "default")
        if dst != "default" and network.overlaps(ipaddress.ip_network(dst, strict=False)):
            raise RuntimeError(_("Subnet {network} overlaps route {dst}.").format(network=network, dst=dst))


def create(cfg, *, allow_home_traversal=False):
    config.validate(cfg)
    name = cfg["name"]
    state = state_dir(name)
    preflight(cfg)
    node = graphics.candidates(cfg["graphics"]["gpu"])[0]["node"]
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        templates(directory, cfg, node)
        base = subprocess.check_output([ROOT / "scripts/image.sh"], text=True).strip()
        pool = prepare_storage(name, allow_home_traversal=allow_home_traversal)
        disk = pool / "system.qcow2"
        shutil.copyfile(base, disk)
        disk.chmod(0o600)
        run("qemu-img", "resize", "-f", "qcow2", disk, f'{cfg["resources"]["disk"]}G')
        run("qemu-img", "check", "-f", "qcow2", disk)
        old_mask = os.umask(0o077)
        try:
            state.mkdir(parents=True, mode=0o700, exist_ok=True)
            if (state / "ssh.conf").exists():
                raise RuntimeError(_("Another deployment is in progress."))
            seed(directory, cfg)
            shutil.copyfile(directory / "seed.iso", pool / "seed.iso")
            (state / "base-image").write_text(Path(base).name + "\n")
        finally:
            os.umask(old_mask)
        virsh("pool-define-as", name, "dir", "--target", pool_path(name))
        virsh("pool-start", name)
        virsh("pool-autostart", name)
        virsh("net-define", str(directory / "network.xml"))
        virsh("net-start", name)
        virsh("net-autostart", name)
        virsh("nwfilter-define", str(directory / "nwfilter.xml"))
        virsh("define", str(directory / "domain.xml"), "--validate")
        start(name)
        print(_("VM started. Run aibox --profile {name} setup to install the software.").format(name=name))
