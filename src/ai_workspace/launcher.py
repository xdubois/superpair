"""Native SuperPair panel. The CLI owns every machine-changing operation."""
import subprocess

from . import activity, config, login, machines, workspace
from .i18n import _
from . import ui_compat as ui
from .install import APP_ID
from .ui_common import Adw, GLib, Gtk, Pango, background, button, confirm, icon_button, label, row
from .ui_diagnostics import Diagnostics
from .ui_preferences import Agents, Hardware, History, NewMachine, Shares, Snapshots, confirm_creation, share_changes
from gi.repository import Gio


def copy_password(clipboard, secret):
    clipboard.set(secret)
    provider = clipboard.get_content()

    def expire():
        # Leave anything the user copied in the meantime untouched.
        if provider is not None and clipboard.get_content() == provider:
            clipboard.set_content(None)
        return GLib.SOURCE_REMOVE

    GLib.timeout_add_seconds(30, expire)


class Metric(Gtk.Box):
    def __init__(self, title, tip):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=5, tooltip_text=tip)
        self.value = label("—", "heading")
        self.meter = Gtk.ProgressBar()
        self.append(label(title, "caption", "dim-label"))
        self.append(self.value)
        self.append(self.meter)

    def update(self, text, ratio=None):
        self.value.set_text(text)
        self.meter.set_fraction(min(1.0, max(0.0, ratio or 0.0)))
        self.meter.set_opacity(0.35 if ratio is None else 1.0)


def pretty(value):
    # Translators: decimal separator for RAM and disk values.
    return f"{value:.1f}".removesuffix(".0").replace(".", _("."))


class Window(ui.ApplicationWindow):
    def __init__(self, app, machine=None):
        super().__init__(application=app, title="SuperPair", default_width=560, default_height=724)
        self.machine = machine or config.active_name()
        self.cfg = None
        self.live = {}
        self.changes = {}
        self.checking = self.working = self.closed = False
        self.first_load = True
        self.recovery = None
        self.progress = ""
        self.problem = ""
        self.toast = Adw.ToastOverlay()
        self.set_content(self.toast)
        toolbar = ui.ToolbarView()
        self.toast.set_child(toolbar)
        header = Adw.HeaderBar()
        header.set_title_widget(label("SuperPair", "heading"))
        self.settings = icon_button("emblem-system-symbolic", _("Machine settings"),
                                    lambda: self.sheet(Hardware))
        header.pack_start(self.settings)
        self.add_machine = icon_button("list-add-symbolic", _("New machine"), lambda: self.sheet(NewMachine))
        header.pack_start(self.add_machine)
        self.about_button = icon_button("help-about-symbolic", _("About SuperPair"), self.about)
        header.pack_end(self.about_button)
        toolbar.add_top_bar(header)
        self.notice = ui.Banner(use_markup=False)
        self.notice.connect("button-clicked", self.notice_action)
        toolbar.add_top_bar(self.notice)
        self.spinner = Gtk.Spinner()
        header.pack_end(self.spinner)

        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        toolbar.set_content(self.scroll)
        body = self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=22,
                                   margin_end=22, margin_top=10, margin_bottom=12)
        self.scroll.set_child(Adw.Clamp(child=body, maximum_size=640, tightening_threshold=520))

        hero = Gtk.Box(spacing=12)
        body.append(hero)
        icon = Gtk.Image.new_from_file(str(workspace.ROOT / "assets/workspace.svg"))
        icon.set_pixel_size(64)
        hero.append(icon)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                       valign=Gtk.Align.CENTER, hexpand=True)
        title = Gtk.Box(halign=Gtk.Align.START)
        self.draft_name = label("", "title-2", ellipsize=Pango.EllipsizeMode.END, max_width_chars=20)
        editable = Gtk.Box(spacing=8)
        editable.append(self.draft_name)
        editable.append(Gtk.Image(icon_name="document-edit-symbolic", css_classes=["dim-label"]))
        self.rename = button("", self.rename_draft, "flat", tooltip_text=_("Rename machine"))
        self.rename.set_child(editable)
        title.append(self.rename)
        self.choose = Gtk.MenuButton(css_classes=["flat"], halign=Gtk.Align.START,
                                     tooltip_text=_("Switch machine"))
        self.choose.set_create_popup_func(self.machine_menu)
        self.name = label(self.machine, "title-2", ellipsize=Pango.EllipsizeMode.END, max_width_chars=22)
        self.choose.set_child(self.name)
        self.choose.set_always_show_arrow(True)
        self.subtitle = label("", "dim-label", "caption", margin_start=10, wrap=True)
        title.append(self.choose)
        info.append(title)
        info.append(self.subtitle)
        hero.append(info)
        self.badge = label(_("Connecting…"), "caption-heading", valign=Gtk.Align.CENTER)
        hero.append(self.badge)

        self.install_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, visible=False)
        heading = Gtk.Box(spacing=10)
        self.install_step = label("", "heading", hexpand=True, wrap=True)
        self.install_count = label("", "caption", "dim-label")
        heading.append(self.install_step)
        heading.append(self.install_count)
        self.install_bar = Gtk.ProgressBar()
        self.install_panel.append(heading)
        self.install_panel.append(self.install_bar)
        body.append(self.install_panel)
        self.progress_timer = None
        self.last_step = None
        self.reading_step = False

        self.cpu = Metric(_("CPU"), _("Average usage across virtual CPUs"))
        self.memory = Metric(_("Memory"), _("Memory used on this computer"))
        self.disk = Metric(_("Disk"), _("Disk space allocated on this computer"))
        self.metrics = metrics = Gtk.Box(homogeneous=True, spacing=18, margin_start=5, margin_end=5)
        for metric in (self.cpu, self.memory, self.disk):
            metrics.append(metric)
        body.append(metrics)

        self.actions = actions = Gtk.Box(spacing=10)
        self.desktop = button(_("Open desktop"), self.open_desktop, "suggested-action",
                              height_request=46, hexpand=True)
        self.terminal = button(_("Open terminal"), lambda: self.launch("shell"), width_request=142)
        actions.append(self.desktop)
        actions.append(self.terminal)
        body.append(actions)

        manage = Adw.PreferencesGroup()
        self.agents = row(manage, _("Software and updates"), "applications-engineering-symbolic",
                          lambda: self.sheet(Agents))
        self.history = row(manage, _("Transfer conversations…"), "document-open-recent-symbolic", lambda: self.sheet(History))
        self.shares = row(manage, _("Shared folders"), "folder-symbolic", lambda: self.sheet(Shares))
        self.snapshots = row(manage, _("Snapshots"), "camera-photo-symbolic", lambda: self.sheet(Snapshots))
        self.diagnostics = row(manage, _("Diagnostics"), "system-search-symbolic",
                               lambda: self.sheet(Diagnostics))
        body.append(manage)
        access = Adw.PreferencesGroup()
        self.password = row(access, _("Initial password"), "view-reveal-symbolic", self.reveal, _("superpair account"))
        body.append(access)

        self.power = button(_("Shut down VM"), self.confirm_shutdown, "flat", "error")
        body.append(self.power)
        self.paint()
        self.reload()
        self.poll = GLib.timeout_add_seconds(4, self.reload)
        self.connect("close-request", self.on_close)

    @property
    def status(self):
        return self.live.get("state", "unknown")

    @property
    def busy(self):
        # A CLI installation also disables conflicting actions. Only commands
        # started in this window need to keep it open.
        return self.working or self.last_step is not None

    def on_close(self, *_args):
        if self.working:
            self.message(_("Wait for the operation to finish before closing the window."))
            return True
        self.closed = True
        GLib.source_remove(self.poll)
        return False

    def machine_menu(self, menu):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        popover = Gtk.Popover(child=content)
        try:
            names = config.configured_names()
            active = config.active_name()
        except (ValueError, OSError) as error:
            return self.error(str(error))
        entries = sorted(set(names) | {self.machine})
        if len(entries) > 7:
            content.append(Gtk.ScrolledWindow(child=box, max_content_height=350, propagate_natural_height=True,
                                              hscrollbar_policy=Gtk.PolicyType.NEVER))
        else:
            content.append(box)
        for name in entries:
            item = button(("✓  " if name == self.machine else "") + name + (_(" (default)") if name == active else ""),
                          lambda n=name: (popover.popdown(), self.select(n)), "flat")
            box.append(item)
        content.append(Gtk.Separator())

        def create():
            popover.popdown()
            self.sheet(NewMachine)

        new = Gtk.Button(child=Adw.ButtonContent(icon_name="list-add-symbolic", label=_("New machine…")),
                         css_classes=["flat"])
        new.connect("clicked", lambda *_args: create())
        content.append(new)
        menu.set_popover(popover)

        def detach():
            # GTK 4.6 still needs the surface during the closing event.
            if menu.get_popover() == popover:
                menu.set_popover(None)
            return GLib.SOURCE_REMOVE

        popover.connect("closed", lambda *_args: GLib.idle_add(detach))

    def can_rename(self):
        return (self.status == "missing" and not self.recovery and self.cfg is not None
                and config.path(self.machine).is_file())

    def rename_draft(self):
        if self.busy or not self.can_rename():
            return
        original = self.cfg
        name = self.machine
        dialog = ui.AlertDialog(heading=_("Rename machine"), body=_("Machine name"), body_use_markup=False)
        entry = Gtk.Entry(text=name, activates_default=True, hexpand=True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("rename", _("Rename"))
        dialog.set_response_appearance("rename", ui.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")
        dialog.set_default_response("rename")

        def validate(*_args):
            try:
                new = config.valid_name(entry.get_text().strip())
                if new != name and config.path(new).exists():
                    raise ValueError(_("This name is already in use. Choose another one."))
            except (OSError, ValueError) as error:
                entry.add_css_class("error")
                dialog.set_body(str(error))
                dialog.set_response_enabled("rename", False)
                return
            entry.remove_css_class("error")
            dialog.set_body(_("Machine name"))
            dialog.set_response_enabled("rename", new != name)

        def respond(_dialog, choice):
            if choice != "rename" or not dialog.get_response_enabled("rename"):
                return
            if self.machine != name or not self.can_rename() or self.busy:
                return self.error(_("The VM changed. Reopen its settings."))
            new = entry.get_text().strip()
            self.checked_command(original, ["rename", new], _("Machine renamed to {name}").format(name=new),
                                 then=lambda: self.select(new, persist=False))

        entry.connect("changed", validate)
        validate()
        dialog.connect("response", respond)
        dialog.present(self)
        entry.grab_focus()
        entry.select_region(0, -1)

    def select(self, name, *, persist=True):
        if self.busy:
            return
        try:
            if persist:
                config.set_active(name)
                self.message(_("Default machine: {name}").format(name=name))
        except (ValueError, OSError, RuntimeError) as error:
            return self.error(str(error))
        self.machine = name
        self.recovery = None
        self.cfg = None
        self.live = {}
        self.problem = ""
        self.changes = {}
        self.paint()
        self.reload()
        return True

    def sheet(self, editor, *args):
        try:
            editor(self, *args).present(self)
        except (OSError, ValueError, RuntimeError) as exc:
            self.error(str(exc))

    def about(self):
        icons = Gtk.IconTheme.get_for_display(self.get_display())
        if not icons.has_icon(APP_ID):
            icons.add_search_path(str(workspace.ROOT / "assets"))
        dialog = ui.AboutDialog(
            application_name="SuperPair", application_icon=APP_ID if icons.has_icon(APP_ID) else "workspace",
            developer_name="xdubois", version=workspace.VERSION,
            comments=_("An Ubuntu desktop for coding with AI agents."),
            issue_url=workspace.HOMEPAGE + "/issues")
        dialog.add_link(_("Project on GitHub"), workspace.HOMEPAGE)
        dialog.add_link(_("Documentation"), workspace.HOMEPAGE + "#readme")
        dialog.present(self)

    def reveal(self):
        machine = self.machine
        try:
            secret = (workspace.state_dir(machine) / "desktop-password").read_text().strip()
        except OSError as exc:
            return self.error(str(exc))
        dialog = ui.AlertDialog(heading=_("superpair account"), body=_("Initial desktop password"))
        dialog.set_extra_child(label(secret, "monospace", "title-3", selectable=True, halign=Gtk.Align.CENTER))
        dialog.add_response("close", _("Close"))
        if self.status == "running":
            dialog.add_response("type", _("Type in VM…"))
        dialog.add_response("copy", _("Copy for 30 seconds"))
        dialog.set_response_appearance("copy", ui.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("close")
        dialog.set_default_response("close")

        def respond(_dialog, choice):
            if choice == "copy":
                copy_password(self.get_clipboard(), secret)
                self.message(_("Password copied. The host clipboard will clear in 30 seconds."))
            elif choice == "type":
                confirm(self, _("Type the password in {machine}?").format(machine=machine),
                        _("Select SuperPair in Ubuntu and click the empty password field. "
                          "The password goes to the focused field."),
                        _("Type password"),
                        lambda: background(lambda: login.type_password(machine, secret),
                                           lambda _result: self.message(_("Password typed. Press Enter in the VM.")),
                                           self.error))
        dialog.connect("response", respond)
        dialog.present(self)

    def confirm_shutdown(self):
        def request_shutdown():
            self.command(["stop"], _("Shutdown requested for {machine}").format(machine=self.machine))

        confirm(self, _("Shut down the VM?"), _("Save your work first. SSH sessions will close."),
                _("Shut down"), request_shutdown, destructive=True)

    def message(self, text):
        self.toast.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=5))

    def error(self, reason, operation=None):
        heading = _("Operation failed on {machine}").format(machine=self.machine)
        if operation:
            heading = _("{operation} failed on {machine}").format(operation=operation, machine=self.machine)
        detail = activity.clean(reason.strip())[-1100:]
        dialog = ui.AlertDialog(heading=heading, body_use_markup=False,
                                body=detail.splitlines()[-1][:300] if detail else _("Check the VM status."))
        if "\n" in detail or len(detail) > 300:
            more = Gtk.Expander(label=_("Details"))
            more.set_child(label(detail, "monospace", "caption", selectable=True, wrap=True,
                                 wrap_mode=Pango.WrapMode.WORD_CHAR))
            dialog.set_extra_child(more)
        dialog.add_response("diagnose", _("Diagnostics"))
        dialog.add_response("close", _("Close"))
        dialog.set_close_response("close")
        dialog.set_default_response("close")
        dialog.connect("response", lambda _dialog, choice: self.sheet(Diagnostics) if choice == "diagnose" else None)
        dialog.present(self)

    def cli(self, *args):
        return [str(workspace.ROOT / "ai"), "--machine", self.machine, *args]

    def launch(self, action):
        command = self.cli(action)
        if action in ("shell", "admin"):
            command = ["x-terminal-emulator", "-e", *command]
        try:
            subprocess.Popen(command)
        except OSError as error:
            self.error(str(error))

    def open_desktop(self):
        if self.status == "missing":
            if not config.path(self.machine).exists():
                self.new_machine()
            else:
                draft = self.cfg
                confirm_creation(self, draft, lambda: self.create_machine(draft))
        elif self.status == "running":
            self.launch("desktop")
        elif self.status in ("paused", "shut off"):
            self.command(["start"], _("VM started"), then=lambda: self.launch("desktop"))

    def new_machine(self):
        name = self.machine
        if name == config.DEFAULT_NAME and not config.configured_names():
            name = config.FIRST_MACHINE
        self.sheet(NewMachine, name)

    def create_machine(self, draft):
        self.checked_command(draft, ["bootstrap", "--new-only"],
                             _("VM configured"))

    def after_deletion(self):
        self.select(config.active_name(), persist=False)
        if not config.configured_names():
            self.new_machine()

    def checked_command(self, draft, args, success, then=None):
        """Bind confirmation to the YAML that was shown in the dialog."""
        try:
            if draft != config.load(self.machine):
                return self.error(_("The file has changed. Review the settings before continuing."))
        except (OSError, ValueError) as exc:
            return self.error(str(exc))
        if then:
            self.command(args, success, then=then)
        else:
            self.command(args, success)

    def apply(self):
        if self.status != "shut off":
            return self.message(_("Shut down the VM before applying these settings."))
        try:
            machines.require_dev_sudo(self.cfg, self.live.get("dev_sudo", False))
        except ValueError as error:
            return self.error(str(error))
        if any(key.startswith("network.") for key in self.changes):
            return self.error(_("The saved network differs from the VM network. "
                                "Restore the original network settings."))
        details = []
        for key, title in (("resources.cpu", "vCPU"), ("resources.memory", _("RAM in GiB")),
                           ("resources.disk", _("Disk in GiB")), ("security.clipboard", _("Clipboard")),
                           ("security.file_transfer", _("File transfer"))):
            if key in self.changes:
                old, new = self.changes[key]
                if key.startswith("security."):
                    change = _("{feature} enabled") if new else _("{feature} disabled")
                    details.append(change.format(feature=title))
                else:
                    details.append(f"{title}   {pretty(old)} → {pretty(new)}")
        if self.changes.get("security.clipboard", (None, False))[1]:
            details.append(_("Agents can read text you copy on this computer."))
        if "graphics.acceleration" in self.changes:
            enabled = self.changes["graphics.acceleration"][1]
            details.append(_("Enable 3D acceleration") if enabled else _("Software rendering"))
        if "graphics.gpu" in self.changes:
            old, new = self.changes["graphics.gpu"]
            details.append(f"GPU   {old or '—'} → {new}")
        if "shared_folders" in self.changes:
            details.extend(share_changes(*self.changes["shared_folders"]))
        if "resources.disk" in self.changes:
            details.append("\n" + _("Increasing the disk size is irreversible."))
        draft = self.cfg
        confirm(self, _("Apply settings to {machine}?").format(machine=self.machine), "\n".join(details), _("Apply"),
                lambda: self.checked_command(draft, ["config", "apply"], _("Settings applied")))

    def notice_action(self, *_args):
        if self.problem:
            self.error(self.problem)
        elif self.recovery == "partial":
            self.sheet(Diagnostics)
        elif self.recovery:
            draft = self.cfg
            step = self.recovery
            if step == "install":
                message = _("Install shortcuts and SSH aliases on this computer. The VM will stay unchanged.")
                args = ["install"]
            elif step == "sync":
                message = _("Start the VM if needed and apply the saved software selection and schedule.")
                args = ["agents", "sync"]
            else:
                message = _("Sign out of Ubuntu first. This starts the VM if needed, configures Ubuntu and "
                            "the selected tools, runs checks and installs shortcuts and SSH aliases.")
                args = ["setup"]

            def resume():
                if step != workspace.pending_step(self.machine, self.status):
                    return self.reload()
                if step == "setup":
                    # Never recreate a disappeared domain while recovering.
                    self.checked_command(draft, args, _("Ubuntu configured"), then=lambda:
                                         self.checked_command(draft, ["install"], _("Installation complete")))
                else:
                    self.checked_command(draft, args, _("Installation complete"))

            confirm(self, _("Continue on {machine}?").format(machine=self.machine), message,
                    _("Continue"), resume)
        elif self.status == "shut off":
            self.apply()
        elif self.status == "running":
            self.confirm_shutdown()

    def show_step(self, step):
        if step == self.last_step:
            return
        self.last_step = step
        self.install_panel.set_visible(bool(step))
        self.metrics.set_visible(not step)
        self.actions.set_visible(not step)
        if step:
            index, total, title = step
            self.install_step.set_text(title)
            self.install_count.set_text(_("Step {number} of {total}").format(number=index, total=total))
            self.install_bar.set_fraction((index - 1) / total)
            self.install_bar.update_property([Gtk.AccessibleProperty.LABEL], [title])

    def poll_step(self):
        if not self.reading_step:
            self.reading_step = True
            timer, name = self.progress_timer, self.machine

            def received(step):
                self.reading_step = False
                if step and self.progress_timer == timer and name == self.machine:
                    self.show_step(step)

            background(lambda: activity.current_installation(name), received, lambda _: received(None))
        return GLib.SOURCE_CONTINUE

    def command(self, args, success, then=None):
        if self.busy:
            return
        argv = self.cli(*args)
        self.working = True
        operation = args[1] if len(args) > 1 else None
        self.progress = {
            "bootstrap": _("Installing Ubuntu and tools. Keep this window open."),
            "install": _("Installing shortcuts…"),
            "setup": _("Configuring Ubuntu and tools…"),
            "agents": _("Updating agents and apps…") if args[1:2] == ["update"]
                      else _("Syncing selection and schedule…"),
            "config": _("Applying settings…"),
            "delete": _("Deleting machine…"),
            "rename": _("Renaming machine…"),
            "snapshot": {"restore": _("Restoring snapshot…"), "delete": _("Deleting snapshot…")}
                        .get(operation, _("Creating snapshot…")),
            "start": _("Starting VM…"),
            "stop": _("Requesting shutdown…"),
        }[args[0]]
        if args[0] in ("bootstrap", "setup") or args[:2] == ["agents", "sync"]:
            self.progress_timer = GLib.timeout_add(400, self.poll_step)
        self.paint()

        def execute():
            result = subprocess.run(argv, capture_output=True, text=True, errors="replace")
            if result.returncode:
                raise RuntimeError(result.stderr or result.stdout or _("Command failed"))

        def complete(error):
            if self.progress_timer is not None:
                GLib.source_remove(self.progress_timer)
                self.progress_timer = None
                self.show_step(None)
            self.working = False
            if error:
                operation = {"bootstrap": _("Installation"), "setup": _("Installation"), "install": _("Shortcut installation"),
                             "agents": _("Software update"), "config": _("Settings change"),
                             "start": _("Startup"), "stop": _("Shutdown"), "snapshot": _("Snapshot"),
                             "delete": _("Deletion"), "rename": _("Rename")}
                self.error(error, operation[args[0]])
            else:
                self.message(success)
                if then:
                    then()
            self.reload()

        background(execute, complete, complete)

    def reload(self):
        if not self.working and not self.checking and not self.closed:
            self.checking = True
            name = self.machine
            original = self.cfg

            def read():
                cfg = config.load(name)
                live = machines.inspect(name)
                pending = workspace.pending_step(name, live["state"])
                return cfg, live, machines.diff(cfg, live), pending, activity.current_installation(name)

            def finish(result=None, error=""):
                self.checking = False
                if self.closed or self.working:
                    return
                # A settings dialog may have saved a new selection during this read.
                if name != self.machine or self.cfg is not original:
                    self.reload()
                    return
                self.problem = error
                self.cfg, self.live, self.changes, self.recovery, step = result or (None, {}, {}, None, None)
                self.show_step(step)
                self.paint()
                if self.first_load:
                    self.first_load = False
                    if (not self.busy and self.status == "missing" and not self.recovery and not config.path(name).exists()
                            and not self.get_visible_dialog()):
                        self.new_machine()

            background(read, finish, lambda err: finish(error=err))
        return GLib.SOURCE_CONTINUE

    def paint(self):
        dialog = self.get_visible_dialog()
        if isinstance(dialog, Hardware):
            dialog.refresh_delete()
        if isinstance(dialog, Snapshots):
            dialog.refresh_actions()
        if isinstance(dialog, History) and not self.busy and dialog.status != self.status:
            dialog.refresh()
        running = self.status == "running"
        missing = self.status == "missing"
        ready = not self.busy and self.status in ("shut off", "running", "paused")
        self.name.set_text(self.machine)
        draft = self.can_rename()
        self.draft_name.set_text(self.machine)
        self.rename.set_visible(draft)
        self.rename.set_sensitive(not self.busy)
        self.name.set_visible(not draft)
        self.choose.set_sensitive(not self.busy)
        self.add_machine.set_sensitive(not self.busy)
        self.settings.set_sensitive(bool(self.cfg) and not self.busy)
        self.desktop.set_sensitive(ready or (missing and not self.busy and not self.recovery))
        self.desktop.set_label({"running": _("Open desktop"), "missing": _("Create VM…"),
                                "paused": _("Resume and open desktop")}.get(self.status, _("Start and open desktop")))
        for widget in (self.password, self.terminal, self.snapshots):
            widget.set_sensitive(ready)
            widget.set_visible(not missing)
        self.history.set_sensitive(not self.busy)
        for widget in (self.agents, self.shares):
            widget.set_sensitive(bool(self.cfg) and not self.busy)
        self.power.set_sensitive(running and ready)
        self.power.set_visible(running)
        self.spinner.set_spinning(self.busy)
        self.spinner.set_visible(self.busy)
        badge = {"running": _("Running"), "shut off": _("Off"), "paused": _("Paused"), "missing": _("Not created"),
                 "in shutdown": _("Shutting down…")}.get(
                     self.status, _("Unavailable") if self.problem else _("Connecting…"))
        self.badge.set_text("●  " + (_("Working…") if self.busy else badge))
        self.badge.set_css_classes(["caption-heading", "success" if running and not self.busy else "dim-label"])

        notice, action = "", None
        if self.busy:
            notice = self.progress if self.working else _("Installation in progress")
        elif self.problem:
            notice, action = _("Could not read the settings or VM status"), _("Details")
        elif self.recovery == "partial":
            notice, action = _("Local files exist but the VM is missing."), _("Diagnostics")
        elif self.recovery:
            notice = {"setup": _("Ubuntu installation is incomplete."),
                      "install": _("Host shortcuts are incomplete."),
                      "sync": _("Selection saved. Software installation is incomplete.")}[self.recovery]
            action = _("Continue…") if ready else None
        elif self.changes:
            if self.status == "shut off":
                notice, action = _("Settings are ready to apply"), _("Apply")
            else:
                notice = _("Shut down the VM to apply the changes.")
                action = _("Shut down") if running else None
        self.notice.set_button_label(action)
        self.notice.set_title(notice)
        self.notice.set_revealed(bool(notice))
        self.body.set_spacing(8 if notice else 14)
        if not self.cfg:
            self.subtitle.set_text("")
            self.password.set_subtitle("")
            for metric in (self.cpu, self.memory, self.disk):
                metric.update("—")
            return

        subtitle = self.live.get("ip", "") if running else ""
        if self.live.get("accel3d") is False:
            subtitle = "  ·  ".join(filter(None, (subtitle, _("Software rendering"))))
        self.subtitle.set_text(subtitle)
        self.password.set_subtitle(_("superpair account · Administrator") if self.live.get("dev_sudo", False)
                                   else _("superpair account"))
        self.terminal.set_tooltip_text(_("Open a shell as superpair") if running else _("Start the VM and open a shell as superpair"))
        desired = self.cfg["resources"]
        cpu = self.live.get("cpu_percent")
        text = f"{self.live.get('cpu') or desired['cpu']} vCPU"
        if cpu is not None:
            text += "  ·  " + _("{percent}%").format(percent=round(cpu))
        self.cpu.update(text, cpu / 100 if cpu is not None else None)
        for metric, key in ((self.memory, "memory"), (self.disk, "disk")):
            total = self.live.get(key) or desired[key]
            used = self.live.get(key + "_used")
            capacity = _("{total} GiB").format(total=pretty(total))
            if used is not None:
                capacity = _("{used} / {total} GiB").format(used=pretty(used), total=pretty(total))
            metric.update(capacity, used / total if used is not None else None)


def run(initial_machine=None):
    # Forward --machine to an existing instance, without changing the CLI default.
    app = Adw.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def command_line(application, command):
        machine = config.valid_name(command.get_arguments()[1])
        window = application.get_active_window() or Window(application, machine)
        if window.machine != machine:
            if window.busy or window.get_visible_dialog():
                window.present()
                window.message(_("Finish the current operation before switching machines."))
                return 1
            window.select(machine, persist=False)
        window.present()
        return 0

    app.connect("command-line", command_line)
    return app.run(["spair", initial_machine or config.active_name()])
