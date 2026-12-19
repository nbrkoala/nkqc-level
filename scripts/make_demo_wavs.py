"""Gera WAVs de demonstração para testar o modo de nivelamento."""

import math
import struct
import wave
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "out"


def write_sine(path: Path, freq: float, amp: float, seconds: float = 2.0, sr: int = 44100) -> None:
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


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    write_sine(OUT / "demo_cena_a.wav", 440.0, 0.50)
    write_sine(OUT / "demo_cena_b.wav", 440.0, 0.22)
    print(f"WAVs de demo em {OUT}")
