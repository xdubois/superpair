"""Settings edit the validated YAML. The main panel applies hardware changes explicitly."""
import datetime
import json
import subprocess
from copy import deepcopy
from functools import cache

from . import config, graphics, machines, workspace
from .i18n import _
from .ui_common import Adw, GLib, Gtk, Sheet, background, button, confirm, icon_button, label, row
from gi.repository import GObject

AGENT_LABELS = {"codex": "Codex CLI", "claude": "Claude Code", "vibe": "Mistral Vibe",
                "opencode": "OpenCode", "gemini": "Antigravity CLI",
                "chatgpt": "ChatGPT Desktop (Codex)", "claude-desktop": "Claude Desktop",
                "antigravity-app": "Antigravity App"}
AGENT_GROUPS = ((_("Command-line agents"), config.CLI_AGENTS), (_("Desktop apps"), config.DESKTOP_APPS))
RESOURCE_LABELS = {"cpu": _("Virtual CPUs"), "memory": _("Memory (GiB)"), "disk": _("Disk (GiB)")}
PERIODS = ("off", "daily", "weekly")


@cache
def software_styles(display):
    # Keep both tool groups and the schedule visible at the default window size.
    provider = Gtk.CssProvider()
    provider.load_from_string("""
        .software-settings row > box.header { min-height: 42px; }
        .software-settings row > box.header > box.title { margin: 3px 0; border-spacing: 2px; }
    """)
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def combo(title, items, selected=0):
    return Adw.ComboRow(title=title, model=Gtk.StringList.new(items), selected=selected)


def resource_fields(add, resources, disk_min=0):
    fields = {}
    for key, (low, high) in config.LIMITS.items():
        if key == "disk":
            low = max(low, disk_min)
        widget = Adw.SpinRow.new_with_range(low, high, 1)
        widget.set_title(RESOURCE_LABELS[key])
        widget.set_numeric(True)
        widget.set_value(resources[key])
        add(widget)
        fields[key] = widget
    return fields


def values(fields):
    return {key: round(widget.get_value()) for key, widget in fields.items()}


def gpu_field(mode):
    labels = graphics.MODES.copy()
    devices = graphics.devices()
    names = [card["label"] for card in devices]
    for card in devices:
        name = card["label"]
        labels[card["id"]] = name if names.count(name) == 1 else name + " · " + card["id"][9:]
    if mode not in labels:
        labels[mode] = _("Missing GPU · {mode}").format(mode=mode)
    ids = list(labels)
    return ids, combo(_("Graphics card"), list(labels.values()), ids.index(mode))


def update_field(updates, title):
    selected = PERIODS.index(updates["channel"]) if updates["enabled"] else 0
    return combo(title, [_("Disabled"), _("Daily"), _("Weekly")], selected)


def sharing_fields(add, security):
    fields = {}
    for key, title, hint in (
            ("clipboard", _("Shared clipboard"), _("Copy and paste between this computer and the VM.")),
            ("file_transfer", _("File transfer"), _("Drag files into the VM."))):
        widget = Adw.SwitchRow(title=title, subtitle=hint, active=security[key])
        add(widget)
        fields[key] = widget
    return fields


def set_software(cfg, agents, period):
    cfg["agents"] = {key: field.get_active() for key, field in agents.items()}
    frequency = PERIODS[period.get_selected()]
    cfg["updates"]["enabled"] = frequency != "off"
    if frequency != "off":
        cfg["updates"]["channel"] = frequency


def sharing_summary(cfg):
    folders = cfg["shared_folders"]
    writable = sum(not share["readonly"] for share in folders)
    return _("Shared folders   {total} total, {writable} writable").format(total=len(folders), writable=writable)


def confirm_creation(parent, cfg, action):
    name = cfg["name"]
    details = [_("{cpu} vCPU · {memory} GiB RAM · {disk} GiB disk").format(**cfg["resources"])]
    selected = [title for key, title in AGENT_LABELS.items() if cfg["agents"][key]]
    details.append(", ".join(selected) if selected else _("No preinstalled agents"))
    if cfg["security"]["dev_sudo"]:
        details.append(_("Administrator access is on. The dev account and its agents can change "
                         "or delete anything in the VM without a password."))
    if cfg["security"]["clipboard"]:
        details.append(_("Agents can read text you copy on this computer."))
    if cfg["shared_folders"]:
        details.append(sharing_summary(cfg))
    details.append(_("Setup downloads Ubuntu and adds shortcuts and SSH aliases to this computer."))
    confirm(parent, _("Create “{name}”?").format(name=name), "\n\n".join(details),
            _("Create and install"), action, destructive=cfg["security"]["dev_sudo"])


class NewMachine(Sheet):
    def __init__(self, owner, name=""):
        super().__init__(owner, _("New machine"))
        software_styles(self.get_display())
        self.body.add_css_class("software-settings")
        cfg = config.from_template()
        self.header.set_title_widget(Adw.WindowTitle(title=self.get_title(), subtitle="Ubuntu Dev · 26.04 LTS"))
        self.body.set_spacing(8)
        self.body.set_margin_bottom(6)
        group = self.group()
        self.name = Adw.EntryRow(title=_("Machine name"), text=name)
        group.add(self.name)

        self.agents = {}
        self.toggles = {}
        for heading, keys in AGENT_GROUPS:
            group = self.group(heading)
            toggle = button("", lambda names=keys: self.toggle_all(names), "flat")
            self.toggles[keys] = toggle
            group.set_header_suffix(toggle)
            grid = Gtk.Grid(column_homogeneous=True, column_spacing=8,
                            margin_start=10, margin_end=10, margin_top=4, margin_bottom=4)
            for i, key in enumerate(keys):
                field = Gtk.CheckButton(label=AGENT_LABELS[key], active=cfg["agents"][key], height_request=30)
                self.agents[key] = field
                field.connect("toggled", self.update_toggle, keys)
                grid.attach(field, i % 2, i // 2, 1, 1)
            card = Gtk.Box(css_classes=["card"], orientation=Gtk.Orientation.VERTICAL)
            card.append(grid)
            group.add(card)
            self.update_toggle(None, keys)

        group = self.group()
        self.period = update_field(cfg["updates"], _("Automatic updates"))
        group.add(self.period)
        self.hardware = Adw.ExpanderRow(title=_("Resources"), use_markup=False)
        group.add(self.hardware)
        self.resources = resource_fields(self.hardware.add_row, cfg["resources"])
        self.gpu_ids, self.gpu = gpu_field(cfg["graphics"]["gpu"])
        self.hardware.add_row(self.gpu)
        for field in self.resources.values():
            field.connect("notify::value", self.update_resources)
        self.update_resources()
        self.sharing = Adw.ExpanderRow(title=_("Sharing with the host"))
        group.add(self.sharing)
        self.switches = sharing_fields(self.sharing.add_row, cfg["security"])
        for field in self.switches.values():
            field.connect("notify::active", self.update_sharing)
        self.update_sharing()
        self.dev_sudo = Adw.SwitchRow(title=_("Administrator access"),
                                     subtitle=_("Let dev and its agents use sudo without a password."),
                                     active=cfg["security"]["dev_sudo"])
        group.add(self.dev_sudo)
        self.set_content_height(654)
        self.action(_("Save settings"), self.save)
        self.action(_("Create VM…"), self.review, True)

    def update_resources(self, *_args):
        self.hardware.set_subtitle(_("{cpu} vCPU · {memory} GiB RAM · {disk} GiB disk")
                                   .format(**values(self.resources)))

    def update_toggle(self, _field, keys):
        active = all(self.agents[key].get_active() for key in keys)
        self.toggles[keys].set_label(_("Deselect all") if active else _("Select all"))

    def update_sharing(self, *_args):
        enabled = [field.get_title() for field in self.switches.values() if field.get_active()]
        self.sharing.set_subtitle(" · ".join(enabled) or _("Disabled"))

    def toggle_all(self, keys):
        active = not all(self.agents[key].get_active() for key in keys)
        for key in keys:
            self.agents[key].set_active(active)

    def draft(self):
        name = config.valid_name(self.name.get_text().strip())
        if config.path(name).exists() or (workspace.state_dir(name) / "ssh.conf").exists():
            raise ValueError(_("This name is already in use. Choose another one."))
        cfg = config.from_template(name=name)
        cfg["resources"] = values(self.resources)
        cfg["graphics"]["gpu"] = self.gpu_ids[self.gpu.get_selected()]
        cfg["security"].update({key: widget.get_active() for key, widget in self.switches.items()})
        cfg["security"]["dev_sudo"] = self.dev_sudo.get_active()
        set_software(cfg, self.agents, self.period)
        return config.validate(cfg)

    def review(self):
        try:
            draft = self.draft()
        except (ValueError, OSError, RuntimeError) as error:
            return self.fail(error)
        confirm_creation(self, draft, lambda: self.save(draft))

    def save(self, approved=None):
        try:
            cfg = self.draft()
            if approved is not None and approved != cfg:
                return self.fail(_("The file has changed. Review the settings before continuing."))
            config.save(cfg, new=True)
        except (ValueError, OSError, RuntimeError) as error:
            return self.fail(error)
        self.close()
        if not self.owner.select(cfg["name"]):
            return
        if approved is not None:
            self.owner.create_machine(cfg)
        else:
            self.owner.message(_("Settings saved. Select “Create VM” to start setup."))


class Editor(Sheet):
    def __init__(self, owner, title):
        super().__init__(owner, title)
        self.original = deepcopy(owner.cfg)

    def save(self, cfg, message=_("Settings saved")):
        try:
            if self.owner.status == "unknown":
                raise ValueError(_("VM status unknown. Try again when connected."))
            if cfg["name"] != self.owner.machine:
                raise ValueError(_("Create a new machine to use a different name."))
            if self.owner.status != "missing":
                machines.require_dev_sudo(cfg, self.owner.live.get("dev_sudo", False))
                if cfg["network"] != self.original["network"]:
                    raise ValueError(_("You can’t change an existing VM’s network."))
                if cfg["resources"]["disk"] < (self.owner.live.get("disk") or 0):
                    raise ValueError(_("You can’t shrink an existing disk."))
            if config.load(self.owner.machine) != self.original:
                raise ValueError(_("The file has changed. Reopen settings before continuing."))
            config.save(cfg)
        except (ValueError, OSError, RuntimeError) as error:
            self.fail(error)
            return False
        self.owner.cfg = cfg
        self.owner.changes = machines.diff(cfg, self.owner.live)
        self.owner.paint()
        self.close()
        if message:
            self.owner.message(message)
        return True


class Locations(Sheet):
    def __init__(self, owner):
        super().__init__(owner, _("File locations"))
        self.set_content_height(628)
        files = workspace.locations(owner.machine)
        volumes = self.group(_("Virtual machine"))
        personal = self.group(_("Settings and credentials"))
        for key, title in (("disk", _("Disk and internal snapshots")), ("seed", _("Cloud-init drive")),
                           ("libvirt", _("libvirt connection")), ("config", _("YAML configuration")),
                           ("active", _("Active machine")), ("state", _("Private credentials")),
                           ("cache", _("Downloaded images and GPU cache")), ("log", _("Activity log"))):
            if files[key]:
                item = Adw.ActionRow(title=title, subtitle=files[key], use_markup=False,
                                     subtitle_selectable=True, subtitle_lines=1, tooltip_text=files[key])
                item.add_suffix(icon_button("edit-copy-symbolic", _("Copy path"),
                                           lambda value=files[key]: self.get_clipboard().set(value)))
                (volumes if key in ("disk", "seed", "libvirt") else personal).add(item)


class Hardware(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Settings"))
        self.set_content_height(560)
        group = self.group(_("Resources"))
        current = self.current = owner.live
        self.resources = resource_fields(group.add, self.original["resources"], current.get("disk") or 0)
        if all(current.get(k) for k in self.resources) and any(
                current[k] != self.original["resources"][k] for k in self.resources):
            group.set_header_suffix(button(_("Read from VM"), self.import_resources, "flat"))
        self.gpu_ids, self.gpu = gpu_field(self.original["graphics"]["gpu"])
        group.add(self.gpu)
        security = self.group(_("Sharing with the host"))
        self.switches = sharing_fields(security.add, self.original["security"])
        advanced = Adw.PreferencesGroup(width_request=270)
        self.advanced = Gtk.MenuButton(label=_("Advanced"), popover=Gtk.Popover(child=advanced))
        self.header.pack_start(self.advanced)

        def item(title, icon, callback, subtitle=""):
            def activate():
                self.advanced.popdown()
                callback()
            row(advanced, title, icon, activate, subtitle)

        item(_("File locations"), "folder-open-symbolic", lambda: Locations(owner).present(self))
        item(_("Edit YAML"), "document-edit-symbolic", self.edit_yaml)
        if owner.status != "missing":
            item(_("Open virt-manager"), "preferences-system-symbolic", lambda: owner.launch("settings"))
            starts_vm = _("Starts the VM") if owner.status != "running" else ""
            item(_("Check 3D and tools"), "system-search-symbolic",
                 lambda: self.maintenance("check", _("Desktop, 3D and tools verified")), starts_vm)
            item(_("Run setup again"), "view-refresh-symbolic", self.retry, starts_vm)
        self.action(_("Save"), lambda: self.save(self.read_form()), True)

    def maintenance(self, command, success):
        if self.read_form() != self.original:
            return self.fail(_("Save your changes before running maintenance."))
        self.close()
        self.owner.command([command], success)

    def retry(self):
        confirm(self, _("Run setup again?"),
                _("Sign out of the VM’s desktop. Setup will configure Ubuntu GNOME and the tools "
                  "again, then install shortcuts and SSH aliases on the host."),
                _("Run again"), lambda: self.maintenance("bootstrap", _("VM configured")))

    def import_resources(self):
        for key, field in self.resources.items():
            field.set_value(self.current[key])

    def read_form(self):
        cfg = deepcopy(self.original)
        cfg["resources"] = values(self.resources)
        cfg["graphics"]["gpu"] = self.gpu_ids[self.gpu.get_selected()]
        cfg["security"].update({key: widget.get_active() for key, widget in self.switches.items()})
        return cfg

    def edit_yaml(self):
        if self.read_form() != self.original:
            return self.fail(_("Save your changes before opening the YAML editor."))
        self.close()
        self.owner.sheet(YamlEditor)


class YamlEditor(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Edit YAML"))
        self.body.append(label(_("Keep secrets out of this file. Comments are removed when saving."),
                               "caption", "dim-label", wrap=True))
        self.editor = Gtk.TextView(monospace=True, accepts_tab=False, top_margin=10, left_margin=10,
                                   bottom_margin=10, right_margin=10)
        self.editor.get_buffer().set_text(config.dumps(self.original))
        scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=245, child=self.editor,
                                    css_classes=["card"])
        self.body.append(scroll)
        self.action(_("Validate and save"), self.submit, True)

    def submit(self):
        buf = self.editor.get_buffer()
        try:
            cfg = config.parse(buf.get_text(*buf.get_bounds(), False))
        except (ValueError, RuntimeError, OSError) as error:
            return self.fail(error)
        changed = any(cfg[k] != self.original[k] for k in ("agents", "updates"))
        self.save(cfg, _("Apply the selection under “Agents, apps and updates”.") if changed else _("YAML saved"))


class Shares(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Shared folders"))
        self.set_content_height(440)
        self.shares = deepcopy(self.original["shared_folders"])
        self.items = self.group(description=_("Agents can read shared files. Write access also lets them "
                                             "change or delete files on this computer."))
        self.rows = []
        self.populate()
        self.action(_("Add…"), lambda: self.edit(None))
        self.action(_("Save"), self.submit, True)

    def populate(self):
        for widget in self.rows:
            self.items.remove(widget)
        self.rows.clear()
        if not self.shares:
            empty = Adw.ActionRow(title=_("No shared folders"), activatable=False)
            self.items.add(empty)
            self.rows.append(empty)
        for index, share in enumerate(self.shares):
            mode = _("Read-only") if share["readonly"] else _("Read and write")
            widget = Adw.ActionRow(title=f"{share['target']}  ·  {mode}", subtitle=share["source"],
                                   use_markup=False, subtitle_lines=2)
            widget.add_suffix(icon_button("document-edit-symbolic", _("Edit"), lambda i=index: self.edit(i)))
            widget.add_suffix(icon_button("edit-delete-symbolic", _("Remove from machine"),
                                          lambda i=index: self.remove(i)))
            self.items.add(widget)
            self.rows.append(widget)

    def remove(self, index):
        self.shares.pop(index)
        self.populate()

    def edit(self, index):
        item = self.shares[index] if index is not None else {"source": "", "target": "/mnt/shared", "readonly": True}
        dialog = Sheet(self, _("Shared folder"))
        dialog.set_content_height(390)
        group = dialog.group(_("On this computer"))
        source = dialog.source = Adw.EntryRow(title=_("Source folder"), text=item["source"])

        def selected(chooser, result):
            try:
                folder = chooser.select_folder_finish(result)
            except GLib.Error:
                return
            if folder is not None and folder.get_path():
                source.set_text(folder.get_path())

        def browse():
            Gtk.FileDialog(title=_("Select a folder")).select_folder(self.owner, None, selected)

        source.add_suffix(icon_button("folder-open-symbolic", _("Browse"), browse))
        group.add(source)
        group = dialog.group(_("In the VM"))
        target = Adw.EntryRow(title=_("Folder path"), text=item["target"])
        readonly = Adw.SwitchRow(title=_("Read-only"), active=item["readonly"])
        group.add(target)
        group.add(readonly)

        def accept():
            share = {"source": source.get_text(), "target": target.get_text(), "readonly": readonly.get_active()}
            draft = self.shares.copy()
            if index is None:
                draft.append(share)
            else:
                draft[index] = share
            try:
                config.validate({**self.original, "shared_folders": draft})
            except (OSError, ValueError, RuntimeError) as error:
                return dialog.fail(error)
            self.shares = draft
            dialog.close()
            self.populate()

        dialog.action(_("Confirm"), accept, True)
        dialog.present(self)

    def submit(self):
        self.save({**self.original, "shared_folders": self.shares})


class Agents(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Agents, apps and updates"))
        software_styles(self.get_display())
        self.body.add_css_class("software-settings")
        self.set_content_height(650)
        self.header.set_title_widget(Adw.WindowTitle(
            title=self.get_title(), subtitle=_("Turning off an agent or app stops updates and keeps its data.")))
        self.body.set_spacing(5)
        self.body.set_margin_top(0)
        self.body.set_margin_bottom(3)
        self.agents = {}
        for heading, keys in AGENT_GROUPS:
            group = self.group(heading)
            for key in keys:
                title = AGENT_LABELS[key]
                widget = Adw.SwitchRow(title=title, active=self.original["agents"][key], use_markup=False)
                if owner.status != "missing":
                    update = icon_button("view-refresh-symbolic", _("Update {agent}").format(agent=title),
                                         lambda name=key: self.update(name))
                    update.add_css_class("flat")
                    widget.bind_property("active", update, "sensitive", GObject.BindingFlags.SYNC_CREATE)
                    widget.add_prefix(update)
                self.agents[key] = widget
                group.add(widget)
        if owner.status == "running":
            argv = owner.cli("agents", "list", "--json")

            def read():
                command = subprocess.run(argv, text=True, capture_output=True, check=True, timeout=280)
                return json.loads(command.stdout)

            background(read, self.versions, lambda _error: self.fail(_("Versions unavailable. Check SSH access.")))

        group = self.group()
        self.period = update_field(self.original["updates"], _("Automatic updates"))
        self.period.set_subtitle(_("Ubuntu and selected tools"))
        group.add(self.period)
        if owner.status == "missing":
            self.action(_("Save"), self.submit, True)
        else:
            if owner.status != "running":
                self.body.append(label(_("These actions start the VM."), "dim-label", "caption"))
            self.action(_("Update all"), self.update)
            self.action(_("Apply changes"), self.submit, True)

    def versions(self, versions):
        for entry in versions:
            if entry["name"] in self.agents:
                self.agents[entry["name"]].set_subtitle(entry.get("version") or _("Not installed"))

    def read_form(self):
        cfg = deepcopy(self.original)
        set_software(cfg, self.agents, self.period)
        return cfg

    def update(self, agent=None):
        if self.read_form() != self.original:
            return self.fail(_("Apply changes before updating."))
        targets = [agent] if agent else []
        heading = _("Update {agent}?").format(agent=AGENT_LABELS[agent]) if agent else _("Update agents and apps?")

        def execute():
            self.close()
            self.owner.command(["agents", "update", *targets], _("Update complete"))
        confirm(self, heading, _("Install the latest version?") if agent else
                _("Install the latest versions of all selected agents and apps?"), _("Update"), execute)

    def submit(self):
        if self.owner.status == "missing":
            self.save(self.read_form())
        elif self.save(self.read_form(), message=None):
            self.owner.command(["agents", "sync"], _("Selection and schedule synced"))


class History(Sheet):
    """Transfer a selection of native stores without displaying conversation text."""
    def __init__(self, owner):
        super().__init__(owner, _("Agent history"))
        self.machine = owner.machine
        self.header.set_title_widget(Adw.WindowTitle(title=self.get_title(), subtitle=self.machine))
        self.operations = (_("Export VM history"), _("Restore a ZIP to the VM"),
                           _("Import from this PC"), _("Restore a ZIP to this PC"))
        self.operation = Adw.ComboRow(title=_("Action"), use_subtitle=True)
        self.operation.set_model(Gtk.StringList.new(self.operations))
        self.group().add(self.operation)
        self.agents = {}
        group = self.group(_("Include conversations from"))
        for key in config.CLI_AGENTS:
            widget = Adw.SwitchRow(title=AGENT_LABELS[key], active=True, use_markup=False)
            if key == "gemini":
                widget.set_subtitle(_("Experimental · The picker may not list restored chats."))
            group.add(widget)
            self.agents[key] = widget
        self.paths = self.group()
        mapping = Adw.ExpanderRow(title=_("Change a project path"),
                                  subtitle=_("Optional · Codex, Claude Code and OpenCode"))
        self.old = Adw.EntryRow(title=_("Original path"))
        self.new = Adw.EntryRow(title=_("New path"))
        mapping.add_row(self.old)
        mapping.add_row(self.new)
        self.paths.add(mapping)
        self.info = label("", "dim-label", "caption", wrap=True)
        self.body.append(self.info)
        self.submit = self.action("", self.choose, True)
        self.operation.connect("notify::selected", self.refresh)
        self.refresh()

    def refresh(self, *_args):
        op = self.operation.get_selected()
        self.status = self.owner.status
        self.paths.set_visible(op != 0)
        self.submit.set_label((_("Save ZIP…"), _("Open ZIP…"), _("Import…"), _("Open ZIP…"))[op])
        self.error.set_visible(False)
        note = _("Close the agents first. ZIP files are not encrypted and may contain sensitive conversations.")
        if op != 3 and self.status != "running":
            note = _("Start the VM before transferring conversations.")
        self.info.set_text(note)
        self.submit.set_sensitive(op == 3 or self.status == "running")

    def choose(self):
        op = self.operation.get_selected()
        if not any(w.get_active() for w in self.agents.values()):
            return self.fail(_("Select at least one agent."))
        if op == 2:
            return self.review(op)
        chooser = Gtk.FileDialog(title=self.operations[op])

        def selected(dialog, result):
            try:
                file = dialog.open_finish(result) if op else dialog.save_finish(result)
            except GLib.Error:
                return
            if not file or not file.get_path():
                return self.fail(_("Choose a local file."))
            self.review(op, file.get_path())

        if op:
            chooser.open(self.owner, None, selected)
        else:
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            chooser.set_initial_name(f"{self.machine}-{stamp}.zip")
            chooser.save(self.owner, None, selected)

    def review(self, op, path=None):
        args = ["history", ("export", "restore", "import", "restore")[op]]
        if path:
            args.append(path)
        selected = [key for key, toggle in self.agents.items() if toggle.get_active()]
        if not selected:
            return self.fail(_("Select at least one agent."))
        for key in selected:
            args.extend(["--agent", key])
        if op == 0:
            return self.execute(args)
        if op == 3:
            args.append("--to-pc")
        old, new = self.old.get_text().strip(), self.new.get_text().strip()
        if old or new:
            if not (old.startswith("/") and new.startswith("/")):
                return self.fail(_("Choose two absolute project paths."))
            args.extend(["--map", old, new])
        target = _("This PC") if op == 3 else self.machine
        text = _("Destination: {target}").format(target=target) + "\n"
        if path:
            text += path + "\n"
        if old and new:
            text += f"{old} → {new}\n"
        text += ", ".join(AGENT_LABELS[key] for key in selected) + "\n\n"
        if op == 2:
            text += _("Send local conversations to the VM? They may contain secrets and tool output.")
        else:
            text += _("Use only archives you trust. Restored history may include tool output and Vibe plugins.")
        text += "\n\n" + _("Existing sessions are kept. Project files and sign-ins are not transferred.")
        confirm(self, self.operations[op], text, _("Import") if op == 2 else _("Restore"),
                lambda: self.execute([*args, "--yes"]))

    def execute(self, args):
        argv = self.owner.cli(*args)
        self.set_can_close(False)
        self.owner.busy = True
        self.owner.progress = _("Transferring conversations…")
        self.owner.paint()
        self.body.set_sensitive(False)
        self.error.set_visible(False)
        self.submit.set_sensitive(False)
        self.submit.set_label(self.owner.progress)

        def work():
            result = subprocess.run(argv, capture_output=True, text=True, errors="replace")
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or _("Command failed"))
            return result.stdout.strip()

        def complete(text, failed=False):
            self.owner.busy = False
            self.owner.paint()
            self.set_can_close(True)
            self.body.set_sensitive(True)
            self.refresh()
            if failed:
                return self.fail(text)
            dialog = Adw.AlertDialog(heading=_("Agent history"), body=text, body_use_markup=False)
            dialog.add_response("close", _("Close"))
            dialog.present(self)

        background(work, complete, lambda reason: complete(reason, True))


class Snapshots(Sheet):
    def __init__(self, owner):
        super().__init__(owner, _("Snapshots"))
        self.set_content_height(540)
        self.name = Adw.EntryRow(title=_("Snapshot name"),
                                 text=datetime.datetime.now().strftime("base-%Y%m%d-%H%M%S"))
        self.actions = []
        self.settings = self.group()
        self.settings.add(self.name)
        self.create = self.action(_("Create snapshot"), self.new, True)
        self.refresh_actions()
        self.items = self.group(_("Saved snapshots"))
        machine = owner.machine
        background(lambda: machines.snapshot_list(machine), self.populate, self.fail)

    def populate(self, snapshots):
        if not snapshots:
            self.items.add(Adw.ActionRow(title=_("No saved snapshots")))
        for name in snapshots:
            try:
                note = machines.snapshot_note(self.owner.machine, name)
            except ValueError:
                self.items.add(Adw.ActionRow(title=name, subtitle=_("Unsupported snapshot name"), use_markup=False))
                continue
            widget = Adw.ActionRow(title=name, use_markup=False)
            if note:
                widget.set_subtitle(note)
            restore = button(_("Restore…"), lambda n=name: self.restore(n), valign=Gtk.Align.CENTER)
            widget.add_suffix(restore)
            delete = icon_button("user-trash-symbolic", _("Delete snapshot {name}").format(name=name),
                                 lambda n=name: self.delete(n))
            delete.add_css_class("flat")
            delete.add_css_class("error")
            widget.add_suffix(delete)
            self.actions.extend((restore, delete))
            self.items.add(widget)
        self.refresh_actions()

    def refresh_actions(self):
        off = self.owner.status == "shut off" and not self.owner.busy
        self.settings.set_description("" if off else
            _("Shut down the VM to manage snapshots."))
        for widget in (self.name, self.create, *self.actions):
            widget.set_sensitive(off)

    def delete(self, name):
        def execute():
            self.close()
            self.owner.command(["snapshot", "delete", name, "--yes"], _("Snapshot deleted"))

        confirm(self, _("Delete snapshot “{name}”?").format(name=name),
                _("This permanently removes this restore point and its note from {machine}. "
                  "The current disk and other snapshots are kept.").format(machine=self.owner.machine),
                _("Delete"), execute, destructive=True)

    def new(self):
        name = self.name.get_text().strip()
        if not name or name.startswith("-"):
            return self.fail(_("Enter a snapshot name."))
        self.close()
        self.owner.command(["snapshot", "create", name], _("Snapshot created"))

    def restore(self, name):
        def execute():
            self.close()
            self.owner.command(["snapshot", "restore", name, "--yes"], _("Snapshot restored"))
        note = machines.snapshot_note(self.owner.machine, name)
        confirm(self, _("Restore this snapshot?"),
                _("The VM {machine} will return to “{name}”. Later changes will be lost. "
                  "Shared folders will not be restored.").format(machine=self.owner.machine, name=name)
                + ("\n\n" + note if note else ""),
                _("Restore"), execute, destructive=True)
