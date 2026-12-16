"""Interface de linha de comando do NKQCtone."""

from __future__ import annotations

import argparse
import time
import webbrowser
from pathlib import Path

from . import __version__, midi
from .capture import QC_DEVICE, find_ffmpeg, record
from .level import measure, plan, table
from .render import render_leveling
from .session import run_session
from .util import slug, write_html

ROOT = Path(__file__).resolve().parent.parent


def cmd_level(args) -> int:
    measures = {}
    for item in args.scene:
        if "=" not in item:
            raise SystemExit(f'Use --scene "Nome=caminho.wav" (recebido: {item})')
        name, path = item.split("=", 1)
        measures[name.strip()] = measure(path.strip())
    rows = plan(measures, target_db=args.target, match=args.match, ceiling=args.ceiling)
    print(table(rows))
    if args.out:
        meta = {"target": args.target, "match": args.match, "ceiling": args.ceiling}
        path = write_html(render_leveling(rows, meta), args.out, "nivelamento")
        print(f"Relatório: {path}")
    return 0


def cmd_capture(args) -> int:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("Captura via dshow precisa de Windows + ffmpeg no PATH.")
        print("Instale com: winget install ffmpeg")
        return 1
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"captura-{slug(args.label)}-{time.strftime('%Y%m%d-%H%M%S')}.wav"
    print(f"Gravando {args.seconds:g}s de '{args.device}'...", flush=True)
    record(ffmpeg, args.device, args.seconds, path)
    print(f"Áudio salvo: {path}")
    if args.analyze:
        row = plan({args.label: measure(path)}, target_db=args.target)[0]
        print(
            f"Cena {row['scene']}: RMS {row['rms_db']:.1f} dBFS · pico {row['peak_db']:.1f} dBFS"
            f" · ajuste {row['delta_db']:+.1f} dB ({row['status']})"
        )
    return 0


def _open_controller(args) -> tuple[midi.MidiController, int, str]:
    """Abre a porta de saída do QC (por nome ou índice) e devolve o controlador."""
    port = getattr(args, "port", None)
    name = ""
    if port is None:
        port, name = midi.find_output(getattr(args, "port_hint", "Quad Cortex"))
    else:
        port = int(port)
        _, outputs = midi.list_ports()
        name = outputs[port] if 0 <= port < len(outputs) else f"porta {port}"
    controller = midi.MidiController(midi.WinMMBackend(port), channel=args.channel)
    controller.open()
    return controller, port, name


def cmd_midi(args) -> int:
    def show_ports() -> None:
        inputs, outputs = midi.list_ports()
        print("Entradas MIDI:")
        for index, name in enumerate(inputs):
            print(f"  [{index}] {name}")
        print("Saídas MIDI:")
        for index, name in enumerate(outputs):
            marker = "  (Quad Cortex)" if "quad cortex" in name.lower() else ""
            print(f"  [{index}] {name}{marker}")

    if not midi.list_ports()[1]:
        print("Nenhuma porta MIDI de saída encontrada (Windows + QC por USB?).")
        return 1

    if args.action == "list":
        show_ports()
        return 0

    try:
        controller, port, name = _open_controller(args)
    except midi.MidiError as exc:
        print(f"Erro MIDI: {exc}")
        show_ports()
        return 1

    try:
        if args.action == "scene":
            if not args.name:
                print("Use --name A..H para escolher a cena.")
                return 1
            value = controller.scene(args.name)
            print(f"Cena {args.name.upper()} enviada (CC 43 = {value}) em '{name}'.")
        elif args.action == "preset":
            if args.preset is None:
                print("Use --preset 22 ou --preset 3G.")
                return 1
            index = controller.preset(args.preset)
            print(f"Preset {midi.preset_label(index)} enviado (PC {index}) em '{name}'.")
        elif args.action == "mode":
            if not args.mode:
                print("Use --mode preset|scene|stomp.")
                return 1
            controller.mode(args.mode)
            print(f"Modo {args.mode} enviado (CC 47 = {midi.MODES[args.mode]}) em '{name}'.")
        elif args.action == "footswitch":
            if not args.name:
                print("Use --name A..H para escolher o footswitch.")
                return 1
            number = controller.footswitch(args.name)
            print(f"Footswitch {args.name.upper()} pisado (CC {number} = 127) em '{name}'.")
        elif args.action == "tap":
            controller.tap_tempo()
            print(f"Tap tempo enviado (CC 44) em '{name}'.")
        elif args.action == "tuner":
            on = args.state != "off"
            controller.tuner(on)
            print(f"Tuner {'aberto' if on else 'fechado'} (CC 45 = {127 if on else 0}) em '{name}'.")
        elif args.action == "gig-view":
            on = args.state != "off"
            controller.gig_view(on)
            print(f"Gig View {'aberta' if on else 'fechada'} (CC 46) em '{name}'.")
    except (midi.MidiError, ValueError) as exc:
        print(f"Erro MIDI: {exc}")
        return 1
    finally:
        controller.close()
    return 0


def cmd_session(args) -> int:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("A sessão guiada precisa de Windows com ffmpeg no PATH (captura dshow).")
        print("Instale com: winget install ffmpeg")
        return 1
    scenes = [item.strip().upper() for item in args.scenes.split(",") if item.strip()]
    try:
        for name in scenes:
            midi.scene_value(name)
    except ValueError as exc:
        print(f"Erro: {exc}")
        return 1
    if not scenes:
        print("Informe ao menos uma cena em --scenes (ex.: A,B,C,D).")
        return 1

    try:
        controller, port, port_name = _open_controller(args)
    except midi.MidiError as exc:
        print(f"Erro MIDI: {exc}")
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    print(f"Sessão em '{port_name}' · cenas {', '.join(scenes)} · {args.seconds:g}s por cena")
    if args.wait:
        print("Toque a MESMA frase em todas as cenas para a comparação valer.")

    def before(name: str) -> None:
        if args.wait:
            input(f"\nCena {name}: prepare a frase e pressione Enter para gravar... ")

    def capture(name: str) -> str:
        path = out_dir / f"sessao-{stamp}-{slug(name)}.wav"
        return str(record(ffmpeg, args.device, args.seconds, path))

    try:
        measures, rows = run_session(
            scenes,
            select=controller.scene,
            capture=capture,
            measure=measure,
            before=before,
            target_db=args.target,
            match=args.match,
            ceiling=args.ceiling,
            settle=args.settle,
        )
    finally:
        controller.close()

    print()
    print(table(rows))
    meta = {
        "target": args.target,
        "match": args.match,
        "ceiling": args.ceiling,
        "source": f"sessão guiada via MIDI · porta '{port_name}' · {args.seconds:g}s por cena",
        "files": {name: data["file"] for name, data in measures.items()},
    }
    path = write_html(render_leveling(rows, meta), args.out, "nivelamento-sessao")
    print(f"Relatório: {path}")
    if args.open:
        webbrowser.open(path.resolve().as_uri())
    return 0


def cmd_gui(args) -> int:
    from .gui import main as gui_main

    return gui_main()


def _add_midi_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--port", type=int, default=None,
        help="índice da porta MIDI de saída (padrão: detecta 'Quad Cortex')",
    )
    parser.add_argument("--port-hint", default="Quad Cortex", help="texto para achar a porta de saída")
    parser.add_argument("--channel", type=int, default=1, help="canal MIDI 1-16 (padrão: 1)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nkqctone",
        description="Nivela o volume das cenas do Quad Cortex por medição de áudio e controla o aparelho.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    level = sub.add_parser("level", help="mede WAVs de cenas e recomenda ajustes")
    level.add_argument("--scene", action="append", required=True, help='ex.: "A=gravacao_a.wav"')
    level.add_argument("--target", type=float, default=-18.0, help="RMS alvo em dBFS (padrão: -18)")
    level.add_argument("--match", action="store_true", help="iguala as cenas à mais alta em vez do alvo")
    level.add_argument("--ceiling", type=float, default=-1.0, help="teto de pico em dBFS (padrão: -1)")
    level.add_argument("--out", default=None, help="pasta para o relatório HTML (opcional)")
    level.set_defaults(func=cmd_level)

    capture = sub.add_parser("capture", help="grava a saída USB do Quad Cortex via ffmpeg")
    capture.add_argument("--label", default="cena", help="nome da cena capturada")
    capture.add_argument("--seconds", type=float, default=15.0, help="duração da gravação")
    capture.add_argument("--device", default=QC_DEVICE, help="dispositivo dshow")
    capture.add_argument("--out", default="out", help="pasta de saída")
    capture.add_argument("--target", type=float, default=-18.0, help="RMS alvo do nivelamento")
    capture.add_argument("--analyze", action="store_true", help="mede e sugere o ajuste ao final")
    capture.set_defaults(func=cmd_capture)

    midi_parser = sub.add_parser("midi", help="controla o Quad Cortex por MIDI (presets, cenas, footswitches)")
    midi_parser.add_argument(
        "action",
        choices=["list", "scene", "preset", "mode", "footswitch", "tap", "tuner", "gig-view"],
        help="list mostra as portas; os demais enviam a mensagem correspondente",
    )
    midi_parser.add_argument("--name", default=None, help="cena ou footswitch A..H")
    midi_parser.add_argument("--preset", default=None, help="preset 0-127 ou rótulo do QC (ex.: 3G)")
    midi_parser.add_argument("--mode", default=None, choices=sorted(midi.MODES))
    midi_parser.add_argument("--state", default="on", choices=["on", "off"], help="para tuner/gig-view")
    _add_midi_args(midi_parser)
    midi_parser.set_defaults(func=cmd_midi)

    session = sub.add_parser("session", help="nivela as cenas trocando, gravando e medindo automaticamente")
    session.add_argument("--scenes", default="A,B,C,D,E,F,G,H", help="cenas a medir (padrão: A..H)")
    session.add_argument("--seconds", type=float, default=12.0, help="duração da gravação por cena")
    session.add_argument("--settle", type=float, default=1.5, help="espera após trocar de cena (s)")
    session.add_argument("--device", default=QC_DEVICE, help="dispositivo dshow de captura")
    session.add_argument("--target", type=float, default=-18.0, help="RMS alvo em dBFS")
    session.add_argument("--match", action="store_true", help="iguala as cenas à mais alta")
    session.add_argument("--ceiling", type=float, default=-1.0, help="teto de pico em dBFS")
    session.add_argument("--wait", action="store_true", help="pede Enter antes de gravar cada cena")
    session.add_argument("--out", default="out", help="pasta das gravações e do relatório")
    session.add_argument("--open", action="store_true", help="abre o relatório no navegador")
    _add_midi_args(session)
    session.set_defaults(func=cmd_session)

    gui = sub.add_parser("gui", help="abre a interface gráfica do NKQCtone")
    gui.set_defaults(func=cmd_gui)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
