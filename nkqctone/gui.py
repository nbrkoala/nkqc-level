"""Interface gráfica do NKQCtone: nivelamento de volume das cenas do Quad Cortex.

Abre com `python -m nkqctone gui` ou com o atalho NKQCtone.bat.
"""

from __future__ import annotations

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

from . import __version__, i18n, midi, qc_direct, updates
from .capture import find_ffmpeg, record
from .level import PEAK_LIMIT_DB, measure, scene_gains, table
from .session import run_session

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GEAR = ROOT / "data" / "instruments.json"
SCENES = "ABCDEFGH"
OUTPUT_PAIRS = ("1+2", "3+4", "5+6", "7+8")

LIGHT = {
    "bg": "#f3f3f3",
    "fg": "#1d1d1f",
    "muted": "#6b6b70",
    "field": "#ffffff",
    "accent": "#b45309",
}
DARK = {
    "bg": "#1b1b1e",
    "fg": "#ececf1",
    "muted": "#9a9aa2",
    "field": "#2a2b30",
    "accent": "#fdba74",
}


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


class Cancelled(Exception):
    """Sessão interrompida pelo usuário."""


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"NKQC Level {__version__}")
        self.geometry("1180x900")
        self.minsize(980, 720)
        self.dark = windows_dark_mode()
        self.palette = DARK if self.dark else LIGHT

        self.queue: queue.Queue = queue.Queue()
        self.busy = False
        self.stop_event = threading.Event()
        self.outputs: list[str] = []
        self.out_var = tk.StringVar(value="out")
        self.last_rows: list[dict] = []
        self.direct = None
        self.direct_busy = False
        self._watch_pause = False
        self.log_lines: list[str] = []

        self.status_var = tk.StringVar(value=i18n.tr("Ready."))
        self.progress_var = tk.DoubleVar(value=0.0)
        self.port_var = tk.StringVar()
        self.channel_var = tk.IntVar(value=1)

        if i18n.first_run():
            self._choose_language()
        self._build_layout()
        self._apply_theme()
        self.refresh_ports(announce=False)
        self.after(100, self._poll)
        if qc_direct.available():
            self.after(600, lambda: self._direct_connect(silent=True))
        self.after(1500, self._check_updates)

    # ---------------------------------------------------------------- layout
    def _build_layout(self) -> None:
        bar = ttk.Frame(self, padding=(12, 8, 12, 0))
        bar.pack(fill="x")
        ttk.Label(bar, text=i18n.tr("Language")).pack(side="right", padx=(0, 6))
        self.language_var = tk.StringVar(value=i18n.language_name(i18n.current_language()))
        self.language_combo = ttk.Combobox(
            bar,
            textvariable=self.language_var,
            state="readonly",
            width=20,
            values=[i18n.language_name(code) for code in i18n.available()],
        )
        self.language_combo.pack(side="right")
        self.language_combo.bind("<<ComboboxSelected>>", lambda _e: self._change_language())

        # Aviso de versão nova (aparece só quando há atualização).
        self.update_bar = ttk.Frame(self, padding=(12, 4, 12, 0))
        self.update_label = tk.StringVar(value="")
        ttk.Label(
            self.update_bar,
            textvariable=self.update_label,
            foreground=self.palette["accent"],
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        ttk.Button(
            self.update_bar, text=i18n.tr("What's new"), command=self._open_update_notes
        ).pack(side="left", padx=8)
        self._update_release: dict | None = None

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(4, 6))
        self.notebook.add(self._tab_level(), text=i18n.tr("Leveling"))

        status = ttk.Frame(self, padding=(16, 2, 16, 6))
        status.pack(fill="x")
        ttk.Label(status, textvariable=self.status_var, anchor="w").pack(side="left")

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
        self.update_label.set(
            i18n.tr(
                "New version {version} available",
                version=release.get("version", ""),
            )
        )
        self.update_bar.pack(fill="x", before=self.notebook)

    def _open_update_notes(self) -> None:
        release = self._update_release or {}
        dialog = tk.Toplevel(self)
        dialog.title(i18n.tr("What's new"))
        body = ttk.Frame(dialog, padding=14)
        body.pack(fill="both", expand=True)
        texto = tk.Text(body, wrap="word", width=72, height=14)
        texto.insert("1.0", release.get("notes") or "")
        texto.configure(state="disabled")
        texto.pack(fill="both", expand=True)
        progresso_var = tk.DoubleVar(value=0.0)
        ttk.Progressbar(body, variable=progresso_var, maximum=100).pack(
            fill="x", pady=(8, 0)
        )
        estado = tk.StringVar(value="")
        ttk.Label(body, textvariable=estado, foreground=self.palette["muted"]).pack(
            anchor="w"
        )
        botoes = ttk.Frame(body)
        botoes.pack(fill="x", pady=(8, 0))
        anexo = updates.installer_asset(release)
        ttk.Button(
            botoes,
            text=i18n.tr("Update now"),
            command=lambda: self._download_and_install(
                dialog, anexo, progresso_var, estado
            ),
            state="normal" if anexo else "disabled",
        ).pack(side="left")
        ttk.Button(
            botoes,
            text=i18n.tr("Open on GitHub"),
            command=lambda: webbrowser.open(release.get("url") or updates.WEB),
        ).pack(side="left", padx=8)
        ttk.Button(botoes, text=i18n.tr("Close"), command=dialog.destroy).pack(
            side="right"
        )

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
            subprocess.Popen([str(caminho), "/SILENT", "/NORESTART"])
        except OSError as exc:
            messagebox.showerror(i18n.tr("Update"), str(exc))
            return
        dialog.destroy()
        self.destroy()

    # ---------------------------------------------------------------- tema
    def _apply_theme(self) -> None:
        """Segue o tema do PC: escuro inverte as cores (fundo escuro, texto claro)."""
        palette = self.palette
        self.configure(bg=palette["bg"])
        style = ttk.Style(self)
        if self.dark:
            try:
                style.theme_use("clam")
            except tk.TclError:
                pass
        style.configure(".", background=palette["bg"], foreground=palette["fg"])
        for nome in (
            "TFrame",
            "TLabelframe",
            "TLabel",
            "TCheckbutton",
            "TRadiobutton",
            "TScrollbar",
        ):
            style.configure(nome, background=palette["bg"], foreground=palette["fg"])
        style.configure(
            "TLabelframe.Label", background=palette["bg"], foreground=palette["fg"]
        )
        style.configure("TNotebook", background=palette["bg"], borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=palette["field"],
            foreground=palette["fg"],
            padding=(12, 4),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", palette["bg"])],
            foreground=[("selected", palette["accent"])],
        )
        style.configure("TButton", background=palette["field"], foreground=palette["fg"])
        style.map("TButton", background=[("active", palette["accent"])])
        for nome in ("TEntry", "TCombobox", "TSpinbox"):
            style.configure(
                nome,
                fieldbackground=palette["field"],
                foreground=palette["fg"],
                background=palette["field"],
            )
        style.configure("Horizontal.TScale", background=palette["bg"], troughcolor=palette["field"])
        style.configure("Horizontal.TProgressbar", background=palette["accent"])
        if sys.platform == "win32":
            self.update_idletasks()
            try:
                import ctypes

                hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
                value = ctypes.c_int(1 if self.dark else 0)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 20, ctypes.byref(value), ctypes.sizeof(value)
                )
            except Exception:  # noqa: BLE001 - a barra de título é cosmética
                pass

    # ---------------------------------------------------------------- idioma
    def _choose_language(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("NKQC Level")
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body,
            text=i18n.tr("Choose your language"),
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w")
        var = tk.StringVar(value=i18n.language_name(i18n.system_language()))
        ttk.Combobox(
            body,
            textvariable=var,
            state="readonly",
            width=24,
            values=[i18n.language_name(code) for code in i18n.available()],
        ).pack(anchor="w", pady=10)

        def confirm() -> None:
            code = next(
                (c for c in i18n.available() if i18n.language_name(c) == var.get()),
                i18n.DEFAULT_LANGUAGE,
            )
            i18n.set_language(code)
            dialog.destroy()

        ttk.Button(body, text="OK", command=confirm).pack(anchor="e")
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
        for child in self.winfo_children():
            child.destroy()
        self.status_var = tk.StringVar(value=i18n.tr("Ready."))
        self.progress_var = tk.DoubleVar(value=0.0)
        self._build_layout()
        self._apply_theme()
        self.refresh_ports(announce=False)

    def _scrollable(self, parent: ttk.Frame) -> ttk.Frame:
        canvas = tk.Canvas(parent, highlightthickness=0, bg=self.palette["bg"])
        scroll = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind(
            "<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.bind(
            "<Configure>", lambda event: canvas.itemconfigure(window, width=event.width)
        )
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        canvas.bind(
            "<MouseWheel>",
            lambda event: canvas.yview_scroll(int(-event.delta / 120), "units"),
        )
        return inner

    def _tab_level(self) -> ttk.Frame:
        outer = ttk.Frame(self)
        inner = self._scrollable(outer)
        frame = ttk.Frame(inner, padding=(10, 8))
        frame.pack(fill="both", expand=True)

        self._direct_section(frame)

        scenes_frame = ttk.LabelFrame(frame, text=i18n.tr("Scenes to measure"), padding=(10, 4))
        scenes_frame.pack(fill="x", pady=4)
        self.scene_vars: dict[str, tk.BooleanVar] = {}
        for index, letter in enumerate(SCENES):
            var = tk.BooleanVar(value=letter in "ABCD")
            self.scene_vars[letter] = var
            ttk.Checkbutton(scenes_frame, text=letter, variable=var).grid(
                row=0, column=index, padx=4
            )

        options = ttk.LabelFrame(frame, text=i18n.tr("Leveling settings"), padding=(10, 4))
        options.pack(fill="x", pady=4)
        for column in (1, 3):
            options.columnconfigure(column, weight=1)

        ttk.Label(options, text=i18n.tr("Seconds per scene")).grid(row=0, column=0, sticky="w")
        self.seconds_var = tk.DoubleVar(value=4.0)
        ttk.Spinbox(
            options, from_=2, to=60, increment=1, textvariable=self.seconds_var, width=6
        ).grid(row=0, column=1, sticky="w", padx=(6, 18))

        ttk.Label(options, text=i18n.tr("Wait after scene change (s)")).grid(
            row=0, column=2, sticky="w"
        )
        self.settle_var = tk.DoubleVar(value=1.5)
        ttk.Spinbox(
            options, from_=0, to=10, increment=0.5, textvariable=self.settle_var, width=6
        ).grid(row=0, column=3, sticky="w", padx=(6, 18))

        ttk.Label(options, text=i18n.tr("MIDI port")).grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.port_combo = ttk.Combobox(
            options, textvariable=self.port_var, state="readonly", width=36
        )
        self.port_combo.grid(row=1, column=1, sticky="w", padx=(6, 18), pady=(8, 0))
        ttk.Button(options, text=i18n.tr("Refresh ports"), command=self.refresh_ports).grid(
            row=1, column=2, sticky="w", pady=(8, 0)
        )
        ttk.Label(options, text=i18n.tr("Channel")).grid(row=1, column=3, sticky="w", padx=(6, 0), pady=(8, 0))
        ttk.Spinbox(options, from_=1, to=16, textvariable=self.channel_var, width=4).grid(
            row=1, column=4, sticky="w", pady=(8, 0)
        )

        self.wait_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            options, text=i18n.tr("Ask for confirmation only on the first scene"), variable=self.wait_var
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))

        outputs = ttk.LabelFrame(frame, text=i18n.tr("Test output (each pair may have a different level)"), padding=(10, 4))
        outputs.pack(fill="x", pady=(0, 8))
        self.output_vars: dict[str, tk.BooleanVar] = {}
        for index, pair in enumerate(OUTPUT_PAIRS):
            var = tk.BooleanVar(value=index == 0)
            self.output_vars[pair] = var
            ttk.Checkbutton(outputs, text=pair, variable=var).grid(row=0, column=index, padx=4)
        ttk.Button(outputs, text=i18n.tr("Test outputs"), command=self.test_outputs).grid(
            row=0, column=len(OUTPUT_PAIRS), padx=(16, 0)
        )
        ttk.Label(
            outputs,
            text=i18n.tr(
                "Play the same phrase on every scene. The app measures each selected output "
                "and matches scenes to the loudest one (the others come down to it)."
            ),
            foreground=self.palette["muted"],
            wraplength=900,
        ).grid(row=1, column=0, columnspan=len(OUTPUT_PAIRS) + 1, sticky="w", pady=(6, 0))

        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=4)
        self.start_btn = ttk.Button(
            actions, text=i18n.tr("Start measurement"), command=self.start_session
        )
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(
            actions, text=i18n.tr("Stop"), command=self.stop_session, state="disabled"
        )
        self.stop_btn.pack(side="left", padx=8)

        ttk.Progressbar(frame, variable=self.progress_var, maximum=100).pack(fill="x")

        ttk.Label(
            frame,
            text=i18n.tr(
                "The app switches scenes over MIDI (CC 43), records the USB output and "
                "measures RMS/peak. Play the SAME phrase on every scene."
            ),
            foreground=self.palette["muted"],
        ).pack(fill="x", pady=(6, 0))
        return outer

    # ------------------------------------------------------------- QC direto
    def _direct_section(self, frame: ttk.Frame) -> None:
        connect = ttk.LabelFrame(frame, text=i18n.tr("Quad Cortex"), padding=(10, 4))
        connect.pack(fill="x")
        self.direct_status_var = tk.StringVar(
            value=i18n.tr("Disconnected.") if qc_direct.available() else qc_direct.install_hint()
        )
        top_row = ttk.Frame(connect)
        top_row.pack(fill="x")
        ttk.Label(top_row, textvariable=self.direct_status_var, wraplength=640).pack(
            side="left"
        )
        self.direct_toggle_btn = ttk.Button(
            connect, text=i18n.tr("Connect"), command=self._direct_toggle
        )
        self.direct_toggle_btn.pack(side="right")

        self.direct_info_var = tk.StringVar(value="")
        self.direct_preset_var = tk.StringVar(value=i18n.tr("Preset: —"))
        self.direct_scene_var = tk.StringVar(value=i18n.tr("Current scene: —"))
        ttk.Label(connect, textvariable=self.direct_info_var, anchor="w").pack(
            fill="x", pady=(4, 0)
        )
        preset_row = ttk.Frame(connect)
        preset_row.pack(fill="x")
        ttk.Label(preset_row, textvariable=self.direct_preset_var).pack(side="left")
        ttk.Label(preset_row, textvariable=self.direct_scene_var).pack(
            side="left", padx=16
        )

        layout = ttk.LabelFrame(
            frame,
            text=i18n.tr("Preset layout (click an empty spot for the Gain block)"),
            padding=(10, 4),
        )
        layout.pack(fill="x", pady=4)
        layout.columnconfigure(0, weight=1)
        self.direct_row_var = tk.IntVar(value=-1)
        self.direct_col_var = tk.IntVar(value=-1)
        self.direct_cells: dict[tuple[int, int], tk.Button] = {}
        self.direct_canvas = tk.Canvas(
            layout, bg="#000000", height=248, highlightthickness=0
        )
        self.direct_canvas.grid(row=0, column=0, sticky="ew")
        self.direct_canvas.bind("<Configure>", self._direct_canvas_resized)
        self.direct_target_var = tk.StringVar(
            value=i18n.tr("Gain target: pick an empty spot in the layout above.")
        )
        ttk.Label(layout, textvariable=self.direct_target_var).grid(
            row=1, column=0, sticky="w", pady=(6, 0)
        )
        self._direct_blocks_by_cell: dict[tuple[int, int], dict] = {}
        self._direct_chains: dict[int, dict] = {}
        self._direct_fill_grid([])

        leveling = ttk.LabelFrame(frame, text="Nivelamento medido", padding=(10, 4))
        leveling.pack(fill="x")
        ttk.Button(
            leveling, text=i18n.tr("Apply last leveling adjustments"), command=self._direct_apply_levels
        ).pack(side="left")
        ttk.Label(
            leveling,
            text=i18n.tr("Then save the preset on the Quad Cortex itself."),
            foreground=self.palette["muted"],
        ).pack(side="left", padx=12)
        ttk.Button(leveling, text=i18n.tr("Reload"), command=self._direct_refresh).pack(side="left")

    PORT_IN = {1: "IN 1", 2: "IN 2", 3: "IN 3", 4: "IN 4", 5: "IN 5", 6: "IN 6", 12: "USB 5/6"}
    PORT_OUT = {2: "Out 3/4", 4: "Out 1", 14: "USB 5/6", 16: "Row 3", 19: "Multi Out"}

    def _category_color(self, category: str) -> str:
        text = (category or "").lower()
        if "amplifier" in text:
            return "#f6d7a7"
        if "cab" in text:
            return "#e2cfb3"
        if "overdrive" in text or "fuzz" in text:
            return "#cfe8c7"
        if "delay" in text:
            return "#c7dbe8"
        if "reverb" in text:
            return "#d6c7e8"
        if "compress" in text:
            return "#e8e0c7"
        if "pitch" in text:
            return "#e8c7c7"
        if "modulation" in text:
            return "#c7e8e0"
        if "equalizer" in text:
            return "#e4e4e4"
        if "filter" in text:
            return "#dbe8c7"
        if "wah" in text:
            return "#e8dcc7"
        return "#ececec"

    def _direct_block_widget(self, row: int, column: int):
        block = self._direct_blocks_by_cell.get((row, column))
        if block is None:
            text, color = "·", "#2a2b30"
        elif block["hash"] == 16005:
            text = "GAIN"
            color = "#46d95a"
        else:
            text = block["name"].split(" [")[0][:9]
            color = self._category_color(block.get("category", ""))
        border = tk.Frame(self.direct_canvas, bg=color, padx=1, pady=1)
        button = tk.Button(
            border,
            text=text,
            font=("Segoe UI", 7),
            bg="#0b0b0c",
            fg=color if block is not None else "#5d5d63",
            activebackground="#1c1c1d",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            highlightthickness=0,
            command=lambda: self._direct_pick_cell(row, column),
        )
        button.pack(fill="both", expand=True)
        self.direct_cells[(row, column)] = button
        self._direct_cell_borders[(row, column)] = border
        return border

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
        """Desenha o grid 4x8 como na tela do QC: entrada → blocos → saída."""
        self._direct_blocks_by_cell = {
            (block["row"], block["column"]): block for block in blocks
        }
        if chains is not None:
            self._direct_chains = {chain["row"]: chain for chain in chains}
        canvas = getattr(self, "direct_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        self.direct_cells.clear()
        self._direct_cell_borders: dict[tuple[int, int], tk.Frame] = {}
        width = canvas.winfo_width()
        if width < 200:
            width = getattr(self, "_direct_canvas_width", 900)
        margin = 118
        self._direct_xs = [
            margin + (max(width - 2 * margin, 200) / 8) * (c + 0.5) for c in range(8)
        ]
        self._direct_ys = [30 + row * 58 for row in range(4)]
        xs, ys = self._direct_xs, self._direct_ys
        for row in range(4):
            chain = self._direct_chains.get(row, {})
            y = ys[row]
            tem_bloco = any((row, c) in self._direct_blocks_by_cell for c in range(8))
            entrada_id = chain.get("in", 0)
            saida_id = chain.get("out", 0)
            if entrada_id == 0:
                entrada = "interno" if tem_bloco else "In +"
            else:
                entrada = self.PORT_IN.get(entrada_id, f"IN {entrada_id}")
            if saida_id == 0:
                saida = "interno" if tem_bloco else "Out +"
            elif saida_id in (16, 17, 18):
                saida = f"interno {saida_id}"
            else:
                saida = self.PORT_OUT.get(saida_id, f"Out {saida_id}")
            tag = f"line{row}"
            canvas.create_line(
                margin - 16, y, width - margin + 16, y,
                fill="#cfcfcf", width=2, tags=(tag,),
            )
            canvas.tag_bind(
                tag, "<Button-1>",
                lambda event, r=row: self._direct_pick_at(r, event.x),
            )
            canvas.create_text(
                margin - 24, y, text=entrada, anchor="e", fill="#e2e2e6",
                font=("Segoe UI", 8), tags=(tag,),
            )
            canvas.create_text(
                width - margin + 24, y, text=saida, anchor="w", fill="#e2e2e6",
                font=("Segoe UI", 8), tags=(tag,),
            )
        canvas.bind("<Button-1>", self._direct_canvas_click)
        for (row, column) in sorted(self._direct_blocks_by_cell):
            border = self._direct_block_widget(row, column)
            canvas.create_window(xs[column], ys[row], window=border, width=66, height=30)
        self._direct_highlight()

    def _direct_canvas_click(self, event) -> None:
        ys = getattr(self, "_direct_ys", [])
        if not ys:
            return
        row = min(range(len(ys)), key=lambda index: abs(ys[index] - event.y))
        self._direct_pick_at(row, event.x)

    def _direct_highlight(self) -> None:
        row, column = self.direct_row_var.get(), self.direct_col_var.get()
        borders = getattr(self, "_direct_cell_borders", {})
        for (r, c), border in borders.items():
            block = self._direct_blocks_by_cell.get((r, c))
            if (r, c) == (row, column):
                color = "#f5c518"
            elif block is None:
                color = "#2a2b30"
            elif block["hash"] == 16005:
                color = "#46d95a"
            else:
                color = self._category_color(block.get("category", ""))
            border.configure(bg=color)
        canvas = getattr(self, "direct_canvas", None)
        if canvas is None:
            return
        canvas.delete("sel")
        xs = getattr(self, "_direct_xs", [])
        ys = getattr(self, "_direct_ys", [])
        if row >= 0 and column >= 0 and xs and (row, column) not in self._direct_blocks_by_cell:
            canvas.create_rectangle(
                xs[column] - 34, ys[row] - 18, xs[column] + 34, ys[row] + 18,
                outline="#f5c518", dash=(3, 2), tags=("sel",),
            )

    def _direct_pick_cell(self, row: int, column: int) -> None:
        block = self._direct_blocks_by_cell.get((row, column))
        if block is None:
            self.direct_row_var.set(row)
            self.direct_col_var.set(column)
            self.direct_target_var.set(
                f"Destino do Gain: linha {row}, coluna {column} (vazio)"
            )
            if self.direct is not None and self.direct.connected:
                self.direct_target_var.set(f"Criando o bloco Gain em {row},{column}...")
                self._run_direct(
                    f"Adicionando Gain em {row},{column}...",
                    lambda: self.direct.ensure_gain(row, column),
                    self._direct_gain_added,
                )
        elif block["hash"] == 16005:
            self.direct_row_var.set(row)
            self.direct_col_var.set(column)
            self.direct_target_var.set(
                f"Destino do Gain: linha {row}, coluna {column} (Gain existente)"
            )
        else:
            self.direct_target_var.set(
                f"Linha {row}, coluna {column}: '{block['name']}' — escolha uma vazia para o Gain."
            )
        self._direct_highlight()

    def _direct_gain_added(self, message: str) -> None:
        self.direct_target_var.set(message)
        self._direct_refresh()

    def _run_direct(self, label: str, action, on_done=None) -> None:
        if self.direct_busy:
            return
        if self.direct is None or not self.direct.connected:
            messagebox.showinfo("QC direto", "Conecte ao Quad Cortex primeiro.")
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
            self._direct_connect()

    def _direct_connect(self, silent: bool = False) -> None:
        if not qc_direct.available():
            if not silent:
                messagebox.showinfo("QC direto", qc_direct.install_hint())
            return
        if self.direct is not None and self.direct.connected:
            self._direct_refresh()
            return
        self._connect_silent = silent
        self.direct_busy = True
        self.direct_status_var.set(
            "Conectando ao Quad Cortex..." if not silent else "Procurando o Quad Cortex no USB..."
        )

        def work() -> None:
            try:
                self.direct = qc_direct.DirectQC().open()
                error = None
            except Exception as exc:  # noqa: BLE001
                error = exc
            self.post("direct_connect", error)

        threading.Thread(target=work, daemon=True).start()

    def _direct_disconnect(self) -> None:
        stop = getattr(self, "_watch_stop", None)
        if stop is not None:
            stop.set()
        if self.direct is not None:
            try:
                self.direct.close()
            except Exception:  # noqa: BLE001 - fechar nunca deve travar a UI
                pass
        self.direct = None
        self.direct_status_var.set(i18n.tr("Disconnected."))
        self.direct_info_var.set("")
        self.direct_preset_var.set(i18n.tr("Preset: —"))
        self.direct_scene_var.set(i18n.tr("Current scene: —"))
        self.direct_toggle_btn.configure(text=i18n.tr("Connect"))
        self._direct_chains = {}
        self._direct_fill_grid([])

    def _start_watch(self) -> None:
        thread = getattr(self, "_watch_thread", None)
        if thread is not None and thread.is_alive():
            return
        self._watch_stop = threading.Event()
        self._watch_position: str | None = None

        def loop() -> None:
            while not self._watch_stop.is_set():
                if (
                    not self.direct_busy
                    and not getattr(self, "_watch_pause", False)
                    and self.direct is not None
                    and self.direct.connected
                ):
                    try:
                        now = self.direct.setlist_position()
                    except Exception:  # noqa: BLE001 - leitura de fundo
                        now = None
                    if now:
                        if self._watch_position is None:
                            self._watch_position = now
                        elif now != self._watch_position:
                            self._watch_position = now
                            self.post("preset_changed", now)
                self._watch_stop.wait(4.0)

        self._watch_thread = threading.Thread(target=loop, daemon=True)
        self._watch_thread.start()

    def _direct_refresh(self) -> None:
        def read() -> dict:
            data = self.direct.layout()
            return {
                "info": self.direct.info(),
                "preset": self.direct.preset_name(),
                "scene": self.direct.current_scene(),
                "chains": data["chains"],
                "blocks": data["blocks"],
            }

        self._run_direct("Lendo o preset do QC...", read, self._direct_show)

    def _direct_show(self, data: dict) -> None:
        info = data.get("info") or {}
        self.direct_info_var.set(
            f"{info.get('name') or 'Quad Cortex'} · {info.get('device')} · CorOS {info.get('firmware')}"
        )
        self.direct_preset_var.set(f"Preset: {data.get('preset') or '?'}")
        scene = data.get("scene")
        self.direct_scene_var.set(
            f"Cena atual: {SCENES[scene]}" if scene is not None else "Cena atual: ?"
        )
        self._direct_blocks = data.get("blocks") or []
        self._direct_fill_grid(self._direct_blocks, data.get("chains"))

    def _direct_apply_levels(self) -> None:
        rows = self.last_rows or []
        if not rows:
            messagebox.showinfo(
                "Nivelamento", "Rode a medição primeiro para ter os ajustes medidos."
            )
            return
        pair = rows[0].get("pair")
        same_pair = [row for row in rows if row.get("pair") == pair] or rows
        plano = scene_gains(same_pair, PEAK_LIMIT_DB)
        levels = plano["levels"]
        deltas = {SCENES.index(letter): gain for letter, gain in plano["gains"].items()}
        limited = plano["limited"]
        if not levels:
            messagebox.showinfo("Nivelamento", "Nenhuma cena com sinal medido.")
            return
        if not any(abs(value) >= 0.05 for value in deltas.values()):
            messagebox.showinfo("Nivelamento", "Todas as cenas já estão no mesmo nível.")
            return
        summary = "\n".join(
            f"Cena {letter}: {levels[letter][0]:.1f} dBFS · pico {levels[letter][1]:.1f}"
            f" → ganho {plano['gains'][letter]:+.1f} dB"
            f" (pico final {levels[letter][1] + plano['gains'][letter]:.1f})"
            + (" (limitado)" if letter in limited else "")
            for letter in sorted(levels)
        )
        row = self.direct_row_var.get()
        column = self.direct_col_var.get()
        if row < 0 or column < 0:
            messagebox.showinfo(
                "Nivelamento",
                "Escolha no layout do preset onde o bloco Gain será colocado.",
            )
            return
        destino = f"linha {row}, coluna {column}"
        if not messagebox.askyesno(
            i18n.tr("Apply to QC"),
            f"Saída {pair or '1+2'} · bloco Gain em {destino}:\n\n"
            f"Referência: {plano['reference_db']:.1f} dBFS (meio entre a mais alta e a "
            f"mais baixa) · teto {PEAK_LIMIT_DB} dBFS\n"
            f"{summary}\n\n"
            "Isso usa/cria um bloco Gain nessa posição. Aplicar?",
        ):
            return
        self._run_direct(
            "Aplicando ajustes nas cenas...",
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
        if announce:
            self.status_var.set(f"{len(self.outputs)} porta(s) MIDI de saída encontradas.")

    def _port_index(self) -> int:
        name = self.port_var.get()
        if name and name in self.outputs:
            return self.outputs.index(name)
        return midi.find_output()[0]

    # ------------------------------------------------------------- medição
    def _selected_outputs(self) -> list[tuple[str, str]]:
        return [
            (pair, f"Quad Cortex ({pair}) (Quad Cortex)")
            for pair in OUTPUT_PAIRS
            if self.output_vars[pair].get()
        ]

    def test_outputs(self) -> None:
        """Grava 2 s de cada saída marcada e mostra qual tem som."""
        if self.busy:
            return
        pairs = self._selected_outputs()
        if not pairs:
            messagebox.showwarning("NKQCtone", "Marque ao menos uma saída para testar.")
            return
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            messagebox.showerror("ffmpeg", "A captura de áudio precisa do ffmpeg.")
            return
        workdir = Path(tempfile.gettempdir()) / "nkqctone-listen"
        workdir.mkdir(parents=True, exist_ok=True)
        self._set_busy(True)
        self.set_status("Testando saídas...")

        def work() -> None:
            try:
                lines = []
                for pair, device in pairs:
                    path = workdir / f"teste-{pair.replace('+', '-')}.wav"
                    record(ffmpeg, device, 2.0, path)
                    data = measure(str(path))
                    estado = "com som" if data["rms_db"] > -60 else "mudo"
                    lines.append(
                        f"{pair}: RMS {data['rms_db']:.1f} dB · pico {data['peak_db']:.1f} dB ({estado})"
                    )
                self.post("test_done", lines)
            except Exception as exc:  # noqa: BLE001 - mostra na UI
                self.post("error", f"Teste de saídas falhou: {exc}")
            finally:
                self.post("busy", False)

        threading.Thread(target=work, daemon=True).start()

    def start_session(self) -> None:
        if self.busy:
            return
        scenes = [letter for letter in SCENES if self.scene_vars[letter].get()]
        if not scenes:
            messagebox.showwarning("NKQCtone", "Marque ao menos uma cena para medir.")
            return
        if self.direct_row_var.get() < 0 or self.direct_col_var.get() < 0:
            messagebox.showwarning(
                "Nivelamento",
                "Primeiro escolha no layout do preset onde o bloco Gain será colocado.",
            )
            return
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            messagebox.showerror(
                "ffmpeg",
                "A captura de áudio precisa do ffmpeg.\n\nInstale com: winget install ffmpeg",
            )
            return
        try:
            port_index = self._port_index()
        except midi.MidiError as exc:
            messagebox.showerror("MIDI", str(exc))
            return
        outputs = self._selected_outputs()
        if not outputs:
            messagebox.showwarning("NKQCtone", "Marque ao menos uma saída USB para capturar.")
            return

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
            "out": self.out_var.get().strip() or "out",
        }
        self.stop_event.clear()
        self.progress_var.set(0.0)
        self._set_busy(True)
        self.set_status(i18n.tr("Measuring..."))
        self.log(
            f"Medição · cenas {', '.join(scenes)} · {params['seconds']:g}s por cena · "
            f"saídas {', '.join(pair for pair, _ in outputs)}"
        )
        threading.Thread(
            target=self._session_worker, args=(port_index, ffmpeg, params), daemon=True
        ).start()

    def stop_session(self) -> None:
        self.stop_event.set()
        self.set_status(i18n.tr("Stopping after the current step..."))

    def _session_worker(self, port_index: int, ffmpeg: str, params: dict) -> None:
        self._watch_pause = True
        controller = midi.MidiController(
            midi.WinMMBackend(port_index), channel=params["channel"]
        )
        try:
            controller.open()
        except midi.MidiError as exc:
            self.post("error", f"Não foi possível abrir a porta MIDI: {exc}")
            return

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
            self.set_status(f"Cena {scene} ativa · {done['count'] + 1} de {total}")
            if params["wait"] and done["count"] == 0:
                self._ask(
                    f"Cena {scene}",
                    "Toque a MESMA frase em todas as cenas.\n\n"
                    f"A cena {scene} já está ativa. Pressione OK para gravar "
                    f"{params['seconds']:g}s e seguir para as outras cenas.",
                )

        def select(scene: str) -> None:
            if self.stop_event.is_set():
                raise Cancelled()
            value = controller.scene(scene)
            self.log(f"Cena {scene}: CC 43 = {value} enviado ao Quad Cortex")

        def capture_for(device: str, pair: str):
            def capture(scene: str) -> str:
                if self.stop_event.is_set():
                    raise Cancelled()
                path = out_dir / (
                    f"sessao-{stamp}-{pair.replace('+', '-')}-{scene.lower()}.wav"
                )
                record(ffmpeg, device, params["seconds"], path)
                done["count"] += 1
                self.post("progress", 100.0 * done["count"] / total)
                return str(path)

            return capture

        def measure_for(pair: str):
            def measure_pair(path: str) -> dict:
                data = measure(path)
                if data["rms_db"] <= -60:
                    self.set_status(
                        f"Saída {pair}: cena sem sinal — confira a entrada/saída USB do QC"
                    )
                    self.log(f"Saída {pair}: captura muda; confira IN/USB e OUT/USB no QC.")
                return data

            return measure_pair

        all_rows: list[dict] = []
        all_measures: dict[str, dict] = {}
        try:
            for pair, device in outputs:
                self.log(f"Capturando da saída USB {pair} ({device}).")
                measures, rows = run_session(
                    params["scenes"],
                    select=select,
                    capture=capture_for(device, pair),
                    measure=measure_for(pair),
                    before=before,
                    target_db=params["target"],
                    match=params["match"],
                    ceiling=params["ceiling"],
                    settle=params["settle"],
                    log=self.log,
                )
                for row in rows:
                    row["pair"] = pair
                    row["scene_letter"] = row["scene"]
                    row["scene"] = f"{pair} · {row['scene']}"
                all_rows.extend(rows)
                all_measures.update(
                    {f"{pair} · {name}": data for name, data in measures.items()}
                )
        except Cancelled:
            self.log("Medição cancelada pelo usuário.")
            self.post("busy", False)
            self.post("status", "Medição cancelada.")
            return
        except Exception as exc:  # noqa: BLE001 - reporta na UI
            self.post("error", f"Medição interrompida: {exc}")
            return
        finally:
            controller.close()
            self._watch_pause = False

        self.post("session", all_rows)

    def _session_done(self, rows: list[dict]) -> None:
        self.last_rows = rows
        self.progress_var.set(100.0)
        self.status_var.set(i18n.tr("Measurement finished."))
        self._set_busy(False)
        for line in table(rows).splitlines():
            self._append_log(line)
        self._direct_apply_levels()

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
        self.after(100, self._poll)

    def _handle(self, kind: str, payload) -> None:
        if kind == "log":
            self._append_log(str(payload))
        elif kind == "status":
            self.status_var.set(str(payload))
        elif kind == "progress":
            self.progress_var.set(float(payload))
        elif kind == "busy":
            self._set_busy(bool(payload))
        elif kind == "session":
            self._session_done(payload)
        elif kind == "error":
            self._set_busy(False)
            self._append_log(f"ERRO: {payload}")
            self.status_var.set(i18n.tr("Error."))
            messagebox.showerror("NKQCtone", str(payload))
        elif kind == "test_done":
            linhas = "\n".join(payload)
            self._append_log(linhas)
            self.status_var.set(i18n.tr("Output test finished."))
            messagebox.showinfo("Teste de saídas", linhas)
        elif kind == "direct":
            callback, result, error = payload
            self.direct_busy = False
            if error is not None:
                self.direct_status_var.set(f"{i18n.tr('Error.')} {error}")
                messagebox.showerror("QC direto (USB)", str(error))
            else:
                self.direct_status_var.set(
                    "Conectado." if self.direct and self.direct.connected else "Pronto."
                )
                if callback is not None:
                    callback(result)
        elif kind == "direct_connect":
            self.direct_busy = False
            silent = getattr(self, "_connect_silent", False)
            if payload is not None:
                self.direct_status_var.set(f"{i18n.tr('Error.')} {payload}")
                if not silent:
                    messagebox.showerror("QC direto (USB)", str(payload))
                return
            self.direct_status_var.set(i18n.tr("Connected to Quad Cortex."))
            self.direct_toggle_btn.configure(text=i18n.tr("Disconnect"))
            self._direct_refresh()
            self._start_watch()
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
        self.start_btn.configure(state=state)
        self.stop_btn.configure(state="normal" if busy else "disabled")

    def _ask(self, title: str, text: str) -> None:
        done = threading.Event()

        def show() -> None:
            try:
                messagebox.showinfo(title, text)
            finally:
                done.set()

        self.after(0, show)
        while not done.wait(0.1):
            if self.stop_event.is_set():
                raise Cancelled()

    def _cleanup_audio_files(self) -> None:
        """Apaga as gravações WAV geradas pelo app ao fechar (evita pasta gigante)."""
        workdir = Path(tempfile.gettempdir()) / "nkqctone-listen"
        shutil.rmtree(workdir, ignore_errors=True)
        out_dir = Path(self.out_var.get().strip() or "out")
        if out_dir.is_dir():
            for pattern in ("sessao-*.wav", "teste-*.wav", "sinal-teste.wav"):
                for file in out_dir.glob(pattern):
                    try:
                        file.unlink()
                    except OSError:
                        pass

    def destroy(self) -> None:
        stop = getattr(self, "_watch_stop", None)
        if stop is not None:
            stop.set()
        self._cleanup_audio_files()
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
