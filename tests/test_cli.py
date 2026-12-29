"""Run the actual parser with an isolated home and no real VM."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from ai_workspace import cli, config, graphics, install, machines, packages, provision, remote
from guest import shares
from ai_workspace import workspace as ws


class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.dict("os.environ", HOME=tmp.name))
        self.enterContext(patch.object(config, "BASE", self.home / "config"))
        self.enterContext(patch.object(ws, "STATE", self.home / "state"))
        self.entry = cli.main

    def cli(self, *args):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            self.entry(list(args))
        return stream.getvalue()

    def test_launcher_finds_resources_from_an_unrelated_directory(self):
        link = self.home / "spair"
        link.symlink_to(ws.ROOT / "ai")
        env = {**os.environ, "XDG_CONFIG_HOME": str(self.home), "LANGUAGE": "fr"}
        env.pop("PYTHONPATH", None)
        for args, expected in [(("--version",), f"SuperPair {ws.VERSION}"),
                               (("config", "validate"), "Configuration valide")]:
            actual = subprocess.check_output([link, *args], cwd=self.home, text=True, env=env)
            self.assertEqual(actual.strip(), expected)

    def test_lists_require_saved_settings_and_explain_drafts(self):
        for prefix in ([], ["machines"]):
            self.assertEqual(self.cli(*prefix, "list"), "")
            with self.assertRaises(ValueError):
                self.cli(*prefix, "use", ws.NAME)
        self.cli("-m", "lab", "init")
        self.cli("use", "lab")
        self.assertEqual(self.cli("machines", "list"), self.cli("list"))
        self.assertEqual(self.cli("list"), "* lab\n")
        with contextlib.redirect_stdout(io.StringIO()) as out, patch.object(out, "isatty", return_value=True):
            self.entry(["list"])
            self.assertIn("* lab · ", out.getvalue())
        with patch.object(provision, "virsh", return_value=""), self.assertRaisesRegex(ValueError, "bootstrap"):
            self.cli("delete", "lab", "--dry-run")
        self.assertTrue(config.path("lab").is_file())

    def test_create_and_select(self):
        self.assertEqual(self.cli("templates"), "ubuntu-dev\n")
        self.cli("--machine", "alpha", "init", "--template", "ubuntu-dev")
        self.assertEqual(config.load("alpha")["resources"], dict(cpu=4, memory=8, disk=40))
        self.assertTrue(all(config.load("alpha")["agents"].values()))
        with self.assertRaises(ValueError):
            self.cli("--machine", "alpha", "init")
        self.cli("machines", "use", "alpha")
        self.assertEqual(self.cli("config", "path").strip(), str(config.path("alpha")))
        self.assertIn("* alpha", self.cli("machines", "list"))
        self.assertEqual(self.cli("--machine", ws.NAME, "config", "path").strip(), str(config.path()))

    def test_paths_are_available_before_installation(self):
        with patch.object(machines, "inspect") as inspect:
            paths = json.loads(self.cli("--machine", "labo", "paths"))
            inspect.assert_not_called()
        self.assertEqual(paths["disk"], "/var/lib/libvirt/images/labo/system.qcow2")
        self.assertEqual(paths["state"], str(ws.state_dir("labo")))
        self.assertFalse(ws.state_dir("labo").exists())

    def test_dev_sudo_is_explicit_and_limited_to_new_machines(self):
        self.cli("init")
        self.assertIs(config.load()["security"]["dev_sudo"], False)
        with self.assertRaises(ValueError):
            self.cli("init", "--dev-sudo")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.cli("--machine", "labo", "init", "--dev")
        self.cli("--machine", "labo", "init", "--dev-sudo")
        self.assertIs(config.load("labo")["security"]["dev_sudo"], True)
        self.assertIs(config.load()["security"]["dev_sudo"], False)

    def test_check_passes_expected_guest_access(self):
        cfg = config.from_template()
        for flag, access in ((False, "standard"), (True, "sudo")):
            cfg["security"]["dev_sudo"] = flag
            xml = graphics.enable(ws.domain_xml(cfg), "/dev/dri/renderD128")
            with self.subTest(flag=flag), patch.object(remote, "run") as run, \
                    patch.object(ws, "virsh", return_value=xml):
                remote.check(cfg)
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args_list[0].kwargs["data"], (ws.ROOT / "guest/check-3d.sh").read_bytes())
                self.assertEqual(run.call_args.args,
                                 (ws.NAME, "bash", "-se", "--", ",".join(config.CLI_AGENTS),
                                  access, "chatgpt", "claude-desktop", "antigravity-app"))
                self.assertFalse(run.call_args.kwargs.get("admin"))

    def test_check_software_mode_still_checks_guest_and_tools(self):
        cfg = config.load()
        with patch.object(remote, "run") as run, patch.object(ws, "virsh", return_value=ws.domain_xml(cfg)):
            remote.check(cfg)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs["data"], (ws.ROOT / "guest/check.sh").read_bytes())

    def test_customize_ubuntu_dev(self):
        for name, selection, schedule in (("empty", "none", "off"), ("pair", "claude,vibe", "daily")):
            with self.subTest(name=name):
                self.cli("--machine", name, "init", "--agents", selection, "--updates", schedule)
                cfg = config.load(name)
                self.assertEqual(remote.selected(cfg), (selection, []))
                self.assertEqual(remote.frequency(cfg), schedule)
                self.assertEqual(cfg["graphics"]["gpu"], "auto")
                self.assertEqual(cfg["resources"], dict(cpu=4, memory=8, disk=40))
                with patch.object(remote, "deploy"), patch.object(remote, "run") as run:
                    remote.agents(cfg, "install")
                    run.assert_called_once_with(name, "bash", remote.LIB + "/post-install.sh",
                                                selection, schedule, "install", admin=True)
        self.assertTrue(all(config.load()["agents"].values()))

    def test_cli_and_desktop_selections_are_independent(self):
        for name, selection, cli, apps in [
            ("cli", "codex,claude", "codex,claude", []),
            ("desktop", "chatgpt,claude-desktop", "none", ["chatgpt", "claude-desktop"]),
            ("mixed", "claude-desktop,codex", "codex", ["claude-desktop"]),
            ("google-app", "antigravity-app", "none", ["antigravity-app"]),
            ("google-cli", "gemini", "gemini", []),
            ("google-both", "gemini,antigravity-app", "gemini", ["antigravity-app"]),
        ]:
            with self.subTest(name=name), patch.object(remote, "deploy"), patch.object(remote, "sync_shares"), \
                    patch.object(remote, "run") as run:
                self.cli("--machine", name, "init", "--agents", selection)
                cfg = config.load(name)
                self.assertEqual(remote.selected(cfg), (cli, apps))
                with contextlib.redirect_stdout(io.StringIO()), patch.object(ws, "virsh", return_value=ws.domain_xml(cfg)):
                    remote.setup(cfg)
                run.assert_any_call(name, "bash", remote.LIB + "/post-install.sh", cli, "weekly",
                                    "install", *apps, admin=True)
                self.assertEqual(run.call_args.args, (name, "bash", "-se", "--", cli, "standard", *apps))

    def test_targeted_updates_never_update_the_other_client(self):
        cfg = config.from_template()
        with patch.object(remote, "deploy"), patch.object(remote, "run") as run:
            for app in config.DESKTOP_APPS:
                remote.agents(cfg, "update", app)
                run.assert_called_once_with(ws.NAME, "bash", remote.LIB + "/post-install.sh",
                                            "none", "weekly", "update", app, admin=True)
                run.reset_mock()
            remote.agents(cfg, "update", "codex")
            run.assert_called_once_with(ws.NAME, "bash", remote.LIB + "/post-install.sh",
                                        "codex", "weekly", "update", admin=True)
            cfg["agents"]["chatgpt"] = False
            with self.assertRaises(ValueError):
                remote.agents(cfg, "update", "chatgpt")

    def test_reject_bad_agent_selection_without_saving(self):
        for selection in ("", "none,claude", "opencode,", "codex,codex", "unknown"):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                self.cli("init", "--agents", selection)
        self.assertFalse(config.path().exists())

    def test_new_only_cannot_reinstall_an_existing_machine(self):
        config.save(config.load())
        with patch.object(machines, "inspect", return_value={"state": "running"}), \
                patch.object(provision, "preflight", side_effect=RuntimeError("duplicate")) as preflight, \
                patch.object(remote, "start") as start, patch.object(remote, "setup") as setup:
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                self.cli("bootstrap", "--new-only")
            preflight.assert_called_once()
            start.assert_not_called()
            setup.assert_not_called()

    def test_bootstrap_runs_twice_without_recreating(self):
        with patch.object(machines, "inspect", side_effect=[{"state": "missing"}, {"state": "running"}]), \
                patch.object(provision, "create") as create, patch.object(remote, "start"), \
                patch.object(remote, "setup") as setup, patch.object(install, "launcher"), \
                patch.object(install, "install_ssh") as ssh:
            self.cli("bootstrap")
            self.cli("bootstrap")
        create.assert_called_once_with(config.load())
        self.assertEqual(setup.call_count, 2)
        self.assertEqual(ssh.call_count, 2)
        self.assertTrue(config.path().exists())
        self.assertEqual(config.load()["resources"]["disk"], 40)

    def test_invalid_edit_retains_settings(self):
        path = config.save(config.load())
        original = path.read_bytes()

        def wrong(args, **kwargs):
            Path(args[-1]).write_text("name: different")

        with patch("subprocess.run", side_effect=wrong), self.assertRaises(ValueError):
            self.cli("config", "edit")
        self.assertEqual(original, path.read_bytes())

    def test_recovery_tracks_the_last_incomplete_stage(self):
        state = ws.state_dir()
        state.mkdir(parents=True)
        self.assertEqual(ws.pending_step(ws.NAME, "missing"), "partial")
        self.assertIsNone(ws.pending_step(ws.NAME, "running"))
        with patch.object(remote, "start"), patch.object(remote, "setup", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                cli.finish_setup(config.load())
        self.assertEqual(ws.pending_step(ws.NAME, "running"), "setup")
        with patch.object(remote, "start"), patch.object(remote, "setup"):
            self.cli("setup")
        self.assertEqual(ws.pending_step(ws.NAME, "running"), "install")
        (state / "known_hosts").touch()
        with patch.object(install, "launcher"), patch.object(install, "install_ssh"):
            self.cli("install")
        self.assertIsNone(ws.pending_step(ws.NAME, "running"))
        with patch.object(remote, "start", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.cli("agents", "sync")
        self.assertEqual(ws.pending_step(ws.NAME, "running"), "sync")
        with patch.object(remote, "start"), patch.object(remote, "agents"):
            self.cli("agents", "sync")
        self.assertIsNone(ws.pending_step(ws.NAME, "running"))

    def test_inventory_is_read_only(self):
        info = {k: None for k in config.AGENTS}
        info["codex"] = "1.2.3"
        info["opencode"] = False
        info.update({"chatgpt": "26.1218.102019", "antigravity-app": "2.43.1"})
        with patch.object(remote, "start") as start, patch.object(machines, "inspect",
                side_effect=[{"state": "running"}, {"state": "shut off"}]), \
                patch("subprocess.check_output", return_value=json.dumps(info)):
            rows = json.loads(self.cli("agents", "list", "--json"))
            self.assertEqual(rows[0]["version"], "1.2.3")
            self.assertEqual([row["name"] for row in rows], list(config.AGENTS))
            for row in rows:
                version = info[row["name"]]
                self.assertEqual(row["version"], version or None)
                self.assertEqual(row["installed"], version is not None)
            with self.assertRaises(RuntimeError):
                self.cli("agents", "list", "--json")
            start.assert_not_called()

    def test_apply_pending_and_retry(self):
        ws.state_dir().mkdir(parents=True)
        (ws.state_dir() / "ssh.conf").touch()
        changes = {"resources.disk": [20, 40], "shared_folders": [[], [{}]]}
        with patch.object(machines, "apply", return_value=changes), patch.object(graphics, "ensure"), \
                patch.object(machines, "verify_domain"):
            self.cli("config", "apply")
        self.assertTrue((ws.state_dir() / "grow").exists())
        with patch.object(ws, "start"), patch.object(ws, "wait_ssh"), patch.object(remote, "deploy"), \
                patch.object(remote, "run") as run, patch.object(remote, "sync_shares",
                    side_effect=[RuntimeError("mount failed"), None]) as mount:
            with self.assertRaises(RuntimeError):
                self.cli("start")
            self.assertFalse((ws.state_dir() / "grow").exists())
            self.assertTrue((ws.state_dir() / "shares").is_file())
            self.cli("start")
            self.assertFalse((ws.state_dir() / "shares").exists())
            run.assert_called_once_with(ws.NAME, "bash", remote.LIB + "/grow.sh", admin=True)
            self.assertEqual(mount.call_count, 2)

    def test_snapshot_note_is_local(self):
        with patch.object(machines, "snapshot_list", return_value=["a", "b"]):
            self.cli("snapshot", "note", "a", "Point testé")
            self.assertEqual(self.cli("snapshot", "list"), "a  ·  Point testé\nb\n")
            with self.assertRaises(ValueError):
                self.cli("snapshot", "note", "..", "test")
            with self.assertRaises(ValueError):
                self.cli("snapshot", "note", "c", "test")

    def test_no_password_in_pipe(self):
        with self.assertRaises(RuntimeError):
            self.cli("password")

    def test_exact_confirmation_is_required_by_the_parser(self):
        for command in (("snapshot", "restore", "base"), ("snapshot", "delete", "base"),
                        ("history", "import", "conversations.zip")):
            for args in ([], ["--y"], ["--ye"]):
                with self.subTest(command=command, args=args), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as exc:
                        cli.arguments([*command, *args])
                    self.assertEqual(exc.exception.code, 2)
            self.assertTrue(cli.arguments([*command, "--yes"]).yes)

    def test_creation_sharing_options_are_independent(self):
        for i, options in enumerate(([], ["--no-clipboard"], ["--no-file-transfer"],
                                     ["--no-clipboard", "--no-file-transfer"])):
            name = f"vm{i}"
            self.cli("-m", name, "init", *options)
            self.assertEqual(config.load(name)["security"], {
                "clipboard": "--no-clipboard" not in options,
                "file_transfer": "--no-file-transfer" not in options,
                "dev_sudo": False})
        with patch.object(provision, "create") as create, patch.object(cli, "finish_setup"):
            self.cli("new", "private", "--no-clipboard", "--no-file-transfer")
        self.assertEqual(create.call_args.args[0]["security"],
                         {"clipboard": False, "file_transfer": False, "dev_sudo": False})

    def test_stop_does_not_report_success_for_a_paused_vm(self):
        with patch.object(machines, "verify_domain"), patch.object(ws, "virsh") as virsh, \
                patch.object(ws, "state", side_effect=["paused", "shut off", "running"]):
            with self.assertRaisesRegex(RuntimeError, "spair -m lab start"):
                self.cli("-m", "lab", "stop")
            self.assertIn("lab", self.cli("-m", "lab", "stop"))
            virsh.assert_not_called()
            self.assertIn("spair -m lab status", self.cli("-m", "lab", "stop"))
            virsh.assert_called_once_with("shutdown", "lab")

    def test_delete_cli_requires_confirmation(self):
        with patch.object(machines, "snapshot_delete", return_value="OK") as delete:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.cli("snapshot", "delete", "example")
            delete.assert_not_called()
            self.assertEqual(self.cli("snapshot", "delete", "example", "--yes"), "OK\n")
            delete.assert_called_once_with(ws.NAME, "example", confirm=True)

    def test_agents_schedule_and_selection(self):
        cfg = config.from_template()
        cfg["agents"] = {key: key == "codex" for key in config.AGENTS}
        cfg["updates"]["enabled"] = False
        with patch.object(remote, "deploy"), patch.object(remote, "run") as run:
            remote.agents(cfg, "install")
            run.assert_called_once_with(ws.NAME, "bash", remote.LIB + "/post-install.sh",
                                        "codex", "off", "install", admin=True)
            with self.assertRaises(ValueError):
                remote.agents(cfg, "update", "vibe")

    def test_guest_payload(self):
        with tarfile.open(fileobj=io.BytesIO(remote.bundle())) as archive:
            names = archive.getnames()
            self.assertTrue({"network.sh", "grow.sh", "shares.py", "post-install.sh", "sources.py"}.issubset(names))
            self.assertEqual(json.load(archive.extractfile("packages.json")), packages.load())
            names.remove("packages.json")
            self.assertTrue(all("/" not in n and n.endswith((".sh", ".py")) for n in names))
            self.assertTrue(all(f.isfile() and f.mode == 0o644 for f in archive))

    def test_managed_mount_rows(self):
        fstab = "LABEL=cloudimg-rootfs / ext4 defaults 0 1\n"
        row = shares.entries([{"tag": "docs", "readonly": True}])["docs"]
        self.assertEqual(row, "docs /mnt/docs virtiofs ro,nofail,nosuid,nodev 0 0\n")
        self.assertEqual(shares.split(fstab + shares.BEGIN + row + shares.END), (fstab, row, ""))
        with self.assertRaises(ValueError):
            shares.entries([{"tag": "..", "readonly": True}])
        with self.assertRaises(ValueError):
            shares.split(fstab + shares.BEGIN)
