"""Native AI Workspace panel. The CLI owns every machine-changing operation."""
import subprocess

import config
import machines
import workspace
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
    return f"{value:.1f}".removesuffix(".0").replace(".", ",")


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
        self.settings = icon_button("emblem-system-symbolic", "Configuration du profil",
                                    lambda: self.sheet(Hardware))
        header.pack_start(self.settings)
        self.add_profile = icon_button("list-add-symbolic", "Nouveau profil", lambda: self.sheet(NewProfile))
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
                                     tooltip_text="Changer de profil")
        self.choose.set_create_popup_func(self.profile_menu)
        self.name = label(self.profile, "title-2", ellipsize=Pango.EllipsizeMode.END, max_width_chars=22)
        self.choose.set_child(self.name)
        self.choose.set_always_show_arrow(True)
        self.subtitle = label("", "dim-label", "caption", margin_start=10, wrap=True)
        info.append(self.choose)
        info.append(self.subtitle)
        hero.append(info)
        self.badge = label("Connexion…", "caption-heading", valign=Gtk.Align.CENTER)
        hero.append(self.badge)

        self.cpu = Metric("Processeur", "Activité moyenne des processeurs virtuels")
        self.memory = Metric("Mémoire", "Mémoire résidente du processus QEMU sur l’hôte")
        self.disk = Metric("Disque", "Allocation du disque QCOW2 sur l’hôte")
        metrics = Gtk.Box(homogeneous=True, spacing=18, margin_start=5, margin_end=5)
        for metric in (self.cpu, self.memory, self.disk):
            metrics.append(metric)
        body.append(metrics)

        actions = Gtk.Box(spacing=10)
        self.desktop = button("Ouvrir le bureau", self.open_desktop, "suggested-action",
                              height_request=46, hexpand=True)
        self.terminal = button("Terminal SSH", lambda: self.launch("ssh"), width_request=142)
        actions.append(self.desktop)
        actions.append(self.terminal)
        body.append(actions)

        manage = Adw.PreferencesGroup()
        self.agents = row(manage, "Agents et mises à jour", "applications-engineering-symbolic",
                          lambda: self.sheet(Agents))
        self.shares = row(manage, "Dossiers partagés", "folder-symbolic", lambda: self.sheet(Shares))
        self.snapshots = row(manage, "Instantanés", "camera-photo-symbolic", lambda: self.sheet(Snapshots))
        body.append(manage)
        access = Adw.PreferencesGroup()
        self.password = row(access, "Mot de passe du bureau", "view-reveal-symbolic", self.reveal, "Session dev")
        self.admin = row(access, "Administration", "security-high-symbolic", lambda: self.launch("admin"))
        body.append(access)

        self.power = button("Arrêter la machine", self.confirm_shutdown, "flat", "error")
        body.append(self.power)
        self.paint()
        self.reload()
        self.poll = GLib.timeout_add_seconds(4, self.reload)
        self.connect("close-request", self.on_close)

    @property
    def status(self):
        return self.live.get("state", "unknown")

    def on_close(self, *_):
        if self.busy:
            self.message("Attends la fin de l’opération avant de fermer la fenêtre.")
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
        box.append(button("Nouveau profil…", lambda: (popover.popdown(), self.sheet(NewProfile)), "flat"))
        menu.set_popover(popover)
        popover.connect("closed", lambda *_: menu.set_popover(None))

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
        dialog = Adw.AlertDialog(heading="Session dev", body="Mot de passe initial du bureau")
        dialog.set_extra_child(label(secret, "monospace", "title-3", selectable=True, halign=Gtk.Align.CENTER))
        dialog.add_response("close", "Fermer")
        dialog.present(self)

    def confirm_shutdown(self):
        confirm(self, "Arrêter la machine ?", "Enregistre ton travail. Les sessions SSH seront fermées.",
                "Arrêter", lambda: self.command(["stop"], "Arrêt demandé à Ubuntu"), destructive=True)

    def message(self, text):
        self.toast.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=5))

    def error(self, reason):
        dialog = Adw.AlertDialog(heading="Opération impossible", body_use_markup=False,
                                 body=reason.strip()[-1100:] or "Vérifie l’état de la machine.")
        dialog.add_response("close", "Fermer")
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
            self.command(["start"], "Machine démarrée", then=lambda: self.launch("desktop"))

    def bootstrap(self):
        spec = self.cfg["resources"]
        details = self.sharing_summary() + ". " if self.cfg["shared_folders"] else ""
        confirm(self, "Créer la machine ?",
                f"Le profil {self.profile} utilisera {spec['cpu']} vCPU, {spec['memory']} Gio de RAM "
                f"et un disque de {spec['disk']} Gio. {details}Ubuntu, GNOME et les outils seront téléchargés. "
                f"Les volumes iront dans {workspace.pool_path(self.profile)}. "
                "Le compte libvirt-qemu obtiendra si nécessaire le droit de traverser le dossier personnel "
                "et le chemin des volumes, sans droit de lister les dossiers. "
                "Les raccourcis du poste et les alias SSH seront ajoutés. Garde la fenêtre ouverte.",
                "Créer et installer", self.checked_command(["bootstrap", "--allow-home-traversal"], "Machine configurée"))

    def sharing_summary(self):
        folders = self.cfg["shared_folders"]
        writable = sum(not share["readonly"] for share in folders)
        return f"Dossiers partagés   {len(folders)} dont {writable} en écriture"

    def checked_command(self, args, success):
        """Bind confirmation to the YAML that was shown in the dialog."""
        draft = self.cfg

        def execute():
            try:
                if draft != config.load(self.profile):
                    return self.error("Le fichier a changé. Vérifie les réglages avant de continuer.")
            except (OSError, ValueError) as exc:
                return self.error(str(exc))
            self.command(args, success)

        return execute

    def apply(self):
        if self.status != "shut off":
            return self.message("Éteins la machine avant d’appliquer la configuration.")
        if any(key.startswith("network.") for key in self.changes):
            return self.error("Le réseau du profil ne correspond plus à la machine. Rétablis le réseau initial.")
        details = []
        for key, title in (("resources.cpu", "vCPU"), ("resources.memory", "RAM en Gio"),
                           ("resources.disk", "Disque en Gio"), ("security.clipboard", "Presse-papiers"),
                           ("security.file_transfer", "Transfert de fichiers")):
            if key in self.changes:
                old, new = self.changes[key]
                if key.startswith("security."):
                    details.append(f"{title} {'activé' if new else 'désactivé'}")
                else:
                    details.append(f"{title}   {pretty(old)} → {pretty(new)}")
        if self.live.get("accel3d") is False:
            details.append("Activation de l’accélération 3D")
        if "graphics.gpu" in self.changes:
            old, new = self.changes["graphics.gpu"]
            details.append(f"GPU   {old or '—'} → {new}")
        if "shared_folders" in self.changes:
            details.append(self.sharing_summary())
        if "resources.disk" in self.changes:
            details.append("\nL’agrandissement du disque est irréversible.")
        confirm(self, "Appliquer la configuration ?", "\n".join(details), "Appliquer",
                self.checked_command(["config", "apply"], "Configuration appliquée"))

    def notice_action(self, *_):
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
            "bootstrap": "Installation d’Ubuntu et des outils en cours. Garde la fenêtre ouverte.",
            "check": "Vérification de la 3D, du bureau et des outils…",
            "agents": "Mise à jour des agents…" if args[1:2] == ["update"]
                      else "Synchronisation des agents et du calendrier…",
            "config": "Application des réglages…",
            "snapshot": "Restauration de l’instantané…" if args[1:2] == ["restore"] else "Création de l’instantané…",
            "start": "Démarrage de la machine…",
            "stop": "Envoi de la demande d’arrêt…",
        }[args[0]]
        self.paint()

        def execute():
            result = subprocess.run(argv, capture_output=True, text=True, errors="replace")
            if result.returncode:
                raise RuntimeError(result.stderr or result.stdout or "Commande impossible")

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
        self.desktop.set_label({"running": "Ouvrir le bureau", "missing": "Créer la machine…",
                                "paused": "Reprendre la session"}.get(self.status, "Démarrer et ouvrir le bureau"))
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
        badge = {"running": "En marche", "shut off": "Éteinte", "paused": "En pause", "missing": "À créer",
                 "in shutdown": "Arrêt…"}.get(self.status, "Indisponible" if self.problem else "Connexion…")
        self.badge.set_text("●  " + ("En cours…" if self.busy else badge))
        self.badge.set_css_classes(["caption-heading", "success" if running and not self.busy else "dim-label"])

        notice, action = "", None
        if self.busy:
            notice = self.progress
        elif self.problem:
            notice, action = "Lecture du profil ou de la machine impossible", "Détails"
        elif incompatible:
            notice, action = "Éteins la machine pour activer la 3D requise.", "Arrêter"
        elif self.changes or self.live.get("accel3d") is False and not missing:
            if self.status == "shut off":
                notice, action = "Des réglages du profil restent à appliquer", "Appliquer"
            else:
                notice = "Éteins la machine pour appliquer les réglages du profil."
                action = "Arrêter" if running else None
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
            device += " · repli"
        self.subtitle.set_text(f"Ubuntu 26.04  ·  GNOME{graphics}\n{ip}" + ("\n" + device if device else ""))
        self.subtitle.set_tooltip_text(gpu.get("node"))
        aliases = {u: a for a, u in workspace.aliases(self.profile).items()}
        self.admin.set_subtitle("ssh " + aliases["ops"])
        self.terminal.set_tooltip_text("ssh " + aliases["dev"])
        desired = self.cfg["resources"]
        cpu = self.live.get("cpu_percent")
        text = f"{self.live.get('cpu') or desired['cpu']} vCPU"
        if cpu is not None:
            text += f"  ·  {round(cpu)} %"
        self.cpu.update(text, cpu / 100 if cpu is not None else None)
        for metric, key in ((self.memory, "memory"), (self.disk, "disk")):
            total = self.live.get(key) or desired[key]
            used = self.live.get(key + "_used")
            metric.update((f"{pretty(used)} / " if used is not None else "") + f"{pretty(total)} Gio",
                          used / total if used is not None else None)


def run(initial_profile=None):
    # Forward --profile to an existing instance, without changing the CLI default.
    app = Adw.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def command_line(application, command):
        profile = config.valid_name(command.get_arguments()[1])
        window = application.get_active_window() or Window(application, profile)
        if window.profile != profile:
            if window.busy or window.get_visible_dialog():
                window.present()
                window.message("Termine l’opération en cours avant de changer de profil.")
                return 1
            window.select(profile, persist=False)
        window.present()
        return 0

    app.connect("command-line", command_line)
    return app.run(["aibox", initial_profile or config.active_name()])
