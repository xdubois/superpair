"""Renaming only applies to saved settings with no VM or private state."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai_workspace import cli, config, provision, workspace


class RenameDraft(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "BASE", home / "config"))
        self.enterContext(patch.object(workspace, "STATE", home / "data"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.virsh = self.enterContext(patch.object(provision, "virsh", return_value=""))
        self.cfg = config.from_template(name="draft")
        self.cfg["agents"]["claude"] = False
        self.cfg["resources"]["cpu"] = 7
        self.source = config.save(self.cfg)
        config.set_active("draft")
        self.log = workspace.log_path("draft")
        config.write_private(self.log, "Preparing image\n")

    def unchanged(self):
        self.assertEqual(config.load("draft"), self.cfg)
        self.assertEqual(config.active_name(), "draft")
        self.assertEqual(self.log.read_text(), "Preparing image\n")

    def test_active_name_settings_and_activity_follow_the_draft(self):
        cli.main(["rename", "studio"])
        self.assertEqual(config.active_name(), "studio")
        self.assertEqual(config.configured_names(), ["studio"])
        self.assertEqual(config.load("studio"), dict(self.cfg, name="studio"))
        self.assertEqual(config.path("studio").stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.log.exists())
        self.assertEqual(workspace.log_path("studio").read_text(), "Preparing image\n")
        self.assertFalse(workspace.state_dir("studio").exists())
        self.assertEqual([call.args[0] for call in self.virsh.call_args_list],
                         ["list", "net-list", "pool-list", "nwfilter-list"])

    def test_explicit_rename_keeps_another_default_and_allows_later_edits(self):
        cfg = config.from_template()
        config.save(cfg)
        cli.main(["-m", config.DEFAULT_NAME, "rename", "lab"])
        self.unchanged()
        self.assertEqual(config.load("lab"), dict(cfg, name="lab"))
        config.save(config.load("lab"))
        self.assertFalse(config.path().exists())
        with self.assertRaises(ValueError):
            provision.rename_draft(config.DEFAULT_NAME, "missing")

    def test_reject_names_and_destination_conflicts(self):
        for target in ("", "draft", "../outside", "admin", "bad.name"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                provision.rename_draft("draft", target)
        for path in (config.path("busy"), workspace.log_path("busy")):
            path.write_text("keep")
            with self.assertRaises(ValueError):
                provision.rename_draft("draft", "busy")
            self.assertEqual(path.read_text(), "keep")
            path.unlink()
        config.path("busy").symlink_to(config.path("missing"))
        with self.assertRaises(ValueError):
            provision.rename_draft("draft", "busy")
        self.unchanged()

    def test_refuse_source_or_destination_with_existing_resources(self):
        for name in ("draft", "lab"):
            for command in ("list", "pool-list", "net-list", "nwfilter-list"):
                self.virsh.side_effect = lambda op, *args: name if op == command else ""
                with self.subTest(name=name, command=command), self.assertRaises(RuntimeError):
                    provision.rename_draft("draft", "lab")
            self.virsh.side_effect = None
            state = workspace.state_dir(name)
            state.mkdir(parents=True, exist_ok=True)
            with self.assertRaises(RuntimeError):
                provision.rename_draft("draft", "lab")
            state.rmdir()
        self.unchanged()
        self.assertFalse(config.path("lab").exists())

    def test_failed_selection_change_rolls_back(self):
        with patch.object(config, "set_active", side_effect=OSError), self.assertRaises(OSError):
            provision.rename_draft("draft", "lab")
        self.unchanged()
        self.assertFalse(config.path("lab").exists())
        self.assertFalse(workspace.log_path("lab").exists())

    def test_log_failure_restores_selection_and_settings(self):
        unlink = Path.unlink

        def fail_log(file, **kwargs):
            if file == self.log:
                raise OSError("read-only log")
            unlink(file, **kwargs)

        with patch.object(Path, "unlink", fail_log), self.assertRaises(OSError):
            provision.rename_draft("draft", "lab")
        self.unchanged()
        self.assertFalse(config.path("lab").exists())
        self.assertFalse(workspace.log_path("lab").exists())

    def test_creation_stops_if_renamed_while_preparing_the_image(self):
        base = self.source.with_suffix(".img")
        base.write_bytes(b"test-image")

        def prepare(*args, **kwargs):
            provision.rename_draft("draft", "lab")
            return str(base)

        with patch.object(provision, "preflight"), patch.object(provision, "templates"), \
                patch.object(provision.graphics, "preferred_node"), patch.object(provision, "run"), \
                patch.object(provision.subprocess, "check_output", side_effect=prepare), \
                patch.object(provision, "seed") as seed, self.assertRaises(RuntimeError):
            provision.create(self.cfg)
        seed.assert_not_called()
        self.assertFalse(workspace.state_dir("draft").exists())
        self.assertEqual(config.load("lab"), dict(self.cfg, name="lab"))
