"""Exercise SuperPair's public commands without launching a VM or an agent."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ai_workspace import cli, config, install, provision, remote, workspace


class SuperPair(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        self.enterContext(patch.object(config, "BASE", self.home / "config"))
        self.enterContext(patch.object(workspace, "STATE", self.home / "state"))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_first_run_uses_gui_then_shell(self):
        with patch.dict(os.environ, DISPLAY=":1"), patch.object(cli, "execute") as execute:
            cli.main([])
            self.assertEqual(execute.call_args.args[1], "gui")
            workspace.state_dir().mkdir(parents=True)
            (workspace.state_dir() / "ssh.conf").touch()
            cli.main([])
            self.assertEqual(execute.call_args.args[1], "shell")
            cli.main(["gui"])
            self.assertEqual(execute.call_args.args[1], "gui")

    def test_shell_ssh_and_admin(self):
        with patch.object(remote, "start") as start, patch.object(os, "execvp") as launch:
            for action in ([], ["shell"], ["ssh"], ["admin"]):
                cli.main(["-m", "studio", *action])
                start.assert_called_with("studio", connect=True)
                self.assertEqual(launch.call_args.args[1][-1], "ai-studio-admin" if action == ["admin"] else "ai-studio")

    def test_new_selects_machine_only_after_setup(self):
        with patch.object(provision, "create") as create, patch.object(remote, "start"), \
                patch.object(remote, "setup") as setup, patch.object(install, "launcher"), \
                patch.object(install, "install_ssh"):
            cli.main(["new", "studio", "--agents", "codex", "--updates", "off"])
            cfg = config.load("studio")
            self.assertFalse(cfg["security"]["dev_sudo"])
            self.assertEqual(remote.selected(cfg), ("codex", []))
            self.assertEqual(remote.frequency(cfg), "off")
            self.assertEqual(config.active_name(), "studio")
            create.assert_called_once_with(cfg)
            setup.assert_called_once_with(cfg)
            with self.assertRaises(ValueError):
                cli.main(["new", "studio"])
            create.assert_called_once()
            setup.side_effect = RuntimeError("installation failed")
            with self.assertRaises(RuntimeError):
                cli.main(["-m", "test", "new"])
            self.assertEqual(config.active_name(), "studio")
            cli.main(["use", "test"])
            cli.main(["list"])
            self.assertIn("* test", self.output.getvalue())

    def test_new_defaults_and_list_hide_the_unconfigured_template(self):
        with patch.object(provision, "create") as create, patch.object(cli, "finish_setup") as setup:
            cli.main(["new"])
            cfg = config.load("studio")
            self.assertEqual(cfg["resources"], dict(cpu=4, memory=8, disk=40))
            self.assertTrue(all(cfg["agents"].values()))
            create.assert_called_once_with(cfg)
            setup.assert_called_once_with(cfg)
            self.assertEqual(config.active_name(), "studio")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                cli.main(["list"])
            self.assertEqual(out.getvalue(), "* studio\n")

    def test_new_and_init_support_software_rendering(self):
        with patch.object(provision, "create") as create, patch.object(cli, "finish_setup"):
            cli.main(["new", "--no-3d"])
            self.assertEqual(create.call_args.args[0]["graphics"], dict(acceleration=False, gpu="auto"))
        cli.main(["-m", "lab", "init", "--no-3d"])
        self.assertFalse(config.load("lab")["graphics"]["acceleration"])
        for mode, active in (("auto", True), ("software", False), ("power-save", True)):
            cli.main(["-m", "lab", "gpu", "set", mode])
            self.assertEqual(config.load("lab")["graphics"]["acceleration"], active)
        self.assertEqual(config.load("lab")["graphics"]["gpu"], "power-save")

    def test_help_keeps_advanced_actions_discoverable(self):
        for flag, advanced in (("--help", False), ("--help-all", True)):
            with contextlib.redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as exit:
                cli.arguments([flag])
            self.assertEqual(exit.exception.code, 0)
            self.assertIn("shell (ssh)", output.getvalue())
            self.assertEqual("bootstrap" in output.getvalue(), advanced)
            self.assertEqual("history" in output.getvalue(), advanced)

    def test_guest_argv_is_literal_even_with_ssh_and_bash(self):
        work = self.home / "demo's folder"
        work.mkdir()
        literal = ["two words", "'", "; pwd", "$(id)", "$HOME", "--", "-m", "--help", "", "one\ntwo"]
        with patch.object(remote, "start") as start, patch.object(os, "execvp") as launch:
            cli.main(["-m", "demo", "run", "-C", str(work), "--", "printf", "%s\\n", *literal])
        start.assert_called_once_with("demo", connect=True)
        command = launch.call_args.args[1]
        self.assertEqual(command[-2], "ai-demo")
        result = subprocess.check_output(["bash", "-c", command[-1]], text=True)
        self.assertEqual(result, "".join(value + "\n" for value in literal))
        self.assertNotIn("two words", workspace.log_path("demo").read_text())
        self.assertNotIn("folder", workspace.log_path("demo").read_text())

    def test_run_uses_tty_only_when_interactive(self):
        with patch.object(remote, "start"), patch.object(os, "execvp") as launch:
            for stdin, stdout in ((True, True), (True, False), (False, True), (False, False)):
                with patch("sys.stdin.isatty", return_value=stdin), patch("sys.stdout.isatty", return_value=stdout):
                    cli.main(["run", "codex", "--version"])
                    self.assertEqual(launch.call_args.args[1][-3:],
                                     ["-t" if stdin and stdout else "-T", "ai", "exec -- codex --version"])

    def test_start_probe_leaves_pipeline_input_alone(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as probe:
            workspace.wait_ssh("demo")
            self.assertEqual(probe.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_invalid_arguments_do_not_start_a_vm(self):
        with contextlib.redirect_stderr(io.StringIO()), patch.object(remote, "start") as start:
            for args in (["run"], ["run", "--"], ["run", ""], ["-m", "one", "new", "two"]):
                with self.assertRaises(SystemExit):
                    cli.main(args)
            start.assert_not_called()

    def test_shortcuts_do_not_clobber_a_command(self):
        folder = self.home / ".local/bin"
        folder.mkdir(parents=True)
        (folder / "superpair").write_text("unrelated")
        with self.assertRaises(RuntimeError):
            install.launcher()
        self.assertEqual((folder / "superpair").read_text(), "unrelated")
        self.assertFalse((folder / "spair").exists())
        (folder / "superpair").unlink()
        with patch("subprocess.run"):
            install.launcher()
            install.launcher()
        for name in ("spair", "superpair"):
            self.assertEqual((folder / name).resolve(), workspace.ROOT / "ai")
