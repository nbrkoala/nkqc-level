"""Utilidades de texto e gravação de arquivos usadas pelo CLI e pela GUI."""

from __future__ import annotations

import re
import time
import unicodedata
from pathlib import Path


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
