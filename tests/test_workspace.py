from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, call
from xml.etree import ElementTree as ET

import yaml

from ai_workspace import config, graphics, install, machines, provision
from ai_workspace import workspace as vm


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(config, 'BASE', Path(tmp.name)))
        self.cfg = config.from_template()
        self.cfg["resources"]["disk"] = 20
        self.net = self.cfg["network"]
        config.save(self.cfg)

    def test_xml_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            provision.templates(Path(tmp), self.cfg, "/dev/dri/renderD128")
            self.assertTrue(graphics.accelerated((Path(tmp) / "domain.xml").read_text()))

    def test_private_graphics_and_no_mounts(self):
        domain = ET.fromstring(vm.domain_xml())
        self.assertEqual("kvm", domain.get("type"))
        self.assertEqual("GiB", domain.find("memory").get("unit"))
        self.assertEqual("8", domain.findtext("memory"))
        self.assertEqual(4, int(domain.findtext("vcpu")))
        self.assertEqual(20, self.cfg["resources"]["disk"])
        self.assertFalse(domain.findall(".//filesystem"))
        self.assertFalse(domain.findall(".//hostdev"))
        self.assertEqual(domain.find(".//graphics/listen").get("type"), "none")
        self.assertEqual(domain.find(".//clipboard").get("copypaste"), "yes")
        self.assertEqual(domain.find(".//filetransfer").get("enable"), "yes")
        self.cfg["security"]["clipboard"] = False
        private = ET.fromstring(vm.domain_xml(self.cfg))
        self.assertEqual(private.find(".//clipboard").get("copypaste"), "no")
        self.assertEqual(private.find(".//filetransfer").get("enable"), "yes")

    def test_network(self):
        domain = ET.fromstring(vm.domain_xml())
        network = ET.fromstring(vm.network_xml())
        filtering = ET.fromstring(vm.filter_xml())
        self.assertEqual(domain.find(".//interface/source").get("network"), network.findtext("name"))
        self.assertEqual(network.find("forward").get("mode"), "nat")
        self.assertEqual(domain.find(".//filterref").get("filter"), filtering.get("name"))
        self.assertEqual(filtering.find("filterref").get("filter"), "clean-traffic")
        rules = filtering.findall("rule")
        self.assertEqual(rules[-1].get("action"), "drop")
        self.assertEqual(rules[-1].get("direction"), "inout")
        for address in ("192.168.0.0", "10.0.0.0", "172.16.0.0", "169.254.0.0"):
            self.assertIsNotNone(filtering.find(f"./rule[@action='drop']/all[@dstipaddr='{address}']"))
        inbound = filtering.findall("./rule[@direction='in'][@action='accept']")
        self.assertEqual(len(inbound), 1)
        self.assertEqual(inbound[0].find("tcp").get("srcipaddr"), self.net["gateway"])
        self.assertEqual(inbound[0].find("tcp").get("dstportstart"), "22")

    def test_cloud_identity(self):
        keys = {"superpair": "test1", "ops": "test2"}
        a = provision.cloud_data(keys, "HASH")
        b = provision.cloud_data(keys, "HASH")
        self.assertNotEqual(a["meta-data"], b["meta-data"])
        config = yaml.safe_load(a["user-data"])
        self.assertTrue(config["disable_root"])
        self.assertFalse(config["ssh_pwauth"])
        superpair, ops = config["users"]
        self.assertEqual((superpair["name"], ops["name"]), ("superpair", "ops"))
        self.assertEqual(superpair["gecos"], "SuperPair")
        self.assertIn("User superpair\n", vm.ssh_config(self.cfg))
        self.assertNotIn("sudo", superpair)
        self.assertTrue(ops["lock_passwd"])
        self.assertNotEqual(superpair["ssh_authorized_keys"], ops["ssh_authorized_keys"])
        iface = yaml.safe_load(a["network-config"])["ethernets"]["uplink"]
        self.assertEqual(iface["match"]["macaddress"], self.net["mac"])
        self.assertEqual(iface["addresses"], [self.net['ip'] + "/24"])

    def test_dev_sudo_is_scoped_to_guest_privileges(self):
        self.cfg["security"]["dev_sudo"] = True
        raw = provision.cloud_data({"superpair": "test1", "ops": "test2"}, "HASH", self.cfg)["user-data"]
        cfg = yaml.safe_load(raw)
        self.assertTrue(cfg["disable_root"])
        self.assertFalse(cfg["ssh_pwauth"])
        superpair, ops = cfg["users"]
        self.assertEqual(superpair["sudo"], "ALL=(ALL) NOPASSWD:ALL")
        self.assertEqual(ops["sudo"], superpair["sudo"])
        self.assertFalse(superpair["lock_passwd"])
        self.assertTrue(ops["lock_passwd"])
        self.assertNotEqual(superpair["ssh_authorized_keys"], ops["ssh_authorized_keys"])
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "user-data"
            file.write_text(raw)
            subprocess.run(["cloud-init", "schema", "--config-file", file], check=True, capture_output=True)

    def test_ssh(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "ssh.conf"
            file.write_text(vm.ssh_config())
            for alias, user in vm.aliases().items():
                conf = subprocess.check_output(["ssh", "-F", file, "-G", "-T", alias], text=True)
                for value in ("forwardagent no", "identityagent none", f"user {user}", f"hostname {self.net['ip']}"):
                    self.assertIn(value, conf.splitlines())

    def test_desktop_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "ai.desktop"
            file.write_text(install.desktop_entry())
            subprocess.run(["desktop-file-validate", file], check=True)

    def test_start_never_restarts_live_vm(self):
        self.enterContext(patch.object(machines, "verify_start"))
        xml = graphics.enable(vm.domain_xml(self.cfg), "/dev/dri/renderD128")
        with patch.object(vm, "virsh", side_effect=["running", xml]) as run:
            vm.start()
            self.assertEqual(run.call_args_list, [call("domstate", vm.NAME), call("dumpxml", vm.NAME)])

    def test_start_also_starts_network(self):
        self.enterContext(patch.object(machines, "verify_start"))
        start = self.enterContext(patch.object(graphics, "start"))
        with patch.object(vm, "virsh", side_effect=["shut off", "", "", ""]) as run:
            vm.start()
            run.assert_called_with("net-start", vm.NAME)
            start.assert_called_once_with(vm.NAME, "auto")

    def test_software_vm_creation_and_running_guest_access(self):
        self.cfg["graphics"] = graphics.settings("software")
        config.save(self.cfg)
        with tempfile.TemporaryDirectory() as tmp:
            provision.templates(Path(tmp), self.cfg, None)
            xml = (Path(tmp) / "domain.xml").read_text()
        self.assertFalse(graphics.accelerated(xml))
        with patch.object(machines, "verify_start"), patch.object(vm, "virsh", side_effect=["running", xml]):
            vm.start()
        with patch.object(machines, "verify_start"), patch.object(vm, "virsh", side_effect=["shut off", vm.NAME]), \
                patch.object(graphics, "start") as start:
            vm.start()
            start.assert_called_once_with(vm.NAME, "software")

    @patch.object(Path, "is_char_device", return_value=True)
    def test_creation_refuses_existing_vm(self, _kvm):
        with patch.object(provision, "run"), patch.object(provision, "virsh", return_value=vm.NAME) as run:
            with patch.object(provision.os, "umask"), self.assertRaises(RuntimeError):
                provision.create(self.cfg)
            run.assert_called_once_with("list", "--all", "--name")


if __name__ == "__main__":
    unittest.main()
