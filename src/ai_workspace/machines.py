"""Read and reconcile managed libvirt domains. The guest OS is configured separately."""
from pathlib import Path
import re
import tempfile
import time
from xml.etree import ElementTree as ET

from .i18n import _
from . import config, graphics
from .workspace import ACCESS_NS, pool_path, state_dir, virsh

GIB = 1024 ** 3
SHARES_NS = "urn:superpair:shares:1"
_samples = {}


def _disk_path(name):
    return f"{pool_path(name)}/system.qcow2"


def verify_domain(name, xml=None):
    """Never operate on a foreign VM just because its name matches a saved configuration."""
    config.valid_name(name)
    if xml is None:
        xml = virsh("dumpxml", "--inactive", name)
    root = xml if isinstance(xml, ET.Element) else ET.fromstring(xml)
    disk = root.find("./devices/disk[@device='disk']")
    source = disk.find("source") if disk is not None else None
    file = source.get("file") if source is not None else None
    pool = pool_path(name)
    media = root.findall("./devices/disk[@device='cdrom']")
    nic = root.find("./devices/interface[@type='network']")
    if (root.tag != "domain" or root.get("type") != "kvm" or root.findtext("name") != name
            or len(root.findall("./devices/disk")) != 1 + len(media) or len(media) > 1
            or disk is None or disk.get("type") != "file"
            or disk.find("target[@dev='vda']") is None
            or disk.find("driver[@type='qcow2']") is None
            or file != _disk_path(name)
            or len(root.findall("./devices/interface")) != 1 or nic is None
            or nic.find(f"source[@network='{name}']") is None
            or nic.find(f"filterref[@filter='{name}']") is None):
        raise RuntimeError(
            _("Unrecognized VM ({name}). Check the disk and network in libvirt.").format(name=name))
    for drive in media:
        source = drive.find("source")
        if (drive.find("readonly") is None
                or (source is not None and source.get("file") != f"{pool}/seed.iso")):
            raise RuntimeError(_("External CD drive detected. Check the volumes in libvirt."))
    return root


def _shares(root):
    shares = []
    targets = {}
    for entry in root.findall(f"./metadata/{{{SHARES_NS}}}shares/{{{SHARES_NS}}}mount"):
        tag = entry.get("tag")
        if not tag or tag in targets or entry.get("allow_nonempty", "no") not in ("yes", "no"):
            raise ValueError(_("Invalid shared folder metadata in libvirt."))
        targets[tag] = entry
    seen = set()
    for fs in root.findall("./devices/filesystem"):
        if fs.find("driver[@type='virtiofs']") is None:
            raise RuntimeError(_("Manage this external share in virt-manager."))
        source, target = fs.find("source"), fs.find("target")
        if source is None or not source.get("dir") or target is None or not target.get("dir"):
            raise RuntimeError(_("Manage this external VirtioFS share in virt-manager."))
        tag = target.get("dir")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", tag):
            raise ValueError(_("Unmanaged mount point."))
        entry = targets.pop(tag, None)
        path = config.share_target(entry.get("path") if entry is not None else "/mnt/" + tag)
        share = {"source": source.get("dir"), "target": path, "readonly": fs.find("readonly") is not None}
        if entry is not None and entry.get("allow_nonempty") == "yes":
            share["allow_nonempty"] = True
        alias = fs.find("alias")
        prefix = "ua-superpair-" if entry is not None else "ua-aibox-"
        if alias is None or alias.get("name") != prefix + tag or config.share_tag(share) != tag:
            raise RuntimeError(_("External share detected. Manage it in virt-manager."))
        if tag in seen:
            raise RuntimeError(_("Duplicate VirtioFS tags."))
        seen.add(tag)
        shares.append(share)
    if targets:
        raise ValueError(_("Invalid shared folder metadata in libvirt."))
    return shares


def dev_sudo(root):
    """Read the creation-time policy. The live guest check tests effective sudo."""
    access = root.findall(f"./metadata/{{{ACCESS_NS}}}access")
    if not access:
        return False
    if len(access) != 1 or access[0].get("dev_sudo") not in ("yes", "no"):
        raise ValueError(_("Invalid administrator access setting in libvirt."))
    return access[0].get("dev_sudo") == "yes"


def require_dev_sudo(cfg, provisioned):
    if cfg["security"]["dev_sudo"] is not provisioned:
        raise ValueError(_("Administrator access is set when the VM is created. "
                           "Restore security.dev_sudo to {value}.").format(value=str(provisioned).lower()))


def verify_start(name):
    """Check effective source paths again in case a directory changed after apply."""
    domain = verify_domain(name)
    require_dev_sudo(config.load(name), dev_sudo(domain))
    for share in _shares(domain):
        config.share_source(share["source"])
    return domain


def _config_shares(cfg):
    # Paths have already been validated for the operation (dry run or apply).
    return [dict(source=str(Path(folder["source"]).expanduser()), target=config.share_target(folder["target"]),
                 readonly=folder["readonly"], **({"allow_nonempty": True} if folder.get("allow_nonempty") else {}))
            for folder in cfg["shared_folders"]]


def _ensure(root, tag):
    child = root.find(tag)
    return child if child is not None else ET.SubElement(root, tag)


def _configure_shares(root, shares):
    devices = root.find("devices")
    if shares:
        backing = _ensure(root, "memoryBacking")
        for tag, attr, value in (("source", "type", "memfd"), ("access", "mode", "shared")):
            part = _ensure(backing, tag)
            if part.get(attr, value) != value:
                raise RuntimeError(_("VirtioFS requires shared memfd memory."))
            part.set(attr, value)
    for old in devices.findall("filesystem"):
        devices.remove(old)
    metadata = _ensure(root, "metadata")
    for old in metadata.findall(f"{{{SHARES_NS}}}shares"):
        metadata.remove(old)
    for share in shares:
        tag = config.share_tag(share)
        prefix = "ua-aibox-"
        if share["target"] != "/mnt/" + tag or share.get("allow_nonempty"):
            prefix = "ua-superpair-"
            mounts = _ensure(metadata, f"{{{SHARES_NS}}}shares")
            entry = ET.SubElement(mounts, f"{{{SHARES_NS}}}mount", tag=tag, path=share["target"])
            if share.get("allow_nonempty"):
                entry.set("allow_nonempty", "yes")
        fs = ET.SubElement(devices, "filesystem", type="mount", accessmode="passthrough")
        ET.SubElement(fs, "driver", type="virtiofs")
        ET.SubElement(fs, "source", dir=share["source"])
        ET.SubElement(fs, "target", dir=tag)
        if share["readonly"]:
            ET.SubElement(fs, "readonly")
        ET.SubElement(fs, "alias", name=prefix + tag)


def configure_xml(xml, cfg):
    """Patch only managed fields, keeping UUID, VirtIO/VirGL and unrelated devices."""
    config.validate(cfg)
    root = verify_domain(cfg["name"], xml)
    require_dev_sudo(cfg, dev_sudo(root))
    resources = cfg["resources"]
    cpu = root.find("vcpu")
    if cpu is None or root.find("memory") is None:
        raise RuntimeError(_("The CPU or memory definition is missing."))
    if int(cpu.get("current", cpu.text)) != resources["cpu"]:
        if root.find("cpu/topology") is not None or root.find("vcpus") is not None:
            raise RuntimeError(_("Custom CPU topology detected. Adjust the vCPUs in virt-manager."))
        cpu.text = str(resources["cpu"])
        cpu.attrib.pop("current", None)
    for tag in ("memory", "currentMemory"):
        size = root.find(tag)
        if size is not None:
            size.set("unit", "GiB")
            size.text = str(resources["memory"])
    spice = root.find("./devices/graphics[@type='spice']")
    if spice is None or spice.find("listen[@type='none']") is None:
        raise RuntimeError(_("A local SPICE console without a network port is required."))
    for tag, attr, option in [("clipboard", "copypaste", "clipboard"),
                              ("filetransfer", "enable", "file_transfer")]:
        _ensure(spice, tag).set(attr, "yes" if cfg["security"][option] else "no")
    shares = _config_shares(cfg)
    if shares != _shares(root):
        _configure_shares(root, shares)
    return ET.tostring(root, encoding="unicode")


def _memory_gib(element):
    factors = {"bytes": 1, "b": 1, "k": 1024, "KiB": 1024, "KB": 1000,
               "M": 1024**2, "MiB": 1024**2, "MB": 1000**2,
               "G": GIB, "GiB": GIB, "GB": 1000**3, "TiB": 1024**4}
    return int(element.text) * factors[element.get("unit", "KiB")] / GIB


def _usage(name, vcpus):
    stats = {}
    for line in virsh("domstats", "--cpu-total", "--balloon", name).splitlines():
        key, _separator, value = line.strip().partition("=")
        if value.isdecimal():
            stats[key] = int(value)
    memory = stats["balloon.rss"] / 1024**2 if "balloon.rss" in stats else None
    cpu = None
    if "cpu.time" in stats:
        now, total = time.monotonic_ns(), stats["cpu.time"]
        prev, used = _samples.get(name, (now, total))
        if now > prev and total >= used:
            cpu = min(100, 100 * (total - used) / (now - prev) / vcpus)
        _samples[name] = now, total
    return cpu, memory


def inspect(name=config.DEFAULT_NAME, *, sample_cpu=False):
    if config.valid_name(name) not in virsh("list", "--all", "--name").splitlines():
        return {"state": "missing"}
    status = virsh("domstate", name)
    xml = virsh("dumpxml", name)
    root = verify_domain(name, xml)
    cpu = root.find("vcpu")
    ram = root.find("currentMemory")
    count = int(cpu.get("current", cpu.text))
    block = {key.strip(): int(value) for key, value in
             (line.split(":", 1) for line in virsh("domblkinfo", name, "vda").splitlines()
              if ":" in line) if value.strip().isdecimal()}
    busy = rss = None
    if status == "running":
        busy, rss = _usage(name, count)
        # The panel polls continuously. A one-shot status command needs a baseline.
        if sample_cpu and busy is None and name in _samples:
            time.sleep(0.2)
            busy, rss = _usage(name, count)
    else:
        _samples.pop(name, None)
    spice = root.find("./devices/graphics[@type='spice']")
    nic = root.find("./devices/interface")
    ip = nic.find("filterref/parameter[@name='IP']")
    seed = root.find("./devices/disk[@device='cdrom']/source")
    cards = graphics.devices()
    return {
        "state": status, "cpu": count, "uuid": root.findtext("uuid"),
        "seed_path": seed.get("file") if seed is not None else None,
        "gpu": graphics.current(root, cards),
        "failed_gpus": [c["label"] for c in cards if graphics.failed(c)],
        "disk_path": root.find("./devices/disk[@device='disk']/source").get("file"),
        "memory": _memory_gib(ram if ram is not None else root.find("memory")),
        "disk": block["Capacity"] / GIB,
        "cpu_percent": busy, "memory_used": rss,
        "disk_used": block["Allocation"] / GIB if "Allocation" in block else None,
        "shared_folders": _shares(root),
        "dev_sudo": dev_sudo(root),
        "clipboard": spice is not None and spice.find("clipboard[@copypaste='no']") is None,
        "file_transfer": spice is not None and spice.find("filetransfer[@enable='no']") is None,
        "accel3d": graphics.accelerated(xml),
        "mac": nic.find("mac").get("address") if nic.find("mac") is not None else None,
        "ip": ip.get("value") if ip is not None else None,
    }


def diff(cfg, current=None):
    config.validate(cfg, check_sources=False)
    current = inspect(cfg["name"]) if current is None else current
    if current["state"] == "missing":
        return {}
    fields = {f"{group}.{key}": (current[key], wanted)
              for group in ("resources", "security", "network")
              for key, wanted in cfg[group].items() if key in current}
    fields["shared_folders"] = current["shared_folders"], _config_shares(cfg)
    gpu = current.get("gpu") or {}
    try:
        node = graphics.preferred_node(cfg)
    except ValueError:
        # The user must pick a replacement for a missing pinned GPU.
        fields["graphics.gpu"] = gpu.get("node"), graphics.mode(cfg)
    else:
        fields["graphics.acceleration"] = current.get("accel3d", False), node is not None
        if node:
            fields["graphics.gpu"] = gpu.get("node"), node
    return {k: (a, b) for k, (a, b) in fields.items() if a != b}


def require_off(name):
    if virsh("domstate", config.valid_name(name)) != "shut off":
        raise RuntimeError(_("Shut down the VM before this operation."))
    return verify_domain(name)


def _define(xml):
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "domain.xml"
        file.write_text(xml, encoding="utf8")
        virsh("define", file.as_posix(), "--validate")


def apply(cfg):
    config.validate(cfg)
    name = cfg["name"]
    domain = require_off(name)
    current = inspect(name)
    if current["state"] != "shut off":
        raise RuntimeError(_("The VM state changed. Operation canceled."))
    changes = diff(cfg, current)
    require_dev_sudo(cfg, current["dev_sudo"])
    if any(key.startswith("network.") for key in changes):
        raise ValueError(_("The network is fixed when the VM is created. Restore the original settings."))
    resize = changes.get("resources.disk")
    if resize:
        if resize[1] < resize[0]:
            raise ValueError(_("You cannot shrink the disk."))
        actual = domain.find("./devices/disk[@device='disk']/source").get("file")
        if virsh("vol-path", "system.qcow2", "--pool", name) != actual:
            raise RuntimeError(_("The system volume does not belong to this machine."))
    redefine = changes.keys() - {"resources.disk"}
    if redefine:
        updated = configure_xml(ET.tostring(domain), cfg)
        if {"graphics.gpu", "graphics.acceleration"} & redefine:
            updated = graphics.enable(updated, graphics.preferred_node(cfg))
        _define(updated)
    if resize:
        try:
            virsh("vol-resize", "system.qcow2", f"{resize[1]}GiB", "--pool", name)
        except RuntimeError:
            if redefine:
                _define(ET.tostring(domain, encoding="unicode"))
            raise
    return changes


def validate_snapshot_label(label):
    if type(label) is not str or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", label):
        raise ValueError(
            _("Invalid snapshot name. Use 1 to 64 letters, digits, periods, underscores or hyphens."))


def snapshot_list(name=config.DEFAULT_NAME):
    verify_domain(name)
    return virsh("snapshot-list", name, "--name", "--internal", "--inactive").splitlines()


def snapshot_note(name, label, text=None):
    """Local, non-destructive annotation. Never rewrite libvirt snapshot metadata."""
    validate_snapshot_label(label)
    file = state_dir(name) / "snapshot-notes" / label
    if text is not None:
        if label not in snapshot_list(name):
            raise ValueError(_("Offline snapshot not found."))
        if not text.strip() or not text.isprintable() or len(text) > 200:
            raise ValueError(_("Enter a single line of 1 to 200 characters for the note."))
        config.write_private(file, text.strip() + "\n")
    if not file.is_file() or file.is_symlink():
        return ""
    return file.read_text(encoding="utf-8").strip()[:200]


def snapshot_create(name, label):
    validate_snapshot_label(label)
    require_off(name)
    return virsh("snapshot-create-as", name, "--name", label, "--atomic")


def _offline_snapshot(name, label):
    validate_snapshot_label(label)
    current = require_off(name)
    if label not in snapshot_list(name):
        raise ValueError(_("Offline snapshot not found."))
    snapshot = ET.fromstring(virsh("snapshot-dumpxml", name, label))
    previous = snapshot.find("domain")
    if (previous is None or snapshot.findtext("state") != "shutoff"
            or not current.findtext("uuid")
            or previous.findtext("uuid") != current.findtext("uuid")):
        raise RuntimeError(_("Incompatible snapshot definition."))
    verify_domain(name, previous)
    return current, previous


def snapshot_restore(name, label, *, confirm=False):
    if confirm is not True:
        raise ValueError(_("You must explicitly confirm the restore."))
    current, previous = _offline_snapshot(name, label)
    if dev_sudo(previous) != dev_sudo(current):
        raise RuntimeError(_("The snapshot and the VM have different administrator access settings."))
    if _shares(previous) != _shares(current):
        raise RuntimeError(_("The snapshot and the VM have different shared folders."))
    return virsh("snapshot-revert", name, label)


def snapshot_delete(name, label, *, confirm=False):
    if confirm is not True:
        raise ValueError(_("Confirm deletion with --yes."))
    _offline_snapshot(name, label)
    # Only remove the selected internal snapshot. Libvirt keeps its children.
    result = virsh("snapshot-delete", name, "--snapshotname", label)
    try:
        (state_dir(name) / "snapshot-notes" / label).unlink(missing_ok=True)
    except OSError as error:
        raise RuntimeError(_("Snapshot deleted, but its local note could not be removed.")) from error
    return result
