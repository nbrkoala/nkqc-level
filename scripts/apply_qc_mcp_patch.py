"""Aplica o suporte ao CorOS 4.2 no qc-mcp instalado (descriptor + patch).

Uso:  python scripts/apply_qc_mcp_patch.py

Os arquivos de origem ficam em vendor/qc-mcp-4.2/ (patch e descriptor do CorOS 4.2).
Rode de novo depois de reinstalar o qc-mcp: o script é idempotente.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

try:
    import qc_mcp
except ImportError:
    sys.exit("qc-mcp não está instalado neste Python (pip install git+https://github.com/lexasoft123/qc-mcp).")

pacote = Path(qc_mcp.__file__).resolve().parent
origem = Path(__file__).resolve().parent.parent / "vendor" / "qc-mcp-4.2"
if not origem.is_dir():
    sys.exit(f"pasta de origem não encontrada: {origem}")

# 1. descriptor do 4.2
descriptor = origem / "qc_descriptors-4.2.pb"
destino_descriptor = pacote / "descriptors" / descriptor.name
destino_descriptor.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(descriptor, destino_descriptor)
print(f"descriptor: {destino_descriptor}")

# 2. protocol.py: incluir a geração 4.2
protocolo = pacote / "protocol.py"
texto = protocolo.read_text(encoding="utf-8")
marca = 'PROTOCOL_VERSIONS = ("4.0", "4.1", "4.2")'
if marca in texto:
    print("protocol.py: já tinha a geração 4.2")
else:
    antigo = 'PROTOCOL_VERSIONS = ("4.0", "4.1")'
    if antigo not in texto:
        sys.exit("protocol.py: não achei PROTOCOL_VERSIONS para ajustar")
    protocolo.write_text(texto.replace(antigo, marca, 1), encoding="utf-8")
    print("protocol.py: geração 4.2 adicionada")

# 3. server.py: o campo midi_port deixou de existir no 4.2
servidor = pacote / "server.py"
texto = servidor.read_text(encoding="utf-8")
if "has_midi_port" in texto:
    print("server.py: já estava corrigido")
else:
    trocas = [
        (
            '    combo = ("level", "ground_lift", "input_type", "input_zmode")',
            "    # CorOS 4.2 removed PortSettings.midi_port.\n"
            '    has_midi_port = "midi_port" in settings.DESCRIPTOR.fields_by_name\n'
            '    combo = ("level", "ground_lift", "input_type", "input_zmode")',
        ),
        (
            'or not has_values(settings.midi_port, ("midi_thru",))',
            'or (has_midi_port and not has_values(settings.midi_port, ("midi_thru",)))',
        ),
        (
            '"midi": MessageToDict(settings.midi_port),',
            '"midi": MessageToDict(settings.midi_port) if has_midi_port else None,',
        ),
    ]
    for antigo, novo in trocas:
        if antigo not in texto:
            sys.exit(f"server.py: não achei o trecho {antigo[:50]!r}")
        texto = texto.replace(antigo, novo, 1)
    servidor.write_text(texto, encoding="utf-8")
    print("server.py: midi_port tratado")

print("pronto: o qc-mcp instalado fala CorOS 4.2")
