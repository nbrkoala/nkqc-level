"""Testes do controle direto do QC (sem hardware)."""

import unittest
from types import SimpleNamespace

from nkqctone import qc_direct


class FakeQC:
    def __init__(self):
        self.added = []
        self.scene_params = []
        self.bypass = []
        self.labels = []
        self.routing = []
        self.confirmed = None
        self.cleared = False
        self.live = SimpleNamespace(
            chains=[SimpleNamespace(models=[SimpleNamespace(hash=0)]) for _ in range(4)]
        )

    def get_current_preset(self):
        return self.live

    def clear_grid(self):
        self.cleared = True

    def add_block(self, block_hash, row=0, column=0, wait_echo_ms=800, params=None):
        self.added.append((block_hash, row, column))

    def set_param_scenes(self, row, column, param_index, values, expected=None):
        self.scene_params.append((row, column, param_index, list(values)))

    def set_block_bypass(self, row, column, bypassed=True, scenes=None, bypass_param=None):
        self.bypass.append((row, column, list(scenes or [])))

    def set_routing(self, row, in_portid=None, out_portid=None):
        self.routing.append((row, in_portid, out_portid))

    def set_scene_label(self, index, label):
        self.labels.append((index, label))

    def confirm_scene(self, scene):
        self.confirmed = scene


def tone(*blocks):
    return {"blocks": [b for b in blocks]}


def bloco(categoria, modelo, **params):
    return {
        "category": categoria,
        "model": modelo,
        "params": [(nome, valor) for nome, valor in params.items()],
    }


class BuildScenesTests(unittest.TestCase):
    def setUp(self):
        self.session = qc_direct.DirectQC()
        self.fake = FakeQC()
        self.session._qc = self.fake

    def test_device_hash_finds_newest_model(self):
        self.assertGreater(qc_direct.DirectQC.device_hash("Green 808"), 0)
        with self.assertRaises(qc_direct.DirectError):
            qc_direct.DirectQC.device_hash("Modelo Que Não Existe")

    def test_is_blank(self):
        self.assertTrue(self.session.is_blank())
        self.fake.live.chains[0].models[0].hash = 27
        self.assertFalse(self.session.is_blank())

    def test_builds_blocks_and_scenes(self):
        linhas = self.session.build_scenes(
            [
                tone(bloco("drive", "Green 808", OVERDRIVE=6, TONE=5, LEVEL=5)),
                tone(bloco("drive", "Green 808", OVERDRIVE=2, TONE=7, LEVEL=8)),
            ],
            ["1 heavy", "2 clean"],
        )
        self.assertTrue(self.fake.cleared)
        self.assertEqual(len(self.fake.added), 1)
        self.assertEqual(self.fake.added[0][1:], (0, 0))
        self.assertEqual(self.fake.labels, [(0, "1 heavy"), (1, "2 clean")])
        self.assertEqual(self.fake.confirmed, 0)
        # um set_param_scenes por parâmetro, com 8 valores (cena A/B preenchidas)
        self.assertTrue(self.fake.scene_params)
        for _row, _col, _index, valores in self.fake.scene_params:
            self.assertEqual(len(valores), 8)
        self.assertIn("Cena A: 1 heavy", linhas)

    def test_missing_block_is_bypassed_in_that_scene(self):
        self.session.build_scenes(
            [
                tone(
                    bloco("drive", "Green 808", OVERDRIVE=6, TONE=5, LEVEL=5),
                    bloco("reverb", "Plate"),
                ),
                tone(bloco("drive", "Green 808", OVERDRIVE=2, TONE=7, LEVEL=8)),
            ],
            ["a", "b"],
        )
        reverb = next(
            row for row, _col, cenas in self.fake.bypass if cenas and cenas[1]
        )
        cenas = next(cenas for row_, _col, cenas in self.fake.bypass if row_ == reverb)
        self.assertFalse(cenas[0])
        self.assertTrue(cenas[1])

    def test_each_scene_gets_its_own_model(self):
        self.session.build_scenes(
            [
                tone(bloco("amp", "US Prince", VOLUME=3)),
                tone(bloco("amp", "PV-505 Lead", GAIN=7)),
            ],
            ["1 clean", "2 metal"],
        )
        # dois amps distintos, cada cena com um ativo e o outro em bypass
        self.assertEqual(len(self.fake.added), 2)
        cenas = {row_col: lista for row_col, _c, lista in [
            ((row, col), None, lista) for row, col, lista in self.fake.bypass
        ]}
        self.assertEqual(len(cenas), 2)
        for lista in cenas.values():
            self.assertEqual(lista[:2].count(False), 1)
            self.assertEqual(lista[:2].count(True), 1)

    def test_param_names_match_with_aliases(self):
        # "Drive" deve casar com o parâmetro OVERDRIVE do Green 808
        self.session.build_scenes(
            [tone(bloco("drive", "Green 808", Drive=6))], ["1"]
        )
        indices = {index for _r, _c, index, _v in self.fake.scene_params}
        self.assertIn(0, indices)  # OVERDRIVE é o parâmetro 0

    def test_skips_second_row_when_distributing(self):
        modelos = [
            "US Prince", "PV-505 Lead", "Brit 2203", "Solo 100 Lead",
            "Rols Jazz CH120", "Watt D103 Normal", "CA Duo Ch3 Modern",
            "Bogna Uber Lead", "Green 808",
        ]
        # 9 modelos distintos em 8 cenas (o QC aceita no máximo 8 cenas).
        tones = [tone(bloco("amp", modelos[0]), bloco("amp", modelos[1]))] + [
            tone(bloco("amp", nome)) for nome in modelos[2:]
        ]
        self.session.build_scenes(tones, ["a"])
        linhas = [row for _hash, row, _col in self.fake.added]
        # 8 blocos na linha 1 e o 9º na linha 3 (índice 2), pulando a linha 2
        self.assertEqual(len(linhas), 9)
        self.assertEqual(linhas[:8], [0] * 8)
        self.assertEqual(linhas[8], 2)
        self.assertNotIn(1, linhas)
        self.assertIn((0, None, 16), self.fake.routing)  # linha 1 → linha 3
        self.assertIn((2, None, 19), self.fake.routing)  # linha 3 → saída principal

    def test_db_params_are_mapped_from_unity(self):
        db = {"min": "-60", "max": "12", "units": "dB"}
        self.assertEqual(qc_direct.DirectQC._display_value(db, 5), 0.0)
        self.assertEqual(qc_direct.DirectQC._display_value(db, 10), 7.5)
        self.assertEqual(qc_direct.DirectQC._display_value(db, 0), -7.5)
        self.assertEqual(
            qc_direct.DirectQC._display_value({"min": "0", "max": "10", "units": ""}, 8), 8
        )

    def test_cab_level_is_forced_to_zero(self):
        from qc_mcp import catalog

        self.session.build_scenes(
            [tone(bloco("cab", "412 CA Stand OS A V30 01 (M)", Level=9))], ["a"]
        )
        block_hash = self.fake.added[0][0]
        meta = catalog.lookup(block_hash) or {}
        indice = next(
            i
            for i, param in enumerate(meta.get("params", []))
            if str(param.get("name", "")).lower() == "level"
        )
        valores = next(
            lista for _r, _c, index, lista in self.fake.scene_params if index == indice
        )
        self.assertEqual(len(set(valores)), 1)
        self.assertAlmostEqual(
            float(catalog.to_display(block_hash, indice, valores[0])), 0.0, places=2
        )
        # cortes de PA na caixa: HPF 90 Hz e LPF 8000 Hz
        for nome, alvo in (("hpf", 90.0), ("lpf", 8000.0)):
            indice = next(
                i
                for i, param in enumerate(meta.get("params", []))
                if str(param.get("name", "")).lower() == nome
            )
            lista = next(
                valores
                for _r, _c, index, valores in self.fake.scene_params
                if index == indice
            )
            self.assertAlmostEqual(
                float(catalog.to_display(block_hash, indice, lista[0])),
                alvo,
                delta=alvo * 0.02,
            )

    def test_refuses_non_blank_preset(self):
        self.fake.live.chains[2].models[0].hash = 27
        with self.assertRaises(qc_direct.DirectError):
            self.session.build_scenes(
                [tone(bloco("drive", "Green 808"))], ["a"]
            )


class DirectTests(unittest.TestCase):
    def test_install_hint_names_the_package(self):
        self.assertIn("qc-mcp", qc_direct.install_hint())

    def test_not_connected_raises(self):
        session = qc_direct.DirectQC()
        self.assertFalse(session.connected)
        with self.assertRaises(qc_direct.DirectError):
            session.preset_name()
        with self.assertRaises(qc_direct.DirectError):
            session.set_scene(0)

    def test_apply_levels_without_connection_raises(self):
        with self.assertRaises(qc_direct.DirectError):
            qc_direct.DirectQC().apply_levels({0: 1.0})

    def test_close_without_connection_is_safe(self):
        qc_direct.DirectQC().close()

    def test_available_is_a_bool(self):
        self.assertIsInstance(qc_direct.available(), bool)


if __name__ == "__main__":
    unittest.main()
