"""The guest must stop on source drift without replacing working software."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from ai_workspace import packages
from guest import sources


class CatalogTests(unittest.TestCase):
    def test_catalog_is_data_only(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = Path(folder) / "packages.yml"
            for text in ("a: 1\na: 2", "a: &a 1\nb: *a", "!!python/object:os.system {}", "["):
                with self.subTest(text=text), patch.object(packages, "CATALOG", catalog):
                    catalog.write_text(text)
                    with self.assertRaises(ValueError):
                        packages.load()

    def test_unexpected_package_or_source(self):
        for path, value in [
            ("registries.npm", "https://registry.npmjs.org.evil.example"),
            ("registries.pypi", "http://pypi.org"),
            ("repositories.docker.key", "https://example.org/key"),
            ("repositories.mozilla.fingerprint", "12345678"),
            ("repositories.vscode.suite", "stable\ntrusted=yes"),
            ("desktop_repositories.chatgpt.key", "https://example.org/key.gpg"),
            ("desktop_repositories.claude-desktop.url", "https://downloads.claude.ai.example.org/apt"),
            ("desktop_repositories.chatgpt.packages", ["unrelated"]),
            ("desktop_repositories.claude-desktop.packages", ["claude-desktop", "extra"]),
            ("desktop_repositories.antigravity-app.url", "https://us-central1-apt.pkg.dev/projects/another"),
            ("desktop_repositories.antigravity-app.key", "https://us-central1-apt.pkg.dev/other.gpg"),
            ("desktop_repositories.antigravity-app.suite", "antigravity-debian"),
            ("desktop_repositories.antigravity-app.packages", ["antigravity"]),
            ("glab.project", "https://gitlab.com/api/v4/projects/42"),
            ("rust.dist_server", "https://example.org"),
            ("rust.channel", "nightly"),
            ("fnm.url", "https://github.com/example/fnm/releases/download/v{version}/fnm-linux.zip"),
            ("fnm.version", "latest"),
            ("fnm.sha256", "abc123"),
            ("agents.codex.package", "git+https://example.org/codex"),
            ("agents.vibe.source", "npm"),
            ("agents.vibe.package", "--extra-index-url"),
            ("tools.uv.version", "latest"),
            ("tools.playwright.browser", "chrome"),
            ("new-source", {}),
        ]:
            with self.subTest(path=path):
                data = node = packages.load()
                *parents, key = path.split(".")
                for parent in parents:
                    node = node[parent]
                node[key] = value
                with self.assertRaises(ValueError):
                    packages.validate(data)

    def test_chromium_only_via_playwright_and_glab_only_via_gitlab(self):
        for name in ("glab", "chromium", "chromium-browser", "snapd", "flatpak", "git", "--allow-unauthenticated"):
            with self.subTest(name=name):
                data = packages.load()
                data["ubuntu"]["development"].append(name)
                with self.assertRaises(ValueError):
                    packages.validate(data)

    def test_key_change_or_extra_primary_key_leaves_all_keys_alone(self):
        repos = packages.load()["repositories"]

        def key(fingerprint):
            return f"pub:\nfpr:::::::::{fingerprint}:\n".encode()

        first = key(repos["docker"]["fingerprint"])
        second = key(repos["mozilla"]["fingerprint"])
        for bad in (first, first + second):
            with tempfile.TemporaryDirectory() as tmp, patch.object(sources, "metadata", return_value=b""), \
                    patch("subprocess.check_output", side_effect=[first, bad]):
                with self.assertRaisesRegex(ValueError, "signing key"):
                    sources.install_repositories(repos, Path(tmp))
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_php_and_composer_install_from_ubuntu_with_development_tools(self):
        with patch("subprocess.run") as run:
            sources.install_apt(packages.load(), "system")
        command = run.call_args.args[0]
        self.assertIn("Dir::Etc::sourceparts=-", command)
        installed = command[command.index("install") + 1:]
        for package in ("php-cli", "composer", "php-curl", "php-mbstring", "php-xml", "php-zip", "php-sqlite3"):
            self.assertIn(package, installed)

    def test_antigravity_needs_the_app_binary_and_desktop_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            usr = Path(tmp)
            (usr / "bin").mkdir()
            apps = usr / "share/applications"
            apps.mkdir(parents=True)
            (usr / "bin/agy").symlink_to("/usr/bin/false")
            (apps / "antigravity.desktop").write_text("[Desktop Entry]\n")
            self.assertFalse(sources.desktop_files_present("antigravity-app", usr))
            (usr / "bin/antigravity-app").symlink_to("/usr/bin/false")
            self.assertFalse(sources.desktop_files_present("antigravity-app", usr))
            (apps / "antigravity-app.desktop").write_text("[Desktop Entry]\n")
            self.assertTrue(sources.desktop_files_present("antigravity-app", usr))

    def test_apt_will_not_substitute_ubuntu_firefox(self):
        data = packages.load()
        origin = SimpleNamespace(trusted=True, site="archive.ubuntu.com")
        cache = {name: SimpleNamespace(candidate=SimpleNamespace(origins=[
            SimpleNamespace(trusted=True, site=sources.urlsplit(repo["url"]).hostname)]))
                 for repo in data["repositories"].values() for name in repo["packages"]}
        cache["firefox"].candidate.origins = [origin]
        with patch.dict("sys.modules", apt=SimpleNamespace(Cache=lambda: cache)), patch("subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "firefox"):
                sources.install_apt(data, "apps")
            run.assert_not_called()


class DesktopAppTests(unittest.TestCase):
    def setUp(self):
        self.repos = packages.load()["desktop_repositories"]
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("sources.list.d", "keyrings", "preferences.d"):
            (self.root / folder).mkdir()
        self.key = self.enterContext(patch.object(sources, "verified_key", return_value=b"verified"))
        self.present = self.enterContext(patch.object(sources, "desktop_files_present", return_value=True))
        self.run = self.enterContext(patch("subprocess.run"))
        self.run.return_value = SimpleNamespace(returncode=0, stdout="installed")
        self.cache = {repo["packages"][0]: SimpleNamespace(candidate=SimpleNamespace(origins=[
            SimpleNamespace(trusted=True, site=sources.urlsplit(repo["url"]).hostname, archive=repo["suite"])]))
                      for repo in self.repos.values()}
        self.enterContext(patch.dict("sys.modules", apt=SimpleNamespace(Cache=lambda: self.cache)))

    def sync(self, *selected, update=False):
        sources.desktop_apps(self.repos, selected, update=update, apt_dir=self.root)

    def test_first_install_fetches_all_selected_apps_together(self):
        self.run.return_value = SimpleNamespace(returncode=1, stdout="")
        self.sync("chatgpt", "claude-desktop", "antigravity-app")
        command = self.run.call_args.args[0]
        self.assertEqual(command[-4:], ["install", "chatgpt", "claude-desktop", "antigravity-app"])
        self.assertIn("--no-remove", command)
        self.assertNotIn("--reinstall", command)
        self.present.assert_not_called()

    def test_antigravity_uses_its_own_suite_and_keeps_the_managed_source(self):
        self.sync("antigravity-app")
        command = self.run.call_args.args[0]
        self.assertEqual(command[-2:], ["install", "antigravity-app"])
        self.assertIn("Dpkg::Options::=--force-confold", command)
        source = self.root / "sources.list.d/antigravity-app.list"
        keyring = self.root / "keyrings/ai-workspace-antigravity-app.asc"
        pin = self.root / "preferences.d/ai-workspace-antigravity-app"
        self.assertIn(f"signed-by={keyring}", source.read_text())
        self.assertIn("antigravity-app-debian main", source.read_text())
        self.assertIn("Package: antigravity-app\nPin: release a=antigravity-app-debian", pin.read_text())
        self.assertNotIn("origin us-central1-apt.pkg.dev", pin.read_text())
        self.sync("chatgpt", update=True)
        self.assertNotIn("Dpkg::Options::=--force-confold", self.run.call_args.args[0])
        self.assertTrue(source.exists())
        self.sync("chatgpt")
        self.assertFalse(any(path.exists() for path in (source, keyring, pin)))

    def test_rejects_another_google_suite_on_the_same_host(self):
        self.cache["antigravity-app"].candidate.origins[0].archive = "antigravity-debian"
        with self.assertRaisesRegex(ValueError, "suite"):
            self.sync("antigravity-app")
        self.assertEqual(self.run.call_args.args[0][-1], "update")

    def test_selection_scopes_packages_keys_pins_and_updates(self):
        with self.assertRaisesRegex(ValueError, "Unknown desktop app"):
            self.sync("codex")
        self.sync()
        self.key.assert_not_called()
        self.run.assert_not_called()
        chatgpt = self.root / "sources.list.d/chatgpt.sources"
        claude = self.root / "sources.list.d/claude-desktop.list"
        self.sync("chatgpt")
        self.key.assert_called_once_with(self.repos["chatgpt"])
        self.assertEqual(self.run.call_args.args[0][-2:], ["install", "chatgpt"])
        self.assertIn(f"Signed-By: {self.root}/keyrings/ai-workspace-chatgpt.gpg", chatgpt.read_text())
        self.assertFalse(claude.exists())
        pin = (self.root / "preferences.d/ai-workspace-chatgpt").read_text()
        self.assertIn("Package: chatgpt\nPin: origin persistent.oaistatic.com\nPin-Priority: 990", pin)
        self.assertIn("Package: *\nPin: origin persistent.oaistatic.com\nPin-Priority: -1", pin)

        self.key.reset_mock()
        self.run.reset_mock()
        self.sync("chatgpt")
        self.key.assert_not_called()
        self.assertEqual(self.run.call_args.args[0][0], "dpkg-query")
        self.sync("chatgpt", "claude-desktop")
        self.assertIn(f"signed-by={self.root}/keyrings/ai-workspace-claude-desktop.asc", claude.read_text())
        self.assertEqual(self.run.call_args.args[0][-2:], ["install", "claude-desktop"])
        self.sync("chatgpt", update=True)
        self.assertEqual(self.run.call_args.args[0][-2:], ["install", "chatgpt"])
        self.assertTrue(claude.exists())
        self.sync("claude-desktop")
        self.assertFalse(chatgpt.exists())
        self.assertTrue(claude.exists())
        self.run.reset_mock()
        self.sync()
        self.run.assert_not_called()
        self.assertFalse(any(path.is_file() for path in self.root.rglob("*")))

    def test_never_replace_or_delete_a_custom_source(self):
        path = self.root / "sources.list.d/chatgpt.sources"
        path.write_text("# managed elsewhere\n")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            self.sync("chatgpt")
        self.sync()
        self.assertEqual(path.read_text(), "# managed elsewhere\n")
        self.run.assert_not_called()

    def test_sync_repairs_a_missing_launcher_without_reinstalling_the_other_app(self):
        self.sync("chatgpt", "claude-desktop")
        self.present.side_effect = lambda package: package == "chatgpt"
        self.sync("chatgpt", "claude-desktop")
        command = self.run.call_args.args[0]
        self.assertIn("--reinstall", command)
        self.assertEqual(command[-2:], ["install", "claude-desktop"])

    def test_invalid_key_changes_nothing_and_untrusted_candidates_never_install(self):
        self.key.side_effect = [b"verified", ValueError("unexpected key")]
        with self.assertRaisesRegex(ValueError, "unexpected key"):
            self.sync("chatgpt", "claude-desktop")
        self.assertFalse(any(path.is_file() for path in self.root.rglob("*")))
        self.assertTrue(all(call.args[0][0] == "dpkg-query" for call in self.run.call_args_list))
        self.run.reset_mock()
        self.key.side_effect = None
        self.cache["chatgpt"].candidate.origins[0].trusted = False
        with self.assertRaisesRegex(ValueError, "chatgpt"):
            self.sync("chatgpt")
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(self.run.call_args.args[0][-1], "update")


class ToolchainTests(unittest.TestCase):
    def test_rust_minimal_install_and_scheduled_updates(self):
        cfg = packages.load()["rust"]
        with patch("subprocess.run") as run, patch("subprocess.check_output") as installed, \
                patch.object(Path, "is_file", return_value=True):
            sources.install_rust(cfg)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/rustup", "toolchain", "install", "stable",
                                                      "--profile", "minimal", "--no-self-update"])
            self.assertEqual(run.call_args.kwargs["env"]["RUSTUP_DIST_SERVER"], cfg["dist_server"])
            installed.return_value = "nightly-x86_64-unknown-linux-gnu (default)\n"
            sources.install_rust(cfg, update_only=True)
            self.assertEqual(run.call_count, 1)
            installed.return_value += "stable-x86_64-unknown-linux-gnu\n"
            sources.install_rust(cfg, update_only=True)
            self.assertEqual(run.call_count, 2)

    def test_fnm_verified_before_replacement(self):
        cfg = packages.load()["fnm"]
        destination = Path(self.enterContext(tempfile.TemporaryDirectory())) / "fnm"
        destination.write_text("#!/bin/sh\necho fnm 0.0.1\n")
        destination.chmod(0o755)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as file:
            file.writestr("fnm", f'#!/bin/sh\necho fnm {cfg["version"]}\n')
        data = archive.getvalue()
        with patch.object(sources, "fetch", side_effect=lambda url, path, **kw: path.write_bytes(data)) as fetch:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                sources.install_fnm(cfg, destination)
            cfg["sha256"] = hashlib.sha256(data).hexdigest()
            with self.assertRaisesRegex(ValueError, "version"):
                sources.install_fnm(cfg | {"version": "1.0.0"}, destination)
            self.assertIn("0.0.1", destination.read_text())
            sources.install_fnm(cfg, destination)
            self.assertIn(cfg["version"], destination.read_text())
            fetch.reset_mock()
            sources.install_fnm(cfg, destination)
            fetch.assert_not_called()


class GitLabTests(unittest.TestCase):
    def setUp(self):
        self.cfg = packages.load()["glab"]
        self.name = "glab_1.2.3_linux_amd64.tar.gz"
        self.release = dict(tag_name="v1.2.3", upcoming_release=False,
                            assets={"links": [{"name": self.name}, {"name": "checksums.txt"}]})
        self.sums = ("a" * 64 + "  " + self.name + "\n").encode()
        self.dest = Path(self.enterContext(tempfile.TemporaryDirectory())) / "glab"
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_stable_release_uses_the_pinned_project(self):
        with patch.object(sources, "metadata", side_effect=[json.dumps(self.release), self.sums]) as read:
            version, url, digest = sources.glab_release(self.cfg)
        base = self.cfg["project"] + "/packages/generic/glab/1.2.3/"
        self.assertEqual((version, url, digest), ("1.2.3", base + self.name, "a" * 64))
        self.assertEqual(read.call_args_list[1].args, (base + "checksums.txt",))

    def test_unexpected_release_or_checksum(self):
        for change, sums in [({"tag_name": "v1.2.3-test"}, self.sums),
                             ({"upcoming_release": True}, self.sums),
                             ({"assets": {"links": []}}, self.sums),
                             ({}, self.sums * 2), ({}, b"")]:
            with self.subTest(change=change), patch.object(
                    sources, "metadata", side_effect=[json.dumps(self.release | change), sums]):
                with self.assertRaises(ValueError):
                    sources.glab_release(self.cfg)

    def test_external_redirect_rejected_before_download(self):
        with patch("subprocess.check_output", return_value="302 https://example.org/releases/v1.2.3") as curl:
            with self.assertRaisesRegex(ValueError, "HTTP"):
                sources.glab_release(self.cfg)
            curl.assert_called_once()

    def install(self, *, reported="1.2.3", corrupt=False, link=False, update=False):
        archive = io.BytesIO()
        with tarfile.open(mode="w:gz", fileobj=archive) as tar:
            info = tarfile.TarInfo("bin/glab")
            payload = f"#!/bin/sh\necho glab {reported}\n".encode()
            if link:
                info.type = tarfile.SYMTYPE
                info.linkname = "/bin/false"
            else:
                info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        data = archive.getvalue()
        digest = "0" * 64 if corrupt else hashlib.sha256(data).hexdigest()
        with patch.object(sources, "glab_release", return_value=("1.2.3", "url", digest)), \
                patch.object(sources, "fetch", side_effect=lambda url, path, limit: path.write_bytes(data)) as fetch:
            sources.install_glab(self.cfg, self.dest, update_only=update)
            return fetch.call_count

    def test_install_is_idempotent_and_update_respects_removal(self):
        self.assertEqual(0, self.install(update=True))
        self.assertFalse(self.dest.exists())
        self.assertEqual(1, self.install())
        self.assertEqual("1.2.3", sources.glab_version(self.dest))
        self.assertEqual(0, self.install(update=True))

    def test_errors_preserve_the_previous_binary(self):
        for options in (dict(corrupt=True), dict(link=True), dict(reported="1.2.4"), dict()):
            with self.subTest(options=options):
                version = "1.2.2" if options else "1.2.4"
                self.dest.write_text(f"#!/bin/sh\necho glab {version}\n")
                self.dest.chmod(0o755)
                with self.assertRaises(ValueError):
                    self.install(update=True, **options)
                self.assertEqual(sources.glab_version(self.dest), version)
                self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])
