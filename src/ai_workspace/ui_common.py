"""Shared native widgets and dispatch onto GTK's main thread."""
import threading

import gi
from .i18n import _

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk, Pango


def label(text, *styles, **kwargs):
    return Gtk.Label(label=text, xalign=0, css_classes=styles, **kwargs)


def button(text, action, *styles, **kwargs):
    widget = Gtk.Button(label=text, css_classes=styles, **kwargs)
    widget.connect("clicked", lambda *_args: action())
    return widget


def icon_button(icon, description, action):
    widget = Gtk.Button(icon_name=icon, tooltip_text=description, valign=Gtk.Align.CENTER)
    widget.update_property([Gtk.AccessibleProperty.LABEL], [description])
    widget.connect("clicked", lambda *_args: action())
    return widget


def row(group, title, icon, action, subtitle=""):
    widget = Adw.ActionRow(title=title, subtitle=subtitle, activatable=True,
                           use_markup=False, subtitle_lines=1)
    if icon:
        widget.add_prefix(Gtk.Image.new_from_icon_name(icon))
    widget.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
    widget.connect("activated", lambda *_args: action())
    group.add(widget)
    return widget


def background(work, done, failed):
    """Only work executes in the worker. The completion handlers may touch GTK."""
    def once(handler, result):
        handler(result)
        return GLib.SOURCE_REMOVE

    def run():
        try:
            result = work()
        except Exception as exc:
            GLib.idle_add(once, failed, str(exc))
        else:
            GLib.idle_add(once, done, result)

    threading.Thread(target=run, daemon=True).start()


def confirm(parent, title, details, accept, action, *, destructive=False):
    dialog = Adw.AlertDialog(heading=title, body=details, body_use_markup=False)
    dialog.add_response("no", _("Cancel"))
    dialog.add_response("yes", accept)
    appearance = Adw.ResponseAppearance
    dialog.set_response_appearance("yes", appearance.DESTRUCTIVE if destructive else appearance.SUGGESTED)
    dialog.set_default_response("no")
    dialog.set_close_response("no")
    dialog.connect("response", lambda _dialog, answer: action() if answer == "yes" else None)
    dialog.present(parent)


class Sheet(Adw.Dialog):
    """A scrollable preferences page, with actions always within reach."""
    def __init__(self, owner, title):
        super().__init__(title=title, content_width=510, content_height=606)
        self.owner = owner
        self.header = Adw.HeaderBar()
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(self.header)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=18,
                            margin_end=18, margin_top=10, margin_bottom=12)
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.scroll.set_child(self.body)
        toolbar.set_content(self.scroll)
        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                         margin_start=18, margin_end=18, margin_bottom=18, margin_top=6)
        self.error = label("", "error", "caption", wrap=True, visible=False,
                           wrap_mode=Pango.WrapMode.WORD_CHAR, lines=4, ellipsize=Pango.EllipsizeMode.END)
        self.buttons = Gtk.Box(spacing=8, homogeneous=True)
        footer.append(self.error)
        footer.append(self.buttons)
        toolbar.add_bottom_bar(footer)
        self.set_child(toolbar)

    def group(self, title="", description=""):
        group = Adw.PreferencesGroup(title=title, description=description)
        self.body.append(group)
        return group

    def action(self, text, callback, primary=False):
        widget = button(text, callback, "suggested-action" if primary else "raised",
                        height_request=40, hexpand=True)
        self.buttons.append(widget)
        return widget

    def fail(self, reason):
        self.error.set_text(str(reason))
        self.error.set_tooltip_text(str(reason))
        self.error.set_visible(True)
