"""Agent history round trips with private homes, no real profiles, accounts or SSH."""
import asyncio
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
from unittest.mock import AsyncMock, Mock, patch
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

    def test_codex_project_and_later_settings_follow_the_most_specific_share(self):
        from compression import zstd
        project = str(self.home / "src/app")
        roots = [project, str(self.home / "other"), "/unmapped"]
        paths = {"cwd": project, "runtime_workspace_roots": roots}
        permissions = {"writable_roots": roots}
        rows = [
            {"type": "session_meta", "payload": paths},
            {"type": "turn_context", "payload": {**paths, "sandbox_policy": permissions}},
            {"type": "event_msg", "payload": {"type": "thread_settings_applied", "thread_settings": {
                **paths, "permission_profile": permissions}}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": project, **paths}},
            {"type": "response_item", "payload": {"type": "custom_tool_call", **paths}},
        ]
        raw = b"".join((json.dumps(row) + "\n").encode() for row in rows)
        archive_path = ".codex/archived_sessions/" + Path(CODEX).name + ".zst"
        self.put(archive_path, zstd.compress(raw))
        mapping = [(str(self.home), "/mnt/all"), (str(self.home / "src"), "/mnt/work")]
        store.restore(self.vm, ["codex"], self.export(), mapping, guest=True)
        with zstd.open(self.vm / archive_path) as f:
            content = [json.loads(line) for line in f]
        settings = content[2]["payload"]["thread_settings"]
        for item in (content[0]["payload"], content[1]["payload"], settings):
            self.assertEqual(item["cwd"], "/mnt/work/app")
            self.assertEqual(item["runtime_workspace_roots"], ["/mnt/work/app", "/mnt/all/other", "/unmapped"])
        self.assertEqual(settings["permission_profile"], permissions)
        self.assertEqual(content[1]["payload"]["sandbox_policy"], permissions)
        self.assertEqual(content[3:], rows[3:])

    def test_codex_index_scans_all_pages_without_resuming_or_sending_messages(self):
        proc = Mock()
        proc.stdin.drain = AsyncMock()
        proc.stdout.readline = AsyncMock(side_effect=[
            b'{"method":"notification"}\n', b'{"id":1,"result":{}}\n',
            b'{"id":2,"result":{"data":[{"preview":"private"}],"nextCursor":"two"}}\n',
            b'{"id":3,"result":{"data":[]}}\n', b'{"id":4,"result":{"data":[]}}\n'])
        asyncio.run(store.scan_codex(proc))
        calls = [json.loads(args.args[0]) for args in proc.stdin.write.call_args_list]
        self.assertEqual([m["method"] for m in calls], ["initialize", "initialized"] + ["thread/list"] * 3)
        pages = [m["params"] for m in calls[2:]]
        self.assertEqual([p["archived"] for p in pages], [False, False, True])
        self.assertEqual([p.get("cursor") for p in pages], [None, "two", None])
        self.assertTrue(all(p["useStateDbOnly"] is False for p in pages))
        self.assertNotIn("private", repr(calls))

    def test_codex_projects_export_only_names_and_roots_and_skip_unavailable_folders(self):
        self.put(CODEX)
        app = self.home / "src"
        mapped = self.vm / "workspace"
        (mapped / "one").mkdir(parents=True)
        (mapped / "two").mkdir()
        (mapped / "outside").symlink_to(self.home, target_is_directory=True)
        db = sqlite3.connect(self.home / ".codex/state_5.sqlite")
        with db:
            db.execute("CREATE TABLE projects(id, name, position, metadata)")
            db.execute("CREATE TABLE project_roots(project_id, path, position)")
            db.executemany("INSERT INTO projects VALUES (?, ?, ?, 'private')",
                           [(1, "Demo", 0), (2, "Missing", 1), (3, "Outside", 2)])
            db.executemany("INSERT INTO project_roots VALUES (?, ?, ?)",
                           [(1, str(app / "two"), 1), (1, str(app / "one"), 0),
                            (2, str(app / "missing"), 0), (3, str(app / "outside"), 0)])
        db.close()
        archive = self.export(["codex"])
        self.assertEqual(set(archive.namelist()), {"manifest.json", CODEX})
        self.assertNotIn(b"private", archive.read("manifest.json"))
        with patch.object(store, "refresh_codex", return_value=True) as refresh:
            result = store.import_archive(self.vm, ["codex"], archive, [(str(app), str(mapped))], guest=True)
            refresh.assert_awaited_once_with(self.vm, [{"name": "Demo",
                "roots": [str(mapped / "one"), str(mapped / "two")]}])
        self.assertEqual(result["codex_projects_skipped"], 2)
        self.assertFalse((mapped / "missing").exists())

    def test_codex_projects_are_idempotent_and_never_replace_destination_settings(self):
        proc = Mock()
        proc.stdin.drain = AsyncMock()
        results = [{}, {"data": []}, {"data": []},
                   {"data": [{"name": "Keep this name", "roots": [{"path": "/mnt/app"}]}]},
                   {"project": {"name": "New"}}]
        proc.stdout.readline = AsyncMock(side_effect=[
            json.dumps({"id": n, "result": value}).encode() for n, value in enumerate(results, 1)])
        fresh = {"name": "New", "roots": ["/mnt/app", "/mnt/other"]}
        asyncio.run(store.scan_codex(proc, [{"name": "Old", "roots": ["/mnt/app"]}, fresh, fresh]))
        calls = [json.loads(args.args[0]) for args in proc.stdin.write.call_args_list]
        self.assertEqual([m["method"] for m in calls[-2:]], ["project/list", "project/create"])
        self.assertEqual(calls[-1]["params"]["name"], "New")
        self.assertEqual(calls[-1]["params"]["roots"], [{"path": p} for p in fresh["roots"]])

    def test_vm_receives_project_names_only_when_codex_is_selected(self):
        self.put(CODEX)
        self.put(CLAUDE)
        projects = [{"name": "Test", "roots": [str(self.home / "app")]}]
        with patch.object(store, "codex_projects", return_value=projects):
            self.export()

        def inspect_subset(name, selected, file, mappings):
            with zipfile.ZipFile(file) as subset:
                store.inspect(subset)
                return json.loads(subset.read("manifest.json"))

        with patch.object(history, "send", side_effect=inspect_subset):
            result = history.restore("lab", ["claude"], self.path, [], False)
            self.assertNotIn("codex_projects", result)
            result = history.restore("lab", ["codex"], self.path, [], False)
            self.assertEqual(result["codex_projects"], projects)

    def test_invalid_codex_project_paths_are_rejected_before_writing(self):
        self.put(CODEX)
        for path in ("../src", "/tmp/../app", "/", "/tmp/\0"):
            with self.subTest(path=path), patch.object(store, "codex_projects",
                    return_value=[{"name": "Test", "roots": [path]}]):
                with self.assertRaises(ValueError):
                    store.import_archive(self.vm, ["codex"], self.export())
                self.assertEqual(list(self.vm.iterdir()), [])

    def test_codex_index_failure_keeps_the_import_and_warns_without_private_details(self):
        self.put(CODEX)
        archive = self.export()
        with patch.object(store, "refresh_codex", side_effect=OSError("private")) as refresh:
            result = store.import_archive(self.vm, ["codex"], archive)
            refresh.assert_awaited_once_with(self.vm, [])
            self.assertTrue(result["codex_index_pending"])
            self.assertTrue((self.vm / CODEX).exists())
            with patch.object(history, "transfer", return_value=result), contextlib.redirect_stdout(io.StringIO()) as out:
                cli.main(["history", "import", str(self.path), "--yes", "--agent", "codex"])
            self.assertIn("Codex", out.getvalue())
            self.assertNotIn("private", out.getvalue())
            self.assertEqual(store.import_archive(self.vm, ["codex"], archive), {"codex": [0, 1]})
            refresh.assert_awaited_once()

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

    def test_portable_vm_export_restores_project_roots_on_a_pc_and_a_different_vm(self):
        mount = "/home/superpair/work/clients"
        path = mount + "/app"
        self.put(CODEX, json.dumps({"type": "session_meta", "payload": {
            "cwd": path, "runtime_workspace_roots": [path]}}).encode(), self.vm)
        project = self.home / "dev/app"
        project.mkdir(parents=True)
        paths = [(str(self.home / "dev"), mount)]
        with patch.object(history, "command", return_value=["fixture"]) as command, \
                patch.object(store, "codex_projects", return_value=[dict(name="App", roots=[path])]), \
                patch.object(history, "receive",
                    side_effect=lambda argv, out: store.export(self.vm, ["codex"], out, command.call_args.args[-1])):
            history.save("vm1", ["codex"], self.path, False, paths)
        self.assertEqual(command.call_args.args[-1], {mount: "dev"})
        with patch.object(store, "refresh_codex", return_value=True) as refresh, \
                patch.object(history.machines, "inspect", side_effect=AssertionError):
            history.transfer("vm1", cli.arguments(["history", "import", str(self.path), "--pc", "--yes", "--agent", "codex"]))
            refresh.assert_awaited_once_with(self.home, [dict(name="App", roots=[str(project)])])
        payload = json.loads((self.home / CODEX).read_text())["payload"]
        self.assertEqual(payload, {"cwd": str(project), "runtime_workspace_roots": [str(project)]})
        with patch.object(history, "send") as send:
            history.restore("vm2", ["codex"], self.path, [(str(self.home / "dev"), "/mnt/other")], False)
            self.assertEqual(store.mapped(path, send.call_args.args[-1]), "/mnt/other/app")

    def test_invalid_reverse_mapping_never_escapes_the_pc_home(self):
        self.put(CODEX)
        for relative in ("/etc", "../path", "x/../y", "", "./path"):
            with self.subTest(relative=relative):
                with self.path.open("wb") as file:
                    store.export(self.home, ["codex"], file, {"/mnt/work": relative})
                with zipfile.ZipFile(self.path) as archive, self.assertRaises(ValueError):
                    store.import_archive(self.vm, ["codex"], archive)
        self.assertEqual(list(self.vm.iterdir()), [])
