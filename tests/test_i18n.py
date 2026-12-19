"""Testes de idioma e tema (i18n)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nkqctone import i18n


class I18nTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original = i18n.SETTINGS_PATH
        i18n.SETTINGS_PATH = Path(self.tmp.name) / "settings.json"
        i18n._override = None

    def tearDown(self):
        i18n.SETTINGS_PATH = self.original
        i18n._override = None
        self.tmp.cleanup()

    def test_english_is_the_default(self):
        self.assertEqual(i18n.DEFAULT_LANGUAGE, "en")

    def test_languages_come_from_the_json(self):
        idiomas = i18n.available()
        self.assertIn("en", idiomas)
        self.assertIn("pt-BR", idiomas)
        self.assertIn("es", idiomas)
        # qualquer idioma novo entra só pelo JSON
        self.assertGreaterEqual(len(idiomas), 3)

    def test_set_language_persists(self):
        i18n.set_language("pt-BR")
        self.assertEqual(i18n.current_language(), "pt-BR")
        salvo = json.loads(i18n.SETTINGS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(salvo["language"], "pt-BR")

    def test_tr_translates_and_falls_back_to_english(self):
        i18n.set_language("pt-BR")
        self.assertEqual(i18n.tr("Connect"), "Conectar")
        self.assertEqual(i18n.tr("Frase sem tradução"), "Frase sem tradução")

    def test_tr_formats_placeholders(self):
        i18n.set_language("pt-BR")
        texto = i18n.tr(
            "Gain target: row {row}, column {column} (empty)", row=1, column=2
        )
        self.assertIn("linha 1", texto)
        self.assertIn("coluna 2", texto)

    def test_unknown_language_is_ignored(self):
        i18n.set_language("xx-YY")
        self.assertNotEqual(i18n.current_language(), "xx-YY")

    def test_first_run_without_saved_language(self):
        self.assertTrue(i18n.first_run())
        i18n.set_language("en")
        self.assertFalse(i18n.first_run())

    def test_system_language_is_available(self):
        self.assertIn(i18n.system_language(), i18n.available())

    def test_all_ui_strings_have_pt_br_and_es_translations(self):
        import ast
        import string
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        keys = set()
        for path in (root / "nkqctone").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "tr"
                    and node.args
                ):
                    arg = node.args[0]
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        keys.add(arg.value)
        # Chaves passadas por variável na UI.
        keys.update(
            {
                "Output volume (-40 to +12 dB)",
                "Gain block",
                "Scene",
                "Level",
                "RMS",
                "Peak",
                "Adjustment",
            }
        )
        catalogs = json.loads(
            (root / "data" / "translations.json").read_text(encoding="utf-8")
        )
        formatter = string.Formatter()
        for lang in ("pt-BR", "es"):
            missing = sorted(key for key in keys if key not in catalogs[lang])
            self.assertEqual(missing, [], f"{lang} sem tradução")
            for key in keys:
                expected = [
                    field for _lit, field, _spec, _conv in formatter.parse(key) if field
                ]
                got = [
                    field
                    for _lit, field, _spec, _conv in formatter.parse(catalogs[lang][key])
                    if field
                ]
                self.assertEqual(got, expected, f"{lang}: placeholders de {key!r}")
        for key in (
            "Apply adjustments to",
            "Output volume (-40 to +12 dB)",
            "Gain block",
            "Output volume mode: no Gain block is needed.",
            "Applying adjustments to output volume...",
        ):
            for lang in ("pt-BR", "es"):
                self.assertNotEqual(catalogs[lang][key], key, f"{lang}: {key!r}")


class DataDirsTests(unittest.TestCase):
    def test_resource_dir_has_catalog(self):
        from nkqctone import util

        self.assertTrue((util.resource_dir() / "catalog.json").exists())

    def test_app_data_dir_when_frozen_goes_to_localappdata(self):
        import os
        import sys
        from unittest import mock

        from nkqctone import util

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            sys, "frozen", True, create=True
        ), mock.patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
            caminho = util.app_data_dir()
            self.assertEqual(caminho, Path(tmp) / "NKQC Level")
            self.assertTrue(caminho.is_dir())

    def test_app_data_dir_uses_env_override(self):
        import os
        from unittest import mock

        from nkqctone import util

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"NKQCTONE_DATA": tmp}
        ):
            self.assertEqual(util.app_data_dir(), Path(tmp))


class ThemeTests(unittest.TestCase):
    def test_windows_dark_mode_is_boolean(self):
        from nkqctone.gui import windows_dark_mode

        self.assertIsInstance(windows_dark_mode(), bool)


if __name__ == "__main__":
    unittest.main()
