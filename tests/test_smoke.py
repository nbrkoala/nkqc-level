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


class CaptureTests(unittest.TestCase):
    def test_record_flushes_in_realtime_for_live_meter(self):
        from unittest import mock

        from nkqctone import capture

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            capture.subprocess, "run"
        ) as run:
            path = Path(tmp) / "out.wav"
            capture.record("ffmpeg", "Quad Cortex (1+2) (Quad Cortex)", 4, path)
        args = run.call_args[0][0]
        self.assertEqual(args[0], "ffmpeg")
        self.assertEqual(args[args.index("-t") + 1], "4")
        # buffer de 50 ms no dshow: o WAV cresce quase em tempo real para o VU
        self.assertEqual(args[args.index("-audio_buffer_size") + 1], "50")
        self.assertLess(
            args.index("-audio_buffer_size"), args.index("-i")
        )
        self.assertEqual(args[args.index("-flush_packets") + 1], "1")
        self.assertEqual(args[args.index("-avioflags") + 1], "direct")
        self.assertEqual(args[-1], str(path))

    def test_live_levels_reads_in_progress_wav(self):
        import struct

        from nkqctone import gui

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.wav"
            write_sine(path, freq=440, amp=0.5, seconds=0.5, sr=48000)
            raw = bytearray(path.read_bytes())
            data_idx = raw.index(b"data")
            # ffmpeg ainda não finalizou o cabeçalho: tamanho = 0xFFFFFFFF
            raw[data_idx + 4 : data_idx + 8] = struct.pack("<I", 0xFFFFFFFF)
            path.write_bytes(bytes(raw))
            levels = gui._live_levels(path)
        self.assertIsNotNone(levels)
        self.assertGreater(levels[0][0], -20.0)
        self.assertGreater(levels[0][1], -12.0)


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
