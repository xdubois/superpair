"""Settings edit the validated YAML. The main panel applies hardware changes explicitly."""
import datetime
import json
import subprocess
from copy import deepcopy
from functools import cache
from pathlib import Path

from . import config, graphics, machines, remote, removal, workspace
from .i18n import _
from . import ui_compat as ui
from .ui_common import Adw, GLib, Gtk, Sheet, background, button, confirm, icon_button, label, row

AGENT_LABELS = config.AGENT_LABELS
AGENT_GROUPS = ((_("Command-line agents"), config.CLI_AGENTS), (_("Desktop apps"), config.DESKTOP_APPS))
RESOURCE_LABELS = {"cpu": _("Virtual CPUs"), "memory": _("Memory (GiB)"), "disk": _("Disk (GiB)")}
PERIODS = ("off", "daily", "weekly")


@cache
def software_styles(display):
    # Keep both tool groups and the schedule visible at the default window size.
    provider = Gtk.CssProvider()
    css = """
        .software-settings row > box.header { min-height: 42px; }
        .software-settings row > box.header > box.title { margin: 3px 0; border-spacing: 2px; }
    """
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(css)
    else:
        provider.load_from_data(css.encode())
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def combo(title, items, selected=0):
    return Adw.ComboRow(title=title, model=Gtk.StringList.new(items), selected=selected)


def resource_fields(add, resources, disk_min=0):
    fields = {}
    for key, (low, high) in config.LIMITS.items():
        if key == "disk":
            low = max(low, disk_min)
        widget = ui.spin_field(add, RESOURCE_LABELS[key], low, high)
        widget.set_numeric(True)
        widget.set_value(resources[key])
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
    labels["software"] = _("Software rendering")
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
            ("clipboard", _("Shared clipboard"), _("Text copied on either computer can be read on the other.")),
            ("file_transfer", _("Drag files into the VM"), "")):
        widget = ui.SwitchRow(title=title, subtitle=hint, active=security[key])
        add(widget)
        fields[key] = widget
    return fields


def set_software(cfg, agents, period):
    cfg["agents"] = {key: field.get_active() for key, field in agents.items()}
    frequency = PERIODS[period.get_selected()]
    cfg["updates"]["enabled"] = frequency != "off"
    if frequency != "off":
        cfg["updates"]["channel"] = frequency


def share_changes(before, after):
    """Show the actual paths and permissions, including same-count replacements."""
    result = []
    for sign, shares, other in (("−", before, after), ("+", after, before)):
        for share in shares:
            if share not in other:
                mode = _("Read-only") if share["readonly"] else _("Read and write")
                result.append(f"{sign} {share['source']} → {share['target']} ({mode})")
                if sign == "+" and share.get("allow_nonempty"):
                    result.append(_("Existing VM files will be hidden while this folder is mounted."))
    return result


def confirm_creation(parent, cfg, action):
    name = cfg["name"]
    details = [_("{cpu} vCPU · {memory} GiB RAM · {disk} GiB disk").format(**cfg["resources"])]
    selected = [title for key, title in AGENT_LABELS.items() if cfg["agents"][key]]
    details.append(", ".join(selected) if selected else _("No optional agents or apps"))
    if cfg["security"]["dev_sudo"]:
        details.append(_("Administrator access is on. The superpair account and its agents can change "
                         "or delete anything in the VM without a password."))
    if cfg["security"]["clipboard"]:
        details.append(_("Agents can read text you copy on this computer."))
    if cfg["security"]["file_transfer"]:
        details.append(_("You can drag files into the VM."))
    if cfg["shared_folders"]:
        details.extend(share_changes([], cfg["shared_folders"]))
    details.append(_("Setup downloads Ubuntu and adds shortcuts and SSH aliases to this computer."))
    confirm(parent, _("Create “{name}”?").format(name=name), "\n\n".join(details),
            _("Create and install"), action, destructive=cfg["security"]["dev_sudo"])


class NewMachine(Sheet):
    def __init__(self, owner, name=""):
        super().__init__(owner, _("New machine"))
        software_styles(self.get_display())
        self.body.add_css_class("software-settings")
        cfg = config.from_template()
        self.header.set_title_widget(Adw.WindowTitle(title=self.get_title(), subtitle=_("Ubuntu 26.04 · Swiss French language and keyboard")))
        self.body.set_spacing(8)
        self.body.set_margin_bottom(6)
        group = self.group()
        self.name = ui.EntryRow(title=_("Machine name"), text=name)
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
        self.period.set_subtitle(_("Ubuntu and selected tools"))
        group.add(self.period)
        self.hardware = Adw.ExpanderRow(title=_("Resources"))
        group.add(self.hardware)
        self.resources = resource_fields(self.hardware.add_row, cfg["resources"])
        self.gpu_ids, self.gpu = gpu_field(graphics.mode(cfg))
        self.hardware.add_row(self.gpu)
        for field in self.resources.values():
            field.connect("notify::value", self.update_resources)
        self.update_resources()
        self.sharing = Adw.ExpanderRow(title=_("Sharing with this computer"))
        group.add(self.sharing)
        self.switches = sharing_fields(self.sharing.add_row, cfg["security"])
        for field in self.switches.values():
            field.connect("notify::active", self.update_sharing)
        self.update_sharing()
        self.dev_sudo = ui.SwitchRow(title=_("Administrator privileges for superpair"),
                                     subtitle=_("In the VM, superpair and its agents can use sudo without a "
                                                "password. This setting is fixed at creation."),
                                     active=cfg["security"]["dev_sudo"])
        group.add(self.dev_sudo)
        self.set_content_height(654)
        self.action(_("Save for later"), self.save)
        self.action(_("Create VM…"), self.review, True)

    def update_resources(self, *_args):
        self.hardware.set_subtitle(_("{cpu} vCPU · {memory} GiB RAM · {disk} GiB disk")
                                   .format(**values(self.resources)))

    def update_toggle(self, _field, keys):
        active = all(self.agents[key].get_active() for key in keys)
        title = _("Deselect all") if active else _("Select all")
        group = next(name for name, members in AGENT_GROUPS if members == keys)
        self.toggles[keys].set_label(title)
        self.toggles[keys].update_property([Gtk.AccessibleProperty.LABEL], [f"{title} · {group}"])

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
        cfg["graphics"] = graphics.settings(self.gpu_ids[self.gpu.get_selected()])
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
                item = ui.action_row(title=title, subtitle=files[key], use_markup=False,
                                     subtitle_selectable=True, subtitle_lines=1, tooltip_text=files[key])
                item.add_suffix(icon_button("edit-copy-symbolic", _("Copy path"),
                                           lambda value=files[key]: self.get_clipboard().set(value)))
                (volumes if key in ("disk", "seed", "libvirt") else personal).add(item)


class Hardware(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Machine settings"))
        self.set_content_height(640)
        group = self.group(_("Resources"))
        current = self.current = owner.live
        self.resources = resource_fields(group.add, self.original["resources"], current.get("disk") or 0)
        if all(current.get(k) for k in self.resources) and any(
                current[k] != self.original["resources"][k] for k in self.resources):
            group.set_header_suffix(button(_("Use current VM values"), self.import_resources, "flat"))
        self.gpu_ids, self.gpu = gpu_field(graphics.mode(self.original))
        group.add(self.gpu)
        security = self.group(_("Sharing with this computer"))
        self.switches = sharing_fields(security.add, self.original["security"])
        advanced = Adw.PreferencesGroup(width_request=270)
        self.advanced = Gtk.MenuButton(label=_("Advanced"), popover=Gtk.Popover(child=advanced))
        self.header.pack_start(self.advanced)

        def item(title, icon, callback, subtitle=""):
            def activate():
                self.advanced.popdown()
                callback()
            return row(advanced, title, icon, activate, subtitle)

        item(_("Edit YAML"), "document-edit-symbolic", self.edit_yaml)
        self.delete_uuid = current.get("uuid")
        self.delete_row = None
        if owner.status != "missing":
            item(_("Open VM settings in virt-manager"), "preferences-system-symbolic", lambda: owner.launch("settings"))
            self.admin = item(_("Administrator terminal (ops)"), "security-high-symbolic",
                              lambda: owner.launch("admin"), _("Passwordless sudo inside the VM"))
            self.admin.set_tooltip_text(_("Starts the VM if needed. Gives full access inside Ubuntu."))
            self.delete_row = row(self.group(), _("Delete machine…"), "user-trash-symbolic", self.confirm_delete)
            self.delete_row.add_css_class("error")
            self.refresh_delete()
        self.action(_("Save"), lambda: self.save(self.read_form()), True)

    def refresh_delete(self):
        if self.delete_row is None:
            return
        ready = self.owner.status == "shut off" and not self.owner.busy
        self.delete_row.set_sensitive(ready)
        self.delete_row.set_subtitle("" if ready else _("Shut down the VM before deleting it."))

    def confirm_delete(self):
        owner = self.owner
        name = self.original["name"]
        if owner.status != "shut off" or owner.busy:
            return self.fail(_("Shut down the VM before deleting it."))
        if not self.delete_uuid or owner.machine != name or owner.live.get("uuid") != self.delete_uuid:
            return self.fail(_("The VM changed. Reopen its settings."))
        prompt = ui.AlertDialog(heading=_("Delete {machine}?").format(machine=name),
                                body=removal.warning(name) + "\n\n" +
                                _("Type {machine} to confirm.").format(machine=name))
        entry = Gtk.Entry(placeholder_text=_("Machine name"), hexpand=True)
        prompt.set_extra_child(entry)
        prompt.add_response("cancel", _("Cancel"))
        prompt.add_response("delete", _("Delete permanently"))
        prompt.set_response_appearance("delete", ui.ResponseAppearance.DESTRUCTIVE)
        prompt.set_default_response("cancel")
        prompt.set_close_response("cancel")
        prompt.set_response_enabled("delete", False)
        entry.connect("changed", lambda field: prompt.set_response_enabled("delete", field.get_text() == name))

        def respond(dialog, choice):
            if choice != "delete" or entry.get_text() != name:
                return
            if (owner.machine != name or owner.status != "shut off" or owner.busy
                    or owner.live.get("uuid") != self.delete_uuid):
                return self.fail(_("The VM changed. Reopen its settings."))
            self.close()
            owner.checked_command(self.original, ["delete", "--confirm", name, "--uuid", self.delete_uuid],
                                  _("Deleted {machine}.").format(machine=name), then=owner.after_deletion)

        prompt.connect("response", respond)
        prompt.present(self)
        entry.grab_focus()

    def import_resources(self):
        for key, field in self.resources.items():
            field.set_value(self.current[key])

    def read_form(self):
        cfg = deepcopy(self.original)
        cfg["resources"] = values(self.resources)
        cfg["graphics"] = graphics.settings(self.gpu_ids[self.gpu.get_selected()])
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
        self.body.append(label(_("Keep secrets out of this file. Saving removes comments."),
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
        self.save(cfg, _("Apply the selection under “Software and updates”.") if changed else _("YAML saved"))


class Shares(Editor):
    def __init__(self, owner):
        super().__init__(owner, _("Shared folders"))
        self.set_content_height(440)
        self.shares = deepcopy(self.original["shared_folders"])
        self.items = self.group(description=_("Agents can read shared files. Write access lets them edit or "
                                              "delete files on this computer."))
        self.rows = []
        self.populate()
        self.action(_("Add…"), lambda: self.edit(None))
        self.action(_("Save"), self.submit, True)

    def populate(self):
        for widget in self.rows:
            self.items.remove(widget)
        self.rows.clear()
        if not self.shares:
            empty = ui.action_row(title=_("No shared folders"), activatable=False)
            self.items.add(empty)
            self.rows.append(empty)
        for index, share in enumerate(self.shares):
            mode = _("Read-only") if share["readonly"] else _("Read and write")
            widget = ui.action_row(title=f"{share['target']}  ·  {mode}", subtitle=share["source"],
                                   use_markup=False, subtitle_lines=2)
            widget.add_suffix(icon_button("document-edit-symbolic", _("Edit"), lambda i=index: self.edit(i)))
            widget.add_suffix(icon_button("edit-delete-symbolic", _("Stop sharing this folder"),
                                          lambda i=index: self.remove(i)))
            self.items.add(widget)
            self.rows.append(widget)

    def remove(self, index):
        self.shares.pop(index)
        self.populate()

    def edit(self, index):
        item = self.shares[index] if index is not None else {"source": "", "target": "", "readonly": True}
        dialog = Sheet(self, _("Shared folder"))
        dialog.set_content_height(540)
        group = dialog.group(_("On this computer"))
        source = dialog.source = ui.EntryRow(title=_("Source folder"), text=item["source"])

        def browse():
            ui.choose_file(dialog, _("Select a folder"), Gtk.FileChooserAction.SELECT_FOLDER,
                           lambda path: source.set_text(path) if path else dialog.fail(_("Choose a local file.")))

        source.add_suffix(icon_button("folder-open-symbolic", _("Browse"), browse))
        group.add(source)
        group = dialog.group(_("In the VM"), _("Use a folder under ~/ or /mnt/, such as ~/work/projects."))
        target = dialog.target = ui.EntryRow(title=_("Mount point"), text=item["target"])
        writable = dialog.writable = ui.SwitchRow(title=_("Read and write"), active=not item["readonly"])
        cover = dialog.cover = ui.SwitchRow(title=_("Allow a non-empty destination"),
                                            active=item.get("allow_nonempty", False))
        warning = label(_("Agents can read private files in this folder, including keys and tokens, even in read-only mode."),
                        "caption", "warning", wrap=True, visible=False)

        def update_destination(*_args):
            ssh = target.get_text() in ("~/.ssh", config.GUEST_HOME + "/.ssh")
            cover.set_subtitle(_("Enable this for ~/.ssh. SuperPair keeps the VM login key separate.")
                               if ssh else _("Existing VM files stay hidden until you unmount the folder."))

        getattr(target, "entry", target).connect("changed", update_destination)
        update_destination()
        suggestion = ""

        def update_paths(*_args):
            nonlocal suggestion
            path = Path(source.get_text())
            if index is None and target.get_text() == suggestion:
                suggestion = "~/" + path.name if path.name else ""
                target.set_text(suggestion)
            warning.set_visible(any(part.startswith(".") for part in path.parts))

        getattr(source, "entry", source).connect("changed", update_paths)
        update_paths()

        def update_access(*_args):
            writable.set_subtitle(_("Agents can change or delete files on this computer.")
                                  if writable.get_active() else _("Read-only"))

        writable.connect("notify::active", update_access)
        update_access()
        group.add(target)
        group.add(writable)
        group.add(cover)
        dialog.body.append(warning)

        def accept():
            share = {"source": source.get_text(), "target": target.get_text(), "readonly": not writable.get_active()}
            if cover.get_active():
                share["allow_nonempty"] = True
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

        dialog.action(_("Add folder") if index is None else _("Save"), accept, True)
        dialog.present(self)

    def submit(self):
        self.save({**self.original, "shared_folders": self.shares})


class Agents(Editor):
    def __init__(self, owner, just_updated=False):
        super().__init__(owner, _("Software and updates"))
        software_styles(self.get_display())
        self.body.add_css_class("software-settings")
        self.set_content_height(650)
        if owner.status != "missing":
            self.body.append(label(_("Turning a tool off stops managed updates. The tool and its data stay on the VM."),
                                   "caption", "dim-label", wrap=True))
        self.body.set_spacing(5)
        self.body.set_margin_top(0)
        self.body.set_margin_bottom(3)
        self.agents = {}
        self.updates = {}
        for heading, keys in AGENT_GROUPS:
            group = self.group(heading)
            for key in keys:
                title = AGENT_LABELS[key]
                widget = ui.SwitchRow(title=title, active=self.original["agents"][key], use_markup=False)
                if owner.status != "missing":
                    update = icon_button("view-refresh-symbolic", _("Update {agent}").format(agent=title),
                                         lambda name=key: self.update(name))
                    update.add_css_class("flat")
                    self.updates[key] = update
                    widget.connect("notify::active", self.refresh_updates)
                    widget.add_prefix(update)
                self.agents[key] = widget
                group.add(widget)
        if owner.status == "running" or just_updated:
            self.refresh = icon_button("view-refresh-symbolic", _("Check for updates"), self.check_versions)
            self.header.pack_start(self.refresh)
            self.check_versions()

        group = self.group()
        self.period = update_field(self.original["updates"], _("Automatic updates"))
        self.period.set_subtitle(_("Ubuntu and selected tools"))
        group.add(self.period)
        if owner.status == "missing":
            self.action(_("Save"), self.submit, True)
        else:
            if owner.status != "running" and not just_updated:
                self.body.append(label(_("These actions start the VM."), "dim-label", "caption"))
            self.update_all = self.action(_("Update selected tools"), self.update)
            self.period.connect("notify::selected", self.refresh_updates)
            self.refresh_updates()
            self.action(_("Apply changes"), self.submit, True)

    def refresh_updates(self, *_args):
        clean = self.read_form() == self.original
        for key, button in self.updates.items():
            button.set_sensitive(clean and self.agents[key].get_active())
        self.update_all.set_sensitive(clean and any(self.original["agents"].values()))

    def check_versions(self):
        self.refresh.set_sensitive(False)
        self.error.set_visible(False)
        self.header.set_title_widget(Adw.WindowTitle(title=self.get_title(), subtitle=_("Checking for updates…")))
        argv = self.owner.cli("agents", "list", "--json", "--check-updates")

        def read():
            result = subprocess.run(argv, text=True, capture_output=True, check=True, timeout=180)
            return json.loads(result.stdout)

        def done(entries):
            self.refresh.set_sensitive(True)
            self.header.set_title_widget(Adw.WindowTitle(title=self.get_title()))
            if entries is None:
                self.fail(_("Versions unavailable. Check the SSH connection."))
            else:
                self.versions(entries)

        background(read, done, lambda _error: done(None))

    def versions(self, versions):
        for entry in versions:
            key = entry["name"]
            if key not in self.agents:
                continue
            widget = self.agents[key]
            text = remote.version_status(entry)
            widget.remove_css_class("accent")
            if entry.get("enabled") and entry.get("update_available"):
                widget.add_css_class("accent")
            widget.set_tooltip_text(text)
            widget.set_subtitle(text)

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
            self.owner.command(["agents", "update", *targets], _("Update complete"),
                               then=lambda: self.owner.sheet(Agents, True))
        confirm(self, heading, _("Install the latest version?") if agent else
                _("Install the latest versions of all selected agents and apps?"), _("Update"), execute)

    def submit(self):
        if self.owner.status == "missing":
            self.save(self.read_form())
        elif self.save(self.read_form(), message=None):
            self.owner.command(["agents", "sync"], _("Selection and schedule applied"))


class History(Sheet):
    """Transfer a selection of native stores without displaying conversation text."""
    def __init__(self, owner):
        super().__init__(owner, _("Transfer conversations…"))
        self.machine = owner.machine
        self.environment = combo(_("Conversations on"), [_("VM · {name}").format(name=self.machine), _("This PC")])
        self.group().add(self.environment)
        self.agents = {}
        group = self.group(_("Command-line agents"))
        for key in config.CLI_AGENTS:
            widget = ui.SwitchRow(title=AGENT_LABELS[key], active=True, use_markup=False)
            if key == "gemini":
                widget.set_subtitle(_("Experimental. Some restored conversations may not appear."))
            group.add(widget)
            self.agents[key] = widget
        self.info = label("", "dim-label", "caption", wrap=True)
        self.body.append(self.info)
        self.export_button = self.action(_("Export…"), lambda: self.choose("export"))
        self.import_button = self.action(_("Import…"), lambda: self.choose("import"))
        self.environment.connect("notify::selected", self.refresh)
        self.refresh()

    def refresh(self, *_args):
        self.status = self.owner.status
        ready = self.environment.get_selected() == 1 or self.status == "running"
        self.error.set_visible(False)
        self.info.set_text(
            _("Close the agents first. ZIP files are not encrypted and may contain sensitive conversations.")
            if ready else _("Start the VM or select this PC."))
        self.buttons.set_sensitive(ready and not self.owner.busy)

    def choose(self, op):
        agents = [key for key, toggle in self.agents.items() if toggle.get_active()]
        if not agents:
            return self.fail(_("Select at least one agent."))
        pc = self.environment.get_selected() == 1
        exporting = op == "export"
        title = _("Export conversations") if exporting else _("Import conversations")

        def selected(path):
            if not path:
                return self.fail(_("Choose a local file."))
            self.review(op, path, pc, agents)

        if exporting:
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            ui.choose_file(self, title, Gtk.FileChooserAction.SAVE, selected,
                           f"{'pc' if pc else self.machine}-{stamp}.zip")
        else:
            ui.choose_file(self, title, Gtk.FileChooserAction.OPEN, selected)

    def review(self, op, path, pc, agents):
        args = ["history", op, path]
        if pc:
            args.append("--pc")
        for key in agents:
            args.extend(["--agent", key])
        if op == "export":
            return self.execute(args)
        target = _("This PC") if pc else self.machine
        warning = (_("Existing conversations on this PC are kept.") if pc else
                   _("Importing can overwrite matching conversation files in this VM."))
        text = "\n".join((_("Destination: {target}").format(target=target), path,
                          ", ".join(AGENT_LABELS[key] for key in agents), "", warning,
                          _("Only import a trusted ZIP. It may contain secrets, tool output and Vibe plugins.")
                          if "vibe" in agents else _("Only import a trusted ZIP. It may contain secrets and tool output.")))
        confirm(self, _("Import conversations"), text, _("Import"),
                lambda: self.execute([*args, "--yes"]), destructive=not pc)

    def execute(self, args):
        argv = self.owner.cli(*args)
        self.set_can_close(False)
        self.owner.working = True
        self.owner.progress = _("Transferring conversations…")
        self.owner.paint()
        self.body.set_sensitive(False)
        self.error.set_visible(False)
        self.buttons.set_sensitive(False)
        self.info.set_text(self.owner.progress)

        def work():
            result = subprocess.run(argv, capture_output=True, text=True, errors="replace")
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or _("Command failed"))
            return result.stdout.strip()

        def complete(text, failed=False):
            self.owner.working = False
            self.owner.paint()
            self.set_can_close(True)
            self.body.set_sensitive(True)
            self.refresh()
            if failed:
                return self.fail(text)
            dialog = ui.AlertDialog(heading=_("Transfer conversations…"), body=text, body_use_markup=False)
            dialog.add_response("close", _("Close"))
            dialog.present(self)

        background(work, complete, lambda reason: complete(reason, True))


class Snapshots(Sheet):
    def __init__(self, owner):
        super().__init__(owner, _("Snapshots"))
        self.set_content_height(540)
        self.name = ui.EntryRow(title=_("Snapshot name"),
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
            self.items.add(ui.action_row(title=_("No saved snapshots")))
        for name in snapshots:
            try:
                note = machines.snapshot_note(self.owner.machine, name)
            except ValueError:
                self.items.add(ui.action_row(title=name, subtitle=_("Unsupported snapshot name"), use_markup=False))
                continue
            widget = ui.action_row(title=name, use_markup=False)
            if note:
                widget.set_subtitle(note if hasattr(Adw.PreferencesRow.props, "use_markup") else GLib.markup_escape_text(note))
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
