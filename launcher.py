"""Small native controller. No HTTP listener or resident service."""
import subprocess
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from install import APP_ID
from workspace import ROOT, STATE, VCPUS, RAM_GIB, DISK_GIB, IP, state


def label(text, *styles, **kwargs):
    result = Gtk.Label(label=text, xalign=0, **kwargs)
    for style in styles:
        result.add_css_class(style)
    return result


def button(text, action, style=None):
    widget = Gtk.Button(label=text)
    if style:
        widget.add_css_class(style)
    widget.connect("clicked", lambda *_: action())
    return widget


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="AI Workspace", default_width=478)
        self.busy = False
        self.checking = False
        self.status = None
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(label("AI Workspace", "heading"))
        settings = Gtk.Button(icon_name="emblem-system-symbolic",
                              tooltip_text="Réglages dans virt-manager")
        settings.connect("clicked", lambda *_: self.invoke("settings"))
        header.pack_start(settings)
        toolbar.add_top_bar(header)
        self.toast = Adw.ToastOverlay()
        self.set_content(self.toast)
        self.toast.set_child(toolbar)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_start=24,
                       margin_end=24, margin_top=16, margin_bottom=24)
        toolbar.set_content(body)
        hero = Gtk.Box(spacing=14)
        body.append(hero)
        icon = Gtk.Image.new_from_file(str(ROOT / "assets/workspace.svg"))
        icon.set_pixel_size(66)
        hero.append(icon)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                       valign=Gtk.Align.CENTER, hexpand=True)
        info.append(label("Ubuntu 26.04", "title-2"))
        info.append(label(f"Xfce  ·  {IP}", "dim-label"))
        hero.append(info)
        self.badge = label("Connexion…", "caption-heading", valign=Gtk.Align.CENTER)
        hero.append(self.badge)

        specs = Gtk.Box(homogeneous=True, margin_top=3, margin_bottom=3)
        for key, value in (("Processeur", f"{VCPUS} vCPU"), ("Mémoire", f"{RAM_GIB} Gio"),
                           ("Disque", f"{DISK_GIB} Gio")):
            item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            item.append(label(key, "dim-label", "caption", halign=Gtk.Align.CENTER))
            item.append(label(value, "heading", halign=Gtk.Align.CENTER))
            specs.append(item)
        body.append(specs)

        self.desktop = button("Ouvrir le bureau", lambda: self.invoke("desktop"), "suggested-action")
        self.desktop.set_size_request(-1, 46)
        self.desktop.set_sensitive(False)
        body.append(self.desktop)
        group = Adw.PreferencesGroup()
        self.terminal = self.row(group, "Terminal", "ssh ai", "utilities-terminal-symbolic",
                                 lambda: self.invoke("ssh"))
        self.admin = self.row(group, "Administration", "ssh ai-admin", "security-high-symbolic",
                              lambda: self.invoke("admin"))
        self.row(group, "Mot de passe du bureau", "Utilisateur dev", "view-reveal-symbolic",
                 self.reveal)
        body.append(group)
        self.power = button("Arrêter la machine", self.confirm_shutdown, "flat")
        self.power.add_css_class("error")
        self.power.set_sensitive(False)
        body.append(self.power)
        self.reload()
        self.poll = GLib.timeout_add_seconds(4, self.reload)
        self.connect("close-request", self.on_close)

    def on_close(self, *_):
        GLib.source_remove(self.poll)
        return False

    @staticmethod
    def row(group, title, subtitle, icon, action):
        row = Adw.ActionRow(title=title, subtitle=subtitle, activatable=True)
        row.add_prefix(Gtk.Image.new_from_icon_name(icon))
        row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row.connect("activated", lambda *_: action())
        group.add(row)
        return row

    def reveal(self):
        try:
            password = (STATE / "desktop-password").read_text().strip()
        except OSError as error:
            self.message(str(error))
            return
        dialog = Adw.AlertDialog(heading="Session dev", body="Mot de passe initial du bureau Xfce")
        secret = label(password, "monospace", "title-3", selectable=True, halign=Gtk.Align.CENTER)
        dialog.set_extra_child(secret)
        dialog.add_response("close", "Fermer")
        dialog.present(self)

    def confirm_shutdown(self):
        dialog = Adw.AlertDialog(heading="Arrêter la machine ?",
                                 body="Enregistre ton travail. Les sessions SSH seront fermées.")
        dialog.add_response("no", "Annuler")
        dialog.add_response("yes", "Arrêter")
        dialog.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("no")
        dialog.connect("response", lambda _, answer: self.invoke("stop") if answer == "yes" else None)
        dialog.present(self)

    def message(self, text):
        self.toast.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=6))

    def invoke(self, action):
        if action in ("ssh", "admin"):
            subprocess.Popen(["ptyxis", "--new-window", "--", ROOT / "ai", action])
            return
        if action in ("settings", "desktop"):
            # GUI viewers may stay alive until their own window is closed.
            if action == "desktop" and self.status != "running":
                self.command("start", "desktop")
            else:
                subprocess.Popen([ROOT / "ai", action])
            return
        self.command(action)

    def command(self, action, after=None):
        self.busy = True
        self.paint()
        def execute():
            result = subprocess.run([ROOT / "ai", action], capture_output=True, text=True)
            GLib.idle_add(self.complete, result, after)
        threading.Thread(target=execute, daemon=True).start()

    def complete(self, result, after):
        self.busy = False
        if result.returncode:
            self.message(result.stderr.strip() or "Commande impossible")
        elif after:
            subprocess.Popen([ROOT / "ai", after])
        else:
            self.message("Arrêt demandé à Ubuntu")
        self.reload()

    def reload(self):
        if not self.checking and not self.busy:
            self.checking = True
            def read_state():
                try:
                    current = state()
                except (OSError, subprocess.CalledProcessError):
                    current = "unknown"
                GLib.idle_add(self.update_status, current)
            threading.Thread(target=read_state, daemon=True).start()
        return True

    def update_status(self, current):
        self.checking = False
        self.status = current
        self.paint()

    def paint(self):
        available = not self.busy and self.status in ("running", "shut off", "paused")
        running = self.status == "running"
        if self.busy:
            title = "En cours…"
        else:
            title = {"running": "En marche", "shut off": "Éteinte", "paused": "En pause",
                     "in shutdown": "Arrêt…"}.get(self.status, "Indisponible")
        self.badge.set_text("●  " + title)
        self.badge.set_css_classes(["caption-heading", "success" if running else "dim-label"])
        self.desktop.set_label("Ouvrir le bureau" if running else "Démarrer et ouvrir le bureau")
        for widget in (self.desktop, self.admin, self.terminal):
            widget.set_sensitive(available)
        self.power.set_sensitive(running and available)


def activate(app):
    window = app.get_active_window() or Window(app)
    window.present()


def run():
    app = Adw.Application(application_id=APP_ID)
    app.connect("activate", activate)
    return app.run([])
