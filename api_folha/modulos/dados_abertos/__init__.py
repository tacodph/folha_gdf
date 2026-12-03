"""Módulo dados_abertos: conector do CSV mensal "Remuneração dos Servidores" (dados.df.gov.br).

Fonte pública, sem autorização necessária. Primeira fonte real do projeto (fase 0).
"""
from nucleo.modulos import Modulo

from .carga import ESQUEMA
from .comandos import COMANDOS
from .rotas import rotas

MODULO = Modulo(
    nome="dados_abertos",
    descricao="Conector do CSV de remuneração do Portal de Dados Abertos do GDF",
    esquema=ESQUEMA,
    rotas=rotas,
    prefixo="/dados-abertos",
    comandos=COMANDOS,
)
