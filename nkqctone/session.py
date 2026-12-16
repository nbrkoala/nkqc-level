"""Sessão guiada de nivelamento: troca a cena no QC, grava, mede e recomenda.

A lógica é pura: recebe as funções de troca de cena, captura e medição por
parâmetro, para poder ser testada sem hardware e reaproveitada por qualquer
front-end (CLI hoje, GUI depois).
"""

from __future__ import annotations

import time
from typing import Callable

from .level import plan


def run_session(
    scenes: list[str] | tuple[str, ...],
    *,
    select: Callable[[str], None],
    capture: Callable[[str], str],
    measure: Callable[[str], dict],
    before: Callable[[str], None] | None = None,
    target_db: float | None = -18.0,
    match: bool = False,
    ceiling: float = -1.0,
    settle: float = 1.5,
    sleep: Callable[[float], None] | None = time.sleep,
    log: Callable[[str], None] | None = print,
) -> tuple[dict[str, dict], list[dict]]:
    """Uma passada de medição por cena.

    - select(cena): troca a cena no Quad Cortex (CC 43) antes de gravar.
    - capture(cena): grava o áudio e devolve o caminho do WAV.
    - measure(caminho): devolve as métricas de áudio.
    - before(cena): gancho opcional, chamado com a cena já ativa (ex.: pedir
      confirmação ao usuário antes de tocar).
    - settle: espera após a troca de cena, para o QC aplicar o novo estado.

    Devolve (medições por cena, linhas do plano de nivelamento).
    """
    if not scenes:
        raise ValueError("nenhuma cena informada")

    measures: dict[str, dict] = {}
    for name in scenes:
        if log is not None:
            log(f"Cena {name}: selecionando no Quad Cortex...")
        select(name)
        if settle and sleep is not None:
            sleep(settle)
        if before is not None:
            before(name)
        if log is not None:
            log(f"Cena {name}: gravando...")
        path = capture(name)
        if log is not None:
            log(f"Cena {name}: medindo {path}")
        measures[name] = measure(path)

    rows = plan(measures, target_db=target_db, match=match, ceiling=ceiling)
    return measures, rows
