"""Agent history round trips with private homes, no real profiles, accounts or SSH."""
import contextlib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zipfile

from ai_workspace import cli, config, history, history_store as store, workspace

SID = "00000001-aaaa-4666-b777-000000000001"
CLAUDE = f".claude/projects/-home-superpair-demo/{SID}.jsonl"
CODEX = f".codex/sessions/2026/12/28/rollout-2026-12-28T13-01-02-{SID}.jsonl"
VIBE = f".vibe/logs/session/unified/{SID}"
AGY = f".gemini/antigravity-cli/conversations/{SID}.db"
OC = "ses_d42af2123001MeUo6EKgY822Rs"


class History(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "from"
        self.vm = self.root / "to"
        self.home.mkdir()
        self.vm.mkdir()
        self.path = self.root / "archive.zip"
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        self.enterContext(patch.object(workspace, "STATE", self.root / "state"))

    def put(self, name, data=b"{}", home=None):
        file = (home or self.home) / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        return file

    def export(self, selected=config.CLI_AGENTS):
        with self.path.open("wb") as out:
            store.export(self.home, selected, out)
        return self.enterContext(zipfile.ZipFile(self.path))

    def put_vibe(self, compressed=False):
        body = b'[{"role":"user","content":"test"}]'
        digest = hashlib.sha256(body).hexdigest()
        chunk = self.put(f"{VIBE}/chunks/{digest}.json" + (".gz" if compressed else ""),
                         gzip.compress(body) if compressed else body)
        self.put(VIBE + "/CURRENT", b'{"generation":"0004"}')
        self.put(VIBE + "/tool-calls.jsonl")
        self.put(VIBE + "/journal/0001.jsonl", b"")
        data = {"recovery_journal_segment": {"path": "journal/0001.jsonl"}}
        for key in ("checkpoint", "runtime_state", "projection_state"):
            name = key.replace("_", "-") + ".json"
            self.put(VIBE + "/generations/0004/" + name)
            data[key] = {"path": name, "chunks": [digest] if key == "checkpoint" else None}
        self.put(VIBE + "/generations/0004/manifest.json", json.dumps(data).encode())
        return chunk

    def test_vibe_gzip_round_trip(self):
        chunk = self.put_vibe(compressed=True)
        archive = self.export()
        self.assertEqual(store.restore(self.vm, ["vibe"], archive, guest=True), {"vibe": [1, 0]})
        self.assertEqual((self.vm / chunk.relative_to(self.home)).read_bytes(), chunk.read_bytes())
        self.assertTrue((self.vm / VIBE / "tool-calls.jsonl").is_file())

    def test_incomplete_vibe_history_is_rejected_before_export_or_import(self):
        self.put_vibe(compressed=True).unlink()
        self.put(CODEX)
        with self.assertRaises(RuntimeError):
            cli.main(["history", "export", str(self.path), "--pc"])
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):
            store.restore(self.vm, config.CLI_AGENTS, self.export(), guest=True)
        self.assertEqual(list(self.vm.iterdir()), [])

    def test_bulk_export_preserves_native_paths_and_counts_once(self):
        for i in range(200):
            self.put(CLAUDE.replace(SID, str(uuid.UUID(int=i+2))), b'{"type":"assistant"}\n')
        self.put(CODEX)
        self.put_vibe()
        digest = hashlib.sha256(b"{}").hexdigest()
        blob = self.put(f".vibe/logs/session/plugins/blobs/{digest[:2]}/{digest}")
        (self.home / "unpacked").hardlink_to(blob)
        self.put(".vibe/logs/session/plugins/data/abc/.install-keys.json", b"private")
        for other in (".codex/auth.json", ".claude/.credentials.json", ".claude/projects/-demo/auth.json",
                      ".config/opencode/opencode.json", ".vibe/.env", ".gemini/antigravity-cli/settings.json",
                      ".ssh/id_ed25519", VIBE + "/scheduled-loops.json"):
            self.put(other, b"private")
        archive = self.export()
        self.assertNotIn(b"private", b"".join(archive.read(n) for n in archive.namelist()))
        result = store.restore(self.vm, config.CLI_AGENTS, archive)
        self.assertEqual(result["claude"], [200, 0])
        self.assertEqual(result["codex"], [1, 0])
        self.assertEqual(result["vibe"], [1, 0])
        self.assertEqual((self.vm / VIBE / "CURRENT").read_bytes(), archive.read(VIBE + "/CURRENT"))
        self.assertEqual(stat.S_IMODE((self.vm / CODEX).stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.vm / CODEX).parent.stat().st_mode), 0o700)
        (self.vm / CODEX).write_text("new turns")
        again = store.restore(self.vm, config.CLI_AGENTS, archive)
        self.assertEqual(again["claude"], [0, 200])
        self.assertEqual(again["vibe"], [0, 1])
        self.assertEqual(again["codex"], [0, 1])
        self.assertEqual((self.vm / CODEX).read_text(), "new turns")

    def test_mapping_only_changes_project_metadata(self):
        line = {"cwd": "/home/superpair/demo", "message": "Do not replace /home/superpair/demo"}
        self.put(CLAUDE, json.dumps(line).encode())
        self.put(CODEX, json.dumps({"payload": line}).encode())
        sub = CLAUDE[:-6] + "/subagents/agent-a1b2c3.jsonl"
        self.put(sub, json.dumps(line).encode())
        archive = self.export()
        store.restore(self.vm, config.CLI_AGENTS, archive, [("/home/superpair", "/mnt/work")])
        for name in (CLAUDE, sub, CODEX):
            data = json.loads((self.vm / name.replace("-home-superpair-", "-mnt-work-")).read_text())
            item = data.get("payload", data)
            self.assertEqual(item, {**line, "cwd": "/mnt/work/demo"})
        self.assertEqual(archive.read(CLAUDE), json.dumps(line).encode())

    def test_compressed_and_archived_codex_are_one_identity(self):
        from compression import zstd
        src = json.dumps({"payload": {"cwd": str(self.home)}}).encode()
        self.put(CODEX + ".zst", zstd.compress(src))
        archive = self.export()
        store.restore(self.vm, ["codex"], archive)
        with zstd.open(self.vm / (CODEX + ".zst")) as inp:
            self.assertEqual(json.load(inp)["payload"]["cwd"], str(self.vm))
        other = self.vm / ".codex/archived_sessions" / Path(CODEX).name
        other.parent.mkdir()
        (self.vm / (CODEX + ".zst")).rename(other)
        self.assertEqual(store.restore(self.vm, ["codex"], archive), {"codex": [0, 1]})

    def test_limit_expanded_rollout_size(self):
        from compression import zstd
        self.put(CODEX + ".zst", zstd.compress(b"a" * 4096))
        archive = self.export()
        with patch.object(store, "MAX_LINE", 256), self.assertRaises(ValueError):
            store.restore(self.vm, ["codex"], archive)
        self.assertFalse((self.vm / (CODEX + ".zst")).exists())

    def test_interrupted_restore_recovers_without_combining_different_sidecars(self):
        self.put(CLAUDE, b'{"cwd":"/home/superpair-demo"}')
        result = CLAUDE[:-6] + "/tool-results/tool_abc.txt"
        self.put(result, b"shared")
        archive = self.export()
        sidecar = self.put(result, b"unrelated", self.vm)
        mapping = [("/home/superpair", "/mnt/demo")]
        with self.assertRaises(ValueError):
            store.restore(self.vm, ["claude"], archive, mapping)
        self.assertEqual(sidecar.read_bytes(), b"unrelated")
        self.assertFalse((self.vm / CLAUDE).exists())
        sidecar.write_bytes(b"shared")
        self.assertEqual(store.restore(self.vm, ["claude"], archive, mapping), {"claude": [1, 0]})
        self.assertTrue((self.vm / CLAUDE).exists())

    def test_antigravity_database_includes_wal_without_shared_index(self):
        path = self.put(AGY, b"")
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute("pragma journal_mode=wal")
        db.execute("CREATE TABLE steps (step_type text)")
        db.execute("INSERT INTO steps VALUES ('test')")
        db.commit()
        self.put(".gemini/antigravity-cli/conversation_summaries.db")
        archive = self.export()
        self.assertCountEqual(archive.namelist(), ["manifest.json", AGY])
        store.restore(self.vm, ["gemini"], archive)
        with contextlib.closing(sqlite3.connect(self.vm / AGY)) as copied:
            self.assertEqual(copied.execute("select * from steps").fetchall(), [("test",)])

    def test_antigravity_legacy_protobuf_and_transcript(self):
        transcript = f"{store.AGY}/brain/{SID}/.system_generated/logs/transcript.jsonl"
        conversation = AGY[:-3] + ".pb"
        self.put(conversation, b"legacy")
        self.put(transcript)
        self.put(f"{store.AGY}/brain/{SID}/plan.md")
        archive = self.export()
        self.assertCountEqual(archive.namelist(), ["manifest.json", conversation, transcript])
        self.assertEqual(store.restore(self.vm, ["gemini"], archive), {"gemini": [1, 0]})
        self.assertEqual((self.vm / conversation).read_bytes(), b"legacy")

    def test_opencode_uses_cli_and_never_replaces_database(self):
        def database(home):
            db = sqlite3.connect(self.put(store.OC_DIR + "/opencode.db", b"", home))
            self.addCleanup(db.close)
            db.execute("CREATE TABLE session_v2 (id TEXT)")
            db.execute("INSERT INTO session_v2 VALUES (?)", (OC if home == self.home else "ses_unrelated",))
            db.commit()
            return db

        database(self.home)
        target = database(self.vm)

        def command(home, tmp, op, arg, *args, output=None):
            if op == "export":
                self.assertEqual(arg, OC)
                output.write(json.dumps({"info": {"id": OC, "location": {"directory": "/home/superpair/p"}},
                                         "messages": []}).encode())
            else:
                self.assertEqual(op, "import")
                self.assertEqual(args, ("--directory", str(self.vm)))
                self.assertEqual(json.loads(Path(arg).read_text())["info"]["id"], OC)
                target.execute("INSERT INTO session_v2 values (?)", (OC,))
                target.commit()

        with patch.object(store, "opencode", side_effect=command) as call:
            archive = self.export()
            self.assertNotIn(store.OC_DIR + "/opencode.db", archive.namelist())
            for counts in ([1, 0], [0, 1]):
                result = store.restore(self.vm, ["opencode"], archive, [("/home/superpair", str(self.vm))], guest=True)
                self.assertEqual(result["opencode"], counts)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(store.opencode_ids(self.vm), {OC, "ses_unrelated"})

    def test_reject_unsafe_names_before_writing(self):
        for key in ("/absolute", "../etc", ".claude/../.ssh/config", ".codex/auth.json",
                    ".claude/projects/../../" + SID + ".jsonl", ".vibe/logs/session/active/.registry",
                    VIBE + "/../../x", "unknown", ".codex/sessions/link"):
            with self.subTest(key=key):
                with zipfile.ZipFile(self.path, "w") as out:
                    out.writestr("manifest.json", json.dumps({"format": store.FORMAT, "home": "/home/superpair"}))
                    out.writestr(CLAUDE, "{}")
                    out.writestr(key, "unsafe")
                with zipfile.ZipFile(self.path) as archive, self.assertRaises(ValueError):
                    store.restore(self.vm, config.CLI_AGENTS, archive)
                self.assertEqual(list(self.vm.iterdir()), [])

    def test_refuse_symlinks_hardlinks_and_size_overruns(self):
        raw = self.put(CODEX)
        archive = self.export()
        (self.vm / ".codex").symlink_to(self.home, target_is_directory=True)
        with self.assertRaises(OSError):
            store.restore(self.vm, ["codex"], archive)
        with patch.object(store, "MAX_FILE", 1), self.assertRaises(ValueError):
            store.inspect(archive)
        for kind in ("symlink", "hardlink"):
            raw.unlink()
            victim = self.put(".codex/auth.json", b"private")
            if kind == "symlink":
                raw.symlink_to(victim)
            else:
                raw.hardlink_to(victim)
            with self.assertRaises((ValueError, OSError)):
                store.export(self.home, ["codex"], io.BytesIO())

    def test_overwrite_only_matching_guest_files_without_following_links(self):
        self.put(CODEX, b"new")
        self.put(CLAUDE, b"new")
        archive = self.export()
        session = self.put(CODEX, b"old", self.vm)
        other = self.put(CLAUDE, b"unchanged", self.vm)
        self.assertEqual(store.restore(self.vm, ["codex"], archive), {"codex": [0, 1]})
        self.assertEqual(session.read_bytes(), b"old")
        self.assertEqual(store.restore(self.vm, ["codex"], archive, guest=True), {"codex": [1, 0]})
        self.assertEqual(session.read_bytes(), b"new")
        self.assertEqual(other.read_bytes(), b"unchanged")
        session.unlink()
        session.symlink_to(other)
        with self.assertRaises(OSError):
            store.restore(self.vm, ["codex"], archive, guest=True)
        self.assertTrue(session.is_symlink())
        self.assertEqual(other.read_bytes(), b"unchanged")

    def test_require_confirmation_and_running_vm(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for args in (["history", "import"], ["history", "export", "test.zip", "--agent", "chatgpt"]):
                with self.assertRaises(SystemExit):
                    cli.arguments(args)
        for options in ([], ["--pc"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.main(["history", "import", "test.zip", *options])
        with patch.object(history.machines, "inspect", return_value={"state": "shut off"}), \
                self.assertRaises(RuntimeError):
            cli.main(["history", "import", "test.zip", "--yes"])

    def test_cli_round_trip_scoped_to_dev_and_selected_agents(self):
        self.put(CLAUDE)
        self.put(CODEX)
        self.put(CODEX, b'{"from":"vm"}', self.vm)
        argv = history.command("lab", "export", ["codex"])
        self.assertIn("ai-lab", argv)
        self.assertIn("StrictHostKeyChecking=yes", argv)
        self.assertNotIn("ai-lab-admin", argv)
        # Keep the real subprocess/ZIP transport, replacing SSH with a test VM.
        def command(name, operation, keys, mappings=()):
            self.assertEqual(name, "lab")
            program = Path(store.__file__).read_text().split("if __name__ ==")[0]
            program += "\nos.environ['HOME'] = " + repr(str(self.vm)) + "\n"
            program += """
from unittest.mock import patch
import pwd
with patch.object(pwd, 'getpwuid') as user, patch.object(Path, 'is_file', return_value=True):
    user.return_value.pw_name = 'superpair'
    worker()
"""
            return [sys.executable, "-I", "-B", "-c", program, operation, ",".join(keys), json.dumps(mappings)]

        def invoke(*args):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cli.main(["--machine", "lab", "history", *args])
            return output.getvalue()

        with patch.object(history, "command", side_effect=command), \
                patch.object(history.machines, "inspect", return_value={"state": "running", "shared_folders": []}):
            pc_zip = str(self.root / "pc.zip")
            with patch.object(history.machines, "inspect", side_effect=AssertionError):
                invoke("export", pc_zip, "--pc")
            self.assertEqual(stat.S_IMODE(os.stat(pc_zip).st_mode), 0o600)
            invoke("import", pc_zip, "--agent", "claude", "--yes")
            self.assertEqual((self.vm / CODEX).read_bytes(), b'{"from":"vm"}')
            self.assertTrue((self.vm / CLAUDE).exists())
            invoke("export", str(self.path))
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
            with self.assertRaises(RuntimeError):
                invoke("export", str(self.path))
            (self.vm / CLAUDE).unlink()
            (self.vm / CODEX).write_bytes(b"old")
            invoke("import", str(self.path), "--yes", "--agent", "codex")
            self.assertFalse((self.vm / CLAUDE).exists())
            self.assertEqual((self.vm / CODEX).read_bytes(), b'{"from":"vm"}')
            with patch.object(history.machines, "inspect", side_effect=AssertionError):
                invoke("import", str(self.path), "--yes", "--pc")
                self.assertEqual((self.home / CODEX).read_bytes(), b"{}")
                (self.home / CODEX).unlink()
                invoke("import", str(self.path), "--yes", "--pc")
                self.assertEqual((self.home / CODEX).read_bytes(), b'{"from":"vm"}')
            self.assertFalse(workspace.log_path("lab").exists())

    def test_no_archive_on_empty_or_interrupted_export(self):
        with patch.object(history, "command", return_value=["unused"]), \
                patch.object(history, "receive", side_effect=lambda _, file: store.export(self.vm, ["vibe"], file)):
            history.save("vm", ["vibe"], self.path, False)
            self.assertFalse(self.path.exists())
        with patch.object(history, "command", return_value=[sys.executable, "-c", "print('broken')"]), \
                self.assertRaises(zipfile.BadZipFile):
            history.save("vm", ["codex"], self.path, False)
        self.assertFalse(self.path.exists())

    def test_opencode_error_is_actionable_without_echoing_private_output(self):
        program = "import sys, os; sys.stderr.write('private'); sys.exit(os.EX_UNAVAILABLE)"
        with patch.object(history, "command", return_value=[sys.executable, "-c", program]), \
                patch.object(history.machines, "inspect", return_value={"state": "running"}), \
                self.assertRaisesRegex(RuntimeError, "OpenCode") as error:
            cli.main(["history", "export", str(self.path)])
        self.assertNotIn("private", str(error.exception))
        self.assertFalse(self.path.exists())

    def test_import_uses_active_shares_for_pc_paths(self):
        self.put(CODEX)
        self.export()
        shares = [{"source": "/project", "target": "/mnt/dev"}]
        with patch.object(history.machines, "inspect", return_value={"state": "running", "shared_folders": shares}), \
                patch.object(history, "send", return_value={"codex": [1, 0]}) as send:
            history.transfer("lab", cli.arguments(["history", "import", str(self.path), "--yes", "--agent", "codex"]))
        paths = send.call_args.args[-1]
        self.assertEqual(store.mapped("/project/x", paths), "/mnt/dev/x")
        self.assertEqual(store.mapped("/project-alt", paths), "/project-alt")
