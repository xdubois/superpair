"""Per-user YAML. Reading allows stale directories so profiles can always be repaired."""
from contextlib import contextmanager
import fcntl
import ipaddress
import os
from pathlib import Path
import re
import tempfile

import yaml


DEFAULT_NAME = "ai-workspace"
DEFAULT_TEMPLATE = "ubuntu-dev"
BASE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ai-workspace"
TEMPLATES = Path(__file__).resolve().parent / "templates"
GRAPHICS = {"acceleration": True, "gpu": "auto"}
AGENTS = ("codex", "claude", "vibe", "opencode")
SYSTEM = {"distribution": "ubuntu", "version": "26.04", "desktop": "gnome",
          "language": "fr_CH", "keyboard": "ch-fr"}
LIMITS = {"cpu": (1, 256), "memory": (4, 1024), "disk": (20, 16384)}
_MAX_BYTES = 65536


def valid_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,38}[a-z0-9]|[a-z]", name):
        raise ValueError("Nom invalide. Utiliser 1 à 40 lettres minuscules, chiffres ou tirets.")
    if name == "admin" or name.endswith("-admin"):
        raise ValueError("Nom réservé aux alias SSH administrateur.")
    return name


def path(name=DEFAULT_NAME):
    return BASE / "workspaces" / (valid_name(name) + ".yaml")


def profiles():
    return [DEFAULT_NAME] + sorted(valid_name(p.stem) for p in path().parent.glob("*.yaml")
                                 if p.stem != DEFAULT_NAME)


def templates():
    return sorted(p.stem for p in TEMPLATES.glob("*.yaml"))


def active_name():
    active = BASE / "active"
    return valid_name(active.read_text().strip()) if active.exists() else DEFAULT_NAME


def write_private(file, text):
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=file.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, file)
        finally:
            tmp.unlink(missing_ok=True)


def set_active(name):
    if valid_name(name) not in profiles():
        raise ValueError(f"Profil inexistant ({name}).")
    write_private(BASE / "active", name + "\n")


class _Loader(yaml.SafeLoader):
    # Aliases make validation and human review unnecessarily ambiguous.
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("Les références YAML ne sont pas autorisées.")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node)
            if not isinstance(key, str) or key in seen:
                raise ValueError(f"Clé YAML invalide ou en double à la ligne {key_node.start_mark.line + 1}.")
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _fields(obj, keys, name):
    if type(obj) is not dict or set(obj) != set(keys):
        raise ValueError(f"Champs attendus pour {name} — {', '.join(keys)}.")


def _flags(obj, keys, name):
    _fields(obj, keys, name)
    if not all(type(v) is bool for v in obj.values()):
        raise ValueError(f"Utiliser des booléens true ou false pour {name}.")


def _network(data):
    _fields(data, ("ip", "gateway", "mac"), "network")
    ip = ipaddress.IPv4Address(str(data["ip"]))
    first = ipaddress.IPv4Network(f"{ip}/24", strict=False)
    if (str(ip) != data["ip"] or not first.subnet_of(ipaddress.IPv4Network("192.168.0.0/16"))
            or ip in (first[0], first[1], first[-1])
            or data["gateway"] != str(first[1])):
        raise ValueError("Réseau invalide. Utiliser 192.168.N.2 à .254 et la passerelle 192.168.N.1.")
    if not isinstance(data["mac"], str) or not re.fullmatch(r"52:54:00(:[a-f0-9]{2}){3}", data["mac"]):
        raise ValueError("La MAC doit correspondre à 52:54:00:xx:xx:xx en minuscules.")


def share_source(source, *, check_sources=True):
    if type(source) is not str or not source.startswith(("/", "~/")) or not source.isprintable():
        raise ValueError("La source du partage doit être un chemin absolu ou commencer par ~/.")
    directory = Path(source).expanduser()
    home = Path.home()
    if (directory == home or directory.is_relative_to(home / "AI Workspace")
            or not directory.is_relative_to(home)
            or any(s.startswith(".") for s in directory.relative_to(home).parts)
            or (check_sources and (directory.resolve() != directory or not directory.is_dir()))):
        raise ValueError("Choisir un sous-dossier existant non masqué du dossier personnel sans lien symbolique.")
    if check_sources and directory.stat().st_uid != os.getuid():
        raise ValueError("Chaque partage doit appartenir à votre utilisateur.")
    return directory


def share_target(target):
    if type(target) is not str or not re.fullmatch(r"/mnt/[A-Za-z0-9][A-Za-z0-9_-]{0,31}", target):
        raise ValueError("Cible attendue sous /mnt/<nom>, 32 caractères simples au maximum.")
    return target


def _shares(folders, *, check_sources):
    if type(folders) is not list or len(folders) > 16:
        raise ValueError("Il est possible de monter jusqu’à 16 dossiers.")
    seen = {}
    for item in folders:
        _fields(item, ("source", "target", "readonly"), "shared_folders")
        source = share_source(item["source"], check_sources=check_sources)
        target = share_target(item["target"])
        if type(item["readonly"]) is not bool:
            raise ValueError("Le champ readonly doit être true ou false.")
        if target in seen or any(d.is_relative_to(source) or source.is_relative_to(d)
                                 for d in seen.values()):
            raise ValueError("Chaque partage doit avoir une cible unique et une source sans chevauchement.")
        seen[target] = source


def validate(cfg, *, check_sources=True):
    _fields(cfg, ("name", "system", "resources", "network", "security", "agents", "graphics",
                  "updates", "shared_folders"), "le profil")
    valid_name(cfg["name"])
    if cfg["system"] != SYSTEM:
        raise ValueError("Ce profil nécessite Ubuntu 26.04 GNOME en français suisse (fr_CH, ch-fr).")
    _fields(cfg["resources"], LIMITS, "resources")
    for key, (lo, hi) in LIMITS.items():
        number = cfg["resources"][key]
        if type(number) is not int or not lo <= number <= hi:
            raise ValueError(f"resources.{key} doit être un entier de {lo} à {hi}.")
    gpu = cfg["graphics"]
    _fields(gpu, ("gpu", "acceleration"), "graphics")
    if gpu["acceleration"] is not True:
        raise ValueError("La 3D est obligatoire. Utiliser graphics.acceleration: true.")
    if not isinstance(gpu["gpu"], str) or not re.fullmatch(
            r"auto|power-save|pci-[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]", gpu["gpu"]):
        raise ValueError("GPU inconnu. Utiliser auto, power-save ou un identifiant de aibox gpu list.")
    _network(cfg["network"])
    _flags(cfg["security"], ("clipboard", "file_transfer"), "security")
    _flags(cfg["agents"], AGENTS, "agents")
    _fields(cfg["updates"], ("enabled", "channel"), "updates")
    update = cfg["updates"]
    if type(update["enabled"]) is not bool or update["channel"] not in ("weekly", "daily"):
        raise ValueError("Prévoir updates.enabled (true/false) et updates.channel (daily ou weekly).")
    _shares(cfg["shared_folders"], check_sources=check_sources)
    return cfg


def parse(text, *, check_sources=True):
    if not isinstance(text, str) or len(text.encode("utf8")) > _MAX_BYTES:
        raise ValueError("Le profil doit être du texte YAML de 64 Kio au maximum.")
    try:
        cfg = yaml.load(text, Loader=_Loader)
    except (RecursionError, yaml.YAMLError, TypeError) as error:
        raise ValueError(f"YAML invalide ({error}).") from error
    if isinstance(cfg, dict):
        cfg.setdefault("graphics", GRAPHICS.copy())  # Profiles created before 1.0 RC2
    return validate(cfg, check_sources=check_sources)


def dumps(cfg):
    return yaml.safe_dump(validate(cfg, check_sources=False), sort_keys=False, allow_unicode=True)


def _read(file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size > _MAX_BYTES:
        raise ValueError(f"Le profil doit être un fichier YAML ordinaire de 64 Kio au maximum ({file}).")
    return parse(file.read_text(encoding="utf8"), check_sources=False)


def load(name=DEFAULT_NAME):
    file = path(name)
    if not file.exists():
        if name != DEFAULT_NAME:
            raise ValueError(f"Profil introuvable ({name}).")
        cfg = from_template(DEFAULT_TEMPLATE, name)
        # Keep the original deployment at 20 GiB until the owner requests a resize.
        if (Path.home() / ".local/share/ai-workspace/ssh.conf").is_file():
            cfg["resources"]["disk"] = 20
        return cfg
    cfg = _read(file)
    if cfg["name"] != name:
        raise ValueError(f"Le nom du profil doit être celui du fichier ({name}).")
    return cfg


def _networks(exclude):
    return [load(name)["network"] for name in profiles() if name != exclude]


def from_template(template=DEFAULT_TEMPLATE, name=DEFAULT_NAME):
    if template not in templates():
        raise ValueError(f"Modèle inconnu ({template}).")
    cfg = _read(TEMPLATES / (template + ".yaml"))
    cfg["name"] = valid_name(name)
    if name != DEFAULT_NAME:
        existing = _networks(name)
        for subnet in (*range(242, 255), *range(240, 127, -1)):
            mac = f"52:54:00:af:{subnet:02x}:02"
            gateway = f"192.168.{subnet}.1"
            if all(n["gateway"] != gateway and n["mac"] != mac for n in existing):
                cfg["network"] = {"ip": f"192.168.{subnet}.2", "gateway": gateway, "mac": mac}
                break
        else:
            raise ValueError("Plus de sous-réseaux disponibles pour les profils.")
    return validate(cfg)


@contextmanager
def _save_lock():
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / ".save-lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save(cfg):
    validate(cfg)
    text = dumps(cfg)
    with _save_lock():
        net = cfg["network"]
        if any(n["mac"] == net["mac"] or n["gateway"] == net["gateway"]
               for n in _networks(cfg["name"])):
            raise ValueError("Ce sous-réseau ou cette adresse MAC appartient à un autre profil.")
        file = path(cfg["name"])
        write_private(file, text)
    return file
