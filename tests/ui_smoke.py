"""Exercise the native window against a fake backend, without a real guest."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launcher
from launcher import Adw, GLib, Gtk
from gi.repository import Gio


def check():
    app = Adw.Application(application_id="ch.local.AIWorkspace.Test",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register()
    with patch.object(launcher, "state", return_value="running"):
        window = launcher.Window(app)
        window.update_status("running")
        paint = Gtk.WidgetPaintable.new(window)
        window.present()
        loop = GLib.MainLoop()
        GLib.timeout_add(650, loop.quit)
        loop.run()
        assert window.desktop.get_sensitive() and window.power.get_sensitive()
        assert window.badge.get_text().endswith("En marche")
        assert window.get_width() > 350 and window.get_height() > 320
        print("GTK", window.get_width(), window.get_height())
        if target := os.environ.get("AI_UI_CAPTURE"):
            snapshot = Gtk.Snapshot()
            paint.snapshot(snapshot, window.get_width(), window.get_height())
            node = snapshot.to_node()
            if node is None:
                window.do_snapshot(window, snapshot)
                node = snapshot.to_node()
            texture = window.get_renderer().render_texture(node, None)
            assert texture.save_to_png(target)
        with patch.object(launcher.subprocess, "Popen") as spawn:
            window.desktop.emit("clicked")
            assert spawn.call_args.args[0][-1] == "desktop"
            window.terminal.emit("activated")
            assert spawn.call_args.args[0][-1] == "ssh"
            window.admin.emit("activated")
            assert spawn.call_args.args[0][-1] == "admin"
        with tempfile.TemporaryDirectory() as tmp, patch.object(launcher, "STATE", Path(tmp)):
            (launcher.STATE / "desktop-password").write_text("test-only")
            window.reveal()
            dialog = window.get_visible_dialog()
            assert dialog.get_extra_child().get_text() == "test-only"
            dialog.force_close()
        with patch.object(window, "invoke") as invoke:
            window.power.emit("clicked")
            dialog = window.get_visible_dialog()
            assert dialog.get_default_response() == "no"
            dialog.emit("response", "no")
            invoke.assert_not_called()
            dialog.force_close()
        window.update_status("shut off")
        assert not window.power.get_sensitive() and window.desktop.get_sensitive()
        with patch.object(window, "command") as command:
            window.desktop.emit("clicked")
            command.assert_called_once_with("start", "desktop")
        window.update_status("unknown")
        assert not window.desktop.get_sensitive()
        assert not window.admin.get_sensitive()
        window.close()
        print("GTK OK")


if __name__ == "__main__":
    check()
