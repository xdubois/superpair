"""Explicit, user-initiated transfers. The VM never chooses a host output path."""
from pathlib import Path
import json
import os
import select
import shutil
import stat
import subprocess
import tempfile
import zipfile

from . import config, history_store as store, machines, remote
from .i18n import _


def commands(actions):
    ops = actions.add_parser("history", help=_("transfer local agent conversations")).add_subparsers(
        dest="op", required=True)
    for op, text in (("export", _("save VM conversations to a new private ZIP file")),
                     ("restore", _("restore conversations from a trusted ZIP file")),
                     ("import", _("copy conversations from this PC to the VM"))):
        parser = ops.add_parser(op, help=text, allow_abbrev=False)
        if op != "import":
            parser.add_argument("file", type=Path, metavar=_("FILE"))
        parser.add_argument("--agent", choices=config.CLI_AGENTS, action="append",
                            help=_("select an agent, repeat to select more (default: all)"))
        if op == "restore":
            parser.add_argument("--to-pc", action="store_true", help=_("restore to this PC instead of the VM"))
        if op != "export":
            parser.add_argument("--yes", required=True, action="store_true",
                                help=_("confirm the transfer of sensitive history from a trusted source"))
            parser.add_argument("--map", nargs=2, metavar=(_("OLD"), _("NEW")),
                                help=_("map an absolute project path to its new location"))


def command(name, op, selected, mappings=()):
    # Use the installed copy of the same reader on both ends, including on
    # machines created before this feature. No guest setup or admin key.
    script = Path(store.__file__).read_text()
    argv = remote.command(name, "/usr/bin/python3", "-I", "-B", "-c", script, op,
                          ",".join(selected), json.dumps(mappings))
    return [argv[0], "-o", "StrictHostKeyChecking=yes", *argv[1:]]


def check_status(code):
    if code == os.EX_UNAVAILABLE:
        raise store.OpenCodeError
    store.require(code == 0)


def receive(argv, output):
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, bufsize=0) as process:
        try:
            while True:
                store.require(select.select([process.stdout], [], [], 600)[0])
                chunk = process.stdout.read(256 * 1024)
                if not chunk:
                    break
                store.require(output.tell() + len(chunk) <= store.MAX_TOTAL)
                output.write(chunk)
            check_status(process.wait(timeout=30))
        except BaseException:
            process.kill()
            raise


def save(name, selected, path):
    if path.exists() or path.is_symlink():
        raise FileExistsError
    with tempfile.NamedTemporaryFile(dir=path.parent) as output:
        receive(command(name, "export", selected), output)
        output.seek(0)
        with zipfile.ZipFile(output) as archive:
            _, groups = store.inspect(archive)
        result = {agent: [0, 0] for agent in selected}
        for agent, sid in groups:
            if sid != "plugins":
                result[agent][0] += 1
        if any(n for n, _skipped in result.values()):
            os.link(output.name, path)
        return result


def send(name, selected, file, mappings):
    file.seek(0)
    with tempfile.TemporaryFile() as output:
        process = subprocess.run(command(name, "restore", selected, mappings), stdin=file, stdout=output,
                                 stderr=subprocess.DEVNULL, timeout=3600)
        check_status(process.returncode)
        store.require(output.tell() <= 1024)
        output.seek(0)
        result = json.load(output)
    store.require(set(result) == set(selected))
    for pair in result.values():
        store.require(isinstance(pair, list) and len(pair) == 2 and
                      all(type(n) is int and 0 <= n <= store.MAX_FILES for n in pair))
    return result


def restore(name, selected, path, mappings, local):
    # Never send an unselected agent or extraneous ZIP metadata into a VM.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as original:
        info = os.fstat(original.fileno())
        store.require(stat.S_ISREG(info.st_mode) and info.st_size <= store.MAX_TOTAL)
        with zipfile.ZipFile(original) as archive:
            if local:
                return store.restore(Path.home(), selected, archive, mappings)
            home, groups = store.inspect(archive)
            with tempfile.TemporaryFile() as file:
                with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as subset:
                    subset.writestr("manifest.json", json.dumps({"format": store.FORMAT, "home": home}))
                    for (agent, _sid), names in groups.items():
                        if agent in selected:
                            for member in names:
                                with archive.open(member) as src, subset.open(member, "w") as dst:
                                    shutil.copyfileobj(src, dst, 256 * 1024)
                return send(name, selected, file, mappings)


def transfer(name, args):
    selected = list(dict.fromkeys(args.agent or config.CLI_AGENTS))
    local = getattr(args, "to_pc", False)
    mapping = getattr(args, "map", None)
    if mapping and not all(store.valid_directory(p) for p in mapping):
        raise ValueError(_("Choose two absolute project paths."))
    paths = [mapping] if mapping else []
    if not local:
        current = machines.inspect(name)
        if current["state"] != "running":
            raise RuntimeError(_("Start the VM before transferring conversations."))
        if args.op == "import":
            shares = current["shared_folders"]
            paths.extend((s["source"], s["target"]) for s in sorted(
                shares, key=lambda s: -len(s["source"])))
    try:
        if args.op == "export":
            return save(name, selected, args.file)
        if args.op == "restore":
            return restore(name, selected, args.file, paths, local)
        with tempfile.TemporaryFile() as file:
            store.export(Path.home(), selected, file)
            return send(name, selected, file, paths)
    except store.OpenCodeError:
        raise RuntimeError(_("Check that OpenCode v2 is installed on both machines or deselect OpenCode "
                             "and retry. Existing sessions are kept.")) from None
    except Exception as exc:
        if args.op == "export" and isinstance(exc, FileExistsError):
            raise RuntimeError(_("A file already exists. Choose a new file name.")) from None
        # Parser errors, CLI output and the contents of the remote command can
        # contain private history. Never forward them to the UI or logs.
        raise RuntimeError(_("History transfer failed. Close the agents and check the archive, "
                             "disk space, SSH access and agent versions. You can retry safely.")) from None


def cli(name, args):
    result = transfer(name, args)
    if not any(sum(pair) for pair in result.values()):
        print(_("No conversations found for the selected agents."))
        return
    for key, (count, skipped) in result.items():
        agent = "Antigravity" if key == "gemini" else key
        if args.op == "export":
            print(_("{agent} · exported {count}").format(agent=agent, count=count))
        else:
            print(_("{agent} · added {count} · already present {skipped}").format(
                agent=agent, count=count, skipped=skipped))
    if result.get("gemini", [0])[0]:
        print(_("Antigravity is experimental. Restored chats may not appear in its picker."))
