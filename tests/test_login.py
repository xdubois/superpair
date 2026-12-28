"""Exercise only a synthetic password and a simulated libvirt domain."""
import subprocess
import unittest
from unittest.mock import call, patch

from ai_workspace import login, workspace


class PasswordEntry(unittest.TestCase):
    def setUp(self):
        self.secret = "0123456789abcdef0123"
        connection = self.enterContext(patch.object(login.libvirt, "open"))
        self.domain = connection.return_value.__enter__.return_value.lookupByName.return_value
        self.domain.state.return_value = (login.libvirt.VIR_DOMAIN_RUNNING, 0)
        self.verify = self.enterContext(patch.object(login.machines, "verify_domain"))
        self.run = self.enterContext(patch.object(subprocess, "run"))
        self.run.return_value.returncode = 0
        self.enterContext(patch.object(login.time, "sleep"))

    def test_only_hex_keypresses_and_no_enter(self):
        login.type_password(workspace.NAME, self.secret)
        self.verify.assert_called_once_with(workspace.NAME, self.domain.XMLDesc.return_value)
        self.assertNotIn(self.secret, str(self.run.call_args))
        keys = [11, 2, 3, 4, 5, 6, 7, 8, 9, 10, 30, 48, 46, 32, 18, 33, 11, 2, 3, 4]
        self.assertEqual(self.domain.sendKey.call_args_list, [
            call(login.libvirt.VIR_KEYCODE_SET_LINUX, 20, [key], 1) for key in keys])

    def test_does_not_type_in_a_user_session(self):
        self.run.return_value.returncode = 1
        with self.assertRaises(RuntimeError):
            login.type_password(workspace.NAME, self.secret)
        self.run.side_effect = subprocess.TimeoutExpired("ssh", 8)
        with self.assertRaises(RuntimeError):
            login.type_password(workspace.NAME, self.secret)
        self.domain.sendKey.assert_not_called()

    def test_reject_non_generated_passwords_and_stopped_guest(self):
        with self.assertRaises(ValueError):
            login.type_password(workspace.NAME, self.secret + "\n")
        self.domain.state.return_value = (login.libvirt.VIR_DOMAIN_SHUTOFF, 0)
        with self.assertRaises(RuntimeError):
            login.type_password(workspace.NAME, self.secret)
        self.domain.sendKey.assert_not_called()
        self.run.assert_not_called()
