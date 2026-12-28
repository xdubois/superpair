"""Offline checks of the scripts sent to Ubuntu. No libvirt, credentials or VM."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


GUEST = Path(__file__).resolve().parents[1] / "guest"


class GuestScripts(unittest.TestCase):
    def test_shell_syntax(self):
        for script in GUEST.glob("*.sh"):
            with self.subTest(script=script):
                subprocess.run(["bash", "-n", script], check=True)
        source = (GUEST / "check-3d.sh").read_text().split("<<'PY'\n")[1].split("\nPY")[0]
        compile(source, "EGL test", "exec")

    def parse(self, csv):
        return subprocess.run(["bash", "-euc", """
            source "$1"
            parse_agents "$2"
            for key in "${!AGENTS[@]}"; do echo "$key=${AGENTS[$key]}"; done
            """, "parse", GUEST / "agent-list.sh", csv], capture_output=True, text=True)

    def test_names_and_versions(self):
        for value in ["none", "codex", "claude=latest,vibe,opencode=2.6.7"]:
            with self.subTest(value=value):
                result = self.parse(value)
                self.assertEqual(0, result.returncode, result.stderr)
                expected = [] if value == "none" else [
                    item if "=" in item else item + "=latest" for item in value.split(",")]
                self.assertCountEqual(expected, result.stdout.splitlines())

    def test_no_arbitrary_commands_or_registries(self):
        for value in ["", "vibe,vibe", "codex,", ",claude", "none,vibe", "npm:pkg",
                      "codex=1.0", "codex=1.0.0;id", "vibe\nother", "opencode=../dev",
                      "codex=$(id)", "vibe --index x", "other", "codex,,opencode"]:
            with self.subTest(value=value):
                self.assertEqual(self.parse(value).returncode, 64)

    def test_marker_required_before_changes(self):
        for name in ("network", "apps", "desktop", "system", "tools", "post-install", "path", "agents"):
            with self.subTest(name=name):
                script = (GUEST / f"{name}.sh").read_text()
                first = next(line for line in script.splitlines()
                             if line.strip() and not line.startswith(("#", "set ")))
                self.assertIn("-f /etc/aibox-guest", first)
                self.assertIn("-b /dev/vda", first)

    def test_timer_and_privilege_boundary(self):
        script = (GUEST / "post-install.sh").read_text()
        self.assertIn("Persistent=true", script)
        self.assertIn("runuser -u dev -- /usr/bin/env -i", script)
        self.assertIn("systemctl disable --now aibox-update.timer", script)
        for command in ("npm install", "tool install", "sudo -u", "systemctl reboot"):
            self.assertNotIn(command, script)

    @unittest.skipIf(os.geteuid() == 0, "Agent hooks intentionally refuse root")
    def test_inventory_does_not_forward_cli_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / ".local/bin/codex"
            binary.parent.mkdir(parents=True)
            binary.write_text('#!/bin/bash\necho \'codex-cli 2.12.5 "$(id)"\'\n')
            binary.chmod(0o755)
            # Exercise the formatter in a temporary HOME unrelated to the guest.
            source = (GUEST / "agent-list.sh").read_text()
            source = "\n".join(line for line in source.splitlines() if "/etc/aibox-guest" not in line)
            script = Path(tmp) / "agent-list.sh"
            script.write_text(source)
            result = subprocess.check_output(["bash", script], env={"HOME": tmp}, text=True)
            self.assertEqual(json.loads(result),
                             {"codex": "2.12.5", "claude": None, "vibe": None, "opencode": None})

    @unittest.skipIf(os.geteuid() == 0, "Agent hooks intentionally refuse root")
    def test_offline_sync_preserves_disabled_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / ".local/bin/codex"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/bash\necho codex-cli 0.180.0\n")
            binary.chmod(0o755)
            source = (GUEST / "agents.sh").read_text()
            source = source[source.index('mode=$2'):]
            shell = 'set -eu\nsource "$3"\nparse_agents "$1"\n' + source
            env = {"HOME": tmp, "PATH": "/usr/bin:/bin"}
            shortcut = Path(tmp) / ".local/share/applications/ai-codex.desktop"
            for csv in ("codex=0.180.0", "none"):
                result = subprocess.run(["bash", "-ec", shell, "test", csv, "install", GUEST / "agent-list.sh"],
                                        env=env, capture_output=True, text=True)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(shortcut.exists(), csv != "none")
                self.assertTrue(binary.exists())


    @unittest.skipUnless(shutil.which("jq"), "Installer jq pour simuler les registres")
    @unittest.skipIf(os.geteuid() == 0, "Agent hooks intentionally refuse root")
    def test_registry_refresh_only_installs_new_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / ".local/bin"
            directory.mkdir(parents=True)
            uv = directory / "uv"
            uv.write_text("""#!/bin/bash
echo "${!#}" >> "$HOME/downloads"
printf '#!/bin/bash\\necho vibe 3.2.9\\n' > "$HOME/.local/bin/vibe"
chmod +x "$HOME/.local/bin/vibe"
""")
            uv.chmod(0o755)
            source = (GUEST / "agents.sh").read_text()
            shell = """
set -euo pipefail
source "$3"
parse_agents "$1"
curl() {
    case "${!#}" in
        https://registry.npmjs.org/@openai/codex/latest) echo '{"version":"0.180.0"}' ;;
        https://pypi.org/pypi/mistral-vibe/json) echo '{"info":{"version":"3.2.9"}}' ;;
        *) return 64 ;;
    esac
}
npm() {
    echo "${!#}" >> "$HOME/downloads"
    printf '#!/bin/bash\\necho codex-cli 0.180.0\\n' > "$HOME/.local/bin/codex"
    chmod +x "$HOME/.local/bin/codex"
}
""" + source[source.index('mode=$2'):]
            for action in ("install", "update"):
                result = subprocess.run(["bash", "-ec", shell, "test", "codex,vibe", action,
                                         GUEST / "agent-list.sh"], env={"HOME": tmp, "PATH": "/usr/bin:/bin"},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((Path(tmp) / "downloads").read_text().splitlines(),
                                 ["@openai/codex@0.180.0", "mistral-vibe==3.2.9"])


if __name__ == "__main__":
    unittest.main()
