"""Exercise the CLI and deletion boundary without connecting to system libvirt."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import libvirt

from ai_workspace import cli, config, install, removal, workspace as ws


class Removal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, HOME=tmp.name))
        self.enterContext(patch.object(config, "BASE", home / "config"))
        self.enterContext(patch.object(ws, "STATE", home / "state"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.rw = self.enterContext(patch.object(libvirt, "open"))
        self.ro = self.enterContext(patch.object(libvirt, "openReadOnly"))
        self.conn = self.rw.return_value.__enter__.return_value
        self.ro.return_value.__enter__.return_value = self.conn
        self.name = "lab"
        self.shared = home / "shared"
        self.shared.mkdir()
        (self.shared / "keep").write_text("keep")
        self.cfg = config.from_template(name=self.name)
        self.cfg["shared_folders"] = [dict(source=str(self.shared), target="/mnt/demo", readonly=False)]
        config.save(self.cfg, new=True)
        config.set_active(self.name)
        self.state = ws.state_dir(self.name)
        (self.state / "snapshot-notes").mkdir(parents=True)
        (self.state / "snapshot-notes/before").write_text("note")
        for filename in ("ssh.conf", "ops", "superpair", "known_hosts", "desktop-password", "ssh-config.before"):
            (self.state / filename).write_text("test data")
        self.ssh = home / ".ssh/config"
        self.ssh.parent.mkdir()
        self.before = install.ssh_include("other") + "# user edits\nHost keep\n    HostName example.invalid\n"
        self.ssh.write_text(install.ssh_include(self.name) + self.before)
        ws.log_path(self.name).parent.mkdir()
        ws.log_path(self.name).touch()

        self.dom = self.conn.lookupByName.return_value
        self.dom.UUIDString.return_value = "test-uuid"
        self.dom.XMLDesc.return_value = ws.domain_xml(self.cfg)
        self.dom.isActive.return_value = False
        self.dom.state.return_value = (libvirt.VIR_DOMAIN_SHUTOFF, 0)
        self.dom.hasManagedSaveImage.return_value = False
        self.dom.listAllCheckpoints.return_value = []
        self.dom.listAllSnapshots.return_value = []
        self.conn.listAllDomains.return_value = []
        self.net = self.conn.networkLookupByName.return_value
        self.net.XMLDesc.return_value = ws.network_xml(self.cfg)
        self.firewall = self.conn.nwfilterLookupByName.return_value
        self.firewall.XMLDesc.return_value = ws.filter_xml(self.cfg)
        self.pool = self.conn.storagePoolLookupByName.return_value
        path = ws.pool_path(self.name)
        self.pool.XMLDesc.return_value = f'<pool type="dir"><target><path>{path}</path></target></pool>'
        self.volumes = []
        for name, fmt in (("system.qcow2", "qcow2"), ("seed.iso", "iso")):
            vol = Mock()
            vol.name.return_value = name
            vol.path.return_value = f"{path}/{name}"
            vol.XMLDesc.return_value = f'<volume type="file"><target><format type="{fmt}"/></target></volume>'
            self.volumes.append(vol)
        self.pool.listAllVolumes.return_value = self.volumes

    def assert_untouched(self):
        self.dom.undefineFlags.assert_not_called()
        self.net.destroy.assert_not_called()
        self.net.undefine.assert_not_called()
        self.firewall.undefine.assert_not_called()
        self.pool.destroy.assert_not_called()
        self.pool.delete.assert_not_called()
        for vol in self.volumes:
            vol.delete.assert_not_called()
        self.assertTrue(config.path(self.name).is_file())
        self.assertTrue((self.state / "superpair").is_file())
        self.assertEqual(self.ssh.read_text(), install.ssh_include(self.name) + self.before)

    def test_require_target_and_exact_confirmation(self):
        for args in (["delete", "--confirm", "lab"], ["-m", "lab", "delete", "--conf", "lab"],
                     ["-m", "other", "delete", "lab"], ["delete", "lab", "-m", "other"],
                     ["-m", "lab", "delete", "--yes"], ["-m", "lab", "delete", "--dry-run", "--confirm", "lab"]):
            with self.assertRaises(SystemExit):
                cli.main(args)
        with patch("sys.stdin.isatty", return_value=False), self.assertRaises(ValueError):
            cli.main(["-m", "lab", "delete"])
        with self.assertRaises(ValueError):
            cli.main(["-m", "lab", "delete", "--confirm", "Lab"])
        self.rw.assert_not_called()
        self.assert_untouched()

    def test_interactive_cancel(self):
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", side_effect=EOFError), \
                patch.object(removal.machines, "require_off"), \
                self.assertRaises(ValueError):
            cli.main(["-m", "lab", "delete"])
        self.assert_untouched()

    def test_active_vm_still_requires_typing_its_name(self):
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="other"), \
                patch.object(removal.machines, "require_off") as check, self.assertRaises(ValueError):
            cli.main(["delete"])
        check.assert_called_once_with("lab")
        self.rw.assert_not_called()
        self.assert_untouched()

    def test_positional_name_and_default_preview(self):
        for args in (["delete", "lab", "--dry-run"], ["delete", "--dry-run"]):
            cli.main(args)
            self.conn.lookupByName.assert_called_with("lab")
            self.rw.assert_not_called()
            self.assert_untouched()

    def test_prompt_is_bound_to_original_uuid(self):
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="lab"), \
                patch.object(removal.machines, "require_off") as check, self.assertRaises(RuntimeError):
            check.return_value.findtext.return_value = "before"
            cli.main(["-m", "lab", "delete"])
        self.assert_untouched()

    def test_preview_is_read_only(self):
        cli.main(["-m", "lab", "delete", "--dry-run"])
        self.ro.assert_called_once_with(ws.URI)
        self.rw.assert_not_called()
        self.assert_untouched()

    def test_refuse_active_paused_saved_or_replaced(self):
        for status in (libvirt.VIR_DOMAIN_RUNNING, libvirt.VIR_DOMAIN_PAUSED, libvirt.VIR_DOMAIN_SHUTDOWN):
            self.dom.state.return_value = (status, 0)
            with self.assertRaises(RuntimeError):
                removal.delete("lab", "lab")
        self.dom.state.return_value = (libvirt.VIR_DOMAIN_SHUTOFF, 0)
        with self.assertRaises(RuntimeError):
            removal.delete("lab", "lab", expected_uuid="replacement")
        self.dom.hasManagedSaveImage.return_value = True
        with self.assertRaises(RuntimeError):
            removal.delete("lab", "lab")
        self.assert_untouched()

    def test_refuse_unmanaged_storage_and_network(self):
        for obj, method, replacement in (
                (self.dom, "XMLDesc", ws.domain_xml(self.cfg).replace("system.qcow2", "other.qcow2")),
                (self.net, "XMLDesc", "<network/>"), (self.firewall, "XMLDesc", "<filter/>"),
                (self.pool, "XMLDesc", '<pool type="dir"><target><path>/</path></target></pool>'),
                (self.pool, "listAllVolumes", self.volumes[:1]),
                (self.volumes[0], "path", "/var/lib/libvirt/images/unrelated.qcow2")):
            with self.subTest(method=method), patch.object(obj, method, return_value=replacement), \
                    self.assertRaises(RuntimeError):
                removal.delete("lab", "lab")
        self.assert_untouched()

    def test_refuse_external_snapshots_and_shared_resources(self):
        snap = Mock()
        snap.getXMLDesc.return_value = '<domainsnapshot><disks><disk snapshot="external"/></disks></domainsnapshot>'
        self.dom.listAllSnapshots.return_value = [snap]
        with self.assertRaises(RuntimeError):
            removal.delete("lab", "lab")
        self.dom.listAllSnapshots.return_value = []
        other = Mock()
        self.conn.listAllDomains.return_value = [other]
        for source in ('network="lab"', 'pool="lab"', f'file="{ws.pool_path("lab")}/system.qcow2"'):
            other.XMLDesc.return_value = f'<domain><devices><disk><source {source}/></disk></devices></domain>'
            with self.assertRaises(RuntimeError):
                removal.delete("lab", "lab")
        self.assert_untouched()

    def test_refuse_unmanaged_files_or_links(self):
        extra = self.state / "other"
        extra.touch()
        with self.assertRaises(RuntimeError):
            removal.delete("lab", "lab")
        extra.unlink()
        (self.state / "superpair.pub").symlink_to(self.shared / "keep")
        with self.assertRaises(RuntimeError):
            removal.delete("lab", "lab")
        self.assert_untouched()

    def test_only_generated_ssh_block_is_removed(self):
        self.ssh.write_text(install.ssh_include("other") + install.ssh_include("lab") + self.before)
        change = install.ssh_without_machine("lab")
        self.ssh.write_text(self.ssh.read_text() + "# modified\n")
        with self.assertRaises(RuntimeError):
            install.remove_ssh("lab", change)
        install.remove_ssh("lab", install.ssh_without_machine("lab"))
        self.assertEqual(self.ssh.read_text(), install.ssh_include("other") + self.before + "# modified\n")

    def test_failure_preserves_local_state_and_does_not_delete_more(self):
        self.volumes[0].delete.side_effect = libvirt.libvirtError("test")
        with self.assertRaisesRegex(RuntimeError, "spair -m lab paths"):
            removal.delete("lab", "lab")
        self.volumes[1].delete.assert_not_called()
        self.pool.delete.assert_not_called()
        self.assertTrue((self.state / "superpair").is_file())
        self.assertTrue(config.path("lab").exists())
        self.assertEqual(config.active_name(), "lab")

    def test_name_collision_after_undefine_stops_storage_cleanup(self):
        self.dom.name.return_value = "lab"
        self.conn.listAllDomains.side_effect = [[self.dom], [self.dom]]
        with self.assertRaises(RuntimeError):
            removal.delete("lab", "lab")
        self.volumes[0].delete.assert_not_called()
        self.net.destroy.assert_not_called()

    def test_forget_last_machine_and_keep_shared_files(self):
        cli.main(["delete", "lab", "--confirm", "lab", "--uuid", "test-uuid"])
        self.dom.undefineFlags.assert_called_once_with(libvirt.VIR_DOMAIN_UNDEFINE_SNAPSHOTS_METADATA)
        self.net.destroy.assert_called_once()
        self.net.undefine.assert_called_once()
        self.firewall.undefine.assert_called_once()
        self.pool.destroy.assert_called_once()
        self.pool.delete.assert_called_once_with(0)
        self.pool.undefine.assert_called_once()
        for vol in self.volumes:
            vol.delete.assert_called_once_with(0)
        self.assertFalse(self.state.exists())
        self.assertFalse(ws.log_path("lab").exists())
        self.assertFalse((config.BASE / "active").exists())
        self.assertEqual(config.configured_names(), [])
        self.assertEqual(self.ssh.read_text(), self.before)
        self.assertEqual((self.shared / "keep").read_text(), "keep")

    def test_select_another_machine(self):
        config.save(config.from_template(name="studio"))
        removal.delete("lab", "lab")
        self.assertEqual(config.active_name(), "studio")
        self.assertTrue(config.path("studio").is_file())

    def test_keep_another_default(self):
        for name in ("alpha", "studio"):
            config.save(config.from_template(name=name))
        config.set_active("studio")
        removal.delete("lab", "lab")
        self.assertEqual(config.active_name(), "studio")
