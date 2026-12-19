"""Leitura de WAV e análise de áudio usando só a biblioteca padrão."""

from __future__ import annotations

import math
import operator
import struct
from pathlib import Path

BANDS = (80, 160, 320, 640, 1280, 2560, 5120)
TRUE_PEAK_OVERSAMPLE = 4
_TRUE_PEAK_TAPS = 12
_TRUE_PEAK_PHASES: tuple[tuple[float, ...], ...] | None = None
_TRUE_PEAK_BOUND = 1.0


def read_wav(path: str | Path, max_seconds: float | None = None) -> tuple[list[float], int]:
    """Lê um WAV PCM (16/24/32 bits) ou float32 e devolve mono normalizado."""
    raw = Path(path).read_bytes()
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"{path}: não é um WAV válido")
    pos = 12
    fmt = None
    data = None
    while pos + 8 <= len(raw):
        chunk_id = raw[pos : pos + 4]
        size = struct.unpack("<I", raw[pos + 4 : pos + 8])[0]
        body = raw[pos + 8 : pos + 8 + size]
        if chunk_id == b"fmt ":
            fmt = body
        elif chunk_id == b"data":
            data = body
        pos += 8 + size + (size % 2)
    if fmt is None or data is None:
        raise ValueError(f"{path}: WAV sem bloco fmt ou data")
    audio_format, channels, sample_rate, _, _, bits = struct.unpack("<HHIIHH", fmt[:16])
    if audio_format == 0xFFFE and len(fmt) >= 26:
        audio_format = struct.unpack("<H", fmt[24:26])[0]
    if audio_format not in (1, 3):
        raise ValueError(f"{path}: formato WAV não suportado ({audio_format}); use PCM ou float")
    width = bits // 8
    frames = len(data) // (width * channels)
    if max_seconds:
        frames = min(frames, int(max_seconds * sample_rate))
    if frames <= 0:
        return [], sample_rate

    count = frames * channels
    if audio_format == 3 and bits == 32:
        values = list(struct.unpack("<%df" % count, data[: count * 4]))
    elif bits == 16:
        values = [v / 32768.0 for v in struct.unpack("<%dh" % count, data[: count * 2])]
    elif bits == 24:
        values = []
        for i in range(count):
            b0, b1, b2 = data[i * 3 : i * 3 + 3]
            v = b0 | (b1 << 8) | (b2 << 16)
            if v & 0x800000:
                v -= 0x1000000
            values.append(v / 8388608.0)
    elif bits == 32:
        values = [v / 2147483648.0 for v in struct.unpack("<%di" % count, data[: count * 4])]
    else:
        raise ValueError(f"{path}: {bits} bits não suportado")

    samples: list[float] = []
    for i in range(frames):
        start = i * channels
        samples.append(sum(values[start : start + channels]) / channels)
    return samples, sample_rate


def wav_info(path: str | Path) -> dict:
    """Cabeçalho do WAV sem carregar o áudio inteiro na memória."""
    with open(path, "rb") as handle:
        head = handle.read(12)
        if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            raise ValueError(f"{path}: não é um WAV válido")
        fmt = None
        position = 12
        while True:
            chunk = handle.read(8)
            if len(chunk) < 8:
                break
            chunk_id = chunk[:4]
            size = struct.unpack("<I", chunk[4:])[0]
            body_start = handle.tell()
            if chunk_id == b"fmt ":
                fmt = handle.read(size)
            elif chunk_id == b"data":
                if fmt is None:
                    raise ValueError(f"{path}: WAV com data antes do fmt")
                audio_format, channels, sample_rate, _, _, bits = struct.unpack(
                    "<HHIIHH", fmt[:16]
                )
                if audio_format == 0xFFFE and len(fmt) >= 26:
                    audio_format = struct.unpack("<H", fmt[24:26])[0]
                if audio_format not in (1, 3):
                    raise ValueError(
                        f"{path}: formato WAV não suportado ({audio_format}); use PCM ou float"
                    )
                return {
                    "format": audio_format,
                    "channels": channels,
                    "sample_rate": sample_rate,
                    "bits": bits,
                    "data_offset": body_start,
                    "data_size": size,
                }
            position = body_start + size + (size % 2)
            handle.seek(position)
    raise ValueError(f"{path}: WAV sem bloco data")


def _unpack_pcm(raw: bytes, audio_format: int, bits: int) -> list[float]:
    width = bits // 8
    count = len(raw) // width
    if audio_format == 3 and bits == 32:
        return list(struct.unpack("<%df" % count, raw[: count * 4]))
    if bits == 16:
        return [value / 32768.0 for value in struct.unpack("<%dh" % count, raw[: count * 2])]
    if bits == 24:
        values = []
        for index in range(count):
            b0, b1, b2 = raw[index * 3 : index * 3 + 3]
            value = b0 | (b1 << 8) | (b2 << 16)
            if value & 0x800000:
                value -= 0x1000000
            values.append(value / 8388608.0)
        return values
    if bits == 32:
        return [
            value / 2147483648.0
            for value in struct.unpack("<%di" % count, raw[: count * 4])
        ]
    raise ValueError(f"{bits} bits não suportado")


def iter_wav(
    path: str | Path, chunk_frames: int = 48000, decimate: int = 1
):
    """Lê o WAV em pedaços (mono), sem guardar a música inteira na memória.

    Devolve (amostras, taxa_efetiva) em cada passo; `decimate` reduz a taxa.
    """
    info = wav_info(path)
    width = info["bits"] // 8
    channels = info["channels"]
    step = max(1, int(decimate))
    with open(path, "rb") as handle:
        handle.seek(info["data_offset"])
        remaining = info["data_size"] // (width * channels)
        while remaining > 0:
            frames = min(chunk_frames, remaining)
            raw = handle.read(frames * width * channels)
            if not raw:
                break
            values = _unpack_pcm(raw, info["format"], info["bits"])
            if channels == 1:
                mono = values[::step]
            else:
                stride = channels * step
                mono = [
                    sum(values[index : index + channels]) / channels
                    for index in range(0, len(values) - channels + 1, stride)
                ]
            remaining -= frames
            yield mono, info["sample_rate"] / step


def read_wav_range(
    path: str | Path, start_s: float, seconds: float
) -> tuple[list[float], int]:
    """Lê só um trecho do WAV (para medir uma seção sem carregar tudo)."""
    info = wav_info(path)
    width = info["bits"] // 8
    channels = info["channels"]
    rate = info["sample_rate"]
    begin = max(0, int(start_s * rate))
    frames = max(0, int(seconds * rate))
    total = info["data_size"] // (width * channels)
    frames = min(frames, max(0, total - begin))
    if frames <= 0:
        return [], rate
    with open(path, "rb") as handle:
        handle.seek(info["data_offset"] + begin * width * channels)
        raw = handle.read(frames * width * channels)
    values = _unpack_pcm(raw, info["format"], info["bits"])
    if channels == 1:
        return values, rate
    mono = [
        sum(values[index : index + channels]) / channels
        for index in range(0, len(values) - channels + 1, channels)
    ]
    return mono, rate


def rms(samples: list[float]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(x * x for x in samples) / len(samples))


def peak(samples: list[float]) -> float:
    return max((abs(x) for x in samples), default=0.0)


def _true_peak_phases() -> tuple[tuple[float, ...], ...]:
    """Fases do filtro FIR de sobreamostragem 4x (janela Hann, 12 taps/fase)."""
    global _TRUE_PEAK_PHASES, _TRUE_PEAK_BOUND
    if _TRUE_PEAK_PHASES is None:
        half = _TRUE_PEAK_TAPS // 2
        phases: list[tuple[float, ...]] = []
        for phase in range(1, TRUE_PEAK_OVERSAMPLE):
            delay = phase / TRUE_PEAK_OVERSAMPLE
            coeffs: list[float] = []
            for k in range(-half + 1, half + 1):
                t = k - delay
                value = 1.0 if abs(t) < 1e-12 else math.sin(math.pi * t) / (math.pi * t)
                u = t / half
                if abs(u) < 1.0:
                    value *= 0.5 * (1.0 + math.cos(math.pi * u))
                else:
                    value = 0.0
                coeffs.append(value)
            total = sum(coeffs)
            if total:
                coeffs = [c / total for c in coeffs]
            phases.append(tuple(coeffs))
        _TRUE_PEAK_PHASES = tuple(phases)
        _TRUE_PEAK_BOUND = max(
            sum(abs(c) for c in coeffs) for coeffs in _TRUE_PEAK_PHASES
        )
    return _TRUE_PEAK_PHASES


def true_peak(samples: list[float]) -> float:
    """Pico real entre amostras (true peak), sobreamostrado 4x (BS.1770-4).

    Interpola com um FIR sinc janelado (Hann, 12 taps por fase) e devolve o
    maior valor absoluto encontrado, incluindo as amostras originais.
    """
    if not samples:
        return 0.0
    sample_peak = peak(samples)
    if sample_peak <= 0.0:
        return 0.0
    phases = _true_peak_phases()
    taps = _TRUE_PEAK_TAPS
    half = taps // 2
    count = len(samples)
    best = sample_peak
    bound = _TRUE_PEAK_BOUND
    threshold = best / bound if bound > 0 else 0.0
    # Só interpola janelas que contenham alguma amostra capaz de superar o pico.
    last = count - half
    for i in range(half - 1, last + 1):
        window = samples[i - half + 1 : i + half + 1]
        if max(map(abs, window)) <= threshold:
            continue
        for coeffs in phases:
            value = abs(sum(map(operator.mul, coeffs, window)))
            if value > best:
                best = value
                threshold = best / bound if bound > 0 else 0.0
    return best


def dbfs(value: float) -> float:
    return 20.0 * math.log10(max(value, 1e-9))


def crest_db(samples: list[float]) -> float:
    r = rms(samples)
    if r <= 0:
        return 0.0
    return 20.0 * math.log10(max(peak(samples), 1e-9) / r)


def goertzel_power(samples: list[float], sample_rate: int, freq: float) -> float:
    w = 2.0 * math.pi * freq / sample_rate
    c = 2.0 * math.cos(w)
    s1 = s2 = 0.0
    for x in samples:
        s0 = x + c * s1 - s2
        s2 = s1
        s1 = s0
    return max(s1 * s1 + s2 * s2 - c * s1 * s2, 0.0)


def band_curve(samples: list[float], sample_rate: int, bands=BANDS) -> list[tuple[int, float]]:
    window = samples[: sample_rate * 10]
    sr = sample_rate
    if len(window) > 200_000:
        step = len(window) // 200_000 + 1
        window = window[::step]
        sr = sample_rate / step
    levels = []
    for freq in bands:
        power = goertzel_power(window, sr, freq)
        levels.append((freq, 10.0 * math.log10(max(power, 1e-12))))
    return levels


def spectral_tilt(levels: list[tuple[int, float]]) -> float:
    lows = [db for f, db in levels if f <= 640]
    highs = [db for f, db in levels if f >= 1280]
    if not lows or not highs:
        return 0.0
    return sum(highs) / len(highs) - sum(lows) / len(lows)


def envelope(samples: list[float], sample_rate: int, window_ms: int = 50) -> list[float]:
    win = max(1, int(sample_rate * window_ms / 1000))
    return [rms(samples[i : i + win]) for i in range(0, len(samples) - win + 1, win)]


def sustain_ratio(env: list[float]) -> float:
    values = sorted(v for v in env if v > 1e-4)
    if len(values) < 4:
        return 1.0
    median = values[len(values) // 2]
    p90 = values[int(len(values) * 0.9)]
    return p90 / max(median, 1e-6)


def analyze_reference(path: str | Path) -> dict:
    """Analisa os primeiros 30 s de uma referência musical."""
    samples, sample_rate = read_wav(path, max_seconds=30)
    if not samples:
        raise ValueError(f"{path}: WAV vazio")
    levels = band_curve(samples, sample_rate)
    return {
        "file": str(path),
        "duration_s": round(len(samples) / sample_rate, 2),
        "rms_db": round(dbfs(rms(samples)), 1),
        "peak_db": round(dbfs(peak(samples)), 1),
        "crest_db": round(crest_db(samples), 1),
        "tilt_db": round(spectral_tilt(levels), 1),
        "sustain": round(sustain_ratio(envelope(samples, sample_rate)), 2),
        "bands": [(f, round(db, 1)) for f, db in levels],
    }
