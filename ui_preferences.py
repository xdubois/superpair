"""Settings edit the validated YAML. The main panel applies hardware changes explicitly."""
import datetime
import json
import subprocess
from copy import deepcopy

import config
import graphics
import machines
import workspace
from i18n import _
from ui_common import Adw, GLib, Gtk, Sheet, background, button, confirm, icon_button, label, row
from gi.repository import GObject

AGENT_LABELS = {"codex": "Codex", "claude": "Claude Code", "vibe": "Mistral Vibe", "opencode": "OpenCode"}
RESOURCE_LABELS = {"cpu": _("Virtual CPUs"), "memory": _("Memory (GiB)"), "disk": _("Disk (GiB)")}
PERIODS = ("off", "daily", "weekly")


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
    for card in graphics.devices():
        labels[card["id"]] = card["label"] + " · " + card["id"][9:]
    if mode not in labels:
        labels[mode] = _("Missing GPU · {mode}").format(mode=mode)
    ids = list(labels)
    return ids, combo("GPU", list(labels.values()), ids.index(mode))


def update_field(updates, title):
    selected = PERIODS.index(updates["channel"]) if updates["enabled"] else 0
    return combo(title, [_("Disabled"), _("Daily"), _("Weekly")], selected)


def sharing_fields(add, security):
    fields = {}
    for key, title, hint in (
            ("clipboard", _("Shared clipboard"), _("The VM and host can read each other’s copied text.")),
            ("file_transfer", _("File transfer"), _("Allow files to be dropped into the VM through SPICE."))):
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
    details = [_("{name} will use {cpu} vCPU, {memory} GiB of RAM and a {disk} GiB disk.")
               .format(name=name, **cfg["resources"])]
    selected = [title for key, title in AGENT_LABELS.items() if cfg["agents"][key]]
    details.append(_("Agents to install · {agents}").format(agents=", ".join(selected))
                   if selected else _("No preinstalled agents"))
    if cfg["security"]["clipboard"]:
        details.append(_("Clipboard sharing is on. Agents may read text you copy on the host."))
    if cfg["shared_folders"]:
        details.append(sharing_summary(cfg))
    details.append(_("Ubuntu, GNOME and development tools will be downloaded. "
                     "Volumes will be stored in {path}.").format(path=workspace.pool_path(name)))
    details.append(_("Setup will add shortcuts and SSH aliases on the host. Keep this window open."))
    confirm(parent, _("Create VM?"), "\n\n".join(details), _("Create and install"), action)


class NewMachine(Sheet):
    def __init__(self, owner, name=""):
        super().__init__(owner, _("New machine"))
        cfg = config.from_template()
        group = self.group("Ubuntu Dev", _("Ubuntu 26.04 LTS · GNOME · 3D · Private network"))
        self.name = Adw.EntryRow(title=_("Machine name"), text=name)
        group.add(self.name)

        group = self.group(_("AI agents"), _("You can add agents later under “Agents and updates”."))
        self.toggle = button("", self.toggle_all, "flat")
        group.set_header_suffix(self.toggle)
        grid = Gtk.Grid(column_homogeneous=True, column_spacing=8, row_spacing=2,
                        margin_start=10, margin_end=10, margin_top=8, margin_bottom=8)
        self.agents = {}
        for i, (key, title) in enumerate(AGENT_LABELS.items()):
            field = Gtk.CheckButton(label=title, active=cfg["agents"][key], height_request=34)
            self.agents[key] = field
            field.connect("toggled", self.update_toggle)
            grid.attach(field, i % 2, i // 2, 1, 1)
        card = Gtk.Box(css_classes=["card"], orientation=Gtk.Orientation.VERTICAL)
        card.append(grid)
        group.add(card)
        self.update_toggle()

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
        self.gpu.connect("notify::selected", self.update_resources)
        self.update_resources()
        self.sharing = Adw.ExpanderRow(title=_("Sharing with the host"))
        group.add(self.sharing)
        self.switches = sharing_fields(self.sharing.add_row, cfg["security"])
        for field in self.switches.values():
            field.connect("notify::active", self.update_sharing)
        self.update_sharing()
        self.set_content_height(600)
        self.action(_("Save settings"), self.save)
        self.action(_("Create VM…"), self.review, True)

    def update_resources(self, *_args):
        gpu = self.gpu.get_selected_item().get_string()
        self.hardware.set_subtitle(_("{cpu} vCPU · {memory} GiB RAM · {disk} GiB disk · GPU {gpu}")
                                   .format(**values(self.resources), gpu=gpu))

    def update_toggle(self, *_args):
        active = all(field.get_active() for field in self.agents.values())
        self.toggle.set_label(_("Deselect all") if active else _("Select all"))

    def update_sharing(self, *_args):
        enabled = [field.get_title() for field in self.switches.values() if field.get_active()]
        self.sharing.set_subtitle(" · ".join(enabled) or _("Disabled"))

    def toggle_all(self):
        active = not all(field.get_active() for field in self.agents.values())
        for field in self.agents.values():
            field.set_active(active)

    def draft(self):
        name = config.valid_name(self.name.get_text().strip())
        if config.path(name).exists() or (workspace.state_dir(name) / "ssh.conf").exists():
            raise ValueError(_("This name is already in use. Choose another one."))
        cfg = config.from_template(name=name)
        cfg["resources"] = values(self.resources)
        cfg["graphics"]["gpu"] = self.gpu_ids[self.gpu.get_selected()]
        cfg["security"] = {key: widget.get_active() for key, widget in self.switches.items()}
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
        files = workspace.locations(owner.machine)
        description = _("Libvirt manages the disk and cloud-init drive on this computer.")
        volumes = self.group(_("Virtual machine"), description)
        personal = self.group(_("Settings and credentials"),
                              _("The credentials folder contains private keys and the initial password."))
        for key, title in (("disk", _("Disk and internal snapshots")), ("seed", _("Cloud-init drive")),
                           ("libvirt", _("libvirt connection")), ("config", _("YAML configuration")),
                           ("active", _("Active machine")), ("state", _("Private credentials")),
                           ("cache", _("Downloaded images and GPU cache"))):
            if files[key]:
                item = Adw.ActionRow(title=title, subtitle=files[key], use_markup=False,
                                     subtitle_selectable=True, subtitle_lines=0)
                item.add_suffix(icon_button("edit-copy-symbolic", _("Copy path"),
                                           lambda value=files[key]: self.get_clipboard().set(value)))
                (volumes if key in ("disk", "seed", "libvirt") else personal).add(item)
        self.action(_("Close"), self.close)


class Hardware(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Settings"))
        group = self.group(_("Resources"), _("Hardware changes take effect when the VM is off."))
        current = self.current = owner.live
        self.resources = resource_fields(group.add, self.original["resources"], current.get("disk") or 0)
        if all(current.get(k) for k in self.resources) and any(
                current[k] != self.original["resources"][k] for k in self.resources):
            group.set_header_suffix(button(_("Read from VM"), self.import_resources, "flat"))
            group.set_description(_("“Read from VM” fills in the current values from libvirt."))
        self.gpu_ids, self.gpu = gpu_field(self.original["graphics"]["gpu"])
        actual = current.get("gpu") or {}
        info = _("3D is required. Automatic mode prefers a compatible dedicated GPU.")
        if actual:
            device = _("In use · {gpu}.") if owner.status == "running" else _("Configured · {gpu}.")
            info += " " + device.format(gpu=actual["label"])
        failed = current.get("failed_gpus", [])
        if failed:
            info += " " + _("3D failed in libvirt · {gpus}.").format(gpus=", ".join(failed))
        video = self.group(_("Graphics acceleration"), info)
        video.add(self.gpu)
        security = self.group(_("Sharing with the host"), _("Shut down the VM to apply SPICE changes."))
        self.switches = sharing_fields(security.add, self.original["security"])
        advanced = self.group()
        row(advanced, _("File locations"), "folder-open-symbolic",
            lambda: Locations(owner).present(self), workspace.locations(owner.machine)["disk"])
        row(advanced, _("Edit YAML"), "document-edit-symbolic", self.edit_yaml,
            str(config.path(owner.machine)))
        if owner.status != "missing":
            row(advanced, _("Open virt-manager"), "preferences-system-symbolic", lambda: owner.launch("settings"))
            maintenance = self.group(_("Maintenance"), _("These actions start the VM if it is off."))
            row(maintenance, _("Check 3D and tools"), "system-search-symbolic",
                lambda: self.maintenance("check", _("Desktop, 3D and tools verified")))
            row(maintenance, _("Run setup again"), "view-refresh-symbolic", self.retry)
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
        cfg["security"] = {key: widget.get_active() for key, widget in self.switches.items()}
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
        self.save(cfg, _("Sync agents under “Agents and updates”.") if changed else _("YAML saved"))


class Shares(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Shared folders"))
        self.shares = deepcopy(self.original["shared_folders"])
        self.items = self.group("VirtioFS",
            _("Agents can read shared folders. The VM can modify or delete files in writable "
              "folders. Apply changes while the VM is off."))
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
        dialog = Sheet(self, _("VirtioFS share"))
        group = dialog.group(_("On the host"), _("Choose a non-hidden folder in your home directory."))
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
        target = Adw.EntryRow(title=_("Mount point"), text=item["target"])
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
        super().__init__(owner, _("Agents and updates"))
        self.agents = {}
        group = self.group(_("Managed agents"), _("Turning off an agent stops updates and preserves its data."))
        for key, title in AGENT_LABELS.items():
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

        group = self.group(_("Automatic updates"),
                           _("The schedule applies to Ubuntu and selected agents while the VM is running."))
        self.period = update_field(self.original["updates"], _("Frequency"))
        group.add(self.period)
        if owner.status == "missing":
            self.action(_("Save"), self.submit, True)
        else:
            if owner.status != "running":
                self.body.append(label(_("These actions start the VM."), "dim-label", "caption"))
            self.action(_("Update"), self.update)
            self.action(_("Sync"), self.submit, True)

    def versions(self, versions):
        for entry in versions:
            if entry["name"] in self.agents:
                self.agents[entry["name"]].set_subtitle(str(entry.get("version") or _("Not installed")))

    def read_form(self):
        cfg = deepcopy(self.original)
        set_software(cfg, self.agents, self.period)
        return cfg

    def update(self, agent=None):
        if self.read_form() != self.original:
            return self.fail(_("Sync changes before updating."))
        targets = [agent] if agent else []
        heading = _("Update {agent}?").format(agent=AGENT_LABELS[agent]) if agent else _("Update agents?")

        def execute():
            self.close()
            self.owner.command(["agents", "update", *targets], _("Update complete"))
        confirm(self, heading, _("Managed agents may change versions."),
                _("Update"), execute)

    def submit(self):
        if self.owner.status == "missing":
            self.save(self.read_form())
        elif self.save(self.read_form(), message=None):
            self.owner.command(["agents", "sync"], _("Selection and schedule synced"))


class Snapshots(Sheet):
    def __init__(self, owner):
        super().__init__(owner, _("Snapshots"))
        self.name = Adw.EntryRow(title=_("Snapshot name"),
                                 text=datetime.datetime.now().strftime("base-%Y%m%d-%H%M%S"))
        self.actions = []
        self.settings = self.group(_("New snapshot"))
        self.settings.add(self.name)
        self.create = self.action(_("Create snapshot"), self.new, True)
        self.refresh_actions()
        self.items = self.group(_("Available snapshots"))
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
            _("Shut down the VM to create, restore or delete snapshots."))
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
