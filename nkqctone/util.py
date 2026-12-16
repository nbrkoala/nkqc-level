"""Utilidades de texto, pastas do app e gravação de arquivos."""

from __future__ import annotations

import os
import re
import sys
import time
import unicodedata
from pathlib import Path


def resource_dir() -> Path:
    """Pasta de dados que vem junto com o app (catálogo, traduções)."""
    return Path(__file__).resolve().parent.parent / "data"


def app_data_dir() -> Path:
    """Pasta gravável para configurações do usuário.

    Rodando do código-fonte é a pasta `data/` do projeto; instalado (exe) é
    `%LOCALAPPDATA%\\NKQC Level`, porque a pasta do programa pode ser somente
    leitura.
    """
    base = os.environ.get("NKQCTONE_DATA")
    if base:
        caminho = Path(base)
        caminho.mkdir(parents=True, exist_ok=True)
        return caminho
    if getattr(sys, "frozen", False):
        caminho = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "NKQC Level"
        caminho.mkdir(parents=True, exist_ok=True)
        return caminho
    return resource_dir()


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "timbre"


def write_html(html_text: str, out_dir: str | Path, name: str) -> Path:
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{slug(name)}-{time.strftime('%Y%m%d-%H%M%S')}.html"
    path.write_text(html_text, encoding="utf-8")
    return path
