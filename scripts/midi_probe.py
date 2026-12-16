"""Sonda MIDI do NKQCtone (Windows, sem dependências externas).

Lista as portas MIDI do sistema e, opcionalmente, escuta mensagens recebidas.
Nada é enviado ao Quad Cortex.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import time

winmm = ctypes.WinDLL("winmm")

MIM_DATA = 0x3C3
CALLBACK_FUNCTION = 0x30000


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


winmm.midiOutGetNumDevs.restype = wt.UINT
winmm.midiInGetNumDevs.restype = wt.UINT
winmm.midiOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIOUTCAPS), wt.UINT]
winmm.midiInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIINCAPS), wt.UINT]
winmm.midiOutOpen.argtypes = [
    ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, wt.UINT
]
winmm.midiOutShortMsg.argtypes = [ctypes.c_void_p, wt.DWORD]
winmm.midiOutClose.argtypes = [ctypes.c_void_p]


def list_ports() -> tuple[list[str], list[str]]:
    inputs = []
    for i in range(winmm.midiInGetNumDevs()):
        caps = MIDIINCAPS()
        if winmm.midiInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            inputs.append(caps.szPname)
    outputs = []
    for i in range(winmm.midiOutGetNumDevs()):
        caps = MIDIOUTCAPS()
        if winmm.midiOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            outputs.append(caps.szPname)
    return inputs, outputs


def listen(index: int, seconds: float) -> list[tuple[int, int, int]]:
    received: list[tuple[int, int, int]] = []
    callback_type = ctypes.WINFUNCTYPE(
        None, ctypes.c_void_p, wt.UINT, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t
    )

    def on_message(_handle, message, _instance, param1, _param2):
        if message == MIM_DATA:
            received.append(
                (param1 & 0xFF, (param1 >> 8) & 0xFF, (param1 >> 16) & 0xFF)
            )

    callback = callback_type(on_message)
    handle = ctypes.c_void_p()
    result = winmm.midiInOpen(
        ctypes.byref(handle), index, ctypes.cast(callback, ctypes.c_void_p), 0, CALLBACK_FUNCTION
    )
    if result != 0:
        raise OSError(f"midiInOpen falhou (código {result})")
    winmm.midiInStart(handle)
    print(f"Escutando {seconds:g}s... toque/troque algo no Quad Cortex.")
    deadline = time.time() + seconds
    try:
        while time.time() < deadline:
            time.sleep(0.1)
    finally:
        winmm.midiInStop(handle)
        winmm.midiInClose(handle)
    return received


def send_short(port: int, status: int, data1: int = 0, data2: int = 0) -> None:
    handle = ctypes.c_void_p()
    result = winmm.midiOutOpen(ctypes.byref(handle), port, 0, 0, 0)
    if result != 0:
        raise OSError(f"midiOutOpen falhou (código {result})")
    try:
        winmm.midiOutShortMsg(handle, status | (data1 << 8) | (data2 << 16))
    finally:
        winmm.midiOutClose(handle)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", type=float, default=0, help="segundos de escuta")
    parser.add_argument("--port", type=int, default=0, help="índice da porta de entrada")
    parser.add_argument("--out-port", type=int, default=3, help="índice da porta de saída")
    parser.add_argument("--channel", type=int, default=1, help="canal MIDI 1-16")
    parser.add_argument("--send", default=None, help='ex.: "cc:123=0" ou "pc:22"')
    args = parser.parse_args()

    inputs, outputs = list_ports()
    print("Entradas MIDI:")
    for i, name in enumerate(inputs):
        print(f"  [{i}] {name}")
    print("Saídas MIDI:")
    for i, name in enumerate(outputs):
        print(f"  [{i}] {name}")

    if args.send:
        kind, rest = args.send.split(":", 1)
        channel = max(1, min(16, args.channel)) - 1
        if kind == "cc":
            number, value = rest.split("=", 1)
            send_short(args.out_port, 0xB0 | channel, int(number), int(value))
        elif kind == "pc":
            send_short(args.out_port, 0xC0 | channel, int(rest))
        else:
            raise SystemExit(f"Formato desconhecido: {args.send}")
        print(f"Enviado: {args.send} (canal {channel + 1}) na porta {args.out_port}")

    if args.listen:
        messages = listen(args.port, args.listen)
        print(f"{len(messages)} mensagens recebidas:")
        for status, data1, data2 in messages:
            kind = "CC" if status & 0xF0 == 0xB0 else f"0x{status & 0xF0:02X}"
            print(f"  {kind} canal={(status & 0x0F) + 1} d1={data1} d2={data2}")
        if not messages:
            print("  (nenhuma mensagem)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
