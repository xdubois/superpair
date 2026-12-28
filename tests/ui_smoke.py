"""Exercise GTK with fake libvirt/SSH results and isolated profile storage."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from i18n import LANGUAGE
import config
import launcher
import graphics
import machines
import workspace
from launcher import Adw, GLib, Gtk
from ui_preferences import Agents, Hardware, Locations, NewProfile, Shares, Snapshots, YamlEditor
from gi.repository import Gio


def spin(delay=120):
    loop = GLib.MainLoop()
    GLib.timeout_add(delay, loop.quit)
    loop.run()


def render(window, paint):
    if target := os.environ.get("AI_UI_CAPTURE"):
        snapshot = Gtk.Snapshot()
        paint.snapshot(snapshot, window.get_width(), window.get_height())
        node = snapshot.to_node()
        assert node is not None
        texture = window.get_renderer().render_texture(node, None)
        assert texture.save_to_png(target)


def check():
    fr = LANGUAGE == "fr"
    print("UI language", LANGUAGE)
    app = Adw.Application(application_id="ch.local.AIWorkspace.Test",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register()
    Gtk.Settings.get_default().set_property('gtk-enable-animations', False)
    gpu = dict(id="pci-0000:10:00.0", label="AMD Radeon Graphics", node="/dev/dri/renderD128",
               driver="amdgpu", kind="integrated", vram=2147483648)
    live = {"gpu": gpu, "state": "running", "cpu": 8, "memory": 20, "disk": 40,
            "cpu_percent": 18, "memory_used": 5.9, "disk_used": 19.6,
            "shared_folders": [], "accel3d": True, "file_transfer": False, "clipboard": False,
            "ip": "192.168.241.2", "mac": "52:54:00:af:41:02"}
    with tempfile.TemporaryDirectory() as root, patch.object(config, "BASE", Path(root)), \
            patch.dict(os.environ, HOME=root), \
            patch.object(workspace, "STATE", Path(root)), \
            patch.object(graphics, "devices", return_value=[gpu]), \
            patch.object(machines, "inspect", return_value=live), \
            patch.object(machines, "snapshot_list", return_value=["base-ready"]), \
            patch.object(launcher.subprocess, "run") as execute, \
            patch.object(launcher.subprocess, "Popen") as spawn:
        config.save(config.load())
        execute.return_value.returncode = 0
        execute.return_value.stdout = json.dumps([{"name": "codex", "version": "1.2.3"}])
        window = launcher.Window(app)
        window.cfg = config.load()
        window.live = live
        window.paint()
        paint = Gtk.WidgetPaintable.new(window)
        window.present()
        spin(650)
        print("GTK", window.get_width(), window.get_height())
        assert window.desktop.get_sensitive() and window.power.get_sensitive()
        assert window.badge.get_text().endswith("En marche" if fr else "Running")
        assert window.memory.value.get_text() == ("5,9 / 20 Gio" if fr else "5.9 / 20 GiB")
        assert abs(window.disk.meter.get_fraction() - 0.49) < 0.001
        assert window.desktop.get_label() == ("Ouvrir le bureau" if fr else "Open desktop")
        assert window.terminal.get_label() == ("Terminal SSH" if fr else "SSH terminal")
        assert window.get_width() > 350 and window.get_height() > 320
        render(window, paint)

        def open_sheet(kind):
            window.sheet(kind)
            spin()
            dialog = window.get_visible_dialog()
            assert isinstance(dialog, kind)
            window.allocate(window.get_width(), window.get_height(), -1, None)
            print(kind.__name__, dialog.get_width(), dialog.get_height())
            return dialog

        window.desktop.emit("clicked")
        assert spawn.call_args.args[0][-3:] == ["--profile", "ai-workspace", "desktop"]
        window.terminal.emit("clicked")
        assert spawn.call_args.args[0][-1] == "ssh"
        window.admin.emit("activated")
        assert spawn.call_args.args[0][-1] == "admin"
        (Path(root) / "desktop-password").write_text("test-only")
        window.reveal()
        dialog = window.get_visible_dialog()
        assert dialog.get_extra_child().get_text() == "test-only"
        dialog.force_close()
        spin()
        live["accel3d"] = False
        window.paint()
        assert window.notice.get_revealed() and not window.desktop.get_sensitive()
        live["accel3d"] = True
        window.command(["agents", "update"], "Test")
        assert window.busy and not window.desktop.get_sensitive()
        spin(300)
        assert not window.busy and window.desktop.get_sensitive()
        assert execute.call_args.args[0][-2:] == ["agents", "update"]
        with patch.object(window, "command") as command:
            window.power.emit("clicked")
            dialog = window.get_visible_dialog()
            assert dialog.get_default_response() == "no"
            dialog.emit("response", "no")
            command.assert_not_called()
            dialog.force_close()
            spin()
            agent = open_sheet(Agents)
            assert agent.agents["codex"].get_subtitle() == "1.2.3"
            agent.update("codex")
            dialog = window.get_visible_dialog()
            dialog.emit("response", "yes")
            assert command.call_args.args[0] == ["agents", "update", "codex"]
            dialog.force_close()
            agent.force_close()
            spin()
            agent = open_sheet(Agents)
            agent.agents["claude"].set_active(False)
            agent.submit()
            command.assert_called_with(["agents", "sync"], "Sélection et calendrier synchronisés" if fr else "Selection and schedule synced")
            spin()
            assert not config.load()["agents"]["claude"]

            snap = open_sheet(Snapshots)
            assert not snap.create.get_sensitive()
            snap.force_close()
            spin()
            live["state"] = "shut off"
            window.paint()
            assert not window.power.get_sensitive() and window.desktop.get_sensitive()
            window.desktop.emit("clicked")
            assert command.call_args.args[0] == ["start"]

            snap = open_sheet(Snapshots)
            assert snap.create.get_sensitive()
            snap.restore("base-ready")
            spin()
            dialog = window.get_visible_dialog()
            assert dialog.get_default_response() == "no"
            dialog.emit("response", "yes")
            assert command.call_args.args[0] == ["snapshot", "restore", "base-ready", "--yes"]
            dialog.force_close()
            snap.force_close()
            spin()

            locations = open_sheet(Locations)
            assert locations.get_title() == ("Emplacements" if fr else "File locations")
            locations.force_close()
            spin()
            settings = open_sheet(Hardware)
            settings.gpu.set_selected(2)
            assert settings.read_form()["graphics"]["gpu"] == gpu["id"]
            settings.gpu.set_selected(1)
            assert settings.read_form()["graphics"]["gpu"] == "power-save"
            settings.resources["cpu"].set_value(5)
            settings.buttons.get_first_child().emit("clicked")
            assert config.load()["resources"]["cpu"] == 5
            assert "resources.cpu" in window.changes
            assert window.notice.get_revealed()
            spin()
            window.apply()
            dialog = window.get_visible_dialog()
            assert "8 → 5" in dialog.get_body()
            dialog.emit("response", "yes")
            assert command.call_args.args[0] == ["config", "apply"]
            dialog.force_close()
            spin()
            yaml = open_sheet(YamlEditor)
            yaml.editor.get_buffer().set_text("name: bad")
            yaml.submit()
            assert yaml.error.get_visible()
            assert config.load()["name"] == config.DEFAULT_NAME
            yaml.force_close()
            spin()

            shares = open_sheet(Shares)
            shares.edit(None)
            spin()
            edit = window.get_visible_dialog()
            assert edit.get_title() == ("Partage VirtioFS" if fr else "VirtioFS share")
            edit.buttons.get_first_child().emit("clicked")
            assert edit.error.get_visible()
            source = Path(root) / "partage"
            source.mkdir()
            edit.source.set_text(str(source))
            edit.buttons.get_first_child().emit("clicked")
            assert shares.shares == [{"source": str(source), "target": "/mnt/shared", "readonly": True}]
            shares.submit()
            spin()
            assert "shared_folders" in window.changes
            for _ in range(2):
                window.choose.popup()
                spin()
                assert window.choose.get_popover()
                window.choose.popdown()
                spin()

            create = open_sheet(NewProfile)
            create.name.set_text("test-gnome")
            live.clear()
            live["state"] = "missing"
            create.save()
            spin()
            assert config.active_name() == "test-gnome"
            assert window.profile == "test-gnome"
            assert window.status == "missing"
            assert not window.terminal.get_visible()
            assert window.desktop.get_sensitive()
            assert window.desktop.get_label().startswith("Créer" if fr else "Create")
            window.desktop.emit("clicked")
            dialog = window.get_visible_dialog()
            assert ("40 Gio" if fr else "40 GiB") in dialog.get_body()
            dialog.emit("response", "yes")
            assert command.call_args.args[0] == ["bootstrap", "--allow-home-traversal"]
            dialog.force_close()
            spin()
        window.close()
        opened = []

        def close_app():
            for item in Gtk.Window.list_toplevels():
                if isinstance(item, launcher.Window) and item.get_visible():
                    opened.append(item.profile)
                    item.close()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(240, close_app)
        with patch.object(launcher, "APP_ID", "ch.local.AIWorkspace.TestCLI"):
            assert launcher.run("ai-workspace") == 0
        assert opened == ["ai-workspace"]
        print("GTK OK")


if __name__ == "__main__":
    check()
