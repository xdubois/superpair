"""GPU choice and personal storage paths. No actual GPU, daemon or personal data required."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch, call
from xml.etree import ElementTree as ET

from ai_workspace import config, graphics, machines, provision
from ai_workspace.i18n import LANGUAGE
from ai_workspace import workspace as ws


RADEON = dict(id="pci-0000:10:00.0", node="/dev/dri/renderD128", driver="amdgpu",
              kind="integrated", vram=2 << 30, label="AMD Radeon Graphics")
RTX = dict(id="pci-0000:01:00.0", node="/dev/dri/renderD129", driver="nvidia",
           kind="dedicated", vram=0, label="NVIDIA GeForce RTX 5070 Ti")


class Graphics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, HOME=tmp.name, XDG_CACHE_HOME=tmp.name))
        self.enterContext(patch.object(config, "BASE", self.home / "config"))
        self.enterContext(patch.object(graphics, "devices", return_value=[RADEON, RTX]))
        self.enterContext(patch.object(graphics, "_failure", side_effect=lambda c: self.home / c["id"]))

    def test_graphics_defaults_and_validation(self):
        cfg = config.load()
        self.assertEqual(cfg["graphics"], {"gpu": "auto", "acceleration": True})
        import yaml
        legacy = dict(cfg)
        del legacy["graphics"]
        with self.assertRaises(ValueError):
            config.parse(yaml.safe_dump(legacy))
        for mode in ("power-save", "auto", RTX["id"]):
            cfg["graphics"]["gpu"] = mode
            self.assertEqual(config.parse(config.dumps(cfg)), cfg)
        for mode in (True, None, "AUTO", "pci-0000:00:20.0", "pci-0000:01:00.8", "/dev/dri/renderD129",
                     "../../dev/sda", "nvidia"):
            cfg["graphics"]["gpu"] = mode
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                config.validate(cfg)
        cfg["graphics"] = {"gpu": "auto", "acceleration": False}
        self.assertEqual(config.parse(config.dumps(cfg)), cfg)
        self.assertEqual(graphics.mode(cfg), "software")
        for card, flag in ((RTX["id"], False), ("power-save", False), ("auto", 0), ("auto", "off")):
            cfg["graphics"] = {"gpu": card, "acceleration": flag}
            with self.assertRaises(ValueError):
                config.validate(cfg)

    def test_card_priorities(self):
        self.assertEqual(graphics.candidates("auto"), [RADEON, RTX])
        self.assertEqual(graphics.candidates("auto", cards=[RTX]), [RTX])
        mesa = dict(RTX, driver="nouveau")
        self.assertEqual(graphics.candidates("auto", cards=[RADEON, mesa]), [mesa, RADEON])
        self.assertEqual(graphics.candidates("power-save"), [RADEON, RTX])
        self.assertEqual(graphics.candidates(RTX["id"]), [RTX])
        with self.assertRaisesRegex(ValueError, "absent" if LANGUAGE == "fr" else "unavailable"):
            graphics.candidates(RTX["id"], cards=[RADEON])
        self.assertEqual(graphics.candidates("auto", cards=[]), [])
        self.assertEqual(graphics.candidates("software"), [])

    def test_software_boot_without_host_graphics(self):
        for mode, devices in (("software", [RTX]), ("auto", []), ("power-save", [])):
            with self.subTest(mode=mode), patch.object(graphics, "devices", return_value=devices), \
                    patch.object(graphics, "ensure") as ensure, patch.object(graphics, "virsh") as start:
                graphics.start(ws.NAME, mode)
                ensure.assert_called_once_with(ws.NAME, None)
                start.assert_called_once_with("start", ws.NAME)

    def test_all_renderers_fail_then_retry_can_restore_hardware(self):
        cfg = config.load()
        with patch.object(graphics, "ensure") as ensure, patch.object(graphics, "virsh", side_effect=[
                RuntimeError("eglInitialize"), "shut off", RuntimeError("virgl"), "shut off", "ok"]):
            graphics.start(ws.NAME, "auto")
        self.assertEqual(ensure.call_args_list, [call(ws.NAME, RADEON["node"]), call(ws.NAME, RTX["node"]),
                                                call(ws.NAME, None)])
        live = dict(state="running", gpu=None, accel3d=False, shared_folders=[])
        self.assertFalse(machines.diff(cfg, live))
        self.assertEqual(graphics.candidates(RTX["id"]), [RTX])
        graphics.retry()
        self.assertEqual(machines.diff(cfg, live)["graphics.acceleration"], (False, True))
        self.assertEqual(graphics.preferred_node(cfg), RADEON["node"])

    def test_round_trip_between_virgl_and_software_preserves_private_spice(self):
        xml = graphics.enable(ws.domain_xml(config.load()), RADEON["node"])
        soft = graphics.enable(xml, None)
        root = ET.fromstring(soft)
        self.assertFalse(graphics.accelerated(soft))
        self.assertIsNone(root.find("./devices/graphics[@type='egl-headless']"))
        self.assertIsNone(root.find("./devices/video/model/acceleration"))
        self.assertIsNotNone(root.find("./devices/graphics[@type='spice']/listen[@type='none']"))
        self.assertEqual(graphics.enable(soft, None), soft)
        self.assertTrue(graphics.accelerated(graphics.enable(soft, RTX["node"])))
        with patch.object(graphics, "virsh", return_value=soft) as run:
            graphics.ensure(ws.NAME, None)
            run.assert_called_once_with("dumpxml", "--inactive", ws.NAME)
        ET.SubElement(root.find("./devices/graphics"), "gl", enable="yes")
        with self.assertRaises(RuntimeError):
            graphics.accelerated(ET.tostring(root))
        ET.SubElement(root.find("devices"), "graphics", type="vnc")
        with self.assertRaises(RuntimeError):
            graphics.enable(ET.tostring(root), None)

    def test_real_hardware_classification(self):
        self.assertEqual(graphics._kind("0x10de", RTX["label"], RTX["id"][4:], 0), "dedicated")
        self.assertEqual(graphics._kind("0x1002", RADEON["label"], RADEON["id"][4:], 2 << 30), "integrated")
        self.assertEqual(graphics._kind("0x8086", "Intel UHD", "0000:00:02.0", 0), "integrated")
        self.assertEqual(graphics._kind("0x1002", "AMD Radeon RX 7800 XT", "0000:09:00.0", 0), "dedicated")

    def test_retry_graphics_only_on_cold_failure(self):
        with patch.object(graphics, "ensure") as ensure, patch.object(graphics, "virsh",
                side_effect=[RuntimeError("EGL_NOT_INITIALIZED"), "shut off", "ok"]):
            graphics.start(ws.NAME, "auto")
            self.assertEqual(ensure.call_args_list, [call(ws.NAME, RADEON["node"]), call(ws.NAME, RTX["node"])])
        self.assertEqual(graphics.candidates("auto"), [RTX])
        self.assertEqual(graphics.candidates(RTX["id"]), [RTX])
        graphics.retry()
        self.assertEqual(graphics.candidates("auto")[0], RADEON)
        for error, status, mode in [("EGL_NOT_INITIALIZED", "running", "auto"),
                                    ("disk I/O failed", "shut off", "auto"),
                                    ("eglInitialize failed", "shut off", RTX["id"])]:
            with self.subTest(mode=mode), patch.object(graphics, "ensure") as ensure, \
                    patch.object(graphics, "virsh", side_effect=[RuntimeError(error), status]):
                with self.assertRaises(RuntimeError):
                    graphics.start(ws.NAME, mode)
                ensure.assert_called_once_with(ws.NAME, (RADEON if mode == "auto" else RTX)["node"])

    def test_drift_and_stable_selection(self):
        cfg = config.load()
        live = dict(state="running", gpu=RADEON, accel3d=True, shared_folders=[])
        self.assertFalse(machines.diff(cfg, live))
        cfg["graphics"]["gpu"] = RTX["id"]
        self.assertEqual(machines.diff(cfg, live), {"graphics.gpu": (RADEON["node"], RTX["node"])})
        cfg["graphics"]["gpu"] = RADEON["id"]
        self.assertFalse(machines.diff(cfg, live))
        changed = dict(RADEON, node="/dev/dri/renderD132")
        self.assertEqual(graphics.candidates(RADEON["id"], cards=[changed])[0]["node"], changed["node"])
        xml = graphics.enable(ws.domain_xml(cfg), RTX["node"])
        self.assertEqual(graphics.current(ET.fromstring(xml)), RTX)

    def test_rendering_is_independent_of_local_spice(self):
        xml = graphics.enable(ws.domain_xml(config.load()), RADEON["node"])
        self.assertTrue(graphics.accelerated(xml))
        root = ET.fromstring(xml)
        spice = root.find("./devices/graphics[@type='spice']")
        self.assertEqual(spice.find("listen").get("type"), "none")
        self.assertIsNone(spice.find("gl"))
        self.assertEqual(graphics.render_node(root), RADEON["node"])
        self.assertIsNotNone(root.find("./devices/video/model/acceleration[@accel3d='yes']"))
        ET.SubElement(spice, "gl", enable="yes", rendernode=RTX["node"])
        with self.assertRaises(RuntimeError):
            graphics.accelerated(ET.tostring(root))
        fixed = graphics.enable(ET.tostring(root), RTX["node"])
        self.assertTrue(graphics.accelerated(fixed))
        self.assertEqual(graphics.enable(fixed, RTX["node"]), fixed)
        self.assertEqual(len(ET.fromstring(fixed).findall("./devices/graphics")), 2)
        self.assertEqual(graphics.render_node(ET.fromstring(fixed)), RTX["node"])

    def test_no_renderer_without_a_private_console(self):
        root = ET.fromstring(ws.domain_xml(config.load()))
        root.find("./devices/graphics/listen").set("type", "address")
        with self.assertRaises(RuntimeError):
            graphics.enable(ET.tostring(root), RADEON["node"])


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="home & user ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, HOME=tmp.name))
        self.enterContext(patch.object(config, "BASE", self.home / "config"))
        self.enterContext(patch.object(ws, "STATE", self.home / ".local/share/ai-workspace"))
        self.cfg = config.from_template(name="labo")

    def test_system_storage_and_private_credentials(self):
        for name in (config.DEFAULT_NAME, "labo"):
            paths = ws.locations(name)
            pool = f"/var/lib/libvirt/images/{name}"
            self.assertEqual(paths["disk"], pool + "/system.qcow2")
            self.assertEqual(paths["seed"], pool + "/seed.iso")
            self.assertEqual(paths["state"], str(ws.STATE / "machines" / name))
            root = machines.verify_domain(name, ws.domain_xml(config.from_template(name=name)))
            self.assertEqual(root.find("./devices/disk/source").get("file"), paths["disk"])
            for source in root.findall("./devices/disk/source"):
                source.set("file", str(self.home / Path(source.get("file")).name))
            with self.assertRaises(RuntimeError):
                machines.verify_domain(name, root)

    def test_libvirt_upload_checks_destination(self):
        disk = self.home / "system.qcow2"
        disk.touch()
        expected = ws.locations("labo")["disk"]
        with patch.object(provision, "virsh", side_effect=["", expected, ""]) as run:
            provision.upload(disk, "qcow2", self.cfg)
            self.assertEqual(run.call_args_list, [
                call("vol-create-as", "labo", "system.qcow2", "40GiB", "--allocation", "0", "--format", "qcow2"),
                call("vol-path", "system.qcow2", "--pool", "labo"),
                call("vol-upload", "--pool", "labo", "system.qcow2", str(disk))])
        with patch.object(provision, "virsh", side_effect=["", "/tmp/elsewhere"]) as run:
            with self.assertRaises(RuntimeError):
                provision.upload(disk, "qcow2", self.cfg)
            self.assertFalse(any(c.args[0] == "vol-upload" for c in run.call_args_list))

    def test_missing_kvm_stops_creation_before_libvirt(self):
        with patch.object(Path, "is_char_device", return_value=False), patch.object(provision, "virsh") as api:
            with self.assertRaises(RuntimeError):
                provision.preflight(self.cfg)
            api.assert_not_called()

    @patch.object(Path, "is_char_device", return_value=True)
    def test_existing_private_directory_blocks_creation(self, _kvm):
        ws.state_dir("labo").mkdir(parents=True)
        with patch.object(provision, "virsh", return_value=""), patch.object(provision, "run"):
            with self.assertRaises(RuntimeError):
                provision.preflight(self.cfg)

    @patch.object(Path, "is_char_device", return_value=True)
    def test_fresh_machine_uses_libvirt_for_both_volumes(self, _kvm):
        config.save(self.cfg)
        base = self.home / "base.img"
        base.write_bytes(b"test-image")

        def virsh(command, *args):
            if command == "vol-path":
                return f"/var/lib/libvirt/images/labo/{args[0]}"
            if command == "vol-upload":
                self.assertEqual(Path(args[-1]).read_bytes(),
                                 b"test-image" if args[2] == "system.qcow2" else b"seed")
            return ""

        def seed(directory, _cfg):
            (directory / "seed.iso").write_bytes(b"seed")

        with patch.object(provision, "virsh", side_effect=virsh) as api, \
                patch.object(provision, "run") as run, patch.object(provision, "start") as start, \
                patch.object(provision, "seed", side_effect=seed), \
                patch.object(graphics, "candidates", return_value=[RADEON]), \
                patch.object(provision.subprocess, "check_output", side_effect=[b"[]", str(base)]):
            provision.create(self.cfg)
        api.assert_has_calls([call("pool-define-as", "labo", "dir", "--target", "/var/lib/libvirt/images/labo"),
                              call("pool-build", "labo"), call("pool-start", "labo"), call("pool-autostart", "labo")])
        self.assertEqual([c.args[3] for c in api.call_args_list if c.args[0] == "vol-upload"],
                         ["system.qcow2", "seed.iso"])
        self.assertFalse(any(c.args[0] == "setfacl" for c in run.call_args_list))
        self.assertEqual(ws.state_dir("labo").stat().st_mode & 0o777, 0o700)
        start.assert_called_once_with("labo")
