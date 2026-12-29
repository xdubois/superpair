"""Verified guest downloads. Data comes only from the validated, root-owned catalog."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
import zipfile

LIB = Path("/usr/local/lib/aibox")


def fetch(url, destination, *, limit=5_000_000, redirect=None):
    """Reject redirects unless a caller explicitly specifies the allowed target."""
    result = subprocess.check_output(
        ["curl", "-qfsS", "--proto", "=https", "--retry", "2", "--max-time", "120",
         "--connect-timeout", "10", "--max-filesize", str(limit), "--output", str(destination),
         "--write-out", "%{http_code} %{redirect_url}", url], text=True)
    status, _, target = result.partition(" ")
    if status in ("301", "302", "307", "308") and redirect and re.fullmatch(redirect, target):
        return fetch(target, destination, limit=limit)
    if status != "200" or target:
        raise ValueError(f"Unexpected HTTP response {status} from {url}")


def metadata(url, **options):
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "metadata"
        fetch(url, file, **options)
        return file.read_bytes()


def fnm_binary(cfg):
    """Verify the entire release before reading the single executable."""
    url = cfg["url"].format(version=cfg["version"])
    redirect = r"https://release-assets\.githubusercontent\.com/github-production-release-asset/166045424/[0-9a-f-]+\?\S+"
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "fnm.zip"
        fetch(url, archive, limit=16 * 1024**2, redirect=redirect)
        with archive.open("rb") as data:
            if hashlib.file_digest(data, "sha256").hexdigest() != cfg["sha256"]:
                raise ValueError("fnm: SHA-256 mismatch")
        with zipfile.ZipFile(archive) as release:
            members = [entry for entry in release.infolist() if entry.filename == "fnm"]
            if len(members) != 1 or not 0 < members[0].file_size <= 64 * 1024**2:
                raise ValueError("fnm: unexpected archive layout")
            return release.read(members[0])


def install_fnm(cfg, destination):
    def version(binary):
        return subprocess.check_output([binary, "--version"], text=True, timeout=10).strip()

    expected = "fnm " + cfg["version"]
    if destination.is_symlink():
        raise ValueError(f"Refusing to replace a symbolic link: {destination}")
    if destination.is_file() and version(destination) == expected:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        binary = Path(tmp) / "fnm"
        binary.write_bytes(fnm_binary(cfg))
        binary.chmod(0o755)
        if version(binary) != expected:
            raise ValueError("fnm: installed version differs from the catalog")
        binary.replace(destination)


def install_rust(cfg, *, update_only=False):
    # Ubuntu owns rustup itself. Keep user-selected defaults and other toolchains.
    rustup = "/usr/bin/rustup"
    if update_only:
        if not Path(rustup).is_file():
            return
        installed = subprocess.check_output([rustup, "toolchain", "list"], text=True)
        if not any(line.startswith(cfg["channel"] + "-") for line in installed.splitlines()):
            return
    subprocess.run([rustup, "toolchain", "install", cfg["channel"], "--profile", cfg["profile"],
                    "--no-self-update"], env={**os.environ, "RUSTUP_DIST_SERVER": cfg["dist_server"]},
                   check=True)


def glab_release(cfg):
    """Resolve the stable tag, then bind both downloads to that exact release."""
    project = cfg["project"]
    api = project + "/releases/"
    release = json.loads(metadata(api + "permalink/latest", redirect=re.escape(api) + r"v\d+\.\d+\.\d+"))
    tag = release["tag_name"]
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag) or release.get("upcoming_release") is not False:
        raise ValueError("glab: expected a published stable release")
    version = tag[1:]
    archive = cfg["archive"].format(version=version)
    names = [link["name"] for link in release["assets"]["links"]]
    if any(names.count(name) != 1 for name in (cfg["checksums"], archive)):
        raise ValueError(f"glab {tag}: release assets changed")
    base = f"{project}/packages/generic/glab/{version}/"
    sums = metadata(base + cfg["checksums"]).decode()
    matches = re.findall(r"^([a-fA-F0-9]{64}) +\*?" + re.escape(archive) + "$", sums, re.M)
    if len(matches) != 1:
        raise ValueError(f"glab {tag}: missing or ambiguous SHA-256 for {archive}")
    return version, base + archive, matches[0].lower()


def glab_version(binary):
    text = subprocess.check_output([str(binary), "--version"], text=True, timeout=20,
                                   env={**os.environ, "GLAB_CHECK_UPDATE": "false"})
    version = re.match(r"glab (?:version )?v?([0-9]+\.[0-9]+\.[0-9]+)(?:\s|$)", text)
    if not version:
        raise ValueError("glab: unrecognized version")
    return version[1]


def install_glab(cfg, destination, *, update_only=False):
    if update_only and not destination.is_file():
        return
    if destination.is_symlink():
        raise ValueError(f"Refusing to replace a symbolic link: {destination}")
    version, url, checksum = glab_release(cfg)
    if destination.is_file():
        current = glab_version(destination)
        if current == version:
            print(f"glab {current}")
            return
        if tuple(map(int, current.split("."))) > tuple(map(int, version.split("."))):
            raise ValueError(f"glab: refusing downgrade from {current} to {version}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        archive = Path(tmp) / "release.tar.gz"
        fetch(url, archive, limit=128 * 1024**2)
        with archive.open("rb") as data:
            if hashlib.file_digest(data, "sha256").hexdigest() != checksum:
                raise ValueError(f"glab {version}: SHA-256 mismatch")
        binary = Path(tmp) / "glab"
        with tarfile.open(archive, "r:gz") as tar:
            members = [entry for entry in tar if entry.name == "bin/glab"]
            if len(members) != 1 or not members[0].isfile() or members[0].size > 256 * 1024**2:
                raise ValueError("glab: unexpected archive layout")
            with tar.extractfile(members[0]) as source, binary.open("xb") as output:
                shutil.copyfileobj(source, output)
        binary.chmod(0o755)
        if glab_version(binary) != version:
            raise ValueError("glab: installed version differs from GitLab release")
        binary.replace(destination)
        print(f"glab {version}")


def verified_key(repo):
    key = metadata(repo["key"])
    with tempfile.TemporaryDirectory() as tmp:
        listing = subprocess.check_output(
            ["gpg", "--no-options", "--homedir", tmp, "--batch", "--with-colons", "--show-keys"],
            input=key, stderr=subprocess.DEVNULL).decode()
    primary = False
    fingerprints = []
    for line in listing.splitlines():
        parts = line.split(":")
        if parts[0] == "pub":
            primary = True
        elif parts[0] == "fpr" and primary:
            fingerprints.append(parts[9])
            primary = False
    if fingerprints != [repo["fingerprint"]] or primary:
        raise ValueError(f'Unexpected signing key at {repo["key"]}. Review guest/packages.yml.')
    return key


def preferences(repo, priority=990):
    host = urlsplit(repo["url"]).hostname
    # Do not block unrelated projects on Google's shared Artifact Registry host.
    pin = f'release a={repo["suite"]}' if repo["packages"] == ["antigravity-app"] else f"origin {host}"
    return (f'Package: {" ".join(repo["packages"])}\nPin: {pin}\nPin-Priority: {priority}\n\n'
            f"Package: *\nPin: {pin}\nPin-Priority: -1\n")


def install_repositories(repos, apt_dir=Path("/etc/apt")):
    # Check the complete set before replacing the first key on disk.
    keys = {name: verified_key(repo) for name, repo in repos.items()}
    pins = []
    for name, repo in repos.items():
        keyring = apt_dir / f"keyrings/{name}.asc"
        keyring.write_bytes(keys[name])
        keyring.chmod(0o644)
        source = f'deb [arch=amd64 signed-by={keyring}] {repo["url"]} {repo["suite"]} {repo["component"]}\n'
        (apt_dir / f"sources.list.d/{name}.list").write_text(source)
        # Keep Ubuntu's transitional Firefox package ineligible even if Mozilla
        # drops a package between setup and a scheduled system upgrade.
        if name == "mozilla":
            pins.append('Package: firefox\nPin: release o=Ubuntu\nPin-Priority: -1\n')
        pins.append(preferences(repo, 1001 if name == "mozilla" else 990))
    (apt_dir / "preferences.d/ai-workspace").write_text("\n".join(pins))


def desktop_source(repo, apt_dir):
    # Use the filenames the packages check in postinst, so they leave our
    # Signed-By entries alone instead of registering a conflicting second key.
    package, = repo["packages"]
    suffix = ".sources" if package == "chatgpt" else ".list"
    source = apt_dir / "sources.list.d" / (package + suffix)
    # Google serves an ASCII-armored key at a .gpg URL. APT needs the .asc suffix.
    extension = ".asc" if package == "antigravity-app" else Path(repo["key"]).suffix
    keyring = apt_dir / "keyrings" / ("ai-workspace-" + package + extension)
    pin = apt_dir / "preferences.d" / ("ai-workspace-" + package)
    if suffix == ".sources":
        entry = (f'Types: deb\nURIs: {repo["url"]}\nSuites: {repo["suite"]}\n'
                 f'Components: {repo["component"]}\nArchitectures: amd64\nSigned-By: {keyring}\n')
    else:
        entry = f'deb [arch=amd64 signed-by={keyring}] {repo["url"]} {repo["suite"]} {repo["component"]}\n'
    return source, "# Managed by SuperPair\n" + entry, keyring, pin


def desktop_files_present(package, usr=Path("/usr")):
    launcher = "com.anthropic.Claude.desktop" if package == "claude-desktop" else package + ".desktop"
    entry = usr / "share/applications" / launcher
    return os.access(usr / "bin" / package, os.X_OK) and entry.is_file() and entry.stat().st_size > 0


def desktop_apps(repos, selected, *, update=False, apt_dir=Path("/etc/apt")):
    """Sync the optional APT sources. A one-off update owns only its targets."""
    if not set(selected).issubset(repos):
        raise ValueError("Unknown desktop app")
    pending = {}
    disabled = []
    repairs = []
    for package, repo in repos.items():
        if update and package not in selected:
            continue
        source, entry, keyring, pin = desktop_source(repo, apt_dir)
        managed = source.is_file() and source.read_text() == entry
        if package not in selected:
            if managed:
                disabled.append((source, keyring, pin))
            continue
        if source.exists() and not managed:
            raise ValueError(f"{package}: refusing to overwrite {source}")
        # A normal sync installs missing tools without upgrading an existing
        # selection or making network access mandatory for a schedule change.
        status = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status}", package],
                                capture_output=True, text=True)
        if status.returncode == 0 and status.stdout == "installed":
            if not desktop_files_present(package):
                repairs.append(package)
            elif not update and managed and keyring.is_file() and pin.is_file():
                continue
        pending[package] = (source, entry, keyring, pin, verified_key(repo))

    for files in disabled:
        for path in files:
            path.unlink(missing_ok=True)
    if not pending:
        return
    for package, (source, entry, keyring, pin, key) in pending.items():
        keyring.write_bytes(key)
        keyring.chmod(0o644)
        pin.write_text(preferences(repos[package]))
        source.write_text(entry)
    subprocess.run(["apt-get", "-o", "Acquire::Retries=3", "-o", "APT::Update::Error-Mode=any",
                    "update"], check=True)
    # Only force a re-download for damaged installations.
    for reinstall in (False, True):
        targets = {key: repos[key] for key in pending if (key in repairs) == reinstall}
        if targets:
            install_apt({"repositories": targets}, "apps", reinstall=reinstall)


def install_apt(data, group, *, reinstall=False):
    apt_get = ["apt-get", "-o", "Acquire::Retries=3", "-o", "DPkg::Lock::Timeout=180"]
    if group == "apps":
        apt_get += ["-o", "APT::Keep-Downloaded-Packages=false"]
        if reinstall:
            apt_get.append("--reinstall")
        # python3-apt is present in Ubuntu cloud images and explicitly installed in system.
        import apt
        cache = apt.Cache()
        names = []
        for repo in data["repositories"].values():
            host = urlsplit(repo["url"]).hostname
            for name in repo["packages"]:
                candidate = cache[name].candidate
                origins = [origin for origin in candidate.origins if origin.site] if candidate else []
                if not origins or not all(o.trusted and o.site == host for o in origins):
                    raise ValueError(f"{name}: expected a signed APT candidate from {host}")
                if name == "antigravity-app":
                    if not all(o.archive == repo["suite"] for o in origins):
                        raise ValueError(f"{name}: unexpected Artifact Registry suite")
                    # The package ships antigravity-app.list as a conffile.
                    # Keep our signed-by entry on first install and upgrades.
                    apt_get += ["-o", "Dpkg::Options::=--force-confold"]
                names.append(name)
    else:
        names = data["ubuntu"][group]
        if group == "system":
            names = names + data["ubuntu"]["development"]
            apt_get += ["-o", "Dir::Etc::sourcelist=/etc/apt/sources.list.d/ubuntu.sources",
                        "-o", "Dir::Etc::sourceparts=-", "-o", "APT::Get::List-Cleanup=false"]
            subprocess.run([*apt_get, "-o", "APT::Update::Error-Mode=any", "update"], check=True)
    subprocess.run([*apt_get, "-y", "--no-remove", "--no-install-recommends", "install", *names],
                   check=True)


def main(action, *apps):
    if not Path("/etc/aibox-guest").is_file() or not Path("/dev/vda").is_block_device():
        raise SystemExit(64)
    catalog = LIB / "packages.json"
    if catalog.is_symlink() or catalog.stat().st_uid or catalog.stat().st_mode & 0o022:
        raise ValueError("Unsafe packages.json permissions")
    data = json.loads(catalog.read_text())
    is_worker = pwd.getpwuid(os.geteuid()).pw_name == "superpair"
    if is_worker and action == "fnm":
        install_fnm(data["fnm"], Path.home() / ".local/bin/fnm")
    elif is_worker and action in ("rust", "update-rust"):
        install_rust(data["rust"], update_only=action == "update-rust")
    elif is_worker and action in ("glab", "update-glab"):
        install_glab(data["glab"], Path.home() / ".local/bin/glab", update_only=action == "update-glab")
    elif os.geteuid() == 0 and action == "repositories":
        install_repositories(data["repositories"])
    elif os.geteuid() == 0 and action in ("install-desktop-apps", "update-desktop-apps"):
        desktop_apps(data["desktop_repositories"], apps, update=action == "update-desktop-apps")
    elif os.geteuid() == 0 and action in ("system", "desktop", "apps"):
        install_apt(data, action)
    else:
        raise SystemExit(64)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, LookupError, TypeError, OSError, subprocess.SubprocessError,
            tarfile.TarError, zipfile.BadZipFile) as error:
        raise SystemExit(f"{sys.argv[1]}: {error}") from error
