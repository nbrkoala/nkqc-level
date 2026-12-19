from qc_mcp.transport import QuadCortex

qc = QuadCortex(share=True).open()
try:
    print(
        "firmware:", qc.firmware,
        "| geração do esquema:", qc.protocol_version,
        "| verificado:", qc.protocol_version_verified,
    )
    bp = qc.get_current_preset()
    print("preset:", bp.name if bp else None, "| linhas:", len(bp.chains) if bp else 0)
    if bp:
        for row, chain in enumerate(bp.chains):
            print(f"  linha {row}: in={chain.in_portid} out={chain.out_portid}")
    io = qc.read_state("IOSettings", strict=True)
    print("IOSettings:", type(io).__name__ if io is not None else None)
    if io is not None:
        settings = io.settings
        campos = [campo.name for campo in settings.DESCRIPTOR.fields]
        print("  tem midi_port?", "midi_port" in campos)
        print("  campos:", campos[:12])
        print("  entradas:", [(p.input_port_id, round(p.level, 3)) for p in settings.in_port])
    mv = qc.read_state("MasterVolume")
    print("volume master:", getattr(mv, "volume", None) if mv is not None else None)
    cena = qc.read_state("Scene", strict=True)
    print("cena atual:", getattr(cena, "selected_scene", None) if cena is not None else None)
finally:
    qc.close()
print("conexão fechada")
