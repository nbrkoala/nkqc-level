import unittest
from unittest import mock

from nkqctone import midi
from nkqctone.session import run_session


class Recorder:
    """Backend de mentira: guarda as mensagens em vez de abrir a winmm."""

    def __init__(self):
        self.sent = []
        self.opened = 0
        self.closed = 0

    def open(self):
        self.opened += 1

    def send(self, status, data1=0, data2=0):
        self.sent.append((status, data1, data2))

    def close(self):
        self.closed += 1


class MessageTests(unittest.TestCase):
    def test_scene_values(self):
        for index, letter in enumerate("ABCDEFGH"):
            with self.subTest(letter=letter):
                self.assertEqual(midi.scene_value(letter), index)
                self.assertEqual(midi.scene_value(letter.lower()), index)
                self.assertEqual(midi.scene_label(index), letter)
        for bad in ("Z", "", "AA", None):
            with self.assertRaises(ValueError):
                midi.scene_value(bad)

    def test_preset_labels(self):
        self.assertEqual(midi.preset_index("3G"), 22)
        self.assertEqual(midi.preset_label(22), "3G")
        self.assertEqual(midi.preset_index("1A"), 0)
        self.assertEqual(midi.preset_label(0), "1A")
        self.assertEqual(midi.preset_index(22), 22)
        self.assertEqual(midi.preset_index("22"), 22)
        with self.assertRaises(ValueError):
            midi.preset_index("9Z")
        with self.assertRaises(ValueError):
            midi.preset_index(128)

    def test_cc_and_pc_bytes(self):
        self.assertEqual(midi.cc_message(1, 43, 7), (0xB0, 43, 7))
        self.assertEqual(midi.cc_message(3, 43, 0), (0xB2, 43, 0))
        self.assertEqual(midi.pc_message(1, 22), (0xC0, 22, 0))
        self.assertEqual(midi.pc_message(16, 127), (0xCF, 127, 0))
        for args in ((0, 43, 7), (17, 43, 7), (1, 128, 0), (1, 43, 128)):
            with self.assertRaises(ValueError):
                midi.cc_message(*args)

    def test_find_output(self):
        with mock.patch.object(midi, "list_ports", return_value=([], ["Synth", "Quad Cortex MIDI OUT"])):
            self.assertEqual(midi.find_output(), (1, "Quad Cortex MIDI OUT"))
            with self.assertRaises(midi.MidiError):
                midi.find_output("Roland")


class ControllerTests(unittest.TestCase):
    def test_messages(self):
        rec = Recorder()
        qc = midi.MidiController(rec, channel=1)
        qc.scene("H")
        qc.preset("3G")
        qc.mode("scene")
        qc.footswitch("a", 0)
        qc.tap_tempo()
        qc.tuner(True)
        qc.gig_view(False)
        self.assertEqual(
            rec.sent,
            [
                (0xB0, 43, 7),
                (0xC0, 22, 0),
                (0xB0, 47, 1),
                (0xB0, 35, 0),
                (0xB0, 44, 127),
                (0xB0, 45, 127),
                (0xB0, 46, 0),
            ],
        )

    def test_channel_and_context_manager(self):
        rec = Recorder()
        with midi.MidiController(rec, channel=3) as qc:
            qc.scene("A")
        self.assertEqual(rec.sent[0], (0xB2, 43, 0))
        self.assertEqual((rec.opened, rec.closed), (1, 1))

    def test_invalid_mode_and_footswitch(self):
        qc = midi.MidiController(Recorder())
        with self.assertRaises(ValueError):
            qc.mode("solo")
        with self.assertRaises(ValueError):
            qc.footswitch("Z")


class SessionTests(unittest.TestCase):
    def test_flow_and_plan(self):
        trace = []

        def select(name):
            trace.append(("select", name))

        def capture(name):
            trace.append(("capture", name))
            return f"{name}.wav"

        def measure(path):
            trace.append(("measure", path))
            return {"file": path, "rms_db": -20.0, "peak_db": -6.0, "crest_db": 14.0}

        measures, rows = run_session(
            ["A", "B"],
            select=select,
            capture=capture,
            measure=measure,
            before=lambda name: trace.append(("before", name)),
            target_db=-18.0,
            settle=0,
            log=None,
        )
        self.assertEqual(list(measures), ["A", "B"])
        self.assertEqual([r["delta_db"] for r in rows], [2.0, 2.0])
        self.assertEqual(
            trace,
            [
                ("select", "A"), ("before", "A"), ("capture", "A"), ("measure", "A.wav"),
                ("select", "B"), ("before", "B"), ("capture", "B"), ("measure", "B.wav"),
            ],
        )

    def test_silence_scene_is_flagged(self):
        measures, rows = run_session(
            ["A"],
            select=lambda name: None,
            capture=lambda name: "a.wav",
            measure=lambda path: {"file": path, "rms_db": -98.0, "peak_db": -84.0, "crest_db": 14.0},
            settle=0,
            log=None,
        )
        self.assertIn("sem sinal", rows[0]["status"])

    def test_empty_session(self):
        with self.assertRaises(ValueError):
            run_session([], select=lambda n: None, capture=lambda n: "", measure=lambda p: {})


if __name__ == "__main__":
    unittest.main()
