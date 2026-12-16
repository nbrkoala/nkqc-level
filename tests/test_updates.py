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


if __name__ == "__main__":
    unittest.main()
