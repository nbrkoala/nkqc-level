"""Captura de áudio do Quad Cortex via ffmpeg/dshow (Windows)."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

QC_DEVICE = "Quad Cortex (1+2) (Quad Cortex)"
QC_DEVICES = (
    "Quad Cortex (1+2) (Quad Cortex)",
    "Quad Cortex (3+4) (Quad Cortex)",
    "Quad Cortex (5+6) (Quad Cortex)",
    "Quad Cortex (7+8) (Quad Cortex)",
)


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


def record(ffmpeg: str, device: str, seconds: float, path: str | Path) -> Path:
    """Grava `seconds` segundos mono 48 kHz do dispositivo dshow em `path`.

    `-flush_packets 1 -avioflags direct` fazem o WAV crescer em tempo real
    durante a captura (o medidor de nível ao vivo lê o arquivo em andamento)
    e o cabeçalho é finalizado corretamente quando o ffmpeg termina.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    args = [
        "-hide_banner", "-y", "-loglevel", "error",
        "-f", "dshow", "-audio_buffer_size", "50", "-i", f"audio={device}",
        "-t", str(seconds), "-ac", "1", "-ar", "48000",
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
