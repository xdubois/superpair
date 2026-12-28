"""Native AI Workspace panel. The CLI owns every machine-changing operation."""
import subprocess

import config
import machines
import workspace
from i18n import _
from install import APP_ID
from ui_common import Adw, GLib, Gtk, Pango, background, button, confirm, icon_button, label, row
from ui_preferences import Agents, Hardware, NewProfile, Shares, Snapshots
from gi.repository import Gio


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


class Window(Adw.ApplicationWindow):
    def __init__(self, app, profile=None):
        super().__init__(application=app, title="AI Workspace", default_width=520, default_height=656)
        self.profile = profile or config.active_name()
        self.cfg = None
        self.live = {}
        self.changes = {}
        self.checking = self.busy = self.closed = False
        self.progress = ""
        self.problem = ""
        self.toast = Adw.ToastOverlay()
        self.set_content(self.toast)
        toolbar = Adw.ToolbarView()
        self.toast.set_child(toolbar)
        header = Adw.HeaderBar()
        header.set_title_widget(label("AI Workspace", "heading"))
        self.settings = icon_button("emblem-system-symbolic", _("Profile settings"),
                                    lambda: self.sheet(Hardware))
        header.pack_start(self.settings)
        self.add_profile = icon_button("list-add-symbolic", _("New profile"), lambda: self.sheet(NewProfile))
        header.pack_start(self.add_profile)
        toolbar.add_top_bar(header)
        self.notice = Adw.Banner(use_markup=False)
        self.notice.connect("button-clicked", self.notice_action)
        toolbar.add_top_bar(self.notice)
        self.spinner = Gtk.Spinner()
        header.pack_end(self.spinner)

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        toolbar.set_content(scroll)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=22,
                       margin_end=22, margin_top=12, margin_bottom=14)
        scroll.set_child(Adw.Clamp(child=body, maximum_size=640, tightening_threshold=520))

        hero = Gtk.Box(spacing=12)
        body.append(hero)
        icon = Gtk.Image.new_from_file(str(workspace.ROOT / "assets/workspace.svg"))
        icon.set_pixel_size(64)
        hero.append(icon)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                       valign=Gtk.Align.CENTER, hexpand=True)
        self.choose = Gtk.MenuButton(css_classes=["flat"], halign=Gtk.Align.START,
                                     tooltip_text=_("Switch profile"))
        self.choose.set_create_popup_func(self.profile_menu)
        self.name = label(self.profile, "title-2", ellipsize=Pango.EllipsizeMode.END, max_width_chars=22)
        self.choose.set_child(self.name)
        self.choose.set_always_show_arrow(True)
        self.subtitle = label("", "dim-label", "caption", margin_start=10, wrap=True)
        info.append(self.choose)
        info.append(self.subtitle)
        hero.append(info)
        self.badge = label(_("Connecting…"), "caption-heading", valign=Gtk.Align.CENTER)
        hero.append(self.badge)

        self.cpu = Metric(_("CPU"), _("Average usage across virtual CPUs"))
        self.memory = Metric(_("Memory"), _("Resident memory used by QEMU on the host"))
        self.disk = Metric(_("Disk"), _("Space allocated to the QCOW2 disk on the host"))
        metrics = Gtk.Box(homogeneous=True, spacing=18, margin_start=5, margin_end=5)
        for metric in (self.cpu, self.memory, self.disk):
            metrics.append(metric)
        body.append(metrics)

        actions = Gtk.Box(spacing=10)
        self.desktop = button(_("Open desktop"), self.open_desktop, "suggested-action",
                              height_request=46, hexpand=True)
        self.terminal = button(_("SSH terminal"), lambda: self.launch("ssh"), width_request=142)
        actions.append(self.desktop)
        actions.append(self.terminal)
        body.append(actions)

        manage = Adw.PreferencesGroup()
        self.agents = row(manage, _("Agents and updates"), "applications-engineering-symbolic",
                          lambda: self.sheet(Agents))
        self.shares = row(manage, _("Shared folders"), "folder-symbolic", lambda: self.sheet(Shares))
        self.snapshots = row(manage, _("Snapshots"), "camera-photo-symbolic", lambda: self.sheet(Snapshots))
        body.append(manage)
        access = Adw.PreferencesGroup()
        self.password = row(access, _("Desktop password"), "view-reveal-symbolic", self.reveal, _("dev account"))
        self.admin = row(access, _("Administration"), "security-high-symbolic", lambda: self.launch("admin"))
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

    def on_close(self, *_args):
        if self.busy:
            self.message(_("Wait for the operation to finish before closing the window."))
            return True
        self.closed = True
        GLib.source_remove(self.poll)
        return False

    def profile_menu(self, menu):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        scroll = Gtk.ScrolledWindow(child=box, max_content_height=350, propagate_natural_height=True,
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        popover = Gtk.Popover(child=scroll)
        try:
            profiles = config.profiles()
        except (ValueError, OSError) as error:
            return self.error(str(error))
        for name in sorted(set(profiles) | {self.profile}):
            item = button(("✓  " if name == self.profile else "") + name,
                          lambda n=name: (popover.popdown(), self.select(n)), "flat")
            box.append(item)
        box.append(Gtk.Separator())
        box.append(button(_("New profile…"), lambda: (popover.popdown(), self.sheet(NewProfile)), "flat"))
        menu.set_popover(popover)
        popover.connect("closed", lambda *_args: menu.set_popover(None))

    def select(self, name, *, persist=True):
        if self.busy:
            return
        try:
            if persist:
                config.set_active(name)
        except (ValueError, OSError, RuntimeError) as error:
            return self.error(str(error))
        self.profile = name
        self.cfg = None
        self.live = {}
        self.problem = ""
        self.changes = {}
        self.paint()
        self.reload()

    def sheet(self, editor):
        try:
            editor(self).present(self)
        except (OSError, ValueError, RuntimeError) as exc:
            self.error(str(exc))

    def reveal(self):
        try:
            secret = (workspace.state_dir(self.profile) / "desktop-password").read_text().strip()
        except OSError as exc:
            return self.error(str(exc))
        dialog = Adw.AlertDialog(heading=_("dev account"), body=_("Initial desktop password"))
        dialog.set_extra_child(label(secret, "monospace", "title-3", selectable=True, halign=Gtk.Align.CENTER))
        dialog.add_response("close", _("Close"))
        dialog.present(self)

    def confirm_shutdown(self):
        confirm(self, _("Shut down the VM?"), _("Save your work first. SSH sessions will close."),
                _("Shut down"), lambda: self.command(["stop"], _("Asked Ubuntu to shut down")), destructive=True)

    def message(self, text):
        self.toast.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=5))

    def error(self, reason):
        dialog = Adw.AlertDialog(heading=_("Operation failed"), body_use_markup=False,
                                 body=reason.strip()[-1100:] or _("Check the VM status."))
        dialog.add_response("close", _("Close"))
        dialog.present(self)

    def cli(self, *args):
        return [str(workspace.ROOT / "ai"), "--profile", self.profile, *args]

    def launch(self, action):
        command = self.cli(action)
        if action in ("ssh", "admin"):
            command = ["ptyxis", "--new-window", "--", *command]
        try:
            subprocess.Popen(command)
        except OSError as error:
            self.error(str(error))

    def open_desktop(self):
        if self.status == "missing":
            self.bootstrap()
        elif self.status == "running":
            self.launch("desktop")
        elif self.status in ("paused", "shut off"):
            self.command(["start"], _("VM started"), then=lambda: self.launch("desktop"))

    def bootstrap(self):
        spec = self.cfg["resources"]
        details = [_("Profile {profile} will use {cpu} vCPU, {memory} GiB of RAM and a {disk} GiB disk.")
                   .format(profile=self.profile, **spec)]
        if self.cfg["shared_folders"]:
            details.append(self.sharing_summary())
        details.append(_("Ubuntu, GNOME and development tools will be downloaded. "
                         "Volumes will be stored in {path}.").format(path=workspace.pool_path(self.profile)))
        details.append(_("If needed, libvirt-qemu will get permission to traverse your home folder "
                         "and the folders leading to the volumes without listing their contents."))
        details.append(_("Setup will add shortcuts and SSH aliases on the host. Keep this window open."))
        confirm(self, _("Create VM?"), "\n\n".join(details), _("Create and install"),
                self.checked_command(["bootstrap", "--allow-home-traversal"], _("VM configured")))

    def sharing_summary(self):
        folders = self.cfg["shared_folders"]
        writable = sum(not share["readonly"] for share in folders)
        return _("Shared folders   {total} total, {writable} writable").format(total=len(folders), writable=writable)

    def checked_command(self, args, success):
        """Bind confirmation to the YAML that was shown in the dialog."""
        draft = self.cfg

        def execute():
            try:
                if draft != config.load(self.profile):
                    return self.error(_("The file has changed. Review the settings before continuing."))
            except (OSError, ValueError) as exc:
                return self.error(str(exc))
            self.command(args, success)

        return execute

    def apply(self):
        if self.status != "shut off":
            return self.message(_("Shut down the VM before applying these settings."))
        if any(key.startswith("network.") for key in self.changes):
            return self.error(_("The profile network differs from the VM network. "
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
        if self.live.get("accel3d") is False:
            details.append(_("Enable 3D acceleration"))
        if "graphics.gpu" in self.changes:
            old, new = self.changes["graphics.gpu"]
            details.append(f"GPU   {old or '—'} → {new}")
        if "shared_folders" in self.changes:
            details.append(self.sharing_summary())
        if "resources.disk" in self.changes:
            details.append("\n" + _("Increasing the disk size is irreversible."))
        confirm(self, _("Apply settings?"), "\n".join(details), _("Apply"),
                self.checked_command(["config", "apply"], _("Settings applied")))

    def notice_action(self, *_args):
        if self.problem:
            self.error(self.problem)
        elif self.status == "shut off":
            self.apply()
        elif self.status == "running":
            self.confirm_shutdown()

    def command(self, args, success, then=None):
        if self.busy:
            return
        argv = self.cli(*args)
        self.busy = True
        self.progress = {
            "bootstrap": _("Installing Ubuntu and tools. Keep this window open."),
            "check": _("Checking 3D, desktop and tools…"),
            "agents": _("Updating agents…") if args[1:2] == ["update"]
                      else _("Syncing agents and schedule…"),
            "config": _("Applying settings…"),
            "snapshot": _("Restoring snapshot…") if args[1:2] == ["restore"] else _("Creating snapshot…"),
            "start": _("Starting VM…"),
            "stop": _("Requesting shutdown…"),
        }[args[0]]
        self.paint()

        def execute():
            result = subprocess.run(argv, capture_output=True, text=True, errors="replace")
            if result.returncode:
                raise RuntimeError(result.stderr or result.stdout or _("Command failed"))

        def complete(error):
            self.busy = False
            if error:
                self.error(error)
            else:
                self.message(success)
                if then:
                    then()
            self.reload()

        background(execute, complete, complete)

    def reload(self):
        if not self.busy and not self.checking and not self.closed:
            self.checking = True
            name = self.profile

            def read():
                cfg = config.load(name)
                live = machines.inspect(name)
                return cfg, live, machines.diff(cfg, live)

            def finish(result=None, error=""):
                self.checking = False
                if self.closed or self.busy:
                    return
                if name != self.profile:
                    self.reload()
                    return
                self.problem = error
                self.cfg, self.live, self.changes = result or (None, {}, {})
                self.paint()

            background(read, finish, lambda err: finish(error=err))
        return GLib.SOURCE_CONTINUE

    def paint(self):
        running = self.status == "running"
        missing = self.status == "missing"
        ready = not self.busy and self.status in ("shut off", "running", "paused")
        self.name.set_text(self.profile)
        self.choose.set_sensitive(not self.busy)
        self.add_profile.set_sensitive(not self.busy)
        self.settings.set_sensitive(bool(self.cfg) and not self.busy)
        incompatible = running and self.live.get("accel3d") is False
        self.desktop.set_sensitive((ready and not incompatible) or (missing and not self.busy))
        self.desktop.set_label({"running": _("Open desktop"), "missing": _("Create VM…"),
                                "paused": _("Resume session")}.get(self.status, _("Start VM and open desktop")))
        for widget in (self.admin, self.password, self.terminal, self.snapshots):
            widget.set_sensitive(ready)
            widget.set_visible(not missing)
        if incompatible:
            self.terminal.set_sensitive(False)
            self.admin.set_sensitive(False)
        for widget in (self.agents, self.shares):
            widget.set_sensitive(bool(self.cfg) and not self.busy)
        self.power.set_sensitive(running and ready)
        self.power.set_visible(not missing)
        self.spinner.set_spinning(self.busy)
        self.spinner.set_visible(self.busy)
        badge = {"running": _("Running"), "shut off": _("Off"), "paused": _("Paused"), "missing": _("Not created"),
                 "in shutdown": _("Shutting down…")}.get(
                     self.status, _("Unavailable") if self.problem else _("Connecting…"))
        self.badge.set_text("●  " + (_("Working…") if self.busy else badge))
        self.badge.set_css_classes(["caption-heading", "success" if running and not self.busy else "dim-label"])

        notice, action = "", None
        if self.busy:
            notice = self.progress
        elif self.problem:
            notice, action = _("Could not read the profile or VM status"), _("Details")
        elif incompatible:
            notice, action = _("Shut down the VM to enable the required 3D acceleration."), _("Shut down")
        elif self.changes or self.live.get("accel3d") is False and not missing:
            if self.status == "shut off":
                notice, action = _("Profile changes are ready to apply"), _("Apply")
            else:
                notice = _("Shut down the VM to apply profile changes.")
                action = _("Shut down") if running else None
        self.notice.set_button_label(action)
        self.notice.set_title(notice)
        self.notice.set_revealed(bool(notice))
        if not self.cfg:
            self.subtitle.set_text("")
            self.admin.set_subtitle("")
            for metric in (self.cpu, self.memory, self.disk):
                metric.update("—")
            return

        ip = self.live.get("ip") or self.cfg["network"]["ip"]
        graphics = "  ·  3D" if self.live.get("accel3d") else ""
        gpu = self.live.get("gpu") or {}
        device = gpu.get("label", "")
        if (device and self.cfg["graphics"]["gpu"] == "auto" and self.live.get("failed_gpus")
                and device not in self.live["failed_gpus"]):
            device = _("{gpu} · fallback").format(gpu=device)
        self.subtitle.set_text(f"Ubuntu 26.04  ·  GNOME{graphics}\n{ip}" + ("\n" + device if device else ""))
        self.subtitle.set_tooltip_text(gpu.get("node"))
        aliases = {u: a for a, u in workspace.aliases(self.profile).items()}
        self.admin.set_subtitle("ssh " + aliases["ops"])
        self.terminal.set_tooltip_text("ssh " + aliases["dev"])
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


def run(initial_profile=None):
    # Forward --profile to an existing instance, without changing the CLI default.
    app = Adw.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def command_line(application, command):
        profile = config.valid_name(command.get_arguments()[1])
        window = application.get_active_window() or Window(application, profile)
        if window.profile != profile:
            if window.busy or window.get_visible_dialog():
                window.present()
                window.message(_("Finish the current operation before switching profiles."))
                return 1
            window.select(profile, persist=False)
        window.present()
        return 0

    app.connect("command-line", command_line)
    return app.run(["aibox", initial_profile or config.active_name()])
