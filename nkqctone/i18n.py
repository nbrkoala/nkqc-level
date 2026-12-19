"""Traduções do app: inglês é o padrão e qualquer idioma entra pelo JSON.

As frases em inglês são as chaves. Se faltar tradução, a inglesa aparece.
Os idiomas disponíveis ficam em `data/translations.json` - para adicionar um
novo idioma basta acrescentar um bloco com o código dele.
"""

from __future__ import annotations

import json
import locale
import os
from pathlib import Path

from .util import app_data_dir, resource_dir

DATA = resource_dir()
TRANSLATIONS_PATH = DATA / "translations.json"
SETTINGS_PATH = app_data_dir() / "settings.json"
DEFAULT_LANGUAGE = "en"

LANGUAGE_NAMES = {
    "en": "English",
    "pt-BR": "Português (Brasil)",
    "es": "Español",
    "fr": "Français",
    "de": "Deutsch",
    "it": "Italiano",
    "zh-CN": "中文 (简体)",
    "ja": "日本語",
}

_override: str | None = None


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def catalogs() -> dict[str, dict[str, str]]:
    """Traduções por idioma ({'pt-BR': {'Connect': 'Conectar', ...}})."""
    data = _read_json(TRANSLATIONS_PATH, {})
    return data if isinstance(data, dict) else {}


def available() -> list[str]:
    """Idiomas disponíveis: inglês (fonte) + os do arquivo."""
    return [DEFAULT_LANGUAGE] + sorted(
        code for code in catalogs() if code != DEFAULT_LANGUAGE
    )


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)


def settings() -> dict:
    data = _read_json(SETTINGS_PATH, {})
    return data if isinstance(data, dict) else {}


def save_settings(data: dict) -> Path:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return SETTINGS_PATH


def system_language() -> str:
    """Idioma do sistema (Windows/Linux/macOS) no melhor palpite."""
    try:
        code = (
            locale.getlocale()[0]
            or os.environ.get("LANG")
            or os.environ.get("LANGUAGE")
            or ""
        )
    except (ValueError, locale.Error):
        code = ""
    code = str(code or "").replace("_", "-").split(".")[0]
    if not code:
        return DEFAULT_LANGUAGE
    baixo = code.lower()
    for candidato in available():
        if baixo == candidato.lower() or baixo.startswith(candidato.split("-")[0].lower()):
            return candidato
    return DEFAULT_LANGUAGE


def saved_language() -> str | None:
    code = (settings().get("language") or "").strip()
    return code if code in available() else None


def current_language() -> str:
    global _override
    if _override:
        return _override
    salvo = saved_language()
    if salvo:
        return salvo
    # primeira abertura: segue o idioma do sistema (e o usuário pode trocar)
    return system_language()


def set_language(code: str) -> None:
    global _override
    if code not in available():
        return
    _override = code
    data = settings()
    data["language"] = code
    save_settings(data)


def tr(text: str, **kwargs) -> str:
    """Traduz uma frase em inglês para o idioma atual."""
    tabela = catalogs().get(current_language(), {})
    traduzida = tabela.get(text, text)
    if kwargs:
        try:
            return traduzida.format(**kwargs)
        except (KeyError, IndexError):
            return traduzida
    return traduzida


def first_run() -> bool:
    """Primeira abertura: ninguém escolheu idioma ainda."""
    return saved_language() is None
