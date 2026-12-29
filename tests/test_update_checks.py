"""No network or live VM is needed to verify update discovery."""
import contextlib
import io
import json
import shlex
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ai_workspace import cli, config, packages, remote
from guest import available


class UpdateChecks(unittest.TestCase):
    def setUp(self):
        self.cfg = config.from_template()
        self.cfg["name"] = "lab"
        self.catalog = packages.load()

    def test_public_registries_match_install_sources(self):
        for key, response, suffix in (
            ("codex", {"name": "@openai/codex", "version": "1.0.2"}, "/@openai/codex/latest"),
            ("vibe", {"info": {"name": "mistral-vibe", "version": "1.0.2"}}, "/pypi/mistral-vibe/json"),
            ("gemini", {"version": "1.0.2"}, "/manifests/linux_amd64.json"),
        ):
            with self.subTest(key=key), patch.object(subprocess, "check_output", return_value=json.dumps(response)) as read:
                result = available.published(self.catalog["agents"][key], self.catalog["registries"])
                self.assertEqual(result, "1.0.2")
                self.assertTrue(read.call_args.args[0][-1].endswith(suffix))

    def test_registries_fail_independently(self):
        def lookup(args, **options):
            if "/@openai/" in args[-1]:
                return '{"name":"@openai/codex","version":"1.2.3"}'
            if "/@anthropic-ai/" in args[-1]:
                return '{"name":"unrelated","version":"1.2.3"}'
            if "/mistral-vibe/" in args[-1]:
                return '{"info":{"name":"mistral-vibe","version":"<test>"}}'
            raise subprocess.TimeoutExpired("curl", 8)
        with patch.object(subprocess, "check_output", side_effect=lookup):
            result = available.available(self.catalog["agents"], self.catalog["registries"], {})
        self.assertEqual(result, dict(codex="1.2.3", claude=None, gemini=None, opencode=None, vibe=None))

    def test_only_signed_apt_candidates_from_expected_sources(self):
        apps = self.catalog["desktop_repositories"]
        origin = SimpleNamespace(trusted=True, site="us-central1-apt.pkg.dev", archive=apps["antigravity-app"]["suite"])
        candidate = SimpleNamespace(version="2.0.0-1", origins=[origin])
        cache = {"antigravity-app": SimpleNamespace(candidate=candidate)}
        self.assertEqual(dict(available.desktop_versions(apps, cache)), {"antigravity-app": "2.0.0-1"})
        for key, value in (("trusted", False), ("site", "other.invalid"), ("archive", "other")):
            with patch.object(origin, key, value):
                self.assertEqual(dict(available.desktop_versions(apps, cache)), {})

    def test_comparisons_and_scope(self):
        rows = [
            dict(name="codex", enabled=True, version="1.9.0"),
            dict(name="claude", enabled=False, version="1.2.3"),
            dict(name="vibe", enabled=True, version=None),
            dict(name="opencode", enabled=True, version="2.2.2"),
            dict(name="gemini", enabled=True, version="1.2.3"),
            dict(name="chatgpt", enabled=True, version="1:2.0~rc1-1"),
            dict(name="claude-desktop", enabled=True, version="3.0-2"),
        ]
        data = dict(codex="1.10.0", claude="2.0.0", opencode="2.1.1", gemini="x\n9.0.0",
                    chatgpt="1:2.0-1", **{"claude-desktop": "3.0-2"})
        with patch.object(subprocess, "check_output", return_value=json.dumps(data)) as read:
            remote.check_updates(self.cfg, rows)
        argv = read.call_args.args[0]
        self.assertIn("ai-lab", argv)
        self.assertNotIn("sudo", argv[-1])
        request = json.loads(shlex.split(argv[-1])[-1])
        self.assertEqual(set(request["agents"]), {"codex", "opencode", "gemini"})
        self.assertEqual(set(request["apps"]), {"chatgpt", "claude-desktop"})
        self.assertEqual([r["update_available"] for r in rows], [True, None, None, False, None, True, False])
        self.assertIsNone(rows[4]["latest"])

    def test_ssh_failure_keeps_installed_versions(self):
        rows = [dict(name="codex", enabled=True, version="1.2.3")]
        with patch.object(subprocess, "check_output", side_effect=subprocess.TimeoutExpired("ssh", 10)):
            remote.check_updates(self.cfg, rows)
        self.assertEqual(rows, [dict(name="codex", enabled=True, version="1.2.3", latest=None, update_available=None)])

    def test_list_preserves_offline_json_by_default(self):
        rows = [dict(name="codex", enabled=True, installed=True, version="1.2.3")]
        with patch.object(remote, "inventory", return_value=rows), patch.object(remote, "check_updates") as check, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.manage_agents(self.cfg, cli.arguments(["agents", "list", "--json"]))
            self.assertEqual(json.loads(out.getvalue()), rows)
            check.assert_not_called()
            cli.manage_agents(self.cfg, cli.arguments(["agents", "list", "--check-updates"]))
            check.assert_called_once_with(self.cfg, rows)
