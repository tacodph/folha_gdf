"""Módulo sigrh: ESQUELETO do conector do SIGRH (ainda sem acesso).

Fica desligado (não está em FOLHA_MODULOS por padrão). Serve para fixar o
contrato: quando o acesso de leitura for autorizado, basta implementar
`extrair()` gravando no modelo canônico (nucleo/modelo.py), como faz o
módulo dados_abertos. Nada aqui escreve no SIGRH.
"""
from nucleo.config import Config
from nucleo.modulos import Modulo


def extrair(cfg: Config, argv: list[str]) -> int:
    print("Conector SIGRH ainda não implementado: aguardando autorização de acesso somente leitura.")
    print("Ver modulos/sigrh/LEIAME.md para o que falta definir.")
    return 2


MODULO = Modulo(
    nome="sigrh",
    descricao="Conector do SIGRH (esqueleto, aguardando acesso)",
    comandos={"extrair": extrair},
)
