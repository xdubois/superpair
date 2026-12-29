"""Integration checks against the running guest. All network probes stay on our bridge."""
import argparse
import socket
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ai_workspace import config, graphics, machines
from ai_workspace import workspace as ws


def run(name):
    user, admin = ws.aliases(name)
    cfg = config.load(name)
    gateway = cfg["network"]["gateway"]
    assert not machines.diff(cfg)
    xml = ws.virsh("dumpxml", name)
    assert graphics.accelerated(xml) == (graphics.preferred_node(cfg) is not None)
    domain = ET.fromstring(xml)
    assert domain.find(".//interface/filterref").get("filter") == name
    assert domain.find(".//filesystem") is None
    assert domain.find(".//graphics/listen").get("type") == "none"
    assert name in ws.virsh("nwfilter-binding-list").split()
    capacity = int(ws.virsh("domblkinfo", name, "vda").splitlines()[0].split()[-1])
    assert capacity == cfg["resources"]["disk"] * 1024**3
    assert int(domain.findtext("memory")) == cfg["resources"]["memory"] * 1024**2
    print("KVM, capacité disque, filtre et absence de partage OK")
    subprocess.run(ws.ssh(admin, "test $(sudo -n id -u) = 0", name=name), check=True)
    subprocess.run(ws.ssh(user, """set -e
test "$(id -un)" = superpair
test "$HOME" = /home/superpair
test -d "$HOME/projects"
getent ahostsv4 archive.ubuntu.com >/dev/null
systemctl is-active --quiet spice-vdagentd.socket
test -S /run/spice-vdagentd/spice-vdagent-sock
systemctl --user is-active --quiet gnome-keyring-daemon.socket
""", name=name), check=True)
    with socket.socket() as server:
        server.bind((gateway, 0))
        server.listen(1)
        port = server.getsockname()[1]
        with socket.create_connection((gateway, port), timeout=3):
            conn, _ = server.accept()
            conn.close()
        subprocess.run(ws.ssh(user, "python3 -", name=name), input=f"""
import socket
try:
    connection = socket.create_connection(("{gateway}", {port}), timeout=2)
except (TimeoutError, ConnectionRefusedError):
    print("Connexion sortante vers le port témoin de l’hôte bloquée")
else:
    connection.close()
    raise SystemExit("La VM a pu joindre le port témoin")
""", text=True, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", default=ws.NAME, type=config.valid_name)
    run(parser.parse_args().machine)
