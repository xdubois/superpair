"""SuperPair CLI, also used by the GTK application."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from .i18n import _, setup_cli
from . import activity, config, graphics, history, install, machines, provision, remote
from . import workspace as ws


def arguments(argv):
    setup_cli()
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(
        prog="spair", allow_abbrev=False,
        description=_("SuperPair · A dedicated Ubuntu VM for you and your coding agents."),
        epilog=_("Run spair to open a shell. On first use, spair opens the setup window. "
                 "Try spair run claude or spair desktop."))
    parser.add_argument("--version", action="version", version=f"SuperPair {ws.VERSION}",
                        help=_("show the application version"))
    parser.add_argument("-m", "--machine", metavar=_("NAME"), help=_("machine to use for this command"))
    parser.add_argument("--help-all", action="help", help=_("show setup, hardware and maintenance commands too"))
    actions = parser.add_subparsers(dest="action", metavar=_("command"))

    # Keep advanced operations callable from scripts and the GTK panel.
    def advanced(name, help_text, **options):
        if "--help-all" in argv:
            options["help"] = help_text
        return actions.add_parser(name, description=help_text, **options)

    actions.add_parser("shell", aliases=["ssh"], help=_("open a terminal as dev"))
    run = actions.add_parser("run", allow_abbrev=False, help=_("run a command or agent in the VM"),
                             description=_("Run a program as dev. Try spair run claude"))
    run.add_argument("-C", "--cwd", metavar=_("DIR"), help=_("working directory inside the VM"))
    run.add_argument("command", nargs=argparse.REMAINDER, metavar=_("COMMAND"))
    actions.add_parser("desktop", help=_("open the Ubuntu desktop"))
    actions.add_parser("gui", help=_("open the SuperPair app"))
    new = actions.add_parser("new", allow_abbrev=False, help=_("create a VM, install tools and select it"),
                             description=_("Downloads several GB. Clipboard and file transfers are on by default."))
    new.add_argument("name", nargs="?", metavar=_("NAME"))
    actions.add_parser("list", help=_("list configured machines"))
    actions.add_parser("use", help=_("select the active machine")).add_argument("name", metavar=_("NAME"))
    actions.add_parser("status", help=_("show current VM resources and status"))
    actions.add_parser("start", help=_("start the VM and apply pending mounts"))
    actions.add_parser("stop", help=_("request a clean shutdown"))
    for name, help_text in {
        "install": _("install shortcuts and SSH aliases for initialized VMs"),
        "templates": _("list available templates"),
        "paths": _("show the machine’s file and volume locations"),
        "create": _("create and start the VM without installing tools"),
        "setup": _("repeat the installation steps and check the VM"),
        "check": _("check graphics, the desktop, tools and browsers"),
        "settings": _("open the libvirt settings in virt-manager"),
        "password": _("show the initial password for dev in a terminal"),
        "admin": _("open a terminal as ops with sudo access"),
    }.items():
        advanced(name, help_text)
    bootstrap = advanced("bootstrap", _("create the VM if needed, install tools and run checks"))
    bootstrap.add_argument("--new-only", action="store_true",
                           help=_("stop if a VM with this name already exists"))
    gpu = advanced("gpu", _("view or select the GPU for 3D rendering")).add_subparsers(
        dest="op", required=True)
    gpu.add_parser("list")
    doctor = actions.add_parser("doctor", help=_("diagnose problems without starting the VM"))
    doctor.add_argument("--json", action="store_true", help=_("print machine-readable results"))
    logs = advanced("logs", _("show recent activity or boot logs"))
    logs.add_argument("--source", choices=("app", "libvirt", "guest"), default="app")
    logs.add_argument("-n", "--lines", type=int, default=80, help=_("number of lines (1 to 500)"))
    logs.add_argument("--json", action="store_true", help=_("print machine-readable results"))
    gpu.add_parser("set").add_argument("mode", help=_("auto, power-save, software or a PCI ID"))
    gpu.add_parser("retry", help=_("retry GPUs on the next VM start"))
    init = advanced("init", _("save settings for a new machine"), allow_abbrev=False)
    for creation in (new, init):
        creation.add_argument("--template", choices=config.templates(), default=config.DEFAULT_TEMPLATE)
        creation.add_argument("--no-3d", action="store_true", help=_("use software rendering without a GPU"))
        creation.add_argument("--dev-sudo", action="store_true",
                              help=_("give dev and its agents passwordless sudo in the new VM"))
        creation.add_argument("--agents", metavar=_("LIST"),
                              help=_("select CLI agents and desktop apps from {agents}, or none (default: all)")
                              .format(agents=", ".join(config.AGENTS)))
        creation.add_argument("--updates", choices=("off", "daily", "weekly"), help=_("automatic update frequency"))
    selection = advanced("machines", _("list and select machines")).add_subparsers(dest="op", required=True)
    selection.add_parser("list")
    selection.add_parser("use").add_argument("name", metavar=_("NAME"))
    conf = advanced("config", _("manage YAML settings and virtual hardware"))
    conf.add_argument("op", choices=("path", "show", "edit", "validate", "diff", "apply"))
    agents = advanced("agents", _("manage agents and desktop apps")).add_subparsers(
        dest="op", required=True)
    agents.add_parser("list").add_argument("--json", action="store_true")
    agents.add_parser("sync", help=_("sync selected tools and the update schedule"))
    agents.add_parser("update", help=_("update selected agents and apps")).add_argument(
        "agent", nargs="?", choices=config.AGENTS)
    history.commands(advanced)
    advanced("shares", _("sync active mounts again")).add_argument("op", choices=("sync",))
    snapshots = advanced("snapshot", _("manage offline snapshots")).add_subparsers(
        dest="op", required=True)
    snapshots.add_parser("list")
    note = snapshots.add_parser("note", help=_("add a local note to a restore point"))
    note.add_argument("label", metavar=_("LABEL"))
    note.add_argument("text", metavar=_("TEXT"))
    snapshots.add_parser("create").add_argument("label", metavar=_("LABEL"))
    restore = snapshots.add_parser("restore")
    restore.add_argument("label", metavar=_("LABEL"))
    restore.add_argument("--yes", action="store_true",
                         help=_("accept the loss of changes made after the snapshot"))
    delete = snapshots.add_parser("delete", help=_("permanently delete one snapshot while the VM is off"))
    delete.add_argument("label", metavar=_("LABEL"))
    delete.add_argument("--yes", action="store_true", required=True, help=_("confirm snapshot deletion"))
    args = parser.parse_args(argv)
    if args.action == "run":
        if args.command[:1] == ["--"]:
            args.command.pop(0)
        if not args.command or not args.command[0]:
            run.error(_("Specify a command to run inside the VM."))
    if args.action == "new" and args.machine is not None and args.name is not None:
        parser.error(_("Give the machine name once, with new or with -m."))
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
            return print(_("Run bootstrap to create the VM."))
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
        rows = remote.inventory(cfg)
        if args.json:
            print(json.dumps(rows))
        else:
            for row in rows:
                status = _("managed") if row["enabled"] else _("unmanaged")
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
    target = args.name if action == "new" and args.name is not None else args.machine
    if action == "new" and target is None and not config.configured_names():
        target = config.FIRST_MACHINE
    name = config.valid_name(target if target is not None else config.active_name())
    if action is None:
        if args.machine or (ws.state_dir(name) / "ssh.conf").is_file():
            action = "shell"
        else:
            if not any(os.environ.get(key) for key in ("DISPLAY", "WAYLAND_DISPLAY", "GDK_BACKEND")):
                raise RuntimeError(_("No desktop available. Run spair new to set up your first VM."))
            action = "gui"
    with activity.operation(name, action, getattr(args, "op", None)):
        return execute(name, action, args)


def execute(name, action, args):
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
            return config.set_active(args.name)
        active = config.active_name()
        names = config.machine_names() if action == "machines" else config.configured_names()
        for machine in names:
            print("*" if machine == active else " ", machine)
        return
    if action in ("new", "init"):
        if config.path(name).exists() or (ws.state_dir(name) / "ssh.conf").exists():
            raise ValueError(_("This machine already exists. Use config edit."))
        cfg = config.from_template(args.template, name)
        if args.no_3d:
            cfg["graphics"] = graphics.settings("software")
        cfg["security"]["dev_sudo"] = args.dev_sudo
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
        print(_("Installing Ubuntu and tools. Clipboard and file transfers are enabled."))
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
        return print(json.dumps(machines.inspect(name), ensure_ascii=False, indent=2))
    if action == "stop":
        machines.verify_domain(name)
        if ws.state(name) == "running":
            print(ws.virsh("shutdown", name))
        return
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
        install.install_ssh(cfg)
        install.launcher()
        integration.unlink(missing_ok=True)
        print(_("Ready. Run spair -m {name} for a terminal or spair -m {name} desktop.").format(name=name))


def entrypoint():
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
