import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from nkqctone.level import measure, plan
from nkqctone.models import Catalog, CatalogModel


def write_sine(path, freq=440.0, amp=0.5, seconds=1.0, sr=44100):
    frames = int(seconds * sr)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(
            b"".join(
                struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * freq * i / sr)))
                for i in range(frames)
            )
        )


class LevelTests(unittest.TestCase):
    def test_delta(self):
        with tempfile.TemporaryDirectory() as tmp:
            loud = Path(tmp) / "a.wav"
            quiet = Path(tmp) / "b.wav"
            write_sine(loud, amp=0.5)
            write_sine(quiet, amp=0.25)
            rows = plan({"A": measure(loud), "B": measure(quiet)}, target_db=-18)
            by = {r["scene"]: r for r in rows}
            self.assertLess(by["A"]["delta_db"], by["B"]["delta_db"])
            self.assertAlmostEqual(by["A"]["delta_db"] - by["B"]["delta_db"], -6.0, delta=0.5)

    def test_ceiling_caps(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "hot.wav"
            write_sine(wav, amp=0.95)
            rows = plan({"A": measure(wav)}, target_db=-2, ceiling=-1)
            self.assertEqual(rows[0]["status"], "limitado pelo teto de pico")
            self.assertLessEqual(rows[0]["final_peak_db"], -1.0)

    def test_silence_guard(self):
        rows = plan(
            {"A": {"rms_db": -98.0, "peak_db": -84.0, "crest_db": 14.0, "file": "x.wav"}},
            target_db=-18,
        )
        self.assertIn("sem sinal", rows[0]["status"])
        self.assertEqual(rows[0]["delta_db"], 0.0)


class CatalogTests(unittest.TestCase):
    def test_add_pick_remove(self):
        cat = Catalog()
        cat.add(CatalogModel("Teste Amp", "amp", ["Gain"]))
        self.assertIsNotNone(cat.pick("amp", "teste"))
        self.assertTrue(cat.remove("Teste Amp"))
        self.assertIsNone(cat.pick("amp"))
        self.assertIsNone(cat.by_name("Teste Amp"))


if __name__ == "__main__":
    unittest.main()
