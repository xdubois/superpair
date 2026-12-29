"""Read public release metadata and the guest's signed APT cache as dev."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit


def published(tool, registries):
    source, package = tool["source"], tool["package"]
    if source == "antigravity":
        url = registries[source]["manifest"]
    elif source == "pypi":
        url = f'{registries[source]}/pypi/{package}/json'
    elif source == "npm":
        url = f'{registries[source]}/{package}/latest'
    else:
        return None
    try:
        raw = subprocess.check_output(
            ["/usr/bin/curl", "-qfs", "--proto", "=https", "--connect-timeout", "3",
             "--max-time", "8", "--max-filesize", "8388608", url],
            timeout=10, stderr=subprocess.DEVNULL)
        data = json.loads(raw)
        if source == "pypi":
            data = data["info"]
        if source != "antigravity" and data["name"] != package:
            return None
        version = data["version"]
        return version if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) else None
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        return None


def desktop_versions(repos, cache):
    for name, repo in repos.items():
        if name not in cache:
            continue
        candidate = cache[name].candidate
        origins = [o for o in candidate.origins if o.site] if candidate else []
        host = urlsplit(repo["url"]).hostname
        if not origins or not all(o.trusted and o.site == host for o in origins):
            continue
        if name == "antigravity-app" and not all(o.archive == repo["suite"] for o in origins):
            continue
        yield name, candidate.version


def available(agents, registries, apps):
    result = dict.fromkeys(apps)
    with ThreadPoolExecutor(max_workers=5) as pool:
        pending = {name: pool.submit(published, tool, registries) for name, tool in agents.items()}
        if apps:
            try:
                import apt
                with apt.Cache(memonly=True) as cache:
                    result.update(desktop_versions(apps, cache))
            except (ImportError, OSError, SystemError, RuntimeError):
                pass
        for name, future in pending.items():
            result[name] = future.result()
    return result


if __name__ == "__main__":
    if os.geteuid() == 0 or not Path("/etc/aibox-guest").is_file() or not Path("/dev/vda").is_block_device():
        sys.exit(64)
    print(json.dumps(available(**json.loads(sys.argv[1]))))
