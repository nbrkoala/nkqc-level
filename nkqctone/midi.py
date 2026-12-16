"""Controle MIDI do Quad Cortex via winmm (Windows), sem dependências externas.

Mapa usado (conferido no manual e testado no aparelho):

- CC 0 / 32: banco de presets (MSB / LSB = setlist)
- CC 1 / 2: expression pedal 1 / 2
- CC 35..42: footswitches A..H
- CC 43: cenas A..H (valores 0..7)
- CC 44: tap tempo
- CC 45: tuner (0-63 fecha, 64-127 abre)
- CC 46: gig view (0-63 fecha, 64-127 abre)
- CC 47: modo (0 preset, 1 scene, 2 stomp)
- CC 62: ignorar Program Change duplicado
- Program Change: preset 0-based, 8 por banco ("3G" = 22)
"""

from __future__ import annotations

import sys

SCENES = "ABCDEFGH"
FOOTSWITCH_CC = {letter: 35 + index for index, letter in enumerate(SCENES)}
CC_BANK_MSB = 0
CC_BANK_LSB = 32
CC_SCENE = 43
CC_TAP_TEMPO = 44
CC_TUNER = 45
CC_GIG_VIEW = 46
CC_MODE = 47
CC_LOOPER = 48
CC_IGNORE_DUPLICATE_PC = 62
CC_PRESET_STEP = 63
CC_ROW = {row: 65 + row for row in range(4)}
MODES = {"preset": 0, "scene": 1, "stomp": 2}
SCENE_VALUES = {letter: index for index, letter in enumerate(SCENES)}


class MidiError(RuntimeError):
    """Falha ao abrir uma porta MIDI ou enviar mensagem."""


def scene_value(name: str) -> int:
    """Converte 'A'..'H' (maiúscula ou minúscula) no valor 0..7 do CC 43."""
    key = str(name).strip().upper()
    if key not in SCENE_VALUES:
        raise ValueError(f"cena inválida: {name!r} (use A–H)")
    return SCENE_VALUES[key]


def scene_label(value: int) -> str:
    if not 0 <= int(value) <= 7:
        raise ValueError(f"valor de cena fora de 0–7: {value!r}")
    return SCENES[int(value)]


def preset_index(value: int | str) -> int:
    """Converte 22, '22' ou '3G' no índice 0-based do Program Change."""
    if isinstance(value, int):
        index = value
    else:
        text = str(value).strip().upper()
        if text.isdigit():
            index = int(text)
        elif len(text) >= 2 and text[:-1].isdigit() and text[-1] in SCENE_VALUES:
            index = (int(text[:-1]) - 1) * 8 + SCENE_VALUES[text[-1]]
        else:
            raise ValueError(f"preset inválido: {value!r} (use 22, '3G' ou '1A')")
    if not 0 <= index <= 127:
        raise ValueError(f"preset fora de 0–127: {index}")
    return index


def preset_label(index: int) -> str:
    """Converte o índice 0-based no rótulo do QC (ex.: 22 -> '3G')."""
    index = int(index)
    if not 0 <= index <= 127:
        raise ValueError(f"preset fora de 0–127: {index}")
    return f"{index // 8 + 1}{SCENES[index % 8]}"


def _check_channel(channel: int) -> int:
    channel = int(channel)
    if not 1 <= channel <= 16:
        raise ValueError(f"canal MIDI fora de 1–16: {channel}")
    return channel


def _check_data(value: int, label: str) -> int:
    value = int(value)
    if not 0 <= value <= 127:
        raise ValueError(f"{label} MIDI fora de 0–127: {value}")
    return value


def cc_message(channel: int, number: int, value: int) -> tuple[int, int, int]:
    """Monta (status, data1, data2) de um Control Change."""
    return 0xB0 | (_check_channel(channel) - 1), _check_data(number, "CC"), _check_data(value, "valor")


def pc_message(channel: int, program: int) -> tuple[int, int, int]:
    """Monta (status, data1, data2) de um Program Change."""
    return 0xC0 | (_check_channel(channel) - 1), _check_data(program, "program"), 0


_WINMM = None


def _load_winmm():
    """Carrega a winmm e declara as assinaturas das funções usadas."""
    global _WINMM
    if _WINMM is not None:
        return _WINMM
    if sys.platform != "win32":
        raise MidiError("controle MIDI via winmm é exclusivo do Windows")

    import ctypes
    import ctypes.wintypes as wt

    class MIDIOUTCAPS(ctypes.Structure):
        _fields_ = [
            ("wMid", wt.WORD),
            ("wPid", wt.WORD),
            ("vDriverVersion", wt.UINT),
            ("szPname", wt.WCHAR * 32),
            ("wTechnology", wt.WORD),
            ("wVoices", wt.WORD),
            ("wNotes", wt.WORD),
            ("wChannelMask", wt.WORD),
            ("dwSupport", wt.DWORD),
        ]

    class MIDIINCAPS(ctypes.Structure):
        _fields_ = [
            ("wMid", wt.WORD),
            ("wPid", wt.WORD),
            ("vDriverVersion", wt.UINT),
            ("szPname", wt.WCHAR * 32),
            ("dwSupport", wt.DWORD),
        ]

    winmm = ctypes.WinDLL("winmm")
    winmm.midiOutGetNumDevs.restype = wt.UINT
    winmm.midiInGetNumDevs.restype = wt.UINT
    winmm.midiOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIOUTCAPS), wt.UINT]
    winmm.midiInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIINCAPS), wt.UINT]
    winmm.midiOutOpen.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_size_t,
        wt.UINT,
    ]
    winmm.midiOutShortMsg.argtypes = [ctypes.c_void_p, wt.DWORD]
    winmm.midiOutClose.argtypes = [ctypes.c_void_p]
    _WINMM = (winmm, MIDIINCAPS, MIDIOUTCAPS)
    return _WINMM


def list_ports() -> tuple[list[str], list[str]]:
    """Devolve (entradas, saídas) MIDI do sistema."""
    if sys.platform != "win32":
        return [], []
    import ctypes

    winmm, MIDIINCAPS, MIDIOUTCAPS = _load_winmm()
    inputs = []
    for index in range(winmm.midiInGetNumDevs()):
        caps = MIDIINCAPS()
        if winmm.midiInGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            inputs.append(caps.szPname)
    outputs = []
    for index in range(winmm.midiOutGetNumDevs()):
        caps = MIDIOUTCAPS()
        if winmm.midiOutGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            outputs.append(caps.szPname)
    return inputs, outputs


def find_output(hint: str = "Quad Cortex") -> tuple[int, str]:
    """Encontra o índice da porta de saída que contém o texto (ex.: 'Quad Cortex')."""
    _, outputs = list_ports()
    needle = hint.lower()
    for index, name in enumerate(outputs):
        if needle in name.lower():
            return index, name
    available = ", ".join(outputs) if outputs else "nenhuma"
    raise MidiError(f"porta de saída contendo {hint!r} não encontrada (saídas: {available})")


class WinMMBackend:
    """Backend que abre uma porta de saída da winmm e envia mensagens curtas."""

    def __init__(self, port: int):
        self.port = int(port)
        self._handle = None
        self._winmm = None

    def open(self) -> None:
        import ctypes

        winmm, _, _ = _load_winmm()
        handle = ctypes.c_void_p()
        result = winmm.midiOutOpen(ctypes.byref(handle), self.port, 0, 0, 0)
        if result != 0:
            raise MidiError(f"midiOutOpen falhou na porta {self.port} (código {result})")
        self._winmm = winmm
        self._handle = handle

    def send(self, status: int, data1: int = 0, data2: int = 0) -> None:
        if self._handle is None:
            raise MidiError("porta MIDI não está aberta")
        self._winmm.midiOutShortMsg(self._handle, status | (data1 << 8) | (data2 << 16))

    def close(self) -> None:
        if self._handle is not None:
            self._winmm.midiOutClose(self._handle)
            self._handle = None


class MidiController:
    """Mensagens de alto nível para o Quad Cortex."""

    def __init__(self, backend, channel: int = 1):
        self.backend = backend
        self.channel = _check_channel(channel)

    def open(self) -> "MidiController":
        opener = getattr(self.backend, "open", None)
        if opener is not None:
            opener()
        return self

    def close(self) -> None:
        closer = getattr(self.backend, "close", None)
        if closer is not None:
            closer()

    def __enter__(self) -> "MidiController":
        return self.open()

    def __exit__(self, *_exc) -> None:
        self.close()

    def send_cc(self, number: int, value: int) -> None:
        self.backend.send(*cc_message(self.channel, number, value))

    def send_pc(self, program: int) -> None:
        self.backend.send(*pc_message(self.channel, program))

    def scene(self, name: str) -> int:
        value = scene_value(name)
        self.send_cc(CC_SCENE, value)
        return value

    def preset(self, value: int | str) -> int:
        index = preset_index(value)
        self.send_pc(index)
        return index

    def footswitch(self, name: str, value: int = 127) -> int:
        key = str(name).strip().upper()
        if key not in FOOTSWITCH_CC:
            raise ValueError(f"footswitch inválido: {name!r} (use A–H)")
        self.send_cc(FOOTSWITCH_CC[key], value)
        return FOOTSWITCH_CC[key]

    def mode(self, name: str) -> int:
        key = str(name).strip().lower()
        if key not in MODES:
            raise ValueError(f"modo inválido: {name!r} (use preset, scene ou stomp)")
        self.send_cc(CC_MODE, MODES[key])
        return MODES[key]

    def tap_tempo(self) -> None:
        self.send_cc(CC_TAP_TEMPO, 127)

    def tuner(self, on: bool = True) -> None:
        self.send_cc(CC_TUNER, 127 if on else 0)

    def gig_view(self, on: bool = True) -> None:
        self.send_cc(CC_GIG_VIEW, 127 if on else 0)
