"""Show machine checks, log sources and local file locations."""
import json
import subprocess

from . import diagnostics
from .ui_preferences import Agents, Locations
from .i18n import _
from . import ui_compat as ui
from .ui_common import Adw, Gtk, Pango, background, button, icon_button, label


class Diagnostics(ui.Dialog):
    def __init__(self, owner):
        super().__init__(title=_("Diagnostics"), content_width=540, content_height=610)
        self.owner = owner
        self.pages = (("doctor",), ("logs", "--source", "app"), ("logs", "--source", "libvirt"),
                      ("logs", "--source", "guest"))
        self.revision = 0
        self.report = ""
        toolbar = ui.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)
        self.copy = icon_button("edit-copy-symbolic", _("Copy this view"), self.copy_report)
        self.reload = icon_button("view-refresh-symbolic", _("Refresh"), self.refresh)
        self.locations = icon_button("folder-open-symbolic", _("File locations"),
                                     lambda: Locations(self.owner).present(self))
        header.pack_start(self.locations)
        header.pack_start(self.reload)
        header.pack_end(self.copy)
        self.choice = Gtk.DropDown.new_from_strings([_("Health checks"), _("Activity log"),
                                                     _("Virtualization log"), _("Ubuntu boot log")])
        self.choice.set_hexpand(True)
        selector = Gtk.Box(margin_start=16, margin_end=16, margin_top=6, margin_bottom=10)
        selector.append(self.choice)
        toolbar.add_top_bar(selector)
        self.access = label(_("The VM must be running to read this log. Reading it uses the administrator account."),
                            "caption", "dim-label", wrap=True, margin_start=18, margin_end=18, margin_bottom=8)
        toolbar.add_top_bar(self.access)
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        toolbar.set_content(self.scroll)
        self.toast = Adw.ToastOverlay(child=toolbar)
        self.set_child(self.toast)
        self.choice.connect("notify::selected", lambda *_: self.refresh())
        self.connect("closed", self.invalidate)
        self.refresh()

    def invalidate(self, *_):
        self.revision += 1

    def refresh(self):
        self.invalidate()
        request = self.revision
        args = self.pages[self.choice.get_selected()]
        argv = self.owner.cli(*args, "--json")
        self.access.set_visible(args[-1] == "guest")
        self.copy.set_sensitive(False)
        self.reload.set_sensitive(False)
        self.scroll.set_child(Gtk.Spinner(spinning=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER))

        def read():
            result = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=25)
            if not result.stdout:
                raise RuntimeError(_("Could not run diagnostics."))
            return json.loads(result.stdout)

        def show(result):
            if self.revision != request:
                return
            self.reload.set_sensitive(True)
            if "checks" in result:
                self.show_checks(result["checks"])
            else:
                lines = result.get("lines", [])
                self.report = result.get("error") or "\n".join(reversed(lines))
                self.scroll.set_child(label(self.report or _("No events yet."), "monospace", "caption",
                                            selectable=True, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                            margin_start=18, margin_end=18, margin_top=8, margin_bottom=16,
                                            valign=Gtk.Align.START))
            self.copy.set_sensitive(bool(self.report))
            self.scroll.get_vadjustment().set_value(0)

        background(read, show, lambda error: show({"error": error}))

    def show_checks(self, checks):
        self.report = diagnostics.display(checks)
        group = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"],
                            margin_top=4, margin_bottom=16, margin_start=16, margin_end=16,
                            valign=Gtk.Align.START)
        styles = {"error": ("dialog-error-symbolic", "error", _("Error")),
                  "warning": ("dialog-warning-symbolic", "warning", _("Warning")),
                  "running": ("emblem-synchronizing-symbolic", "accent", _("Installation in progress")),
                  "skip": ("media-playback-pause-symbolic", "dim-label", _("Skipped")),
                  "ok": ("object-select-symbolic", "success", _("OK"))}
        for item in sorted(checks, key=lambda check: list(styles).index(check["status"])):
            icon, style, status = styles[item["status"]]
            row = Gtk.Box(spacing=10, margin_top=7, margin_bottom=7, margin_start=12, margin_end=12)
            row.append(Gtk.Image(icon_name=icon, css_classes=[style], tooltip_text=status))
            if item["status"] == "ok":
                row.append(label(item["title"], hexpand=True))
                if item["detail"]:
                    row.append(label(item["detail"], "dim-label", ellipsize=Pango.EllipsizeMode.END,
                                     tooltip_text=item["detail"]))
            else:
                block = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                block.append(label(item["title"], "heading"))
                key = item.get("id")
                detail = item["detail"]
                if key == "agents" and self.owner.cfg:
                    detail = _("Some selected tools are missing.")
                    block.append(button(_("Review tools"), lambda: Agents(self.owner).present(self), "flat"))
                elif key == "credentials":
                    detail = _("Missing SSH files.")
                    block.append(button(_("Show file locations"), lambda: Locations(self.owner).present(self), "flat"))
                elif key == "setup" and self.owner.recovery:
                    detail = _("Guest setup is incomplete.")
                if detail:
                    block.append(label(detail, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True))
                row.append(block)
            group.append(Gtk.ListBoxRow(child=row, activatable=False, selectable=False))
        self.scroll.set_child(group)

    def copy_report(self):
        if self.report:
            self.get_clipboard().set(self.report)
            self.toast.add_toast(Adw.Toast(title=_("Copied. Review before sharing."), timeout=3))
