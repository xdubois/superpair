"""GPU choice and personal storage paths. No actual GPU, daemon or personal data required."""
from pathlib import Path
from types import SimpleNamespace
import os
import tempfile
import unittest
from unittest.mock import patch, call
from xml.etree import ElementTree as ET

import config
from i18n import LANGUAGE
import graphics
import machines
import provision
import workspace as ws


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

    def test_legacy_yaml_and_validation(self):
        cfg = config.load()
        self.assertEqual(cfg["graphics"], {"gpu": "auto", "acceleration": True})
        import yaml
        legacy = dict(cfg)
        del legacy["graphics"]
        self.assertEqual(config.parse(yaml.safe_dump(legacy)), cfg)
        for mode in ("power-save", "auto", RTX["id"]):
            cfg["graphics"]["gpu"] = mode
            self.assertEqual(config.parse(config.dumps(cfg)), cfg)
        for mode in (True, None, "AUTO", "pci-0000:00:20.0", "pci-0000:01:00.8", "/dev/dri/renderD129",
                     "../../dev/sda", "nvidia"):
            cfg["graphics"]["gpu"] = mode
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                config.validate(cfg)
        cfg["graphics"] = {"gpu": "auto", "acceleration": False}
        with self.assertRaises(ValueError):
            config.validate(cfg)

    def test_card_priorities(self):
        self.assertEqual(graphics.candidates("auto"), [RTX, RADEON])
        self.assertEqual(graphics.candidates("power-save"), [RADEON, RTX])
        self.assertEqual(graphics.candidates(RTX["id"]), [RTX])
        with self.assertRaisesRegex(ValueError, "absent" if LANGUAGE == "fr" else "unavailable"):
            graphics.candidates(RTX["id"], cards=[RADEON])
        with self.assertRaisesRegex(RuntimeError, "obligatoire" if LANGUAGE == "fr" else "required"):
            graphics.candidates("auto", cards=[])

    def test_real_hardware_classification(self):
        self.assertEqual(graphics._kind("0x10de", RTX["label"], RTX["id"][4:], 0), "dedicated")
        self.assertEqual(graphics._kind("0x1002", RADEON["label"], RADEON["id"][4:], 2 << 30), "integrated")
        self.assertEqual(graphics._kind("0x8086", "Intel UHD", "0000:00:02.0", 0), "integrated")
        self.assertEqual(graphics._kind("0x1002", "AMD Radeon RX 7800 XT", "0000:09:00.0", 0), "dedicated")

    def test_retry_graphics_only_on_cold_failure(self):
        with patch.object(graphics, "ensure") as ensure, patch.object(graphics, "virsh",
                side_effect=[RuntimeError("EGL_NOT_INITIALIZED"), "shut off", "ok"]):
            graphics.start(ws.NAME, "auto")
            self.assertEqual(ensure.call_args_list, [call(ws.NAME, RTX["node"]), call(ws.NAME, RADEON["node"])])
        self.assertEqual(graphics.candidates("auto"), [RADEON, RTX])
        self.assertEqual(graphics.candidates(RTX["id"]), [RTX])
        graphics.retry()
        self.assertEqual(graphics.candidates("auto")[0], RTX)
        for error, status, mode in [("EGL_NOT_INITIALIZED", "running", "auto"),
                                    ("disk I/O failed", "shut off", "auto"),
                                    ("eglInitialize failed", "shut off", RTX["id"])]:
            with self.subTest(mode=mode), patch.object(graphics, "ensure") as ensure, \
                    patch.object(graphics, "virsh", side_effect=[RuntimeError(error), status]):
                with self.assertRaises(RuntimeError):
                    graphics.start(ws.NAME, mode)
                ensure.assert_called_once_with(ws.NAME, RTX["node"])

    def test_drift_and_stable_selection(self):
        cfg = config.load()
        live = dict(state="running", gpu=RADEON, accel3d=True, shared_folders=[])
        self.assertEqual(machines.diff(cfg, live), {"graphics.gpu": (RADEON["node"], RTX["node"])})
        cfg["graphics"]["gpu"] = RADEON["id"]
        self.assertFalse(machines.diff(cfg, live))
        changed = dict(RADEON, node="/dev/dri/renderD132")
        self.assertEqual(graphics.candidates(RADEON["id"], cards=[changed])[0]["node"], changed["node"])
        xml = graphics.enable(ws.domain_xml(cfg), RTX["node"])
        self.assertEqual(graphics.current(ET.fromstring(xml)), RTX)


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="home & user ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, HOME=tmp.name))
        self.enterContext(patch.object(config, "BASE", self.home / "config"))
        self.enterContext(patch.object(ws, "STATE", self.home / ".local/share/ai-workspace"))
        self.cfg = config.from_template(name="labo")

    def test_existing_and_new_storage(self):
        new = ws.locations("labo", {"state": "missing"})
        xml = ws.domain_xml(self.cfg)
        root = machines.verify_domain("labo", xml)
        self.assertEqual(new["disk"], str(self.home / "AI Workspace/labo/system.qcow2"))
        self.assertEqual(root.find("./devices/disk/source").get("file"), new["disk"])
        self.assertEqual(new["state"], str(ws.STATE / "profiles/labo"))
        old = ws.legacy_pool_path("labo")
        root.find("./devices/disk/source").set("file", old + "/system.qcow2")
        with self.assertRaises(RuntimeError):
            machines.verify_domain("labo", root)
        root.find("./devices/disk[@device='cdrom']/source").set("file", old + "/seed.iso")
        machines.verify_domain("labo", root)
        actual = ws.locations("labo", {"state": "running", "disk_path": old + "/system.qcow2"})
        self.assertEqual(actual["disk"], old + "/system.qcow2")
        self.assertEqual(actual["seed"], old + "/seed.iso")

    def test_reject_foreign_storage_and_sharing(self):
        pool = Path(ws.pool_path("labo"))
        pool.parent.mkdir(mode=0o700)
        pool.symlink_to(self.home)
        with self.assertRaises(RuntimeError):
            with patch.object(provision, "run"), patch.object(provision, "virsh", return_value=""):
                provision.preflight(self.cfg)
        with self.assertRaises(ValueError):
            config.share_source("~/AI Workspace")
        with self.assertRaises(ValueError):
            config.share_source("~/AI Workspace/labo")

    def test_prepare_owned_directories(self):
        with patch.object(provision.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=64055)), \
                patch.object(provision, "_allow_traversal") as traverse:
            pool = provision.prepare_storage("labo")
            self.assertEqual(traverse.call_args_list, [call(p, 64055, confirmed=False) for p in (self.home, pool.parent, pool)])
            self.assertEqual(pool.stat().st_mode & 0o777, 0o700)
            with self.assertRaises(FileExistsError):
                provision.prepare_storage("labo")

    def test_private_home_requires_explicit_traversal(self):
        with patch.object(provision.subprocess, "check_output", return_value="user::rwx\ngroup::---\nother::---\n"), \
                patch.object(provision.subprocess, "run") as run, patch("sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "allow-home-traversal"):
                provision._allow_traversal(self.home, 64055)
            run.assert_not_called()

    def test_acl_no_other_users_or_extended_mask(self):
        acl = "user::rwx\ngroup::---\nother::---\n"
        with patch.object(provision.subprocess, "check_output", return_value=acl), \
                patch.object(provision.subprocess, "run") as run:
            provision._allow_traversal(self.home, 64055, confirmed=True)
            run.assert_called_once_with(["setfacl", "-n", "-m", "u:64055:--x,m::--x",
                                         "--", str(self.home)], check=True)
        existing = acl + "user:1234:rwx\nmask::r--\n"
        with patch.object(provision.subprocess, "check_output", return_value=existing), \
                patch.object(provision.subprocess, "run") as run, self.assertRaises(RuntimeError):
            provision._allow_traversal(self.home, 64055, confirmed=True)
        run.assert_not_called()
