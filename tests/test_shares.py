"""Validate the unprivileged UI payload and guest policy without mounting host data."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ai_workspace import config, machines, remote, workspace
from guest import shares


class SharedFolders(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.share = dict(tag="abc", target="/home/superpair/work/src", readonly=True, allow_nonempty=False)

    def test_guest_rechecks_destinations_and_rejects_overlaps(self):
        shares.validate([self.share, dict(self.share, tag="b", target="/mnt/work/src")])
        for target in ("/etc", "/mnt", "/home/ops/project", "/home/superpair/.ssh/../x",
                       "/mnt//bad", "/mnt/f\nfoo", "/home/superpair/work", self.share["target"]):
            with self.subTest(target=target), self.assertRaises(ValueError):
                shares.validate([self.share, dict(self.share, tag="b", target=target)])
        for values in ({"allow_nonempty": "false"}, {"readonly": 0}, {"tag": "../bad"}):
            with self.assertRaises(ValueError):
                shares.validate([dict(self.share, **values)])

    def test_mount_by_descriptor_skips_links_and_requires_opt_in_to_hide_files(self):
        mount = self.root / "test folder/etc"
        mount.mkdir(parents=True)
        marker = mount / "test"
        marker.write_text("unchanged")
        (self.root / "alias").symlink_to(mount, target_is_directory=True)
        def check(argv, *, pass_fds, check):
            self.assertTrue(check)
            self.assertEqual(os.readlink(argv[-1]), str(mount))
            self.assertEqual(argv[-1], f"/proc/self/fd/{pass_fds[0]}")
            self.assertIn("ro,nosuid,nodev", argv)
            self.assertIn("--no-canonicalize", argv)
        with patch.object(shares, "MNT", self.root), patch.object(subprocess, "run", side_effect=check) as run:
            entry = dict(self.share, target=str(mount))
            with self.assertRaises(ValueError):
                shares.attach(entry)
            with self.assertRaises(OSError):
                shares.attach(dict(entry, target=str(self.root / "alias/sub"), allow_nonempty=True))
            run.assert_not_called()
            shares.attach(dict(entry, allow_nonempty=True))
            run.assert_called_once()
        self.assertEqual(marker.read_text(), "unchanged")
        self.assertFalse((mount / "sub").exists())

    def test_sync_passes_only_applied_paths_and_a_machine_public_key_when_needed(self):
        source = self.root / ".ssh"
        source.mkdir()
        state = self.root / "machine"
        state.mkdir()
        (state / "superpair.pub").write_text("test public key\n")
        share = dict(source=str(source), target="/home/superpair/.ssh", readonly=True, allow_nonempty=True)
        with patch.object(workspace, "state_dir", return_value=state), \
                patch.object(machines, "inspect", return_value={"shared_folders": [share]}), \
                patch.object(remote, "run") as run:
            remote.sync_shares("demo")
            payload = json.loads(run.call_args.kwargs["data"])
            self.assertTrue(run.call_args.kwargs["admin"])
            self.assertNotIn(str(self.root), repr(payload))
            self.assertEqual(payload["login_key"], "test public key")
            self.assertEqual(payload["folders"][0]["tag"], config.share_tag(share))
            shares.validate(payload["folders"])
            share["target"] = "/mnt/keys"
            remote.sync_shares("demo")
            self.assertNotIn("login_key", json.loads(run.call_args.kwargs["data"]))

    def test_ssh_override_is_scoped_reversible_and_validated(self):
        cfg = self.root / "sshd_config"
        keyfile = self.root / "public"
        content = "PasswordAuthentication no\n"
        cfg.write_text(content)
        key = "ssh-ed25519 " + "A" * 68
        with patch.object(shares, "SSHD", cfg), patch.object(shares, "LOGIN", keyfile), \
                patch.object(subprocess, "run") as run:
            with self.assertRaises(ValueError):
                shares.ssh_login(key + "\nother")
            run.side_effect = subprocess.CalledProcessError(1, "sshd")
            with self.assertRaises(subprocess.CalledProcessError):
                shares.ssh_login(key)
            self.assertEqual(cfg.read_text(), content)
            run.side_effect = None
            shares.ssh_login(key + " example")
            shares.ssh_login(key + " example")
            self.assertEqual(cfg.read_text().count("Match User superpair"), 1)
            self.assertEqual(keyfile.read_text(), key + "\n")
            self.assertNotIn("ops", cfg.read_text())
            shares.ssh_login(None)
            self.assertEqual(cfg.read_text(), content)
            self.assertFalse(keyfile.exists())

    def test_custom_mounts_persist_as_data_and_are_removed_when_deselected(self):
        fstab = self.root / "fstab"
        unit = self.root / "mounts.service"
        policy = self.root / "policy"
        original = "LABEL=root / ext4 defaults 0 1\n"
        fstab.write_text(original)
        custom = dict(self.share, target="/home/superpair/projects with spaces")
        plain = dict(self.share, tag="data", target="/mnt/data")
        with patch.multiple(shares, FSTAB=fstab, UNIT=unit, POLICY=policy, LOGIN=self.root / "login"), \
                patch.object(shares, "attach") as mount, patch.object(subprocess, "run"):
            shares.sync({"folders": [plain, custom]})
            self.assertIn("data /mnt/data virtiofs ro,nofail,nosuid,nodev", fstab.read_text())
            self.assertNotIn("projects", fstab.read_text())
            self.assertIn("--boot", unit.read_text())
            self.assertNotIn("projects", unit.read_text())
            self.assertEqual(json.loads(policy.read_text()), [custom])
            self.assertEqual(policy.stat().st_mode & 0o777, 0o600)
            self.assertEqual(mount.call_count, 2)
            shares.sync({"folders": []})
            self.assertEqual(fstab.read_text(), original)
            self.assertFalse(unit.exists() or policy.exists())
