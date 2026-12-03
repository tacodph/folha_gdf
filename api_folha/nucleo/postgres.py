"""Conexão e DDL do PostgreSQL: banco `vifgdf`, esquema `vifgdf` (configuráveis).

O esquema espelha o modelo canônico de `nucleo/modelo.py` (as mesmas colunas),
com tipos nativos do PostgreSQL. Cada módulo pode somar seu próprio DDL.
"""
import re
from dataclasses import dataclass

import psycopg
from psycopg.rows import dict_row
from psycopg.types.numeric import FloatLoader

from .config import Config
from .modelo import COMPONENTES

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def identificador(nome: str) -> str:
    """Valida nome de esquema/tabela antes de entrar em SQL (identificador não aceita parâmetro)."""
    if not _IDENT.fullmatch(nome or ""):
        raise ValueError(f"Identificador inválido: {nome!r} (use minúsculas, números e _)")
    return nome


def conectar(cfg: Config, autocommit: bool = False) -> psycopg.Connection:
    if not cfg.pg_senha:
        raise RuntimeError("Senha do PostgreSQL não definida. Preencha FOLHA_PG_SENHA no arquivo .env (veja .env.exemplo).")
    identificador(cfg.pg_esquema)
    return psycopg.connect(host=cfg.pg_host, port=cfg.pg_porta, dbname=cfg.pg_banco, user=cfg.pg_usuario,
                           password=cfg.pg_senha, sslmode=cfg.pg_sslmode, connect_timeout=10,
                           options=f"-c search_path={cfg.pg_esquema}", autocommit=autocommit)


@dataclass
class Leitura:
    """Conexão somente leitura da API, com o esquema já validado (`e`) para qualificar as tabelas."""
    conn: psycopg.Connection
    e: str

    def linhas(self, sql: str, parametros: list | None = None) -> list[dict]:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, parametros or [])
            return cur.fetchall()

    def lote(self) -> None:
        """Só junções por hash nesta transação. Consultas de lote filtram candidatos (dezenas de milhares) que o
        planejador estima em centenas; com laço aninhado, B-02 e L-01 em 9 meses passavam de 90 s e de 6 min.
        Vale até o fim da transação (SET LOCAL): o motor desfaz depois de cada regra."""
        self.conn.execute("SET LOCAL enable_nestloop = off")

    def valor(self, sql: str, parametros: list | None = None):
        with self.conn.cursor() as cur:
            cur.execute(sql, parametros or [])
            return cur.fetchone()[0]


def abrir_leitura(cfg: Config) -> Leitura:
    """Transação READ ONLY; NUMERIC volta como float (o JSON da API sempre traz número, nunca string)."""
    conn = conectar(cfg)
    conn.read_only = True
    conn.adapters.register_loader("numeric", FloatLoader)
    return Leitura(conn, identificador(cfg.pg_esquema))


def tabelas_faltando(cfg: Config) -> list[str]:
    """Tabelas da carga que a API precisa e ainda não existem no esquema."""
    with conectar(cfg, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s", [cfg.pg_esquema])
        existentes = {r[0] for r in cur.fetchall()}
    return [t for t in ("carga", "remuneracao", "dados_abertos_qualidade") if t not in existentes]


def ddl_base(esquema: str) -> list[str]:
    e = identificador(esquema)
    colunas_valor = ",\n  ".join(f"{c} NUMERIC(14,2) NOT NULL DEFAULT 0" for c in COMPONENTES)
    union = ",\n    ".join(f"('{c}', r.{c}, '{n}')" for c, n in COMPONENTES.items())
    return [
        f'CREATE SCHEMA IF NOT EXISTS "{e}"',
        f"""CREATE TABLE IF NOT EXISTS "{e}".carga(
  id BIGSERIAL PRIMARY KEY,
  fonte TEXT NOT NULL,
  referencia TEXT NOT NULL,
  arquivo TEXT,
  versao_origem TEXT,
  iniciada_em TIMESTAMPTZ NOT NULL DEFAULT now(),
  linhas_origem BIGINT,
  linhas_carregadas BIGINT,
  bruto_origem NUMERIC(18,2),
  bruto_carregado NUMERIC(18,2),
  liquido_origem NUMERIC(18,2),
  liquido_carregado NUMERIC(18,2),
  conciliada BOOLEAN,
  ativa BOOLEAN NOT NULL DEFAULT FALSE,
  observacao TEXT)""",
        f"""CREATE TABLE IF NOT EXISTS "{e}".remuneracao(
  carga_id BIGINT NOT NULL REFERENCES "{e}".carga(id),
  fonte TEXT NOT NULL,
  competencia CHAR(7) NOT NULL,
  cod_orgao TEXT NOT NULL,
  orgao TEXT,
  matricula TEXT NOT NULL,
  chave_pessoa TEXT,
  cpf_mascarado TEXT,
  nome TEXT,
  cargo TEXT,
  funcao TEXT,
  situacao TEXT,
  {colunas_valor},
  bruto NUMERIC(14,2) NOT NULL DEFAULT 0,
  liquido NUMERIC(14,2) NOT NULL DEFAULT 0)""",
        f'CREATE INDEX IF NOT EXISTS ix_rem_comp_orgao ON "{e}".remuneracao(competencia, cod_orgao)',
        f'CREATE INDEX IF NOT EXISTS ix_rem_matricula ON "{e}".remuneracao(matricula)',
        f'CREATE INDEX IF NOT EXISTS ix_rem_pessoa ON "{e}".remuneracao(chave_pessoa, competencia)',
        f'CREATE INDEX IF NOT EXISTS ix_rem_carga ON "{e}".remuneracao(carga_id)',
        # Lista paginada da API (ORDER BY bruto DESC, matricula): evita ordenar a competência inteira.
        f'CREATE INDEX IF NOT EXISTS ix_rem_comp_bruto ON "{e}".remuneracao(competencia, bruto DESC, matricula)',
        f"""CREATE OR REPLACE VIEW "{e}".remuneracao_item AS
SELECT r.competencia, r.cod_orgao, r.matricula, v.componente, v.valor, v.natureza
FROM "{e}".remuneracao r
CROSS JOIN LATERAL (VALUES
    {union}
) AS v(componente, valor, natureza)
WHERE v.valor <> 0""",
        f"""CREATE TABLE IF NOT EXISTS "{e}".dados_abertos_qualidade(
  carga_id BIGINT NOT NULL REFERENCES "{e}".carga(id),
  verificacao TEXT NOT NULL,
  descricao TEXT,
  quantidade BIGINT)""",
    ]


def criar_esquema(conn: psycopg.Connection, esquema: str) -> None:
    with conn.cursor() as cur:
        for sql in ddl_base(esquema):
            cur.execute(sql)
    conn.commit()


def testar(cfg: Config) -> dict:
    """Confere conexão, esquema e permissões, sem gravar nada."""
    with conectar(cfg, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT version(), current_database(), current_user")
        versao, banco, usuario = cur.fetchone()
        cur.execute("SELECT EXISTS(SELECT 1 FROM information_schema.schemata WHERE schema_name = %s)", [cfg.pg_esquema])
        existe = cur.fetchone()[0]
        cur.execute("SELECT has_database_privilege(current_user, current_database(), 'CREATE')")
        pode_criar_esquema = cur.fetchone()[0]
        pode_usar = None
        if existe:
            cur.execute("SELECT has_schema_privilege(current_user, %s, 'CREATE')", [cfg.pg_esquema])
            pode_usar = cur.fetchone()[0]
        return {"versao": versao.split(",")[0], "banco": banco, "usuario": usuario, "esquema": cfg.pg_esquema,
                "esquema_existe": existe, "pode_criar_esquema_no_banco": pode_criar_esquema,
                "pode_criar_tabelas_no_esquema": pode_usar}
