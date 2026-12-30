"""Exercise GTK with fake libvirt/SSH results and isolated machine storage."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ai_workspace.i18n import LANGUAGE, _
from ai_workspace import activity, config, graphics, launcher, machines, provision, workspace
from ai_workspace.launcher import Adw, GLib, Gtk, ui
from ai_workspace.ui_preferences import Agents, Hardware, History, Locations, NewMachine, Shares, Snapshots, YamlEditor
from gi.repository import Gio


def spin(delay=120):
    loop = GLib.MainLoop()
    GLib.timeout_add(delay, loop.quit)
    loop.run()


def click_response(dialog, response):
    # Dispatch a real click so the toolkit also dismisses the modal.
    def buttons(widget):
        if isinstance(widget, Gtk.Button):
            yield widget
        child = widget.get_first_child()
        while child is not None:
            yield from buttons(child)
            child = child.get_next_sibling()
    label = dialog.get_response_label(response)
    button = next(b for b in buttons(dialog) if b.get_label() == label)
    button.emit("clicked")
    spin()


def render(window, paint, key="AI_UI_CAPTURE"):
    if target := os.environ.get(key):
        # Broadway can invalidate a frame between a spinner tick and the draw.
        for _attempt in range(20):
            snapshot = Gtk.Snapshot()
            paint.snapshot(snapshot, window.get_width(), window.get_height())
            node = snapshot.to_node()
            if node is not None:
                texture = window.get_renderer().render_texture(node, None)
                assert texture.save_to_png(target)
                return
            spin(30)
        raise AssertionError(f"No GTK frame for {key}")


def check():
    fr = LANGUAGE == "fr"
    print("UI language", LANGUAGE)
    app = Adw.Application(application_id="dev.superpair.SuperPair.Test",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register()
    Gtk.Settings.get_default().set_property('gtk-enable-animations', False)
    gpu = dict(id="pci-0000:10:00.0", label="AMD Radeon Graphics", node="/dev/dri/renderD128",
               driver="amdgpu", kind="integrated", vram=2147483648)
    live = {"gpu": gpu, "state": "running", "uuid": "test-id", "cpu": 4, "memory": 8, "disk": 40, "dev_sudo": False,
            "cpu_percent": 18, "memory_used": 5.9, "disk_used": 19.6,
            "shared_folders": [], "accel3d": True, "file_transfer": True, "clipboard": True,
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
        versions = {"codex": "1.2.3", "chatgpt": "26.1218.1", "antigravity-app": "2.43.1"}
        execute.return_value.stdout = json.dumps([{"name": key, "version": versions.get(key)}
                                                 for key in config.AGENTS])
        # A standalone dialog gets its own first frame on headless Broadway.
        capture_key = "AI_UI_NEW_FR" if fr else "AI_UI_NEW"
        if os.environ.get(capture_key):
            preview = NewMachine(None, "studio")
            preview.present(None)
            root_window = preview.get_root()
            preview_paint = Gtk.WidgetPaintable.new(root_window)
            spin(650)
            render(root_window, preview_paint, capture_key)
            preview.force_close()
            spin()

        if os.environ.get("AI_UI_CAPTURE"):
            config.save(config.from_template(name=config.FIRST_MACHINE))
            panel = launcher.Window(app, config.FIRST_MACHINE)
            panel.cfg = config.load(config.FIRST_MACHINE)
            panel.live = live
            panel.paint()
            panel_paint = Gtk.WidgetPaintable.new(panel)
            panel.present()
            spin(650)
            render(panel, panel_paint)
            panel.close()
            spin()

        window = launcher.Window(app)
        window.cfg = config.load()
        window.live = live
        window.paint()
        window.present()
        spin(650)
        print("GTK", window.get_width(), window.get_height())
        assert window.desktop.get_sensitive() and window.power.get_sensitive()
        assert not window.rename.get_visible() and window.name.get_visible()
        assert window.badge.get_text().endswith("En marche" if fr else "Running")
        assert window.memory.value.get_text() == ("5,9 / 8 Gio" if fr else "5.9 / 8 GiB")
        assert abs(window.disk.meter.get_fraction() - 0.49) < 0.001
        assert window.desktop.get_label() == ("Ouvrir le bureau" if fr else "Open desktop")
        assert window.terminal.get_label() == ("Ouvrir un terminal" if fr else "Open terminal")
        assert window.get_width() > 350 and window.get_height() > 320
        assert window.diagnostics.get_sensitive()
        assert window.agents.get_title() == _("Software and updates")
        assert gpu["label"] not in window.subtitle.get_text()

        done = threading.Event()

        def simulate(*args, **kwargs):
            done.wait(6)
            return execute.return_value

        with patch.object(execute, "side_effect", simulate):
            with activity.operation(window.machine, "bootstrap"):
                tool = _("Installing {tool}").format(tool="Codex CLI")
                activity.stage(tool, "agents")
                paint = Gtk.WidgetPaintable.new(window)
                window.command(["bootstrap", "--new-only"], "Test")
                spin(950)
                assert window.install_panel.get_visible() and not window.desktop.get_sensitive()
                assert window.install_step.get_text() == tool
                assert window.install_count.get_text() == ("Étape 10 sur 12" if fr else "Step 10 of 12")
                assert window.install_bar.get_fraction() == 9 / 12
                render(window, paint, "AI_UI_PROGRESS_FR" if fr else "AI_UI_PROGRESS")
                activity.stage(_("Guest checks"), "checks")
                spin(650)
                assert window.install_bar.get_fraction() == 10 / 12
            done.set()
            spin(300)
            assert not window.busy and not window.install_panel.get_visible()
            assert window.progress_timer is None

        # An install started in the terminal is also visible in the app.
        with activity.operation(window.machine, "setup"):
            activity.stage(_("Guest checks"), "checks")
            window.reload()
            spin(300)
            assert window.busy and not window.working and window.install_panel.get_visible()
            assert window.notice.get_title() == _("Installation in progress")
            assert not window.power.get_sensitive() and window.diagnostics.get_sensitive()
        window.reload()
        spin(300)
        assert not window.busy and window.power.get_sensitive()

        def audit(name, view):
            adjustment = view.scroll.get_vadjustment()
            print(name, "scroll", adjustment.get_upper() - adjustment.get_page_size())

        if base := os.environ.get("AI_UI_AUDIT"):
            for kind in (Hardware, Agents, History, Shares, Locations, YamlEditor, Snapshots, NewMachine):
                preview = kind(window)
                spin()
                preview.present(None)
                root_window = preview.get_root()
                preview_paint = Gtk.WidgetPaintable.new(root_window)
                spin(400)
                with patch.dict(os.environ, AI_UI_VIEW=str(Path(base) / f"{LANGUAGE}-{kind.__name__}.png")):
                    render(root_window, preview_paint, "AI_UI_VIEW")
                preview.force_close()
                spin()
        audit("Main", window)

        def open_sheet(kind):
            window.sheet(kind)
            spin()
            dialog = window.get_visible_dialog()
            assert isinstance(dialog, kind)
            window.allocate(window.get_width(), window.get_height(), -1, None)
            print(kind.__name__, dialog.get_width(), dialog.get_height())
            audit(kind.__name__, dialog)
            return dialog

        window.desktop.emit("clicked")
        assert spawn.call_args.args[0][-3:] == ["--machine", "ai-workspace", "desktop"]
        window.terminal.emit("clicked")
        assert spawn.call_args.args[0][-1] == "shell"
        assert not hasattr(window, "admin")
        settings = open_sheet(Hardware)
        assert not settings.delete_row.get_sensitive() and settings.delete_row.get_subtitle()
        assert settings.admin.get_title() == _("Administrator terminal (ops)")
        settings.admin.emit("activated")
        settings.force_close()
        spin()
        assert spawn.call_args.args[0][-1] == "admin"
        workspace.state_dir().mkdir(parents=True)
        (workspace.state_dir() / "desktop-password").write_text("test-only")
        window.about_button.emit("clicked")
        spin()
        dialog = window.get_visible_dialog()
        assert isinstance(dialog, ui.AboutDialog)
        assert dialog.get_application_name() == "SuperPair"
        assert dialog.get_version() == workspace.VERSION
        assert dialog.get_issue_url() == "https://github.com/xdubois/superpair/issues"
        dialog.force_close()
        spin()
        window.reveal()
        dialog = window.get_visible_dialog()
        assert dialog.get_extra_child().get_text() == "test-only"
        assert dialog.get_response_label("copy") == _("Copy for 30 seconds")
        assert dialog.has_response("type")
        clipboard = window.get_clipboard()
        with patch.object(GLib, "timeout_add_seconds") as timer:
            dialog.emit("response", "copy")
            timer.assert_called_once()
            seconds, expire = timer.call_args.args
            assert seconds == 30
            assert clipboard.get_content() is not None
            clipboard.set("another value")
            provider = clipboard.get_content()
            assert not expire() and clipboard.get_content() == provider
            launcher.copy_password(clipboard, "test-only")
            timer.call_args.args[1]()
            assert clipboard.get_content() is None
        dialog.force_close()
        spin()
        with patch.object(launcher.login, "type_password") as type_password:
            window.reveal()
            dialog = window.get_visible_dialog()
            dialog.emit("response", "type")
            dialog.force_close()
            spin()
            prompt = window.get_visible_dialog()
            assert prompt.get_default_response() == "no"
            type_password.assert_not_called()
            prompt.emit("response", "yes")
            prompt.force_close()
            spin()
            type_password.assert_called_once_with("ai-workspace", "test-only")
        live["accel3d"] = False
        window.paint()
        assert not window.notice.get_revealed() and window.desktop.get_sensitive()
        assert window.terminal.get_sensitive()
        assert _("Software rendering") in window.subtitle.get_text()
        assert window.diagnostics.get_sensitive()
        with patch.object(window, "sheet") as show:
            window.diagnostics.emit("activated")
            show.assert_called_once_with(launcher.Diagnostics)
            show.reset_mock()
            window.error("Test failure")
            dialog = window.get_visible_dialog()
            assert dialog.get_default_response() == "close"
            assert window.machine in dialog.get_heading()
            dialog.emit("response", "diagnose")
            show.assert_called_once_with(launcher.Diagnostics)
            dialog.force_close()
            spin()
        live["accel3d"] = True
        inventory = execute.return_value.stdout
        titles = ["Settings", "Host tools", "Hardware virtualization", "Graphics card",
                  "Virtualization service", "Virtual machine", "Network", "Storage", "SSH files",
                  "SSH connection", "Ubuntu desktop", "Guest disk space", "Selected agents"]
        checks = [dict(title=_(title), status="ok", detail=gpu["label"] if i == 3 else "")
                  for i, title in enumerate(titles)]
        execute.return_value.stdout = json.dumps({"checks": checks})
        window.diagnostics.emit("activated")
        spin(260)
        report = window.get_visible_dialog()
        assert isinstance(report, launcher.Diagnostics) and report.copy.get_sensitive()
        assert execute.call_args.args[0][-2:] == ["doctor", "--json"]
        assert _("Graphics card") in report.report
        audit("Diagnostics", report)
        report.show_checks([dict(id="installing", title=_("Installation in progress"),
                                 status="running", detail="Codex CLI")])
        assert "[running]" in report.report and "Codex CLI" in report.report
        report.copy.emit("clicked")
        assert report.get_clipboard().get_content() is not None
        for i, source in enumerate(("app", "libvirt", "guest"), 1):
            execute.return_value.stdout = json.dumps({"lines": ["first", "last"]})
            report.choice.set_selected(i)
            spin(180)
            assert execute.call_args.args[0][-4:] == ["logs", "--source", source, "--json"]
            assert report.report == "last\nfirst"
        execute.return_value.stdout = json.dumps({"ok": False, "error": "unavailable"})
        report.reload.emit("clicked")
        spin(160)
        assert report.report == "unavailable"
        report.force_close()
        spin()
        execute.return_value.stdout = inventory
        with patch.object(window, "command") as retry:
            for step, args in (("install", ["install"]), ("sync", ["agents", "sync"]), ("setup", ["setup"])):
                marker = workspace.state_dir() / ("pending-" + step)
                marker.touch()
                window.reload()
                spin(250)
                assert window.recovery == step and window.notice.get_revealed()
                window.notice_action()
                dialog = window.get_visible_dialog()
                assert dialog.get_default_response() == "no"
                click_response(dialog, "yes")
                assert retry.call_args.args[0] == args
                marker.unlink()
                retry.reset_mock()
        window.command(["agents", "update"], "Test")
        assert window.busy and not window.desktop.get_sensitive()
        spin(300)
        assert not window.busy and window.desktop.get_sensitive()
        assert execute.call_args.args[0][-2:] == ["agents", "update"]
        with patch.object(window, "message") as message:
            window.power.emit("clicked")
            click_response(window.get_visible_dialog(), "yes")
            spin(300)
            assert execute.call_args.args[0][-3:] == ["--machine", window.machine, "stop"]
            expected = "Arrêt demandé pour" if fr else "Shutdown requested for"
            message.assert_called_once_with(f"{expected} {window.machine}")
        with patch.object(window, "command") as command:
            window.power.emit("clicked")
            dialog = window.get_visible_dialog()
            assert dialog.get_default_response() == "no"
            dialog.emit("response", "no")
            command.assert_not_called()
            dialog.force_close()
            spin()
            agent = open_sheet(Agents)
            assert execute.call_args.args[0][-4:] == ["agents", "list", "--json", "--check-updates"]
            assert agent.agents["codex"].get_subtitle() == "1.2.3"
            assert agent.agents["chatgpt"].get_subtitle() == "26.1218.1"
            assert agent.agents["claude-desktop"].get_subtitle() == _("Not installed")
            assert agent.agents["antigravity-app"].get_subtitle() == "2.43.1"
            assert agent.agents["gemini"].get_title() == "Antigravity CLI"
            agent.versions([dict(name="gemini", version=None, installed=True)])
            assert agent.agents["gemini"].get_subtitle() == _("Version unavailable")
            agent.versions([dict(name="codex", enabled=True, version="1.2.3", latest="1.3.0",
                                 update_available=True),
                            dict(name="claude", enabled=True, version="2.1.3", latest=None,
                                 update_available=None)])
            assert "1.2.3 → 1.3.0" in agent.agents["codex"].get_subtitle()
            assert _("Update check unavailable") in agent.agents["claude"].get_subtitle()
            agent.versions([dict(name="chatgpt", enabled=False, installed=False, version=None,
                                 latest="26.1218.1", update_available=None),
                            dict(name="claude-desktop", enabled=True, installed=True, version="2.0",
                                 latest="2.1", update_available=True),
                            dict(name="antigravity-app", enabled=True, installed=True, version="2.43.1",
                                 latest="2.43.1", update_available=False)])
            assert _("Not installed") in agent.agents["chatgpt"].get_subtitle()
            assert "26.1218.1" in agent.agents["chatgpt"].get_subtitle()
            assert "2.0 → 2.1" in agent.agents["claude-desktop"].get_subtitle()
            assert agent.agents["claude-desktop"].has_css_class("accent")
            assert _("Up to date") in agent.agents["antigravity-app"].get_subtitle()
            agent.refresh.emit("clicked")
            spin()
            assert agent.refresh.get_sensitive() and agent.agents["codex"].get_subtitle() == "1.2.3"
            assert len(agent.updates) == 8 and agent.update_all.get_sensitive()
            agent.agents["codex"].set_active(False)
            assert not agent.update_all.get_sensitive()
            assert not any(w.get_sensitive() for w in agent.updates.values())
            agent.agents["codex"].set_active(True)
            assert agent.update_all.get_sensitive()
            agent.update("codex")
            dialog = window.get_visible_dialog()
            dialog.emit("response", "yes")
            assert command.call_args.args[0] == ["agents", "update", "codex"]
            with patch.object(window, "sheet") as reopened:
                command.call_args.kwargs["then"]()
                reopened.assert_called_once_with(Agents, True)
            dialog.force_close()
            agent.force_close()
            spin()
            for name in ("chatgpt", "claude-desktop", "antigravity-app"):
                agent = open_sheet(Agents)
                agent.update(name)
                dialog = window.get_visible_dialog()
                dialog.emit("response", "yes")
                assert command.call_args.args[0] == ["agents", "update", name]
                dialog.force_close()
                agent.force_close()
                spin()
            agent = open_sheet(Agents)
            agent.agents["claude"].set_active(False)
            agent.agents["chatgpt"].set_active(False)
            agent.agents["antigravity-app"].set_active(False)
            # Finish a periodic read started before saving the selection.
            if window.checking:
                spin()
            with patch.object(launcher, "background") as dispatch:
                window.reload()
                read, finish, _failed = dispatch.call_args.args
                stale = read()
            agent.submit()
            finish(stale)
            assert not window.cfg["agents"]["claude"]
            command.assert_called_with(["agents", "sync"], _("Selection and schedule applied"))
            spin()
            assert not config.load()["agents"]["claude"]
            assert config.load()["agents"]["claude-desktop"]
            assert config.load()["agents"]["codex"]
            assert not config.load()["agents"]["chatgpt"]
            assert config.load()["agents"]["gemini"] and not config.load()["agents"]["antigravity-app"]

            window.history.emit("activated")
            spin()
            history = window.get_visible_dialog()
            assert isinstance(history, History)
            assert history.get_title() == _("Transfer conversations…")
            assert history.environment.get_selected() == 0
            assert set(history.agents) == set(config.CLI_AGENTS)
            assert history.export_button.get_label() == _("Export…")
            assert history.import_button.get_label() == _("Import…")
            for key, switch in history.agents.items():
                switch.set_active(False)
            history.export_button.emit("clicked")
            assert history.error.get_visible()
            history.agents["claude"].set_active(True)
            with patch.object(history, "execute") as transfer, patch.object(ui, "choose_file") as picker:
                picker.side_effect = lambda _parent, _title, _op, callback, *_args: callback("/tmp/export.zip")
                history.export_button.emit("clicked")
                transfer.assert_called_once_with(["history", "export", "/tmp/export.zip", "--agent", "claude"])
                transfer.reset_mock()
                for answer in ("no", "yes"):
                    history.import_button.emit("clicked")
                    spin()
                    dialog = window.get_visible_dialog()
                    assert dialog.get_default_response() == "no"
                    assert dialog.get_response_appearance("yes") == ui.ResponseAppearance.DESTRUCTIVE
                    assert ("écraser" if fr else "overwrite") in dialog.get_body()
                    assert window.machine in dialog.get_body()
                    click_response(dialog, answer)
                    if answer == "no":
                        transfer.assert_not_called()
                    else:
                        transfer.assert_called_once_with(["history", "import", "/tmp/export.zip",
                                                          "--agent", "claude", "--yes"])
                for _attempt in range(12):
                    if window.get_visible_dialog() == history:
                        break
                    spin(50)
                assert window.get_visible_dialog() == history, window.get_visible_dialog()
                live["state"] = "shut off"
                window.paint()
                assert not history.buttons.get_sensitive()
                history.environment.set_selected(1)
                assert history.buttons.get_sensitive()
                transfer.reset_mock()
                history.export_button.emit("clicked")
                transfer.assert_called_once_with(["history", "export", "/tmp/export.zip", "--pc", "--agent", "claude"])
                transfer.reset_mock()
                history.import_button.emit("clicked")
                spin()
                dialog = window.get_visible_dialog()
                assert _("Existing conversations on this PC are kept.") in dialog.get_body()
                dialog.emit("response", "yes")
                transfer.assert_called_once_with(["history", "import", "/tmp/export.zip", "--pc",
                                                  "--agent", "claude", "--yes"])
                dialog.force_close()
                spin()
                live["state"] = "running"
                window.paint()
            history.force_close()
            spin()
            snap = open_sheet(Snapshots)
            assert not snap.create.get_sensitive()
            assert len(snap.actions) == 2 and all(not w.get_sensitive() for w in snap.actions)
            live["state"] = "shut off"
            window.paint()
            assert snap.create.get_sensitive() and all(w.get_sensitive() for w in snap.actions)
            command.reset_mock()
            snap.actions[-1].emit("clicked")
            dialog = window.get_visible_dialog()
            assert "base-ready" in dialog.get_heading() and dialog.get_default_response() == "no"
            dialog.emit("response", "no")
            dialog.force_close()
            spin()
            command.assert_not_called()
            snap.actions[-1].emit("clicked")
            dialog = window.get_visible_dialog()
            dialog.emit("response", "yes")
            assert command.call_args.args[0] == ["snapshot", "delete", "base-ready", "--yes"]
            dialog.force_close()
            snap.force_close()
            spin()
            assert not window.power.get_sensitive() and window.desktop.get_sensitive()
            assert not window.rename.get_visible()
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
            command.reset_mock()
            assert settings.delete_row.get_sensitive()
            settings.delete_row.emit("activated")
            spin()
            prompt = window.get_visible_dialog()
            assert window.machine in prompt.get_heading() and prompt.get_default_response() == "cancel"
            assert prompt.get_response_appearance("delete") == ui.ResponseAppearance.DESTRUCTIVE
            assert not prompt.get_response_enabled("delete")
            prompt.get_extra_child().set_text("another-vm")
            assert not prompt.get_response_enabled("delete")
            click_response(prompt, "cancel")
            command.assert_not_called()
            settings.delete_row.emit("activated")
            spin()
            prompt = window.get_visible_dialog()
            prompt.get_extra_child().set_text(window.machine)
            assert prompt.get_response_enabled("delete")
            click_response(prompt, "delete")
            assert command.call_args.args[0] == ["delete", "--confirm", window.machine, "--uuid", "test-id"]
            assert command.call_args.kwargs["then"] == window.after_deletion
            command.reset_mock()
            settings = open_sheet(Hardware)
            assert all(w.get_active() for w in settings.switches.values())
            settings.switches["file_transfer"].set_active(False)
            assert settings.read_form()["security"] == {"clipboard": True, "file_transfer": False,
                                                         "dev_sudo": False}
            settings.switches["file_transfer"].set_active(True)
            settings.advanced.popup()
            spin()
            assert settings.advanced.get_popover().get_visible()
            settings.advanced.popdown()
            spin()
            settings.gpu.set_selected(settings.gpu_ids.index("software"))
            assert settings.read_form()["graphics"] == dict(gpu="auto", acceleration=False)
            settings.gpu.set_selected(settings.gpu_ids.index(gpu["id"]))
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
            assert "4 → 5" in dialog.get_body() and window.machine in dialog.get_heading()
            dialog.emit("response", "yes")
            assert command.call_args.args[0] == ["config", "apply"]
            dialog.force_close()
            spin()
            yaml = open_sheet(YamlEditor)
            draft = config.load()
            draft["security"]["dev_sudo"] = True
            yaml.editor.get_buffer().set_text(config.dumps(draft))
            yaml.submit()
            assert yaml.error.get_visible()
            assert not config.load()["security"]["dev_sudo"]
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
            audit("SharedFolder", edit)
            assert edit.get_title() == _("Shared folder")
            edit.buttons.get_first_child().emit("clicked")
            assert edit.error.get_visible()
            source = Path(root) / "partage"
            source.mkdir()
            edit.source.set_text(str(source))
            assert edit.target.get_text() == "~/partage"
            assert not edit.cover.get_active() and not edit.writable.get_active()
            edit.target.set_text("~/work/clients")
            edit.source.set_text(str(source / "other"))
            edit.source.set_text(str(source))
            assert edit.target.get_text() == "~/work/clients"
            edit.buttons.get_first_child().emit("clicked")
            assert shares.shares == [{"source": str(source), "target": "~/work/clients", "readonly": True}]
            spin()
            shares.edit(None)
            spin()
            edit = window.get_visible_dialog()
            private = Path(root) / ".ssh"
            private.mkdir(exist_ok=True)
            edit.source.set_text(str(private))
            assert edit.target.get_text() == "~/.ssh"
            edit.cover.set_active(True)
            edit.buttons.get_first_child().emit("clicked")
            assert shares.shares[-1] == dict(source=str(private), target="~/.ssh", allow_nonempty=True, readonly=True)
            spin()
            shares.edit(1)
            spin()
            edit = window.get_visible_dialog()
            assert edit.cover.get_active()
            edit.target.set_text("/mnt/work/keys")
            edit.cover.set_active(False)
            edit.buttons.get_first_child().emit("clicked")
            assert shares.shares[-1] == dict(source=str(private), target="/mnt/work/keys", readonly=True)
            shares.submit()
            spin()
            assert "shared_folders" in window.changes
            for _attempt in range(2):
                window.choose.popup()
                spin()
                assert window.choose.get_popover()
                window.choose.popdown()
                spin()
                assert window.choose.get_popover() is None

            assert window.add_machine.get_tooltip_text() == ("Nouvelle machine" if fr else "New machine")
            previous = config.active_name()
            window.choose.popup()
            spin()
            add = window.choose.get_popover().get_child().get_last_child()
            assert add.get_child().get_label() == _("New machine…")
            add.emit("clicked")
            spin()
            creation = window.get_visible_dialog()
            assert isinstance(creation, NewMachine) and config.active_name() == previous
            creation.force_close()
            spin()
            create = open_sheet(NewMachine)
            assert all(w.get_active() for w in create.switches.values())
            assert not create.dev_sudo.get_active()
            create.switches["clipboard"].set_active(False)
            assert create.get_title() == ("Nouvelle machine" if fr else "New machine")
            assert all(field.get_active() for field in create.agents.values())
            assert create.agents["codex"].get_label() == "Codex CLI"
            assert "ChatGPT" in create.agents["chatgpt"].get_label()
            assert create.agents["claude-desktop"].get_label() == "Claude Desktop"
            assert create.agents["antigravity-app"].get_label() == "Antigravity App"
            create.name.set_text("test-gnome")
            create.toggles[config.CLI_AGENTS].emit("clicked")
            assert all(create.agents[key].get_active() for key in config.DESKTOP_APPS)
            create.toggles[config.DESKTOP_APPS].emit("clicked")
            assert not any(field.get_active() for field in create.agents.values())
            create.toggles[config.CLI_AGENTS].emit("clicked")
            assert not any(create.agents[key].get_active() for key in config.DESKTOP_APPS)
            create.toggles[config.DESKTOP_APPS].emit("clicked")
            assert all(field.get_active() for field in create.agents.values())
            create.agents["claude"].set_active(False)
            create.agents["chatgpt"].set_active(False)
            create.agents["gemini"].set_active(False)
            create.agents["opencode"].set_active(False)
            create.hardware.set_expanded(True)
            assert create.resources["cpu"].get_value() == 4
            assert create.resources["memory"].get_value() == 8
            create.resources["cpu"].set_value(6)
            create.gpu.set_selected(create.gpu_ids.index("software"))
            assert create.draft()["graphics"] == dict(gpu="auto", acceleration=False)
            create.gpu.set_selected(1)
            create.period.set_selected(1)
            assert "6 vCPU" in create.hardware.get_subtitle()
            spin()
            create.dev_sudo.set_active(True)
            live.clear()
            live["state"] = "missing"
            create.save()
            spin()
            assert config.active_name() == "test-gnome"
            assert window.machine == "test-gnome"
            saved = config.load("test-gnome")
            assert saved["security"] == {"clipboard": False, "file_transfer": True, "dev_sudo": True}
            assert {key for key, active in saved["agents"].items() if active} == {
                "codex", "claude-desktop", "vibe", "antigravity-app"}
            assert saved["resources"] == dict(cpu=6, memory=8, disk=40)
            assert saved["graphics"]["gpu"] == "power-save"
            assert saved["updates"] == dict(enabled=True, channel="daily")
            assert window.status == "missing"
            assert not window.terminal.get_visible()
            assert window.desktop.get_sensitive()
            assert window.desktop.get_label().startswith("Créer" if fr else "Create")
            window.desktop.emit("clicked")
            dialog = window.get_visible_dialog()
            assert ("40 Gio" if fr else "40 GiB") in dialog.get_body()
            assert "Mistral Vibe" in dialog.get_body() and "Claude Code" not in dialog.get_body()
            assert "Claude Desktop" in dialog.get_body() and "ChatGPT" not in dialog.get_body()
            assert "Antigravity App" in dialog.get_body() and "Antigravity CLI" not in dialog.get_body()
            assert "superpair" in dialog.get_body()
            assert dialog.get_response_appearance("yes") == ui.ResponseAppearance.DESTRUCTIVE
            dialog.emit("response", "yes")
            bootstrap = ["bootstrap", "--new-only"]
            assert command.call_args.args[0] == bootstrap
            dialog.force_close()
            spin()

            command.reset_mock()
            window.add_machine.emit("clicked")
            spin()
            create = window.get_visible_dialog()
            assert isinstance(create, NewMachine)
            create.name.set_text("test-gnome")
            create.review()
            assert create.error.get_visible()
            assert saved == config.load("test-gnome")
            create.name.set_text("empty")
            create.period.set_selected(0)
            for toggle in create.toggles.values():
                toggle.emit("clicked")
            create.review()
            spin()
            dialog = window.get_visible_dialog()
            assert _("No optional agents or apps") in dialog.get_body()
            dialog.emit("response", "no")
            dialog.force_close()
            spin()
            assert window.get_visible_dialog() == create
            assert not config.path("empty").exists()
            command.assert_not_called()
            create.review()
            spin()
            dialog = window.get_visible_dialog()
            dialog.emit("response", "yes")
            dialog.force_close()
            spin()
            assert command.call_args.args[0] == bootstrap
            assert window.machine == config.active_name() == "empty"
            assert not any(config.load("empty")["agents"].values())
            assert not config.load("empty")["updates"]["enabled"]
            assert saved == config.load("test-gnome")

            # A saved, uncreated VM has separate edit and selection buttons.
            assert window.rename.get_visible() and not window.name.get_visible()
            window.choose.popup()
            spin()
            assert window.choose.get_popover()
            window.choose.popdown()
            spin()
            window.rename.emit("clicked")
            dialog = window.get_visible_dialog()
            assert dialog.get_heading() == _("Rename machine")
            entry = dialog.get_extra_child()
            assert entry.get_text() == "empty" and not dialog.get_response_enabled("rename")
            for value in ("test-gnome", "bad.name", ""):
                entry.set_text(value)
                assert not dialog.get_response_enabled("rename")
                assert dialog.get_body() != _("Machine name")
            entry.set_text("lab")
            assert dialog.get_body() == _("Machine name")
            assert dialog.get_response_enabled("rename")
            command.reset_mock()
            click_response(dialog, "cancel")
            command.assert_not_called()
            window.rename.emit("clicked")
            dialog = window.get_visible_dialog()
            dialog.get_extra_child().set_text("lab")
            click_response(dialog, "rename")
            assert command.call_args.args[0] == ["rename", "lab"]
            with patch.object(provision, "virsh", return_value=""):
                provision.rename_draft("empty", "lab")
            command.call_args.kwargs["then"]()
            spin(300)
            assert window.machine == config.active_name() == window.draft_name.get_text() == "lab"
            assert not config.path("empty").exists()
            assert not any(config.load("lab")["agents"].values())
            window.recovery = "partial"
            window.paint()
            assert not window.rename.get_visible()

            # On a fresh install the main Create VM button also offers the agent choices.
            with patch.object(config, "BASE", Path(root) / "fresh"), patch.object(
                    workspace, "STATE", Path(root) / "fresh-state"):
                window.select(config.DEFAULT_NAME, persist=False)
                spin()
                assert not window.rename.get_visible()
                window.desktop.emit("clicked")
                spin()
                create = window.get_visible_dialog()
                assert isinstance(create, NewMachine)
                assert create.name.get_text() == config.FIRST_MACHINE
                assert create.draft() == config.from_template(name=config.FIRST_MACHINE)
                create.force_close()
                spin()
                assert not config.path().exists()
        window.close()
        with patch.object(config, "BASE", Path(root) / "first-run"), patch.object(
                workspace, "STATE", Path(root) / "first-state"):
            fresh = launcher.Window(app)
            fresh.present()
            spin(500)
            wizard = fresh.get_visible_dialog()
            assert isinstance(wizard, NewMachine)
            wizard.force_close()
            spin()
            fresh.reload()
            spin()
            assert not fresh.get_visible_dialog() and not config.path().exists()
            fresh.after_deletion()
            spin(500)
            wizard = fresh.get_visible_dialog()
            assert isinstance(wizard, NewMachine) and wizard.name.get_text() == "studio"
            wizard.force_close()
            spin()
            fresh.close()
        opened = []

        def close_app():
            for item in Gtk.Window.list_toplevels():
                if isinstance(item, launcher.Window) and item.get_visible():
                    opened.append(item.machine)
                    item.close()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(240, close_app)
        with patch.object(launcher, "APP_ID", "dev.superpair.SuperPair.TestCLI"):
            assert launcher.run("ai-workspace") == 0
        assert opened == ["ai-workspace"]
        print("GTK OK")


if __name__ == "__main__":
    check()
