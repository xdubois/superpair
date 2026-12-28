from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, call
from xml.etree import ElementTree as ET

import yaml

import install
import provision
import workspace as vm


class ConfigTests(unittest.TestCase):
    def test_xml_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            provision.templates(Path(tmp))

    def test_private_graphics_and_no_mounts(self):
        domain = ET.fromstring(vm.domain_xml())
        self.assertEqual("kvm", domain.get("type"))
        self.assertEqual("20", domain.findtext("memory"))
        self.assertEqual(8, int(domain.findtext("vcpu")))
        self.assertEqual(20, vm.DISK_GIB)
        self.assertFalse(domain.findall(".//filesystem"))
        self.assertFalse(domain.findall(".//hostdev"))
        self.assertEqual(domain.find(".//graphics/listen").get("type"), "none")
        self.assertEqual(domain.find(".//clipboard").get("copypaste"), "no")
        self.assertEqual(domain.find(".//filetransfer").get("enable"), "no")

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
        self.assertEqual(inbound[0].find("tcp").get("srcipaddr"), vm.GW)
        self.assertEqual(inbound[0].find("tcp").get("dstportstart"), "22")

    def test_cloud_identity(self):
        keys = {"dev": "test1", "ops": "test2"}
        a = provision.cloud_data(keys, "HASH")
        b = provision.cloud_data(keys, "HASH")
        self.assertNotEqual(a["meta-data"], b["meta-data"])
        config = yaml.safe_load(a["user-data"])
        self.assertTrue(config["disable_root"])
        self.assertFalse(config["ssh_pwauth"])
        dev, ops = config["users"]
        self.assertNotIn("sudo", dev)
        self.assertTrue(ops["lock_passwd"])
        self.assertNotEqual(dev["ssh_authorized_keys"], ops["ssh_authorized_keys"])
        iface = yaml.safe_load(a["network-config"])["ethernets"]["uplink"]
        self.assertEqual(iface["match"]["macaddress"], vm.MAC)
        self.assertEqual(iface["addresses"], [vm.IP + "/24"])

    def test_ssh(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "ssh.conf"
            file.write_text(vm.ssh_config())
            for alias, user in vm.ROLES.items():
                conf = subprocess.check_output(["ssh", "-F", file, "-G", "-T", alias], text=True)
                for value in ("forwardagent no", "identityagent none", f"user {user}", f"hostname {vm.IP}"):
                    self.assertIn(value, conf.splitlines())

    def test_desktop_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "ai.desktop"
            file.write_text(install.desktop_entry())
            subprocess.run(["desktop-file-validate", file], check=True)

    def test_start_never_restarts_live_vm(self):
        with patch.object(vm, "virsh", return_value="running") as run:
            vm.start()
            run.assert_called_once_with("domstate", vm.NAME)

    def test_start_also_starts_network(self):
        with patch.object(vm, "virsh", side_effect=["shut off", "", "", ""]) as run:
            vm.start()
            self.assertEqual(run.call_args_list[-2:], [call("net-start", vm.NAME), call("start", vm.NAME)])

    def test_creation_refuses_existing_vm(self):
        with patch.object(provision, "run"), patch.object(provision, "virsh", return_value=vm.NAME) as run:
            with patch.object(provision.os, "umask"), self.assertRaises(SystemExit):
                provision.create()
            run.assert_called_once_with("list", "--all", "--name")


if __name__ == "__main__":
    unittest.main()
