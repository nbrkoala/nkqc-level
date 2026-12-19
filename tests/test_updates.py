"""Testes do aviso de atualização (sem rede)."""

import json
import unittest
from unittest import mock

from nkqctone import updates


class VersionTests(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(updates.parse_version("v1.5.0"), (1, 5, 0))
        self.assertEqual(updates.parse_version("1.6"), (1, 6))
        self.assertEqual(updates.parse_version(""), (0,))

    def test_is_newer(self):
        self.assertTrue(updates.is_newer("v1.6.0", "1.5.0"))
        self.assertTrue(updates.is_newer("v1.5.1", "1.5.0"))
        self.assertFalse(updates.is_newer("v1.5.0", "1.5.0"))
        self.assertFalse(updates.is_newer("v1.4.9", "1.5.0"))


class ReleaseTests(unittest.TestCase):
    def _response(self, payload: dict):
        resposta = mock.MagicMock()
        resposta.read.return_value = json.dumps(payload).encode()
        resposta.__enter__ = lambda self: self
        resposta.__exit__ = lambda *args: False
        return resposta

    def test_latest_release_reads_the_api(self):
        dados = {
            "tag_name": "v1.6.0",
            "name": "NKQC Level 1.6.0",
            "body": "Suporta CorOS 4.2.0",
            "html_url": "https://github.com/x/y/releases/tag/v1.6.0",
        }
        with mock.patch.object(
            updates.urllib.request, "urlopen", return_value=self._response(dados)
        ) as open_:
            release = updates.latest_release()
        self.assertEqual(release["version"], "v1.6.0")
        self.assertIn("4.2.0", release["notes"])
        self.assertEqual(release["url"], dados["html_url"])
        request = open_.call_args[0][0]
        self.assertIn("releases/latest", request.full_url)

    def test_check_returns_only_when_newer(self):
        atual = updates.parse_version(updates.__version__)
        nova = "v" + ".".join(str(parte) for parte in (atual[0] + 1, 0, 0))
        dados = {"tag_name": nova, "name": "", "body": "", "html_url": ""}
        with mock.patch.object(
            updates.urllib.request, "urlopen", return_value=self._response(dados)
        ):
            self.assertIsNotNone(updates.check())
        dados = {"tag_name": "v0.0.1", "name": "", "body": "", "html_url": ""}
        with mock.patch.object(
            updates.urllib.request, "urlopen", return_value=self._response(dados)
        ):
            self.assertIsNone(updates.check())


class InstallerTests(unittest.TestCase):
    def test_installer_asset_is_the_setup_exe(self):
        release = {
            "assets": [
                {"name": "leia-me.txt", "url": "https://x/leia.txt", "size": 10},
                {"name": "NKQC-Level-Setup-1.7.1.exe", "url": "https://x/setup.exe", "size": 99},
            ]
        }
        anexo = updates.installer_asset(release)
        self.assertEqual(anexo["name"], "NKQC-Level-Setup-1.7.1.exe")
        self.assertIsNone(updates.installer_asset({"assets": []}))

    def test_download_writes_the_file_with_progress(self):
        import tempfile
        from pathlib import Path

        resposta = mock.MagicMock()
        resposta.headers = {"Content-Length": "10"}
        resposta.read.side_effect = [b"12345", b"67890", b""]
        resposta.__enter__ = lambda self: self
        resposta.__exit__ = lambda *args: False
        vistos = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            updates.urllib.request, "urlopen", return_value=resposta
        ):
            destino = updates.download(
                "https://x/setup.exe", Path(tmp) / "setup.exe", progresso=vistos.append
            )
            self.assertEqual(destino.read_bytes(), b"1234567890")
        self.assertEqual(vistos[-1], 100.0)

    def test_latest_release_reads_assets(self):
        dados = {
            "tag_name": "v9.9.9",
            "body": "",
            "html_url": "",
            "assets": [
                {
                    "name": "NKQC-Level-Setup-9.9.9.exe",
                    "browser_download_url": "https://x/setup.exe",
                    "size": 123,
                }
            ],
        }
        resposta = mock.MagicMock()
        resposta.read.return_value = json.dumps(dados).encode()
        resposta.__enter__ = lambda self: self
        resposta.__exit__ = lambda *args: False
        with mock.patch.object(updates.urllib.request, "urlopen", return_value=resposta):
            release = updates.latest_release()
        self.assertEqual(release["assets"][0]["name"], "NKQC-Level-Setup-9.9.9.exe")
        self.assertEqual(release["assets"][0]["size"], 123)


if __name__ == "__main__":
    unittest.main()
