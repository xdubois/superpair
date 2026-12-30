"""Exercise reconciliation with a deterministic libvirt stub, never the host daemon."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from ai_workspace import config, graphics, machines, workspace


class ManagedDomain(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.enterContext(patch.object(config, "BASE", self.home / "settings"))
        self.enterContext(patch.object(workspace, "STATE", self.home / "state"))
        self.enterContext(patch.dict("os.environ", HOME=directory.name))
        self.enterContext(patch.object(machines, "_samples", {}))
        self.enterContext(patch.object(machines, "virsh", side_effect=self.virsh))
        card = dict(id="pci-0000:10:00.0", node="/dev/dri/renderD128", kind="integrated", vram=0)
        self.enterContext(patch.object(graphics, "devices", return_value=[card]))
        self.enterContext(patch.object(graphics, "failed", return_value=False))
        self.cfg = config.load()
        self.cfg["resources"].update(cpu=8, memory=20, disk=20)
        self.name = self.cfg["name"]
        self.xml = graphics.enable(workspace.domain_xml(self.cfg), "/dev/dri/renderD128")
        self.xml = self.xml.replace("</name>", "</name><uuid>eac8bd29-5ffd-4abb-890e-877feac43baf</uuid>")
        self.state = "shut off"
        self.calls = []

    def virsh(self, command, *args):
        self.calls.append((command, *args))
        if command == "define":
            self.xml = Path(args[0]).read_text()
            return ""
        values = {
            "list": self.name, "domstate": self.state, "dumpxml": self.xml,
            "domblkinfo": "Capacity: 21474836480\nAllocation: 8589934592",
            "domstats": "Domain: 'ai-workspace'\n  cpu.time=12000000000\n  balloon.rss=4194304\n",
            "vol-path": machines._disk_path(self.name), "vol-resize": "",
            "snapshot-list": "base-ready\ntest", "snapshot-create-as": "", "snapshot-revert": "", "snapshot-delete": "",
            "snapshot-dumpxml": f"<domainsnapshot><state>shutoff</state>{self.xml}</domainsnapshot>"}
        return values[command]

    def test_guest_is_missing_or_unavailable(self):
        with patch.object(machines, "virsh", return_value="other"):
            self.assertEqual(machines.inspect(self.name)["state"], "missing")
            self.assertEqual(machines.diff(self.cfg), {})
        with patch.object(machines, "virsh", side_effect=RuntimeError("offline")):
            with self.assertRaisesRegex(RuntimeError, "offline"):
                machines.inspect(self.name)

    def test_one_shot_cpu_only_waits_for_a_running_guest(self):
        with patch.object(machines.time, "sleep") as sleep:
            machines.inspect(self.name, sample_cpu=True)
            sleep.assert_not_called()
            self.state = "running"
            with patch.object(machines.time, "monotonic_ns", side_effect=[1, 200_000_001]):
                self.assertEqual(machines.inspect(self.name, sample_cpu=True)["cpu_percent"], 0)
            sleep.assert_called_once()
            self.assertEqual(sum(cmd == "domstats" for cmd, *_ in self.calls), 2)

    def test_live_usage(self):
        self.state = "running"
        machines._samples[self.name] = (2_000_000_000, 8_000_000_000)
        with patch.object(machines.time, "monotonic_ns", return_value=3_000_000_000):
            stat = machines.inspect(self.name)
        self.assertEqual(stat["cpu_percent"], 50)
        self.assertEqual(stat["memory_used"], 4)
        self.assertEqual(stat["disk_used"], 8)
        self.assertEqual(stat["disk"], 20)
        self.assertTrue(stat["accel3d"])
        self.assertEqual(machines.diff(self.cfg, stat), {})

    def test_graphics_changes_only_apply_offline(self):
        self.cfg["graphics"] = graphics.settings("software")
        self.state = "running"
        with self.assertRaises(RuntimeError):
            machines.apply(self.cfg)
        self.state = "shut off"
        self.assertEqual(machines.apply(self.cfg), {"graphics.acceleration": (True, False)})
        self.assertFalse(machines.inspect(self.name)["accel3d"])
        self.assertFalse(machines.diff(self.cfg))
        self.cfg["graphics"] = graphics.settings("auto")
        self.assertEqual(machines.apply(self.cfg)["graphics.acceleration"], (False, True))
        self.assertTrue(machines.inspect(self.name)["accel3d"])
        self.assertFalse(machines.diff(self.cfg))

    def test_foreign_vm_rejected(self):
        for key in ("/system.qcow2", "/seed.iso", "vda", "network=\"ai-workspace\"",
                    "filter=\"ai-workspace\""):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                other = key.split("=")[0] + '="external"' if "=" in key else "not-managed"
                machines.verify_domain(self.name, self.xml.replace(key, other))
        with self.assertRaises(RuntimeError):
            machines.verify_domain(self.name, self.xml.replace(
                "</devices>", "<disk type='block' device='lun'/></devices>"))

    def test_hardware_update_preserves_existing_devices(self):
        self.cfg["resources"].update(cpu=4, memory=12, disk=35)
        self.cfg["security"]["clipboard"] = False
        self.cfg["security"]["file_transfer"] = False
        changes = machines.apply(self.cfg)
        self.assertEqual(changes["resources.disk"], (20, 35))
        self.assertIn(("vol-resize", "system.qcow2", "35GiB", "--pool", self.name), self.calls)
        self.assertTrue(graphics.accelerated(self.xml))
        result = ET.fromstring(self.xml)
        self.assertEqual(result.findtext("vcpu"), "4")
        self.assertEqual(result.findtext("memory"), "12")
        self.assertIsNotNone(result.find("./devices/graphics/clipboard[@copypaste='no']"))
        self.assertIsNotNone(result.find("./devices/graphics/filetransfer[@enable='no']"))

    def test_access_is_fixed_for_the_lifetime_of_the_vm(self):
        for grant in (False, True):
            with self.subTest(grant=grant):
                self.cfg["security"]["dev_sudo"] = grant
                self.xml = graphics.enable(workspace.domain_xml(self.cfg), "/dev/dri/renderD128")
                self.assertIs(machines.inspect(self.name)["dev_sudo"], grant)
                self.cfg["security"]["dev_sudo"] = not grant
                config.save(self.cfg)
                self.assertEqual(machines.diff(self.cfg)["security.dev_sudo"], (grant, not grant))
                with self.assertRaises(ValueError):
                    machines.apply(self.cfg)
                with self.assertRaises(ValueError):
                    machines.verify_start(self.name)
                with self.assertRaises(ValueError):
                    machines.configure_xml(self.xml, self.cfg)
                self.assertFalse(any(c[0] in ("vol-resize", "define") for c in self.calls))

    def test_snapshot_cannot_change_dev_access(self):
        original = self.virsh("snapshot-dumpxml").replace('dev_sudo="no"', 'dev_sudo="yes"')
        def dump(command, *args):
            return original if command == "snapshot-dumpxml" else self.virsh(command, *args)
        with patch.object(machines, "virsh", side_effect=dump), self.assertRaises(RuntimeError):
            machines.snapshot_restore(self.name, "test", confirm=True)
        self.assertNotIn("snapshot-revert", {c[0] for c in self.calls})

    def test_no_changes_while_running(self):
        self.state = "running"
        for action in (lambda: machines.apply(self.cfg),
                       lambda: machines.snapshot_create(self.name, "unsafe"),
                       lambda: machines.snapshot_delete(self.name, "test", confirm=True),
                       lambda: machines.snapshot_restore(self.name, "unsafe", confirm=True)):
            with self.assertRaises(RuntimeError):
                action()
        self.assertEqual({c[0] for c in self.calls}, {"domstate"})

    def test_forbidden_changes(self):
        current = machines.inspect(self.name)
        with patch.object(machines, "inspect", return_value=dict(current, state="running")):
            with self.assertRaises(RuntimeError):
                machines.apply(self.cfg)
        with patch.object(machines, "inspect", return_value=dict(current, disk=45)):
            with self.assertRaises(ValueError):
                machines.apply(self.cfg)
        self.cfg["network"]["ip"] = "192.168.241.42"
        with self.assertRaises(ValueError):
            machines.apply(self.cfg)
        self.assertFalse(any(c[0] in ("vol-resize", "define") for c in self.calls))

    def test_resize_failure_rolls_back_definition(self):
        self.cfg["resources"].update(cpu=4, disk=40)
        def fail(cmd, *args):
            if cmd == "vol-resize":
                raise RuntimeError("resize failed")
            return self.virsh(cmd, *args)
        original = ET.tostring(ET.fromstring(self.xml))
        with patch.object(machines, "virsh", side_effect=fail), self.assertRaises(RuntimeError):
            machines.apply(self.cfg)
        self.assertEqual(ET.tostring(ET.fromstring(self.xml)), original)

    def test_virtiofs_readonly_and_xml_schema(self):
        (self.home / "tests & notes").mkdir()
        self.cfg["shared_folders"] = [
            {"source": "~/tests & notes", "target": "/mnt/notes", "readonly": True}]
        machines.apply(self.cfg)
        result = ET.fromstring(self.xml)
        self.assertIsNotNone(result.find("memoryBacking/source[@type='memfd']"))
        self.assertIsNotNone(result.find("memoryBacking/access[@mode='shared']"))
        self.assertIsNotNone(result.find("./devices/filesystem/readonly"))
        self.assertIsNotNone(result.find("./devices/filesystem/target[@dir='notes']"))
        file = self.home / "domain.xml"
        file.write_text(self.xml)
        subprocess.run(["virt-xml-validate", file, "domain"], check=True)
        self.assertEqual(machines.diff(self.cfg), {})
        self.cfg["shared_folders"] = []
        machines.apply(self.cfg)
        self.assertIsNone(ET.fromstring(self.xml).find("./devices/filesystem"))

    def test_home_and_nested_shares_survive_creation_inspection_edit_and_removal(self):
        for name in ("a", "b", "c"):
            (self.home / name).mkdir()
        self.cfg["shared_folders"] = [
            dict(source="~/a", target="~/client & co/src", readonly=True),
            dict(source="~/b", target="/mnt/dev/src", readonly=False),
            dict(source="~/c", target="~/.ssh", readonly=True, allow_nonempty=True)]
        self.xml = machines.configure_xml(self.xml, self.cfg)
        file = self.home / "domain.xml"
        file.write_text(self.xml)
        subprocess.run(["virt-xml-validate", file, "domain"], check=True)
        shares = machines.inspect(self.name)["shared_folders"]
        self.assertEqual(shares[0]["target"], "/home/superpair/client & co/src")
        self.assertTrue(shares[2]["allow_nonempty"])
        self.assertEqual(len({config.share_tag(s) for s in shares}), 3)
        self.assertEqual(machines.diff(self.cfg), {})
        self.cfg["shared_folders"][0]["target"] = "~/dev"
        self.assertIn("shared_folders", machines.diff(self.cfg))
        machines.apply(self.cfg)
        self.assertEqual(machines.diff(self.cfg), {})
        original = self.xml
        self.xml = original.replace("/home/superpair/dev", "/etc/ssh")
        with self.assertRaises(ValueError):
            machines.inspect(self.name)
        self.xml = original
        self.cfg["shared_folders"] = []
        machines.apply(self.cfg)
        self.assertNotIn(machines.SHARES_NS, self.xml)

    def test_revalidate_share_before_boot(self):
        source = self.home / "public"
        source.mkdir()
        self.cfg["shared_folders"] = [
            {"source": "~/public", "target": "/mnt/example", "readonly": True}]
        config.save(self.cfg)
        machines.apply(self.cfg)
        machines.verify_start(self.name)
        source.rmdir()
        source.symlink_to(self.home)
        # A stale source must stay editable without being mountable or savable.
        self.assertEqual(machines.diff(config.load()), {})
        self.assertIn("~/public", config.dumps(config.load()))
        with self.assertRaises(ValueError):
            config.save(config.load())
        with self.assertRaises(ValueError):
            machines.apply(config.load())
        with self.assertRaises(ValueError):
            machines.verify_start(self.name)
        self.cfg["shared_folders"] = []
        machines.apply(self.cfg)
        machines.verify_start(self.name)

    def test_invalid_external_share_tag(self):
        extra = '<filesystem><driver type="virtiofs"/><source dir="/tmp"/><target dir="../outside"/></filesystem>'
        self.xml = self.xml.replace("</devices>", extra + "</devices>")
        with self.assertRaises(ValueError):
            machines.inspect(self.name)
        self.xml = self.xml.replace("../outside", "outside")
        with self.assertRaises(RuntimeError):
            machines.inspect(self.name)

    def test_snapshot_confirmation_and_validation(self):
        self.assertEqual(machines.snapshot_list(), ["base-ready", "test"])
        with self.assertRaises(ValueError):
            machines.snapshot_restore(self.name, "base-ready")
        with self.assertRaises(ValueError):
            machines.snapshot_restore(self.name, "missing", confirm=True)
        with self.assertRaises(ValueError):
            machines.snapshot_create(self.name, "--live")
        self.assertNotIn("snapshot-revert", {c[0] for c in self.calls})
        machines.snapshot_create(self.name, "checkpoint-2")
        self.assertEqual(self.calls[-1], ("snapshot-create-as", self.name, "--name", "checkpoint-2", "--atomic"))
        machines.snapshot_restore(self.name, "test", confirm=True)
        self.assertEqual(self.calls[-1], ("snapshot-revert", self.name, "test"))

    def test_snapshot_deletion_requires_one_confirmed_offline_snapshot(self):
        for label, confirmed in (("test", False), ("test", 1), ("missing", True), ("--children", True)):
            with self.subTest(label=label), self.assertRaises(ValueError):
                machines.snapshot_delete(self.name, label, confirm=confirmed)
        self.assertNotIn("snapshot-delete", {c[0] for c in self.calls})
        machines.snapshot_note(self.name, "base-ready", "parent")
        machines.snapshot_note(self.name, "test", "child")
        machines.snapshot_delete(self.name, "base-ready", confirm=True)
        self.assertEqual(self.calls[-1], ("snapshot-delete", self.name, "--snapshotname", "base-ready"))
        self.assertEqual(machines.snapshot_note(self.name, "base-ready"), "")
        self.assertEqual(machines.snapshot_note(self.name, "test"), "child")

    def test_failed_deletion_preserves_local_note(self):
        machines.snapshot_note(self.name, "test", "keep")
        def fail(cmd, *args):
            if cmd == "snapshot-delete":
                raise RuntimeError("disk error")
            return self.virsh(cmd, *args)
        with patch.object(machines, "virsh", side_effect=fail), self.assertRaisesRegex(RuntimeError, "disk error"):
            machines.snapshot_delete(self.name, "test", confirm=True)
        self.assertEqual(machines.snapshot_note(self.name, "test"), "keep")
