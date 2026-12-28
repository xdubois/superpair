"""Virtio GPU with a host DRM render node. No PCI passthrough or software fallback."""
from functools import lru_cache
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET

from .i18n import _
from . import activity, config
from .workspace import cache_dir, virsh

DRM = Path("/sys/class/drm")
DEV = Path("/dev/dri")
MODES = {"auto": _("Automatic"), "power-save": _("Power saving")}


def _read(file):
    try:
        return file.read_text().strip()
    except OSError:
        return ""


@lru_cache(maxsize=32)
def _model(address, vendor, device):
    try:
        fields = shlex.split(subprocess.check_output(
            ["lspci", "-D", "-mm", "-s", address], text=True, timeout=3, stderr=subprocess.DEVNULL))
    except (OSError, ValueError, subprocess.SubprocessError):
        fields = []
    product = fields[3] if len(fields) >= 4 else device
    # Use the marketing name from pci.ids when supplied.
    aliases = re.findall(r"\[([^\]]+)\]", product)
    brand = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel"}.get(vendor, vendor)
    return f"{brand} {aliases[-1] if aliases else product}"


def _kind(vendor, model, address, vram):
    # boot_vga indicates the primary output, not the performance of the card.
    if vendor == "0x10de":
        return "dedicated"
    if vendor == "0x8086":
        return "integrated" if address.endswith(":00:02.0") else "dedicated"
    if vendor == "0x1002":
        if re.search(r"(APU|Radeon (?:Graphics|Vega|\d{3,4}M\b)|Raphael|Granite Ridge)", model, re.I):
            return "integrated"
        if "RX " in model or "PRO " in model or vram >= 4 * 1024**3:
            return "dedicated"
    return "unknown"


def devices():
    cards = []
    for node in sorted(DEV.glob("renderD*")):
        if not re.fullmatch(r"renderD[0-9]+", node.name) or not node.is_char_device():
            continue
        dev = (DRM / node.name / "device").resolve()
        address = dev.name
        if not re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]", address):
            continue
        vendor, device = _read(dev / "vendor"), _read(dev / "device")
        model = _model(address, vendor, device)
        memory = _read(dev / "mem_info_vram_total")
        vram = int(memory) if memory.isdecimal() else 0
        cards.append(dict(id="pci-" + address, label=model, node=str(node),
                          kind=_kind(vendor, model, address, vram),
                          driver=(dev / "driver").resolve().name, vram=vram))
    return cards


def _failure(card):
    # Re-evaluate failed backends after reboot or when the user explicitly retries.
    boot = _read(Path("/proc/sys/kernel/random/boot_id"))
    if not re.fullmatch("[0-9a-f-]{36}", boot):
        return None
    return cache_dir() / "gpu" / (card["id"] + "." + boot)


def failed(card):
    path = _failure(card)
    return path is not None and _read(path) == card["driver"]


def retry():
    for card in devices():
        path = _failure(card)
        if path:
            path.unlink(missing_ok=True)


def candidates(mode, cards=None):
    cards = devices() if cards is None else cards
    if mode not in MODES:
        found = [card for card in cards if card["id"] == mode]
        if not found:
            message = _("The selected GPU is unavailable ({mode}). Choose an available GPU or use auto.")
            raise ValueError(message.format(mode=mode))
        return found
    if not cards:
        raise RuntimeError(_("No PCI DRM GPU detected in /dev/dri. 3D acceleration is required."))
    order = ("dedicated", "unknown", "integrated") if mode == "auto" else ("integrated", "unknown", "dedicated")
    return sorted(cards, key=lambda c: (failed(c), order.index(c["kind"]), -c["vram"], c["id"]))


def render_node(root):
    gl = root.find("./devices/graphics[@type='egl-headless']/gl")
    return gl.get("rendernode") if gl is not None else None


def current(root, cards=None):
    node = render_node(root)
    if not node:
        return None
    resolved = str(Path(node).resolve())
    for card in devices() if cards is None else cards:
        if card["node"] == resolved:
            return card
    return dict(id=None, label=node, node=node)


def enabled(xml):
    root = ET.fromstring(xml)
    return (root.find("./devices/video/model[@type='virtio']/acceleration[@accel3d='yes']") is not None
            and root.find("./devices/graphics[@type='spice']/listen[@type='none']") is not None
            and root.find("./devices/graphics[@type='spice']/gl[@enable='yes']") is None
            and bool(render_node(root)))


def enable(xml, node):
    if not re.fullmatch(r"/dev/dri/renderD[0-9]+", node):
        raise ValueError(_("Unexpected DRM device."))
    root = ET.fromstring(xml)
    spice = root.find("./devices/graphics[@type='spice']")
    model = root.find("./devices/video/model[@type='virtio']")
    if model is None or spice is None or spice.find("listen[@type='none']") is None:
        raise RuntimeError(_("3D acceleration requires VirtIO with a local SPICE display and no public port."))
    # Render with VirGL in QEMU. Send pixels over local SPICE so the viewer
    # does not have to import a GPU buffer from a potentially different driver.
    for gl in spice.findall("gl"):
        spice.remove(gl)
    egl = root.find("./devices/graphics[@type='egl-headless']")
    if egl is None:
        egl = ET.SubElement(root.find("devices"), "graphics", type="egl-headless")
    gl = egl.find("gl")
    if gl is None:
        gl = ET.SubElement(egl, "gl")
    gl.set("rendernode", node)
    accel = model.find("acceleration")
    if accel is None:
        accel = ET.SubElement(model, "acceleration")
    accel.set("accel3d", "yes")
    return ET.tostring(root, encoding="unicode")


def ensure(name, node):
    xml = virsh("dumpxml", "--inactive", name)
    if enabled(xml) and render_node(ET.fromstring(xml)) == node:
        return
    if virsh("domstate", name) != "shut off":
        raise RuntimeError(_("Shut down the VM to enable 3D acceleration."))
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "domain.xml"
        file.write_text(enable(xml, node))
        subprocess.run(["virt-xml-validate", file, "domain"], check=True)
        virsh("define", str(file), "--validate")


def start(name, mode):
    cards = candidates(mode)
    for index, card in enumerate(cards):
        activity.stage("GPU · " + card["label"])
        ensure(name, card["node"])
        try:
            virsh("start", name)
        except RuntimeError as exc:
            activity.stage(str(exc))
            # Never retry a disk/network error, nor a VM that actually started.
            if not re.search(r"eglInitialize|EGL_NOT_INITIALIZED|render node init|virgl|OpenGL|/dev/dri/renderD",
                             str(exc), re.I) or virsh("domstate", name) != "shut off":
                raise
            if mode not in MODES:
                message = _("3D initialization failed on the selected GPU ({gpu}). {error}")
                raise RuntimeError(message.format(gpu=card["label"], error=exc)) from exc
            path = _failure(card)
            if path:
                try:
                    config.write_private(path, card["driver"] + "\n")
                except OSError:
                    pass
            if index + 1 == len(cards):
                raise RuntimeError(_("No GPU is compatible with libvirt. {error}").format(error=exc)) from exc
            message = _("3D initialization failed on {gpu}. Trying {next_gpu}.")
            print(message.format(gpu=card["label"], next_gpu=cards[index + 1]["label"]), file=sys.stderr)
        else:
            path = _failure(card)
            if path:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            return
