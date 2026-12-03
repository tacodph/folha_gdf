"""Módulo varredura: relatório de divergências da folha (VIF-GDF), com custo, evidência, solução e responsável.

Só lê `remuneracao` e só escreve nas tabelas `varredura_*`. Nenhuma regra decide nada: toda ocorrência
passa por validação humana. Ligado na API por padrão (FOLHA_MODULOS); as rotas de escrita têm trava própria.
"""
from nucleo.modulos import Modulo

from .comandos import COMANDOS
from .rotas import rotas

MODULO = Modulo(
    nome="varredura",
    descricao="Varredura da folha: divergências, valor, evidência, solução e responsável (VIF-GDF)",
    rotas=rotas,
    prefixo="/varredura",
    comandos=COMANDOS,
)
