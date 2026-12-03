"""Testes contra um PostgreSQL real. Só rodam se FOLHA_PG_TESTE=1 e as variáveis FOLHA_PG_* apontarem
para um banco descartável (os testes criam e removem um esquema próprio, nunca tocam no esquema vifgdf)."""
import os
import uuid

import pytest

from conftest import FIXTURES

pytestmark = pytest.mark.skipif(os.environ.get("FOLHA_PG_TESTE") != "1", reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")


@pytest.fixture
def pg(monkeypatch):
    esquema = "teste_" + uuid.uuid4().hex[:10]
    monkeypatch.setenv("FOLHA_PG_ESQUEMA", esquema)
    from nucleo import config, postgres
    cfg = config.carregar()
    with postgres.conectar(cfg) as conn:
        postgres.criar_esquema(conn, esquema)
    yield cfg, esquema
    with postgres.conectar(cfg, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA "{esquema}" CASCADE')


def _carregar(cfg, esquema, arquivo, comp, versao=""):
    from nucleo import postgres
    from modulos.dados_abertos import carga_pg
    with postgres.conectar(cfg) as conn:
        return carga_pg.carregar_arquivo_pg(conn, esquema, FIXTURES / arquivo, comp, versao)


def test_carga_conciliada(pg):
    from nucleo import postgres
    cfg, e = pg
    r = _carregar(cfg, e, "remuneracao_2026-09.csv", "2026-09")
    assert r["conciliada"] and r["linhas"] == 21
    with postgres.conectar(cfg) as conn, conn.cursor() as cur:
        cur.execute(f'SELECT verbas_eventuais, length(chave_pessoa), situacao FROM "{e}".remuneracao WHERE matricula = %s', ["01182303"])
        ve, tam, sit = cur.fetchone()
        assert float(ve) == 5701.51 and tam == 16 and sit == "ATIVO"
        cur.execute(f'SELECT verificacao, quantidade FROM "{e}".dados_abertos_qualidade WHERE carga_id = %s', [r["carga_id"]])
        q = dict(cur.fetchall())
        assert q["bruto_diferente_soma_proventos"] == 0 and q["liquido_diferente_bruto_menos_descontos"] == 0
        cur.execute(f'SELECT count(*), sum(valor) FROM "{e}".remuneracao_item WHERE componente = %s', ["verbas_eventuais"])
        assert cur.fetchone()[0] == 1


def test_recarga_substitui(pg):
    from nucleo import postgres
    cfg, e = pg
    _carregar(cfg, e, "remuneracao_2026-09.csv", "2026-09", "v1")
    _carregar(cfg, e, "remuneracao_2026-09.csv", "2026-09", "v2")
    with postgres.conectar(cfg) as conn, conn.cursor() as cur:
        cur.execute(f'SELECT count(*) FROM "{e}".remuneracao')
        assert cur.fetchone()[0] == 21
        cur.execute(f'SELECT count(*) FROM "{e}".carga WHERE ativa')
        assert cur.fetchone()[0] == 1


def test_competencia_errada_nao_concilia(pg):
    from nucleo import postgres
    cfg, e = pg
    r = _carregar(cfg, e, "remuneracao_2026-09.csv", "2026-07")
    assert not r["conciliada"]
    with postgres.conectar(cfg) as conn, conn.cursor() as cur:
        cur.execute(f'SELECT count(*) FROM "{e}".remuneracao')
        assert cur.fetchone()[0] == 0
        cur.execute(f'SELECT conciliada, ativa FROM "{e}".carga')
        assert cur.fetchone() == (False, False)


def test_valor_fora_do_formato_para_a_carga(pg, tmp_path):
    from nucleo import postgres
    cfg, e = pg
    ruim = tmp_path / "x.csv"
    texto = (FIXTURES / "remuneracao_2026-09.csv").read_bytes().decode("latin-1").replace("12724,24", "12.7.2,4,24", 1)
    ruim.write_bytes(texto.encode("latin-1"))
    from modulos.dados_abertos import carga_pg
    with postgres.conectar(cfg) as conn:
        with pytest.raises(ValueError):
            carga_pg.carregar_arquivo_pg(conn, e, ruim, "2026-09")
        with conn.cursor() as cur:
            cur.execute(f'SELECT count(*) FROM "{e}".carga')
            assert cur.fetchone()[0] == 0


def test_comandos_pg(pg, capsys):
    import main
    cfg, e = pg
    assert main.principal(["dados_abertos", "pg-testar"]) == 0
    assert main.principal(["dados_abertos", "carregar", "--destino", "postgres", "--arquivo",
                           str(FIXTURES / "remuneracao_2026-08.csv"), "--competencia", "2026-08"]) == 0
    assert "esquema " + e in capsys.readouterr().out
    assert main.principal(["dados_abertos", "pg-cargas"]) == 0


def test_identificador_invalido():
    from nucleo import postgres
    with pytest.raises(ValueError):
        postgres.identificador('vifgdf"; DROP SCHEMA x; --')
