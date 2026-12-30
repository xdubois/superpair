"""Machines and templates never touch the actual user directory in these tests."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai_workspace import config


class Machines(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.enterContext(patch.object(config, "BASE", self.home / ".config/ai-workspace"))
        self.enterContext(patch.dict("os.environ", HOME=temp.name))

    def test_default_machine_and_template(self):
        self.assertEqual(config.configured_names(), [])
        self.assertEqual(config.load()["resources"]["disk"], 40)
        old_ssh = self.home / ".local/share/ai-workspace/ssh.conf"
        old_ssh.parent.mkdir(parents=True)
        old_ssh.touch()
        self.assertEqual(config.load()["resources"]["disk"], 40)
        for template in config.templates():
            machine = config.from_template(template, "my-workspace")
            self.assertEqual(machine["resources"]["disk"], 40)
            self.assertEqual(machine["system"]["desktop"], "gnome")
            self.assertEqual(config.parse(config.dumps(machine)), machine)
            self.assertFalse(machine["shared_folders"])
        self.assertFalse(config.BASE.exists())
        config.save(config.from_template())
        self.assertEqual(config.load()["resources"]["disk"], 40)

    def test_save_and_switch(self):
        for name in ("dev", "secure", "labo"):
            data = config.from_template(name=name)
            destination = config.save(data)
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
            self.assertEqual(config.load(name), data)
        machines = config.configured_names()
        self.assertEqual(len({config.load(n)["network"]["mac"] for n in machines}), len(machines))
        self.assertEqual(len({config.load(n)["network"]["gateway"] for n in machines}), len(machines))
        self.assertEqual(config.active_name(), "ai-workspace")
        config.set_active("dev")
        self.assertEqual(config.active_name(), "dev")
        with self.assertRaises(ValueError):
            config.set_active("missing")
        self.assertEqual(config.active_name(), "dev")

    def test_desktop_apps_default_on_only_for_new_machines(self):
        cfg = config.from_template()
        self.assertTrue(all(cfg["agents"][app] for app in config.DESKTOP_APPS))
        original = config.dumps(cfg)
        for app in config.DESKTOP_APPS:
            original = original.replace(f"  {app}: true\n", "")
        config.write_private(config.path(), original)
        cfg = config.load()
        self.assertTrue(cfg["agents"]["codex"] and cfg["agents"]["claude"])
        self.assertFalse(any(cfg["agents"][app] for app in config.DESKTOP_APPS))
        self.assertEqual(config.path().read_text(), original)
        cfg["agents"].update(chatgpt=True, codex=False)
        config.save(cfg)
        self.assertEqual(config.load(), cfg)

    def test_existing_google_cli_selection_does_not_enable_antigravity_app(self):
        original = config.dumps(config.from_template()).replace("  antigravity-app: true\n", "")
        config.write_private(config.path(), original)
        agents = config.load()["agents"]
        self.assertTrue(agents["gemini"] and agents["claude-desktop"] and agents["chatgpt"])
        self.assertFalse(agents["antigravity-app"])
        self.assertEqual(config.path().read_text(), original)

    def test_existing_machine_is_independent_of_its_original_template(self):
        cfg = config.from_template(name="existing")
        cfg["agents"] = dict.fromkeys(config.AGENTS, False)
        cfg["updates"]["channel"] = "daily"
        cfg["resources"].update(cpu=8, memory=20)
        config.save(cfg)
        with patch.object(config, "TEMPLATES", self.home / "no-templates"):
            self.assertEqual(config.load("existing"), cfg)
        with self.assertRaises(ValueError):
            config.save(config.from_template(name="existing"), new=True)
        self.assertEqual(config.load("existing"), cfg)

    def test_network_collisions(self):
        a = config.from_template(name="a")
        b = config.from_template(name="b")
        config.save(a)
        with self.assertRaises(ValueError):
            config.save(b)
        self.assertFalse(config.path("b").exists())

    def test_reject_invalid_names(self):
        for name in ("admin", "other-admin", "-o", "../etc", "a;rm", "", "x"*41, "zz\n", True):
            with self.subTest(name=name), self.assertRaises(ValueError):
                config.path(name)
        with self.assertRaises(ValueError):
            config.from_template("../fake", "dev")

    def test_strict_yaml(self):
        text = config.dumps(config.load())
        for bad in ("name: override\n"+text, text+"commands: []", "!!python/object:object {}",
                    text + "language: &alias [*alias]", "x" * 65537, "- a\n- b\n", "{}"):
            with self.assertRaises(ValueError):
                config.parse(bad)
        for group, key, value in (("resources", "cpu", True), ("resources", "disk", 2),
                                  ("resources", "memory", -1), ("agents", "claude", "false"),
                                  ("agents", "chatgpt", 1), ("agents", "claude-desktop", "true"),
                                  ("agents", "antigravity-app", "false"),
                                  ("security", "clipboard", 1), ("updates", "channel", "minutely"),
                                  ("network", "ip", "::1"), ("network", "ip", "192.168.1.2"),
                                  ("network", "mac", "00:00:00:00:00:00"), ("system", "desktop", "xfce")):
            cfg = config.load()
            cfg[group][key] = value
            with self.subTest(group=group, key=key, value=value), self.assertRaises(ValueError):
                config.save(cfg)

    def test_share_directory_boundaries(self):
        folder = self.home / "public"
        folder.mkdir()
        (folder / "child").mkdir()
        (self.home / "alias").symlink_to(folder)
        (self.home / ".ssh").mkdir()
        config.validate(dict(config.load(), shared_folders=[
            {"source": "~/public", "target": "/mnt/public", "readonly": True}]))
        self.assertEqual(config.share_source("~/.ssh"), self.home / ".ssh")
        for path in ("~", "~/alias", "~/public/../public", "~/missing", "/etc", "relative"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                config.share_source(path)

    def test_dev_sudo_requires_a_boolean_opt_in(self):
        cfg = config.from_template()
        self.assertIs(cfg["security"]["dev_sudo"], False)
        missing = config.dumps(cfg).replace("  dev_sudo: false\n", "")
        self.assertIs(config.parse(missing)["security"]["dev_sudo"], False)
        for value in (1, "true", None, []):
            cfg["security"]["dev_sudo"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                config.validate(cfg)

    def test_share_target_and_overlap(self):
        folder = self.home / "public"
        (folder / "child").mkdir(parents=True)
        first = dict(source="~/public", target="/mnt/work", readonly=True)
        (self.home / "other").mkdir()
        bad = [dict(first, source="~/other", target=p)
               for p in ("/tmp/test", "/mnt/work/sub", "/mnt/..", "/mnt/", "/home/ops", "/", "~", "~/", "~/./x",
                         "~//double", "~/a/../../etc", "/home/superpair", "/mnt/a\nother", "/mnt/a//b", "~other/x")]
        bad.append(dict(first, source="~/other", target="~/folder", allow_nonempty="yes"))
        bad.extend([dict(first, readonly="true"), dict(first, source="~/public/child", target="/mnt/x")])
        for entry in bad:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                config.validate(dict(config.load(), shared_folders=[first, entry]))

    def test_hidden_folders_and_home_destination_aliases(self):
        for folder in (".ssh", ".config", ".aws", ".codex", ".gnupg"):
            (self.home / folder).mkdir()
            share = dict(source="~/" + folder, target="~/" + folder, readonly=True)
            config.validate(dict(config.load(), shared_folders=[share]))
            self.assertEqual(config.share_target(share["target"]), "/home/superpair/" + folder)
        a = dict(source="~/.ssh", target="~/work/files", readonly=True)
        b = dict(source="~/.aws", target="/mnt/work/mes fichiers", readonly=True)
        config.validate(dict(config.load(), shared_folders=[a, b]))
        for target in ("/home/superpair/work/files", "~/work", "/home/superpair/work/files/sub"):
            with self.assertRaises(ValueError):
                config.validate(dict(config.load(), shared_folders=[a, dict(b, target=target)]))

    def test_machine_cannot_redirect_to_another_name(self):
        cfg = config.from_template(name="alpha")
        path = config.save(cfg)
        path.rename(config.path("beta"))
        with self.assertRaises(ValueError):
            config.load("beta")
