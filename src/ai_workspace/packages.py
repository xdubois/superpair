"""Validate the shipped catalog before sending data to the guest. No workspace overrides."""
import re
from urllib.parse import urlsplit

import yaml

from . import ROOT, config
from .i18n import _

CATALOG = ROOT / "guest/packages.yml"
APT_HOSTS = {"docker": "download.docker.com", "mozilla": "packages.mozilla.org",
             "vscode": "packages.microsoft.com"}
DESKTOP_HOSTS = {"chatgpt": "persistent.oaistatic.com", "claude-desktop": "downloads.claude.ai",
                 "antigravity-app": "us-central1-apt.pkg.dev"}
NPM = r"(?:@[a-z0-9][a-z0-9.-]*/)?[a-z0-9][a-z0-9._-]*"
FINGERPRINT = r"[A-F0-9]{40}"


def require(ok, field):
    if not ok:
        raise ValueError(_("Invalid package catalog field: {field}").format(field=field))


def fields(value, keys, name):
    require(type(value) is dict and set(value) == set(keys), name)


def match(value, pattern, name):
    require(isinstance(value, str) and re.fullmatch(pattern, value), name)


def url(value, host, name):
    match(value, r"https://[a-z0-9.-]+(?:/[A-Za-z0-9._/-]*)?", name)
    parsed = urlsplit(value)
    require(parsed.netloc == host and not set(parsed.path.split("/")) & {".", ".."}, name)


def load():
    require(not CATALOG.is_symlink() and CATALOG.stat().st_size <= 65536, "packages.yml")
    try:
        catalog = yaml.load(CATALOG.read_text(encoding="utf-8"), Loader=config._Loader)
    except (RecursionError, yaml.YAMLError, TypeError) as exc:
        raise ValueError(_("Invalid YAML in guest/packages.yml.")) from exc
    return validate(catalog)


def validate(data):
    fields(data, ("ubuntu", "repositories", "desktop_repositories", "glab", "rust", "fnm",
                  "registries", "tools", "agents"),
           "packages.yml")
    seen = set()

    def packages(values, field):
        require(isinstance(values, list) and values, field)
        for package in values:
            match(package, r"[a-z0-9][a-z0-9+.-]*[a-z0-9+]", field)
            require(package not in seen and package not in
                    {"chromium-browser", "chromium", "snapd", "flatpak", "glab"}, field)
            seen.add(package)

    fields(data["ubuntu"], ("system", "development", "desktop"), "ubuntu")
    for group, values in data["ubuntu"].items():
        packages(values, "ubuntu." + group)
    fields(data["repositories"], APT_HOSTS, "repositories")
    fields(data["desktop_repositories"], config.DESKTOP_APPS, "desktop_repositories")
    hosts = APT_HOSTS | DESKTOP_HOSTS
    for name, repo in (data["repositories"] | data["desktop_repositories"]).items():
        fields(repo, ("key", "fingerprint", "url", "suite", "component", "packages"), name)
        for key in ("key", "url"):
            url(repo[key], hosts[name], name + "." + key)
        match(repo["fingerprint"], FINGERPRINT, name + ".fingerprint")
        for key in ("suite", "component"):
            match(repo[key], r"[a-z][a-z0-9.-]*", name + "." + key)
        packages(repo["packages"], name + ".packages")
        if name in config.DESKTOP_APPS:
            require(repo["packages"] == [name], name + ".packages")
        if name == "antigravity-app":
            # Artifact Registry shares its host and signing key across projects.
            base = "https://" + hosts[name]
            require(repo["url"] == base + "/projects/antigravity-auto-updater-dev", name + ".url")
            require(repo["key"] == base + "/doc/repo-signing-key.gpg", name + ".key")
            require(repo["suite"] == "antigravity-app-debian", name + ".suite")

    glab = data["glab"]
    fields(glab, ("project", "archive", "checksums"), "glab")
    require(glab["project"] == "https://gitlab.com/api/v4/projects/34675721", "glab.project")
    match(glab["archive"], r"glab_\{version\}_linux_amd64\.tar\.gz", "glab.archive")
    match(glab["checksums"], r"[a-zA-Z0-9_-]+\.txt", "glab.checksums")

    rust = data["rust"]
    fields(rust, ("dist_server", "channel", "profile"), "rust")
    require("rustup" in data["ubuntu"]["development"], "ubuntu.development")
    require(rust["dist_server"] == "https://static.rust-lang.org", "rust.dist_server")
    require(rust["channel"] == "stable" and rust["profile"] == "minimal", "rust")

    fnm = data["fnm"]
    fields(fnm, ("url", "version", "sha256"), "fnm")
    require(fnm["url"] == "https://github.com/Schniz/fnm/releases/download/v{version}/fnm-linux.zip",
            "fnm.url")
    match(fnm["version"], r"[0-9]+\.[0-9]+\.[0-9]+", "fnm.version")
    match(fnm["sha256"], r"[0-9a-f]{64}", "fnm.sha256")

    registries = data["registries"]
    fields(registries, ("npm", "pypi", "antigravity"), "registries")
    url(registries["npm"], "registry.npmjs.org", "npm")
    url(registries["pypi"], "pypi.org", "pypi")
    google = registries["antigravity"]
    fields(google, ("manifest", "downloads"), "antigravity")
    url(google["manifest"], "antigravity-cli-auto-updater-974169037036.us-central1.run.app",
        "antigravity.manifest")
    url(google["downloads"], "storage.googleapis.com", "antigravity.downloads")
    fields(data["tools"], ("pnpm", "playwright", "uv"), "tools")
    for name, tool in data["tools"].items():
        keys = ("package", "version", "browser") if name == "playwright" else ("package", "version")
        fields(tool, keys, name)
        match(tool["package"], NPM if name != "uv" else r"[a-z][a-z0-9_-]*", name + ".package")
        match(tool["version"], r"[0-9]+\.[0-9]+\.[0-9]+", name + ".version")
    require(data["tools"]["playwright"]["browser"] == "chromium", "playwright.browser")

    fields(data["agents"], config.CLI_AGENTS, "agents")
    for name, agent in data["agents"].items():
        fields(agent, ("source", "package"), name)
        source = agent["source"]
        require(source == {"gemini": "antigravity", "vibe": "pypi"}.get(name, "npm"),
                name + ".source")
        match(agent["package"], NPM if source == "npm" else r"[a-z][a-z0-9_-]*", name + ".package")
    return data
