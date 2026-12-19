"""Aviso de versão nova do app (consulta as releases do GitHub).

Funciona sem dependências: usa urllib e a API pública do GitHub. Se não houver
internet, o app segue normalmente (nada aparece).
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from . import __version__

REPO = "nbrkoala/nkqc-level"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
WEB = f"https://github.com/{REPO}/releases/latest"
USER_AGENT = f"NKQC-Level/{__version__}"


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.5.0' -> (1, 5, 0)."""
    numeros: list[int] = []
    for parte in str(text or "").strip().lstrip("vV").split("."):
        digitos = "".join(caractere for caractere in parte if caractere.isdigit())
        numeros.append(int(digitos) if digitos else 0)
    return tuple(numeros) or (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def latest_release(timeout: float = 8.0) -> dict:
    """Última release do GitHub: {'version', 'name', 'notes', 'url', 'assets'}."""
    requisicao = urllib.request.Request(
        API,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
        dados = json.loads(resposta.read().decode("utf-8", "ignore"))
    return {
        "version": str(dados.get("tag_name") or ""),
        "name": str(dados.get("name") or ""),
        "notes": str(dados.get("body") or ""),
        "url": str(dados.get("html_url") or WEB),
        "assets": [
            {
                "name": str(anexo.get("name") or ""),
                "url": str(anexo.get("browser_download_url") or ""),
                "size": int(anexo.get("size") or 0),
            }
            for anexo in dados.get("assets") or []
        ],
    }


def installer_asset(release: dict) -> dict | None:
    """Anexo do instalador do Windows (NKQC-Level-Setup-*.exe), se existir."""
    for anexo in release.get("assets") or []:
        nome = str(anexo.get("name") or "").lower()
        if nome.startswith("nkqc-level-setup") and nome.endswith(".exe"):
            return anexo
    return None


def download(
    url: str,
    destino: str | Path,
    progresso=None,
    timeout: float = 60.0,
) -> Path:
    """Baixa um arquivo em pedaços; `progresso` recebe a porcentagem (0–100)."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    requisicao = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
        total = int(resposta.headers.get("Content-Length") or 0)
        lido = 0
        with open(destino, "wb") as arquivo:
            while True:
                bloco = resposta.read(262144)
                if not bloco:
                    break
                arquivo.write(bloco)
                lido += len(bloco)
                if progresso is not None and total:
                    progresso(min(100.0, 100.0 * lido / total))
    return destino


def check(timeout: float = 8.0) -> dict | None:
    """Devolve a release se for mais nova que a versão instalada, senão None."""
    release = latest_release(timeout=timeout)
    return release if is_newer(release["version"]) else None
