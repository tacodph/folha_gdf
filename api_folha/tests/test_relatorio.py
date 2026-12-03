"""Relatório de divergências (prompt 8): matriz × banco, consolidação sem duplicar, sem nomes, formato brasileiro, rotas."""
import json

import pytest

from conftest import PG_TESTE
from modulos.varredura import motor, relatorio as rel
from modulos.varredura.regra import Achado
from test_motor import _q, regras_falsas  # noqa: F401 (fixture)

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
NOME_FIXTURE = "SERVIDOR FICTICIO"


def test_formatacao_monetaria_brasileira():
    assert rel.brl(1234567.891) == "R$ 1.234.567,89"
    assert rel.brl(0) == rel.brl(None) == "R$ 0,00"
    assert rel.brl(-5) == "-R$ 5,00" and rel.brl(999.995) == "R$ 1.000,00"
    assert rel.brl(12.5, simbolo=False) == "12,50" and rel.num(12345) == "12.345"
    assert rel.csv_texto(["a", "b"], [[rel._num_csv(1234.5), "x;y"]]) == '﻿a;b\r\n1234,50;"x;y"\r\n'


def test_html_autossuficiente_e_escapado():
    d = rel.Doc("Teste <x>")
    d.p("**negrito** & <script>")
    d.tabela(["A", "Valor"], [["1", "R$ 1,00"]], {1})
    h = d.html()
    assert "<strong>negrito</strong> &amp; &lt;script&gt;" in h and "<td class=n>R$ 1,00</td>" in h
    assert "http" not in h and "<script" not in h and "<link" not in h   # nada externo: abre com duplo clique
    assert "| A | Valor |\n|---|---:|" in d.md()


def _a(mat, comp, pot=0.0, env=0.0, orgao="o1"):
    return Achado(chave_fato=f"{orgao}|{mat}", competencia=comp, descricao=f"achado {mat}", cod_orgao=orgao, matricula=mat,
                  evidencia=[{"competencia": comp, "matricula": mat}], memoria_calculo="m", valor_potencial=pot, valor_envolvido=env,
                  componente="bruto")


@pg
def test_matriz_bate_com_o_banco_e_nao_duplica(pg_carregado, regras_falsas):
    q03 = [_a("m1", "2026-08", 100), _a("m1", "2026-09", 40), _a("m2", "2026-09", 30, 5), _a("m4", "2026-09", 999)]
    regras_falsas(Q_03=lambda: q03, B_01=lambda: [_a("m3", "2026-09", 500, orgao="o2")])
    motor.varrer(pg_carregado, "2026-08", "2026-09")
    q03.pop()                                                         # m4 sumiu: ocorrência superada, fora do relatório
    motor.varrer(pg_carregado, "2026-08", "2026-09")
    from nucleo import postgres
    c = postgres.abrir_leitura(pg_carregado)
    with c.conn:
        m = {x["regra"]: x for x in rel.matriz(c, "2026-09")}
        r = rel.resumo(c, "2026-09")
        banco = {reg: (n, float(p), float(e)) for reg, n, p, e in _q(pg_carregado, """
            SELECT regra, count(*), sum((detalhe_competencias->'2026-09'->>'valor_potencial')::numeric),
                   sum((detalhe_competencias->'2026-09'->>'valor_envolvido')::numeric)
            FROM {e}.varredura_ocorrencia WHERE detalhe_competencias ? '2026-09' AND status <> 'superada' GROUP BY 1""")}
        assert {k: (m[k]["ocorrencias"], m[k]["valor_potencial"], m[k]["valor_envolvido"]) for k in banco} == banco
        assert banco["Q-03"] == (2, 70, 5)                            # m1 conta 40 (setembro), não 140; m4 superada
        assert list(m)[:2] == ["B-01", "Q-03"] and m["L-01"]["ocorrencias"] == 0 and len(m) == 18
        assert m["B-01"]["evidencia_tipica"].endswith("(órgão o2, matrícula m3)") and m["B-01"]["responsavel"] == "Folha / Central de Teto"
        t = r["totais"]
        assert (t["ocorrencias"], float(t["potencial"]), float(t["potencial_acumulado"])) == (3, 570, 670)
        assert [(x["competencia"], x["n"]) for x in r["evolucao"]] == [("2026-08", 1), ("2026-09", 3)]
        o = rel.ocorrencias(c, "2026-09", orgao="o1")
        assert [x["matricula"] for x in o] == ["m1", "m2"] and o[0]["valor_potencial_competencia"] == 40
        md = rel.documento(c, "2026-09").md()
    assert "| Valor potencial na competência | R$ 570,00 |" in md and "Valor envolvido" in md
    assert "Planejamento técnico sujeito à validação humana" in md and "Q-03 1.1.0" in md


@pg
def test_sem_nome_no_padrao_e_identificacao_registrada(pg_carregado, tmp_path, capsys):
    import main
    motor.varrer(pg_carregado, "2026-08", "2026-09", regras=["D-01"])  # a fixture tem uma pessoa com 2 vínculos
    padrao, ident = tmp_path / "padrao", tmp_path / "ident"
    assert main.principal(["varredura", "relatorio", "--competencia", "2026-09", "--saida", str(padrao), "--orgao", "0100190"]) == 0
    arquivos = [p for p in padrao.rglob("*") if p.is_file()]
    assert {p.suffix for p in arquivos} == {".md", ".html", ".csv", ".json"} and any(p.parent.name == "fichas" for p in arquivos)
    assert not any(NOME_FIXTURE in p.read_text(encoding="utf-8") for p in arquivos)
    assert _q(pg_carregado, "SELECT count(*) FROM {e}.varredura_evento WHERE acao = 'identificacao_nominal'")[0][0] == 0
    assert main.principal(["varredura", "relatorio", "--competencia", "2026-09", "--saida", str(ident), "--orgao", "0100190",
                           "--identificar", "--ator", "auditora", "--motivo", "teste", "--formato", "md,csv"]) == 0
    textos = {p.name: p.read_text(encoding="utf-8") for p in ident.rglob("*") if p.is_file()}
    assert NOME_FIXTURE in textos["relatorio_2026-09_orgao_0100190_identificado.md"]
    assert NOME_FIXTURE in textos["ocorrencias_2026-09_orgao_0100190_identificado.csv"]
    ficha = json.loads(next(t for n, t in textos.items() if n.endswith(".json")))
    assert ficha["nome"].startswith(NOME_FIXTURE) and ficha["divergencia"]["esperado"]
    (ator, det), = _q(pg_carregado, "SELECT ator, detalhe FROM {e}.varredura_evento WHERE acao = 'identificacao_nominal'")
    assert ator == "auditora" and det["competencia"] == "2026-09" and det["motivo"] == "teste"


@pg
def test_rotas(pg_carregado, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    motor.varrer(pg_carregado, "2026-08", "2026-09", regras=["D-01", "Q-01", "Q-02", "Q-04"])
    monkeypatch.setenv("FOLHA_MODULOS", "dados_abertos,consulta,varredura")
    cli = TestClient(main.criar_app())
    lista = cli.get("/varredura/ocorrencias", params={"competencia": "2026-09", "regra": "d-01"}).json()
    (item,) = lista["itens"]
    assert item["regra"] == "D-01" and item["criticidade"] == "baixa"
    f = cli.get(f"/varredura/ocorrencias/{item['id']}").json()
    assert f["identificacao"]["regra"] == "D-01" and f["historico"][0]["acao"] == "gerada"
    assert cli.get("/varredura/ocorrencias/999999").status_code == 404
    assert cli.get("/varredura/resumo", params={"competencia": "2026-09"}).json()["totais"]["ocorrencias"] >= 1
    assert len(cli.get("/varredura/matriz", params={"competencia": "2026-09"}).json()) == 18
    h = cli.get("/varredura/relatorio", params={"competencia": "2026-09", "formato": "html"})
    assert h.headers["content-type"].startswith("text/html") and "Matriz de divergências" in h.text
    c = cli.get("/varredura/relatorio", params={"competencia": "2026-09", "formato": "csv"})
    assert c.headers["content-type"].startswith("text/csv") and c.text.startswith("﻿regra;nome")
    assert cli.get("/varredura/resumo", params={"competencia": "2026-13"}).status_code == 422
    assert not any(NOME_FIXTURE in r.text for r in (h, c, cli.get(f"/varredura/ocorrencias/{item['id']}")))


def test_indice_lista_relatorios_e_omite_identificados(tmp_path):
    d = tmp_path / "2026-09"
    (d / "fichas").mkdir(parents=True)
    for n in ("relatorio_2026-09.html", "relatorio_2026-09.md", "matriz_2026-09.csv", "relatorio_2026-09_orgao_0100990.html",
              "relatorio_2026-09_identificado.html", "fichas/ocorrencia_7.html"):
        (d / n).write_text("x", encoding="utf-8")
    (d / "fichas" / "ocorrencia_7.json").write_text(json.dumps({
        "identificacao": {"id": 7, "regra": "B-01", "cod_orgao": "0100990", "orgao": "ORGAO <X>", "matricula": "123"},
        "criticidade": {"pontuacao": 56.0}, "divergencia": {"encontrado": "acima do teto"}}), encoding="utf-8")
    t = rel.indice(tmp_path).read_text(encoding="utf-8")
    assert 'href="2026-09/relatorio_2026-09.html"' in t and 'href="2026-09/relatorio_2026-09.md"' in t
    assert 'href="2026-09/matriz_2026-09.csv"' in t and 'href="2026-09/relatorio_2026-09_orgao_0100990.html"' in t
    assert "Órgão 0100990 — ORGAO &lt;X&gt;" in t and 'href="2026-09/fichas/ocorrencia_7.html"' in t
    assert "identificado" not in t and 'name="robots" content="noindex' in t
    assert 'href="como_ler_o_relatorio.html"' in t
    ex = (tmp_path / "como_ler_o_relatorio.html").read_text(encoding="utf-8")
    assert "Como ler uma ficha" in ex and "Valor potencial e valor envolvido" in ex and 'name="robots" content="noindex' in ex
