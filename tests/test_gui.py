"""Testes da interface gráfica (uma aba: Nivelamento)."""

import unittest


def _make_app():
    try:
        import tkinter as tk
    except ImportError:  # pragma: no cover - ambiente sem tkinter
        return None, "tkinter indisponível"
    try:
        root = tk.Tk()
    except tk.TclError:  # pragma: no cover - sem display para tkinter
        return None, "sem display para tkinter"
    root.destroy()

    import tempfile
    from pathlib import Path
    from unittest import mock

    from nkqctone import gui, i18n

    # idioma já escolhido: não abre a janela da primeira abertura
    settings = Path(tempfile.gettempdir()) / "nkqc-test-settings.json"
    settings.write_text('{"language": "en"}', encoding="utf-8")
    with mock.patch.object(i18n, "SETTINGS_PATH", settings):
        app = gui.App()
    return app, None


class GuiSmokeTests(unittest.TestCase):
    def test_app_builds_with_only_the_leveling_tab(self):
        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            self.assertIn("NKQC Level", app.title())
            abas = [app.notebook.tab(tab, "text") for tab in app.notebook.tabs()]
            self.assertEqual(abas, ["Leveling"])
            self.assertEqual(set(app.scene_vars), set("ABCDEFGH"))
            self.assertEqual(len(app.outputs), len(app.port_combo.cget("values")))
            self.assertTrue(app.direct_canvas.find_all())
        finally:
            app.destroy()

    def test_menus_without_sidebar_and_minimum_window_size(self):
        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            # A barra lateral tinha itens que não abriam nada; foi removida.
            self.assertFalse(hasattr(app, "_nav_items"))
            self.assertNotIn("Catalog", app._menus)
            self.assertIn("File", app._menus)
            self.assertIn("Help", app._menus)
            self.assertEqual(app.minsize(), (1280, 760))
        finally:
            app.destroy()

    def test_palette_is_monochrome(self):
        from nkqctone import gui

        for name, value in gui.PALETTE.items():
            if value.startswith("#") and len(value) == 7:
                red, green, blue = (
                    int(value[1:3], 16),
                    int(value[3:5], 16),
                    int(value[5:7], 16),
                )
                self.assertTrue(
                    red == green == blue,
                    f"{name}={value} não é um tom de cinza",
                )

    def test_official_icon_assets_exist(self):
        from pathlib import Path

        assets = Path(__file__).resolve().parent.parent / "assets"
        for name in ("icon.svg", "icon.png", "icon.ico", "icon.icns"):
            self.assertTrue((assets / name).is_file(), f"falta assets/{name}")
        png = (assets / "icon.png").read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        width = int.from_bytes(png[16:20], "big")
        height = int.from_bytes(png[20:24], "big")
        self.assertEqual((width, height), (1024, 1024))

    def test_timer_format(self):
        from nkqctone import gui

        # Somente segundos, 2 dígitos, sem milissegundos (arredonda para cima).
        self.assertEqual(gui._fmt_timer(3.4), "04")
        self.assertEqual(gui._fmt_timer(3.0), "03")
        self.assertEqual(gui._fmt_timer(0.0), "00")
        self.assertEqual(gui._fmt_timer(65.25), "66")

    def test_taskbar_identity_constant(self):
        from nkqctone import gui

        self.assertEqual(gui.APP_USER_MODEL_ID, "nbrkoala.NKQCLevel")
        self.assertIsInstance(gui.set_app_user_model_id(), bool)

    def test_modal_popup_and_live_telemetry(self):
        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        from nkqctone import gui, i18n

        old = i18n._override
        i18n._override = "en"
        try:
            app._open_modal(["A", "B", "C", "D"])
            app.update()
            self.assertIsNotNone(app._modal)
            self.assertEqual(app._modal.winfo_width(), 440)
            self.assertFalse(hasattr(app, "_modal_queue_var"))
            self.assertEqual(app._modal_scene_var.get(), "SCENE A")
            app._modal_set_stage("recording", "B", 2, 4, 3.0)
            self.assertEqual(app._modal_scene_var.get(), "SCENE B")
            self.assertEqual(app._modal_timer_var.get(), "03")
            items_before = len(app._modal_vu_canvas.find_all())
            self.assertGreater(items_before, 0)
            app._handle_live({0: (-12.3, -3.2), 1: (-13.1, -4.0)})
            self.assertEqual(app._live_vars["out_l_rms"].get(), "-12.3")
            self.assertEqual(app._live_vars["in_r_peak"].get(), "-4.0")
            self.assertEqual(app._modal_rms_var.get(), "-12.3 dB")
            self.assertAlmostEqual(app._modal_vu_rms, -12.3)
            self.assertAlmostEqual(app._modal_vu_peak, -3.2)
            self.assertGreater(len(app._modal_vu_canvas.find_all()), items_before)
            # VU colorido: verde no nível normal, amarelo/vermelho em picos altos.
            colors = {
                app._modal_vu_canvas.itemcget(item, "fill")
                for item in app._modal_vu_canvas.find_all()
            }
            self.assertIn(gui.VU_GREEN, colors)
            app._handle_live({0: (-2.0, -0.4), 1: (-2.0, -0.4)})
            colors = {
                app._modal_vu_canvas.itemcget(item, "fill")
                for item in app._modal_vu_canvas.find_all()
            }
            self.assertIn(gui.VU_RED, colors)
            # O VU da tela principal acompanha a saída selecionada.
            self.assertEqual(app.level_output_var.get(), "1+2")
            self.assertAlmostEqual(app._monitor_rms, -2.0)
            self.assertEqual(app.monitor_peak_var.get(), "-0.4 dB")
            # Leitura de outra saída não mexe no VU principal.
            app._handle_live(("3+4", {0: (-30.0, -20.0), 1: (-30.0, -20.0)}))
            self.assertAlmostEqual(app._monitor_rms, -2.0)
            app._handle_live(("1+2", {0: (-25.0, -8.0), 1: (-25.0, -8.0)}))
            self.assertAlmostEqual(app._monitor_rms, -25.0)
            app._close_modal()
            self.assertIsNone(app._modal)
            self.assertIsNone(app._modal_overlay)
        finally:
            i18n._override = old
            app.destroy()

    def test_level_output_selection(self):
        from nkqctone import gui

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            self.assertEqual(
                list(app.level_output_combo.cget("values")), list(gui.OUTPUT_OPTIONS)
            )
            self.assertEqual(app.level_output_var.get(), "1+2")
            expected = {
                "1": ("1+2", 0),
                "2": ("1+2", 1),
                "3": ("3+4", 0),
                "4": ("3+4", 1),
                "5": ("5+6", 0),
                "6": ("5+6", 1),
                "7": ("7+8", 0),
                "8": ("7+8", 1),
                "1+2": ("1+2", None),
                "3+4": ("3+4", None),
                "5+6": ("5+6", None),
                "7+8": ("7+8", None),
            }
            for output, (pair, channel) in expected.items():
                app.level_output_var.set(output)
                label, device, got_channel = app._level_output()
                self.assertEqual(label, output)
                self.assertEqual(device, f"Quad Cortex ({pair}) (Quad Cortex)")
                self.assertEqual(got_channel, channel)
            app.level_output_var.set("5")
            app._on_level_output_change()
            self.assertIn("5", app.status_var.get())
            # O VU principal segue a saída individual escolhida e ignora as outras.
            app._handle_live(("5", {0: (-14.0, -3.0), 1: (-14.0, -3.0)}))
            self.assertAlmostEqual(app._monitor_rms, -14.0)
            self.assertEqual(app.monitor_peak_var.get(), "-3.0 dB")
            app._handle_live(("6", {0: (-30.0, -20.0), 1: (-30.0, -20.0)}))
            self.assertAlmostEqual(app._monitor_rms, -14.0)
            app._handle_live(("5+6", {0: (-30.0, -20.0), 1: (-30.0, -20.0)}))
            self.assertAlmostEqual(app._monitor_rms, -14.0)
            app._handle_live(("5", {0: (-22.0, -9.0), 1: (-22.0, -9.0)}))
            self.assertAlmostEqual(app._monitor_rms, -22.0)
        finally:
            app.destroy()

    def test_scene_table_follows_selected_individual_output(self):
        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            rows = [
                {"scene": "1+2 · A", "scene_letter": "A", "pair": "1+2", "rms_db": -10.0, "peak_db": -2.0},
                {"scene": "1+2 · B", "scene_letter": "B", "pair": "1+2", "rms_db": -10.0, "peak_db": -2.0},
                {"scene": "3 · A", "scene_letter": "A", "pair": "3", "rms_db": -20.0, "peak_db": -8.0},
                {"scene": "3 · B", "scene_letter": "B", "pair": "3", "rms_db": -14.0, "peak_db": -5.0},
            ]
            app.last_rows = rows
            app._update_scene_table(rows)
            app.level_output_var.set("3")
            app._on_level_output_change()
            self.assertEqual(app.scene_rms_vars["A"].get(), "-20.0")
            self.assertEqual(app.scene_rms_vars["B"].get(), "-14.0")
            self.assertEqual(app.scene_adj_vars["A"].get(), "+3.0 dB")
            self.assertEqual(app.scene_adj_vars["B"].get(), "-3.0 dB")
            self.assertEqual(app.scene_rms_vars["C"].get(), "—")
        finally:
            app.destroy()

    def test_apply_levels_uses_selected_individual_output(self):
        from unittest import mock

        from nkqctone import gui

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            class Direct:
                connected = True

                def __init__(self):
                    self.calls = []

                def apply_levels(self, deltas, row=None, column=None, absolute=False):
                    self.calls.append((deltas, row, column, absolute))
                    return ["ok"]

                def close(self):
                    pass

            direct = Direct()
            app.direct = direct
            app.direct_row_var.set(3)
            app.direct_col_var.set(3)
            app.last_rows = [
                {"scene": "1+2 · A", "scene_letter": "A", "pair": "1+2", "rms_db": -10.0, "peak_db": -4.0},
                {"scene": "1+2 · B", "scene_letter": "B", "pair": "1+2", "rms_db": -10.0, "peak_db": -4.0},
                {"scene": "3 · A", "scene_letter": "A", "pair": "3", "rms_db": -20.0, "peak_db": -8.0},
                {"scene": "3 · B", "scene_letter": "B", "pair": "3", "rms_db": -14.0, "peak_db": -5.0},
            ]
            app.level_output_var.set("3")
            with mock.patch.object(
                gui.messagebox, "askyesno", return_value=True
            ) as ask, mock.patch.object(
                app,
                "_run_direct",
                side_effect=lambda _label, action, _done: action(),
            ):
                app._direct_apply_levels()
            self.assertEqual(direct.calls, [({0: 3.0, 1: -3.0}, 3, 3, True)])
            self.assertIn("3", ask.call_args[0][1])
        finally:
            app.destroy()

    def test_scene_table_shows_ref_and_gains(self):
        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            rows = [
                {"scene": "1+2 · A", "scene_letter": "A", "pair": "1+2", "rms_db": -18.0, "peak_db": -6.0},
                {"scene": "1+2 · B", "scene_letter": "B", "pair": "1+2", "rms_db": -14.0, "peak_db": -2.0},
                {"scene": "1+2 · C", "scene_letter": "C", "pair": "1+2", "rms_db": -22.0, "peak_db": -10.0},
            ]
            app._update_scene_table(rows)
            self.assertEqual(app.scene_adj_vars["A"].get(), "Ref")
            self.assertEqual(app.scene_adj_vars["B"].get(), "-4.0 dB")
            self.assertEqual(app.scene_adj_vars["C"].get(), "+4.0 dB")
            self.assertEqual(app.scene_rms_vars["A"].get(), "-18.0")
            self.assertTrue(app._scene_bars["A"].find_all())
            self.assertEqual(app.scene_rms_vars["D"].get(), "—")
        finally:
            app.destroy()

    def test_cleanup_removes_audio_but_keeps_other_files(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from nkqctone import gui

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "out"
                out.mkdir()
                (out / "sessao-2026-a.wav").write_bytes(b"x")
                (out / "sinal-teste.wav").write_bytes(b"x")
                (out / "minha-musica.wav").write_bytes(b"x")
                (out / "relatorio.html").write_text("x", encoding="utf-8")
                work = Path(tmp) / "nkqctone-listen"
                work.mkdir()
                (work / "baixado.wav").write_bytes(b"x")
                app.out_var.set(str(out))
                with mock.patch.object(gui.tempfile, "gettempdir", return_value=tmp):
                    app._cleanup_audio_files()
                self.assertFalse((out / "sessao-2026-a.wav").exists())
                self.assertFalse((out / "sinal-teste.wav").exists())
                self.assertTrue((out / "minha-musica.wav").exists())
                self.assertTrue((out / "relatorio.html").exists())
                self.assertFalse(work.exists())
        finally:
            app.destroy()


class SceneSelectionTests(unittest.TestCase):
    def test_prefers_usb_hid_when_connected(self):
        from nkqctone import gui

        class Direct:
            connected = True

            def __init__(self):
                self.calls = []

            def set_scene(self, index):
                self.calls.append(index)

        class Controller:
            def __init__(self):
                self.calls = []

            def scene(self, letter):
                self.calls.append(letter)
                return 0

        direct, controller = Direct(), Controller()
        logs = []
        gui._select_scene(direct, controller, "C", logs.append)
        self.assertEqual(direct.calls, [2])
        self.assertEqual(controller.calls, [])
        self.assertTrue(any("USB-HID" in line for line in logs))

    def test_falls_back_to_midi_when_usb_fails(self):
        from nkqctone import gui

        class Direct:
            connected = True

            def __init__(self):
                self.waited = []

            def set_scene(self, index):
                raise RuntimeError("usb falhou")

            def wait_scene(self, index, timeout=3.0):
                self.waited.append((index, timeout))
                return True

        class Controller:
            def __init__(self):
                self.calls = []

            def scene(self, letter):
                self.calls.append(letter)
                return 2

        direct, controller = Direct(), Controller()
        gui._select_scene(direct, controller, "C")
        self.assertEqual(controller.calls, ["C"])
        self.assertEqual(direct.waited, [(2, 3.0)])

    def test_midi_works_without_direct_and_errors_without_anything(self):
        from nkqctone import gui

        class Controller:
            def __init__(self):
                self.calls = []

            def scene(self, letter):
                self.calls.append(letter)
                return 1

        controller = Controller()
        gui._select_scene(None, controller, "B")
        self.assertEqual(controller.calls, ["B"])
        with self.assertRaises(RuntimeError):
            gui._select_scene(None, None, "B")

    def test_unconfirmed_scene_raises(self):
        from nkqctone import gui

        class Direct:
            connected = True

            def set_scene(self, index):
                raise RuntimeError("usb falhou")

            def wait_scene(self, index, timeout=3.0):
                return False

        class Controller:
            def scene(self, letter):
                return 0

        with self.assertRaises(RuntimeError):
            gui._select_scene(Direct(), Controller(), "A")


class AutoConnectTests(unittest.TestCase):
    class FakeDirect:
        connected = True

        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    def test_connect_success_assigns_direct_and_starts_watch(self):
        from unittest import mock

        from nkqctone import i18n

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            fake = self.FakeDirect()
            calls = []
            app._connect_silent = True
            with mock.patch.object(
                app, "_direct_refresh", side_effect=lambda: calls.append("refresh")
            ), mock.patch.object(
                app, "_start_watch", side_effect=lambda: calls.append("watch")
            ):
                app._handle("direct_connect", (fake, None))
            self.assertIs(app.direct, fake)
            self.assertEqual(calls, ["refresh", "watch"])
            self.assertEqual(
                app.direct_toggle_btn.cget("text"), i18n.tr("Disconnect")
            )
            self.assertEqual(
                app.direct_status_var.get(), i18n.tr("Connected to Quad Cortex.")
            )
        finally:
            app.destroy()

    def test_silent_failure_keeps_waiting_and_clears_pending_start(self):
        from unittest import mock

        from nkqctone import i18n

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            app._connect_silent = True
            app._pending_start = True
            seen = []
            with mock.patch.object(
                app, "start_session", side_effect=lambda from_pending=False: seen.append(from_pending)
            ), mock.patch("nkqctone.gui.messagebox.showerror") as error:
                app._handle("direct_connect", (None, RuntimeError("sem QC")))
            self.assertFalse(app._pending_start)
            self.assertEqual(seen, [True])
            error.assert_not_called()
            self.assertEqual(
                app.direct_status_var.get(),
                i18n.tr("Looking for Quad Cortex on USB..."),
            )
        finally:
            app.destroy()

    def test_manual_connect_failure_shows_error(self):
        from unittest import mock

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            app._connect_silent = False
            with mock.patch("nkqctone.gui.messagebox.showerror") as error:
                app._handle("direct_connect", (None, RuntimeError("falhou")))
            error.assert_called_once()
            self.assertIsNone(app.direct)
        finally:
            app.destroy()

    def test_direct_lost_resets_connection_for_reconnect(self):
        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            fake = self.FakeDirect()
            app.direct = fake
            app._pending_start = True
            app._handle("direct_lost", fake)
            self.assertIsNone(app.direct)
            self.assertTrue(fake.closed)
            self.assertFalse(app._pending_start)
            self.assertEqual(app.direct_row_var.get(), -1)
            self.assertEqual(app.direct_col_var.get(), -1)
        finally:
            app.destroy()

    def test_auto_connect_tick_retries_until_connected(self):
        from unittest import mock

        from nkqctone import gui

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            scheduled = []
            with mock.patch.object(
                gui.qc_direct, "available", return_value=True
            ), mock.patch.object(app, "_direct_connect") as connect, mock.patch.object(
                app, "winfo_exists", return_value=True
            ), mock.patch.object(
                app, "after", side_effect=lambda ms, fn=None: scheduled.append((ms, fn))
            ):
                app.direct = None
                app.direct_busy = False
                app.busy = False
                app._auto_connect = True
                app._auto_connect_tick()
                self.assertEqual(connect.call_count, 1)
                self.assertEqual(connect.call_args.kwargs, {"silent": True, "background": True})
                self.assertEqual(scheduled[-1][0], 1500)

                connect.reset_mock()
                app.direct_busy = True
                app._auto_connect_tick()
                self.assertEqual(connect.call_count, 0)

                app.direct_busy = False
                app.busy = True
                app._auto_connect_tick()
                self.assertEqual(connect.call_count, 0)

                app.busy = False
                app._auto_connect = False
                app._auto_connect_tick()
                self.assertEqual(connect.call_count, 0)
                # Mesmo sem conectar, o vigia continua agendado.
                self.assertEqual(len(scheduled), 4)
        finally:
            app.destroy()

    def test_pending_start_runs_after_connection_data_loads(self):
        from unittest import mock

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            app._pending_start = True
            started = []

            def run_after(_ms, fn=None):
                if fn is not None:
                    fn()

            with mock.patch.object(
                app,
                "start_session",
                side_effect=lambda from_pending=False: started.append(from_pending),
            ), mock.patch.object(app, "after", side_effect=run_after):
                app._direct_show(
                    {
                        "info": {"firmware": "4.2.0", "device": "QC", "name": "Teste"},
                        "preset": "Blind_1",
                        "scene": 0,
                        "chains": [],
                        "blocks": [],
                        "gain_target": None,
                    }
                )
            self.assertFalse(app._pending_start)
            self.assertEqual(started, [True])
        finally:
            app.destroy()

    def test_start_session_requests_auto_connect_when_disconnected(self):
        from unittest import mock

        from nkqctone import gui

        app, reason = _make_app()
        if app is None:
            self.skipTest(reason)
        try:
            app.direct = None
            calls = []
            with mock.patch.object(
                gui.qc_direct, "available", return_value=True
            ), mock.patch.object(
                app,
                "_direct_connect",
                side_effect=lambda silent=False, background=False: calls.append(
                    (silent, background)
                ),
            ):
                app.start_session()
            self.assertTrue(app._pending_start)
            self.assertEqual(calls, [(True, True)])
            self.assertFalse(app.busy)
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
