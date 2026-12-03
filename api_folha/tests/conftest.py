import os
import sys
import uuid
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
FIXTURES = Path(__file__).parent / "fixtures"
PG_TESTE = os.environ.get("FOLHA_PG_TESTE") == "1"
COMPS = ("2026-08", "2026-09")


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """Configuração isolada: DuckDB temporário e, por segurança, um esquema PostgreSQL que não existe.

    O .env do projeto pode ter FOLHA_DESTINO=postgres e FOLHA_PG_ESQUEMA=vifgdf; sem isto, um teste
    de carga gravaria as fixtures no esquema real e substituiria competências de verdade.
    """
    monkeypatch.setenv("FOLHA_BANCO", str(tmp_path / "teste.duckdb"))
    monkeypatch.setenv("FOLHA_BRUTOS", str(tmp_path / "brutos"))
    monkeypatch.setenv("FOLHA_MODULOS", "dados_abertos,consulta")
    monkeypatch.setenv("FOLHA_DESTINO", "duckdb")
    monkeypatch.setenv("FOLHA_PG_ESQUEMA", "teste_nao_usar")
    from nucleo import config
    return config.carregar()


@pytest.fixture
def carregado(cfg):
    """DuckDB com as duas competências sintéticas carregadas."""
    import main
    for comp in COMPS:
        assert main.principal(["dados_abertos", "carregar", "--destino", "duckdb", "--arquivo",
                               str(FIXTURES / f"remuneracao_{comp}.csv"), "--competencia", comp]) == 0
    return cfg


@pytest.fixture
def pg_carregado(cfg, monkeypatch):
    """Esquema temporário no PostgreSQL com as duas competências sintéticas. Removido ao final."""
    if not PG_TESTE:
        pytest.skip("defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
    esquema = "teste_" + uuid.uuid4().hex[:10]
    monkeypatch.setenv("FOLHA_PG_ESQUEMA", esquema)
    monkeypatch.setenv("FOLHA_DESTINO", "postgres")
    from nucleo import config, postgres
    from modulos.dados_abertos import carga_pg
    c = config.carregar()
    with postgres.conectar(c) as conn:
        postgres.criar_esquema(conn, esquema)
        for comp in COMPS:
            assert carga_pg.carregar_arquivo_pg(conn, esquema, FIXTURES / f"remuneracao_{comp}.csv", comp)["conciliada"]
    yield c
    with postgres.conectar(c, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA "{esquema}" CASCADE')


@pytest.fixture
def cliente(pg_carregado):
    from fastapi.testclient import TestClient
    import main
    with TestClient(main.criar_app()) as tc:
        yield tc
