"""Mandatory virtio-gpu/VirGL, using only a local DRM render node."""
from pathlib import Path
import re
import subprocess
import tempfile
from xml.etree import ElementTree as ET

from workspace import virsh


def render_node():
    choices = []
    for node in Path("/dev/dri").glob("renderD*"):
        if not re.fullmatch(r"renderD[0-9]+", node.name) or not node.is_char_device():
            continue
        driver = (Path("/sys/class/drm") / node.name / "device/driver").resolve().name
        # Prefer Mesa's native render nodes on hybrid PCs. Never pass through a PCI device.
        score = {"amdgpu": 0, "i915": 0, "xe": 0, "nouveau": 1}.get(driver, 2)
        choices.append((score, str(node)))
    if not choices:
        raise RuntimeError("Aucun périphérique /dev/dri/renderD*. La 3D est obligatoire.")
    return min(choices)[1]


def enabled(xml):
    root = ET.fromstring(xml)
    return (root.find("./devices/video/model[@type='virtio']/acceleration[@accel3d='yes']") is not None
            and root.find("./devices/graphics[@type='spice']/gl[@enable='yes']") is not None)


def enable(xml, node):
    if not re.fullmatch(r"/dev/dri/renderD[0-9]+", node):
        raise ValueError("Périphérique DRM inattendu.")
    root = ET.fromstring(xml)
    spice = root.find("./devices/graphics[@type='spice']")
    model = root.find("./devices/video/model[@type='virtio']")
    if model is None or spice is None or spice.find("listen[@type='none']") is None:
        raise RuntimeError("L’accélération 3D exige VirtIO avec SPICE local sans port public.")
    gl = spice.find("gl")
    if gl is None:
        gl = ET.SubElement(spice, "gl")
    gl.set("enable", "yes")
    gl.set("rendernode", node)
    accel = model.find("acceleration")
    if accel is None:
        accel = ET.SubElement(model, "acceleration")
    accel.set("accel3d", "yes")
    return ET.tostring(root, encoding="unicode")


def ensure(name):
    xml = virsh("dumpxml", "--inactive", name)
    node = render_node()
    if enabled(xml) and ET.fromstring(xml).find("./devices/graphics/gl").get("rendernode") == node:
        return
    if virsh("domstate", name) != "shut off":
        raise RuntimeError("Éteindre la VM pour activer la 3D.")
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "domain.xml"
        file.write_text(enable(xml, node))
        subprocess.run(["virt-xml-validate", file, "domain"], check=True)
        virsh("define", str(file), "--validate")
