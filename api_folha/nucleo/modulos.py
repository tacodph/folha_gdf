"""Contrato de módulo e carregador.

Cada pasta em `modulos/` é um módulo e expõe, no seu `__init__.py`, uma
variável `MODULO` do tipo `Modulo`. O núcleo descobre e carrega só os módulos
listados em FOLHA_MODULOS, então dá para entregar, testar e ligar cada um
separadamente.
"""
import importlib
from dataclasses import dataclass, field
from typing import Callable

from fastapi import APIRouter

from .config import Config


@dataclass
class Modulo:
    nome: str
    descricao: str
    versao: str = "0.1.0"
    # SQL extra que o módulo precisa (tabelas próprias). Roda depois do modelo canônico.
    esquema: list[str] = field(default_factory=list)
    # Rotas HTTP do módulo; ficam sob /<prefixo>.
    rotas: APIRouter | None = None
    prefixo: str = ""
    # Comandos de linha de comando: nome -> função(config, argumentos) -> int (código de saída).
    comandos: dict[str, Callable[[Config, list[str]], int]] = field(default_factory=dict)


def carregar(nomes: list[str]) -> list[Modulo]:
    carregados = []
    for nome in nomes:
        pacote = importlib.import_module(f"modulos.{nome}")
        m = getattr(pacote, "MODULO", None)
        if not isinstance(m, Modulo):
            raise RuntimeError(f"O módulo '{nome}' não define MODULO = Modulo(...) no __init__.py")
        carregados.append(m)
    return carregados


def disponiveis() -> list[str]:
    from pathlib import Path
    pasta = Path(__file__).resolve().parent.parent / "modulos"
    return sorted(p.name for p in pasta.iterdir() if (p / "__init__.py").exists())
