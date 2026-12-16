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


if __name__ == "__main__":
    unittest.main()
