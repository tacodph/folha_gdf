"""Ponta a ponta (prompt 10): carga das fixtures de 2026-03 a 2026-09 → varredura → relatório, e reprodutibilidade."""
import json
import re
import uuid

import pytest

from conftest import FIXTURES, PG_TESTE
from fixtures.gerar_ponta_a_ponta import COMPS, ESPERADO_2026_09
from modulos.varredura import catalogo, motor, relatorio as rel

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
PASTA = FIXTURES / "ponta_a_ponta"


@pytest.fixture
def pg_ponta(monkeypatch):
    """Esquema temporário com as 7 competências das fixtures de ponta a ponta, carregadas pela carga real."""
    esquema = "teste_" + uuid.uuid4().hex[:10]
    monkeypatch.setenv("FOLHA_PG_ESQUEMA", esquema)
    monkeypatch.setenv("FOLHA_DESTINO", "postgres")
    from nucleo import config, postgres
    from modulos.dados_abertos import carga_pg
    c = config.carregar()
    with postgres.conectar(c) as conn:
        postgres.criar_esquema(conn, esquema)
        for comp in COMPS:
            assert carga_pg.carregar_arquivo_pg(conn, esquema, PASTA / f"remuneracao_{comp}.csv", comp)["conciliada"]
    yield c
    with postgres.conectar(c, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA "{esquema}" CASCADE')


def _ocorrencias(cfg) -> list[tuple]:
    from nucleo import postgres
    with postgres.conectar(cfg) as conn:
        return conn.execute(f"""SELECT chave, regra, status, competencia_inicial, competencia_final, meses, cod_orgao, matricula,
                                       valor_potencial, valor_envolvido, pontuacao, criticidade, evidencia, memoria_calculo,
                                       detalhe_competencias, prazo_triagem
                                FROM "{cfg.pg_esquema}".varredura_ocorrencia ORDER BY chave""").fetchall()


def test_gerador_e_fixtures_em_dia():
    from fixtures import gerar_ponta_a_ponta as g
    for comp in COMPS:
        esperado = "\n".join([g.CAB, *g.competencia(comp)]) + "\n"
        assert (PASTA / f"remuneracao_{comp}.csv").read_text(encoding="latin-1") == esperado, \
            "fixtures desatualizadas: rode python tests/fixtures/gerar_ponta_a_ponta.py"


@pg
def test_ponta_a_ponta(pg_ponta, tmp_path):
    from nucleo import postgres
    r = motor.varrer(pg_ponta, COMPS[0], COMPS[-1])
    assert not [i for i in r["regras"] if i["erro"]], r["regras"]
    assert {i["codigo"] for i in r["regras"]} == set(catalogo.carregar())
    c = postgres.abrir_leitura(pg_ponta)
    with c.conn:
        m = {x["regra"]: x for x in rel.matriz(c, "2026-09")}
        tot = rel.resumo(c, "2026-09")["totais"]
        lista = rel.ocorrencias(c, "2026-09")
        arquivos = rel.gerar(c, "2026-09", saida=tmp_path, fichas=1000)
    # cada regra do catálogo dispara em 2026-09; o caso limpo não aparece em nada
    assert [k for k, x in m.items() if x["ocorrencias"] == 0] == []
    assert not [x for x in lista if x["matricula"] == "limpo"]
    assert not any(x.get("matricula") == "limpo" for o in _ocorrencias(pg_ponta) for x in o[12] if isinstance(x, dict))
    # valor potencial: exatamente os fatos esperados, cada um uma vez
    pot = {k: round(x["valor_potencial"], 2) for k, x in m.items() if x["valor_potencial"]}
    assert pot == ESPERADO_2026_09
    assert round(float(tot["potencial"]), 2) == round(sum(ESPERADO_2026_09.values()), 2) == round(sum(pot.values()), 2)
    assert round(float(tot["envolvido"]), 2) == round(sum(x["valor_envolvido"] for x in m.values()), 2)
    # sobreposição: o mesmo fato aparece uma vez, com a outra regra como evidência
    por = {(x["regra"], x["matricula"]): x for x in lista}
    assert ("L-02", "l01") not in por and ("I-01", "h01") not in por and ("E-01", "e02") not in por
    assert ("L-01", "l01") in por and ("H-01", "h01") in por and ("J-01", "j01") in por and ("L-02", "l02") in por
    # B-01 todo mês: uma ocorrência com 7 competências; o potencial acumulado é 7 × o excedente
    b01 = next(o for o in _ocorrencias(pg_ponta) if o[1] == "B-01")
    assert (b01[5], float(b01[8])) == (7, round(7 * ESPERADO_2026_09["B-01"], 2))
    # relatório e fichas
    nomes = {p.name for p in arquivos}
    assert {"relatorio_2026-09.md", "relatorio_2026-09.html", "matriz_2026-09.csv", "ocorrencias_2026-09.csv"} <= nomes
    fichas = [p for p in arquivos if p.suffix == ".json"]
    assert len(fichas) == len(lista)
    f = json.loads(next(p for p in fichas if json.loads(p.read_text(encoding="utf-8"))["identificacao"]["regra"] == "B-01")
                   .read_text(encoding="utf-8"))
    assert f["divergencia"]["esperado"].startswith("Base") and f["criticidade"]["fatores"]["fatores"]["meses"]["contados"] == 6
    assert f["impacto"]["por_competencia"]["2026-09"]["valor_potencial"] == ESPERADO_2026_09["B-01"]
    md = (tmp_path / "relatorio_2026-09.md").read_text(encoding="utf-8")
    assert f"| Valor potencial na competência | {rel.brl(sum(ESPERADO_2026_09.values()))} |" in md
    assert "PESSOA PONTA A PONTA" not in md and not any("PESSOA" in p.read_text(encoding="utf-8") for p in arquivos)


def _sem_data(md: str) -> str:
    """O relatório só muda na data de geração e na execução de referência."""
    md = re.sub(r"Gerado em \d\d/\d\d/\d{4} \d\d:\d\d", "Gerado em X", md)
    return re.sub(r"\| Execução da varredura \| #\d+ de [^|]+\|", "| Execução da varredura | X |", md)


@pg
def test_reprodutivel(pg_ponta):
    from nucleo import postgres

    def relatorio():
        c = postgres.abrir_leitura(pg_ponta)
        with c.conn:
            return rel.documento(c, "2026-09").md(), rel.csv_matriz(rel.matriz(c, "2026-09"))

    r1 = motor.varrer(pg_ponta, COMPS[0], COMPS[-1])
    o1, (md1, csv1) = _ocorrencias(pg_ponta), relatorio()
    r2 = motor.varrer(pg_ponta, COMPS[0], COMPS[-1])
    o2, (md2, csv2) = _ocorrencias(pg_ponta), relatorio()
    assert sum(i["novas"] + i["atualizadas"] for i in r2["regras"]) == 0 and r1["execucao_id"] != r2["execucao_id"]
    assert o1 == o2 and csv1 == csv2
    assert md1 != md2 and _sem_data(md1) == _sem_data(md2)
