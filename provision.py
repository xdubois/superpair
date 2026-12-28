"""Create a fresh, independent KVM machine without touching existing VM disks."""
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import uuid

import yaml

from workspace import (ROOT, STATE, NAME, DISK_GIB, POOL, MAC, IP, GW, ROLES, start,
                       ssh_config, virsh, domain_xml, network_xml, filter_xml)


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def cloud_data(keys, password_hash):
    users = []
    for user in ROLES.values():
        entry = dict(name=user, shell="/bin/bash", ssh_authorized_keys=[keys[user]])
        if user == "ops":
            entry.update(lock_passwd=True, sudo="ALL=(ALL) NOPASSWD:ALL")
        else:
            entry.update(lock_passwd=False, passwd=password_hash, gecos="AI Workspace")
        users.append(entry)
    config = dict(users=users, disable_root=True, ssh_pwauth=False, ssh_deletekeys=True,
                  timezone="Europe/Zurich", growpart={"mode": "auto", "devices": ["/"]},
                  resize_rootfs=True, chpasswd={"expire": False})
    network = {"version": 2, "ethernets": {"uplink": {
        "match": {"macaddress": MAC}, "dhcp4": False, "dhcp6": False, "accept-ra": False,
        "addresses": [IP + "/24"], "routes": [{"to": "default", "via": GW}],
        "nameservers": {"addresses": [GW]}}}}
    return {"user-data": "#cloud-config\n" + yaml.safe_dump(config),
            "meta-data": yaml.safe_dump({"instance-id": str(uuid.uuid4()), "local-hostname": NAME}),
            "network-config": yaml.safe_dump(network)}


def seed(directory):
    keys = {}
    for user in ROLES.values():
        key = STATE / user
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", NAME + "-" + user, "-f", key)
        keys[user] = key.with_suffix(".pub").read_text().strip()
    password = secrets.token_hex(10)
    (STATE / "desktop-password").write_text(password + "\n")
    (STATE / "ssh.conf").write_text(ssh_config())
    hashed = subprocess.check_output(["openssl", "passwd", "-6", "-stdin"],
                                     input=password + "\n", text=True).strip()
    data = cloud_data(keys, hashed)
    for file, value in data.items():
        (directory / file).write_text(value)
    run("cloud-init", "schema", "--config-file", "user-data", cwd=directory)
    run("genisoimage", "-quiet", "-output", "seed.iso", "-volid", "cidata",
        "-joliet", "-rock", *data, cwd=directory)


def templates(directory):
    for typ, xml in [("network", network_xml()), ("nwfilter", filter_xml()), ("domain", domain_xml())]:
        path = directory / (typ + ".xml")
        path.write_text(xml)
        run("virt-xml-validate", path, typ)


def upload(file, fmt):
    capacity = f"{DISK_GIB}GiB" if fmt == "qcow2" else str(file.stat().st_size)
    virsh("vol-create-as", NAME, file.name, capacity, "--allocation", "0", "--format", fmt)
    virsh("vol-upload", "--pool", NAME, file.name, str(file))


def create():
    os.umask(0o077)
    run("kvm-ok")
    for cmd in ("list", "net-list", "pool-list", "nwfilter-list"):
        args = ["--all", "--name"] if cmd != "nwfilter-list" else []
        if NAME in virsh(cmd, *args).split():
            raise SystemExit(f"{NAME} existe déjà ({cmd}). Création annulée.")
    if STATE.exists():
        raise SystemExit(f"État existant dans {STATE}. Ne pas écraser les clés.")
    if "192.168.241.0/24" in subprocess.check_output(["ip", "-4", "route"], text=True):
        raise SystemExit("Le sous-réseau de la VM est déjà utilisé.")
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        templates(directory)
        base = subprocess.check_output([ROOT / "scripts/image.sh"], text=True).strip()
        disk = directory / "system.qcow2"
        shutil.copyfile(base, disk)
        run("qemu-img", "resize", "-f", "qcow2", disk, f"{DISK_GIB}G")
        run("qemu-img", "check", "-f", "qcow2", disk)
        STATE.mkdir(parents=True, mode=0o700)
        seed(directory)
        (STATE / "base-image").write_text(Path(base).name + "\n")
        virsh("pool-define-as", NAME, "dir", "--target", POOL)
        virsh("pool-build", NAME)
        virsh("pool-start", NAME)
        virsh("pool-autostart", NAME)
        upload(disk, "qcow2")
        upload(directory / "seed.iso", "raw")
        virsh("net-define", str(directory / "network.xml"))
        virsh("net-start", NAME)
        virsh("net-autostart", NAME)
        virsh("nwfilter-define", str(directory / "nwfilter.xml"))
        virsh("define", str(directory / "domain.xml"), "--validate")
        start()
        print("VM démarrée. Installation des logiciels via ./ai setup.")


if __name__ == "__main__":
    create()
