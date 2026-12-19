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
        # Par estéreo: downmix mono padrão, sem filtro de canal.
        self.assertEqual(args[args.index("-ac") + 1], "1")
        self.assertNotIn("-af", args)
        self.assertEqual(args[-1], str(path))

    def test_record_stop_event_cancels_process(self):
        import threading
        from unittest import mock

        from nkqctone import capture

        stop = threading.Event()

        class FakeProc:
            returncode = None

            def poll(self):
                stop.set()
                return None

            def terminate(self):
                self.returncode = -15

            def kill(self):
                self.returncode = -9

            def wait(self, timeout=None):
                return self.returncode

            def communicate(self, timeout=None):
                return (b"", b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            capture.subprocess, "Popen", return_value=FakeProc()
        ) as popen, mock.patch.object(
            capture, "ffmpeg_candidates", return_value=[]
        ):
            path = Path(tmp) / "out.wav"
            with self.assertRaises(capture.RecordingCancelled):
                capture.record(
                    "ffmpeg",
                    "Quad Cortex (1+2) (Quad Cortex)",
                    4,
                    path,
                    stop_event=stop,
                )
        popen.assert_called_once()

    def test_output_options_cover_individual_and_stereo(self):
        from nkqctone import capture

        self.assertEqual(
            capture.OUTPUT_OPTIONS,
            ("1", "2", "1+2", "3", "4", "3+4", "5", "6", "5+6", "7", "8", "7+8"),
        )
        for number in range(1, 9):
            output = str(number)
            pair = capture.OUTPUT_PAIRS[(number - 1) // 2]
            self.assertEqual(capture.output_pair(output), pair)
            self.assertEqual(
                capture.output_device(output), f"Quad Cortex ({pair}) (Quad Cortex)"
            )
            # Ímpares = canal esquerdo (0), pares = canal direito (1).
            self.assertEqual(capture.output_channel(output), (number - 1) % 2)
        for pair in capture.OUTPUT_PAIRS:
            self.assertEqual(capture.output_pair(pair), pair)
            self.assertEqual(capture.output_channel(pair), None)
            self.assertEqual(
                capture.output_device(pair), f"Quad Cortex ({pair}) (Quad Cortex)"
            )
        with self.assertRaises(ValueError):
            capture.output_pair("9")

    def test_record_individual_channel_uses_pan_filter(self):
        from unittest import mock

        from nkqctone import capture

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            capture.subprocess, "run"
        ) as run:
            path = Path(tmp)
            capture.record(
                "ffmpeg", "Quad Cortex (3+4) (Quad Cortex)", 4, path / "l.wav", 0
            )
            args_left = run.call_args[0][0]
            capture.record(
                "ffmpeg", "Quad Cortex (3+4) (Quad Cortex)", 4, path / "r.wav", 1
            )
            args_right = run.call_args[0][0]
            with self.assertRaises(ValueError):
                capture.record("ffmpeg", "dev", 1, path / "x.wav", 2)
        self.assertEqual(args_left[args_left.index("-af") + 1], "pan=mono|c0=c0")
        self.assertNotIn("-ac", args_left)
        self.assertEqual(args_right[args_right.index("-af") + 1], "pan=mono|c0=c1")
        self.assertNotIn("-ac", args_right)
        self.assertEqual(capture.channel_filter(None), None)

    def test_ffmpeg_pan_extracts_individual_channels(self):
        from nkqctone import audio, capture

        ffmpeg = capture.find_ffmpeg()
        if not ffmpeg:
            self.skipTest("ffmpeg indisponível")
        source = "aevalsrc=0.5*sin(2*PI*440*t)|0.05*sin(2*PI*100*t):s=48000:d=0.5"
        with tempfile.TemporaryDirectory() as tmp:
            for channel, expected in ((0, -9.03), (1, -29.03)):
                out = Path(tmp) / f"c{channel}.wav"
                capture.subprocess.run(
                    [
                        ffmpeg, "-hide_banner", "-y", "-loglevel", "error",
                        "-f", "lavfi", "-i", source,
                        "-af", capture.channel_filter(channel),
                        "-ar", "48000", str(out),
                    ],
                    check=True,
                )
                samples, rate = audio.read_wav(out)
                self.assertEqual(rate, 48000)
                # Só o canal escolhido: o outro (25 dB mais baixo) não entra.
                self.assertAlmostEqual(
                    audio.dbfs(audio.rms(samples)), expected, delta=0.2
                )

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

    def test_live_command_streams_raw_pcm_and_applies_channel_filter(self):
        from nkqctone import capture

        cmd = capture.live_command("ffmpeg", "Quad Cortex (5+6) (Quad Cortex)", 1)
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertEqual(cmd[cmd.index("-f") + 1], "dshow")
        self.assertEqual(cmd[cmd.index("-i") + 1], "audio=Quad Cortex (5+6) (Quad Cortex)")
        self.assertEqual(cmd[cmd.index("-af") + 1], "pan=mono|c0=c1")
        self.assertEqual(cmd[cmd.index("-ar") + 1], "48000")
        self.assertEqual(cmd[cmd.index("s16le") - 1], "-f")
        self.assertEqual(cmd[-1], "pipe:1")
        stereo = capture.live_command("ffmpeg", "dev", None)
        self.assertNotIn("-af", stereo)
        self.assertEqual(stereo[stereo.index("-ac") + 1], "1")

    def test_pcm_levels_measures_mono_s16le(self):
        from nkqctone import capture

        self.assertIsNone(capture.pcm_levels(b""))
        raw = struct.pack("<4h", 16384, -16384, 16384, -16384)
        rms_db, peak_db = capture.pcm_levels(raw)
        self.assertAlmostEqual(rms_db, -6.02, delta=0.05)
        self.assertAlmostEqual(peak_db, -6.02, delta=0.05)

    def test_live_capture_streams_continuous_levels_and_records_segment(self):
        import threading
        import time
        from unittest import mock

        from nkqctone import capture

        chunk = struct.pack("<1024h", *([16384] * 1024))
        release = threading.Event()

        class FakeStream:
            def read(self, size):
                if release.wait(0.004):
                    return b""
                return chunk

            def close(self):
                release.set()

        class FakeProc:
            def __init__(self):
                self.returncode = None
                self.stdout = FakeStream()

            def poll(self):
                return self.returncode

            def terminate(self):
                self.returncode = -15
                self.stdout.close()

            def kill(self):
                self.returncode = -9
                self.stdout.close()

            def wait(self, timeout=None):
                return self.returncode

        posted = []
        received = threading.Event()

        def post(kind, payload):
            posted.append((kind, payload))
            if kind == "live":
                received.set()

        with mock.patch.object(capture.subprocess, "Popen", return_value=FakeProc()) as popen:
            live = capture.LiveCapture(
                "ffmpeg", "Quad Cortex (1+2) (Quad Cortex)", None, post, "1+2"
            )
            live.start()
            self.assertTrue(live.alive)
            self.assertTrue(received.wait(2.0), "o VU contínuo não recebeu níveis")
            _kind, (output, data) = posted[0]
            self.assertEqual(output, "1+2")
            self.assertAlmostEqual(data[0][0], -6.02, delta=0.1)
            self.assertAlmostEqual(data[1][1], -6.02, delta=0.1)
            self.assertTrue(live.matches("ffmpeg", "Quad Cortex (1+2) (Quad Cortex)", None))
            self.assertFalse(live.matches("ffmpeg", "outro", None))
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "segmento.wav"
                before = len(posted)
                result = live.record_segment(path, 0.05)
                self.assertEqual(result, path)
                self.assertTrue(path.is_file())
                with wave.open(str(path), "rb") as wav:
                    self.assertEqual(wav.getnchannels(), 1)
                    self.assertEqual(wav.getsampwidth(), 2)
                    self.assertEqual(wav.getframerate(), capture.LIVE_SAMPLE_RATE)
                    self.assertEqual(wav.getnframes(), int(round(0.05 * capture.LIVE_SAMPLE_RATE)))
                levels = measure(path)
                self.assertAlmostEqual(levels["rms_db"], -6.02, delta=0.2)
                # O monitor continua vivo e publicando depois do trecho.
                deadline = time.monotonic() + 1.0
                while len(posted) == before and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertGreater(len(posted), before)
                self.assertTrue(live.alive)
            live.close()
            self.assertFalse(live.alive)
        popen.assert_called()

    def test_live_capture_record_segment_cancels_and_cleans_file(self):
        import threading
        from unittest import mock

        from nkqctone import capture

        chunk = struct.pack("<1024h", *([16384] * 1024))
        release = threading.Event()

        class FakeStream:
            def read(self, size):
                if release.wait(0.02):
                    return b""
                return chunk

            def close(self):
                release.set()

        class FakeProc:
            returncode = None

            def __init__(self):
                self.stdout = FakeStream()

            def poll(self):
                return self.returncode

            def terminate(self):
                self.returncode = -15
                self.stdout.close()

            def kill(self):
                self.returncode = -9
                self.stdout.close()

            def wait(self, timeout=None):
                return self.returncode

        with mock.patch.object(capture.subprocess, "Popen", return_value=FakeProc()):
            live = capture.LiveCapture("ffmpeg", "dev", None, lambda *_a: None, "1+2")
            live.start()
            try:
                stop = threading.Event()
                stop.set()
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "cancelado.wav"
                    with self.assertRaises(capture.RecordingCancelled):
                        live.record_segment(path, 1.0, stop)
                    self.assertFalse(path.exists())
                self.assertTrue(live.alive)
            finally:
                live.close()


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
