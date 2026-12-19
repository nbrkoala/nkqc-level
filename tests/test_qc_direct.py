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

    def test_qc_mcp_version_requirement(self):
        self.assertEqual(qc_direct.MIN_QC_MCP_VERSION, "0.5.0")
        self.assertIn("0.5.0", qc_direct.install_hint())
        self.assertEqual(qc_direct._parse_version("0.5.0"), (0, 5, 0))
        self.assertGreaterEqual(
            qc_direct._parse_version("0.5.0"),
            qc_direct._parse_version(qc_direct.MIN_QC_MCP_VERSION),
        )
        self.assertLess(
            qc_direct._parse_version("0.4.0"),
            qc_direct._parse_version(qc_direct.MIN_QC_MCP_VERSION),
        )
        self.assertIsInstance(qc_direct.available(), bool)

    def test_frozen_build_trusts_bundled_qc_mcp_over_stale_metadata(self):
        """No exe, sobra de qc_mcp-0.4.0.dist-info não pode desativar o controle direto."""
        from unittest import mock

        class Stale:
            metadata = {"Name": "qc-mcp"}
            version = "0.4.0"

        with mock.patch.object(qc_direct, "_QC_MCP_CHECKED", False), mock.patch.object(
            qc_direct, "_QC_MCP_VERSION", None
        ), mock.patch.object(
            qc_direct.importlib.util, "find_spec", return_value=object()
        ), mock.patch.object(
            qc_direct.importlib.metadata, "distributions", return_value=[Stale()]
        ), mock.patch.object(qc_direct.importlib.metadata, "version", return_value="0.4.0"), mock.patch.object(
            qc_direct.sys, "frozen", True, create=True
        ):
            self.assertEqual(qc_direct.version(), qc_direct.MIN_QC_MCP_VERSION)
            self.assertTrue(qc_direct.available())

    def test_source_install_uses_highest_qc_mcp_metadata(self):
        from unittest import mock

        class Dist:
            def __init__(self, name, version):
                self.metadata = {"Name": name}
                self.version = version

        dists = [Dist("qc-mcp", "0.4.0"), Dist("qc_mcp", "0.5.0"), Dist("other", "9.9.9")]
        with mock.patch.object(qc_direct, "_QC_MCP_CHECKED", False), mock.patch.object(
            qc_direct, "_QC_MCP_VERSION", None
        ), mock.patch.object(
            qc_direct.importlib.util, "find_spec", return_value=object()
        ), mock.patch.object(
            qc_direct.importlib.metadata, "distributions", return_value=dists
        ), mock.patch.object(qc_direct.sys, "frozen", False, create=True):
            self.assertEqual(qc_direct.version(), "0.5.0")
            self.assertTrue(qc_direct.available())
        with mock.patch.object(qc_direct, "_QC_MCP_CHECKED", False), mock.patch.object(
            qc_direct, "_QC_MCP_VERSION", None
        ), mock.patch.object(
            qc_direct.importlib.util, "find_spec", return_value=object()
        ), mock.patch.object(
            qc_direct.importlib.metadata, "distributions", return_value=[dists[0]]
        ), mock.patch.object(qc_direct.sys, "frozen", False, create=True):
            self.assertEqual(qc_direct.version(), "0.4.0")
            self.assertFalse(qc_direct.available())
        with mock.patch.object(qc_direct, "_QC_MCP_CHECKED", False), mock.patch.object(
            qc_direct, "_QC_MCP_VERSION", None
        ), mock.patch.object(qc_direct.importlib.util, "find_spec", return_value=None):
            self.assertIsNone(qc_direct.version())
            self.assertFalse(qc_direct.available())

    def test_setlist_position_handles_pointer_variants(self):
        class PointerQC:
            def __init__(self, value):
                self.value = value

            def get_setlist_position(self):
                return self.value

        session = qc_direct.DirectQC()
        for value, expected in (
            (None, ""),
            ({}, ""),
            ({"folder_key": "My Presets", "position": 3}, "My Presets/3"),
            ({"downloads_key": "abc"}, "downloads/abc"),
            ({"plugin_key": "k"}, "plugin/k"),
        ):
            session._qc = PointerQC(value)
            self.assertEqual(session.setlist_position(), expected)

    def test_wait_scene_uses_await_scene(self):
        class AwaitQC:
            def __init__(self, result):
                self.result = result
                self.calls = []

            def _await_scene(self, index, timeout_s=4.0):
                self.calls.append((index, timeout_s))
                return self.result

        session = qc_direct.DirectQC()
        qc = AwaitQC(True)
        session._qc = qc
        self.assertTrue(session.wait_scene(3, timeout=1.5))
        self.assertEqual(qc.calls, [(3, 1.5)])
        session._qc = AwaitQC(False)
        self.assertFalse(session.wait_scene(2, timeout=1.5))

    def test_wait_scene_polls_current_scene_without_await(self):
        class SceneState:
            def __init__(self, scene):
                self.selected_scene = scene

            def HasField(self, name):
                return name == "selected_scene"

        class PollQC:
            def __init__(self, scenes):
                self.scenes = iter(scenes)

            def read_state(self, command, strict=False):
                return SceneState(next(self.scenes))

        session = qc_direct.DirectQC()
        session._qc = PollQC([0, 2, 2])
        self.assertTrue(session.wait_scene(2, timeout=1.0))
        session._qc = PollQC([0, 0, 0, 0])
        self.assertFalse(session.wait_scene(5, timeout=0.12))

    def test_apply_levels_updates_only_changed_scenes_when_assigned(self):
        from unittest import mock

        from qc_mcp import autolevel, catalog

        class ApplyQC(FakeQC):
            def __init__(self):
                super().__init__()
                self.assigned = []
                self.assign_calls = []

            def get_setlist_position(self):
                return {"folder_key": "My Presets", "position": 1}

            def set_param_scenes(self, row, column, param_index, values, expected=None):
                self.scene_params.append((row, column, param_index, list(values), expected))

            def set_assigned_param_scenes(self, row, column, param_index, changes, expected=None):
                self.assigned.append((row, column, param_index, dict(changes), expected))

            def assign_param_to_scenes(self, row, column, param_index, **kwargs):
                self.assign_calls.append((row, column, param_index))

        unity = catalog.to_norm(autolevel.GAIN_HASH, autolevel.GAIN_LEVEL, 0.0)
        target = catalog.to_norm(autolevel.GAIN_HASH, autolevel.GAIN_LEVEL, 3.0)
        values = [unity] * 8
        new_values = [target] + [unity] * 7
        session = qc_direct.DirectQC()
        qc = ApplyQC()
        session._qc = qc
        session.ensure_gain = lambda row, column: f"Gain em {row},{column}"
        with mock.patch.object(
            autolevel, "_trim_values", side_effect=[(True, values), (True, new_values)]
        ), mock.patch.object(qc_direct.time, "sleep", lambda *_: None):
            lines = session.apply_levels({0: 3.0}, row=0, column=2, absolute=True)
        self.assertEqual(len(qc.assigned), 1)
        row, col, idx, changes, expected = qc.assigned[0]
        self.assertEqual((row, col, idx), (0, 2, autolevel.GAIN_LEVEL))
        self.assertEqual(list(changes), [0])
        self.assertAlmostEqual(changes[0], target, places=6)
        self.assertEqual(expected, {"folder_key": "My Presets", "position": 1})
        self.assertEqual(qc.scene_params, [])
        self.assertIn("confirmada", lines[-2])

    def test_apply_levels_assigns_when_shared(self):
        from unittest import mock

        from qc_mcp import autolevel, catalog

        class ApplyQC(FakeQC):
            def get_setlist_position(self):
                return {"folder_key": "My Presets", "position": 1}

            def set_param_scenes(self, row, column, param_index, values, expected=None):
                self.scene_params.append((row, column, param_index, list(values), expected))

        unity = catalog.to_norm(autolevel.GAIN_HASH, autolevel.GAIN_LEVEL, 0.0)
        target = catalog.to_norm(autolevel.GAIN_HASH, autolevel.GAIN_LEVEL, 3.0)
        new_values = [target] + [unity] * 7
        session = qc_direct.DirectQC()
        qc = ApplyQC()
        session._qc = qc
        session.ensure_gain = lambda row, column: f"Gain em {row},{column}"
        with mock.patch.object(
            autolevel,
            "_trim_values",
            side_effect=[(False, [unity] * 8), (True, new_values)],
        ), mock.patch.object(qc_direct.time, "sleep", lambda *_: None):
            lines = session.apply_levels({0: 3.0}, row=0, column=2, absolute=True)
        self.assertEqual(len(qc.scene_params), 1)
        row, col, idx, values, expected = qc.scene_params[0]
        self.assertEqual((row, col, idx), (0, 2, autolevel.GAIN_LEVEL))
        self.assertEqual(values, new_values)
        self.assertEqual(expected, {"folder_key": "My Presets", "position": 1})
        self.assertIn("confirmada", lines[-2])

    def test_lane_output_ports_maps_stereo_and_individual_outputs(self):
        self.assertEqual(qc_direct.DirectQC.lane_output_ports("3"), (2, 6, 7, 20, 21, 22))
        self.assertEqual(qc_direct.DirectQC.lane_output_ports("3+4"), (2, 6, 7, 20, 21, 22))
        self.assertEqual(qc_direct.DirectQC.lane_output_ports("5"), (10, 11, 14))
        self.assertEqual(qc_direct.DirectQC.lane_output_ports("5+6"), (10, 11, 14))
        self.assertEqual(qc_direct.DirectQC.lane_output_ports("7"), (12, 13, 15))
        self.assertEqual(qc_direct.DirectQC.lane_output_ports("7+8"), (12, 13, 15))
        with self.assertRaises(qc_direct.DirectError):
            qc_direct.DirectQC.lane_output_ports("9")

    def _lane_session(self, chains, values):
        from types import SimpleNamespace

        class LaneQC(FakeQC):
            def __init__(self, lane_chains, lane_values):
                super().__init__()
                self.lane_chains = lane_chains
                self.lane_values = list(lane_values)
                self.lane_calls = []
                self.scene_assigned = False
                self.fail_readback = False

            def get_current_preset(self):
                return SimpleNamespace(chains=self.lane_chains)

            def get_setlist_position(self):
                return {"folder_key": "My Presets", "position": 1}

            def lane_volume_values(self, row):
                vals = list(self.lane_values)
                if self.fail_readback:
                    vals[0] = 0.0
                return self.scene_assigned, vals

            def set_lane_volume_scenes(self, row, changes, *, expected=None):
                self.lane_calls.append((row, dict(changes), expected))
                for scene, value in changes.items():
                    self.lane_values[scene] = value
                self.scene_assigned = True

        session = qc_direct.DirectQC()
        qc = LaneQC(chains, values)
        session._qc = qc
        return session, qc

    def test_apply_lane_levels_clamps_updates_scene_and_confirms_readback(self):
        from types import SimpleNamespace
        from unittest import mock

        from qc_mcp import autolevel, leveling

        chains = [
            SimpleNamespace(out_portid=1),
            SimpleNamespace(out_portid=14),
            SimpleNamespace(out_portid=10),
        ]
        initial = [leveling.norm_of(-10.0)] * 8
        session, qc = self._lane_session(chains, initial)
        session.ensure_gain = lambda *_a: self.fail("não deve criar/Exigir Gain")
        with mock.patch.object(
            autolevel, "measurement_rows", return_value=(0, 1)
        ), mock.patch.object(qc_direct.time, "sleep", lambda *_: None):
            lines = session.apply_lane_levels({0: 3.0, 2: -90.0}, output="5+6")
            self.assertEqual(len(qc.lane_calls), 1)
            row, changes, expected = qc.lane_calls[0]
            self.assertEqual(row, 1)
            self.assertEqual(set(changes), {0, 2})
            self.assertAlmostEqual(changes[0], leveling.norm_of(-7.0), places=6)
            self.assertAlmostEqual(changes[2], leveling.norm_of(-40.0), places=6)
            self.assertEqual(expected, {"folder_key": "My Presets", "position": 1})
            self.assertEqual(lines[-2], "Atribuição por cena: confirmada")
            self.assertTrue(any("limitado" in line for line in lines))

    def test_apply_lane_levels_rejects_ambiguous_or_missing_output_row(self):
        from types import SimpleNamespace
        from unittest import mock

        from qc_mcp import autolevel, leveling

        initial = [leveling.norm_of(-10.0)] * 8
        # Duas linhas alimentam 5+6 e a linha de saída do caminho (3) não é uma delas.
        chains = [SimpleNamespace(out_portid=14), SimpleNamespace(out_portid=10)]
        session, qc = self._lane_session(chains, initial)
        with mock.patch.object(
            autolevel, "measurement_rows", return_value=(0, 3)
        ), mock.patch.object(qc_direct.time, "sleep", lambda *_: None):
            with self.assertRaisesRegex(qc_direct.DirectError, "mais de uma linha"):
                session.apply_lane_levels({0: 1.0}, output="5+6")
        self.assertEqual(qc.lane_calls, [])

        session, qc = self._lane_session([SimpleNamespace(out_portid=1)], initial)
        with mock.patch.object(
            autolevel, "measurement_rows", return_value=(0, 0)
        ), mock.patch.object(qc_direct.time, "sleep", lambda *_: None):
            with self.assertRaisesRegex(qc_direct.DirectError, "não encontrei linha"):
                session.apply_lane_levels({0: 1.0}, output="5+6")
        self.assertEqual(qc.lane_calls, [])

    def test_apply_lane_levels_raises_when_readback_does_not_match(self):
        from types import SimpleNamespace
        from unittest import mock

        from qc_mcp import autolevel, leveling

        chains = [SimpleNamespace(out_portid=14)]
        initial = [leveling.norm_of(-10.0)] * 8
        session, qc = self._lane_session(chains, initial)

        def bad_set(row, changes, *, expected=None):
            qc.lane_calls.append((row, dict(changes), expected))
            qc.scene_assigned = True
            qc.fail_readback = True

        qc.set_lane_volume_scenes = bad_set
        with mock.patch.object(
            autolevel, "measurement_rows", return_value=(0, 0)
        ), mock.patch.object(qc_direct.time, "sleep", lambda *_: None):
            with self.assertRaisesRegex(qc_direct.DirectError, "não confirmou"):
                session.apply_lane_levels({0: 3.0}, output="5+6")
        self.assertEqual(len(qc.lane_calls), 1)

    def test_apply_lane_levels_without_connection_raises(self):
        with self.assertRaises(qc_direct.DirectError):
            qc_direct.DirectQC().apply_lane_levels({0: 1.0}, output="1+2")

    def test_close_without_connection_is_safe(self):
        qc_direct.DirectQC().close()

    def test_available_is_a_bool(self):
        self.assertIsInstance(qc_direct.available(), bool)


if __name__ == "__main__":
    unittest.main()
