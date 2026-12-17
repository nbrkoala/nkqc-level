"""Testes do cálculo de ganho por cena."""

import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from nkqctone import audio, level


class SceneGainsTests(unittest.TestCase):
    def test_mid_reference_lowers_loud_and_raises_quiet(self):
        rows = [
            {"scene_letter": "A", "rms_db": -20.0, "peak_db": -8.0},
            {"scene_letter": "B", "rms_db": -14.0, "peak_db": -2.0},
        ]
        plano = level.scene_gains(rows)
        self.assertEqual(plano["anchor"], "B")
        self.assertEqual(plano["reference_db"], -17.0)
        self.assertAlmostEqual(plano["gains"]["A"], 3.0)
        self.assertAlmostEqual(plano["gains"]["B"], -3.0)
        self.assertEqual(plano["limited"], [])

    def test_loudest_reference_only_raises(self):
        rows = [
            {"scene_letter": "A", "rms_db": -20.0, "peak_db": -8.0},
            {"scene_letter": "B", "rms_db": -14.0, "peak_db": -2.0},
        ]
        plano = level.scene_gains(rows, anchor="loudest")
        self.assertAlmostEqual(plano["gains"]["A"], 6.0)
        self.assertAlmostEqual(plano["gains"]["B"], 0.0)

    def test_quietest_reference_only_lowers(self):
        rows = [
            {"scene_letter": "A", "rms_db": -20.0, "peak_db": -8.0},
            {"scene_letter": "B", "rms_db": -14.0, "peak_db": -2.0},
        ]
        plano = level.scene_gains(rows, anchor="quietest")
        self.assertAlmostEqual(plano["gains"]["A"], 0.0)
        self.assertAlmostEqual(plano["gains"]["B"], -6.0)

    def test_gain_is_limited_to_12_db(self):
        rows = [
            {"scene_letter": "A", "rms_db": -40.0, "peak_db": -30.0},
            {"scene_letter": "B", "rms_db": -10.0, "peak_db": -6.0},
        ]
        plano = level.scene_gains(rows, max_gain=12.0)
        for gain in plano["gains"].values():
            self.assertGreaterEqual(gain, -12.0)
            self.assertLessEqual(gain, 12.0)
        self.assertIn("A", plano["limited"])

    def test_peak_ceiling_limits_positive_gain(self):
        rows = [
            {"scene_letter": "A", "rms_db": -10.0, "peak_db": -8.0},
            {"scene_letter": "B", "rms_db": -30.0, "peak_db": -0.2},
        ]
        plano = level.scene_gains(rows, peak_limit=-0.6)
        # B precisa +10 dB para igualar A, mas o pico -0,2 só permite -0,4 dB.
        self.assertAlmostEqual(plano["gains"]["B"], -0.4)
        self.assertIn("B", plano["limited"])
        for letter, (_rms, peak) in plano["levels"].items():
            self.assertLessEqual(peak + plano["gains"][letter], -0.6 + 1e-6)

    def test_ignores_silence_and_duplicates(self):
        rows = [
            {"scene": "1+2 · A", "rms_db": -80.0, "peak_db": -70.0},
            {"scene": "1+2 · B", "rms_db": -12.0, "peak_db": -3.0},
            {"scene": "1+2 · B", "rms_db": -30.0, "peak_db": -20.0},
        ]
        plano = level.scene_gains(rows)
        self.assertEqual(list(plano["levels"]), ["B"])
        self.assertEqual(plano["gains"], {"B": 0.0})

    def test_without_signal(self):
        plano = level.scene_gains([{"scene": "A", "rms_db": -99.0, "peak_db": -90.0}])
        self.assertIsNone(plano["anchor"])
        self.assertEqual(plano["gains"], {})

    def test_true_peak_ceiling_limits_positive_gain(self):
        rows = [
            {"scene_letter": "A", "rms_db": -10.0, "peak_db": -8.0, "true_peak_db": -8.0},
            {"scene_letter": "B", "rms_db": -30.0, "peak_db": -3.0, "true_peak_db": -0.2},
        ]
        plano = level.scene_gains(rows, peak_limit=-0.6)
        self.assertAlmostEqual(plano["gains"]["B"], -0.4)
        self.assertIn("B", plano["limited"])


class TruePeakTests(unittest.TestCase):
    def test_true_peak_catches_inter_sample_peak(self):
        # Seno a fs/4 com fase de 45 graus: as amostras ficam em ±0,3536, mas o
        # pico real do sinal é 0,5 (entre as amostras).
        samples = [
            0.5 * math.sin(2 * math.pi * 0.25 * n + math.pi / 4) for n in range(4000)
        ]
        self.assertAlmostEqual(audio.peak(samples), 0.353553, places=3)
        self.assertAlmostEqual(audio.true_peak(samples), 0.5, delta=0.03)
        self.assertEqual(audio.true_peak([]), 0.0)

    def test_measure_reports_true_peak(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "isp.wav"
            rate = 44100
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(
                    b"".join(
                        struct.pack(
                            "<h",
                            int(0.5 * 32767 * math.sin(2 * math.pi * 0.25 * n + math.pi / 4)),
                        )
                        for n in range(rate // 2)
                    )
                )
            data = level.measure(str(path))
        self.assertIn("true_peak_db", data)
        self.assertIn("sample_peak_db", data)
        self.assertGreaterEqual(data["true_peak_db"], data["sample_peak_db"])
        self.assertAlmostEqual(data["sample_peak_db"], -9.03, delta=0.2)
        self.assertAlmostEqual(data["true_peak_db"], -6.02, delta=0.4)
        self.assertEqual(
            data["peak_db"], max(data["sample_peak_db"], data["true_peak_db"])
        )

    def test_plan_ceiling_uses_true_peak(self):
        rows = level.plan(
            {
                "A": {
                    "rms_db": -20.0,
                    "peak_db": -3.0,
                    "true_peak_db": -0.2,
                    "crest_db": 17.0,
                    "file": "x.wav",
                }
            },
            target_db=-2.0,
        )
        self.assertEqual(rows[0]["status"], "limitado pelo teto de pico")
        self.assertLessEqual(rows[0]["final_peak_db"], -1.0 + 1e-6)
        self.assertEqual(rows[0]["true_peak_db"], -0.2)


if __name__ == "__main__":
    unittest.main()
