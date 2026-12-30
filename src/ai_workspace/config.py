"""Per-user YAML. Reading allows stale directories so settings can always be repaired."""
from contextlib import contextmanager
import fcntl
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import tempfile

import yaml

from . import ROOT
from .i18n import _


DEFAULT_NAME = "ai-workspace"
# Keep the original default domain, SSH aliases and network identity stable.
# Offer a short, editable name to first-time users of the guided setup.
FIRST_MACHINE = "studio"
DEFAULT_TEMPLATE = "ubuntu-dev"
BASE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ai-workspace"
TEMPLATES = ROOT / "templates"
CLI_AGENTS = ("codex", "claude", "vibe", "opencode", "gemini")
DESKTOP_APPS = ("chatgpt", "claude-desktop", "antigravity-app")
AGENTS = CLI_AGENTS + DESKTOP_APPS
AGENT_LABELS = {"codex": "Codex CLI", "claude": "Claude Code", "vibe": "Mistral Vibe",
                "opencode": "OpenCode", "gemini": "Antigravity CLI",
                "chatgpt": "ChatGPT Desktop (Codex)", "claude-desktop": "Claude Desktop",
                "antigravity-app": "Antigravity App"}
SYSTEM = {"distribution": "ubuntu", "version": "26.04", "desktop": "gnome",
          "language": "fr_CH", "keyboard": "ch-fr"}
LIMITS = {"cpu": (1, 256), "memory": (4, 1024), "disk": (20, 16384)}
_MAX_BYTES = 65536


def valid_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,38}[a-z0-9]|[a-z]", name):
        raise ValueError(_("Use 1–40 characters (a–z, 0–9 and hyphens). Start with a letter and end with a "
                           "letter or digit."))
    if name == "admin" or name.endswith("-admin"):
        raise ValueError(_("This name is reserved for administrator SSH aliases."))
    return name


def path(name=DEFAULT_NAME):
    return BASE / "workspaces" / (valid_name(name) + ".yaml")


def configured_names():
    names = (valid_name(p.stem) for p in path().parent.glob("*.yaml") if p.is_file())
    return sorted(names, key=lambda name: (name != DEFAULT_NAME, name))


def templates():
    return sorted(p.stem for p in TEMPLATES.glob("*.yaml"))


def active_name():
    active = BASE / "active"
    return valid_name(active.read_text().strip()) if active.exists() else DEFAULT_NAME


def write_private(file, text, *, new=False):
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=file.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
            if new:
                # Publish the complete file only if the name is still unused.
                os.link(tmp, file)
            else:
                os.replace(tmp, file)
        finally:
            tmp.unlink(missing_ok=True)


def set_active(name):
    if not path(name).is_file():
        raise ValueError(_("Machine not found ({name}).").format(name=name))
    write_private(BASE / "active", name + "\n")


class _Loader(yaml.SafeLoader):
    # Aliases make validation and human review unnecessarily ambiguous.
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError(_("YAML aliases are not allowed."))
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _value_node in node.value:
            key = self.construct_object(key_node)
            if not isinstance(key, str) or key in seen:
                line = key_node.start_mark.line + 1
                raise ValueError(_("Invalid or duplicate YAML key on line {line}.").format(line=line))
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _fields(obj, keys, name):
    if type(obj) is not dict or set(obj) != set(keys):
        raise ValueError(_("Expected fields for {name} — {fields}.").format(name=name, fields=', '.join(keys)))


def _flags(obj, keys, name):
    _fields(obj, keys, name)
    if not all(type(v) is bool for v in obj.values()):
        raise ValueError(_("Use true or false for {name}.").format(name=name))


def _network(data):
    _fields(data, ("ip", "gateway", "mac"), "network")
    ip = ipaddress.IPv4Address(str(data["ip"]))
    first = ipaddress.IPv4Network(f"{ip}/24", strict=False)
    if (str(ip) != data["ip"] or not first.subnet_of(ipaddress.IPv4Network("192.168.0.0/16"))
            or ip in (first[0], first[1], first[-1])
            or data["gateway"] != str(first[1])):
        raise ValueError(_("Invalid network. Use 192.168.N.2 through .254 and gateway 192.168.N.1."))
    if not isinstance(data["mac"], str) or not re.fullmatch(r"52:54:00(:[a-f0-9]{2}){3}", data["mac"]):
        raise ValueError(_("The MAC address must match 52:54:00:xx:xx:xx in lowercase."))


def share_source(source, *, check_sources=True):
    if type(source) is not str or not source.startswith(("/", "~/")) or not source.isprintable():
        raise ValueError(_("The shared folder path must be absolute or start with ~/."))
    directory = Path(source).expanduser()
    home = Path.home()
    if (directory == home or not directory.is_relative_to(home)
            or ".." in directory.parts
            or (check_sources and (directory.resolve() != directory or not directory.is_dir()))):
        raise ValueError(
            _("Choose an existing folder inside your home directory without symbolic links."))
    if check_sources and directory.stat().st_uid != os.getuid():
        raise ValueError(_("You must own each shared folder."))
    return directory


GUEST_HOME = "/home/superpair"


def share_target(target):
    """Resolve ~ for the guest, never against the host user's home."""
    if isinstance(target, str) and target.startswith("~/"):
        target = GUEST_HOME + target[1:]
    if (not isinstance(target, str) or not target.startswith((GUEST_HOME + "/", "/mnt/"))
            or not target.isprintable() or len(target.encode()) >= 4096
            or any(part in ("", ".", "..") or len(part.encode()) > 255
                   for part in target.split("/")[1:])):
        raise ValueError(_("Choose a folder under ~/ or /mnt/ without . or .. path components."))
    return target


def share_tag(share):
    target = share_target(share["target"])
    if not share.get("allow_nonempty") and re.fullmatch(r"/mnt/[A-Za-z0-9][A-Za-z0-9_-]{0,31}", target):
        return target[5:]
    # VirtioFS tags identify devices independently of the guest path. Include
    # policy changes so an old boot configuration cannot reuse the wrong tag.
    key = f"{target}\0{share['readonly']}\0{share.get('allow_nonempty', False)}"
    return "sp-" + hashlib.sha256(key.encode()).hexdigest()[:24]


def _shares(folders, *, check_sources):
    if type(folders) is not list or len(folders) > 16:
        raise ValueError(_("You can mount up to 16 folders."))
    seen = {}
    tags = set()
    for item in folders:
        keys = ("source", "target", "readonly")
        if isinstance(item, dict) and "allow_nonempty" in item:
            keys += ("allow_nonempty",)
        _fields(item, keys, "shared_folders")
        source = share_source(item["source"], check_sources=check_sources)
        target = Path(share_target(item["target"]))
        if type(item["readonly"]) is not bool or type(item.get("allow_nonempty", False)) is not bool:
            raise ValueError(_("The readonly and allow_nonempty fields must be true or false."))
        tag = share_tag(item)
        if (tag in tags or any(d.is_relative_to(source) or source.is_relative_to(d) for d in seen.values())
                or any(t.is_relative_to(target) or target.is_relative_to(t) for t in seen)):
            raise ValueError(_("Shared folders must have non-overlapping sources and destinations."))
        tags.add(tag)
        seen[target] = source


def validate(cfg, *, check_sources=True):
    _fields(cfg, ("name", "system", "resources", "network", "security", "agents", "graphics",
                  "updates", "shared_folders"), _("the configuration"))
    valid_name(cfg["name"])
    if cfg["system"] != SYSTEM:
        raise ValueError(_("This machine requires Ubuntu 26.04 GNOME in Swiss French (fr_CH, ch-fr)."))
    _fields(cfg["resources"], LIMITS, "resources")
    for key, (lo, hi) in LIMITS.items():
        number = cfg["resources"][key]
        if type(number) is not int or not lo <= number <= hi:
            raise ValueError(
                _("resources.{key} must be an integer from {lo} to {hi}.").format(key=key, lo=lo, hi=hi))
    gpu = cfg["graphics"]
    _fields(gpu, ("gpu", "acceleration"), "graphics")
    if type(gpu["acceleration"]) is not bool:
        raise ValueError(_("graphics.acceleration must be true or false."))
    if not gpu["acceleration"] and gpu["gpu"] != "auto":
        raise ValueError(_("Use graphics.gpu: auto when 3D acceleration is off."))
    if not isinstance(gpu["gpu"], str) or not re.fullmatch(
            r"auto|power-save|pci-[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]", gpu["gpu"]):
        raise ValueError(_("Unknown GPU. Use auto, power-save or an ID from spair gpu list."))
    _network(cfg["network"])
    # Omitted privileges never grant administrator access.
    if isinstance(cfg["security"], dict):
        cfg["security"].setdefault("dev_sudo", False)
    _flags(cfg["security"], ("clipboard", "file_transfer", "dev_sudo"), "security")
    # A missing opt-in for a new provider must never install it on an existing VM.
    if isinstance(cfg["agents"], dict):
        for key in ("gemini", *DESKTOP_APPS):
            cfg["agents"].setdefault(key, False)
    _flags(cfg["agents"], AGENTS, "agents")
    _fields(cfg["updates"], ("enabled", "channel"), "updates")
    update = cfg["updates"]
    if type(update["enabled"]) is not bool or update["channel"] not in ("weekly", "daily"):
        raise ValueError(_("Set updates.enabled to true or false and updates.channel to daily or weekly."))
    _shares(cfg["shared_folders"], check_sources=check_sources)
    return cfg


def parse(text, *, check_sources=True):
    if not isinstance(text, str) or len(text.encode("utf8")) > _MAX_BYTES:
        raise ValueError(_("The configuration must contain at most 64 KiB of YAML text."))
    try:
        cfg = yaml.load(text, Loader=_Loader)
    except (RecursionError, yaml.YAMLError, TypeError) as error:
        raise ValueError(_("Invalid YAML ({error}).").format(error=error)) from error
    return validate(cfg, check_sources=check_sources)


def dumps(cfg):
    return yaml.safe_dump(validate(cfg, check_sources=False), sort_keys=False, allow_unicode=True)


def _read(file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size > _MAX_BYTES:
        raise ValueError(
            _("The configuration must be a regular YAML file of at most 64 KiB ({file}).").format(file=file))
    return parse(file.read_text(encoding="utf8"), check_sources=False)


def load(name=DEFAULT_NAME):
    file = path(name)
    if not file.exists():
        if name != DEFAULT_NAME:
            raise ValueError(_("Machine not found ({name}).").format(name=name))
        return from_template(DEFAULT_TEMPLATE, name)
    cfg = _read(file)
    if cfg["name"] != name:
        raise ValueError(_("The machine name must match the file name ({name}).").format(name=name))
    return cfg


def _networks(exclude):
    # The unsaved default template does not own the network of a renamed draft.
    return [load(name)["network"] for name in configured_names() if name != exclude]


def from_template(template=DEFAULT_TEMPLATE, name=DEFAULT_NAME):
    if template not in templates():
        raise ValueError(_("Unknown template ({template}).").format(template=template))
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
            raise ValueError(_("No more subnets are available for new machines."))
    return validate(cfg)


@contextmanager
def save_lock():
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / ".save-lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save(cfg, *, new=False):
    validate(cfg)
    text = dumps(cfg)
    with save_lock():
        file = path(cfg["name"])
        if new and (file.exists() or file.is_symlink()):
            raise ValueError(_("This name is already in use. Choose another one."))
        net = cfg["network"]
        if any(n["mac"] == net["mac"] or n["gateway"] == net["gateway"]
               for n in _networks(cfg["name"])):
            raise ValueError(_("Another machine already uses this subnet or MAC address."))
        write_private(file, text, new=new)
    return file
