"""Testes do cálculo de ganho por cena."""

import unittest

from nkqctone import level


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


if __name__ == "__main__":
    unittest.main()
