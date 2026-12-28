"""Settings edit the validated YAML. The main panel applies hardware changes explicitly."""
import datetime
import json
import subprocess
from copy import deepcopy

import config
import graphics
import machines
import workspace
from ui_common import Adw, GLib, Gtk, Sheet, background, button, confirm, icon_button, label, row
from gi.repository import GObject

AGENT_LABELS = {"codex": "Codex", "claude": "Claude Code", "vibe": "Mistral Vibe", "opencode": "OpenCode"}
RESOURCE_LABELS = {"cpu": "Processeurs virtuels", "memory": "Mémoire (Gio)", "disk": "Disque (Gio)"}
PERIODS = ("off", "daily", "weekly")


def combo(title, items, selected=0):
    return Adw.ComboRow(title=title, model=Gtk.StringList.new(items), selected=selected)


def resource_fields(group, resources, disk_min=0):
    fields = {}
    for key, (low, high) in config.LIMITS.items():
        if key == "disk":
            low = max(low, disk_min)
        widget = Adw.SpinRow.new_with_range(low, high, 1)
        widget.set_title(RESOURCE_LABELS[key])
        widget.set_numeric(True)
        widget.set_value(resources[key])
        group.add(widget)
        fields[key] = widget
    return fields


def values(fields):
    return {key: round(widget.get_value()) for key, widget in fields.items()}


class NewProfile(Sheet):
    def __init__(self, owner):
        super().__init__(owner, "Nouveau profil")
        group = self.group("Ubuntu 26.04 LTS", "Bureau GNOME, accélération 3D et réseau privé.")
        self.name = Adw.EntryRow(title="Nom du profil")
        group.add(self.name)
        self.models = config.templates()
        self.templates = combo("Modèle", self.models, self.models.index(config.DEFAULT_TEMPLATE))
        group.add(self.templates)
        self.resources = resource_fields(self.group("Ressources"), config.from_template()["resources"])
        self.details = label("", "dim-label", wrap=True)
        self.body.append(self.details)
        self.templates.connect("notify::selected", self.template_changed)
        self.template_changed()
        self.action("Enregistrer le profil", self.save, True)

    def template_changed(self, *_):
        cfg = config.from_template(self.models[self.templates.get_selected()])
        for key, field in self.resources.items():
            field.set_value(cfg["resources"][key])
        active = [AGENT_LABELS[a] for a, enabled in cfg["agents"].items() if enabled]
        self.details.set_text(" · ".join(active) if active else "Aucun agent préinstallé")

    def save(self):
        try:
            name = config.valid_name(self.name.get_text().strip())
            if name in config.profiles() or (workspace.state_dir(name) / "ssh.conf").exists():
                raise ValueError("Ce nom existe déjà. Choisis un autre nom.")
            cfg = config.from_template(self.models[self.templates.get_selected()], name)
            cfg["resources"] = values(self.resources)
            config.save(cfg)
        except (ValueError, OSError, RuntimeError) as error:
            return self.fail(error)
        self.close()
        self.owner.select(name)
        self.owner.message("Profil enregistré. Choisis « Créer la machine » pour lancer l’installation.")


class Editor(Sheet):
    def __init__(self, owner, title):
        super().__init__(owner, title)
        self.original = deepcopy(owner.cfg)

    def save(self, cfg, message="Profil enregistré"):
        try:
            if self.owner.status == "unknown":
                raise ValueError("État de la machine inconnu. Réessaie une fois la connexion rétablie.")
            if cfg["name"] != self.owner.profile:
                raise ValueError("Utilise un nouveau profil pour changer le nom de la machine.")
            if self.owner.status != "missing":
                if cfg["network"] != self.original["network"]:
                    raise ValueError("Le réseau d’une machine existante reste fixe.")
                if cfg["resources"]["disk"] < (self.owner.live.get("disk") or 0):
                    raise ValueError("Impossible de réduire un disque existant.")
            if config.load(self.owner.profile) != self.original:
                raise ValueError("Le fichier a changé. Rouvre les réglages avant de poursuivre.")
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
        super().__init__(owner, "Emplacements")
        files = workspace.locations(owner.profile, owner.live)
        local = files["disk"] == workspace.pool_path(owner.profile) + "/system.qcow2"
        description = "Les fichiers seront créés à ces emplacements." if owner.status == "missing" else (
            "Les volumes sont dans ton dossier personnel." if local else
            "Cette VM utilise le stockage système d’origine. Les nouvelles VM sont dans ton dossier personnel.")
        volumes = self.group("Machine virtuelle", description)
        personal = self.group("Profil et accès", "Le dossier des accès contient les clés privées et le mot de passe initial.")
        for key, title in (("disk", "Disque et instantanés internes"), ("seed", "Support cloud-init"),
                           ("libvirt", "Connexion libvirt"), ("config", "Profil YAML"),
                           ("active", "Sélection du profil actif"), ("state", "Accès privés"),
                           ("cache", "Images téléchargées et cache GPU")):
            if files[key]:
                item = Adw.ActionRow(title=title, subtitle=files[key], use_markup=False,
                                     subtitle_selectable=True, subtitle_lines=0)
                item.add_suffix(icon_button("edit-copy-symbolic", "Copier le chemin",
                                           lambda value=files[key]: self.get_clipboard().set(value)))
                (volumes if key in ("disk", "seed", "libvirt") else personal).add(item)
        self.action("Fermer", self.close)


class Hardware(Editor):
    def __init__(self, owner):
        super().__init__(owner, "Configuration")
        group = self.group("Ressources", "Les changements matériels s’appliquent une fois la machine éteinte.")
        current = self.current = owner.live
        self.resources = resource_fields(group, self.original["resources"], current.get("disk") or 0)
        if all(current.get(k) for k in self.resources) and any(
                current[k] != self.original["resources"][k] for k in self.resources):
            group.set_header_suffix(button("Lire la VM", self.import_resources, "flat"))
            group.set_description("« Lire la VM » reprend les valeurs de libvirt dans le formulaire.")
        mode = self.original["graphics"]["gpu"]
        cards = graphics.devices()
        labels = graphics.MODES.copy()
        for card in cards:
            labels[card["id"]] = card["label"] + " · " + card["id"][9:]
        if mode not in labels:
            labels[mode] = f"GPU absent · {mode}"
        self.gpu_ids = list(labels)
        self.gpu = combo("GPU", list(labels.values()), self.gpu_ids.index(mode))
        actual = current.get("gpu") or {}
        info = "3D obligatoire. Le mode automatique privilégie une carte dédiée compatible."
        if actual:
            info += (" En cours" if owner.status == "running" else " Configuré") + " · " + actual["label"] + "."
        failed = current.get("failed_gpus", [])
        if failed:
            info += " Échec 3D avec libvirt · " + ", ".join(failed) + "."
        video = self.group("Accélération graphique", info)
        video.add(self.gpu)
        security = self.group("Échanges avec le poste", "Activer ces options ouvre un accès via SPICE.")
        self.switches = {}
        for field, title in (("clipboard", "Presse-papiers partagé"), ("file_transfer", "Transfert de fichiers")):
            widget = Adw.SwitchRow(title=title, active=self.original["security"][field])
            security.add(widget)
            self.switches[field] = widget
        advanced = self.group()
        row(advanced, "Emplacements", "folder-open-symbolic",
            lambda: Locations(owner).present(self), workspace.locations(owner.profile, current)["disk"])
        row(advanced, "Éditer le YAML", "document-edit-symbolic", self.edit_yaml,
            str(config.path(owner.profile)))
        if owner.status != "missing":
            row(advanced, "Ouvrir virt-manager", "preferences-system-symbolic", lambda: owner.launch("settings"))
            maintenance = self.group("Maintenance", "Ces opérations démarrent la machine si elle est éteinte.")
            row(maintenance, "Vérifier la 3D et les outils", "system-search-symbolic",
                lambda: self.maintenance("check", "Bureau, 3D et outils vérifiés"))
            row(maintenance, "Relancer l’installation", "view-refresh-symbolic", self.retry)
        self.action("Enregistrer", lambda: self.save(self.read_form()), True)

    def maintenance(self, command, success):
        if self.read_form() != self.original:
            return self.fail("Enregistre tes changements avant de lancer la maintenance.")
        self.close()
        self.owner.command([command], success)

    def retry(self):
        confirm(self, "Relancer l’installation ?",
                "Ferme la session graphique de la machine. Ubuntu GNOME et les outils seront configurés "
                "à nouveau. Les raccourcis et les alias SSH seront installés sur le poste.",
                "Relancer", lambda: self.maintenance("bootstrap", "Machine configurée"))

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
            return self.fail("Enregistre tes changements avant d’ouvrir l’éditeur YAML.")
        self.close()
        self.owner.sheet(YamlEditor)


class YamlEditor(Editor):
    def __init__(self, owner):
        super().__init__(owner, "Éditer le YAML")
        self.body.append(label("Ne mets aucun secret ici. Les commentaires ne sont pas conservés.",
                               "caption", "dim-label", wrap=True))
        self.editor = Gtk.TextView(monospace=True, accepts_tab=False, top_margin=10, left_margin=10,
                                   bottom_margin=10, right_margin=10)
        self.editor.get_buffer().set_text(config.dumps(self.original))
        scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=245, child=self.editor,
                                    css_classes=["card"])
        self.body.append(scroll)
        self.action("Valider et enregistrer", self.submit, True)

    def submit(self):
        buf = self.editor.get_buffer()
        try:
            cfg = config.parse(buf.get_text(*buf.get_bounds(), False))
        except (ValueError, RuntimeError, OSError) as error:
            return self.fail(error)
        changed = any(cfg[k] != self.original[k] for k in ("agents", "updates"))
        self.save(cfg, "Synchronise les agents depuis « Agents et mises à jour »." if changed else "YAML enregistré")


class Shares(Editor):
    def __init__(self, owner):
        super().__init__(owner, "Dossiers partagés")
        self.shares = deepcopy(self.original["shared_folders"])
        self.items = self.group("VirtioFS",
            "Les agents voient le contenu des dossiers partagés. Un dossier en écriture peut être "
            "modifié ou supprimé depuis la machine. Applique les changements à l’arrêt.")
        self.rows = []
        self.populate()
        self.action("Ajouter…", lambda: self.edit(None))
        self.action("Enregistrer", self.submit, True)

    def populate(self):
        for widget in self.rows:
            self.items.remove(widget)
        self.rows.clear()
        if not self.shares:
            empty = Adw.ActionRow(title="Aucun dossier partagé", activatable=False)
            self.items.add(empty)
            self.rows.append(empty)
        for index, share in enumerate(self.shares):
            mode = "Lecture seule" if share["readonly"] else "Lecture et écriture"
            widget = Adw.ActionRow(title=f"{share['target']}  ·  {mode}", subtitle=share["source"],
                                   use_markup=False, subtitle_lines=2)
            widget.add_suffix(icon_button("document-edit-symbolic", "Modifier", lambda i=index: self.edit(i)))
            widget.add_suffix(icon_button("edit-delete-symbolic", "Retirer du profil", lambda i=index: self.remove(i)))
            self.items.add(widget)
            self.rows.append(widget)

    def remove(self, index):
        self.shares.pop(index)
        self.populate()

    def edit(self, index):
        item = self.shares[index] if index is not None else {"source": "", "target": "/mnt/shared", "readonly": True}
        dialog = Sheet(self, "Partage VirtioFS")
        group = dialog.group("Sur le poste", "Choisis un dossier personnel non masqué.")
        source = dialog.source = Adw.EntryRow(title="Dossier source", text=item["source"])

        def selected(chooser, result):
            try:
                folder = chooser.select_folder_finish(result)
            except GLib.Error:
                return
            if folder is not None and folder.get_path():
                source.set_text(folder.get_path())

        def browse():
            Gtk.FileDialog(title="Choisir un dossier").select_folder(self.owner, None, selected)

        source.add_suffix(icon_button("folder-open-symbolic", "Parcourir", browse))
        group.add(source)
        group = dialog.group("Dans la machine")
        target = Adw.EntryRow(title="Point de montage", text=item["target"])
        readonly = Adw.SwitchRow(title="Lecture seule", active=item["readonly"])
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

        dialog.action("Confirmer", accept, True)
        dialog.present(self)

    def submit(self):
        self.save({**self.original, "shared_folders": self.shares})


class Agents(Editor):
    def __init__(self, owner):
        super().__init__(owner, "Agents et mises à jour")
        self.agents = {}
        group = self.group("Agents gérés", "Désactiver un agent arrête ses mises à jour et conserve les données.")
        for key, title in AGENT_LABELS.items():
            widget = Adw.SwitchRow(title=title, active=self.original["agents"][key], use_markup=False)
            if owner.status != "missing":
                update = icon_button("view-refresh-symbolic", f"Mettre à jour {title}",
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

            background(read, self.versions, lambda _: self.fail("Versions indisponibles. Vérifie l’accès SSH."))

        group = self.group("Mises à jour automatiques",
                           "Le calendrier couvre Ubuntu et les agents sélectionnés pendant le fonctionnement de la VM.")
        updates = self.original["updates"]
        selected = PERIODS.index(updates["channel"]) if updates["enabled"] else 0
        self.period = combo("Fréquence", ["Désactivées", "Chaque jour", "Chaque semaine"], selected)
        group.add(self.period)
        if owner.status == "missing":
            self.action("Enregistrer", self.submit, True)
        else:
            if owner.status != "running":
                self.body.append(label("Ces opérations démarrent la machine.", "dim-label", "caption"))
            self.action("Mettre à jour", self.update)
            self.action("Synchroniser", self.submit, True)

    def versions(self, versions):
        for entry in versions:
            if entry["name"] in self.agents:
                self.agents[entry["name"]].set_subtitle(str(entry.get("version") or "Non installé"))

    def read_form(self):
        cfg = deepcopy(self.original)
        cfg["agents"] = {key: field.get_active() for key, field in self.agents.items()}
        period = PERIODS[self.period.get_selected()]
        cfg["updates"]["enabled"] = period != "off"
        if period != "off":
            cfg["updates"]["channel"] = period
        return cfg

    def update(self, agent=None):
        if self.read_form() != self.original:
            return self.fail("Synchronise les changements avant de lancer la mise à jour.")
        targets = [agent] if agent else []
        title = AGENT_LABELS[agent] if agent else "les agents"

        def execute():
            self.close()
            self.owner.command(["agents", "update", *targets], "Mise à jour terminée")
        confirm(self, f"Mettre à jour {title} ?", "Les versions des agents gérés peuvent changer.",
                "Mettre à jour", execute)

    def submit(self):
        if self.owner.status == "missing":
            self.save(self.read_form())
        elif self.save(self.read_form(), message=None):
            self.owner.command(["agents", "sync"], "Sélection et calendrier synchronisés")


class Snapshots(Sheet):
    def __init__(self, owner):
        super().__init__(owner, "Instantanés")
        self.name = Adw.EntryRow(title="Nom de l’instantané",
                                 text=datetime.datetime.now().strftime("base-%Y%m%d-%H%M%S"))
        self.group("Nouvel instantané", "Création et restauration uniquement lorsque la VM est éteinte.").add(self.name)
        self.create = self.action("Créer l’instantané", self.new, True)
        self.create.set_sensitive(owner.status == "shut off")
        self.items = self.group("Instantanés disponibles")
        profile = owner.profile
        background(lambda: machines.snapshot_list(profile), self.populate, self.fail)

    def populate(self, snapshots):
        if not snapshots:
            self.items.add(Adw.ActionRow(title="Aucun instantané enregistré"))
        for name in snapshots:
            widget = Adw.ActionRow(title=name, use_markup=False)
            note = machines.snapshot_note(self.owner.profile, name)
            if note:
                widget.set_subtitle(note)
            restore = button("Restaurer…", lambda n=name: self.restore(n), valign=Gtk.Align.CENTER)
            restore.set_sensitive(self.owner.status == "shut off")
            widget.add_suffix(restore)
            self.items.add(widget)

    def new(self):
        name = self.name.get_text().strip()
        if not name or name.startswith("-"):
            return self.fail("Indique un nom pour l’instantané.")
        self.close()
        self.owner.command(["snapshot", "create", name], "Instantané créé")

    def restore(self, name):
        def execute():
            self.close()
            self.owner.command(["snapshot", "restore", name, "--yes"], "Instantané restauré")
        note = machines.snapshot_note(self.owner.profile, name)
        confirm(self, "Restaurer cet instantané ?",
                f"La machine {self.owner.profile} reviendra à l’état « {name} ». Les changements ultérieurs "
                "seront perdus. Les dossiers partagés ne sont pas restaurés."
                + ("\n\n" + note if note else ""),
                "Restaurer", execute, destructive=True)
