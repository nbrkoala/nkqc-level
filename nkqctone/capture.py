"""Captura de áudio do Quad Cortex via ffmpeg/dshow (Windows)."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

QC_DEVICE = "Quad Cortex (1+2) (Quad Cortex)"
OUTPUT_PAIRS = ("1+2", "3+4", "5+6", "7+8")
OUTPUT_CHANNELS = tuple(str(number) for number in range(1, 9))
# Individuais (canais L/R de cada par USB) e estéreos (pares completos).
OUTPUT_OPTIONS = ("1", "2", "1+2", "3", "4", "3+4", "5", "6", "5+6", "7", "8", "7+8")
QC_DEVICES = tuple(f"Quad Cortex ({pair}) (Quad Cortex)" for pair in OUTPUT_PAIRS)


def output_pair(output: str) -> str:
    """Par USB (1+2, 3+4, 5+6, 7+8) que contém a saída escolhida."""
    output = str(output)
    if output in OUTPUT_PAIRS:
        return output
    if output in OUTPUT_CHANNELS:
        return OUTPUT_PAIRS[(int(output) - 1) // 2]
    raise ValueError(f"saída inválida: {output!r}")


def output_device(output: str) -> str:
    """Nome do dispositivo dshow para a saída individual ou par escolhido."""
    return f"Quad Cortex ({output_pair(output)}) (Quad Cortex)"


def output_channel(output: str) -> int | None:
    """Canal a capturar: 0 = L, 1 = R (saída individual) ou None (par estéreo)."""
    output = str(output)
    if output in OUTPUT_CHANNELS:
        return (int(output) - 1) % 2
    output_pair(output)
    return None


def channel_filter(channel: int | None) -> str | None:
    """Filtro ffmpeg que isola um canal (0 = L, 1 = R); None para estéreo."""
    if channel is None:
        return None
    if channel not in (0, 1):
        raise ValueError(f"canal inválido: {channel!r}")
    return f"pan=mono|c0=c{int(channel)}"


def ffmpeg_candidates() -> list[str]:
    """ffmpeg disponíveis: o empacotado com imageio-ffmpeg e o do PATH."""
    found: list[str] = []
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe:
            found.append(exe)
    except Exception:  # noqa: BLE001 - dependência opcional
        pass
    exe = shutil.which("ffmpeg")
    if exe and exe not in found:
        found.append(exe)
    return found


def find_ffmpeg() -> str | None:
    """Devolve o caminho do ffmpeg, ou None se não estiver disponível."""
    if platform.system() != "Windows":
        return shutil.which("ffmpeg")
    candidates = ffmpeg_candidates()
    return candidates[0] if candidates else None


def record(
    ffmpeg: str,
    device: str,
    seconds: float,
    path: str | Path,
    channel: int | None = None,
) -> Path:
    """Grava `seconds` segundos mono 48 kHz do dispositivo dshow em `path`.

    `channel`: None captura o par estéreo (downmix mono, comportamento padrão);
    0 captura só o canal esquerdo (saída ímpar: 1, 3, 5, 7) e 1 só o direito
    (saída par: 2, 4, 6, 8), sem somar os dois canais do par USB.

    `-flush_packets 1 -avioflags direct` fazem o WAV crescer em tempo real
    durante a captura (o medidor de nível ao vivo lê o arquivo em andamento)
    e o cabeçalho é finalizado corretamente quando o ffmpeg termina.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pan = channel_filter(channel)
    args = [
        "-hide_banner", "-y", "-loglevel", "error",
        "-f", "dshow", "-audio_buffer_size", "50", "-i", f"audio={device}",
        "-t", str(seconds),
    ]
    if pan is None:
        args += ["-ac", "1"]
    else:
        args += ["-af", pan]
    args += [
        "-ar", "48000",
        "-flush_packets", "1", "-avioflags", "direct", str(path),
    ]
    last_error: Exception | None = None
    for candidate in [ffmpeg] + [item for item in ffmpeg_candidates() if item != ffmpeg]:
        try:
            subprocess.run([candidate] + args, check=True)
            return path
        except (OSError, subprocess.CalledProcessError) as exc:
            last_error = exc
            continue
    raise RuntimeError(f"não consegui gravar com o ffmpeg: {last_error}") from last_error
