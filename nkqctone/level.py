"""Nivelamento assistido: mede WAVs de cada cena e recomenda deltas em dB."""

from __future__ import annotations

from . import audio


def measure(path: str) -> dict:
    samples, sample_rate = audio.read_wav(path)
    if not samples:
        raise ValueError(f"{path}: WAV vazio")
    sample_peak_db = audio.dbfs(audio.peak(samples))
    true_peak_db = audio.dbfs(audio.true_peak(samples))
    return {
        "file": str(path),
        "seconds": round(len(samples) / sample_rate, 2),
        "rms_db": audio.dbfs(audio.rms(samples)),
        # Teto de segurança pelo true peak (entre amostras), que é >= pico amostrado.
        "peak_db": max(sample_peak_db, true_peak_db),
        "sample_peak_db": sample_peak_db,
        "true_peak_db": true_peak_db,
        "crest_db": audio.crest_db(samples),
    }


def table(rows: list[dict]) -> str:
    """Formata o plano como tabela de texto para o terminal."""
    lines = [f"{'Cena':<18}{'RMS':>8}{'Pico':>8}{'Delta':>9}{'Pico final':>12}  Status"]
    for row in rows:
        lines.append(
            f"{row['scene']:<18}{row['rms_db']:>8.1f}{row['peak_db']:>8.1f}"
            f"{row['delta_db']:>+9.1f}{row['final_peak_db']:>12.1f}  {row['status']}"
        )
    return "\n".join(lines)


PEAK_LIMIT_DB = -20.0


def scene_gains(
    rows: list[dict],
    peak_limit: float = PEAK_LIMIT_DB,
    max_gain: float = 12.0,
    anchor: str = "mid",
    target_db: float | None = None,
) -> dict:
    """Ganho por cena para igualar as cenas, sem passar do teto de pico.

    rows: [{'scene_letter' ou 'scene': 'A', 'rms_db': ..., 'peak_db': ...}, ...]
    Devolve {'anchor', 'reference_db', 'levels', 'gains', 'limited',
    'limited_details', 'max_gain', 'peak_limit'}.

    `anchor`: "mid" (padrão) referencia o meio entre a cena mais alta e a mais
    baixa, então as mais altas descem e as mais baixas sobem; "loudest" sobe
    todas até a mais alta; "quietest" desce todas até a mais baixa.

    `target_db`: quando definido, todas as cenas miram esse RMS fixo (útil para
    igualar presets diferentes); sobrepõe `anchor`.

    Os ganhos ficam entre -`max_gain` e +`max_gain` (limite do bloco Gain) e
    nunca sobem o pico (ou o true peak, quando a linha traz `true_peak_db`)
    acima de `peak_limit`. Cenas limitadas aparecem em `limited` e em
    `limited_details` com o valor desejado, o aplicado e quanto ainda falta
    para atingir o alvo.
    """
    levels: dict[str, tuple[float, float]] = {}
    for row in rows:
        letter = str(row.get("scene_letter") or row.get("scene") or "").strip()[-1:].upper()
        if letter not in "ABCDEFGH" or letter in levels:
            continue
        rms = float(row.get("rms_db") or -120.0)
        peak = max(
            float(row.get("peak_db") or -120.0),
            float(row.get("true_peak_db") or -120.0),
        )
        if rms > -60.0:
            levels[letter] = (rms, peak)
    if not levels:
        return {
            "anchor": None,
            "reference_db": None,
            "levels": {},
            "gains": {},
            "limited": [],
            "limited_details": {},
            "max_gain": max_gain,
            "peak_limit": peak_limit,
        }
    loudest = max(levels, key=lambda item: levels[item][0])
    valores = [rms for rms, _peak in levels.values()]
    if target_db is not None:
        referencia = float(target_db)
    elif anchor == "loudest":
        referencia = max(valores)
    elif anchor == "quietest":
        referencia = min(valores)
    else:
        referencia = (max(valores) + min(valores)) / 2.0
    gains: dict[str, float] = {}
    limited: list[str] = []
    limited_details: dict[str, dict] = {}
    for letter, (rms, peak) in levels.items():
        wanted = referencia - rms
        gain = max(-max_gain, min(max_gain, wanted))
        reason = None
        if abs(wanted) > max_gain + 1e-9:
            reason = "max_gain"
        ceiling = peak_limit - peak
        if gain > ceiling:
            gain = ceiling
            reason = "peak"
        gains[letter] = round(gain, 2)
        if reason is not None:
            limited.append(letter)
            remaining = wanted - gain
            if abs(remaining) < 0.005:
                remaining = 0.0
            limited_details[letter] = {
                "scene": letter,
                "reason": reason,
                "wanted_db": round(wanted, 2),
                "applied_db": round(gain, 2),
                "remaining_db": round(remaining, 2),
            }
    return {
        "anchor": loudest,
        "reference_db": round(referencia, 2),
        "levels": levels,
        "gains": gains,
        "limited": limited,
        "limited_details": limited_details,
        "max_gain": max_gain,
        "peak_limit": peak_limit,
    }


def plan(
    measures: dict[str, dict],
    target_db: float | None = None,
    match: bool = False,
    ceiling: float = -1.0,
) -> list[dict]:
    """Calcula o delta de nível por cena.

    - target_db: leva todas as cenas para o mesmo RMS alvo.
    - match: ancora no RMS da cena mais alta (consistência interna do preset).
    - ceiling: teto de pico; o delta é limitado para não estourar.
    """
    anchor = max(m["rms_db"] for m in measures.values()) if match and measures else None
    rows = []
    for scene, m in measures.items():
        desired = target_db if target_db is not None else (anchor if anchor is not None else -18.0)
        peak = max(float(m["peak_db"]), float(m.get("true_peak_db", m["peak_db"])))
        if m["rms_db"] <= -60.0:
            rows.append(
                {
                    "scene": scene,
                    "rms_db": round(m["rms_db"], 1),
                    "peak_db": round(peak, 1),
                    "crest_db": round(m.get("crest_db", 0.0), 1),
                    "target_db": round(desired, 1),
                    "delta_db": 0.0,
                    "final_peak_db": round(peak, 1),
                    "status": "sem sinal (grave novamente)",
                    "file": m["file"],
                }
            )
            continue
        delta = desired - m["rms_db"]
        status = "ok"
        max_delta = ceiling - peak
        if delta > max_delta:
            delta = max_delta
            status = "limitado pelo teto de pico"
        row = {
            "scene": scene,
            "rms_db": round(m["rms_db"], 1),
            "peak_db": round(peak, 1),
            "crest_db": round(m.get("crest_db", 0.0), 1),
            "target_db": round(desired, 1),
            "delta_db": round(delta, 1),
            "final_peak_db": round(peak + delta, 1),
            "status": status,
            "file": m["file"],
        }
        if "true_peak_db" in m:
            row["true_peak_db"] = round(float(m["true_peak_db"]), 1)
        rows.append(row)
    return rows
