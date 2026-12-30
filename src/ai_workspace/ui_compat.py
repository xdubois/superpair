"""GTK 4.6 and libadwaita 1.1 equivalents for newer widgets."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, GObject, Gtk, Pango


# 1.5 can leave a nested alert active after dismissal (e.g. history import).
if Adw.get_minor_version() >= 6:
    Dialog = Adw.Dialog
    ApplicationWindow = Adw.ApplicationWindow
    AlertDialog = Adw.AlertDialog
    AboutDialog = Adw.AboutDialog
    ResponseAppearance = Adw.ResponseAppearance
else:
    class ApplicationWindow(Adw.ApplicationWindow):
        def get_visible_dialog(self):
            parent = self
            while True:
                child = next((w for w in Gtk.Window.list_toplevels()
                              if w.get_visible() and w.get_transient_for() == parent), None)
                if child is None:
                    return parent if parent != self else None
                parent = child

    class Dialog(Adw.Window):
        __gsignals__ = {"closed": (GObject.SignalFlags.RUN_LAST, None, ())}

        def __init__(self, title, content_width, content_height):
            super().__init__(title=title, modal=True, default_width=content_width,
                             default_height=content_height, destroy_with_parent=True)
            self.connect("close-request", self._closing)
            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", self._key)
            self.add_controller(keys)

        def _key(self, _controller, key, *_args):
            if key == Gdk.KEY_Escape:
                self.close()
                return True
            return False

        def _closing(self, *_args):
            if not self.get_deletable():
                return True
            self.emit("closed")
            return False

        def present(self, parent):
            self.set_transient_for(parent)
            super().present()

        def set_content_height(self, height):
            self.set_default_size(self.get_default_size()[0], height)

        def set_child(self, child):
            self.set_content(child)

        def set_can_close(self, value):
            self.set_deletable(value)

        def force_close(self):
            self.set_deletable(True)
            self.close()

    class ResponseAppearance:
        DESTRUCTIVE = "destructive-action"
        SUGGESTED = "suggested-action"

    class AlertDialog(Dialog):
        __gsignals__ = {"response": (GObject.SignalFlags.RUN_LAST, None, (str,))}

        def __init__(self, heading, body, body_use_markup=False):
            super().__init__(heading, 440, -1)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            box.append(Adw.HeaderBar())
            self.body = Gtk.Label(label=body, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                  margin_start=18, margin_end=18, selectable=True)
            box.append(Gtk.ScrolledWindow(child=self.body, propagate_natural_height=True,
                                          max_content_height=360, hscrollbar_policy=Gtk.PolicyType.NEVER))
            self.extra = Gtk.Box(halign=Gtk.Align.CENTER)
            box.append(self.extra)
            self.buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                                   margin_start=18, margin_end=18, margin_bottom=18)
            box.append(self.buttons)
            self.set_content(box)
            self.responses = {}
            self.appearance = {}
            self.default = None

        def add_response(self, key, text):
            widget = Gtk.Button(label=text)
            self.buttons.append(widget)
            self.responses[key] = widget

            def choose(*_args):
                self.close()
                self.emit("response", key)
            widget.connect("clicked", choose)

        def set_response_appearance(self, key, style):
            self.appearance[key] = style
            self.responses[key].add_css_class(style)

        def get_response_appearance(self, key):
            return self.appearance[key]

        def set_response_enabled(self, key, enabled):
            self.responses[key].set_sensitive(enabled)

        def get_response_enabled(self, key):
            return self.responses[key].get_sensitive()

        def set_default_response(self, key):
            self.default = key
            self.set_default_widget(self.responses[key])
            self.set_focus(self.responses[key])

        def set_close_response(self, key):
            # Closing a window always cancels. Never activate a destructive action.
            self.set_default_response(key)

        def get_default_response(self):
            return self.default

        def get_heading(self):
            return self.get_title()

        def get_body(self):
            return self.body.get_text()

        def set_body(self, value):
            self.body.set_text(value)

        def set_extra_child(self, widget):
            self.extra.append(widget)

        def get_extra_child(self):
            return self.extra.get_first_child()

        def get_response_label(self, key):
            return self.responses[key].get_label()

        def has_response(self, key):
            return key in self.responses

    class AboutDialog(Dialog):
        def __init__(self, application_name, application_icon, developer_name, version, comments, issue_url):
            super().__init__(application_name, 380, -1)
            self.version, self.issue_url = version, issue_url
            self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_bottom=18)
            self.box.append(Adw.HeaderBar())
            self.box.append(Gtk.Image(icon_name=application_icon, pixel_size=64))
            self.box.append(Gtk.Label(label=f"{application_name} {version} · {developer_name}"))
            self.box.append(Gtk.Label(label=comments, wrap=True, halign=Gtk.Align.CENTER))
            self.add_link("GitHub Issues", issue_url)
            self.set_content(self.box)

        def add_link(self, title, url):
            self.box.append(Gtk.LinkButton(label=title, uri=url))

        def get_application_name(self):
            return self.get_title()

        def get_version(self):
            return self.version

        def get_issue_url(self):
            return self.issue_url


if hasattr(Adw, "ToolbarView"):
    ToolbarView = Adw.ToolbarView
else:
    class ToolbarView(Gtk.Box):
        def __init__(self):
            super().__init__(orientation=Gtk.Orientation.VERTICAL)

        def add_top_bar(self, child):
            self.append(child)

        def set_content(self, child):
            child.set_vexpand(True)
            self.append(child)

        def add_bottom_bar(self, child):
            self.append(child)


if hasattr(Adw, "Banner"):
    Banner = Adw.Banner
else:
    class Banner(Gtk.Box):
        __gsignals__ = {"button-clicked": (GObject.SignalFlags.RUN_LAST, None, ())}

        def __init__(self, use_markup=False):
            super().__init__(spacing=8, margin_start=12, margin_end=12)
            self.title = Gtk.Label(wrap=True, hexpand=True)
            self.action = Gtk.Button()
            self.action.connect("clicked", lambda *_: self.emit("button-clicked"))
            self.append(self.title)
            self.append(self.action)

        def set_button_label(self, text):
            self.action.set_label(text or "")
            self.action.set_visible(bool(text))

        def set_title(self, title):
            self.title.set_text(title)

        def get_title(self):
            return self.title.get_text()

        def set_revealed(self, visible):
            self.set_visible(visible)

        def get_revealed(self):
            return self.get_visible()


def row_properties(props):
    # Older rows always parse markup. Escape dynamic text such as host paths.
    if not hasattr(Adw.PreferencesRow.props, "use_markup") and props.pop("use_markup", True) is False:
        for key in ("title", "subtitle"):
            if key in props:
                props[key] = GLib.markup_escape_text(props[key])
    if not hasattr(Adw.ActionRow.props, "subtitle_selectable"):
        props.pop("subtitle_selectable", None)
    return props


def action_row(**props):
    return Adw.ActionRow(**row_properties(props))


if hasattr(Adw, "SwitchRow"):
    SwitchRow = Adw.SwitchRow
else:
    class SwitchRow(Adw.ActionRow):
        active = GObject.Property(type=bool, default=False)

        def __init__(self, **props):
            super().__init__(**row_properties(props))
            toggle = Gtk.Switch(valign=Gtk.Align.CENTER)
            self.bind_property("active", toggle, "active",
                               GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
            self.add_suffix(toggle)
            self.set_activatable_widget(toggle)

        def get_active(self):
            return self.active

        def set_active(self, active):
            self.active = active


def spin_field(add, title, low, high):
    if hasattr(Adw, "SpinRow"):
        field = Adw.SpinRow.new_with_range(low, high, 1)
        field.set_title(title)
        add(field)
    else:
        row = action_row(title=title)
        field = Gtk.SpinButton.new_with_range(low, high, 1)
        field.set_valign(Gtk.Align.CENTER)
        row.add_suffix(field)
        add(row)
    return field


if hasattr(Adw, "EntryRow"):
    EntryRow = Adw.EntryRow
else:
    class EntryRow(Adw.ActionRow):
        def __init__(self, title, text):
            super().__init__(title=title)
            self.entry = Gtk.Entry(text=text, hexpand=True, valign=Gtk.Align.CENTER)
            self.add_suffix(self.entry)
            self.set_activatable_widget(self.entry)

        def set_text(self, value):
            self.entry.set_text(value)

        def get_text(self):
            return self.entry.get_text()


def choose_file(parent, title, action, callback, filename=None):
    """Use native portals where available, including on GTK before 4.10."""
    chooser = Gtk.FileChooserNative(title=title, transient_for=parent.get_root(),
                                    modal=True, action=action)
    if filename:
        chooser.set_current_name(filename)

    def selected(dialog, response):
        file = dialog.get_file() if response == Gtk.ResponseType.ACCEPT else None
        dialog.destroy()
        if file is not None:
            callback(file.get_path())

    chooser.connect("response", selected)
    chooser.show()
