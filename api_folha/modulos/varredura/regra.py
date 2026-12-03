"""Contrato de regra da varredura.

Uma regra é uma classe com `codigo`, `versao` (igual à do catálogo) e `achados(conexao, competencias, parametros)`.
`conexao` é um `nucleo.postgres.Leitura` em transação READ ONLY: a regra consulta `remuneracao` em SQL em lote
e não consegue gravar nada. `competencias` é a lista ordenada das competências carregadas na janela.
`parametros` é {nome: valor} vindo do catálogo.
"""
from dataclasses import dataclass, field
from typing import Protocol

from nucleo.postgres import Leitura


@dataclass
class Achado:
    chave_fato: str                 # identifica o fato financeiro na regra, ex. "orgao|matricula" ou "orgao|matricula|componente"
    competencia: str
    descricao: str
    evidencia: list[dict]           # linhas de origem com competência, órgão, matrícula e valores (sem nome)
    memoria_calculo: str
    cod_orgao: str | None = None
    orgao: str | None = None
    matricula: str | None = None
    chave_pessoa: str | None = None
    valor_potencial: float = 0.0
    valor_envolvido: float = 0.0
    trilhas: list[str] = field(default_factory=list)
    # Componente da remuneração a que o achado se refere. Duas regras com o mesmo (órgão, matrícula, competência,
    # componente) apontam o mesmo fato financeiro: só a de maior prioridade vira ocorrência; a outra vira evidência.
    componente: str | None = None
    # Teto de criticidade do achado (ex.: caso informativo de uma regra Média). Vale o menor entre este e o da regra.
    criticidade_maxima: str | None = None


class Regra(Protocol):
    codigo: str
    versao: str

    def achados(self, conexao: Leitura, competencias: list[str], parametros: dict) -> list[Achado]: ...
