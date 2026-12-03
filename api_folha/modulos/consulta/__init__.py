"""Módulo consulta: a API de leitura do modelo canônico (independe da fonte dos dados)."""
from nucleo.modulos import Modulo

from .rotas import rotas

MODULO = Modulo(
    nome="consulta",
    descricao="Consultas de remuneração: competências, órgãos, lista, contracheque, histórico e vínculos",
    rotas=rotas,
    prefixo="",
)
