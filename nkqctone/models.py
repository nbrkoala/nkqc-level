"""Modelos de dados do NKQCtone."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable


@dataclass
class Param:
    name: str
    value: float
    unit: str = ""
    confidence: str = "estimate"  # exact | estimate | taste
    note: str = ""


@dataclass
class Block:
    slot: int
    role: str
    model: str
    category: str
    params: list[Param] = field(default_factory=list)
    bypass: bool = False
    note: str = ""


@dataclass
class Scene:
    name: str
    changes: list[str] = field(default_factory=list)
    level_offset: float = 0.0


@dataclass
class ToneSpec:
    name: str
    style: str
    source: str
    summary: str
    blocks: list[Block]
    scenes: list[Scene]
    target_lufs: float = -16.0
    input_level: str = "Input: comece em 0 dB e suba até o pico ficar perto de -12 dBFS."
    output_note: str = "Output: ajuste por cena para manter a constância de volume."
    warnings: list[str] = field(default_factory=list)
    reference: dict = field(default_factory=dict)
    instrument: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CatalogModel:
    name: str
    category: str
    params: list[str] = field(default_factory=list)
    notes: str = ""
    verified: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CatalogModel":
        return cls(
            name=data["name"],
            category=data["category"],
            params=list(data.get("params", [])),
            notes=data.get("notes", ""),
            verified=bool(data.get("verified", False)),
        )


# Marcas de plugin que nunca devem entrar num preset montado (só existem com
# licença no aparelho). Cuidado com falso positivo: "Omega" é amp de fábrica.
PLUGIN_WORDS = (
    "nolly",
    "john mayer",
    "mayer",
    "plini",
    "gojira",
    "rabea",
    "misha",
    "henson",
    "petrucci",
    "cory wong",
    "slo-100",
    "fortin",
    "nameless",
    "archetype",
    "plugin",
    "granophyre",
    "abasi",
    "tosin",
)


def is_plugin_name(name: str) -> bool:
    """Parece nome de dispositivo de plugin (não de fábrica)?"""
    text = (name or "").lower()
    return any(word in text for word in PLUGIN_WORDS)


HINT_ALIASES = {
    "high gain": ("lead", "high gain"),    "ts": ("808", "green", "screamer"),
    "transparent": ("od", "drive", "boost"),
    "digital": ("digital",),
    "plate": ("plate",),
    "hall": ("hall",),
    "1x12": ("112",),
    "2x12": ("212",),
    "4x12": ("412",),
    "envelope": ("env",),
    "bass": ("bass",),
    "chorus": ("chorus",),
    "phaser": ("phaser",),
}


class Catalog:
    """Catálogo editável dos modelos disponíveis no Quad Cortex."""

    def __init__(self, models: Iterable[CatalogModel] = ()):
        self.models: list[CatalogModel] = list(models)

    @classmethod
    def load(cls, path: str | Path) -> "Catalog":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(CatalogModel.from_dict(m) for m in data.get("models", []))

    def save(self, path: str | Path) -> None:
        payload = {"version": 1, "models": [m.to_dict() for m in self.models]}
        Path(path).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    def by_category(self, category: str) -> list[CatalogModel]:
        return [m for m in self.models if m.category == category]

    def by_name(self, name: str) -> CatalogModel | None:
        needle = str(name or "").strip().lower()
        return next((m for m in self.models if m.name.lower() == needle), None)

    def pick(self, category: str, hint: str | None = None) -> CatalogModel | None:
        candidates = self.by_category(category)
        if not candidates:
            return None
        if hint:
            tokens = [token for token in hint.lower().split() if token]
            expanded = list(tokens)
            for token in tokens:
                expanded.extend(HINT_ALIASES.get(token, ()))
            expanded.extend(HINT_ALIASES.get(hint.lower().strip(), ()))
            scored = sorted(
                candidates,
                key=lambda m: -sum(
                    1 for token in expanded if token in f"{m.name} {m.notes}".lower()
                ),
            )
            if scored:
                return scored[0]
        return candidates[0]

    def add(self, model: CatalogModel) -> bool:
        if any(m.name.lower() == model.name.lower() for m in self.models):
            return False
        self.models.append(model)
        return True

    def remove(self, name: str) -> bool:
        before = len(self.models)
        self.models = [m for m in self.models if m.name.lower() != name.lower()]
        return len(self.models) != before

    def categories(self) -> list[str]:
        return sorted({m.category for m in self.models})
