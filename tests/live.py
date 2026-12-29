"""Integration checks against the running guest. All network probes stay on our bridge."""
import socket
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ai_workspace import config, graphics, machines
from ai_workspace import workspace as ws


def run():
    cfg = config.load(ws.NAME)
    gateway = cfg["network"]["gateway"]
    assert not machines.diff(cfg)
    xml = ws.virsh("dumpxml", ws.NAME)
    assert graphics.accelerated(xml) == (graphics.preferred_node(cfg) is not None)
    domain = ET.fromstring(xml)
    assert domain.find(".//interface/filterref").get("filter") == ws.NAME
    assert domain.find(".//filesystem") is None
    assert domain.find(".//graphics/listen").get("type") == "none"
    assert ws.NAME in ws.virsh("nwfilter-binding-list").split()
    capacity = int(ws.virsh("domblkinfo", ws.NAME, "vda").splitlines()[0].split()[-1])
    assert capacity == cfg["resources"]["disk"] * 1024**3
    assert int(domain.findtext("memory")) == cfg["resources"]["memory"] * 1024**2
    print("KVM, capacité disque, filtre et absence de partage OK")
    subprocess.run(ws.ssh("ai-admin", "test $(sudo -n id -u) = 0"), check=True)
    subprocess.run(ws.ssh("ai", "test $(id -un) = dev && getent ahostsv4 archive.ubuntu.com >/dev/null"),
                   check=True)
    with socket.socket() as server:
        server.bind((gateway, 0))
        server.listen(1)
        port = server.getsockname()[1]
        with socket.create_connection((gateway, port), timeout=3):
            conn, _ = server.accept()
            conn.close()
        subprocess.run(ws.ssh("ai", "python3 -"), input=f"""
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
    run()
