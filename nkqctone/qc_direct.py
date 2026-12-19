"""Controle direto do Quad Cortex por USB-HID (opcional).

Usa o pacote `qc-mcp` (MIT, github.com/lexasoft123/qc-mcp) quando ele está
instalado: lê o preset ao vivo, edita parâmetros, troca cena, ajusta o volume
master e aplica o plano de nivelamento nas cenas.

Sem o pacote, `available()` é falso e o app continua só com MIDI + medição.
O QC é aberto em modo compartilhado (não toma o aparelho do Cortex Control).
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import math
import re
import sys
import time
from pathlib import Path

MIN_QC_MCP_VERSION = "0.5.0"
_QC_MCP_VERSION: str | None = None
_QC_MCP_CHECKED = False
_FACTORY_NAMES: set[str] | None = None


def _factory_names() -> set[str]:
    """Nomes dos dispositivos de fábrica do QC (data/catalog.json)."""
    global _FACTORY_NAMES
    if _FACTORY_NAMES is None:
        from .models import Catalog

        caminho = Path(__file__).resolve().parent.parent / "data" / "catalog.json"
        _FACTORY_NAMES = {model.name for model in Catalog.load(caminho).models}
    return _FACTORY_NAMES


class DirectError(RuntimeError):
    """Falha no controle direto do QC (sem qc-mcp, sem USB, escrita recusada)."""


def _parse_version(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in str(text).split("."):
        match = re.match(r"\d+", piece)
        if not match:
            break
        parts.append(int(match.group(0)))
    return tuple(parts) or (0,)


def _metadata_version() -> str | None:
    """Maior versão de qc-mcp encontrada nos metadados instalados.

    Pode haver mais de um `qc_mcp-*.dist-info` no sys.path (por exemplo, sobra
    de uma instalação anterior); nesse caso vale a versão mais nova.
    """
    found: list[str] = []
    try:
        distributions = list(importlib.metadata.distributions())
    except Exception:  # noqa: BLE001 - metadados corrompidos não derrubam o app
        distributions = []
    for dist in distributions:
        try:
            name = str(dist.metadata.get("Name") or "")
            if re.sub(r"[-_.]+", "-", name).lower() == "qc-mcp":
                ver = str(dist.version or "")
                if ver:
                    found.append(ver)
        except Exception:  # noqa: BLE001
            continue
    if not found:
        try:
            return importlib.metadata.version("qc-mcp")
        except importlib.metadata.PackageNotFoundError:
            return None
    return max(found, key=_parse_version)


def version() -> str | None:
    """Versão do qc-mcp em uso (None se o pacote não estiver disponível)."""
    global _QC_MCP_VERSION, _QC_MCP_CHECKED
    if not _QC_MCP_CHECKED:
        _QC_MCP_CHECKED = True
        try:
            if importlib.util.find_spec("qc_mcp") is not None:
                if getattr(sys, "frozen", False):
                    # No executável o qc-mcp vai embutido no build (que só aceita
                    # >= MIN_QC_MCP_VERSION). Metadados de instalações antigas
                    # que sobraram na pasta não devem mudar essa decisão.
                    _QC_MCP_VERSION = MIN_QC_MCP_VERSION
                else:
                    _QC_MCP_VERSION = _metadata_version()
        except (ImportError, ValueError):
            _QC_MCP_VERSION = None
    return _QC_MCP_VERSION


def available() -> bool:
    current = version()
    if current is None:
        return False
    return _parse_version(current) >= _parse_version(MIN_QC_MCP_VERSION)


def install_hint() -> str:
    return (
        f"Para controle direto instale o qc-mcp {MIN_QC_MCP_VERSION} ou mais novo: "
        "pip install --upgrade \"git+https://github.com/lexasoft123/qc-mcp\""
    )


class DirectQC:
    """Sessão USB-HID com o Quad Cortex (compartilhada com o Cortex Control)."""

    def __init__(self) -> None:
        self._qc = None

    @property
    def connected(self) -> bool:
        return self._qc is not None

    def _require(self):
        if self._qc is None:
            raise DirectError("não conectado ao Quad Cortex")
        return self._qc

    def open(self) -> "DirectQC":
        if not available():
            raise DirectError(install_hint())
        from qc_mcp.transport import QuadCortex

        qc = QuadCortex(share=True)
        qc.open()
        self._qc = qc
        return self

    def close(self) -> None:
        if self._qc is not None:
            try:
                self._qc.close()
            finally:
                self._qc = None

    # ------------------------------------------------------------- leitura
    def info(self) -> dict:
        qc = self._require()
        return {
            "firmware": qc.firmware or "?",
            "device": qc.device_type or "QC",
            "name": qc.custom_name or "",
            "device_id": getattr(qc, "device_id", None) or "",
            "qc_mcp": version() or "?",
        }

    def preset_name(self) -> str:
        preset = self._require().get_current_preset()
        return preset.name if preset is not None else ""

    def master_volume(self) -> float | None:
        message = self._require().read_state("MasterVolume")
        if message is None:
            return None
        return float(getattr(message, "volume", 0.0))

    def current_scene(self) -> int | None:
        qc = self._require()
        message = qc.read_state("Scene", strict=True)
        if message is None or not message.HasField("selected_scene"):
            return None
        return int(message.selected_scene)

    def layout(self) -> dict:
        """Linhas do grid (entrada/saída) e blocos do preset ao vivo."""
        from qc_mcp import catalog, preset

        qc = self._require()
        live = qc.get_current_preset()
        if live is None:
            raise DirectError("não consegui ler o preset atual do QC")
        described = preset.describe(live)
        scene = self.current_scene() or 0
        chains = [
            {
                "row": row,
                "in": int(chain.get("in_portid") or 0),
                "out": int(chain.get("out_portid") or 0),
                "split": next(
                    (
                        (int(pair[0]), int(pair[1]))
                        for pair in chain.get("split_points", [])
                        if tuple(pair) != (-1, -1)
                    ),
                    None,
                ),
            }
            for row, chain in enumerate(described.get("chains", []))
        ]
        blocks: list[dict] = []
        for row, chain in enumerate(described.get("chains", [])):
            for column, model in enumerate(chain.get("models", [])):
                block_hash = int(model.get("hash") or 0)
                if not block_hash:
                    continue
                try:
                    name = catalog.name_of(block_hash)
                except Exception:  # noqa: BLE001 - hash desconhecido
                    name = f"modelo {block_hash}"
                try:
                    meta = catalog.lookup(block_hash) or {}
                except Exception:  # noqa: BLE001
                    meta = {}
                params = []
                for index, param in enumerate(meta.get("params", [])):
                    values = []
                    if index < len(model.get("params", [])):
                        values = model["params"][index].get("values") or []
                    value = values[scene][0] if scene < len(values) else None
                    display = None
                    if value is not None:
                        try:
                            display = catalog.to_display(block_hash, index, value)
                        except Exception:  # noqa: BLE001
                            display = value
                    params.append(
                        {
                            "index": index,
                            "name": param.get("name") or f"param {index}",
                            "value": display,
                        }
                    )
                blocks.append(
                    {
                        "row": row,
                        "column": column,
                        "hash": block_hash,
                        "name": name,
                        "category": meta.get("category", ""),
                        "params": params,
                    }
                )
        return {"chains": chains, "blocks": blocks}

    def blocks(self) -> list[dict]:
        """Blocos do preset ao vivo: linha, coluna, hash, nome e parâmetros."""
        return self.layout()["blocks"]

    # ------------------------------------------------------------- escrita
    def set_master_volume(self, fraction: float) -> None:
        from qc_mcp import protocol as P

        qc = self._require()
        message = P.message_class("MasterVolume")(
            action=P.ACTION["UPDATE"],
            request_id=qc.next_request_id(),
            volume=max(0.0, min(1.0, float(fraction))),
            engaged=True,
        )
        qc.send("MasterVolume", message)

    def set_scene(self, index: int) -> None:
        self._require().confirm_scene(max(0, min(7, int(index))))

    def wait_scene(self, index: int, timeout: float = 3.0) -> bool:
        """Confirma via USB-HID que a cena `index` ficou ativa no QC.

        Usado depois do CC 43 (MIDI) para não gravar a cena errada se o aparelho
        ainda não trocou. Usa o `_await_scene` do qc-mcp quando disponível.
        """
        qc = self._require()
        index = max(0, min(7, int(index)))
        await_scene = getattr(qc, "_await_scene", None)
        if callable(await_scene):
            try:
                return bool(await_scene(index, timeout_s=timeout))
            except TypeError:
                return bool(await_scene(index, timeout))
        deadline = time.monotonic() + max(0.1, float(timeout))
        while time.monotonic() < deadline:
            try:
                if self.current_scene() == index:
                    return True
            except Exception:  # noqa: BLE001 - leitura pode falhar no meio da troca
                pass
            time.sleep(0.05)
        return False

    def set_block_param(self, row: int, column: int, block_hash: int, index: int, value) -> float:
        """Escreve um parâmetro (na cena atual) usando o valor de tela."""
        from qc_mcp import catalog

        qc = self._require()
        normalized = catalog.to_norm(block_hash, index, value)
        qc.set_param(row, column, index, normalized)
        return normalized

    def save(self) -> None:
        self._require().save_preset()

    # ------------------------------------------------------------ roteamento
    def measurement_rows(self) -> tuple[int, int]:
        """(linha de entrada, linha de saída) do preset atual."""
        from qc_mcp import autolevel

        return autolevel.measurement_rows(self._require())

    def input_port(self, row: int) -> int:
        """Porta de entrada atual de uma linha (ex.: 1 = IN 1, 12 = USB 5/6)."""
        live = self._require().get_current_preset()
        if live is None or row >= len(live.chains):
            raise DirectError("não consegui ler o roteamento do preset")
        return int(live.chains[row].in_portid)

    def set_input_port(self, row: int, portid: int) -> None:
        self._require().set_routing(row, in_portid=int(portid))

    def setlist_position(self) -> str:
        """Identifica o preset carregado (pasta/posição) para detectar troca."""
        data = self._require().get_setlist_position()
        if not data:
            return ""
        if data.get("downloads_key"):
            return f"downloads/{data['downloads_key']}"
        if data.get("plugin_key"):
            return f"plugin/{data['plugin_key']}"
        return f"{data.get('folder_key', '')}/{data.get('position', '')}"

    # ------------------------------------------------------------- montagem
    def gain_target(self) -> tuple[int, int, bool] | None:
        """Destino padrão do Gain: (linha, coluna, já_existe) na saída do preset.

        Usa a mesma rota de saída do `apply_levels` do qc-mcp: se já houver um
        Gain depois do último bloco da linha de saída, aponta para ele; senão
        aponta para a primeira posição livre depois do último bloco. Não cria
        nem altera nada no QC.
        """
        from qc_mcp import autolevel

        qc = self._require()
        try:
            _input_row, row = autolevel.measurement_rows(qc)
            existing, column = autolevel._gain_positions(qc, row)
        except Exception:  # noqa: BLE001 - preset fora do padrão: escolha manual
            return None
        if existing is not None:
            return (int(row), int(existing), True)
        if column is None or int(column) >= 8:
            return None
        return (int(row), int(column), False)

    def is_blank(self) -> bool:
        """O preset carregado está vazio (nenhum bloco no grid)?"""
        live = self._require().get_current_preset()
        if live is None:
            raise DirectError("não consegui ler o preset atual do QC")
        return all(not any(model.hash for model in chain.models) for chain in live.chains)

    @staticmethod
    def device_hash(name: str) -> int:
        """Hash do modelo no catálogo do QC (só dispositivos de fábrica).

        Plugins e capturas não entram: eles só existem com licença/conteúdo no
        aparelho e podem não estar disponíveis.
        """
        from qc_mcp import catalog

        from .models import is_plugin_name

        if is_plugin_name(name):
            raise DirectError(
                f"'{name}' é dispositivo de plugin e não entra no preset"
            )
        nomes_fabrica = _factory_names()
        if name not in nomes_fabrica:
            raise DirectError(
                f"'{name}' não é um dispositivo de fábrica do Quad Cortex "
                "(plugins e capturas não entram)"
            )
        found = catalog.find(name) or []
        if not found:
            raise DirectError(f"modelo '{name}' não existe no catálogo do QC")
        return max(int(item["id"]) for item in found)

    PARAM_ALIASES = {
        "drive": ("overdrive", "dist", "distortion"),
        "overdrive": ("drive",),
        "gain": ("drive",),
        "level": ("volume", "output"),
        "volume": ("level", "output"),
        "output": ("level", "volume"),
        "tone": ("treble",),
        "mid": ("middle", "1khz"),
        "middle": ("mid",),
        "bass": ("low",),
        "low": ("bass", "125hz"),
        "treble": ("high", "tone"),
        "high": ("treble", "4khz"),
        "mix": ("blend",),
        "feedback": ("repeats",),
        "decay": ("time", "size"),
    }

    @staticmethod
    def _pick_param(valores: dict, nome: str):
        """Valor do parâmetro pelo nome, sem diferenciar maiúsculas e com apelidos."""
        chave = str(nome or "").strip().lower()
        if chave in valores:
            return valores[chave]
        for alias in DirectQC.PARAM_ALIASES.get(chave, ()):
            if alias in valores:
                return valores[alias]
        return None

    @staticmethod
    def _display_value(param: dict, value):
        """Converte o valor 0–10 do timbre para a escala real do parâmetro.

        Em parâmetros em dB, 5 é o neutro (0 dB) e cada passo vale 1,5 dB,
        preso à faixa do parâmetro - evita mandar "Level 8" como +8 dB e saturar.
        """
        if not isinstance(value, (int, float)):
            return value

        def numero(texto, padrao):
            try:
                return float(
                    str(texto)
                    .replace("MIN_MIXER_DB", "-40")
                    .replace("MAX_MIXER_DB", "12")
                )
            except (TypeError, ValueError):
                return padrao

        unidades = str(param.get("units") or "").lower()
        if unidades != "db":
            return value
        minimo = numero(param.get("min"), -60.0)
        maximo = numero(param.get("max"), 12.0)
        return max(minimo, min(maximo, (float(value) - 5.0) * 1.5))

    def build_scenes(
        self,
        tones: list[dict],
        labels: list[str],
        progress=None,
    ) -> list[str]:
        """Monta o preset em branco com os timbres e cria as cenas A–H.

        tones: [{'blocks': [{'category', 'model', 'params': [(nome, valor)]}]}]
        labels: nome de cada cena (numerado pelo chamador).

        Cada modelo usado por qualquer cena vira um bloco; nas cenas em que ele
        não é usado, o bloco fica em bypass - assim uma cena limpa pode ter o
        amplificador limpo próprio, mesmo com outra cena em high gain.
        """
        from qc_mcp import catalog as qc_catalog

        qc = self._require()
        if not tones:
            raise DirectError("nenhum timbre para montar")
        if not self.is_blank():
            raise DirectError(
                "o preset atual não está em branco: escolha um preset vazio no QC primeiro"
            )
        tones = tones[:8]
        labels = (list(labels) + [str(i + 1) for i in range(len(tones))])[: len(tones)]
        linhas: list[str] = []

        # Um bloco por modelo distinto usado por qualquer cena.
        distintos: list[dict] = []
        for tone in tones:
            for block in tone.get("blocks", []):
                if block["model"] not in _factory_names():
                    if not any(item["model"] == block["model"] for item in distintos):
                        linhas.append(
                            f"Ignorado (não é dispositivo de fábrica): {block['model']}"
                        )
                    continue
                if any(
                    item["category"] == block["category"]
                    and item["model"] == block["model"]
                    for item in distintos
                ):
                    continue
                distintos.append(
                    {
                        "category": block["category"],
                        "model": block["model"],
                        "hash": self.device_hash(block["model"]),
                    }
                )
        if not distintos:
            raise DirectError(
                "nenhum bloco de fábrica do QC nos timbres - nada para montar"
            )
        if len(distintos) > 32:
            raise DirectError(
                f"{len(distintos)} blocos não cabem no grid (máximo 4 linhas × 8)"
            )

        qc.clear_grid()
        posicoes: list[dict] = []
        # A linha 2 (índice 1) é pulada: no QC não dá para mandar o som do fim
        # da linha 1 para ela, só para a linha 3 (porta 16, confirmada na tela).
        # Da linha 3 para a 4 o mapa de portas não é conhecido: fica em 2 linhas.
        ordem_linhas = (0, 2)
        indice_linha = 0
        row, column = ordem_linhas[0], 0
        for modelo in distintos:
            if column >= 8:
                indice_linha += 1
                if indice_linha >= len(ordem_linhas):
                    raise DirectError("não cabe mais bloco no grid (4 linhas × 8)")
                row, column = ordem_linhas[indice_linha], 0
            qc.add_block(modelo["hash"], row=row, column=column)
            posicoes.append({**modelo, "row": row, "column": column})
            linhas.append(f"Bloco {modelo['model']} em ({row},{column})")
            column += 1
            if progress:
                progress(f"Adicionando {modelo['model']}...")

        linhas_usadas = list(ordem_linhas[: indice_linha + 1])
        if len(linhas_usadas) > 1:
            # Linha 1 → linha 3 pela porta 16 ("Row 3" na tela do QC); a última
            # linha vai para a saída principal (19).
            destino = {2: 16}
            for posicao_linha, linha_index in enumerate(linhas_usadas):
                if posicao_linha > 0:
                    qc.set_routing(linha_index, in_portid=0)
                if posicao_linha < len(linhas_usadas) - 1:
                    qc.set_routing(
                        linha_index,
                        out_portid=destino.get(linhas_usadas[posicao_linha + 1], 16),
                    )
                else:
                    qc.set_routing(linha_index, out_portid=19)
            linhas.append(
                "Roteamento: linha 1 → "
                + " → ".join(f"linha {index + 1}" for index in linhas_usadas[1:])
                + " → saída principal"
            )

        # Nomes das cenas primeiro: mesmo que uma escrita falhe, as cenas existem.
        for index, label in enumerate(labels):
            try:
                qc.set_scene_label(index, label[:16])
                linhas.append(f"Cena {chr(65 + index)}: {label[:16]}")
            except Exception as exc:  # noqa: BLE001 - segue com as outras
                linhas.append(f"Cena {chr(65 + index)}: falhou ao nomear ({exc})")

        aplicados = 0
        falhas = 0
        for posicao in posicoes:
            meta = qc_catalog.lookup(posicao["hash"]) or {}
            params = meta.get("params", [])
            valores: dict[int, list[float | None]] = {
                index: [] for index in range(len(params))
            }
            bypass: list[bool] = []
            for tone in tones:
                blocos = tone.get("blocks", [])
                bloco_cena = next(
                    (
                        block
                        for block in blocos
                        if block["category"] == posicao["category"]
                        and block["model"] == posicao["model"]
                    ),
                    None,
                )
                bypass.append(bloco_cena is None)
                mapa = {
                    str(chave).strip().lower(): valor
                    for chave, valor in (bloco_cena.get("params", []) if bloco_cena else [])
                }
                for index, param in enumerate(params):
                    if str(param.get("name") or "").strip().lower() in (
                        "mute",
                        "bypass",
                        "solo",
                    ):
                        # Mute/bypass nunca por valor de parâmetro: corta o
                        # áudio inteiro. O bypass é feito por cena depois.
                        continue
                    if posicao["category"] == "cab":
                        # Cortes de PA em toda caixa: sem graves embolados nem
                        # agulha nos agudos.
                        fixo = {"hpf": 90.0, "lpf": 8000.0}.get(
                            str(param.get("name") or "").strip().lower()
                        )
                        if fixo is not None:
                            try:
                                valores[index].append(
                                    float(
                                        qc_catalog.to_norm(
                                            posicao["hash"], index, fixo
                                        )
                                    )
                                )
                            except Exception:  # noqa: BLE001
                                valores[index].append(None)
                            continue
                    achado = self._pick_param(mapa, param.get("name")) if mapa else None
                    if achado is None:
                        valores[index].append(None)
                        continue
                    try:
                        valores[index].append(
                            float(
                                qc_catalog.to_norm(
                                    posicao["hash"],
                                    index,
                                    self._display_value(param, achado),
                                )
                            )
                        )
                    except Exception:  # noqa: BLE001 - valor não numérico (ex.: IR)
                        valores[index].append(None)
            for index, lista in valores.items():
                if all(value is None for value in lista):
                    continue
                try:
                    padrao = float(
                        qc_catalog.to_norm(
                            posicao["hash"], index, params[index].get("default")
                        )
                    )
                except Exception:  # noqa: BLE001 - parâmetro que não dá para converter
                    continue
                completa = [
                    padrao if value is None else float(value) for value in lista
                ]
                completa = completa[:8] + [padrao] * (8 - len(completa))
                if (
                    posicao["category"] == "cab"
                    and str(params[index].get("name") or "").strip().lower()
                    in ("level", "output volume")
                    and str(params[index].get("units") or "").lower() == "db"
                ):
                    # Caixa sempre em 0 dB em todas as cenas: o nível vem do
                    # amp/trim, não da cab (evita saturar a saída).
                    try:
                        neutro = float(
                            qc_catalog.to_norm(posicao["hash"], index, 0.0)
                        )
                        completa = [neutro] * 8
                    except Exception:  # noqa: BLE001
                        pass
                if progress:
                    progress(
                        f"Cena por cena: {posicao['model']} · parâmetro {index + 1}..."
                    )
                for tentativa in (1, 2):
                    try:
                        qc.set_param_scenes(
                            posicao["row"], posicao["column"], index, completa
                        )
                        aplicados += 1
                        break
                    except Exception as exc:  # noqa: BLE001 - tenta de novo uma vez
                        if tentativa == 2:
                            falhas += 1
                            linhas.append(
                                f"{posicao['model']} · parâmetro {index + 1}: falhou ({exc})"
                            )
                        else:
                            time.sleep(0.5)
            if any(bypass):
                cenas_bypass = bypass[:8] + [True] * (8 - len(bypass))
                try:
                    qc.set_block_bypass(
                        posicao["row"], posicao["column"], scenes=cenas_bypass
                    )
                except Exception as exc:  # noqa: BLE001 - avisa e segue
                    linhas.append(f"bypass de {posicao['model']}: falhou ({exc})")
        try:
            qc.confirm_scene(0)
        except Exception as exc:  # noqa: BLE001
            linhas.append(f"não consegui voltar para a cena A ({exc})")
        linhas.append(f"Parâmetros aplicados: {aplicados} · falhas: {falhas}.")
        linhas.append("Pronto. Confira no QC e salve no aparelho se gostar.")
        return linhas

    # ---------------------------------------------------------- nivelamento
    #: Portas de saída (out_portid) que alimentam cada par USB do QC.
    #: Faixa do Lane Output Control Volume: -40 a +12 dB (qc_mcp/leveling).
    LANE_OUTPUT_PORTS = {
        "1+2": (1, 4, 5, 19),
        "3+4": (2, 6, 7, 20, 21, 22),
        "5+6": (10, 11, 14),
        "7+8": (12, 13, 15),
    }

    @classmethod
    def lane_output_ports(cls, output: str) -> tuple[int, ...]:
        output = str(output).strip()
        if output in cls.LANE_OUTPUT_PORTS:
            return cls.LANE_OUTPUT_PORTS[output]
        if output.isdigit() and 1 <= int(output) <= 8:
            pair = ("1+2", "3+4", "5+6", "7+8")[(int(output) - 1) // 2]
            return cls.LANE_OUTPUT_PORTS[pair]
        raise DirectError(f"saída inválida para o Volume da saída: {output!r}")

    def _lane_row_for_output(self, qc, output: str) -> int:
        """Linha do preset cuja saída roteada corresponde à saída escolhida."""
        from qc_mcp import autolevel

        live = qc.get_current_preset()
        if live is None:
            raise DirectError("não consegui ler o preset atual do QC")
        ports = set(self.lane_output_ports(output))
        rows = [
            index
            for index, chain in enumerate(live.chains)
            if int(getattr(chain, "out_portid", 0) or 0) in ports
        ]
        if not rows:
            raise DirectError(
                f"não encontrei linha de saída roteada para {output} no preset"
            )
        tail = None
        try:
            _input_row, tail = autolevel.measurement_rows(qc)
        except Exception:  # noqa: BLE001 - rota fora do padrão: usa a linha única
            tail = None
        if tail in rows:
            return int(tail)
        if len(rows) == 1:
            return int(rows[0])
        raise DirectError(
            f"mais de uma linha do preset alimenta a saída {output}; "
            "não sei qual Volume da saída ajustar"
        )

    def ensure_gain(self, row: int, column: int) -> str:
        """Garante um bloco Gain na posição (cria se estiver vazio)."""
        from qc_mcp import autolevel

        qc = self._require()
        row, column = int(row), int(column)
        if not (0 <= row <= 3 and 0 <= column <= 7):
            raise DirectError("posição inválida: use linha 0–3 e coluna 0–7")
        ocupado = next(
            (
                block
                for block in self.blocks()
                if block["row"] == row and block["column"] == column
            ),
            None,
        )
        if ocupado is not None:
            if ocupado["hash"] == autolevel.GAIN_HASH:
                return f"Gain já existe na linha {row}, coluna {column}"
            raise DirectError(
                f"a posição {row},{column} já tem '{ocupado['name']}'"
            )
        qc.add_block(autolevel.GAIN_HASH, row=row, column=column)
        return f"Gain criado na linha {row}, coluna {column}"

    def apply_levels(
        self,
        deltas: dict[int, float],
        row: int | None = None,
        column: int | None = None,
        absolute: bool = False,
    ) -> list[str]:
        """Aplica os deltas de dB do plano nas cenas de um bloco Gain.

        `deltas`: {índice da cena 0-7: ajuste em dB}. `row`/`column` escolhem o
        lugar do bloco Gain; sem eles, usa o fim da cadeia de saída. A posição
        escolhida tem de estar vazia ou já conter um Gain. Com `absolute`, o
        valor é o nível final do bloco (não soma ao que já estava). Devolve o
        relatório.
        """
        from qc_mcp import autolevel, catalog

        qc = self._require()
        deltas = {int(k): float(v) for k, v in deltas.items() if abs(float(v)) >= 0.05}
        if not deltas:
            raise DirectError("nenhum ajuste para aplicar")
        if any(not 0 <= scene <= 7 for scene in deltas):
            raise DirectError("cena inválida: use índices de 0 a 7 (A–H)")
        expected = None
        try:
            expected = qc.get_setlist_position()
        except Exception:  # noqa: BLE001 - confirma o preset quando o QC informa
            expected = None
        if row is None or column is None:
            _input_row, row = autolevel.measurement_rows(qc)
            column, added = autolevel.ensure_gain_block(qc, row)
            lines = [
                f"Bloco Gain na linha {row}, coluna {column}"
                + (" (adicionado agora)" if added else " (já existia)")
            ]
        else:
            row, column = int(row), int(column)
            lines = [self.ensure_gain(row, column)]
        varying, values = autolevel._trim_values(qc, row, column)
        values = list(values)[:8] + [0.5] * (8 - len(values))
        new_values = list(values)
        for scene, delta in sorted(deltas.items()):
            before = float(
                catalog.to_display(autolevel.GAIN_HASH, autolevel.GAIN_LEVEL, values[scene])
            )
            after = (
                delta
                if absolute
                else max(autolevel.GAIN_MIN_DB, min(autolevel.GAIN_MAX_DB, before + delta))
            )
            after = max(autolevel.GAIN_MIN_DB, min(autolevel.GAIN_MAX_DB, after))
            new_values[scene] = catalog.to_norm(
                autolevel.GAIN_HASH, autolevel.GAIN_LEVEL, after
            )
            lines.append(
                f"Cena {'ABCDEFGH'[scene]}: {before:+.1f} dB → {after:+.1f} dB"
            )
        changes = {
            scene: new_values[scene]
            for scene in sorted(deltas)
            if abs(float(new_values[scene]) - float(values[scene])) > 1e-9
        }
        if varying and changes and hasattr(qc, "set_assigned_param_scenes"):
            # Já atribuído às cenas: grava só as cenas alteradas (menos trocas).
            qc.set_assigned_param_scenes(
                row, column, autolevel.GAIN_LEVEL, changes, expected=expected
            )
        elif changes or not varying:
            qc.set_param_scenes(
                row, column, autolevel.GAIN_LEVEL, new_values, expected=expected
            )
        # Confere a leitura por cena: garante que o parâmetro ficou atribuído às cenas.
        time.sleep(0.2)
        _varying, check = autolevel._trim_values(qc, row, column)
        ok = len(check) >= 8 and all(
            abs(float(a) - float(b)) < 0.01 for a, b in zip(check[:8], new_values)
        )
        if not ok:
            qc.assign_param_to_scenes(row, column, autolevel.GAIN_LEVEL)
            time.sleep(0.05)
            qc.set_param_scenes(
                row, column, autolevel.GAIN_LEVEL, new_values, expected=expected
            )
            time.sleep(0.2)
            _varying, check = autolevel._trim_values(qc, row, column)
            ok = len(check) >= 8 and all(
                abs(float(a) - float(b)) < 0.01 for a, b in zip(check[:8], new_values)
            )
        lines.append(
            "Atribuição por cena: "
            + ("confirmada" if ok else "NÃO confirmada — confira o bloco no QC")
        )
        lines.append("Aplicado. Salve o preset no QC para manter (botão Salvar preset).")
        return lines

    def apply_lane_levels(
        self,
        deltas: dict[int, float],
        output: str | None = None,
    ) -> list[str]:
        """Aplica deltas de dB ao Lane Output Control (Volume) da saída.

        Usa o Volume da linha cuja saída física corresponde a `output` (ou a
        linha de saída do caminho do instrumento quando omitida), sem criar
        nem exigir bloco Gain. Os ajustes são relativos ao valor atual e
        limitados à faixa calibrada -40..+12 dB.
        """
        from qc_mcp import autolevel, leveling

        qc = self._require()
        deltas = {
            int(k): float(v)
            for k, v in deltas.items()
            if abs(float(v)) >= 0.05
        }
        if not deltas:
            raise DirectError("nenhum ajuste para aplicar")
        if any(not 0 <= scene <= 7 for scene in deltas):
            raise DirectError("cena inválida: use índices de 0 a 7 (A–H)")
        if any(not math.isfinite(value) for value in deltas.values()):
            raise DirectError("ajuste inválido (não finito)")
        expected = None
        try:
            expected = qc.get_setlist_position()
        except Exception:  # noqa: BLE001 - confirma o preset quando o QC informa
            expected = None
        if output is not None:
            output_label = str(output)
            row = self._lane_row_for_output(qc, output_label)
        else:
            _input_row, row = autolevel.measurement_rows(qc)
            output_label = f"linha {row}"
        _assigned, values = qc.lane_volume_values(row)
        values = list(values)[:8]
        if len(values) < 8:
            fill = values[-1] if values else 0.0
            values += [fill] * (8 - len(values))
        lo, hi = leveling.db_range()
        lines = [
            f"Lane Output Control · Volume da saída {output_label} "
            f"(linha {row}) · {lo:g} a {hi:+g} dB"
        ]
        changes: dict[int, float] = {}
        for scene, delta in sorted(deltas.items()):
            before = float(leveling.db_of(values[scene]))
            wanted = before + float(delta)
            after = max(lo, min(hi, wanted))
            normalized = float(leveling.norm_of(after))
            lines.append(
                f"Cena {'ABCDEFGH'[scene]}: {before:+.1f} dB → {after:+.1f} dB"
                + (" (limitado)" if abs(after - wanted) >= 0.05 else "")
            )
            if abs(normalized - float(values[scene])) > 1e-6:
                changes[scene] = normalized
        if not changes:
            lines.append(
                "Nenhuma cena precisou de alteração dentro dos limites do Volume da saída."
            )
            return lines
        if expected is not None:
            qc.set_lane_volume_scenes(row, changes, expected=expected)
        else:
            qc.set_lane_volume_scenes(row, changes)
        time.sleep(0.2)
        assigned_after, check = qc.lane_volume_values(row)
        ok = bool(assigned_after) and len(check) >= 8
        if ok:
            for scene in range(8):
                target = float(changes.get(scene, values[scene]))
                if abs(float(check[scene]) - target) > 1e-3:
                    ok = False
                    break
        lines.append(
            "Atribuição por cena: "
            + ("confirmada" if ok else "NÃO confirmada — confira o Volume da saída no QC")
        )
        if not ok:
            raise DirectError(
                "a leitura do Volume da saída não confirmou os valores aplicados"
            )
        lines.append("Aplicado. Salve o preset no QC para manter (botão Salvar preset).")
        return lines
