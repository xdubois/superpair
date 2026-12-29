"""Check the locale selection, real CLI entry point, and machine-readable output."""
import gettext
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ai_workspace import config, i18n, install, remote, workspace


class Localization(unittest.TestCase):
    def test_preferences(self):
        for variables, expected in [
            ({}, "en"),
            ({"LANG": "fr_CH.UTF-8"}, "fr"),
            ({"LANG": "fr-CA"}, "fr"),
            ({"LANG": "fr_FR", "LC_MESSAGES": "en_GB"}, "en"),
            ({"LANG": "de", "LC_MESSAGES": "fr_CA", "LC_ALL": "C.UTF-8"}, "en"),
            ({"LC_MESSAGES": "en", "LC_ALL": "fr_BE@euro"}, "fr"),
            ({"LANGUAGE": "fr_CH:fr:en", "LC_ALL": "en_US.UTF-8"}, "fr"),
            ({"LANGUAGE": "de:fr:en"}, "fr"),
            ({"LANGUAGE": "en:fr"}, "en"),
            ({"LANGUAGE": "pt_BR", "LANG": "fr"}, "en"),
            ({"LANG": "POSIX"}, "en"),
            ({"LANGUAGE": "", "LC_MESSAGES": "fr"}, "fr"),
        ]:
            with self.subTest(env=variables):
                self.assertEqual(i18n.detect_language(variables), expected)

    def test_french_catalog_and_untranslated_fallback(self):
        messages = gettext.translation(i18n.DOMAIN, i18n.LOCALEDIR, languages=["fr_CH"])
        self.assertEqual(messages.gettext("Open desktop"), "Ouvrir le bureau")
        self.assertEqual(messages.gettext("New English string"), "New English string")

    def test_cli_help_errors_and_yaml(self):
        with tempfile.TemporaryDirectory() as tmp:
            def run(lang, *args, status=0):
                env = dict(os.environ, LC_ALL="C.UTF-8", LANGUAGE=lang, HOME=tmp,
                           XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp)
                result = subprocess.run([workspace.ROOT / "ai", *args], env=env,
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, status, result.stderr)
                return (result.stderr if status else result.stdout).strip()

            self.assertEqual(run("fr_CH", "config", "validate"), "Configuration valide")
            self.assertEqual(run("en:fr", "config", "validate"), "Valid configuration")
            self.assertEqual(run("de_CH", "config", "validate"), "Valid configuration")
            self.assertIn("Commandes", run("fr", "--help"))
            common = run("en", "--help")
            self.assertIn("Commands", common)
            self.assertIn("logs", common)
            self.assertNotIn("bootstrap", common)
            self.assertIn("bootstrap", run("en", "--help-all"))
            for lang in ("en", "fr"):
                for args in (("history", "import"), ("snapshot", "restore"), ("snapshot", "delete")):
                    usage = run(lang, *args, "--help").split("\n\n")[0]
                    self.assertIn("--yes", usage)
                    self.assertNotIn("[--yes]", usage)
            self.assertIn("arguments inconnus", run("fr", "--nope", status=2))
            self.assertIn("unrecognized arguments", run("it", "--nope", status=2))
            self.assertEqual(run("en", "config", "show"), run("fr", "config", "show"))
            self.assertFalse(any(Path(tmp).iterdir()))

    def test_native_desktop_actions(self):
        desktop = install.desktop_entry()
        for line in ("Name=Open Desktop", "Name[fr]=Ouvrir le bureau", "Name[fr]=Ouvrir un terminal"):
            self.assertIn(line, desktop.splitlines())
        self.assertIn("Comment[fr]=", desktop)

    def test_remote_language_is_per_operation(self):
        for lang in ("en", "fr"):
            with patch.object(remote, "LANGUAGE", lang):
                for admin in (True, False):
                    argv = remote.command(config.DEFAULT_NAME, "bash", "some name.sh", admin=admin)
                    prefix = ["sudo", "-n"] if admin else []
                    self.assertEqual(shlex.split(argv[-1]),
                                     [*prefix, "env", f"AIBOX_LANG={lang}", f"LANGUAGE={lang}",
                                      "bash", "some name.sh"])
        self.assertNotIn("AIBOX_LANG", " ".join(workspace.ssh("ai")))

    def test_agent_messages(self):
        for language, text in (("en", "Ready"), ("fr", "Prêt"), ("it", "Ready")):
            out = subprocess.check_output(
                ["bash", "-ec", 'source "$1"; aibox_message "Ready" "Prêt"', "test",
                 workspace.ROOT / "guest/agent-list.sh"],
                env=dict(os.environ, AIBOX_LANG=language), text=True)
            self.assertEqual(out.strip(), text)
