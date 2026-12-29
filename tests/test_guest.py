"""Offline checks of the scripts sent to Ubuntu. No libvirt, credentials or VM."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from ai_workspace import packages


GUEST = Path(__file__).resolve().parents[1] / "guest"


class GuestScripts(unittest.TestCase):
    def setUp(self):
        self.catalog = Path(self.enterContext(tempfile.TemporaryDirectory())) / "packages.json"
        self.catalog.write_text(json.dumps(packages.load()))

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
        for value in ["none", "codex", "claude=latest,vibe,opencode=2.6.7,gemini"]:
            with self.subTest(value=value):
                result = self.parse(value)
                self.assertEqual(0, result.returncode, result.stderr)
                expected = [] if value == "none" else [
                    item if "=" in item else item + "=latest" for item in value.split(",")]
                self.assertCountEqual(expected, result.stdout.splitlines())

    def test_no_arbitrary_commands_or_registries(self):
        for value in ["", "vibe,vibe", "codex,", ",claude", "none,vibe", "npm:pkg",
                      "codex=1.0", "codex=1.0.0;id", "vibe\nother", "opencode=../dev",
                      "codex=$(id)", "vibe --index x", "other", "codex,,opencode",
                      "gemini=../agy", "agy", "gemini,gemini", "chatgpt", "claude-desktop", "antigravity-app"]:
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

    def test_first_desktop_starts_sharing_and_uses_installed_editor(self):
        script = (GUEST / "desktop.sh").read_text()
        greeter = script.index("systemctl start gdm")
        self.assertLess(script.index("systemctl start spice-vdagentd.socket"), greeter)
        user = "systemctl --user --machine=superpair@.host "
        keyring = script.index(user + "start gnome-keyring-daemon.socket")
        self.assertLess(script.index(user + "daemon-reload"), keyring)
        self.assertLess(keyring, greeter)
        start = script.index("editor=")
        end = script.index("# The development account", start)
        favorites = script.split("<<KEYBOARD\n", 1)[1].split("\nKEYBOARD", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            probe = script[start:end].replace("/usr/share/applications", '"$1"')
            probe += "cat <<KEYBOARD\n" + favorites + "\nKEYBOARD\n"
            for launcher in (None, "code.desktop", "com.microsoft.VSCode.desktop"):
                if launcher:
                    (Path(tmp) / launcher).write_text("[Desktop Entry]\n")
                result = subprocess.run(["bash", "-euc", probe, "probe", tmp], capture_output=True, text=True)
                if launcher:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f"'{launcher}'", result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)

    def test_timer_and_privilege_boundary(self):
        script = (GUEST / "post-install.sh").read_text()
        self.assertIn("Persistent=true", script)
        self.assertIn("runuser -u superpair -- /usr/bin/env -i", script)
        self.assertIn('as_dev /usr/bin/python3 -I "$lib/sources.py" update-rust', script)
        self.assertIn("systemctl disable --now aibox-update.timer", script)
        for command in ("npm install", "tool install", "sudo -u", "systemctl reboot"):
            self.assertNotIn(command, script)

    def test_ssh_hook_precedes_early_return_and_clears_node_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".local/bin").mkdir(parents=True)
            (home / ".cargo/bin").mkdir(parents=True)
            (home / ".bashrc").write_text("return\n")
            for name, body in {
                ".local/bin/fnm": """case "$1" in
    env) echo 'export PATH="$HOME/selected:$PATH"' ;;
    use) ln -sfn "$HOME/$2" "$HOME/selected" ;;
    *) exit 1 ;;
esac""",
                ".cargo/bin/example": "echo cargo",
                "system/node": "echo system",
                "lts/node": "echo lts",
            }.items():
                binary = home / name
                binary.parent.mkdir(exist_ok=True)
                binary.write_text("#!/bin/bash\n" + body + "\n")
                binary.chmod(0o755)
            env = {"HOME": tmp, "PATH": f"{tmp}/system:/usr/bin:/bin"}
            setup = (GUEST / "path.sh").read_text().split("|| exit 64\n", 1)[1]
            setup = setup.replace("/usr/local/lib/aibox/bashrc.sh", '"$1"')
            for _ in range(2):
                subprocess.run(["bash", "-euc", setup, "setup", GUEST / "bashrc.sh"], env=env, check=True)
            self.assertEqual((home / ".bashrc").read_text().count("source "), 1)
            output = subprocess.check_output(["bash", "-euc", """
                source "$HOME/.bashrc"
                example
                node
                fnm use lts
                node
                fnm use system
                node
                if fnm invalid; then exit 1; fi
            """, "ssh", GUEST / "bashrc.sh"], env=env, text=True)
            self.assertEqual(output, "cargo\nsystem\nlts\nsystem\n")

    @unittest.skipIf(os.geteuid() == 0, "Agent hooks intentionally refuse root")
    def test_inventory_does_not_forward_cli_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / ".local/bin/codex"
            binary.parent.mkdir(parents=True)
            binary.write_text('#!/bin/bash\necho \'codex-cli 2.12.5 "$(id)"\'\n')
            binary.chmod(0o755)
            unknown = binary.with_name("opencode")
            unknown.write_text("#!/bin/bash\necho unknown\n")
            unknown.chmod(0o755)
            agy = binary.with_name("agy")
            agy.write_text("#!/bin/bash\necho 1.6.4\n")
            agy.chmod(0o755)
            # Exercise the formatter in a temporary HOME unrelated to the guest.
            source = (GUEST / "agent-list.sh").read_text()
            source = "\n".join(line for line in source.splitlines() if "/etc/aibox-guest" not in line)
            script = Path(tmp) / "agent-list.sh"
            script.write_text("dpkg-query() { echo 'installed 26.1.2-1'; }\n" +
                              source.replace("/usr/bin/$package", "$HOME/bin/$package")
                              .replace("/usr/share/applications/$launcher", "$HOME/apps/$launcher"))
            (Path(tmp) / "bin").mkdir()
            (Path(tmp) / "apps").mkdir()
            for package in ("chatgpt", "claude-desktop", "antigravity-app"):
                (Path(tmp) / "bin" / package).symlink_to("/usr/bin/false")
            (Path(tmp) / "apps/chatgpt.desktop").write_text("[Desktop Entry]\n")
            (Path(tmp) / "apps/antigravity-app.desktop").write_text("[Desktop Entry]\n")
            result = subprocess.check_output(["bash", script], env={"HOME": tmp}, text=True)
            self.assertEqual(json.loads(result),
                             {"codex": "2.12.5", "claude": None, "vibe": None,
                              "opencode": False, "gemini": "1.6.4", "chatgpt": "26.1.2-1",
                              "claude-desktop": None, "antigravity-app": "26.1.2-1"})
            result = subprocess.check_output(["bash", script, "chatgpt"], env={"HOME": tmp}, text=True)
            self.assertEqual(json.loads(result), {"chatgpt": "26.1.2-1"})

    @unittest.skipUnless(shutil.which("jq"), "Install jq to simulate Google's release manifest")
    @unittest.skipIf(os.geteuid() == 0, "Agent hooks intentionally refuse root")
    def test_antigravity_sync_updates_and_rejects_bad_downloads(self):
        source = (GUEST / "agents.sh").read_text()
        shell = """
set -euo pipefail
source "$3"
parse_agents "$1"
catalog="$4"
curl() {
    while [[ "$1" != -o ]]; do shift; done
    case "$3" in
        https://antigravity-cli-auto-updater-*.run.app/manifests/linux_amd64.json)
            cp "$HOME/manifest.json" "$2" ;;
        *)
            echo "$3" >> "$HOME/downloads"
            cp "$HOME/release.tar.gz" "$2" ;;
    esac
}
""" + source[source.index("mode=$2"):]
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            binary = home / ".local/bin/agy"
            shortcut = home / ".local/share/applications/ai-gemini.desktop"
            downloads = home / "downloads"
            package = home / "release.tar.gz"
            manifest = home / "manifest.json"

            def sync(mode, agents="gemini", *, succeeds=True):
                result = subprocess.run(["bash", "-ec", shell, "test", agents, mode, GUEST / "agent-list.sh", self.catalog],
                                        env={"HOME": tmp, "PATH": "/usr/bin:/bin"},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, succeeds, result.stderr)

            def publish(version, *, host="storage.googleapis.com", corrupt=False, reported=None):
                fake = home / "antigravity"
                fake.write_text(f"#!/bin/bash\necho {reported or version}\n")
                with tarfile.open(package, "w:gz") as archive:
                    archive.add(fake, arcname=fake.name)
                url = (f"https://{host}/antigravity-public/antigravity-cli/"
                       f"{version}-123/linux-x64/cli_linux_x64.tar.gz")
                digest = "0" * 128 if corrupt else hashlib.sha512(package.read_bytes()).hexdigest()
                manifest.write_text(json.dumps({"version": version, "url": url, "sha512": digest}))

            publish("1.6.4")
            sync("install")
            self.assertIn(f"Exec={binary}\n", shortcut.read_text())
            self.assertIn("1.6.4", binary.read_text())
            sync("update")
            self.assertEqual(len(downloads.read_text().splitlines()), 1)
            publish("1.6.5", host="other.example")
            sync("update", succeeds=False)
            self.assertEqual(len(downloads.read_text().splitlines()), 1)
            for failure in [{"corrupt": True}, {"reported": "1.5.0"}]:
                publish("1.6.5", **failure)
                sync("update", succeeds=False)
                self.assertIn("1.6.4", binary.read_text())
            publish("1.6.5")
            sync("update")
            self.assertIn("1.6.5", binary.read_text())
            sync("install", "none")
            self.assertFalse(shortcut.exists())
            self.assertTrue(binary.exists())

    @unittest.skipUnless(shutil.which("jq"), "Install jq to read the catalog")
    @unittest.skipIf(os.geteuid() == 0, "Agent hooks intentionally refuse root")
    def test_offline_sync_preserves_disabled_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / ".local/bin/codex"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/bash\necho codex-cli 0.180.0\n")
            binary.chmod(0o755)
            source = (GUEST / "agents.sh").read_text()
            source = source[source.index('mode=$2'):]
            shell = 'set -eu\nsource "$3"\nparse_agents "$1"\ncatalog="$4"\n' + source
            env = {"HOME": tmp, "PATH": "/usr/bin:/bin"}
            shortcut = Path(tmp) / ".local/share/applications/ai-codex.desktop"
            for csv in ("codex=0.180.0", "none"):
                result = subprocess.run(["bash", "-ec", shell, "test", csv, "install", GUEST / "agent-list.sh", self.catalog],
                                        env=env, capture_output=True, text=True)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(shortcut.exists(), csv != "none")
                if shortcut.exists():
                    self.assertIn("Name=Codex CLI\n", shortcut.read_text())
                    self.assertIn("Terminal=true\n", shortcut.read_text())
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
catalog="$4"
curl() {
    case "${!#}" in
        https://registry.npmjs.org/@openai/codex/latest) echo '{"name":"@openai/codex","version":"0.180.0"}' ;;
        https://pypi.org/pypi/mistral-vibe/json) echo '{"info":{"name":"mistral-vibe","version":"3.2.9"}}' ;;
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
                                         GUEST / "agent-list.sh", self.catalog], env={"HOME": tmp, "PATH": "/usr/bin:/bin"},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((Path(tmp) / "downloads").read_text().splitlines(),
                                 ["@openai/codex@0.180.0", "mistral-vibe==3.2.9"])


if __name__ == "__main__":
    unittest.main()
