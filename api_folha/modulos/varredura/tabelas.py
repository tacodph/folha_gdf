"""DDL do módulo e estado das regras no banco. Só escreve em tabelas varredura_*."""
from pathlib import Path

import psycopg

from nucleo.postgres import Leitura, identificador
from .catalogo import Regra

DDL = Path(__file__).parent / "sql" / "varredura.sql"
TABELAS = ("varredura_execucao", "varredura_ocorrencia", "varredura_evento", "varredura_regra_estado")


def criar(conn: psycopg.Connection, esquema: str, regras: dict[str, Regra]) -> None:
    """Cria as tabelas (idempotente) e registra no estado as regras do catálogo que ainda não estão lá.

    Regra nova entra em modo sombra. Regra já registrada mantém o modo; só a versão é atualizada.
    """
    e = identificador(esquema)
    with conn.cursor() as cur:
        cur.execute(DDL.read_text(encoding="utf-8").replace("{esquema}", e))
        cur.executemany(f"""INSERT INTO "{e}".varredura_regra_estado(codigo, versao) VALUES (%s, %s)
                            ON CONFLICT (codigo) DO UPDATE SET versao = EXCLUDED.versao, atualizado_em = now()
                            WHERE varredura_regra_estado.versao <> EXCLUDED.versao""",
                        [(r.codigo, r.versao) for r in regras.values()])
    conn.commit()


def existem(c: Leitura) -> bool:
    return c.valor("SELECT count(*) FROM information_schema.tables WHERE table_schema = %s AND table_name = ANY(%s)",
                   [c.e, list(TABELAS)]) == len(TABELAS)


def modos(c: Leitura) -> dict[str, str]:
    """Modo de cada regra no banco; vazio se as tabelas ainda não foram criadas (tudo é sombra por padrão)."""
    if not existem(c):
        return {}
    return {r["codigo"]: r["modo"] for r in c.linhas(f'SELECT codigo, modo FROM "{c.e}".varredura_regra_estado')}
