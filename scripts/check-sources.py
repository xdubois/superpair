#!/usr/bin/python3 -B
"""Verify upstream sources without installing software or accepting new keys."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from ai_workspace import packages
from guest import sources


def repository(repo):
    key = sources.verified_key(repo)
    with tempfile.TemporaryDirectory() as tmp:
        keyring = Path(tmp) / "publisher.gpg"
        subprocess.run(["gpg", "--no-options", "--homedir", tmp, "--batch", "--dearmor",
                        "--output", keyring], input=key, check=True)
        base = f'{repo["url"]}/dists/{repo["suite"]}'
        verify = ["gpgv", "--homedir", tmp, "--keyring", keyring]
        if repo["packages"] == ["claude-desktop"]:
            # Anthropic uses a binary signature inside InRelease. Unlike APT,
            # standalone gpgv expects a text signature for inline verification.
            release = sources.metadata(base + "/Release")
            signature = Path(tmp) / "Release.gpg"
            signature.write_bytes(sources.metadata(base + "/Release.gpg"))
            verify.append(signature)
        else:
            release = sources.metadata(base + "/InRelease")
        subprocess.run([*verify, "-"], input=release, check=True)
        target = f'{repo["component"]}/binary-amd64/Packages'
        if not re.search(rb" " + re.escape(target.encode()) + rb"(\.[a-z0-9]+)?$", release, re.M):
            raise ValueError(f"Missing {target}")
    return repo["fingerprint"]


def registry(registries, spec, source):
    base = registries[source]
    name = spec["package"]
    pin = spec.get("version")
    if source == "antigravity":
        info = json.loads(sources.metadata(base["manifest"]))
        path = re.escape(base["downloads"] + "/" + info["version"]) + r"-[0-9]+/linux-x64/cli_linux_x64\.tar\.gz"
        if not re.fullmatch(path, info["url"]) or not re.fullmatch(r"[a-f0-9]{128}", info["sha512"]):
            raise ValueError("Unexpected Antigravity download or checksum")
    else:
        if source == "npm":
            info = json.loads(sources.metadata(f"{base}/{name}/{pin or 'latest'}"))
        else:
            suffix = "/" + pin if pin else ""
            info = json.loads(sources.metadata(f"{base}/pypi/{name}{suffix}/json"))["info"]
        if info["name"] != name:
            raise ValueError(f"Expected {name}")
    version = info["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or (pin and pin != version):
        raise ValueError(f"Unexpected version for {name}")
    return version


def rust_toolchain(cfg):
    url = f'{cfg["dist_server"]}/dist/channel-rust-{cfg["channel"]}.toml'
    data = sources.metadata(url)
    digest = sources.metadata(url + ".sha256").decode().split()[0]
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Rust manifest SHA-256 mismatch")
    manifest = tomllib.loads(data.decode())
    for name in ("rustc", "rust-std", "cargo"):
        target = manifest["pkg"][name]["target"]["x86_64-unknown-linux-gnu"]
        if name not in manifest["profiles"][cfg["profile"]] or not target["available"]:
            raise ValueError(f"Rust profile missing {name} for Linux amd64")
    return manifest["pkg"]["rustc"]["version"]


def fnm_release(cfg):
    sources.fnm_binary(cfg)
    return cfg["version"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="Also check public package sources")
    args = parser.parse_args()
    data = packages.load()
    print("guest/packages.yml OK", flush=True)
    if not args.online:
        return 0
    failed = []

    def check(name, probe, *args):
        try:
            print(name, probe(*args), flush=True)
        except (ValueError, LookupError, TypeError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
            print(f"{name}: {error}", file=sys.stderr)
            failed.append(name)

    for name, repo in data["repositories"].items():
        check(name, repository, repo)
    for repo in data["desktop_repositories"].values():
        check(repo["packages"][0], repository, repo)
    check("glab", lambda: sources.glab_release(data["glab"])[0])
    check("rust", rust_toolchain, data["rust"])
    check("fnm", fnm_release, data["fnm"])
    for name, spec in data["tools"].items():
        check(name, registry, data["registries"], spec, "pypi" if name == "uv" else "npm")
    for name, spec in data["agents"].items():
        check(name, registry, data["registries"], spec, spec["source"])
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
