"""Exercise both CLI reports without libvirt, an SSH connection or personal data."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ai_workspace import activity, cli, config, diagnostics, graphics, machines, remote
from ai_workspace import workspace as ws


class Diagnostics(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "BASE", root / "config"))
        self.enterContext(patch.object(ws, "STATE", root / "state"))
        self.enterContext(patch.object(graphics, "candidates", return_value=[{"label": "GPU"}]))
        self.virsh = self.enterContext(patch.object(ws, "virsh", return_value=ws.NAME))
        self.current = dict(state="running", accel3d=True, dev_sudo=False)
        self.inspect = self.enterContext(patch.object(machines, "inspect", return_value=self.current))
        self.enterContext(patch.object(machines, "diff", return_value={}))
        self.ssh = self.enterContext(patch.object(diagnostics, "_ssh"))
        self.start = self.enterContext(patch.object(remote, "start"))
        self.entry = cli.main

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            code = self.entry([*args, "--json"])
        data = json.loads(output.getvalue())
        self.assertEqual(code, int(not data["ok"]))
        return data

    def keys(self):
        return {item["id"]: item["status"] for item in self.invoke("doctor")["checks"]}

    def keys_on_disk(self):
        ws.state_dir().mkdir(parents=True)
        for item in ("ssh.conf", "known_hosts", "superpair", "ops"):
            (ws.state_dir() / item).touch(mode=0o600)

    def test_software_rendering_is_healthy_without_a_gpu(self):
        with patch.object(graphics, "candidates", return_value=[]):
            self.current["accel3d"] = False
            checks = self.keys()
            self.assertEqual(checks["gpu"], "ok")
            self.assertEqual(checks["3d"], "skip")

    def test_remedies_always_target_the_machine_being_diagnosed(self):
        self.virsh.return_value = "lab"
        config.save(config.from_template(name="lab"))

        def details():
            return {c["id"]: c["detail"] for c in self.invoke("-m", "lab", "doctor")["checks"]}

        self.assertIn("spair -m lab paths", details()["credentials"])
        state = ws.state_dir("lab")
        state.mkdir(parents=True)
        for item in ("ssh.conf", "known_hosts", "superpair", "ops", "pending-install"):
            (state / item).touch(mode=0o600)
        self.ssh.return_value = "connected\n"
        self.assertIn("spair -m lab setup", details()["setup"])
        self.assertIn("spair -m lab install", details()["pending"])
        self.ssh.return_value += "setup\n"
        self.assertIn("spair -m lab agents sync", details()["agents"])
        self.start.assert_not_called()

    def test_stopped_machine_never_starts(self):
        self.current["state"] = "shut off"
        self.keys_on_disk()
        self.assertEqual(self.keys()["guest"], "skip")
        self.start.assert_not_called()
        self.ssh.assert_not_called()

    def test_setup_lock_distinguishes_a_live_install_from_an_interruption(self):
        self.keys_on_disk()
        (ws.state_dir() / "pending-setup").touch()
        self.ssh.return_value = "connected\nsetup\n"
        with self.assertRaises(KeyboardInterrupt), activity.operation(ws.NAME, "bootstrap"):
            activity.stage("Downloading", "image")
            self.assertEqual(activity.current_installation(ws.NAME), (2, 12, "Downloading"))
            self.assertIsNone(activity.current_installation("other"))
            with self.assertRaises(RuntimeError), activity.operation(ws.NAME, "agents", "sync"):
                self.fail("should not run in parallel")
            checks = self.keys()
            self.assertEqual(checks["installing"], "running")
            self.assertEqual(checks["guest"], "skip")
            self.assertNotIn("pending", checks)
            self.assertNotIn("agents", checks)
            self.ssh.assert_not_called()
            raise KeyboardInterrupt
        self.assertIsNone(activity.current_installation(ws.NAME))
        self.assertEqual(self.keys()["pending"], "warning")

    def test_bootstrap_never_creates_guest_state_and_does_not_follow_a_symlink(self):
        with activity.operation(ws.NAME, "bootstrap"):
            self.assertFalse(ws.state_dir().exists())
        file = activity.path("other").with_suffix(".setup")
        target = file.parent / "untouched"
        target.write_text("other")
        file.symlink_to(target)
        with self.assertRaises(OSError), activity.operation("other", "setup"):
            self.fail("unsafe activity file")
        self.assertEqual(target.read_text(), "other")
        self.assertIsNone(activity.current_installation("other"))

    def test_only_selected_guest_agent_markers_enter_setup_progress(self):
        script = ("print('private guest output'); print('::superpair-agent::codex'); "
                  "print('::superpair-agent::claude'); print('::superpair-agent::private'); exit(6)")
        with activity.operation(ws.NAME, "setup"), redirect_stdout(io.StringIO()), \
                patch.object(remote, "command", return_value=[sys.executable, "-c", script]):
            with self.assertRaises(subprocess.CalledProcessError):
                remote.run(ws.NAME, "bash", remote.LIB + "/post-install.sh", "codex", "weekly",
                           "install", "chatgpt", admin=True)
            self.assertIn("Codex CLI", activity.current_installation(ws.NAME)[2])
            log = activity.path(ws.NAME).read_text()
            self.assertIn("ChatGPT Desktop", log)
            self.assertNotIn("Claude Code", log)
            self.assertNotIn("private", log)

    def test_fresh_host_vs_missing_machine(self):
        self.virsh.return_value = ""
        self.assertEqual(self.keys()["domain"], "skip")
        self.keys_on_disk()
        self.assertEqual(self.keys()["domain"], "error")
        self.inspect.assert_not_called()
        self.ssh.assert_not_called()

    def test_libvirt_and_settings_can_fail_independently(self):
        self.virsh.side_effect = RuntimeError("unavailable")
        config.write_private(config.path(), "broken: [")
        results = self.keys()
        self.assertEqual((results["config"], results["libvirt"]), ("error", "error"))
        self.ssh.assert_not_called()

    def test_foreign_domain_or_inconsistent_policy_is_rejected(self):
        self.keys_on_disk()
        self.current["dev_sudo"] = True
        self.assertEqual(self.keys()["definition"], "error")
        self.inspect.side_effect = RuntimeError("foreign")
        self.assertEqual(self.keys()["definition"], "error")
        self.ssh.assert_not_called()

    def test_guest_and_agent_checks_without_credentials_or_admin(self):
        self.keys_on_disk()
        self.ssh.return_value = "connected\nsetup\ndesktop\ndisk=12345\ncodex\nclaude\nvibe\nopencode\n"
        checks = self.keys()
        self.assertEqual(checks["agents"], "warning")
        self.assertEqual(checks["free"], "warning")
        self.assertEqual(checks["spice"], "warning")
        self.assertIn("spice-vdagentd.socket", self.ssh.call_args.kwargs["data"])
        self.ssh.return_value += "spice\n"
        self.assertEqual(self.keys()["spice"], "ok")
        self.assertNotIn("sudo", self.ssh.call_args.args[0][-1])
        self.ssh.return_value += "agy\n"
        self.assertEqual(self.keys()["agents"], "warning")
        self.ssh.return_value += "chatgpt\nclaude-desktop\n"
        self.assertEqual(self.keys()["agents"], "warning")
        self.ssh.return_value += "antigravity-app\n"
        self.assertEqual(self.keys()["agents"], "ok")
        self.ssh.side_effect = subprocess.TimeoutExpired("ssh", 5)
        self.assertEqual(self.keys()["ssh"], "error")

    def test_only_selected_clients_are_required(self):
        self.keys_on_disk()
        cfg = config.from_template()
        cfg["agents"] = {key: key in ("codex", "claude-desktop") for key in config.AGENTS}
        config.save(cfg)
        self.ssh.return_value = "connected\nsetup\ndesktop\ncodex\nclaude-desktop\n"
        self.assertEqual(self.keys()["agents"], "ok")
        self.ssh.return_value = "connected\nsetup\ndesktop\ncodex\nclaude\n"
        self.assertEqual(self.keys()["agents"], "warning")

    def test_failed_start_is_private_and_separate_from_creation(self):
        self.start.side_effect = RuntimeError("EGL failed token=private")
        with self.assertRaises(RuntimeError):
            self.entry(["--machine", "alpha", "start"])
        self.assertFalse(ws.state_dir("alpha").exists())
        self.assertEqual(activity.path("alpha").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.invoke("logs")["lines"], [])
        log = self.invoke("--machine", "alpha", "logs", "-n", "1")["lines"]
        self.assertEqual(len(log), 1)
        self.assertIn("EGL failed", log[0])
        self.assertNotIn("private", log[0])
        self.assertFalse(self.invoke("logs", "-n", "501")["ok"])

    def test_no_arguments_secrets_or_ssh_output_logged(self):
        with activity.operation(ws.NAME, "password"):
            activity.stage("secret-not-for-log")
        self.assertFalse(activity.path(ws.NAME).exists())
        with self.assertRaises(subprocess.CalledProcessError):
            with activity.operation(ws.NAME, "setup"):
                raise subprocess.CalledProcessError(1, ["ssh", "secret-not-for-log"])
        lines = diagnostics.logs(ws.NAME, "app", 10)
        self.assertNotIn("secret-not-for-log", str(lines))
        self.assertIn("exit 1", lines[-1])
        self.assertNotIn("0123456789abcdef0123", activity.clean("0123456789abcdef0123"))

    def test_bounded_log_and_no_symlink_writes(self):
        with patch.object(activity, "LIMIT", 1024):
            for n in range(100):
                activity.record(ws.NAME, "start", str(n))
            log = activity.path(ws.NAME)
            self.assertLess(log.stat().st_size, 1150)
            self.assertTrue(activity.tail(log, 1)[0].endswith("99"))
            other = activity.path("other")
            other.symlink_to(log)
            activity.record("other", "write-attempt")
            self.assertTrue(activity.tail(log, 1)[0].endswith("99"))
            self.assertFalse(activity.tail(other, 1))

    def test_guest_logs_explicit_and_scoped(self):
        with patch.object(machines, "verify_domain"), patch.object(ws, "state", return_value="shut off"):
            self.assertFalse(self.invoke("logs", "--source", "guest")["ok"])
            self.ssh.assert_not_called()
        with patch.object(machines, "verify_domain"), patch.object(ws, "state", return_value="running"):
            self.ssh.return_value = "ignored\nboot\nfailed password=example"
            data = self.invoke("logs", "--source", "guest", "-n", "2")
            self.assertEqual(data["lines"], ["boot", "failed [redacted]"])
            self.assertIn("journalctl", self.ssh.call_args.args[0][-1])
            self.start.assert_not_called()

    def test_qemu_and_service_journal_filtering(self):
        with patch.object(machines, "verify_domain"), patch.object(activity, "tail",
                return_value=["-object secret", "qemu-system-x86_64: startup failed", "normal args"]):
            self.assertEqual(diagnostics.logs(ws.NAME, "libvirt", 5), ["qemu-system-x86_64: startup failed"])
        with patch.object(machines, "verify_domain"), patch.object(activity, "tail", side_effect=PermissionError), \
                patch.object(subprocess, "run") as run:
            run.return_value.stdout = "alpha-test error\nVM alpha stopped\nbeta started"
            self.assertEqual(diagnostics.logs("alpha", "libvirt", 5), ["VM alpha stopped"])
