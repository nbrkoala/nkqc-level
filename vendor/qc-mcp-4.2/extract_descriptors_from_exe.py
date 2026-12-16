#!/usr/bin/env python3
"""Extrai os esquemas protobuf (Preset.proto + ProductionAutomation.proto) do
Quad Cortex Control.exe (Windows) e grava qc_descriptors-<geracao>.pb, o mesmo
formato que o qc-mcp usa em src/qc_mcp/descriptors/.

Uso (PowerShell):
  py extract_descriptors_from_exe.py "C:\\Program Files\\Neural DSP\\Quad Cortex Control\\Quad Cortex Control.exe" 4.2
Requer: pip install protobuf
"""
import re, sys
from google.protobuf import descriptor_pb2 as dp

KEEP = ("Preset.proto", "ProductionAutomation.proto")
VALID = {1: 2, 2: 2, 3: 2, 4: 2, 5: 2, 6: 2, 7: 2, 8: 2, 9: 2, 10: 0, 11: 0, 12: 2}  # campos de FileDescriptorProto


def varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1
        r |= (c & 0x7F) << s
        if not c & 0x80:
            return r, i
        s += 7
        if s > 63:
            raise ValueError


def walk(d, i):
    while i < len(d):
        try:
            tag, j = varint(d, i)
        except Exception:
            break
        f, w = tag >> 3, tag & 7
        if f not in VALID or VALID[f] != w:
            break
        if w == 2:
            n, j = varint(d, j)
            if j + n > len(d):
                break
            j += n
        else:
            _, j = varint(d, j)
        i = j
    return i


def main(exe, gen):
    d = open(exe, "rb").read()
    out = {}
    for m in re.finditer(rb"\x0a([\x05-\x40])([A-Za-z0-9_/]+\.proto)[\x12\x1a\x22]", d):
        name = m.group(2).decode()
        if name not in KEEP or len(m.group(2)) != m.group(1)[0]:
            continue
        fd = dp.FileDescriptorProto()
        try:
            fd.ParseFromString(d[m.start():walk(d, m.start())])
        except Exception:
            continue
        if fd.message_type:
            out[name] = fd
    missing = [n for n in KEEP if n not in out]
    if missing:
        sys.exit(f"erro: nao encontrei {missing} no executavel")
    fds = dp.FileDescriptorSet()
    for n in KEEP:
        fds.file.add().CopyFrom(out[n])
    path = f"qc_descriptors-{gen}.pb"
    open(path, "wb").write(fds.SerializeToString())
    print(f"gravado {path} ({sum(len(f.message_type) for f in fds.file)} mensagens)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
