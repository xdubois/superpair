"""VirtIO video with optional VirGL acceleration and a local SPICE console."""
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


def mode(cfg):
    return cfg["graphics"]["gpu"] if cfg["graphics"]["acceleration"] else "software"


def settings(selection):
    if selection == "software":
        return {"gpu": "auto", "acceleration": False}
    return {"gpu": selection, "acceleration": True}


def candidates(mode, cards=None):
    if mode == "software":
        return []
    cards = devices() if cards is None else cards
    if mode not in MODES:
        found = [card for card in cards if card["id"] == mode]
        if not found:
            message = _("The selected GPU is unavailable ({mode}). Choose an available GPU or use auto.")
            raise ValueError(message.format(mode=mode))
        return found
    order = ("dedicated", "unknown", "integrated") if mode == "auto" else ("integrated", "unknown", "dedicated")
    # Prefer Mesa render nodes for VirGL on hybrid hosts. The proprietary
    # NVIDIA driver can expose a render node that QEMU cannot initialize.
    return sorted((card for card in cards if not failed(card)),
                  key=lambda c: (mode == "auto" and c.get("driver") == "nvidia",
                                 order.index(c["kind"]), -c["vram"], c["id"]))


def preferred_node(cfg):
    cards = candidates(mode(cfg))
    return cards[0]["node"] if cards else None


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


def _display(root):
    devices = root.findall("./devices/graphics")
    spice = root.find("./devices/graphics[@type='spice']")
    model = root.find("./devices/video/model[@type='virtio']")
    egl = root.find("./devices/graphics[@type='egl-headless']")
    if (model is None or spice is None or spice.find("listen[@type='none']") is None
            or len(spice.findall("listen")) != 1 or len(devices) != (2 if egl is not None else 1)):
        raise RuntimeError(_("VirtIO video requires a local SPICE console without a network port."))
    return spice, model, egl


def accelerated(xml):
    """Validate the active backend before admitting a running guest or skipping the 3D probe."""
    root = ET.fromstring(xml)
    spice, model, egl = _display(root)
    if spice.find("gl[@enable='yes']") is None:
        active = model.find("acceleration[@accel3d='yes']") is not None
        if active and render_node(root):
            return True
        if not active and egl is None:
            return False
    raise RuntimeError(_("Inconsistent graphics settings. Shut down the VM and apply its settings."))


def enable(xml, node):
    """Configure one backend. A null render node means plain VirtIO video."""
    if node is not None and not re.fullmatch(r"/dev/dri/renderD[0-9]+", node):
        raise ValueError(_("Unexpected DRM device."))
    root = ET.fromstring(xml)
    spice, model, egl = _display(root)
    # Rendering and local display remain separate even on a multi-GPU host.
    for gl in spice.findall("gl"):
        spice.remove(gl)
    accel = model.find("acceleration")
    if node is None:
        if egl is not None:
            root.find("devices").remove(egl)
        if accel is not None:
            accel.attrib.pop("accel3d", None)
            if not accel.attrib:
                model.remove(accel)
    else:
        if egl is None:
            egl = ET.SubElement(root.find("devices"), "graphics", type="egl-headless")
        gl = egl.find("gl")
        if gl is None:
            gl = ET.SubElement(egl, "gl")
        gl.set("rendernode", node)
        if accel is None:
            accel = ET.SubElement(model, "acceleration")
        accel.set("accel3d", "yes")
    return ET.tostring(root, encoding="unicode")


def ensure(name, node):
    xml = virsh("dumpxml", "--inactive", name)
    try:
        if accelerated(xml) == (node is not None) and render_node(ET.fromstring(xml)) == node:
            return
    except RuntimeError:
        # A cold start can repair stale GL settings. enable() checks console safety again.
        pass
    if virsh("domstate", name) != "shut off":
        raise RuntimeError(_("Shut down the VM to change graphics settings."))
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
                break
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
    if mode != "software":
        print(_("No compatible GPU available. Using software rendering."), file=sys.stderr)
    activity.stage(_("Software rendering"))
    ensure(name, None)
    virsh("start", name)
