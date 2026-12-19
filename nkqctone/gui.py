"""Interface gráfica do NKQC Level: nivelamento de volume das cenas do Quad Cortex.

Abre com `python -m nkqctone gui` ou com o atalho NKQCLevel.pyw.
Visual monocromático em tons de cinza; toda a lógica de MIDI, captura, medição,
USB-HID e nivelamento é preservada.
"""

from __future__ import annotations

import math
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser

from . import __version__, audio, i18n, midi, qc_direct, updates
from .capture import (
    LiveCapture,
    OUTPUT_OPTIONS,
    OUTPUT_PAIRS,
    RecordingCancelled,
    find_ffmpeg,
    output_channel,
    output_device,
    record,
)
from .level import PEAK_LIMIT_DB, measure, scene_gains, table
from .session import run_session

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GEAR = ROOT / "data" / "instruments.json"
SCENES = "ABCDEFGH"
RMS_TARGET_DEFAULT = -38.0
RMS_TARGET_MIN = -60.0
RMS_TARGET_MAX = 0.0
PEAK_CEILING_MIN = -24.0
PEAK_CEILING_MAX = 0.0


def _saved_number(value, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return max(low, min(high, number))


def _limit_warning_lines(plano: dict) -> list[str]:
    """Mensagens das cenas que não conseguem atingir o alvo pelos limites."""
    details = plano.get("limited_details") or {}
    max_gain = float(plano.get("max_gain", 12.0))
    lines: list[str] = []
    for letter, detail in details.items():
        if detail.get("reason") == "peak":
            lines.append(
                i18n.tr(
                    "Scene {letter}: peak ceiling {ceiling:.1f} dBFS; "
                    "{applied:+.1f} dB applied; still missing {remaining:+.1f} dB",
                    letter=letter,
                    ceiling=float(plano.get("peak_limit", PEAK_LIMIT_DB)),
                    applied=float(detail["applied_db"]),
                    remaining=float(detail["remaining_db"]),
                )
            )
        else:
            lines.append(
                i18n.tr(
                    "Scene {letter}: needs {wanted:+.1f} dB; ±{max_gain:.1f} dB "
                    "limit applied ({applied:+.1f} dB); still missing "
                    "{remaining:+.1f} dB",
                    letter=letter,
                    wanted=float(detail["wanted_db"]),
                    max_gain=max_gain,
                    applied=float(detail["applied_db"]),
                    remaining=float(detail["remaining_db"]),
                )
            )
    return lines


def default_output_dir() -> Path:
    """Pasta gravável para as capturas (o atalho do Windows roda em Program Files)."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        return Path(base) / "NKQC Level" / "recordings"
    return Path.home() / ".nkqc-level" / "recordings"

# Paleta exclusiva em tons de cinza (sem cores saturadas).
PALETTE = {
    "canvas": "#1E1E1E",
    "panel": "#262626",
    "field": "#2E2E2E",
    "control": "#363636",
    "hover": "#454545",
    "primary": "#525252",
    "primary_border": "#737373",
    "primary_text": "#F5F5F5",
    "primary_hover": "#636363",
    "border": "#3A3A3A",
    "border_strong": "#4A4A4A",
    "text": "#EFEFEF",
    "muted": "#B3B3B3",
    "disabled": "#7A7A7A",
    "meter": "#BDBDBD",
    "meter_peak": "#E5E5E5",
    "track": "#181818",
    "overlay": "#000000",
    "modal_border": "#5A5A5A",
    "progress": "#D4D4D4",
}

_UI_FAMILY: str | None = None
_MONO_FAMILY: str | None = None


def _pick_family(candidates: tuple[str, ...], fallback: str) -> str:
    try:
        from tkinter import font as tkfont

        available = set(tkfont.families())
        for name in candidates:
            if name in available:
                return name
    except Exception:  # noqa: BLE001 - sem display/fontes: usa o fallback
        pass
    return fallback


def ui_family() -> str:
    global _UI_FAMILY
    if _UI_FAMILY is None:
        _UI_FAMILY = _pick_family(
            ("Inter", "Segoe UI", "SF Pro Text", "Roboto", "Helvetica"), "TkDefaultFont"
        )
    return _UI_FAMILY


def mono_family() -> str:
    global _MONO_FAMILY
    if _MONO_FAMILY is None:
        _MONO_FAMILY = _pick_family(
            ("JetBrains Mono", "Cascadia Code", "Consolas", "Courier New"), "TkFixedFont"
        )
    return _MONO_FAMILY


def font(size: int = 12, weight: str = "normal", mono: bool = False) -> tuple:
    family = mono_family() if mono else ui_family()
    return (family, -abs(int(size)), weight)


def round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, radius: float = 4, **kwargs):
    """Retângulo com cantos arredondados desenhado num Canvas."""
    radius = max(0.0, min(radius, abs(x2 - x1) / 2.0, abs(y2 - y1) / 2.0))
    points = [
        x1 + radius, y1,
        x2 - radius, y1,
        x2, y1,
        x2, y1 + radius,
        x2, y2 - radius,
        x2, y2,
        x2 - radius, y2,
        x1 + radius, y2,
        x1, y2,
        x1, y2 - radius,
        x1, y1 + radius,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=12, **kwargs)


# Cores do VU meter (fora da PALETTE monocromática da interface, como numa mesa).
VU_MIN_DB = -60.0
VU_MAX_DB = 0.0
VU_GREEN = "#3FBF5F"
VU_YELLOW = "#E3C34A"
VU_RED = "#E05A5A"
VU_ZONES = (
    (VU_MIN_DB, -12.0, VU_GREEN),
    (-12.0, -3.0, VU_YELLOW),
    (-3.0, VU_MAX_DB, VU_RED),
)


def _vu_color(db: float) -> str:
    for low, high, color in VU_ZONES:
        if float(db) <= high:
            return color
    return VU_RED


def draw_vu_meter(canvas: tk.Canvas, rms: float | None, peak: float | None) -> None:
    """VU meter horizontal colorido (-60 a 0 dB) com marca de pico."""
    try:
        if not canvas.winfo_exists():
            return
        width = float(canvas.winfo_width())
        height = float(canvas.winfo_height())
        if width <= 1:
            width = float(canvas.cget("width"))
        if height <= 1:
            height = float(canvas.cget("height"))
    except Exception:  # noqa: BLE001
        return
    canvas.delete("all")
    left, right = 14.0, width - 14.0
    if right <= left:
        return
    bar_height = min(56.0, max(12.0, height - 24.0))
    top = max(3.0, (height - 13.0 - bar_height) / 2.0)
    bottom = top + bar_height

    def to_x(db: float) -> float:
        value = max(VU_MIN_DB, min(VU_MAX_DB, float(db)))
        return left + (right - left) * (value - VU_MIN_DB) / (VU_MAX_DB - VU_MIN_DB)

    canvas.create_rectangle(
        left, top, right, bottom, fill=PALETTE["track"], outline=PALETTE["border"]
    )
    if rms is not None:
        value = max(VU_MIN_DB, min(VU_MAX_DB, float(rms)))
        for low, high, color in VU_ZONES:
            start = max(low, VU_MIN_DB)
            end = min(high, value)
            if end > start:
                canvas.create_rectangle(
                    to_x(start), top, to_x(end), bottom, fill=color, outline=""
                )
    for mark in (-60, -48, -36, -24, -12, -6, 0):
        x = to_x(mark)
        canvas.create_line(x, top, x, bottom, fill=PALETTE["border"], width=1)
        canvas.create_text(
            x,
            bottom + 2,
            text=str(mark),
            anchor="n",
            fill=PALETTE["muted"],
            font=font(8, mono=True),
        )
    if peak is not None:
        x_peak = to_x(peak)
        canvas.create_line(
            x_peak, top - 4, x_peak, bottom + 4, fill=_vu_color(float(peak)), width=3
        )


def _live_levels(path: Path) -> dict[int, tuple[float, float]] | None:
    """Lê os últimos ~0,2 s de um WAV em gravação e devolve RMS/pico por canal."""
    try:
        info = audio.wav_info(path)
        width = info["bits"] // 8
        channels = max(1, info["channels"])
        rate = max(1, info["sample_rate"])
        size = Path(path).stat().st_size
        available = max(0, size - info["data_offset"])
        if info["data_size"]:
            available = min(available, info["data_size"])
        frames = available // (width * channels)
        if frames <= 0:
            return None
        take = min(frames, max(1, int(rate * 0.15)))
        begin = frames - take
        with open(path, "rb") as handle:
            handle.seek(info["data_offset"] + begin * width * channels)
            raw = handle.read(take * width * channels)
        values = audio._unpack_pcm(raw, info["format"], info["bits"])
        out: dict[int, tuple[float, float]] = {}
        for channel in range(min(2, channels)):
            samples = values[channel::channels]
            out[channel] = (
                audio.dbfs(audio.rms(samples)),
                audio.dbfs(audio.peak(samples)),
            )
        if channels == 1:
            out[1] = out[0]
        return out
    except Exception:  # noqa: BLE001 - leitura parcial durante a gravação
        return None


def _monitor_loop(
    ffmpeg: str,
    device: str,
    seconds: float,
    path: Path,
    post,
    stop_event: threading.Event | None = None,
    output: str | None = None,
    channel: int | None = None,
) -> None:
    """Loop de monitoramento e gravação com backoff em caso de falhas repetidas."""
    startupinfo, creationflags = None, 0
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.swShow = subprocess.SW_HIDE
        creationflags = subprocess.CREATE_NO_WINDOW

    stop_live = threading.Event()

    def monitor() -> None:
        while not stop_live.is_set():
            if stop_event is not None and stop_event.is_set():
                break
            if path.exists():
                data = _live_levels(path)
                if data:
                    post("live", (output, data) if output is not None else data)
            stop_live.wait(0.05)

    threading.Thread(target=monitor, daemon=True).start()

    attempts = 0
    max_attempts = 3
    backoff = 1.0
    try:
        while attempts < max_attempts:
            if stop_event is not None and stop_event.is_set():
                raise Cancelled()
            try:
                record(
                    ffmpeg,
                    device,
                    seconds,
                    path,
                    channel,
                    stop_event=stop_event,
                )
                return
            except RecordingCancelled:
                raise Cancelled()
            except Exception:
                attempts += 1
                if attempts >= max_attempts:
                    raise
                if stop_event is not None:
                    if stop_event.wait(backoff):
                        raise Cancelled()
                else:
                    time.sleep(backoff)
                backoff = min(5.0, backoff * 2.0)
    finally:
        stop_live.set()


def _record_with_live(
    ffmpeg: str,
    device: str,
    seconds: float,
    path: Path,
    post,
    stop_event: threading.Event | None = None,
    output: str | None = None,
    channel: int | None = None,
) -> None:
    """Grava com o medidor ao vivo: lê o WAV em crescimento e posta 'live'.

    `output` identifica a saída selecionada (ex.: "3" ou "3+4") no aviso ao
    vivo, e `channel` escolhe L/R (0/1) ou o par estéreo (None).
    """
    _monitor_loop(ffmpeg, device, seconds, path, post, stop_event, output, channel)


def _select_scene(direct, controller, scene: str, log=None) -> None:
    """Troca a cena ativa: USB-HID quando conectado, senão MIDI CC 43.

    Com o controle direto (qc-mcp) a troca usa o protocolo do Cortex Control
    (Scene UPDATE) e só retorna quando o QC confirma a nova cena. O CC 43 por
    MIDI fica como reserva quando não há conexão USB-HID.
    """
    letter = str(scene).strip().upper()
    if letter not in SCENES:
        raise ValueError(f"cena inválida: {scene!r}")
    index = SCENES.index(letter)
    direct_error: Exception | None = None
    if direct is not None and getattr(direct, "connected", False):
        try:
            direct.set_scene(index)
            if log is not None:
                log(f"Cena {letter}: trocada e confirmada via USB-HID")
            return
        except Exception as exc:  # noqa: BLE001 - tenta o MIDI como reserva
            direct_error = exc
            if log is not None:
                log(f"Cena {letter}: troca via USB-HID falhou ({exc}); tentando MIDI")
    if controller is None:
        if direct_error is not None:
            raise RuntimeError(
                i18n.tr(
                    "Could not change to scene {letter} via USB: {error}",
                    letter=letter,
                    error=direct_error,
                )
            )
        raise RuntimeError(
            i18n.tr(
                "Connect the Quad Cortex by USB or select a MIDI port to change scenes."
            )
        )
    value = controller.scene(letter)
    if log is not None:
        log(f"Cena {letter}: CC 43 = {value} enviado ao Quad Cortex")
    if direct is not None and getattr(direct, "connected", False):
        if not direct.wait_scene(index, timeout=3.0):
            raise RuntimeError(
                i18n.tr(
                    "Scene {letter} change was not confirmed by the Quad Cortex.",
                    letter=letter,
                )
            )
        if log is not None:
            log(f"Cena {letter}: troca confirmada via USB-HID")


def _fmt_db(value: float) -> str:
    if value is None or value <= -99.9:
        return "—"
    return f"{value:.1f}"


def _fmt_timer(seconds: float) -> str:
    """Segundos restantes com 2 dígitos, sem milissegundos (arredonda para cima)."""
    seconds = max(0.0, float(seconds))
    return f"{int(math.ceil(seconds)):02d}"


def windows_dark_mode() -> bool:
    """O Windows está no tema escuro? (em outros sistemas: claro)"""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        try:
            value, _tipo = winreg.QueryValueEx(key, "AppsUseLightTheme")
        finally:
            key.Close()
        return int(value) == 0
    except (OSError, ValueError):
        return False


APP_USER_MODEL_ID = "nbrkoala.NKQCLevel"


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Registra o processo como app próprio na barra de tarefas do Windows.

    Sem isso o Windows agrupa a janela sob o Python/atalho genérico e a barra
    de tarefas ignora o ícone da janela. Deve ser chamado antes de criar o Tk.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        funcao = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        funcao.argtypes = [ctypes.c_wchar_p]
        funcao.restype = ctypes.c_long
        return int(funcao(ctypes.c_wchar_p(str(app_id)))) == 0
    except Exception:  # noqa: BLE001 - sem shell32: segue com o ícone da janela
        return False


class Cancelled(Exception):
    """Sessão interrompida pelo usuário."""


class App(tk.Tk):
    def __init__(self) -> None:
        set_app_user_model_id()
        super().__init__()
        self.title(f"NKQC Level {__version__}")
        self.geometry("1280x760")
        self.minsize(1280, 760)
        self._apply_icon()
        self.dark = windows_dark_mode()
        self.palette = PALETTE
        self.configure(bg=PALETTE["canvas"])
        self.option_add("*TCombobox*Listbox.background", PALETTE["field"])
        self.option_add("*TCombobox*Listbox.foreground", PALETTE["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", PALETTE["hover"])
        self.option_add("*TCombobox*Listbox.selectForeground", PALETTE["text"])

        self.queue: queue.Queue = queue.Queue()
        self.busy = False
        self.stop_event = threading.Event()
        self.outputs: list[str] = []
        self.out_var = tk.StringVar(value=str(default_output_dir()))
        self.last_rows: list[dict] = []
        self.direct = None
        self.direct_busy = False
        self._auto_connect = True
        self._pending_start = False
        self._connect_silent = True
        self._watch_pause = False
        self.apply_mode_var = tk.StringVar(value="lane")
        saved_settings = i18n.settings()
        self.level_reference_var = tk.StringVar(
            value="mid"
            if str(saved_settings.get("level_reference") or "").strip().lower() == "mid"
            else "target"
        )
        self.level_target_var = tk.DoubleVar(
            value=_saved_number(
                saved_settings.get("rms_target_db"),
                RMS_TARGET_DEFAULT,
                RMS_TARGET_MIN,
                RMS_TARGET_MAX,
            )
        )
        self.peak_ceiling_var = tk.DoubleVar(
            value=_saved_number(
                saved_settings.get("peak_ceiling_db"),
                PEAK_LIMIT_DB,
                PEAK_CEILING_MIN,
                PEAK_CEILING_MAX,
            )
        )
        self._live_monitor: LiveCapture | None = None
        self._monitor_key: tuple | None = None
        self._resume_monitor_after_busy = False
        self.log_lines: list[str] = []

        self.status_var = tk.StringVar(value=i18n.tr("Ready."))
        self.progress_var = tk.DoubleVar(value=0.0)
        self.port_var = tk.StringVar()
        self.channel_var = tk.IntVar(value=1)
        self.update_label = tk.StringVar(value="")
        self._update_release: dict | None = None

        self._modal: tk.Toplevel | None = None
        self._modal_overlay: tk.Toplevel | None = None
        self._modal_after: str | None = None
        self._modal_deadline = 0.0
        self._modal_duration = 0.0
        self._modal_stage = "waiting"
        self._modal_scene_list: list[str] = []
        self._modal_scene_index = 0
        self._modal_progress_canvas: tk.Canvas | None = None
        self._modal_progress_fill: int | None = None

        self._apply_theme()
        if i18n.first_run():
            self._choose_language()
        self._build_layout()
        self._apply_theme()
        self.refresh_ports(announce=False)
        self.after(100, self._poll)
        if qc_direct.available():
            self.after(600, self._auto_connect_tick)
        self.after(1500, self._check_updates)

    # ---------------------------------------------------------------- helpers
    def _apply_icon(self) -> None:
        """Aplica o ícone oficial: ICO no Windows (janela + barra de tarefas), PNG nos demais."""
        assets = ROOT / "assets"
        if sys.platform == "win32":
            ico = assets / "icon.ico"
            if ico.exists():
                try:
                    self.iconbitmap(default=str(ico))
                except tk.TclError:
                    pass
            return
        png = assets / "icon.png"
        if png.exists():
            try:
                self._icon_image = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._icon_image)
            except tk.TclError:
                pass

    def _button(
        self,
        parent,
        text: str,
        command,
        *,
        primary: bool = False,
        size: int = 12,
        padx: int = 12,
        pady: int = 5,
    ) -> tk.Button:
        if primary:
            bg, hover, fg = (
                PALETTE["primary"],
                PALETTE["primary_hover"],
                PALETTE["primary_text"],
            )
            border = PALETTE["primary_border"]
        else:
            bg, hover, fg = PALETTE["control"], PALETTE["hover"], PALETTE["text"]
            border = PALETTE["border"]
        return tk.Button(
            parent,
            text=text,
            command=command,
            font=font(size),
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground=PALETTE["disabled"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=border,
            highlightcolor=border,
            padx=padx,
            pady=pady,
            cursor="hand2",
        )

    def _label(
        self,
        parent,
        text: str | None = None,
        *,
        textvariable: tk.StringVar | None = None,
        size: int = 12,
        weight: str = "normal",
        mono: bool = False,
        fg: str | None = None,
        bg: str | None = None,
        anchor: str = "w",
        **kwargs,
    ) -> tk.Label:
        kwargs.setdefault("pady", 0)
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("highlightthickness", 0)
        return tk.Label(
            parent,
            text=text if textvariable is None else None,
            textvariable=textvariable,
            font=font(size, weight, mono),
            bg=bg or PALETTE["panel"],
            fg=fg or PALETTE["text"],
            anchor=anchor,
            **kwargs,
        )

    def _spinbox(
        self,
        parent,
        var: tk.Variable,
        *,
        from_: float,
        to: float,
        increment: float = 1,
        width: int = 64,
    ) -> tk.Spinbox:
        holder = tk.Frame(
            parent,
            bg=PALETTE["field"],
            width=width,
            height=28,
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
        )
        holder.pack_propagate(False)
        spin = tk.Spinbox(
            holder,
            from_=from_,
            to=to,
            increment=increment,
            textvariable=var,
            bg=PALETTE["field"],
            fg=PALETTE["text"],
            buttonbackground=PALETTE["control"],
            disabledbackground=PALETTE["field"],
            disabledforeground=PALETTE["disabled"],
            insertbackground=PALETTE["text"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            justify="right",
            font=font(12, mono=True),
        )
        spin.pack(fill="both", expand=True, padx=2, pady=0)
        return spin

    # ---------------------------------------------------------------- layout
    def _build_layout(self) -> None:
        self.configure(bg=PALETTE["canvas"])
        self._build_menubar()
        self._build_header()
        self._build_footer()
        body = tk.Frame(self, bg=PALETTE["canvas"])
        body.pack(fill="both", expand=True)
        right = tk.Frame(body, bg=PALETTE["canvas"])
        right.pack(side="left", fill="both", expand=True)
        self._build_action_bar(right)
        self.update_bar = tk.Frame(right, bg=PALETTE["canvas"])
        self._build_level_workspace(right)

    def _build_menubar(self) -> None:
        bar = tk.Frame(self, bg=PALETTE["panel"], height=28)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)
        tk.Frame(bar, bg=PALETTE["border"], height=1).pack(side="bottom", fill="x")

        def add_menu(key: str, items: list[tuple[str, object]]) -> None:
            label = i18n.tr(key)
            menubutton = tk.Menubutton(
                bar,
                text=label,
                bg=PALETTE["panel"],
                fg=PALETTE["text"],
                activebackground=PALETTE["hover"],
                activeforeground=PALETTE["text"],
                font=font(11),
                relief="flat",
                bd=0,
                highlightthickness=0,
                padx=10,
                pady=2,
                cursor="hand2",
            )
            menu = tk.Menu(
                menubutton,
                tearoff=0,
                bg=PALETTE["panel"],
                fg=PALETTE["text"],
                activebackground=PALETTE["hover"],
                activeforeground=PALETTE["text"],
                disabledforeground=PALETTE["disabled"],
                font=font(11),
                bd=0,
                relief="flat",
            )
            for text, command in items:
                menu.add_command(label=i18n.tr(text), command=command)
            menubutton.configure(menu=menu)
            menubutton.pack(side="left")
            self._menus[key] = (menubutton, menu)

        self._menus: dict[str, tuple[tk.Menubutton, tk.Menu]] = {}
        add_menu("File", [("Reload", self._direct_refresh), ("Exit", self.destroy)])
        add_menu(
            "Device",
            [
                ("Connect", self._direct_connect),
                ("Disconnect", self._direct_disconnect),
                ("Reload", self._direct_refresh),
            ],
        )
        add_menu("Capture", [("Test outputs", self.test_outputs)])
        add_menu("MIDI", [("Refresh ports", self.refresh_ports)])
        add_menu("Tools", [("Apply last leveling adjustments", self._direct_apply_levels)])
        add_menu(
            "Help",
            [
                ("What's new", self._open_update_notes),
                ("Open on GitHub", lambda: webbrowser.open(updates.WEB)),
                ("About", self._about),
            ],
        )

    def _build_header(self) -> None:
        header = tk.Frame(self, bg=PALETTE["panel"], height=44)
        header.pack(side="top", fill="x")
        header.pack_propagate(False)
        tk.Frame(header, bg=PALETTE["border"], height=1).pack(side="bottom", fill="x")
        row = tk.Frame(header, bg=PALETTE["panel"])
        row.pack(fill="both", expand=True, padx=14)

        self._label(row, "NKQCtone", size=14, weight="bold", anchor="w").pack(
            side="left", pady=8
        )
        tk.Frame(row, bg=PALETTE["border"], width=1, height=22).pack(
            side="left", padx=14, pady=10
        )

        self.usb_status_var = tk.StringVar(
            value=f"USB: {i18n.tr('Disconnected.')}"
        )
        self.midi_status_var = tk.StringVar(value="MIDI: —")
        self.coros_status_var = tk.StringVar(value="CorOS: —")
        for var in (self.usb_status_var, self.midi_status_var, self.coros_status_var):
            self._label(row, textvariable=var, size=11, fg=PALETTE["muted"]).pack(
                side="left", padx=(0, 16), pady=12
            )

        self.language_var = tk.StringVar(
            value=i18n.language_name(i18n.current_language())
        )
        self.language_combo = ttk.Combobox(
            row,
            textvariable=self.language_var,
            state="readonly",
            width=18,
            values=[i18n.language_name(code) for code in i18n.available()],
            font=font(11),
            style="Mono.TCombobox",
        )
        self.language_combo.pack(side="right", pady=8)
        self.language_combo.bind("<<ComboboxSelected>>", lambda _e: self._change_language())
        self._label(row, text=i18n.tr("Language"), size=11, fg=PALETTE["muted"]).pack(
            side="right", padx=(0, 8), pady=12
        )

    def _build_footer(self) -> None:
        footer = tk.Frame(self, bg=PALETTE["panel"], height=26)
        footer.pack(side="bottom", fill="x")
        footer.pack_propagate(False)
        tk.Frame(footer, bg=PALETTE["border"], height=1).pack(side="top", fill="x")
        row = tk.Frame(footer, bg=PALETTE["panel"])
        row.pack(fill="both", expand=True, padx=12)

        self.footer_conn_var = tk.StringVar(
            value=f"Quad Cortex: {i18n.tr('Disconnected.')} · MIDI: —"
        )
        self.footer_audio_var = tk.StringVar(value="Buffer 512 · 48 kHz")
        self.footer_update_var = tk.StringVar(value=i18n.tr("Up to date"))
        self._label(row, textvariable=self.footer_conn_var, size=11, fg=PALETTE["muted"]).pack(
            side="left", pady=4
        )
        self._label(
            row, text="  ·  ", size=11, fg=PALETTE["disabled"]
        ).pack(side="left", pady=4)
        self._label(row, textvariable=self.footer_audio_var, size=11, fg=PALETTE["muted"]).pack(
            side="left", pady=4
        )
        self._label(row, text=f"v{__version__}", size=11, fg=PALETTE["muted"]).pack(
            side="right", padx=(12, 0), pady=4
        )
        self._label(row, textvariable=self.footer_update_var, size=11, fg=PALETTE["muted"]).pack(
            side="right", pady=4
        )

    def _build_action_bar(self, parent) -> None:
        bar = tk.Frame(parent, bg=PALETTE["panel"], height=44)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        tk.Frame(bar, bg=PALETTE["border"], height=1).pack(side="top", fill="x")
        row = tk.Frame(bar, bg=PALETTE["panel"])
        row.pack(fill="both", expand=True, padx=12, pady=6)

        self.start_btn = self._button(
            row,
            i18n.tr("Start measurement"),
            self.start_session,
            primary=True,
            pady=4,
        )
        self.start_btn.pack(side="left")
        self.stop_btn = self._button(
            row, i18n.tr("Stop"), self.stop_session, pady=4
        )
        self.stop_btn.configure(state="disabled")
        self.stop_btn.pack(side="left", padx=8)

        self._bottom_progress = tk.Canvas(
            row,
            bg=PALETTE["track"],
            height=4,
            width=140,
            highlightthickness=0,
        )
        self._bottom_progress.pack(side="left", padx=(12, 0), pady=10)
        self._bottom_progress_fill = self._bottom_progress.create_rectangle(
            0, 0, 0, 4, fill=PALETTE["meter"], outline=""
        )

        self.status_label = self._label(
            row,
            textvariable=self.status_var,
            size=12,
            fg=PALETTE["muted"],
            anchor="e",
        )
        self.status_label.pack(side="right", fill="x", expand=True, padx=(16, 0))

    def _set_progress(self, value: float) -> None:
        value = max(0.0, min(100.0, float(value)))
        self.progress_var.set(value)
        canvas = getattr(self, "_bottom_progress", None)
        if canvas is None:
            return
        width = max(1, canvas.winfo_width())
        if width <= 1:
            width = 140
        canvas.coords(
            self._bottom_progress_fill, 0, 0, width * value / 100.0, 4
        )

    # ---------------------------------------------------------------- tema
    def _apply_theme(self) -> None:
        """Aplica a paleta monocromática e os estilos ttk."""
        palette = PALETTE
        self.configure(bg=palette["canvas"])
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            ".",
            background=palette["canvas"],
            foreground=palette["text"],
            font=font(12),
        )
        style.configure("TFrame", background=palette["canvas"])
        style.configure("TLabel", background=palette["canvas"], foreground=palette["text"])
        style.configure(
            "TButton",
            background=palette["control"],
            foreground=palette["text"],
            bordercolor=palette["border"],
            lightcolor=palette["control"],
            darkcolor=palette["control"],
            focuscolor=palette["control"],
            padding=(10, 5),
            relief="flat",
        )
        style.map(
            "TButton",
            background=[
                ("active", palette["hover"]),
                ("disabled", palette["field"]),
            ],
            foreground=[
                ("active", palette["text"]),
                ("disabled", palette["disabled"]),
            ],
        )
        style.configure(
            "Mono.TCombobox",
            fieldbackground=palette["field"],
            background=palette["control"],
            foreground=palette["text"],
            arrowcolor=palette["muted"],
            bordercolor=palette["border"],
            lightcolor=palette["field"],
            darkcolor=palette["field"],
            selectbackground=palette["field"],
            selectforeground=palette["text"],
            padding=(6, 4),
        )
        style.map(
            "Mono.TCombobox",
            fieldbackground=[("readonly", palette["field"])],
            foreground=[("readonly", palette["text"])],
            selectbackground=[("readonly", palette["field"])],
            selectforeground=[("readonly", palette["text"])],
            bordercolor=[("focus", palette["border_strong"])],
        )
        style.configure(
            "TCombobox",
            fieldbackground=palette["field"],
            background=palette["control"],
            foreground=palette["text"],
            arrowcolor=palette["muted"],
            bordercolor=palette["border"],
            lightcolor=palette["field"],
            darkcolor=palette["field"],
            selectbackground=palette["field"],
            selectforeground=palette["text"],
            padding=(6, 4),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", palette["field"])],
            foreground=[("readonly", palette["text"])],
            selectbackground=[("readonly", palette["field"])],
            selectforeground=[("readonly", palette["text"])],
            bordercolor=[("focus", palette["border_strong"])],
        )
        style.configure(
            "TSpinbox",
            fieldbackground=palette["field"],
            background=palette["control"],
            foreground=palette["text"],
            arrowcolor=palette["muted"],
            bordercolor=palette["border"],
            lightcolor=palette["field"],
            darkcolor=palette["field"],
            padding=3,
        )
        style.configure(
            "TCheckbutton",
            background=palette["panel"],
            foreground=palette["text"],
            indicatorbackground=palette["field"],
            indicatorforeground=palette["text"],
            bordercolor=palette["border"],
            upperbordercolor=palette["border"],
            lowerbordercolor=palette["border"],
        )
        style.map(
            "TCheckbutton",
            background=[("active", palette["panel"])],
            foreground=[("active", palette["text"])],
        )
        style.configure(
            "Mono.TNotebook",
            background=palette["canvas"],
            borderwidth=0,
            tabmargins=0,
        )
        style.layout(
            "Mono.TNotebook",
            [("Mono.TNotebook.client", {"sticky": "nswe"})],
        )
        style.configure(
            "TScrollbar",
            background=palette["control"],
            troughcolor=palette["canvas"],
            bordercolor=palette["canvas"],
            arrowcolor=palette["muted"],
            darkcolor=palette["control"],
            lightcolor=palette["control"],
        )
        style.configure(
            "TProgressbar",
            background=palette["meter"],
            troughcolor=palette["track"],
            bordercolor=palette["track"],
            lightcolor=palette["meter"],
            darkcolor=palette["meter"],
        )
        if sys.platform == "win32":
            self.update_idletasks()
            try:
                import ctypes

                hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
                value = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 20, ctypes.byref(value), ctypes.sizeof(value)
                )
            except Exception:  # noqa: BLE001 - a barra de título é cosmética
                pass

    # ---------------------------------------------------------------- atualização
    def _check_updates(self) -> None:
        """Consulta o GitHub em segundo plano; sem internet, segue normal."""

        def work() -> None:
            try:
                release = updates.check()
            except Exception:  # noqa: BLE001 - rede opcional
                return
            if release:
                self.post("update", release)

        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, release: dict) -> None:
        self._update_release = release
        version = release.get("version", "")
        self.update_label.set(
            i18n.tr("New version {version} available", version=version)
        )
        self.footer_update_var.set(
            i18n.tr("Update available: {version}", version=version)
        )
        if not self.update_bar.winfo_ismapped():
            self.update_bar.pack(
                fill="x", padx=12, pady=(8, 0), before=self._workspace
            )
        for child in self.update_bar.winfo_children():
            child.destroy()
        row = tk.Frame(self.update_bar, bg=PALETTE["panel"])
        row.pack(fill="x", padx=12, pady=6)
        self._label(
            row,
            textvariable=self.update_label,
            size=12,
            weight="bold",
            fg=PALETTE["text"],
            bg=PALETTE["panel"],
        ).pack(side="left")
        self._button(
            row,
            i18n.tr("What's new"),
            self._open_update_notes,
            size=11,
            pady=2,
        ).pack(side="right")
        self.update_bar.configure(
            bg=PALETTE["panel"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
        )

    def _open_update_notes(self) -> None:
        release = self._update_release or {}
        dialog = tk.Toplevel(self)
        dialog.title(i18n.tr("What's new"))
        dialog.configure(bg=PALETTE["canvas"])
        dialog.transient(self)
        body = tk.Frame(dialog, bg=PALETTE["canvas"], padx=14, pady=14)
        body.pack(fill="both", expand=True)
        texto = tk.Text(
            body,
            wrap="word",
            width=72,
            height=14,
            bg=PALETTE["field"],
            fg=PALETTE["text"],
            insertbackground=PALETTE["text"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
            font=font(11),
        )
        texto.insert("1.0", release.get("notes") or "")
        texto.configure(state="disabled")
        texto.pack(fill="both", expand=True)
        progresso_var = tk.DoubleVar(value=0.0)
        ttk.Progressbar(body, variable=progresso_var, maximum=100).pack(
            fill="x", pady=(8, 0)
        )
        estado = tk.StringVar(value="")
        self._label(
            body, textvariable=estado, size=11, fg=PALETTE["muted"], bg=PALETTE["canvas"]
        ).pack(anchor="w")
        botoes = tk.Frame(body, bg=PALETTE["canvas"])
        botoes.pack(fill="x", pady=(8, 0))
        anexo = updates.installer_asset(release)
        update_btn = self._button(
            botoes,
            i18n.tr("Update now"),
            lambda: self._download_and_install(
                dialog, anexo, progresso_var, estado
            ),
            primary=True,
            size=11,
        )
        update_btn.configure(state="normal" if anexo else "disabled")
        update_btn.pack(side="left")
        self._button(
            botoes,
            i18n.tr("Open on GitHub"),
            lambda: webbrowser.open(release.get("url") or updates.WEB),
            size=11,
        ).pack(side="left", padx=8)
        self._button(
            botoes, i18n.tr("Close"), dialog.destroy, size=11
        ).pack(side="right")

    def _download_and_install(self, dialog, anexo, progresso_var, estado) -> None:
        """Baixa o instalador da release e abre para atualizar (o app fecha)."""
        if not anexo or not anexo.get("url"):
            return
        destino = Path(tempfile.gettempdir()) / anexo["name"]

        def mostrar_progresso(valor: float) -> None:
            progresso_var.set(valor)

        def work() -> None:
            try:
                updates.download(
                    anexo["url"],
                    destino,
                    progresso=lambda valor: self.after(
                        0, lambda: mostrar_progresso(valor)
                    ),
                )
            except Exception as exc:  # noqa: BLE001 - mostra na janela
                self.after(
                    0,
                    lambda: estado.set(
                        i18n.tr("Download failed: {error}", error=exc)
                    ),
                )
                return
            self.after(0, lambda: self._run_installer(dialog, destino))

        estado.set(i18n.tr("Downloading update..."))
        threading.Thread(target=work, daemon=True).start()

    def _run_installer(self, dialog, caminho: Path) -> None:
        if not messagebox.askyesno(
            i18n.tr("Update"),
            i18n.tr(
                "The installer was downloaded. The app will close and the installer "
                "will open. Continue?"
            ),
        ):
            return
        try:
            startupinfo, creationflags = None, 0
            if sys.platform == "win32":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.swShow = subprocess.SW_HIDE
                creationflags = subprocess.CREATE_NO_WINDOW
            subprocess.Popen(
                [str(caminho), "/SILENT", "/NORESTART"],
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
        except OSError as exc:
            messagebox.showerror(i18n.tr("Update"), str(exc))
            return
        dialog.destroy()
        self.destroy()

    def _about(self) -> None:
        messagebox.showinfo(
            "NKQC Level",
            f"NKQC Level v{__version__}\n"
            + i18n.tr(
                "Levels the scenes of the Quad Cortex by measuring the real audio over USB."
            ),
        )

    # ---------------------------------------------------------------- idioma
    def _choose_language(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("NKQC Level")
        dialog.configure(bg=PALETTE["canvas"])
        dialog.transient(self)
        body = tk.Frame(dialog, bg=PALETTE["canvas"], padx=18, pady=18)
        body.pack(fill="both", expand=True)
        self._label(
            body,
            text=i18n.tr("Choose your language"),
            size=14,
            weight="bold",
            bg=PALETTE["canvas"],
        ).pack(anchor="w")
        var = tk.StringVar(value=i18n.language_name(i18n.system_language()))
        combo = ttk.Combobox(
            body,
            textvariable=var,
            state="readonly",
            width=24,
            values=[i18n.language_name(code) for code in i18n.available()],
            font=font(12),
            style="Mono.TCombobox",
        )
        combo.pack(anchor="w", pady=10)

        def confirm() -> None:
            code = next(
                (c for c in i18n.available() if i18n.language_name(c) == var.get()),
                i18n.DEFAULT_LANGUAGE,
            )
            i18n.set_language(code)
            dialog.destroy()

        self._button(body, "OK", confirm, primary=True).pack(anchor="e")
        dialog.grab_set()
        self.wait_window(dialog)

    def _change_language(self) -> None:
        nome = self.language_var.get()
        code = next(
            (c for c in i18n.available() if i18n.language_name(c) == nome),
            i18n.current_language(),
        )
        i18n.set_language(code)
        self._restart_ui()

    def _restart_ui(self) -> None:
        """Refaz a interface depois de trocar o idioma."""
        if self.busy:
            messagebox.showinfo(
                "NKQC Level",
                i18n.tr("Stop the measurement before changing the language."),
            )
            return
        self._close_modal()
        for child in self.winfo_children():
            child.destroy()
        self.status_var = tk.StringVar(value=i18n.tr("Ready."))
        self.progress_var = tk.DoubleVar(value=0.0)
        self.update_label = tk.StringVar(value="")
        self._build_layout()
        self._apply_theme()
        self.refresh_ports(announce=False)
        if self._update_release:
            self._show_update(self._update_release)

    # ---------------------------------------------------------------- cards
    def _card(self, parent, title: str | None = None) -> tuple[tk.Frame, tk.Frame]:
        card = tk.Frame(
            parent,
            bg=PALETTE["panel"],
            highlightbackground=PALETTE["border_strong"],
            highlightthickness=1,
        )
        inner = tk.Frame(card, bg=PALETTE["panel"])
        inner.pack(fill="both", expand=True, padx=14, pady=8)
        if title:
            self._label(
                inner,
                text=title,
                size=11,
                weight="bold",
                fg=PALETTE["muted"],
            ).pack(fill="x", pady=(0, 4))
        return card, inner

    def _build_level_workspace(self, parent) -> None:
        # O Notebook existe só como referência lógica da única aba "Leveling"
        # (compatível com os testes); o conteúdo visível é montado no frame abaixo.
        self.notebook = ttk.Notebook(parent, style="Mono.TNotebook")
        tab = tk.Frame(self.notebook, bg=PALETTE["canvas"])
        self.notebook.add(tab, text=i18n.tr("Leveling"))
        self._workspace = tk.Frame(parent, bg=PALETTE["canvas"])
        self._workspace.pack(fill="both", expand=True, padx=12, pady=(12, 0))
        wrap = tk.Frame(self._workspace, bg=PALETTE["canvas"])
        wrap.pack(fill="both", expand=True, pady=(0, 12))
        self._card_connection(wrap)
        self._card_layout(wrap)
        self._card_measurement(wrap)
        self._card_monitor(wrap)

    def _card_connection(self, parent) -> None:
        card, inner = self._card(parent)
        card.pack(fill="x", pady=(0, 12))
        top = tk.Frame(inner, bg=PALETTE["panel"])
        top.pack(fill="x")
        self._label(
            top,
            text=i18n.tr("Quad Cortex connection"),
            size=11,
            weight="bold",
            fg=PALETTE["muted"],
        ).pack(side="left")
        self._label(
            top,
            text="  ·  USB/HID 0x152a:0x888a / 0x892f",
            size=11,
            fg=PALETTE["disabled"],
        ).pack(side="left")

        row = tk.Frame(inner, bg=PALETTE["panel"])
        row.pack(fill="x", pady=(2, 0))
        self.direct_status_var = tk.StringVar(
            value=i18n.tr("Disconnected.")
            if qc_direct.available()
            else qc_direct.install_hint()
        )
        self.direct_info_var = tk.StringVar(value="")
        self._label(
            row, textvariable=self.direct_status_var, size=13, weight="bold"
        ).pack(side="left")
        self._label(
            row, textvariable=self.direct_info_var, size=11, fg=PALETTE["muted"]
        ).pack(side="left", padx=(12, 0))
        self.direct_toggle_btn = self._button(
            row,
            i18n.tr("Connect"),
            self._direct_toggle,
            primary=True,
            pady=4,
        )
        self.direct_toggle_btn.pack(side="right")

        bottom = tk.Frame(inner, bg=PALETTE["panel"])
        bottom.pack(fill="x", pady=(2, 0))
        self.direct_preset_var = tk.StringVar(value=i18n.tr("Preset: —"))
        self.direct_scene_var = tk.StringVar(value=i18n.tr("Current scene: —"))
        self._label(
            bottom, textvariable=self.direct_preset_var, size=11, fg=PALETTE["muted"]
        ).pack(side="left")
        self._label(
            bottom, textvariable=self.direct_scene_var, size=11, fg=PALETTE["muted"]
        ).pack(side="left", padx=(16, 0))

    def _card_layout(self, parent) -> None:
        card, inner = self._card(
            parent, i18n.tr("Preset layout")
        )
        card.pack(fill="x", pady=(0, 12))
        self.direct_row_var = tk.IntVar(value=-1)
        self.direct_col_var = tk.IntVar(value=-1)
        self.direct_cells: dict[tuple[int, int], int] = {}
        self._direct_slot_items: dict[tuple[int, int], tuple[int, int]] = {}
        self.direct_canvas = tk.Canvas(
            inner,
            bg=PALETTE["panel"],
            height=124,
            highlightthickness=0,
        )
        self.direct_canvas.pack(fill="x")
        self.direct_canvas.bind("<Configure>", self._direct_canvas_resized)
        self.direct_target_var = tk.StringVar(
            value=i18n.tr("Output volume mode: no Gain block is needed.")
        )
        self._label(
            inner, textvariable=self.direct_target_var, size=11, fg=PALETTE["muted"]
        ).pack(fill="x", pady=(4, 0))
        self._direct_blocks_by_cell: dict[tuple[int, int], dict] = {}
        self._direct_chains: dict[int, dict] = {}
        self._direct_fill_grid([])

    def _card_measurement(self, parent) -> None:
        card, inner = self._card(parent, i18n.tr("Measurement & Leveling"))
        card.pack(fill="x")
        body = tk.Frame(inner, bg=PALETTE["panel"])
        body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg=PALETTE["panel"])
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))
        tk.Frame(body, bg=PALETTE["border"], width=1).pack(side="left", fill="y", padx=(0, 12))
        right = tk.Frame(body, bg=PALETTE["panel"])
        right.pack(side="left", fill="both", expand=True)

        # Cenas A-H
        scenes_row = tk.Frame(left, bg=PALETTE["panel"])
        scenes_row.pack(fill="x", pady=(8, 2))
        self._label(scenes_row, i18n.tr("Scenes"), size=11, fg=PALETTE["muted"]).pack(
            side="left", padx=(0, 8)
        )
        self.scene_vars: dict[str, tk.BooleanVar] = {}
        for letter in SCENES:
            var = tk.BooleanVar(value=letter in "ABCD")
            self.scene_vars[letter] = var
            tk.Checkbutton(
                scenes_row,
                text=letter,
                variable=var,
                bg=PALETTE["panel"],
                fg=PALETTE["text"],
                selectcolor=PALETTE["field"],
                activebackground=PALETTE["panel"],
                activeforeground=PALETTE["text"],
                highlightthickness=0,
                bd=0,
                font=font(12, mono=True),
                padx=1,
                pady=0,
                cursor="hand2",
            ).pack(side="left", padx=1)

        # Ajustes da medição
        grid = tk.Frame(left, bg=PALETTE["panel"])
        grid.pack(fill="x", pady=(4, 0))
        self.seconds_var = tk.DoubleVar(value=4.0)
        self.settle_var = tk.DoubleVar(value=1.5)

        self._label(
            grid, i18n.tr("Seconds per scene"), size=11, fg=PALETTE["muted"]
        ).grid(row=0, column=0, sticky="w", pady=2)
        sec_spin = self._spinbox(
            grid, self.seconds_var, from_=2, to=60, increment=1, width=64
        )
        sec_spin.master.grid(row=0, column=1, sticky="w", padx=(6, 14), pady=2)
        self._label(
            grid, i18n.tr("Wait after scene change (s)"), size=11, fg=PALETTE["muted"]
        ).grid(row=0, column=2, sticky="w", pady=2)
        settle_spin = self._spinbox(
            grid, self.settle_var, from_=0, to=10, increment=0.5, width=64
        )
        settle_spin.master.grid(row=0, column=3, sticky="w", padx=(6, 0), pady=2)

        self._label(grid, i18n.tr("MIDI port"), size=11, fg=PALETTE["muted"]).grid(
            row=1, column=0, sticky="w", pady=2
        )
        self.port_combo = ttk.Combobox(
            grid,
            textvariable=self.port_var,
            state="readonly",
            width=24,
            font=font(11),
            style="Mono.TCombobox",
        )
        self.port_combo.grid(
            row=1, column=1, columnspan=2, sticky="ew", padx=(6, 6), pady=2
        )
        self._button(
            grid, "↻", self.refresh_ports, size=12, padx=7, pady=1
        ).grid(row=1, column=3, sticky="w", pady=2)

        self._label(grid, i18n.tr("Channel"), size=11, fg=PALETTE["muted"]).grid(
            row=2, column=0, sticky="w", pady=2
        )
        ch_spin = self._spinbox(
            grid, self.channel_var, from_=1, to=16, increment=1, width=64
        )
        ch_spin.master.grid(row=2, column=1, sticky="w", padx=(6, 14), pady=2)
        self.wait_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            grid,
            text=i18n.tr("Ask for confirmation only on the first scene"),
            variable=self.wait_var,
            bg=PALETTE["panel"],
            fg=PALETTE["text"],
            selectcolor=PALETTE["field"],
            activebackground=PALETTE["panel"],
            activeforeground=PALETTE["text"],
            highlightthickness=0,
            bd=0,
            font=font(11),
            anchor="w",
            cursor="hand2",
        ).grid(row=2, column=2, columnspan=2, sticky="w", pady=2)

        self._label(
            grid, i18n.tr("Apply adjustments to"), size=11, fg=PALETTE["muted"]
        ).grid(row=3, column=0, sticky="w", pady=2)
        mode_frame = tk.Frame(grid, bg=PALETTE["panel"])
        mode_frame.grid(
            row=4, column=1, columnspan=3, sticky="w", padx=(6, 0), pady=2
        )
        for value, key in (
            ("lane", "Output volume (-40 to +12 dB)"),
            ("gain", "Gain block"),
        ):
            tk.Radiobutton(
                mode_frame,
                text=i18n.tr(key),
                variable=self.apply_mode_var,
                value=value,
                command=self._on_apply_mode_change,
                bg=PALETTE["panel"],
                fg=PALETTE["text"],
                selectcolor=PALETTE["field"],
                activebackground=PALETTE["panel"],
                activeforeground=PALETTE["text"],
                highlightthickness=0,
                bd=0,
                font=font(11),
                anchor="w",
                cursor="hand2",
            ).pack(side="left", padx=(0, 12))

        self._label(
            grid, i18n.tr("Level reference"), size=11, fg=PALETTE["muted"]
        ).grid(row=5, column=0, sticky="w", pady=2)
        ref_frame = tk.Frame(grid, bg=PALETTE["panel"])
        ref_frame.grid(
            row=5, column=1, columnspan=3, sticky="w", padx=(6, 0), pady=2
        )
        for value, key in (
            ("target", "Fixed RMS target"),
            ("mid", "Middle of the scenes"),
        ):
            tk.Radiobutton(
                ref_frame,
                text=i18n.tr(key),
                variable=self.level_reference_var,
                value=value,
                command=self._on_level_settings_change,
                bg=PALETTE["panel"],
                fg=PALETTE["text"],
                selectcolor=PALETTE["field"],
                activebackground=PALETTE["panel"],
                activeforeground=PALETTE["text"],
                highlightthickness=0,
                bd=0,
                font=font(11),
                anchor="w",
                cursor="hand2",
            ).pack(side="left", padx=(0, 12))

        self._label(
            grid, i18n.tr("RMS target (dBFS)"), size=11, fg=PALETTE["muted"]
        ).grid(row=6, column=0, sticky="w", pady=2)
        self.level_target_spin = self._spinbox(
            grid,
            self.level_target_var,
            from_=RMS_TARGET_MIN,
            to=RMS_TARGET_MAX,
            increment=1,
            width=64,
        )
        self.level_target_spin.master.grid(
            row=6, column=1, sticky="w", padx=(6, 14), pady=2
        )
        self._label(
            grid, i18n.tr("Peak ceiling (dBFS)"), size=11, fg=PALETTE["muted"]
        ).grid(row=6, column=2, sticky="w", pady=2)
        self.peak_ceiling_spin = self._spinbox(
            grid,
            self.peak_ceiling_var,
            from_=PEAK_CEILING_MIN,
            to=PEAK_CEILING_MAX,
            increment=0.1,
            width=64,
        )
        self.peak_ceiling_spin.master.grid(
            row=6, column=3, sticky="w", padx=(6, 0), pady=2
        )
        self.level_target_spin.configure(
            state="disabled" if self.level_reference_var.get() == "mid" else "normal"
        )
        for widget in (self.level_target_spin, self.peak_ceiling_spin):
            widget.bind("<FocusOut>", self._on_level_settings_change)
            widget.bind("<Return>", self._on_level_settings_change)

        # Tabela de cenas
        table_frame = tk.Frame(right, bg=PALETTE["panel"])
        table_frame.pack(fill="x")
        headers = ("Scene", "Level", "RMS", "Peak", "Adjustment")
        for column, header in enumerate(headers):
            self._label(
                table_frame,
                i18n.tr(header),
                size=11,
                fg=PALETTE["muted"],
                anchor="w" if column < 2 else "e",
            ).grid(
                row=0,
                column=column,
                sticky="w" if column < 2 else "e",
                padx=(0 if column == 0 else 6, 0),
                pady=(0, 1),
            )
        self.scene_rms_vars: dict[str, tk.StringVar] = {}
        self.scene_peak_vars: dict[str, tk.StringVar] = {}
        self.scene_adj_vars: dict[str, tk.StringVar] = {}
        self._scene_bars: dict[str, tk.Canvas] = {}
        for index, letter in enumerate(SCENES, start=1):
            self._label(
                table_frame, letter, size=12, weight="bold", mono=True
            ).grid(row=index, column=0, sticky="w", pady=0)
            bar = tk.Canvas(
                table_frame,
                bg=PALETTE["track"],
                width=110,
                height=10,
                highlightthickness=0,
            )
            bar.grid(row=index, column=1, sticky="w", padx=(6, 8), pady=0)
            self._scene_bars[letter] = bar
            rms_var = tk.StringVar(value="—")
            peak_var = tk.StringVar(value="—")
            adj_var = tk.StringVar(value="—")
            self.scene_rms_vars[letter] = rms_var
            self.scene_peak_vars[letter] = peak_var
            self.scene_adj_vars[letter] = adj_var
            self._label(
                table_frame,
                textvariable=rms_var,
                size=11,
                mono=True,
                anchor="e",
                width=6,
            ).grid(row=index, column=2, sticky="e", padx=(0, 4), pady=0)
            self._label(
                table_frame,
                textvariable=peak_var,
                size=11,
                mono=True,
                anchor="e",
                width=6,
            ).grid(row=index, column=3, sticky="e", padx=(0, 4), pady=0)
            self._label(
                table_frame,
                textvariable=adj_var,
                size=11,
                mono=True,
                anchor="e",
                width=9,
            ).grid(row=index, column=4, sticky="e", pady=0)
        table_frame.columnconfigure(1, weight=1)

        self.level_warning_var = tk.StringVar(value="")
        self.level_warning_label = self._label(
            right,
            textvariable=self.level_warning_var,
            size=11,
            fg=PALETTE["text"],
            anchor="w",
            justify="left",
            wraplength=430,
        )
        self.level_warning_label.pack(fill="x", pady=(6, 0))

        actions = tk.Frame(right, bg=PALETTE["panel"])
        actions.pack(fill="x", pady=(8, 0))
        self._button(
            actions, i18n.tr("Test outputs"), self.test_outputs, size=11, pady=4
        ).pack(side="left")
        self._button(
            actions,
            i18n.tr("Apply last leveling adjustments"),
            self._direct_apply_levels,
            primary=True,
            size=11,
            pady=4,
        ).pack(side="left", padx=6)
        self._button(
            actions, i18n.tr("Reload"), self._direct_refresh, size=11, pady=4
        ).pack(side="left")

    def _card_monitor(self, parent) -> None:
        """VU meter grande da tela principal, ligado à saída escolhida para nivelar."""
        card, inner = self._card(parent)
        card.pack(fill="both", expand=True, pady=(12, 0))

        top = tk.Frame(inner, bg=PALETTE["panel"])
        top.pack(fill="x")
        self._label(
            top, i18n.tr("Output monitor"), size=11, weight="bold", fg=PALETTE["muted"]
        ).pack(side="left")
        self._label(
            top, "  ·  ", size=11, fg=PALETTE["disabled"]
        ).pack(side="left")
        self._label(
            top, i18n.tr("Output to level"), size=11, fg=PALETTE["muted"]
        ).pack(side="left")
        self.level_output_var = tk.StringVar(value=OUTPUT_PAIRS[0])
        self.level_output_combo = ttk.Combobox(
            top,
            textvariable=self.level_output_var,
            state="readonly",
            width=8,
            values=list(OUTPUT_OPTIONS),
            font=font(11),
            style="Mono.TCombobox",
        )
        self.level_output_combo.pack(side="left", padx=(8, 18))
        self.level_output_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_level_output_change()
        )
        self.monitor_rms_var = tk.StringVar(value="—")
        self.monitor_peak_var = tk.StringVar(value="—")
        for label, var in (
            ("RMS", self.monitor_rms_var),
            ("Peak", self.monitor_peak_var),
        ):
            self._label(top, label, size=11, fg=PALETTE["muted"]).pack(
                side="left", padx=(0, 4)
            )
            self._label(
                top, textvariable=var, size=12, mono=True, width=7
            ).pack(side="left", padx=(0, 16))

        self.monitor_vu_canvas = tk.Canvas(
            inner, bg=PALETTE["panel"], height=70, highlightthickness=0
        )
        self.monitor_vu_canvas.pack(fill="both", expand=True, pady=(6, 0))
        self.monitor_vu_canvas.bind("<Configure>", lambda _e: self._draw_monitor_vu())
        self._monitor_rms: float | None = None
        self._monitor_peak: float | None = None
        self._draw_monitor_vu()

    def _level_output(self) -> tuple[str, str, int | None]:
        """Saída escolhida para nivelar: (rótulo, dispositivo dshow, canal)."""
        output = self.level_output_var.get()
        if output not in OUTPUT_OPTIONS:
            output = OUTPUT_PAIRS[0]
        return (output, output_device(output), output_channel(output))

    def _apply_mode(self) -> str:
        return "gain" if self.apply_mode_var.get() == "gain" else "lane"

    def _read_level_settings(self):
        """Lê e valida (referência, alvo RMS, teto de pico) da UI."""
        reference = (
            "mid" if self.level_reference_var.get() == "mid" else "target"
        )
        try:
            target = float(self.level_target_var.get())
            ceiling = float(self.peak_ceiling_var.get())
        except (tk.TclError, ValueError):
            return None, i18n.tr(
                "Enter valid numeric values for the RMS target and peak ceiling."
            )
        if not math.isfinite(target) or not RMS_TARGET_MIN <= target <= RMS_TARGET_MAX:
            return None, i18n.tr("RMS target must be between -60 and 0 dBFS.")
        if (
            not math.isfinite(ceiling)
            or not PEAK_CEILING_MIN <= ceiling <= PEAK_CEILING_MAX
        ):
            return None, i18n.tr("Peak ceiling must be between -24 and 0 dBFS.")
        return (reference, target, ceiling), None

    def _level_plan(self, rows: list[dict]) -> dict:
        settings, _error = self._read_level_settings()
        if settings is None:
            settings = ("target", RMS_TARGET_DEFAULT, PEAK_LIMIT_DB)
        reference, target, ceiling = settings
        return scene_gains(
            rows,
            peak_limit=ceiling,
            target_db=target if reference == "target" else None,
        )

    def _on_level_settings_change(self, *_args) -> None:
        if hasattr(self, "level_target_spin"):
            self.level_target_spin.configure(
                state=(
                    "disabled"
                    if self.level_reference_var.get() == "mid"
                    else "normal"
                )
            )
        settings, error = self._read_level_settings()
        if settings is None:
            return
        reference, target, ceiling = settings
        data = i18n.settings()
        data["level_reference"] = reference
        data["rms_target_db"] = float(target)
        data["peak_ceiling_db"] = float(ceiling)
        try:
            i18n.save_settings(data)
        except OSError:
            pass
        if self.last_rows:
            self._update_scene_table(self.last_rows)

    def _on_apply_mode_change(self) -> None:
        if self._apply_mode() == "lane":
            if hasattr(self, "direct_row_var"):
                self.direct_row_var.set(-1)
                self.direct_col_var.set(-1)
            if hasattr(self, "direct_target_var"):
                self.direct_target_var.set(
                    i18n.tr("Output volume mode: no Gain block is needed.")
                )
            self._direct_highlight()
            return
        if hasattr(self, "direct_target_var"):
            self.direct_target_var.set(
                i18n.tr("Gain target: pick an empty spot in the layout above.")
            )
        if (
            self.direct is not None
            and getattr(self.direct, "connected", False)
            and not getattr(self, "direct_busy", False)
        ):
            self._direct_refresh()

    def _start_live_monitor(self, *, force: bool = False) -> LiveCapture | None:
        """Mantém um ffmpeg contínuo na saída escolhida alimentando o VU."""
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            self._stop_live_monitor()
            return None
        output, device, channel = self._level_output()
        key = (ffmpeg, device, channel, output)
        current = getattr(self, "_live_monitor", None)
        if (
            not force
            and current is not None
            and getattr(current, "alive", True)
            and getattr(self, "_monitor_key", None) == key
        ):
            return current
        self._stop_live_monitor()
        monitor = LiveCapture(ffmpeg, device, channel, self.post, output)
        self._live_monitor = monitor
        self._monitor_key = key
        monitor.start()
        return monitor

    def _stop_live_monitor(self) -> None:
        monitor = getattr(self, "_live_monitor", None)
        self._live_monitor = None
        self._monitor_key = None
        if monitor is not None:
            try:
                monitor.close()
            except Exception:  # noqa: BLE001 - fechar nunca derruba a UI
                pass

    def _draw_monitor_vu(self) -> None:
        canvas = getattr(self, "monitor_vu_canvas", None)
        if canvas is None:
            return
        draw_vu_meter(
            canvas,
            getattr(self, "_monitor_rms", None),
            getattr(self, "_monitor_peak", None),
        )

    def _on_level_output_change(self) -> None:
        self._monitor_rms = None
        self._monitor_peak = None
        if hasattr(self, "monitor_rms_var"):
            self.monitor_rms_var.set("—")
            self.monitor_peak_var.set("—")
        self._draw_monitor_vu()
        rows = self.last_rows or []
        if rows and hasattr(self, "level_output_var"):
            output = self.level_output_var.get()
            self._update_scene_table(
                [row for row in rows if row.get("pair") == output]
            )
        if hasattr(self, "status_var"):
            self.status_var.set(
                i18n.tr(
                    "Output {pair} selected for leveling.",
                    pair=self.level_output_var.get(),
                )
            )
        if (
            self.direct is not None
            and getattr(self.direct, "connected", False)
        ) or getattr(self, "_live_monitor", None) is not None:
            self._start_live_monitor(force=True)

    # ------------------------------------------------------------- QC direto
    PORT_IN = {1: "IN 1", 2: "IN 2", 3: "IN 3", 4: "IN 4", 5: "IN 5", 6: "IN 6", 12: "USB 5/6"}
    PORT_OUT = {2: "Out 3/4", 4: "Out 1", 14: "USB 5/6", 16: "Row 3", 19: "Multi Out"}

    def _slot_colors(self, row: int, column: int) -> tuple[str, str, str]:
        block = self._direct_blocks_by_cell.get((row, column))
        if block is None:
            return PALETTE["field"], PALETTE["border"], PALETTE["disabled"]
        if block.get("hash") == 16005:
            return PALETTE["primary"], PALETTE["primary_border"], PALETTE["primary_text"]
        return PALETTE["control"], PALETTE["border_strong"], PALETTE["text"]

    def _direct_canvas_resized(self, event) -> None:
        if abs(event.width - getattr(self, "_direct_canvas_width", 0)) < 12:
            return
        self._direct_canvas_width = event.width
        self._direct_fill_grid(getattr(self, "_direct_blocks", []))

    def _direct_pick_at(self, row: int, x: int) -> None:
        xs = getattr(self, "_direct_xs", [])
        if not xs:
            return
        column = min(range(8), key=lambda index: abs(xs[index] - x))
        self._direct_pick_cell(row, column)

    def _direct_fill_grid(self, blocks: list[dict], chains: list[dict] | None = None) -> None:
        """Desenha o grid 4x8 monocromático: In 1-4 -> slots -> Out 1+2/3+4."""
        self._direct_blocks_by_cell = {
            (block["row"], block["column"]): block for block in blocks
        }
        if chains is not None:
            self._direct_chains = {chain["row"]: chain for chain in chains}
        canvas = getattr(self, "direct_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        self.direct_cells = {}
        self._direct_slot_items = {}
        width = canvas.winfo_width()
        if width < 200:
            width = getattr(self, "_direct_canvas_width", 900)
        left, right = 54, 72
        usable = max(width - left - right, 160)
        cell_width = usable / 8.0
        self._direct_xs = [left + cell_width * (column + 0.5) for column in range(8)]
        top, pitch = 14, 28
        self._direct_ys = [top + row * pitch for row in range(4)]
        xs, ys = self._direct_xs, self._direct_ys

        for row in range(4):
            y = ys[row]
            tag = f"line{row}"
            canvas.create_line(
                left - 6,
                y,
                width - right + 6,
                y,
                fill=PALETTE["border_strong"],
                width=1,
                tags=(tag,),
            )
            canvas.create_text(
                8,
                y,
                text=f"In {row + 1}",
                anchor="w",
                fill=PALETTE["muted"],
                font=font(11),
                tags=(tag,),
            )
            out_label = "Out 1+2" if row in (0, 2) else "Out 3+4"
            canvas.create_text(
                width - 8,
                y,
                text=out_label,
                anchor="e",
                fill=PALETTE["muted"],
                font=font(11),
                tags=(tag,),
            )

        half_height = 12
        for row in range(4):
            for column in range(8):
                block = self._direct_blocks_by_cell.get((row, column))
                x, y = xs[column], ys[row]
                half_width = min(cell_width / 2.0 - 3, 32)
                fill, outline, fg = self._slot_colors(row, column)
                if block is None:
                    text = "+"
                    text_font = font(13, "bold", mono=True)
                elif block.get("hash") == 16005:
                    text = "GAIN"
                    text_font = font(11, "bold")
                else:
                    text = block["name"].split(" [")[0][:9]
                    text_font = font(11)
                tag = f"slot_{row}_{column}"
                rect = round_rect(
                    canvas,
                    x - half_width,
                    y - half_height,
                    x + half_width,
                    y + half_height,
                    radius=4,
                    fill=fill,
                    outline=outline,
                    width=1,
                    tags=(tag,),
                )
                txt = canvas.create_text(
                    x, y, text=text, fill=fg, font=text_font, tags=(tag,)
                )
                self.direct_cells[(row, column)] = rect
                self._direct_slot_items[(row, column)] = (rect, txt)
                canvas.tag_bind(
                    tag,
                    "<Button-1>",
                    lambda _event, r=row, c=column: self._direct_pick_cell(r, c),
                )
                canvas.tag_bind(
                    tag,
                    "<Enter>",
                    lambda _event, r=row, c=column: self._slot_hover(r, c, True),
                )
                canvas.tag_bind(
                    tag,
                    "<Leave>",
                    lambda _event, r=row, c=column: self._slot_hover(r, c, False),
                )
        self._direct_highlight()

    def _slot_hover(self, row: int, column: int, entering: bool) -> None:
        item = getattr(self, "_direct_slot_items", {}).get((row, column))
        if not item:
            return
        if (row, column) == (self.direct_row_var.get(), self.direct_col_var.get()):
            return
        canvas = getattr(self, "direct_canvas", None)
        if canvas is None:
            return
        rect, _txt = item
        if entering:
            fill = (
                PALETTE["hover"]
                if (row, column) in self._direct_blocks_by_cell
                else PALETTE["control"]
            )
        else:
            fill = self._slot_colors(row, column)[0]
        canvas.itemconfigure(rect, fill=fill)

    def _direct_canvas_click(self, event) -> None:
        ys = getattr(self, "_direct_ys", [])
        if not ys:
            return
        row = min(range(len(ys)), key=lambda index: abs(ys[index] - event.y))
        self._direct_pick_at(row, event.x)

    def _direct_highlight(self) -> None:
        row, column = self.direct_row_var.get(), self.direct_col_var.get()
        canvas = getattr(self, "direct_canvas", None)
        if canvas is None:
            return
        for (r, c), (rect, _txt) in getattr(self, "_direct_slot_items", {}).items():
            fill, outline, _fg = self._slot_colors(r, c)
            block = self._direct_blocks_by_cell.get((r, c))
            width = 1
            if (r, c) == (row, column):
                outline = (
                    PALETTE["text"] if block is None else PALETTE["primary_border"]
                )
                width = 2
            canvas.itemconfigure(rect, fill=fill, outline=outline, width=width)

    def _direct_pick_cell(self, row: int, column: int) -> None:
        if self._apply_mode() == "lane":
            self.direct_row_var.set(-1)
            self.direct_col_var.set(-1)
            self.direct_target_var.set(
                i18n.tr("Output volume mode: no Gain block is needed.")
            )
            self._direct_highlight()
            return
        block = self._direct_blocks_by_cell.get((row, column))
        if block is None:
            self.direct_row_var.set(row)
            self.direct_col_var.set(column)
            self.direct_target_var.set(
                i18n.tr(
                    "Gain target: row {row}, column {column} (empty)",
                    row=row,
                    column=column,
                )
            )
            if self.direct is not None and self.direct.connected:
                self.direct_target_var.set(
                    i18n.tr(
                        "Creating the Gain block at {row},{column}...",
                        row=row,
                        column=column,
                    )
                )
                self._run_direct(
                    i18n.tr(
                        "Adding Gain at {row},{column}...", row=row, column=column
                    ),
                    lambda: self.direct.ensure_gain(row, column),
                    self._direct_gain_added,
                )
        elif block.get("hash") == 16005:
            self.direct_row_var.set(row)
            self.direct_col_var.set(column)
            self.direct_target_var.set(
                i18n.tr(
                    "Gain target: row {row}, column {column} (existing Gain)",
                    row=row,
                    column=column,
                )
            )
        else:
            self.direct_target_var.set(
                i18n.tr(
                    "Row {row}, column {column}: '{name}' - pick an empty spot for the Gain.",
                    row=row,
                    column=column,
                    name=block["name"],
                )
            )
        self._direct_highlight()

    def _direct_gain_added(self, message: str) -> None:
        self.direct_target_var.set(message)
        self._direct_refresh()

    def _run_direct(self, label: str, action, on_done=None) -> None:
        if self.direct_busy:
            return
        if self.direct is None or not self.direct.connected:
            messagebox.showinfo(
                "NKQC Level", i18n.tr("Connect to the Quad Cortex first.")
            )
            return
        self.direct_busy = True
        self.direct_status_var.set(label)

        def work() -> None:
            try:
                result, error = action(), None
            except Exception as exc:  # noqa: BLE001 - mostra na UI
                result, error = None, exc
            self.post("direct", (on_done, result, error))

        threading.Thread(target=work, daemon=True).start()

    def _direct_toggle(self) -> None:
        if self.direct is not None and self.direct.connected:
            self._direct_disconnect()
        else:
            self._auto_connect = True
            self._direct_connect()

    def _refresh_connection_labels(self) -> None:
        connected = self.direct is not None and self.direct.connected
        state = i18n.tr("Connected.") if connected else i18n.tr("Disconnected.")
        self.usb_status_var.set(f"USB: {state}")
        port = self.port_var.get().strip()
        self.footer_conn_var.set(
            f"Quad Cortex: {state} · MIDI: {port if port else '—'}"
        )

    def _direct_connect(self, silent: bool = False, background: bool = False) -> None:
        if not qc_direct.available():
            if not silent:
                messagebox.showinfo("NKQC Level", qc_direct.install_hint())
            return
        if self.direct is not None and self.direct.connected:
            self._direct_refresh()
            return
        if self.direct_busy:
            if not silent:
                # Um clique manual em Connect durante uma tentativa silenciosa
                # passa a mostrar o erro se ela falhar.
                self._connect_silent = False
                self.direct_status_var.set(i18n.tr("Connecting to Quad Cortex..."))
            return
        self._auto_connect = True
        self._connect_silent = silent
        self.direct_busy = True
        if not background:
            self.direct_status_var.set(
                i18n.tr("Looking for Quad Cortex on USB...")
                if silent
                else i18n.tr("Connecting to Quad Cortex...")
            )

        def work() -> None:
            qc = None
            error = None
            try:
                qc = qc_direct.DirectQC().open()
            except Exception as exc:  # noqa: BLE001 - mostra na UI
                error = exc
            self.post("direct_connect", (qc, error))

        threading.Thread(target=work, daemon=True).start()

    def _reset_direct_ui(self) -> None:
        """Limpa os dados do QC na tela (usado ao desconectar ou perder o USB)."""
        self.direct_info_var.set("")
        self.direct_preset_var.set(i18n.tr("Preset: —"))
        self.direct_scene_var.set(i18n.tr("Current scene: —"))
        self.direct_toggle_btn.configure(text=i18n.tr("Connect"))
        self.coros_status_var.set("CorOS: —")
        if hasattr(self, "direct_row_var"):
            self.direct_row_var.set(-1)
            self.direct_col_var.set(-1)
        if hasattr(self, "direct_target_var"):
            self.direct_target_var.set(
                i18n.tr("Output volume mode: no Gain block is needed.")
                if self._apply_mode() == "lane"
                else i18n.tr("Gain target: pick an empty spot in the layout above.")
            )
        self._refresh_connection_labels()
        self._direct_chains = {}
        self._direct_blocks = []
        self._direct_fill_grid([])

    def _direct_disconnect(self) -> None:
        self._auto_connect = False
        self._pending_start = False
        stop = getattr(self, "_watch_stop", None)
        if stop is not None:
            stop.set()
        self._stop_live_monitor()
        if self.direct is not None:
            try:
                self.direct.close()
            except Exception:  # noqa: BLE001 - fechar nunca deve travar a UI
                pass
        self.direct = None
        self.direct_status_var.set(i18n.tr("Disconnected."))
        self._reset_direct_ui()

    def _auto_connect_tick(self) -> None:
        """Procura o Quad Cortex na USB continuamente enquanto não conectado.

        Assim o nivelamento passa a funcionar assim que a pedaleira é ligada
        (ou religada), sem precisar reiniciar o app nem clicar em Connect.
        """
        try:
            if (
                getattr(self, "_auto_connect", True)
                and qc_direct.available()
                and not self.direct_busy
                and not self.busy
                and (self.direct is None or not self.direct.connected)
            ):
                if self.direct_status_var.get() in (
                    i18n.tr("Disconnected."),
                    i18n.tr("Looking for Quad Cortex on USB..."),
                ):
                    self.direct_status_var.set(
                        i18n.tr("Looking for Quad Cortex on USB...")
                    )
                self._direct_connect(silent=True, background=True)
        except Exception:  # noqa: BLE001 - o vigia nunca derruba a UI
            pass
        finally:
            try:
                if self.winfo_exists():
                    self.after(1500, self._auto_connect_tick)
            except Exception:  # noqa: BLE001 - janela fechando
                pass

    def _start_watch(self) -> None:
        previous = getattr(self, "_watch_stop", None)
        if previous is not None:
            previous.set()
        stop = threading.Event()
        self._watch_stop = stop
        self._watch_position: str | None = None
        direct = self.direct

        def loop() -> None:
            failures = 0
            while not stop.is_set():
                if self.direct is not direct:
                    return
                if (
                    not self.direct_busy
                    and not getattr(self, "_watch_pause", False)
                    and direct is not None
                    and direct.connected
                ):
                    try:
                        now = direct.setlist_position()
                        failures = 0
                    except Exception:  # noqa: BLE001 - leitura de fundo
                        now = None
                        failures += 1
                        if failures >= 2:
                            try:
                                direct.close()
                            except Exception:  # noqa: BLE001 - já desconectado
                                pass
                            self.post("direct_lost", direct)
                            return
                    if now:
                        if self._watch_position is None:
                            self._watch_position = now
                        elif now != self._watch_position:
                            self._watch_position = now
                            self.post("preset_changed", now)
                stop.wait(3.0)

        self._watch_thread = threading.Thread(target=loop, daemon=True)
        self._watch_thread.start()

    def _direct_refresh(self) -> None:
        def read() -> dict:
            data = self.direct.layout()
            target = None
            getter = getattr(self.direct, "gain_target", None)
            if callable(getter):
                try:
                    target = getter()
                except Exception:  # noqa: BLE001 - sugestão é opcional
                    target = None
            return {
                "info": self.direct.info(),
                "preset": self.direct.preset_name(),
                "scene": self.direct.current_scene(),
                "chains": data["chains"],
                "blocks": data["blocks"],
                "gain_target": target,
            }

        self._run_direct(
            i18n.tr("Reading the preset from the QC..."), read, self._direct_show
        )

    def _apply_gain_target(self, target) -> None:
        """Seleciona o Gain já existente na saída ou o próximo slot livre."""
        if self._apply_mode() == "lane":
            return
        row = self.direct_row_var.get()
        column = self.direct_col_var.get()
        current = self._direct_blocks_by_cell.get((row, column))
        if row >= 0 and column >= 0 and (
            current is None or current.get("hash") == 16005
        ):
            return  # escolha atual continua válida: não mexe
        if not target:
            return
        try:
            target_row, target_column, exists = target
            target_row, target_column = int(target_row), int(target_column)
        except (TypeError, ValueError):
            return
        if not (0 <= target_row <= 3 and 0 <= target_column <= 7):
            return
        self.direct_row_var.set(target_row)
        self.direct_col_var.set(target_column)
        key = (
            "Gain target: row {row}, column {column} (existing Gain)"
            if exists
            else "Gain target: row {row}, column {column} (empty)"
        )
        self.direct_target_var.set(
            i18n.tr(key, row=target_row, column=target_column)
        )
        self._direct_highlight()

    def _direct_show(self, data: dict) -> None:
        info = data.get("info") or {}
        firmware = info.get("firmware") or "?"
        name = info.get("name") or "Quad Cortex"
        self.direct_info_var.set(
            f"{name} · {info.get('device')} · CorOS {firmware}"
        )
        preset = data.get("preset") or "?"
        self.direct_preset_var.set(f"{i18n.tr('Preset')}: {preset}")
        scene = data.get("scene")
        letter = SCENES[scene] if scene is not None and 0 <= scene < len(SCENES) else "?"
        self.direct_scene_var.set(f"{i18n.tr('Scene')}: {letter}")
        self.coros_status_var.set(f"CorOS: {firmware}")
        self._refresh_connection_labels()
        self._direct_blocks = data.get("blocks") or []
        self._direct_fill_grid(self._direct_blocks, data.get("chains"))
        self._apply_gain_target(data.get("gain_target"))
        if getattr(self, "_pending_start", False):
            self._pending_start = False
            self.after(0, lambda: self.start_session(True))

    def _direct_apply_levels(self) -> None:
        rows = self.last_rows or []
        if not rows:
            messagebox.showinfo(
                i18n.tr("Leveling"),
                i18n.tr("Run the measurement first so there are measured adjustments."),
            )
            return
        chosen = (
            self.level_output_var.get()
            if hasattr(self, "level_output_var")
            else OUTPUT_PAIRS[0]
        )
        if chosen not in OUTPUT_OPTIONS:
            chosen = OUTPUT_PAIRS[0]
        pair = chosen
        same_pair = [row for row in rows if row.get("pair") == pair]
        if not same_pair:
            messagebox.showinfo(
                i18n.tr("Leveling"),
                i18n.tr("Run the measurement for output {pair} first.", pair=pair),
            )
            return
        plano = self._level_plan(same_pair)
        levels = plano["levels"]
        deltas = {SCENES.index(letter): gain for letter, gain in plano["gains"].items()}
        limited = plano["limited"]
        if not levels:
            messagebox.showinfo(
                i18n.tr("Leveling"), i18n.tr("No scene with measured signal.")
            )
            return
        if not any(abs(value) >= 0.05 for value in deltas.values()):
            messagebox.showinfo(
                i18n.tr("Leveling"),
                i18n.tr("All scenes are already at the same level."),
            )
            return
        summary = "\n".join(
            f"Cena {letter}: {levels[letter][0]:.1f} dBFS · pico {levels[letter][1]:.1f}"
            f" → ganho {plano['gains'][letter]:+.1f} dB"
            f" (pico final {levels[letter][1] + plano['gains'][letter]:.1f})"
            + (
                f" (limitado: {plano['limited_details'][letter]['remaining_db']:+.1f} dB pendentes)"
                if letter in plano.get("limited_details", {})
                else ""
            )
            for letter in sorted(levels)
        )
        reference, target, ceiling = self._read_level_settings()[0] or (
            "target",
            RMS_TARGET_DEFAULT,
            PEAK_LIMIT_DB,
        )
        ref_desc = (
            i18n.tr("fixed RMS target {target:.1f} dBFS", target=target)
            if reference == "target"
            else i18n.tr("middle between the highest and the lowest")
        )
        if self._apply_mode() == "lane":
            prompt = i18n.tr(
                "Output {pair} · output volume (-40 to +12 dB):\n\n"
                "Reference: {db:.1f} dBFS ({ref_desc}) · "
                "ceiling {ceil} dBFS\n"
                "{summary}\n\n"
                "This adjusts the output volume of each scene without creating a Gain block. Apply?",
                pair=pair,
                db=plano["reference_db"],
                ref_desc=ref_desc,
                ceil=ceiling,
                summary=summary,
            )
            if not messagebox.askyesno(i18n.tr("Apply to QC"), prompt):
                return
            self._run_direct(
                i18n.tr("Applying adjustments to output volume..."),
                lambda: self.direct.apply_lane_levels(deltas, output=pair),
                self._direct_lines,
            )
            return
        row = self.direct_row_var.get()
        column = self.direct_col_var.get()
        if row < 0 or column < 0:
            messagebox.showinfo(
                i18n.tr("Leveling"),
                i18n.tr("Pick the Gain block position in the preset layout first."),
            )
            return
        destino = f"linha {row}, coluna {column}"
        prompt = i18n.tr(
            "Output {pair} · Gain block at {dest}:\n\n"
            "Reference: {db:.1f} dBFS ({ref_desc}) · "
            "ceiling {ceil} dBFS\n"
            "{summary}\n\n"
            "This uses/creates a Gain block at that position. Apply?",
            pair=pair,
            dest=destino,
            db=plano["reference_db"],
            ref_desc=ref_desc,
            ceil=ceiling,
            summary=summary,
        )
        if not messagebox.askyesno(i18n.tr("Apply to QC"), prompt):
            return
        self._run_direct(
            i18n.tr("Applying adjustments to scenes..."),
            lambda: self.direct.apply_levels(
                deltas, row=row, column=column, absolute=True
            ),
            self._direct_lines,
        )

    def _direct_lines(self, lines: list[str]) -> None:
        text = "\n".join(lines)
        self.direct_status_var.set(i18n.tr("Adjustments applied."))
        messagebox.showinfo(i18n.tr("Leveling applied"), text)

    # ------------------------------------------------------------- portas
    def refresh_ports(self, announce: bool = True) -> None:
        inputs, outputs = midi.list_ports()
        self.outputs = list(outputs)
        self.port_combo.configure(values=self.outputs)
        current = self.port_var.get()
        if current not in self.outputs:
            self.port_var.set("")
            for name in self.outputs:
                if "quad cortex" in name.lower():
                    self.port_var.set(name)
                    break
        port = self.port_var.get().strip()
        if hasattr(self, "midi_status_var"):
            self.midi_status_var.set(f"MIDI: {port if port else '—'}")
        if hasattr(self, "footer_conn_var"):
            self._refresh_connection_labels()
        if announce:
            self.status_var.set(
                i18n.tr(
                    "{count} MIDI output port(s) found.", count=len(self.outputs)
                )
            )

    def _port_index(self) -> int:
        name = self.port_var.get()
        if name and name in self.outputs:
            return self.outputs.index(name)
        return midi.find_output()[0]

    # ------------------------------------------------------------- medição
    def _selected_outputs(self) -> list[tuple[str, str]]:
        """Retorna somente a saída selecionada no dropdown 'Output to level'."""
        chosen = getattr(self, "level_output_var", None)
        pair = chosen.get() if chosen is not None else OUTPUT_PAIRS[0]
        if pair not in OUTPUT_OPTIONS:
            pair = OUTPUT_PAIRS[0]
        return [(pair, output_device(pair))]

    def test_outputs(self) -> None:
        """Grava 2 s de cada par USB marcado e mostra qual tem som."""
        if self.busy:
            return
        pairs = self._selected_outputs()
        if not pairs:
            messagebox.showwarning(
                "NKQC Level", i18n.tr("Select at least one output to test.")
            )
            return
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            messagebox.showerror(
                "ffmpeg", i18n.tr("Audio capture requires ffmpeg.")
            )
            return
        workdir = Path(tempfile.gettempdir()) / "nkqctone-listen"
        workdir.mkdir(parents=True, exist_ok=True)
        self.stop_event.clear()
        # O monitor contínuo usa o mesmo dispositivo; pausa durante o teste e
        # volta quando a UI sair do estado ocupado.
        self._resume_monitor_after_busy = (
            getattr(self, "_live_monitor", None) is not None
        )
        self._stop_live_monitor()
        self._set_busy(True)
        self.set_status(i18n.tr("Testing outputs..."))

        def work() -> None:
            try:
                lines = []
                for pair, device in pairs:
                    path = workdir / f"teste-{pair.replace('+', '-')}.wav"
                    path.unlink(missing_ok=True)
                    _record_with_live(
                        ffmpeg, device, 2.0, path, self.post, self.stop_event, pair
                    )
                    data = measure(str(path))
                    estado = (
                        i18n.tr("with sound")
                        if data["rms_db"] > -60
                        else i18n.tr("silent")
                    )
                    lines.append(
                        f"{pair}: RMS {data['rms_db']:.1f} dB · "
                        f"{i18n.tr('Peak')} {data['peak_db']:.1f} dB ({estado})"
                    )
                self.post("test_done", lines)
            except Cancelled:
                self.log("Teste de saídas cancelado.")
            except Exception as exc:  # noqa: BLE001 - mostra na UI
                self.post("error", i18n.tr("Output test failed: {error}", error=exc))
            finally:
                self.post("busy", False)

        threading.Thread(target=work, daemon=True).start()

    def start_session(self, _from_pending: bool = False) -> None:
        if self.busy:
            return
        scenes = [letter for letter in SCENES if self.scene_vars[letter].get()]
        if not scenes:
            messagebox.showwarning(
                "NKQC Level", i18n.tr("Select at least one scene to measure.")
            )
            return
        direct_ready = self.direct is not None and self.direct.connected
        if (
            not direct_ready
            and not _from_pending
            and getattr(self, "_auto_connect", True)
            and qc_direct.available()
        ):
            # A pedaleira pode ter acabado de ser conectada: procura por USB-HID
            # antes de medir; quando conectar, a sessão continua sozinha.
            if not self._pending_start:
                self._pending_start = True
                self.status_var.set(i18n.tr("Connecting to Quad Cortex..."))
                if not self.direct_busy:
                    self._direct_connect(silent=True, background=True)
            return
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            messagebox.showerror(
                "ffmpeg",
                i18n.tr(
                    "Audio capture requires ffmpeg.\n\nInstall with: winget install ffmpeg"
                ),
            )
            return
        port_index: int | None
        try:
            port_index = self._port_index()
        except midi.MidiError as exc:
            if not direct_ready:
                messagebox.showerror(
                    "NKQC Level",
                    i18n.tr(
                        "Connect the Quad Cortex by USB or select a MIDI port to change scenes."
                    )
                    + f"\n\n{exc}",
                )
                return
            # Com o USB-HID conectado as cenas trocam pelo protocolo do QC,
            # sem depender de porta MIDI.
            port_index = None
            self.log(f"MIDI indisponível ({exc}); trocando cenas via USB-HID.")
        outputs = [self._level_output()]

        monitor = None
        if direct_ready:
            monitor = self._start_live_monitor()
        params = {
            "scenes": scenes,
            "seconds": max(1.0, float(self.seconds_var.get())),
            "target": None,
            "ceiling": -1.0,
            "settle": max(0.0, float(self.settle_var.get())),
            "match": True,
            "wait": bool(self.wait_var.get()),
            "outputs": outputs,
            "channel": max(1, min(16, int(self.channel_var.get()))),
            "out": self.out_var.get().strip() or str(default_output_dir()),
            "monitor": monitor,
        }
        self.stop_event.clear()
        self._set_progress(0.0)
        self._set_busy(True)
        self._open_modal(scenes)
        self.set_status(i18n.tr("Measuring..."))
        self.log(
            f"Medição · cenas {', '.join(scenes)} · {params['seconds']:g}s por cena · "
            f"saída {', '.join(output for output, _device, _channel in outputs)}"
        )
        threading.Thread(
            target=self._session_worker, args=(port_index, ffmpeg, params), daemon=True
        ).start()

    def stop_session(self) -> None:
        self.stop_event.set()
        self._close_modal()
        self.set_status(i18n.tr("Stopping after the current step..."))

    def _session_worker(self, port_index: int | None, ffmpeg: str, params: dict) -> None:
        self._watch_pause = True
        direct = self.direct
        direct_ready = direct is not None and direct.connected
        controller = None
        home_scene: int | None = None
        all_rows: list[dict] = []
        outcome = "error"
        detail = ""
        try:
            try:
                if port_index is not None:
                    try:
                        controller = midi.MidiController(
                            midi.WinMMBackend(port_index), channel=params["channel"]
                        )
                        controller.open()
                    except midi.MidiError as exc:
                        controller = None
                        if not direct_ready:
                            raise RuntimeError(
                                i18n.tr(
                                    "Could not open the MIDI port: {error}", error=exc
                                )
                            ) from exc
                        self.log(
                            f"MIDI indisponível ({exc}); trocando cenas via USB-HID."
                        )
                elif not direct_ready:
                    raise RuntimeError(
                        i18n.tr(
                            "Connect the Quad Cortex by USB or select a MIDI port to change scenes."
                        )
                    )
                if self.stop_event.is_set():
                    raise Cancelled()

                if direct is not None and direct.connected:
                    try:
                        home_scene = direct.current_scene()
                    except Exception:  # noqa: BLE001 - restauração é opcional
                        home_scene = None

                out_dir = Path(params["out"])
                out_dir.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%Y%m%d-%H%M%S")
                outputs = params["outputs"]
                total = len(params["scenes"]) * len(outputs)
                done = {"count": 0}

                def before(scene: str) -> None:
                    if self.stop_event.is_set():
                        raise Cancelled()
                    self.post("progress", 100.0 * done["count"] / total)
                    self.set_status(
                        i18n.tr(
                            "Scene {scene} active · {current} of {total}",
                            scene=scene,
                            current=done["count"] + 1,
                            total=total,
                        )
                    )
                    if params["wait"] and done["count"] == 0:
                        self._ask(
                            f"{i18n.tr('Scene')} {scene}",
                            i18n.tr(
                                "Play the SAME phrase on every scene.\n\n"
                                "Scene {scene} is active now. Press OK to record {seconds:g}s "
                                "and continue to the other scenes.",
                                scene=scene,
                                seconds=params["seconds"],
                            ),
                        )

                def select(scene: str) -> None:
                    if self.stop_event.is_set():
                        raise Cancelled()
                    index = params["scenes"].index(scene) + 1
                    self.post(
                        "modal_stage",
                        (
                            "waiting",
                            scene,
                            index,
                            len(params["scenes"]),
                            params["settle"],
                        ),
                    )
                    _select_scene(direct, controller, scene, self.log)

                def capture_for(device: str, output: str, channel: int | None):
                    def capture(scene: str) -> str:
                        if self.stop_event.is_set():
                            raise Cancelled()
                        index = params["scenes"].index(scene) + 1
                        path = out_dir / (
                            f"sessao-{stamp}-{output.replace('+', '-')}-{scene.lower()}.wav"
                        )
                        self.post(
                            "modal_stage",
                            (
                                "recording",
                                scene,
                                index,
                                len(params["scenes"]),
                                params["seconds"],
                            ),
                        )
                        monitor = params.get("monitor")
                        if (
                            monitor is not None
                            and monitor.alive
                            and monitor.matches(ffmpeg, device, channel)
                        ):
                            # Usa o mesmo fluxo que alimenta o VU: durante a
                            # gravação não abre uma segunda captura nem pausa o
                            # medidor.
                            try:
                                monitor.record_segment(
                                    path, params["seconds"], self.stop_event
                                )
                            except RecordingCancelled as exc:
                                raise Cancelled() from exc
                        else:
                            _record_with_live(
                                ffmpeg,
                                device,
                                params["seconds"],
                                path,
                                self.post,
                                self.stop_event,
                                output,
                                channel,
                            )
                        done["count"] += 1
                        self.post("progress", 100.0 * done["count"] / total)
                        return str(path)

                    return capture

                def measure_for(output: str):
                    def measure_pair(path: str) -> dict:
                        data = measure(path)
                        if data["rms_db"] <= -60:
                            self.set_status(
                                i18n.tr(
                                    "Output {pair}: scene with no signal — check the QC USB input/output",
                                    pair=output,
                                )
                            )
                            self.log(
                                f"Saída {output}: captura muda; confira IN/USB e OUT/USB no QC."
                            )
                        return data

                    return measure_pair

                all_measures: dict[str, dict] = {}
                for output, device, channel in outputs:
                    if self.stop_event.is_set():
                        raise Cancelled()
                    self.log(f"Capturando da saída USB {output} ({device}).")
                    measures, rows = run_session(
                        params["scenes"],
                        select=select,
                        capture=capture_for(device, output, channel),
                        measure=measure_for(output),
                        before=before,
                        target_db=params["target"],
                        match=params["match"],
                        ceiling=params["ceiling"],
                        settle=params["settle"],
                        log=self.log,
                    )
                    for row in rows:
                        row["pair"] = output
                        row["scene_letter"] = row["scene"]
                        row["scene"] = f"{output} · {row['scene']}"
                    all_rows.extend(rows)
                    all_measures.update(
                        {f"{output} · {name}": data for name, data in measures.items()}
                    )
                outcome = "session"
            except Cancelled:
                self.log("Medição cancelada pelo usuário.")
                outcome = "cancelled"
            except Exception as exc:  # noqa: BLE001 - reporta na UI
                detail = i18n.tr("Measurement interrupted: {error}", error=exc)
                outcome = "error"
        finally:
            if controller is not None:
                try:
                    controller.close()
                except Exception:  # noqa: BLE001
                    pass
            if direct is not None and direct.connected and home_scene is not None:
                try:
                    if direct.current_scene() != home_scene:
                        direct.set_scene(home_scene)
                        self.log(
                            f"Cena {SCENES[home_scene]}: cena inicial restaurada"
                        )
                except Exception as exc:  # noqa: BLE001 - restauração é opcional
                    self.log(f"Não consegui restaurar a cena inicial: {exc}")
            self._watch_pause = False

        if outcome == "session":
            self.post("session", all_rows)
        elif outcome == "cancelled":
            self.post("busy", False)
            self.post("status", i18n.tr("Measurement canceled."))
        else:
            self.post("error", detail)

    def _session_done(self, rows: list[dict]) -> None:
        self.last_rows = rows
        self._set_progress(100.0)
        self.status_var.set(i18n.tr("Measurement finished."))
        self._close_modal()
        self._set_busy(False)
        self._update_scene_table(rows)
        for line in table(rows).splitlines():
            self._append_log(line)
        self._direct_apply_levels()

    # ------------------------------------------------------------- popup modal
    def _open_modal(self, scenes: list[str]) -> None:
        self._close_modal()
        try:
            self.update_idletasks()
        except Exception:  # noqa: BLE001
            pass
        x = self.winfo_rootx()
        y = self.winfo_rooty()
        w = max(self.winfo_width(), 640)
        h = max(self.winfo_height(), 480)

        overlay = tk.Toplevel(self)
        overlay.overrideredirect(True)
        overlay.configure(bg=PALETTE["overlay"])
        overlay.geometry(f"{w}x{h}+{x}+{y}")
        try:
            overlay.attributes("-alpha", 0.65)
        except tk.TclError:
            pass
        overlay.transient(self)
        overlay.lift()
        self._modal_overlay = overlay

        width, height = 440, 368
        card = tk.Toplevel(self)
        card.overrideredirect(True)
        card.transient(self)
        try:
            card.attributes("-topmost", True)
        except tk.TclError:
            pass
        canvas_bg = PALETTE["modal_border"]
        transparent = False
        if sys.platform == "win32":
            try:
                card.wm_attributes("-transparentcolor", "#010203")
                canvas_bg = "#010203"
                transparent = True
            except tk.TclError:
                transparent = False
        if transparent:
            canvas = tk.Canvas(
                card, bg=canvas_bg, width=width, height=height, highlightthickness=0
            )
            canvas.pack()
            round_rect(
                canvas,
                1,
                1,
                width - 1,
                height - 1,
                radius=6,
                fill=PALETTE["panel"],
                outline=PALETTE["modal_border"],
                width=1,
            )
            body = tk.Frame(canvas, bg=PALETTE["panel"])
            canvas.create_window(
                20, 18, anchor="nw", window=body, width=width - 40, height=height - 36
            )
        else:
            card.configure(bg=PALETTE["modal_border"])
            border = tk.Frame(card, bg=PALETTE["panel"])
            border.pack(fill="both", expand=True, padx=1, pady=1)
            body = tk.Frame(border, bg=PALETTE["panel"])
            body.pack(fill="both", expand=True, padx=20, pady=18)

        self._modal_step_var = tk.StringVar(
            value=i18n.tr("Waiting for scene change")
        )
        self._modal_scene_var = tk.StringVar(value="")
        self._modal_timer_var = tk.StringVar(value="00")
        self._modal_rms_var = tk.StringVar(value="—")
        self._modal_peak_var = tk.StringVar(value="—")

        self._label(
            body, i18n.tr("Measurement in progress"), size=14, weight="bold"
        ).pack(anchor="w")
        self._label(
            body, textvariable=self._modal_step_var, size=12, fg=PALETTE["muted"]
        ).pack(anchor="w", pady=(2, 0))
        self._label(
            body,
            textvariable=self._modal_scene_var,
            size=30,
            weight="bold",
            mono=True,
        ).pack(anchor="w", pady=(10, 0))
        timer_row = tk.Frame(body, bg=PALETTE["panel"])
        timer_row.pack(anchor="w", pady=(6, 0))
        self._label(
            timer_row,
            textvariable=self._modal_timer_var,
            size=48,
            weight="bold",
            mono=True,
        ).pack(side="left")
        self._label(
            timer_row, "s", size=14, fg=PALETTE["muted"]
        ).pack(side="left", anchor="s", pady=(0, 12), padx=(3, 0))
        progress = tk.Canvas(
            body,
            bg=PALETTE["track"],
            width=width - 44,
            height=8,
            highlightthickness=0,
        )
        progress.pack(anchor="w", pady=(4, 0))
        self._modal_progress_canvas = progress
        self._modal_progress_fill = progress.create_rectangle(
            0, 0, 0, 8, fill=PALETTE["progress"], outline=""
        )
        tele = tk.Frame(body, bg=PALETTE["panel"])
        tele.pack(anchor="w", pady=(10, 0))
        self._label(tele, "RMS", size=11, fg=PALETTE["muted"]).pack(
            side="left", padx=(0, 4)
        )
        self._label(
            tele, textvariable=self._modal_rms_var, size=12, mono=True
        ).pack(side="left", padx=(0, 16))
        self._label(tele, "Peak", size=11, fg=PALETTE["muted"]).pack(
            side="left", padx=(0, 4)
        )
        self._label(
            tele, textvariable=self._modal_peak_var, size=12, mono=True
        ).pack(side="left")
        vu = tk.Canvas(
            body,
            bg=PALETTE["panel"],
            width=width - 44,
            height=64,
            highlightthickness=0,
        )
        vu.pack(anchor="w", pady=(8, 0))
        self._modal_vu_canvas = vu
        self._modal_vu_rms: float | None = None
        self._modal_vu_peak: float | None = None
        self._draw_modal_vu()
        self._button(
            body,
            i18n.tr("Stop measurement"),
            self.stop_session,
            size=12,
            pady=5,
        ).pack(anchor="w", pady=(12, 0))

        center_x = x + w // 2
        center_y = y + h // 2
        card.geometry(
            f"{width}x{height}+{center_x - width // 2}+{center_y - height // 2}"
        )
        self._modal = card
        self._modal_scene_list = list(scenes)
        self._modal_scene_index = 0
        self._modal_stage = "waiting"
        self._modal_duration = 0.0
        self._modal_deadline = time.monotonic()
        if scenes:
            self._modal_scene_var.set(
                i18n.tr("Scene {letter}", letter=scenes[0]).upper()
            )
        try:
            card.grab_set()
            card.lift()
            card.focus_force()
        except tk.TclError:
            pass
        self._modal_after = self.after(50, self._modal_tick)

    def _close_modal(self) -> None:
        after_id = getattr(self, "_modal_after", None)
        if after_id:
            try:
                self.after_cancel(after_id)
            except Exception:  # noqa: BLE001
                pass
            self._modal_after = None
        for attr in ("_modal", "_modal_overlay"):
            win = getattr(self, attr, None)
            if win is not None:
                try:
                    if win.winfo_exists():
                        try:
                            win.grab_release()
                        except Exception:  # noqa: BLE001
                            pass
                        win.destroy()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
        self._modal_progress_canvas = None
        self._modal_progress_fill = None
        self._modal_vu_canvas = None

    def _modal_set_stage(
        self,
        stage: str,
        scene: str,
        index: int,
        total: int,
        duration: float,
    ) -> None:
        if self._modal is None:
            return
        self._modal_stage = stage
        self._modal_scene_index = index
        self._modal_duration = max(0.0, float(duration or 0.0))
        self._modal_deadline = time.monotonic() + self._modal_duration
        self._modal_step_var.set(
            i18n.tr("Waiting for scene change")
            if stage == "waiting"
            else i18n.tr("Recording and measuring signal")
        )
        self._modal_scene_var.set(i18n.tr("Scene {letter}", letter=scene).upper())
        self._modal_timer_var.set(_fmt_timer(self._modal_duration))
        # O VU do popup é alimentado pelo monitor contínuo e não é zerado a
        # cada troca de etapa: assim não há lacunas durante a medição.
        self._draw_modal_progress(0.0)

    def _draw_modal_vu(
        self, rms: float | None = None, peak: float | None = None
    ) -> None:
        """Desenha o VU meter do popup (-60 a 0 dB, verde/amarelo/vermelho)."""
        canvas = getattr(self, "_modal_vu_canvas", None)
        if canvas is None:
            return
        draw_vu_meter(canvas, rms, peak)

    def _draw_modal_progress(self, fraction: float) -> None:
        canvas = self._modal_progress_canvas
        fill = self._modal_progress_fill
        if canvas is None or fill is None:
            return
        try:
            width = int(float(canvas.cget("width")))
            canvas.coords(
                fill, 0, 0, width * max(0.0, min(1.0, fraction)), 8
            )
        except Exception:  # noqa: BLE001
            pass

    def _modal_tick(self) -> None:
        if self._modal is None:
            return
        now = time.monotonic()
        remaining = max(0.0, self._modal_deadline - now)
        try:
            self._modal_timer_var.set(_fmt_timer(remaining))
        except Exception:  # noqa: BLE001
            pass
        duration = self._modal_duration
        progress = (
            0.0
            if duration <= 0
            else min(1.0, max(0.0, (duration - remaining) / duration))
        )
        self._draw_modal_progress(progress)
        try:
            self._modal_after = self.after(50, self._modal_tick)
        except Exception:  # noqa: BLE001
            self._modal_after = None

    # ------------------------------------------------------------- telemetria
    def _handle_live(self, payload) -> None:
        pair = None
        if isinstance(payload, tuple) and len(payload) == 2:
            pair, payload = payload
        if not payload:
            return
        left = payload.get(0) or payload.get(1)
        right = payload.get(1) or payload.get(0)
        if left is None or right is None:
            return
        live_rms = max(float(left[0]), float(right[0]))
        live_peak = max(float(left[1]), float(right[1]))
        if self._modal is not None:
            try:
                self._modal_rms_var.set(f"{_fmt_db(left[0])} dB")
                self._modal_peak_var.set(f"{_fmt_db(left[1])} dB")
                self._modal_vu_rms = live_rms
                self._modal_vu_peak = live_peak
                self._draw_modal_vu(live_rms, live_peak)
            except Exception:  # noqa: BLE001
                pass
        selected = (
            self.level_output_var.get() if hasattr(self, "level_output_var") else None
        )
        if pair is None or pair == selected:
            try:
                self._monitor_rms = live_rms
                self._monitor_peak = live_peak
                self.monitor_rms_var.set(f"{_fmt_db(live_rms)} dB")
                self.monitor_peak_var.set(f"{_fmt_db(live_peak)} dB")
                self._draw_monitor_vu()
            except Exception:  # noqa: BLE001
                pass

    def _update_scene_table(self, rows: list[dict]) -> None:
        if not hasattr(self, "scene_rms_vars"):
            return
        first_pair = rows[0].get("pair") if rows else None
        filtered: list[dict] = []
        seen: set[str] = set()
        for row in rows:
            if first_pair is not None and row.get("pair") != first_pair:
                continue
            letter = str(
                row.get("scene_letter") or row.get("scene") or ""
            ).strip()[-1:].upper()
            if letter in SCENES and letter not in seen:
                seen.add(letter)
                filtered.append(row)
        plano = (
            self._level_plan(filtered)
            if filtered
            else {"gains": {}, "limited": [], "limited_details": {}}
        )
        gains = plano.get("gains", {})
        warning_lines = _limit_warning_lines(plano)
        if hasattr(self, "level_warning_var"):
            self.level_warning_var.set("  ·  ".join(warning_lines))
        by_letter: dict[str, dict] = {}
        for row in filtered:
            letter = str(
                row.get("scene_letter") or row.get("scene") or ""
            ).strip()[-1:].upper()
            by_letter[letter] = row
        for letter in SCENES:
            row = by_letter.get(letter)
            bar = self._scene_bars.get(letter)
            if row is None:
                self.scene_rms_vars[letter].set("—")
                self.scene_peak_vars[letter].set("—")
                self.scene_adj_vars[letter].set("—")
                if bar is not None:
                    bar.delete("all")
                continue
            rms = float(row.get("rms_db", -120.0))
            peak = float(row.get("peak_db", -120.0))
            self.scene_rms_vars[letter].set(f"{rms:.1f}")
            self.scene_peak_vars[letter].set(f"{peak:.1f}")
            gain = gains.get(letter)
            if gain is None:
                self.scene_adj_vars[letter].set("—")
            elif abs(gain) < 0.05:
                self.scene_adj_vars[letter].set("Ref")
            else:
                self.scene_adj_vars[letter].set(f"{gain:+.1f} dB")
            if bar is not None:
                bar.delete("all")
                width = int(float(bar.cget("width")))
                fill = int(
                    round(max(0.0, min(1.0, (rms + 60.0) / 60.0)) * width)
                )
                if fill > 0:
                    bar.create_rectangle(
                        0, 0, fill, 10, fill=PALETTE["meter"], outline=""
                    )
                if peak > -60.0:
                    x_peak = int(
                        round(max(0.0, min(1.0, (peak + 60.0) / 60.0)) * (width - 1))
                    )
                    bar.create_line(
                        x_peak, 0, x_peak, 10, fill=PALETTE["meter_peak"], width=2
                    )

    # ------------------------------------------------------------- mensagens
    def post(self, kind: str, payload) -> None:
        self.queue.put((kind, payload))

    def log(self, text: str) -> None:
        self.post("log", text)

    def set_status(self, text: str) -> None:
        self.post("status", text)

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        self.after(25, self._poll)

    def _handle(self, kind: str, payload) -> None:
        if kind == "log":
            self._append_log(str(payload))
        elif kind == "status":
            self.status_var.set(str(payload))
        elif kind == "progress":
            self._set_progress(float(payload))
        elif kind == "busy":
            self._set_busy(bool(payload))
        elif kind == "session":
            self._session_done(payload)
        elif kind == "modal_stage":
            self._modal_set_stage(*payload)
        elif kind == "live":
            self._handle_live(payload)
        elif kind == "error":
            self._close_modal()
            self._set_busy(False)
            self._append_log(f"ERRO: {payload}")
            self.status_var.set(i18n.tr("Error."))
            messagebox.showerror("NKQC Level", str(payload))
        elif kind == "test_done":
            linhas = "\n".join(payload)
            self._append_log(linhas)
            self.status_var.set(i18n.tr("Output test finished."))
            messagebox.showinfo(i18n.tr("Output test"), linhas)
        elif kind == "direct":
            callback, result, error = payload
            self.direct_busy = False
            if error is not None:
                self._pending_start = False
                self.direct_status_var.set(f"{i18n.tr('Error.')} {error}")
                messagebox.showerror("QC direto (USB)", str(error))
            else:
                connected = self.direct is not None and self.direct.connected
                self.direct_status_var.set(
                    i18n.tr("Connected.") if connected else i18n.tr("Ready.")
                )
                self._refresh_connection_labels()
                if callback is not None:
                    callback(result)
        elif kind == "direct_connect":
            qc, error = payload
            self.direct_busy = False
            silent = getattr(self, "_connect_silent", False)
            pending = getattr(self, "_pending_start", False)
            if error is not None:
                if pending:
                    self._pending_start = False
                self.direct_status_var.set(
                    i18n.tr("Looking for Quad Cortex on USB...")
                    if silent
                    else f"{i18n.tr('Error.')} {error}"
                )
                self._refresh_connection_labels()
                if not silent:
                    messagebox.showerror("QC direto (USB)", str(error))
                elif pending:
                    # O usuário pediu para medir sem o QC conectado: segue com
                    # MIDI se houver destino de Gain, ou avisa o que falta.
                    self.start_session(True)
                return
            old = self.direct
            self.direct = qc
            if old is not None and old is not qc:
                try:
                    old.close()
                except Exception:  # noqa: BLE001 - sessão antiga já caiu
                    pass
            self.direct_status_var.set(i18n.tr("Connected to Quad Cortex."))
            self.direct_toggle_btn.configure(text=i18n.tr("Disconnect"))
            self._refresh_connection_labels()
            self._direct_refresh()
            self._start_watch()
            self._start_live_monitor(force=True)
        elif kind == "direct_lost":
            lost = payload
            if lost is None or self.direct is lost:
                old = self.direct
                self.direct = None
                self._stop_live_monitor()
                if old is not None:
                    try:
                        old.close()
                    except Exception:  # noqa: BLE001 - já desconectado
                        pass
                self._pending_start = False
                self.direct_status_var.set(i18n.tr("Disconnected."))
                self._reset_direct_ui()
                self.status_var.set(
                    i18n.tr("Quad Cortex disconnected. Looking for it on USB...")
                )
        elif kind == "preset_changed":
            self.status_var.set(i18n.tr("Preset changed on the QC: reloading..."))
            self._direct_refresh()
        elif kind == "update":
            self._show_update(payload)

    def _append_log(self, text: str) -> None:
        self.log_lines.append(text)
        del self.log_lines[:-200]

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        if hasattr(self, "start_btn"):
            self.start_btn.configure(state=state)
        if hasattr(self, "stop_btn"):
            self.stop_btn.configure(state="normal" if busy else "disabled")
        if not busy:
            self._close_modal()
            if getattr(self, "_resume_monitor_after_busy", False):
                self._resume_monitor_after_busy = False
                if (
                    self.direct is not None
                    and getattr(self.direct, "connected", False)
                ):
                    self._start_live_monitor(force=True)

    def _ask(self, title: str, text: str) -> None:
        done = threading.Event()
        state = {"cancelled": False}

        def show() -> None:
            if state["cancelled"]:
                done.set()
                return
            card = self._modal
            overlay = self._modal_overlay
            try:
                if card is not None and card.winfo_exists():
                    card.withdraw()
                if overlay is not None and overlay.winfo_exists():
                    overlay.withdraw()
            except Exception:  # noqa: BLE001
                pass
            try:
                if not state["cancelled"]:
                    messagebox.showinfo(title, text)
            finally:
                try:
                    if card is not None and card.winfo_exists():
                        card.deiconify()
                        card.lift()
                    if overlay is not None and overlay.winfo_exists():
                        overlay.deiconify()
                        overlay.lift()
                except Exception:  # noqa: BLE001
                    pass
                done.set()

        if self.stop_event.is_set():
            raise Cancelled()
        self.after(0, show)
        while not done.wait(0.1):
            if self.stop_event.is_set():
                state["cancelled"] = True
                raise Cancelled()

    def _cleanup_audio_files(self) -> None:
        """Apaga as gravações WAV geradas pelo app ao fechar (evita pasta gigante)."""
        workdir = Path(tempfile.gettempdir()) / "nkqctone-listen"
        shutil.rmtree(workdir, ignore_errors=True)
        out_dir = Path(self.out_var.get().strip() or default_output_dir())
        if out_dir.is_dir():
            for pattern in ("sessao-*.wav", "teste-*.wav", "sinal-teste.wav"):
                for file in out_dir.glob(pattern):
                    try:
                        file.unlink()
                    except OSError:
                        pass

    def destroy(self) -> None:
        self._close_modal()
        try:
            for job in self.tk.call("after", "info"):
                try:
                    self.after_cancel(job)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass
        stop = getattr(self, "_watch_stop", None)
        if stop is not None:
            stop.set()
        self._cleanup_audio_files()
        self._stop_live_monitor()
        if self.direct is not None:
            try:
                self.direct.close()
            except Exception:  # noqa: BLE001 - fechar ao sair
                pass
            self.direct = None
        super().destroy()


def main() -> int:
    app = App()
    app.mainloop()
    return 0
