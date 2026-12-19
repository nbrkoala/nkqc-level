"""Captura de áudio do Quad Cortex via ffmpeg/dshow (Windows)."""

from __future__ import annotations

import collections
import math
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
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


class RecordingCancelled(RuntimeError):
    """Gravação interrompida pelo usuário (processo ffmpeg encerrado)."""


def _terminate_process(proc) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=1.0)
    except Exception:  # noqa: BLE001 - já terminou ou não aceita terminate
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.wait(timeout=1.0)
        except Exception:  # noqa: BLE001
            pass


def _run_stoppable(cmd, startupinfo, creationflags, timeout_s, stop_event) -> None:
    """Roda o ffmpeg com Popen e encerra na hora se `stop_event` for setado."""
    if stop_event is not None and stop_event.is_set():
        raise RecordingCancelled("gravação cancelada pelo usuário")
    with tempfile.TemporaryFile() as err_file:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=err_file,
            startupinfo=startupinfo,
            creationflags=creationflags,
        )
        deadline = time.monotonic() + timeout_s
        timed_out = False
        try:
            while proc.poll() is None:
                if stop_event is not None and stop_event.is_set():
                    _terminate_process(proc)
                    raise RecordingCancelled("gravação cancelada pelo usuário")
                if time.monotonic() >= deadline:
                    timed_out = True
                    _terminate_process(proc)
                    break
                time.sleep(0.05)
            try:
                proc.communicate(timeout=2.0)
            except subprocess.TimeoutExpired:
                _terminate_process(proc)
                proc.communicate()
        except BaseException:
            if proc.poll() is None:
                _terminate_process(proc)
            try:
                proc.communicate(timeout=1.0)
            except Exception:  # noqa: BLE001
                pass
            raise
        err_file.seek(0)
        err = err_file.read()
    if timed_out:
        raise subprocess.TimeoutExpired(cmd, timeout_s, output=None, stderr=err)
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(
            proc.returncode, cmd, output=None, stderr=err
        )


def record(
    ffmpeg: str,
    device: str,
    seconds: float,
    path: str | Path,
    channel: int | None = None,
    stop_event=None,
) -> Path:
    """Grava `seconds` segundos mono 48 kHz do dispositivo dshow em `path`.

    `channel`: None captura o par estéreo (downmix mono, comportamento padrão);
    0 captura só o canal esquerdo (saída ímpar: 1, 3, 5, 7) e 1 só o direito
    (saída par: 2, 4, 6, 8), sem somar os dois canais do par USB.

    `-flush_packets 1 -avioflags direct` fazem o WAV crescer em tempo real
    durante a captura (o medidor de nível ao vivo lê o arquivo em andamento)
    e o cabeçalho é finalizado corretamente quando o ffmpeg termina.

    Com `stop_event`, o ffmpeg roda via Popen e é encerrado imediatamente
    quando o evento é setado, levantando `RecordingCancelled`.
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
    startupinfo = None
    creationflags = 0
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.swShow = subprocess.SW_HIDE
        creationflags = subprocess.CREATE_NO_WINDOW

    candidates = []
    if ffmpeg:
        candidates.append(ffmpeg)
    for candidate in ffmpeg_candidates():
        if candidate not in candidates:
            candidates.append(candidate)
    if not candidates:
        candidates = ["ffmpeg"]

    last_error: Exception | None = None
    temp_dir = Path(tempfile.gettempdir()) / "nkqctone-listen"
    err_log = temp_dir / "ffmpeg_errors.log"
    timeout_s = seconds + 10

    for candidate in candidates:
        if stop_event is not None and stop_event.is_set():
            raise RecordingCancelled("gravação cancelada pelo usuário")
        cmd = [candidate] + args
        try:
            if stop_event is None:
                subprocess.run(
                    cmd,
                    check=True,
                    stderr=subprocess.PIPE,
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                    timeout=timeout_s,
                )
            else:
                _run_stoppable(
                    cmd, startupinfo, creationflags, timeout_s, stop_event
                )
            return path
        except RecordingCancelled:
            raise
        except (
            OSError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as exc:
            last_error = exc
            stderr_text = ""
            if hasattr(exc, "stderr") and exc.stderr:
                if isinstance(exc.stderr, bytes):
                    stderr_text = exc.stderr.decode("utf-8", errors="replace")
                else:
                    stderr_text = str(exc.stderr)
            elif isinstance(exc, OSError):
                stderr_text = f"OSError: {exc}"
            try:
                temp_dir.mkdir(parents=True, exist_ok=True)
                with open(err_log, "a", encoding="utf-8", errors="replace") as f:
                    f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] candidate={candidate} error={exc}\n")
                    if stderr_text:
                        f.write(stderr_text + ("\n" if not stderr_text.endswith("\n") else ""))
            except Exception:
                pass
            continue
    raise RuntimeError(f"não consegui gravar com o ffmpeg: {last_error}") from last_error


#: Formato do PCM contínuo do monitor ao vivo: mono, 16 bits, 48 kHz.
LIVE_SAMPLE_RATE = 48000
LIVE_SAMPLE_WIDTH = 2
LIVE_WINDOW_SECONDS = 0.15
LIVE_EMIT_INTERVAL = 0.05


def live_command(
    ffmpeg: str, device: str, channel: int | None = None
) -> list[str]:
    """Comando ffmpeg que transmite PCM mono contínuo por stdout (dshow)."""
    args = [
        "-hide_banner", "-loglevel", "error",
        "-f", "dshow", "-audio_buffer_size", "50", "-i", f"audio={device}",
    ]
    pan = channel_filter(channel)
    if pan is None:
        args += ["-ac", "1"]
    else:
        args += ["-af", pan]
    args += [
        "-ar", str(LIVE_SAMPLE_RATE),
        "-f", "s16le", "-acodec", "pcm_s16le", "pipe:1",
    ]
    return [ffmpeg] + args


def pcm_levels(raw: bytes) -> tuple[float, float] | None:
    """RMS e pico (dBFS) de um bloco PCM s16le mono de 48 kHz."""
    count = len(raw) // LIVE_SAMPLE_WIDTH
    if count <= 0:
        return None
    samples = struct.unpack(f"<{count}h", raw[: count * LIVE_SAMPLE_WIDTH])
    total = 0.0
    peak = 0.0
    for sample in samples:
        value = float(sample) / 32768.0
        total += value * value
        magnitude = abs(value)
        if magnitude > peak:
            peak = magnitude
    rms = math.sqrt(total / count)
    return (
        20.0 * math.log10(max(rms, 1e-9)),
        20.0 * math.log10(max(peak, 1e-9)),
    )


class _Segment:
    """WAV em gravação alimentado pelo fluxo contínuo do monitor."""

    def __init__(self, path: Path, total_bytes: int) -> None:
        self.path = path
        self.total_bytes = total_bytes
        self.written = 0
        self.done = threading.Event()
        self.error: BaseException | None = None
        self.closed = False
        self.writer = wave.open(str(path), "wb")
        self.writer.setnchannels(1)
        self.writer.setsampwidth(LIVE_SAMPLE_WIDTH)
        self.writer.setframerate(LIVE_SAMPLE_RATE)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.writer.close()
        except Exception as exc:  # noqa: BLE001
            if self.error is None:
                self.error = exc


class LiveCapture:
    """Um único ffmpeg alimenta o VU contínuo e os trechos da medição.

    O processo fica lendo a saída USB escolhida e publicando `live` a cada
    ~50 ms. Durante a medição, `record_segment` grava um WAV a partir do mesmo
    fluxo, sem parar o monitor nem abrir um segundo acesso ao dispositivo.
    """

    def __init__(
        self,
        ffmpeg: str,
        device: str,
        channel: int | None,
        post,
        output: str | None = None,
        *,
        command_builder=live_command,
    ) -> None:
        self.ffmpeg = ffmpeg
        self.device = device
        self.channel = channel
        self.post = post
        self.output = output
        self._command_builder = command_builder
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._proc = None
        self._segment: _Segment | None = None
        self._pending = b""
        window = max(1, int(LIVE_SAMPLE_RATE * LIVE_WINDOW_SECONDS))
        self._window: collections.deque[int] = collections.deque(maxlen=window)
        self._next_emit = 0.0

    def matches(
        self, ffmpeg: str, device: str, channel: int | None
    ) -> bool:
        """Este monitor já cobre exatamente a saída pedida?"""
        return (
            self.device == device
            and self.channel == channel
            and (not ffmpeg or self.ffmpeg == ffmpeg)
        )

    @property
    def alive(self) -> bool:
        thread = self._thread
        return bool(thread is not None and thread.is_alive())

    def start(self) -> "LiveCapture":
        if self.alive:
            return self
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="nkqc-live-capture", daemon=True
        )
        self._thread.start()
        return self

    def close(self) -> None:
        self._stop.set()
        self._cancel_segment(RecordingCancelled("captura encerrada"))
        with self._lock:
            proc = self._proc
        if proc is not None:
            _terminate_process(proc)
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            try:
                thread.join(timeout=2.0)
            except Exception:  # noqa: BLE001
                pass

    def _cancel_segment(self, error: BaseException) -> None:
        with self._lock:
            segment = self._segment
            self._segment = None
            if segment is not None and not segment.closed:
                if segment.error is None:
                    segment.error = error
                segment.close()
                segment.done.set()

    def _run(self) -> None:
        startupinfo, creationflags = None, 0
        if sys.platform == "win32":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.swShow = subprocess.SW_HIDE
            creationflags = subprocess.CREATE_NO_WINDOW

        backoff = 0.5
        while not self._stop.is_set():
            proc = None
            got_data = False
            try:
                cmd = self._command_builder(
                    self.ffmpeg, self.device, self.channel
                )
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                )
                with self._lock:
                    self._proc = proc
                stream = getattr(proc, "stdout", None)
                if stream is not None:
                    while not self._stop.is_set():
                        chunk = stream.read(2048)
                        if not chunk:
                            break
                        got_data = True
                        self._handle_chunk(chunk)
            except Exception:  # noqa: BLE001 - dispositivo ausente: tenta de novo
                if self._stop.is_set():
                    break
            finally:
                if proc is not None:
                    try:
                        if proc.poll() is None:
                            _terminate_process(proc)
                    except Exception:  # noqa: BLE001
                        pass
                    stream = getattr(proc, "stdout", None)
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:  # noqa: BLE001
                            pass
                    with self._lock:
                        if self._proc is proc:
                            self._proc = None
            if self._stop.is_set():
                break
            if got_data:
                backoff = 0.5
            self._stop.wait(backoff)
            if not got_data:
                backoff = min(5.0, backoff * 2.0)

    def _handle_chunk(self, chunk: bytes) -> None:
        if not chunk:
            return
        raw = self._pending + chunk
        if len(raw) % LIVE_SAMPLE_WIDTH:
            usable, self._pending = raw[:-1], raw[-1:]
        else:
            usable, self._pending = raw, b""
        if not usable:
            return
        count = len(usable) // LIVE_SAMPLE_WIDTH
        if count <= 0:
            return
        samples = struct.unpack(f"<{count}h", usable)
        self._window.extend(samples)

        with self._lock:
            segment = self._segment
            if segment is not None and not segment.closed:
                try:
                    remaining = segment.total_bytes - segment.written
                    take = min(len(usable), remaining)
                    take -= take % LIVE_SAMPLE_WIDTH
                    if take > 0:
                        segment.writer.writeframes(usable[:take])
                        segment.written += take
                    if segment.written >= segment.total_bytes:
                        self._segment = None
                        segment.close()
                        segment.done.set()
                except Exception as exc:  # noqa: BLE001
                    self._segment = None
                    segment.error = exc
                    segment.close()
                    segment.done.set()

        now = time.monotonic()
        if now >= self._next_emit:
            self._next_emit = now + LIVE_EMIT_INTERVAL
            if self._window:
                total = 0.0
                peak = 0.0
                for sample in self._window:
                    value = float(sample) / 32768.0
                    total += value * value
                    magnitude = abs(value)
                    if magnitude > peak:
                        peak = magnitude
                rms = math.sqrt(total / len(self._window))
                rms_db = 20.0 * math.log10(max(rms, 1e-9))
                peak_db = 20.0 * math.log10(max(peak, 1e-9))
                data = {0: (rms_db, peak_db), 1: (rms_db, peak_db)}
                try:
                    self.post("live", (self.output, data))
                except Exception:  # noqa: BLE001
                    pass

    def record_segment(
        self,
        path: str | Path,
        seconds: float,
        stop_event=None,
    ) -> Path:
        """Grava `seconds` do fluxo contínuo em WAV mono 48 kHz 16 bits."""
        if not self.alive:
            raise RuntimeError("monitor de captura não está ativo")
        seconds = max(0.01, float(seconds))
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        total_bytes = int(round(seconds * LIVE_SAMPLE_RATE)) * LIVE_SAMPLE_WIDTH
        segment = _Segment(path, total_bytes)
        with self._lock:
            if self._segment is not None:
                segment.close()
                path.unlink(missing_ok=True)
                raise RuntimeError("já existe uma gravação em andamento")
            self._segment = segment
        deadline = time.monotonic() + seconds + 10.0
        try:
            while not segment.done.wait(0.05):
                if stop_event is not None and stop_event.is_set():
                    raise RecordingCancelled("gravação cancelada pelo usuário")
                if not self.alive:
                    raise RuntimeError("monitor de captura parou")
                if time.monotonic() >= deadline:
                    raise RuntimeError("tempo esgotado gravando o segmento")
            if segment.error is not None:
                raise segment.error
            if segment.written < segment.total_bytes:
                raise RuntimeError("gravação incompleta")
            return path
        except BaseException:
            with self._lock:
                if self._segment is segment:
                    self._segment = None
                segment.close()
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
