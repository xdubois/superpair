"""Check public CLI registries and signed desktop repositories as superpair."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def fetch(url):
    return subprocess.check_output(
        ["/usr/bin/curl", "-qfs", "--proto", "=https", "--connect-timeout", "3",
         "--max-time", "8", "--max-filesize", "8388608", url],
        timeout=10, stderr=subprocess.DEVNULL)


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
        data = json.loads(fetch(url))
        if source == "pypi":
            data = data["info"]
        if source != "antigravity" and data["name"] != package:
            return None
        version = data["version"]
        return version if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) else None
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        return None


def desktop_version(name, repo):
    # Use a fresh, single-source APT state even before the app is installed.
    # APT_CONFIG is read before system hooks. Signed-By binds the downloaded
    # keyring to the publisher fingerprint from the host's validated catalog.
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        key = fetch(repo["key"])
        keyring = root / ("publisher.asc" if key.startswith(b"-----BEGIN") else "publisher.gpg")
        keyring.write_bytes(key)
        (root / "app.sources").write_text(
            f'Types: deb\nURIs: {repo["url"]}\nSuites: {repo["suite"]}\n'
            f'Components: {repo["component"]}\nArchitectures: amd64\n'
            f'Signed-By: {keyring} {repo["fingerprint"]}\n')
        (root / "status").touch()
        (root / "empty").mkdir()
        conf = root / "apt.conf"
        conf.write_text(f'''
Dir::Etc "{root}";
Dir::Etc::parts "empty";
Dir::Etc::main "/dev/null";
Dir::Etc::sourcelist "app.sources";
Dir::Etc::sourceparts "empty";
Dir::Etc::preferencesparts "empty";
Dir::State "{root}";
Dir::State::status "{root}/status";
Dir::Cache "{root}";
Dir::Log "{root}";
Acquire::Languages "none";
Acquire::Retries "0";
Acquire::https::Timeout "5";
APT::Update::Error-Mode "any";
''')
        env = {"APT_CONFIG": str(conf), "PATH": "/usr/bin:/bin", "LC_ALL": "C"}
        subprocess.run(["/usr/bin/apt-get", "update"], env=env, check=True, timeout=12,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        policy = subprocess.check_output(["/usr/bin/apt-cache", "policy", name], env=env,
                                         timeout=3, text=True, stderr=subprocess.DEVNULL)
        match = re.search(r"^  Candidate: (\S+)$", policy, re.M)
        return match[1] if match and match[1] != "(none)" else None


def available(agents, registries, apps):
    with ThreadPoolExecutor(max_workers=8) as pool:
        pending = {name: pool.submit(published, tool, registries) for name, tool in agents.items()}
        pending.update({name: pool.submit(desktop_version, name, repo) for name, repo in apps.items()})
        result = {}
        for name, future in pending.items():
            try:
                result[name] = future.result()
            except (OSError, ValueError, subprocess.SubprocessError):
                result[name] = None
    return result


if __name__ == "__main__":
    if os.geteuid() == 0 or not Path("/etc/aibox-guest").is_file() or not Path("/dev/vda").is_block_device():
        sys.exit(64)
    print(json.dumps(available(**json.loads(sys.argv[1]))))
