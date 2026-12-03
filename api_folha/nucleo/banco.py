"""Acesso ao banco analítico (DuckDB).

DuckDB aceita um único processo escrevendo por vez. Por isso a API abre o banco
somente leitura e as cargas rodam pela linha de comando com a API parada
(ou em outro arquivo, trocado depois).
"""
from contextlib import contextmanager
from pathlib import Path

import duckdb

from . import modelo


def conectar(caminho: Path, somente_leitura: bool = False) -> duckdb.DuckDBPyConnection:
    if str(caminho) != ":memory:":
        caminho.parent.mkdir(parents=True, exist_ok=True)
        if somente_leitura and not caminho.exists():
            # Primeira execução: cria o banco vazio para a API conseguir abrir.
            criar(caminho)
    return duckdb.connect(str(caminho), read_only=somente_leitura)


def criar(caminho: Path, esquemas_extra: list[str] | None = None) -> None:
    with sessao(caminho) as c:
        for sql in modelo.ESQUEMA + (esquemas_extra or []):
            c.execute(sql)


@contextmanager
def sessao(caminho: Path, somente_leitura: bool = False):
    c = conectar(caminho, somente_leitura)
    try:
        yield c
    finally:
        c.close()


def linhas(c: duckdb.DuckDBPyConnection, sql: str, parametros: list | None = None) -> list[dict]:
    """Executa e devolve lista de dicionários (formato pronto para JSON)."""
    cur = c.execute(sql, parametros or [])
    nomes = [d[0] for d in cur.description]
    return [dict(zip(nomes, r)) for r in cur.fetchall()]
