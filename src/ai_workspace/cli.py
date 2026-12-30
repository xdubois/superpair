"""SuperPair CLI, also used by the GTK application."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

from .i18n import _, setup_cli
from . import activity, config, graphics, history, install, machines, provision, remote
from . import workspace as ws


class HelpParser(argparse.ArgumentParser):
    """Decorate only interactive, top-level help, never a program's output."""
    def print_help(self, file=None):
        out = file or sys.stdout
        if self.prog == "spair" and out.isatty() and shutil.get_terminal_size().columns >= 34:
            color = "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
            pink, aqua, lime, gold, reset = (
                ("\033[38;5;211m", "\033[38;5;80m", "\033[38;5;155m", "\033[38;5;221m", "\033[0m")
                if color else ("",) * 5)
            print(f" {pink}/\\___/\\  {gold}+{reset}\n"
                  f"{pink}( o o {aqua}.------.{reset}    SuperPair\n"
                  f"{pink} \\___/{aqua}| {lime}>_   {aqua}|{reset}    {ws.VERSION}\n"
                  f"      {aqua}'------'{reset}\n", file=out)
        super().print_help(file)


def arguments(argv):
    setup_cli()
    argv = sys.argv[1:] if argv is None else argv
    parser = HelpParser(
        prog="spair", allow_abbrev=False,
        description=_("Manage local Ubuntu VMs with SuperPair. Use the default VM or name one, e.g. spair status lab."),
        epilog=_("Run spair to set up your first VM or open a shell. Without a display, use spair new. "
                 "For troubleshooting, run spair doctor or spair logs."))
    parser.add_argument("--version", action="version", version=f"SuperPair {ws.VERSION}",
                        help=_("show the application version"))

    def machine_option(group, dest):
        group.add_argument("-m", "--machine", dest=dest, action="append", metavar=_("NAME"),
                           help=_("machine to use for this command"))

    def vm_command(group, hint=None):
        machine_option(group, "local_machine")
        group.add_argument("target", nargs="?", metavar=_("NAME"), help=hint or _("VM name (default: active VM)"))
        return group

    machine_option(parser, "machine")
    parser.add_argument("--help-all", action="help", help=_("show setup, hardware and maintenance commands too"))
    actions = parser.add_subparsers(dest="action", metavar=_("command"), title=_("Commands"))

    def command(group, name, summary, **options):
        options.setdefault("description", summary)
        return group.add_parser(name, help=summary, allow_abbrev=False, **options)

    # Keep advanced operations callable from scripts and the GTK panel.
    def advanced(name, help_text, **options):
        if "--help-all" in argv:
            options["help"] = help_text
        return actions.add_parser(name, description=help_text, allow_abbrev=False, **options)

    shell = vm_command(advanced("shell", _("start if needed and open a shell as superpair")))
    # Keep the old spelling callable without listing it in the command menu.
    vm_command(actions.add_parser("ssh", description=shell.description, allow_abbrev=False))
    run = command(actions, "run", _("run a program in the VM"),
                  description=_("Run a program as superpair in the VM. Try spair run python3 --version."))
    run.add_argument("-C", "--cwd", metavar=_("DIR"), help=_("working directory inside the VM"))
    run.add_argument("command", nargs=argparse.REMAINDER, metavar=_("COMMAND"),
                     help=_("program and arguments, passed directly to the VM"))
    vm_command(command(actions, "desktop", _("start if needed and open the Ubuntu desktop")))
    command(actions, "gui", _("open the SuperPair app"))
    new = command(actions, "new", _("create, install and select a VM"),
                  description=_("Create and select a VM. Downloads several GB. Clipboard sharing and file "
                                "transfers are enabled by default."))
    vm_command(new, _("the first VM defaults to studio"))
    command(actions, "list", _("list configured machines and mark the default with *"))
    command(actions, "use", _("set the default machine")).add_argument("target", metavar=_("NAME"))
    vm_command(command(actions, "status", _("show VM state and resources as JSON")))
    vm_command(advanced("start", _("start or resume the VM and finish pending changes")))
    vm_command(command(actions, "stop", _("request a clean shutdown and return immediately")))
    update = command(actions, "update", _("update VM tools or check versions with --check"),
                     description=_("Update all selected tools in the VM or specify one. Starts the VM if needed. "
                                   "Use --check on a running VM to see available versions without installing."))
    machine_option(update, "local_machine")
    tool_help = _("one of {tools}. Use gemini for Antigravity CLI (agy)").format(tools=", ".join(config.AGENTS))
    update.add_argument("agent", nargs="?", choices=config.AGENTS, metavar=_("TOOL"),
                        help=tool_help)
    update.add_argument("--check", dest="check_updates", action="store_true",
                        help=_("show available versions without installing anything"))
    update.add_argument("--json", action="store_true", help=_("print --check results as JSON"))
    remove = vm_command(command(actions, "delete", _("permanently delete a powered-off VM after confirmation"),
                                description=_("Use spair delete NAME. Type the name to delete the VM, disk, snapshots, "
                                              "settings and SSH access. Shared folders on this computer are kept.")))
    choice = remove.add_mutually_exclusive_group()
    choice.add_argument("--dry-run", action="store_true", help=_("check the target without deleting anything"))
    choice.add_argument("--confirm", metavar=_("NAME"), help=_("repeat the explicit VM name to skip the prompt"))
    remove.add_argument("--uuid", help=_("require this libvirt UUID as well as the name"))
    doctor = advanced("doctor", _("diagnose problems without starting the VM"),
                      epilog=_("Check this computer and the selected VM. Running VMs are queried as superpair. "
                               "Errors return exit code 1. Warnings and skipped checks alone return 0."))
    vm_command(doctor)
    doctor.add_argument("--json", action="store_true", help=_("print machine-readable results"))
    logs = vm_command(advanced("logs", _("show activity or boot logs")))
    logs.add_argument("--source", choices=("app", "libvirt", "guest"), default="app",
                      help=_("default: app. Guest logs require a running VM and use the ops account."))
    logs.add_argument("-n", "--lines", type=int, default=80, help=_("number of lines (1 to 500, default: 80)"))
    logs.add_argument("--json", action="store_true", help=_("print machine-readable results"))
    for name, help_text in {
        "install": _("install host shortcuts and SSH aliases for the selected VM when initialized"),
        "templates": _("list available templates"),
        "paths": _("show the machine’s file and volume locations"),
        "create": _("create and start the VM without installing tools"),
        "setup": _("start if needed, reconfigure Ubuntu and its tools, then check the VM"),
        "check": _("start if needed and test the desktop, tools, browsers and active 3D acceleration"),
        "settings": _("open the libvirt settings in virt-manager"),
        "password": _("show the initial password for superpair in a terminal"),
        "admin": _("start if needed and open a shell as ops with passwordless sudo inside the VM"),
    }.items():
        sub = advanced(name, help_text)
        if name != "templates":
            vm_command(sub)
    bootstrap = advanced("bootstrap", _("create the VM if needed, configure and check it, then install host "
                                        "shortcuts"))
    vm_command(bootstrap)
    bootstrap.add_argument("--new-only", action="store_true",
                           help=_("stop if a VM with this name already exists"))
    advanced("rename", _("rename a saved machine before creating the VM")).add_argument(
        "new_name", metavar=_("NEW_NAME"))
    gpu = advanced("gpu", _("view or select the GPU for 3D rendering")).add_subparsers(
        dest="op", required=True)
    command(gpu, "list", _("list host GPUs and the saved selection"))
    command(gpu, "set", _("save the graphics mode for the next cold start")).add_argument(
        "mode", help=_("auto, power-save, software or a PCI ID"))
    command(gpu, "retry", _("retry GPUs on the next VM start"))
    init = advanced("init", _("save settings only. Use spair -m NAME bootstrap --new-only to install"))
    vm_command(init)
    for creation in (new, init):
        creation.add_argument("--template", choices=config.templates(), default=config.DEFAULT_TEMPLATE)
        creation.add_argument("--no-3d", action="store_true", help=_("use software rendering without a GPU"))
        creation.add_argument("--no-clipboard", action="store_true", help=_("disable shared clipboard"))
        creation.add_argument("--no-file-transfer", action="store_true", help=_("disable file transfers"))
        creation.add_argument("--dev-sudo", action="store_true",
                              help=_("give superpair and its agents passwordless sudo in the new VM"))
        creation.add_argument("--agents", metavar=_("LIST"),
                              help=_("select CLI agents and desktop apps from {agents}, or none (default: all). "
                                     "Use gemini for Antigravity CLI (agy)")
                              .format(agents=", ".join(config.AGENTS)))
        creation.add_argument("--updates", choices=("off", "daily", "weekly"), help=_("automatic update frequency"))
    selection = advanced("machines", _("list and select machines")).add_subparsers(dest="op", required=True)
    command(selection, "list", _("list configured machines and mark the default with *"))
    command(selection, "use", _("set the default machine")).add_argument("target", metavar=_("NAME"))
    conf = advanced("config", _("manage YAML settings and virtual hardware")).add_subparsers(
        dest="op", required=True)
    for name, text in {
        "path": _("print the path to the machine settings"),
        "show": _("show saved settings or template defaults as YAML"),
        "edit": _("edit and validate YAML. Changes are saved without applying them"),
        "validate": _("check the settings and shared folder paths"),
        "diff": _("compare hardware and sharing settings with the VM. Software is excluded"),
        "apply": _("apply hardware and sharing changes while powered off. Disk growth is irreversible"),
    }.items():
        command(conf, name, text)
    agents = advanced("agents", _("manage agents and desktop apps")).add_subparsers(
        dest="op", required=True)
    inventory = command(agents, "list", _("show installed versions and the saved selection in a running VM"))
    inventory.add_argument("--json", action="store_true", help=_("print machine-readable results"))
    inventory.add_argument("--check-updates", action="store_true",
                           help=_("check public registries and signed desktop app repositories"))
    command(agents, "sync", _("start if needed, install selected tools and apply the schedule. "
                              "Deselected tools and data are kept"))
    command(agents, "update", _("start if needed and update one selected tool or all selected tools")).add_argument(
        "agent", nargs="?", choices=config.AGENTS, metavar=_("TOOL"), help=tool_help)
    history.commands(advanced)
    shares = advanced("shares", _("manage shared folders")).add_subparsers(dest="op", required=True)
    command(shares, "sync", _("start if needed and remount the folders already attached to the VM"))
    snapshots = advanced("snapshot", _("manage offline snapshots")).add_subparsers(
        dest="op", required=True)
    command(snapshots, "list", _("list offline snapshots and local notes"))
    note = command(snapshots, "note", _("save a local note of up to 200 characters"))
    note.add_argument("label", metavar=_("LABEL"))
    note.add_argument("text", metavar=_("TEXT"))
    command(snapshots, "create", _("save the powered-off VM. Shared folders are excluded")).add_argument(
        "label", metavar=_("LABEL"))
    restore = command(snapshots, "restore", _("restore the powered-off VM. Later changes will be lost. "
                                               "Shared folders are unaffected"))
    restore.add_argument("label", metavar=_("LABEL"))
    restore.add_argument("--yes", action="store_true", required=True,
                         help=_("accept the loss of changes made after the snapshot"))
    delete = command(snapshots, "delete", _("delete a snapshot and its note while powered off. "
                                             "Keep the current disk and other snapshots"))
    delete.add_argument("label", metavar=_("LABEL"))
    delete.add_argument("--yes", action="store_true", required=True, help=_("confirm snapshot deletion"))
    args = parser.parse_args(argv)
    if args.action == "run":
        if args.command[:1] == ["--"]:
            args.command.pop(0)
        if not args.command or not args.command[0]:
            run.error(_("Specify a command to run inside the VM."))
    names = (args.machine or []) + (getattr(args, "local_machine", None) or [])
    if getattr(args, "target", None) is not None:
        names.append(args.target)
    if len(names) > 1:
        parser.error(_("Give the machine name only once, as an argument or with -m."))
    args.machine = names[0] if names else None
    if args.action == "delete" and args.confirm is not None and not args.machine:
        remove.error(_("Specify the VM twice, e.g. spair delete lab --confirm lab."))
    if args.action == "update":
        if args.json and not args.check_updates:
            update.error(_("--json requires --check."))
        # Reuse the same operations and activity records as the software panel.
        args.action = "agents"
        args.op = "list" if args.check_updates else "update"
    return args


def edit(name):
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "sensible-editor"
    path = config.path(name)
    original = path.read_bytes() if path.exists() else None
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / path.name
        file.write_bytes(original if original is not None else config.dumps(config.load(name)).encode())
        subprocess.run([*shlex.split(editor), str(file)], check=True)
        cfg = config.parse(file.read_text())
        if cfg["name"] != name:
            raise ValueError(_("Use init to create another machine."))
        if (path.read_bytes() if path.exists() else None) != original:
            raise RuntimeError(_("The settings changed while you were editing them."))
        print(config.save(cfg))


def configuration(name, op):
    if op == "path":
        return print(config.path(name))
    if op == "edit":
        return edit(name)
    cfg = config.load(name)
    if op == "show":
        return print(config.dumps(cfg), end="")
    config.validate(cfg)
    if op == "validate":
        return print(_("Valid configuration"))
    if op == "diff":
        current = machines.inspect(name)
        if current["state"] == "missing":
            if ws.pending_step(name, "missing"):
                raise RuntimeError(_("Local files exist but the VM is missing."))
            return print(_("To create this VM, run spair -m {machine} bootstrap --new-only.").format(machine=name))
        changes = machines.diff(cfg, current)
    else:
        state = ws.state_dir(name)
        if not (state / "ssh.conf").is_file():
            raise RuntimeError(
                _("Local state is missing. Apply the settings from the account that created the VM."))
        changes = machines.apply(cfg)
        for key, task in (("resources.disk", "grow"), ("shared_folders", "shares")):
            if key in changes:
                (state / task).touch(mode=0o600)
    for key, (before, after) in changes.items():
        print(f"{key}  {before} → {after}")
    print(_("No hardware changes.") if not changes else
          _("Settings applied.") if op == "apply" else _("The libvirt settings differ from the YAML configuration."))


def manage_agents(cfg, args):
    if args.op == "list":
        rows = remote.inventory(cfg, getattr(args, "agent", None))
        if args.check_updates:
            remote.check_updates(cfg, rows)
        if args.json:
            print(json.dumps(rows))
        else:
            for row in rows:
                status = _("managed") if row["enabled"] else _("unmanaged")
                if args.check_updates:
                    print(f'{row["name"]:<16} {remote.version_status(row)} · {status}')
                else:
                    unknown = _("Version unavailable") if row["installed"] else _("not installed")
                    print(row["name"], row["version"] or unknown, status)
    elif args.op == "sync":
        pending = ws.state_dir(cfg["name"]) / "pending-sync"
        remote.agents(cfg, "install")
        pending.unlink(missing_ok=True)
    else:
        remote.agents(cfg, "update", args.agent)


def main(argv=None):
    args = arguments(argv)
    action = args.action
    target = args.machine
    if action == "new" and target is None:
        if config.configured_names():
            raise ValueError(_("Choose a name for the new VM. Run spair new NAME."))
        target = config.FIRST_MACHINE
    name = config.valid_name(target if target is not None else config.active_name())
    if action is None:
        if args.machine or (ws.state_dir(name) / "ssh.conf").is_file():
            action = "shell"
        else:
            if not any(os.environ.get(key) for key in ("DISPLAY", "WAYLAND_DISPLAY", "GDK_BACKEND")):
                raise RuntimeError(_("No desktop available. Run spair new to set up your first VM."))
            action = "gui"
    try:
        with activity.operation(name, action, getattr(args, "op", None)):
            return execute(name, action, args)
    except KeyboardInterrupt:
        if action in ("new", "create", "setup", "bootstrap"):
            print(_("\nInstallation interrupted. Check spair -m {machine} doctor before continuing.")
                  .format(machine=name), file=sys.stderr)
            return 130
        raise


def execute(name, action, args):
    if action == "rename":
        provision.rename_draft(name, args.new_name)
        return print(_("Machine renamed to {name}").format(name=args.new_name))
    if action == "history":
        return history.cli(name, args)
    if action in ("doctor", "logs"):
        from . import diagnostics
        return diagnostics.cli(name, args)
    if action == "gui":
        from .launcher import run
        return run(name)
    if action == "paths":
        return print(json.dumps(ws.locations(name), ensure_ascii=False, indent=2))
    if action == "gpu":
        if args.op == "retry":
            graphics.retry()
            return print(_("SuperPair will retry the GPUs on the next cold start."))
        cfg = config.load(name)
        if args.op == "set":
            if args.mode not in graphics.MODES:
                graphics.candidates(args.mode)
            cfg["graphics"] = graphics.settings(args.mode)
            config.save(cfg)
            return print(_("GPU selection saved. The change takes effect on the next cold start."))
        print(_("Configured GPU"), graphics.mode(cfg), sep="  ")
        for card in graphics.devices():
            status = " · " + _("3D initialization failed in libvirt") if graphics.failed(card) else ""
            print(f"{card['id']}  {card['label']}  {card['node']}  {card['driver']}{status}")
        return
    if action == "templates":
        return print(*config.templates(), sep="\n")
    if action in ("machines", "list", "use"):
        if action == "use" or getattr(args, "op", None) == "use":
            return config.set_active(name)
        active = config.active_name()
        for machine in config.configured_names():
            label = machine
            if sys.stdout.isatty() and not ws.state_dir(machine).exists():
                label += " · " + _("settings only")
            print("*" if machine == active else " ", label)
        return
    if action in ("new", "init"):
        if config.path(name).exists() or (ws.state_dir(name) / "ssh.conf").exists():
            raise ValueError(_("Settings or files already exist for {machine}. Check spair -m {machine} doctor.")
                             .format(machine=name))
        cfg = config.from_template(args.template, name)
        if args.no_3d:
            cfg["graphics"] = graphics.settings("software")
        cfg["security"]["dev_sudo"] = args.dev_sudo
        if args.no_clipboard:
            cfg["security"]["clipboard"] = False
        if args.no_file_transfer:
            cfg["security"]["file_transfer"] = False
        if args.agents is not None:
            agents = [] if args.agents == "none" else args.agents.split(",")
            if len(set(agents)) != len(agents) or not set(agents).issubset(config.AGENTS):
                raise ValueError(_("Choose agents from {agents} without duplicates, or use none.")
                                 .format(agents=", ".join(config.AGENTS)))
            cfg["agents"] = {key: key in agents for key in config.AGENTS}
        if args.updates:
            cfg["updates"]["enabled"] = args.updates != "off"
            if args.updates != "off":
                cfg["updates"]["channel"] = args.updates
        path = config.save(cfg, new=True)
        if action == "init":
            return print(path)
        print(_("Installing Ubuntu and tools on {machine}.").format(machine=name))
        if cfg["security"]["clipboard"]:
            print(_("Agents can read text you copy on this computer."))
        if cfg["security"]["file_transfer"]:
            print(_("You can drag files into the VM."))
        with activity.operation(name, "bootstrap"):
            provision.create(cfg)
            finish_setup(cfg)
        return config.set_active(name)
    if action == "config":
        return configuration(name, args.op)
    if action == "password":
        if not sys.stdout.isatty():
            raise RuntimeError(_("The password can only be shown in an interactive terminal."))
        return print((ws.state_dir(name) / "desktop-password").read_text().strip())
    if action == "status":
        return print(json.dumps(machines.inspect(name, sample_cpu=True), ensure_ascii=False, indent=2))
    if action == "delete":
        from . import removal
        if config.path(name).is_file() and not ws.state_dir(name).exists():
            provision.require_unallocated(name)
            raise ValueError(_("Only settings exist for {machine}. Run spair -m {machine} bootstrap --new-only "
                               "to install, or remove {path} to discard the settings.")
                             .format(machine=name, path=config.path(name)))
        confirmation = args.confirm
        if not args.dry_run and confirmation is None:
            if not sys.stdin.isatty():
                raise ValueError(_("Repeat the machine name with --confirm NAME."))
            domain = machines.require_off(name)
            if args.uuid is None:
                args.uuid = domain.findtext("uuid")
            print(removal.warning(name))
            try:
                confirmation = input(_("Type {machine} to confirm deletion: ").format(machine=name))
            except (EOFError, KeyboardInterrupt):
                raise ValueError(_("Deletion canceled.")) from None
        removal.delete(name, confirmation, expected_uuid=args.uuid, dry_run=args.dry_run)
        if args.dry_run:
            return print(_("Preview only. Deleting {machine} would remove its disk, snapshots, settings "
                           "and SSH access. Shared folders would be kept.").format(machine=name))
        return print(_("Deleted {machine}.").format(machine=name))
    if action == "stop":
        machines.verify_domain(name)
        state = ws.state(name)
        if state == "shut off":
            return print(_("{machine} is already off.").format(machine=name))
        if state == "paused":
            raise RuntimeError(_("Resume with spair -m {machine} start before requesting shutdown.")
                               .format(machine=name))
        if state != "running":
            raise RuntimeError(_("Cannot request shutdown in state {state}.").format(state=state))
        ws.virsh("shutdown", name)
        return print(_("Shutdown requested for {machine}. Check spair -m {machine} status.").format(machine=name))
    if action == "snapshot":
        if args.op == "list":
            for label in machines.snapshot_list(name):
                note = machines.snapshot_note(name, label)
                print(f"{label}  ·  {note}" if note else label)
        elif args.op == "note":
            print(machines.snapshot_note(name, args.label, args.text))
        elif args.op == "create":
            print(machines.snapshot_create(name, args.label))
        elif args.op == "delete":
            print(machines.snapshot_delete(name, args.label, confirm=args.yes))
        else:
            print(machines.snapshot_restore(name, args.label, confirm=args.yes))
        return
    if action in ("desktop", "settings"):
        if action == "desktop":
            remote.start(name)
            activity.stage(_("Opening desktop"))
            option = "--show-domain-console"
        else:
            machines.verify_domain(name)
            option = "--show-domain-editor"
        os.execlp("virt-manager", "virt-manager", "-c", ws.URI, option, name)
    if action == "start":
        return remote.start(name)
    if action in ("shell", "ssh", "admin", "run"):
        with activity.operation(name, "start"):
            remote.start(name, connect=True)
        if action == "run":
            tty = sys.stdin.isatty() and sys.stdout.isatty()
            command = remote.user_command(name, args.command, cwd=args.cwd, tty=tty)
        else:
            alias = list(ws.aliases(name))[action == "admin"]
            command = ws.ssh(alias, name=name)
        return os.execvp("ssh", command)
    cfg = config.load(name)
    if action == "install":
        install.launcher()
        if (ws.state_dir(name) / "known_hosts").is_file():
            install.install_ssh(cfg)
            (ws.state_dir(name) / "pending-install").unlink(missing_ok=True)
        elif (ws.state_dir(name) / "pending-install").is_file():
            raise RuntimeError(_("Missing SSH files."))
        return
    if action in ("create", "bootstrap"):
        if not config.path(name).exists():
            config.save(cfg)
        if action == "create" or args.new_only or machines.inspect(name)["state"] == "missing":
            provision.create(cfg)
        if action == "create":
            return print(_("VM started. Run spair -m {name} setup to install the software.").format(name=name))
    if action == "agents" and args.op == "list":
        if machines.inspect(name)["state"] != "running":
            raise RuntimeError(_("Start the VM to check installed versions."))
        return manage_agents(cfg, args)
    if action == "agents" and args.op == "update":
        # Reject an unselected tool before starting a stopped VM.
        remote.selected(cfg, args.agent)
        if not any(cfg["agents"].values()):
            raise ValueError(_("Select at least one tool in Software and updates first."))
    if action in ("setup", "bootstrap"):
        return finish_setup(cfg, shortcuts=action == "bootstrap")
    if action == "agents" and args.op == "sync" and ws.state_dir(name).is_dir():
        config.write_private(ws.state_dir(name) / "pending-sync", "")
    remote.start(name, connect=True)
    if action == "agents":
        manage_agents(cfg, args)
    elif action == "shares":
        remote.deploy(name)
        remote.sync_shares(name)
    elif action == "check":
        remote.check(cfg)


def finish_setup(cfg, *, shortcuts=True):
    name = cfg["name"]
    directory = ws.state_dir(name)
    setup = directory / "pending-setup"
    integration = directory / "pending-install"
    if shortcuts and directory.is_dir():
        config.write_private(setup, "")
    remote.start(name, connect=True)
    remote.setup(cfg)
    if setup.is_file():
        config.write_private(integration, "")
        setup.unlink()
    (directory / "pending-sync").unlink(missing_ok=True)
    if shortcuts:
        activity.stage(_("Installing shortcuts…"), "shortcuts")
        install.install_ssh(cfg)
        install.launcher()
        integration.unlink(missing_ok=True)
        print(_("Ready. Run spair -m {name} for a terminal or spair -m {name} desktop.").format(name=name))


def entrypoint():
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print(_("\nInterrupted."), file=sys.stderr)
        sys.exit(130)
    except subprocess.TimeoutExpired:
        sys.exit(_("The operation timed out. Check the connection and try again."))
    except subprocess.SubprocessError:
        sys.exit(_("A command failed. Run spair doctor to check the VM."))
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit(_("Unexpected error. Run spair doctor to check the VM."))
