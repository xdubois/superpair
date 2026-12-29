"""Delete one explicitly named SuperPair VM. Never follow guest or shared-folder paths."""
from contextlib import nullcontext
from pathlib import Path
from xml.etree import ElementTree as ET

import libvirt

from . import config, install, machines, workspace as ws
from .i18n import _


def warning(name):
    return _("This permanently deletes {machine}, its disk, all snapshots, settings, SSH keys and aliases. "
             "Files in shared folders on this computer are kept.").format(machine=name)


def _local_files(name):
    """Only accept the files created by provisioning, setup and snapshot annotation."""
    state = ws.state_dir(name)
    settings = config.path(name)
    log = ws.log_path(name)
    error = _("Unexpected local files for {machine}. Check spair -m {machine} paths.").format(machine=name)
    if (not settings.is_file() or not state.is_dir() or not (state / "ssh.conf").is_file()
            or any(p.resolve() != p for p in (settings, state, log))
            or (log.exists() and not log.is_file())):
        raise RuntimeError(error)
    managed = {"superpair", "ops", "superpair.pub", "ops.pub", "ssh.conf", "ssh-config.before", "known_hosts",
               "desktop-password", "base-image", "grow", "shares", "pending-sync", "pending-setup",
               "pending-install"}
    files = []
    for child in state.iterdir():
        if child.is_symlink():
            raise RuntimeError(error)
        if child.name == "snapshot-notes" and child.is_dir():
            for note in child.iterdir():
                machines.validate_snapshot_label(note.name)
                if note.is_symlink() or not note.is_file():
                    raise RuntimeError(error)
                files.append(note)
            files.append(child)
        elif child.name in managed and child.is_file():
            files.append(child)
        else:
            raise RuntimeError(error)
    return files + [state, log, settings]


def _exclusive(conn, name, bridge):
    """Check running and saved definitions, including volume references and backing chains."""
    directory = Path(ws.pool_path(name))
    for other in conn.listAllDomains():
        if other.name() == name:
            continue
        flags = [libvirt.VIR_DOMAIN_XML_INACTIVE] if other.isPersistent() else []
        if other.isActive():
            flags.append(0)
        for flag in flags:
            xml = ET.fromstring(other.XMLDesc(flag))
            for device in xml.iterfind("./devices//*"):
                if (device.get("network") == name or device.get("filter") == name
                        or device.get("bridge") == bridge or device.get("pool") == name
                        or any(Path(device.get(key, "")).is_relative_to(directory)
                               for key in ("file", "dev", "dir"))):
                    raise RuntimeError(_("Another VM uses this machine’s storage or network."))


def _resources(conn, cfg, expected_uuid):
    name = cfg["name"]
    domain = conn.lookupByName(name)
    root = machines.verify_domain(name, domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
    if not domain.isPersistent() or (expected_uuid is not None and domain.UUIDString() != expected_uuid):
        raise RuntimeError(_("The VM changed. Reopen its settings."))
    if domain.hasManagedSaveImage() or domain.listAllCheckpoints():
        raise RuntimeError(_("Resolve saved state or checkpoints in libvirt before deleting this VM."))
    for snapshot in domain.listAllSnapshots():
        xml = ET.fromstring(snapshot.getXMLDesc(0))
        if (xml.findtext("state") != "shutoff" or xml.findtext("domain/uuid") != domain.UUIDString()
                or xml.find("./disks/disk[@name='vda'][@snapshot='internal']") is None
                or xml.find("./disks/disk[@snapshot='external']") is not None):
            raise RuntimeError(_("Only internal offline snapshots can be deleted with this VM."))

    pool = conn.storagePoolLookupByName(name)
    network = conn.networkLookupByName(name)
    firewall = conn.nwfilterLookupByName(name)
    pool_xml = ET.fromstring(pool.XMLDesc(0))
    net = ET.fromstring(network.XMLDesc(0))
    rules = ET.fromstring(firewall.XMLDesc(0))
    bridge = ET.fromstring(ws.network_xml(cfg)).find("bridge").get("name")
    nic = root.find("./devices/interface")
    gateway = cfg["network"]["gateway"]
    error = _("The storage or network does not match {machine}. Check libvirt.").format(machine=name)
    if (pool_xml.get("type") != "dir" or pool_xml.findtext("target/path") != ws.pool_path(name)
            or not pool.isActive() or not pool.isPersistent() or not network.isPersistent()
            or net.find("forward[@mode='nat']") is None or net.find(f"bridge[@name='{bridge}']") is None
            or net.find(f"ip[@address='{gateway}']") is None
            or rules.find("filterref[@filter='clean-traffic']") is None
            or rules.find(f"rule/tcp[@srcipaddr='{gateway}']") is None
            or nic.find(f"mac[@address='{cfg['network']['mac']}']") is None
            or nic.find(f"filterref/parameter[@name='IP'][@value='{cfg['network']['ip']}']") is None):
        raise RuntimeError(error)
    volumes = {vol.name(): vol for vol in pool.listAllVolumes()}
    if set(volumes) != {"system.qcow2", "seed.iso"}:
        raise RuntimeError(error)
    for filename, vol in volumes.items():
        xml = ET.fromstring(vol.XMLDesc(0))
        formats = ("qcow2",) if filename == "system.qcow2" else ("raw", "iso")
        if (vol.path() != f"{ws.pool_path(name)}/{filename}" or xml.get("type") != "file"
                or xml.find("backingStore") is not None or xml.find("target/format") is None
                or xml.find("target/format").get("type") not in formats):
            raise RuntimeError(error)
    _exclusive(conn, name, bridge)
    return domain, network, firewall, pool, volumes


def delete(name, confirmation, *, expected_uuid=None, dry_run=False):
    config.valid_name(name)
    if not dry_run and confirmation != name:
        raise ValueError(_("Type the exact machine name to confirm deletion."))
    removed = False
    try:
        connect = libvirt.openReadOnly if dry_run else libvirt.open
        lock = nullcontext() if dry_run else config.save_lock()
        with lock, connect(ws.URI) as conn:
            files = _local_files(name)
            cfg = config.load(name)
            ssh = install.ssh_without_machine(name)
            remaining = [n for n in config.configured_names() if n != name]
            domain, network, firewall, pool, volumes = _resources(conn, cfg, expected_uuid)
            if dry_run:
                return
            active = config.active_name()
            uid = domain.UUIDString()
            if domain.state()[0] != libvirt.VIR_DOMAIN_SHUTOFF or domain.isActive():
                raise RuntimeError(_("Shut down the VM before this operation."))
            # Undefine first so it cannot be restarted against a partially removed disk.
            domain.undefineFlags(libvirt.VIR_DOMAIN_UNDEFINE_SNAPSHOTS_METADATA)
            removed = True
            if any(d.name() == name or d.UUIDString() == uid for d in conn.listAllDomains()):
                raise RuntimeError(_("The VM state changed. Operation canceled."))
            firewall.undefine()
            if network.isActive():
                network.destroy()
            network.undefine()
            for vol in volumes.values():
                vol.delete(0)
            pool.destroy()
            pool.delete(0)
            pool.undefine()
            install.remove_ssh(name, ssh)
            if active not in remaining and config.active_name() == active:
                if remaining:
                    config.set_active(remaining[0])
                else:
                    (config.BASE / "active").unlink(missing_ok=True)
            for file in files:
                if file.is_dir():
                    file.rmdir()
                else:
                    file.unlink(missing_ok=True)
    except (libvirt.libvirtError, OSError, RuntimeError, ValueError, ET.ParseError) as exc:
        if removed:
            raise RuntimeError(_("The VM was undefined. Cleanup is incomplete. Check libvirt and "
                                 "spair -m {machine} paths before reusing the name.").format(machine=name)) from exc
        if isinstance(exc, (libvirt.libvirtError, ET.ParseError)):
            raise RuntimeError(_("Could not verify or remove {machine} in libvirt. "
                                 "Run spair -m {machine} doctor.").format(machine=name)) from exc
        raise
