"""Exporta a carga do PostgreSQL para arquivos SQL do MySQL/MariaDB (um .sql.gz por competência).

Para levar os dados a um servidor que só tem MySQL (ex.: Hostinger): o arquivo é carregado com
`gunzip -c arquivo.sql.gz | mysql -u USUARIO -p BANCO`, sobre as tabelas de sql/mysql/vifgdf_criar_tabelas.sql.
Leva só a carga ativa de cada competência (tabelas carga, remuneracao e dados_abertos_qualidade). Pode ser
recarregado: antes de inserir, apaga o que o MySQL já tinha daquela competência, tudo na mesma transação.
"""
import gzip
from datetime import datetime
from pathlib import Path

import psycopg

from nucleo import postgres
from nucleo.util import literal_mysql as literal

FONTE = "dados_abertos"
LOTE = 1000  # linhas por INSERT: ~400 KB, abaixo do max_allowed_packet padrão


def _inserts(conn: psycopg.Connection, tabela: str, sql: str, params: list, saida) -> int:
    """Escreve INSERTs em lotes, lendo com cursor no servidor (não traz a competência inteira para a memória)."""
    n = 0
    with conn.cursor(name=f"exp_{tabela}") as cur:
        cur.itersize = 5000
        cur.execute(sql, params)
        colunas = lote = None
        for linha in cur:
            if colunas is None:
                colunas = ", ".join(d.name for d in cur.description)
                lote = []
            lote.append("(" + ", ".join(literal(x) for x in linha) + ")")
            if len(lote) == LOTE:
                saida.write(f"INSERT INTO {tabela} ({colunas}) VALUES\n" + ",\n".join(lote) + ";\n")
                n, lote = n + len(lote), []
        if lote:
            saida.write(f"INSERT INTO {tabela} ({colunas}) VALUES\n" + ",\n".join(lote) + ";\n")
            n += len(lote)
    return n


def exportar(conn: psycopg.Connection, esquema: str, competencia: str, pasta: Path) -> tuple[Path, int] | None:
    """Grava `pasta/vifgdf_AAAA-MM.sql.gz` e devolve (caminho, linhas de remuneracao). None se não há carga ativa."""
    e = postgres.identificador(esquema)
    ids = [r[0] for r in conn.execute(f'SELECT id FROM "{e}".carga WHERE fonte = %s AND referencia = %s AND ativa',
                                      [FONTE, competencia]).fetchall()]
    if not ids:
        return None
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"vifgdf_{competencia}.sql.gz"
    ref = literal(competencia)
    with gzip.open(caminho, "wt", encoding="utf-8", newline="\n") as s:
        s.write(f"-- Carga {competencia} exportada do PostgreSQL ({esquema}) em {datetime.now():%d/%m/%Y %H:%M}.\n"
                "SET NAMES utf8mb4;\nSET time_zone = '+00:00';\nSET autocommit = 0;\nSTART TRANSACTION;\n"
                f"DELETE FROM dados_abertos_qualidade WHERE carga_id IN (SELECT id FROM carga WHERE fonte = '{FONTE}' AND referencia = {ref});\n"
                f"DELETE FROM remuneracao WHERE competencia = {ref};\n"
                f"DELETE FROM carga WHERE fonte = '{FONTE}' AND referencia = {ref};\n")
        _inserts(conn, "carga", f'SELECT * FROM "{e}".carga WHERE id = ANY(%s) ORDER BY id', [ids], s)
        n = _inserts(conn, "remuneracao", f'SELECT * FROM "{e}".remuneracao WHERE carga_id = ANY(%s)', [ids], s)
        _inserts(conn, "dados_abertos_qualidade", f'SELECT * FROM "{e}".dados_abertos_qualidade WHERE carga_id = ANY(%s)', [ids], s)
        s.write("COMMIT;\n")
    return caminho, n


def competencias(conn: psycopg.Connection, esquema: str) -> list[str]:
    e = postgres.identificador(esquema)
    return [r[0] for r in conn.execute(f'SELECT DISTINCT referencia FROM "{e}".carga WHERE fonte = %s AND ativa ORDER BY 1',
                                       [FONTE]).fetchall()]
