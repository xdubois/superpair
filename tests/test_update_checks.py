"""No network or live VM is needed to verify update discovery."""
import contextlib
import io
import json
from pathlib import Path
import shlex
import subprocess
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

    def test_isolated_desktop_checks_require_the_pinned_signer_and_clean_up(self):
        apps = self.catalog["desktop_repositories"]
        for name, repo in apps.items():
            def update(argv, *, env, check, **options):
                self.assertEqual(argv, ["/usr/bin/apt-get", "update"])
                self.assertTrue(check)
                conf = Path(env["APT_CONFIG"])
                self.assertIn(f'Dir::State "{conf.parent}";', conf.read_text())
                source = (conf.parent / "app.sources").read_text()
                self.assertIn(f'URIs: {repo["url"]}\nSuites: {repo["suite"]}\n', source)
                self.assertIn(f'Signed-By: {conf.parent}/publisher.asc {repo["fingerprint"]}', source)
                self.assertEqual((conf.parent / "status").stat().st_size, 0)

            with patch.object(available, "fetch", return_value=b"-----BEGIN PGP") as fetch, \
                    patch.object(subprocess, "run", side_effect=update), \
                    patch.object(subprocess, "check_output", return_value="  Candidate: 2:1.0-1\n") as policy:
                self.assertEqual(available.desktop_version(name, repo), "2:1.0-1")
                fetch.assert_called_once_with(repo["key"])
                self.assertEqual(policy.call_args.args[0], ["/usr/bin/apt-cache", "policy", name])
                self.assertFalse(Path(policy.call_args.kwargs["env"]["APT_CONFIG"]).parent.exists())

    def test_failed_source_never_falls_back_to_cached_version(self):
        with patch.object(available, "fetch", return_value=b"key"), \
                patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(100, "apt-get")), \
                patch.object(subprocess, "check_output") as policy, \
                patch.object(available, "published", return_value="1.2.3"):
            versions = available.available({"codex": {}}, {}, self.catalog["desktop_repositories"])
            self.assertEqual(versions, {"codex": "1.2.3", **dict.fromkeys(config.DESKTOP_APPS)})
            policy.assert_not_called()

    def test_comparisons_and_scope(self):
        rows = [
            dict(name="codex", enabled=True, version="1.9.0"),
            dict(name="claude", enabled=False, version="1.2.3"),
            dict(name="vibe", enabled=True, version=None),
            dict(name="opencode", enabled=True, version="2.2.2"),
            dict(name="gemini", enabled=True, version="1.2.3"),
            dict(name="chatgpt", enabled=True, version="1:2.0~test1-1"),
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
        self.assertEqual(set(request["agents"]), set(config.CLI_AGENTS))
        self.assertEqual(set(request["apps"]), {"chatgpt", "claude-desktop"})
        self.assertEqual([r["update_available"] for r in rows], [True, True, None, False, None, True, False])
        self.assertIsNone(rows[4]["latest"])

    def test_check_one_uninstalled_tool_never_starts_or_updates_the_vm(self):
        self.cfg["agents"]["chatgpt"] = False
        with patch.object(config, "load", return_value=self.cfg), \
                patch.object(cli.machines, "inspect", return_value={"state": "running"}) as inspect, \
                patch.object(remote, "start") as start, patch.object(remote, "agents") as install, \
                patch.object(subprocess, "check_output", side_effect=['{"chatgpt":null}', '{"chatgpt":"26.1"}']) as ssh, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["update", "--check", "chatgpt", "--json", "-m", "lab"])
            self.assertEqual(json.loads(out.getvalue()), [
                dict(name="chatgpt", installed=False, enabled=False, version=None, latest="26.1", update_available=None)])
            self.assertTrue(ssh.call_args_list[0].args[0][-1].endswith("bash /dev/stdin chatgpt"))
            request = json.loads(shlex.split(ssh.call_args.args[0][-1])[-1])
            self.assertEqual(set(request["apps"]), {"chatgpt"})
            self.assertFalse(request["agents"])
            inspect.return_value = {"state": "shut off"}
            with self.assertRaises(RuntimeError):
                cli.main(["-m", "lab", "update", "--check"])
            self.assertEqual(ssh.call_count, 2)
            start.assert_not_called()
            install.assert_not_called()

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
