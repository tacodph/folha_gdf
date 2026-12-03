"""Regras Q-01, Q-02 e Q-04 (prompt 3) com linhas sintéticas inseridas sobre as fixtures."""
import pytest

from conftest import PG_TESTE
from nucleo import config, postgres
from nucleo.normalizacao import normalizar_situacao
from modulos.varredura import catalogo
from modulos.varredura.regras import REGRAS

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")

COLS = ("carga_id,fonte,competencia,cod_orgao,orgao,matricula,chave_pessoa,cpf_mascarado,nome,cargo,funcao,situacao,"
        "verbas_eventuais,outros_descontos_obrigatorios,irrf,seg_social,bruto,liquido")


def params(codigo):
    return {k: p["valor"] for k, p in catalogo.carregar()[codigo].parametros.items()}


def inserir(cfg, comp, mat, bruto, liquido, situacao="ATIVO", cpf="***999999**", orgao=("0100552", "SAUDE"),
            verbas=0, ods=0, irrf=0, seg=0, pessoa=None, funcao="", cargo="C", **outros):
    """Insere uma linha sintética. `outros` = demais componentes (ex.: teto_redutor=1000)."""
    e = cfg.pg_esquema
    cols = COLS + "".join(f",{k}" for k in outros)
    vals = [None, "teste", comp, orgao[0], orgao[1], mat, pessoa or f"p{mat}", cpf, "N", cargo, funcao, situacao,
            verbas, ods, irrf, seg, bruto, liquido, *outros.values()]
    with postgres.conectar(cfg) as conn:
        # carga da competência; para meses fora das fixtures (histórico sintético), qualquer carga serve de referência
        vals[0] = conn.execute(f'SELECT id FROM "{e}".carga ORDER BY (referencia LIKE %s AND ativa) DESC, id LIMIT 1',
                               [f"%{comp}%"]).fetchone()[0]
        conn.execute(f'INSERT INTO "{e}".remuneracao({cols}) VALUES ({",".join(["%s"] * len(vals))})', vals)
        conn.commit()


def rodar(cfg, codigo, comps=("2026-09",), **ajuste):
    """Roda a regra com os parâmetros do catálogo, trocando os de `ajuste`."""
    leitura = postgres.abrir_leitura(cfg)
    try:
        return REGRAS[codigo].achados(leitura, list(comps), {**params(codigo), **ajuste})
    finally:
        leitura.conn.close()


def test_normalizar_situacao():
    assert normalizar_situacao("PENSAO") == normalizar_situacao(" Pensão  ") == normalizar_situacao("PENSIONISTA")
    assert normalizar_situacao(None) == "" and normalizar_situacao("ATIVO") == "ATIVO"
    assert normalizar_situacao("AFASTADO/LICENÇA INTERESSE") == "AFASTADO/LICENCA INTERESSE"


@pg
def test_fixtures_limpas_nao_geram_nada(pg_carregado):
    for cod in ("Q-01", "Q-02", "Q-04"):
        assert rodar(pg_carregado, cod, ("2026-08", "2026-09")) == [], cod


@pg
def test_q01_causas_agrupadas_e_tolerancia(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "v1", 1000, 700, verbas=300)        # a) diferença -300 = verbas eventuais
    inserir(c, "2026-09", "v2", 1000, 650, verbas=350)
    inserir(c, "2026-09", "o1", 1000, 1000, ods=80)           # b) +80 = outros descontos obrigatórios
    for i in range(29):                                       # c) valor fixo 26,33 (e múltiplo 52,66)
        inserir(c, "2026-09", f"f{i}", 1000, 1000 + (26.33 if i < 22 else 52.66))
    inserir(c, "2026-09", "x1", 1000, 1111.11)                # d) sem padrão
    inserir(c, "2026-09", "ok", 1000, 1000.03)                # dentro da tolerância de R$ 0,05
    r = {a.chave_fato: a for a in rodar(c, "Q-01")}
    assert set(r) == {"verbas_eventuais", "outros_descontos", "valor_fixo_26.33", "outra"}
    assert r["verbas_eventuais"].valor_envolvido == 650 and r["outros_descontos"].valor_envolvido == 80
    fixo = r["valor_fixo_26.33"]
    assert fixo.evidencia[0]["linhas"] == 29 and fixo.valor_envolvido == round(22 * 26.33 + 7 * 52.66, 2)
    assert "1x = 22 linhas" in fixo.memoria_calculo and "2x = 7 linhas" in fixo.memoria_calculo
    assert r["outra"].valor_envolvido == 111.11 and r["outra"].evidencia[0]["diferenca_positiva"] == 1
    assert all("nome" not in e for a in r.values() for e in a.evidencia)
    assert all(a.competencia == "2026-09" and a.valor_potencial == 0 for a in r.values())


@pg
def test_q01_amostra_limitada_com_total(pg_carregado):
    for i in range(30):
        inserir(pg_carregado, "2026-09", f"z{i}", 500, 400 + i * 0.37)   # diferenças todas diferentes: causa "outra"
    (a,) = rodar(pg_carregado, "Q-01")
    assert a.evidencia[0]["linhas"] == 30 and a.evidencia[0]["na_amostra"] == 20 and len(a.evidencia) == 21
    assert a.evidencia[1]["diferenca"] <= a.evidencia[2]["diferenca"]  # maiores diferenças (em módulo) primeiro


@pg
def test_q02(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "n1", 1000, -50)                    # líquido negativo
    inserir(c, "2026-09", "z1", 0, 0, situacao="ATIVO")       # bruto zero em quem recebe
    inserir(c, "2026-09", "z2", 0, 0, situacao="CEDIDO")      # esperado: excluído
    inserir(c, "2026-09", "z3", 0, 0, situacao="AFASTADO/Licença Interesse")  # excluído (normalizado)
    inserir(c, "2026-09", "z4", 0, -10, situacao="CEDIDO")    # líquido negativo vale mesmo em situação sem pagamento
    r = {a.matricula: a for a in rodar(c, "Q-02")}
    assert set(r) == {"n1", "z1", "z4"}
    assert r["n1"].valor_envolvido == 50 and r["z1"].valor_envolvido == 0 and r["z4"].valor_envolvido == 10


@pg
def test_q04(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "s1", 100, 100, situacao="")
    inserir(c, "2026-09", "c1", 100, 100, cpf="12345678901")
    inserir(c, "2026-09", "c2", 100, 100, cpf="***12345**")
    inserir(c, "2026-09", "o1", 100, 100, orgao=("0100552", "SECRETARIA DE SAUDE"))   # código com 2 nomes
    inserir(c, "2026-09", "o2", 100, 100, orgao=("0999999", "SAUDE"))                 # nome com 2 códigos
    for i, s in enumerate(["PENSAO", "PENSÃO", "PENSIONISTA", "PENSIONISTA"]):
        inserir(c, "2026-09", f"p{i}", 100, 100, situacao=s)
    r = {a.chave_fato: a for a in rodar(c, "Q-04")}
    assert r["situacao_vazia"].evidencia[0]["linhas"] == 1
    assert r["cpf_fora_padrao"].evidencia[0]["linhas"] == 2
    assert "codigo_com_varios_nomes|0100552" in r and "nome_com_varios_codigos|SAUDE" in r
    tab = r["variantes_situacao"].evidencia
    assert len(tab) == 1 and tab[0]["categoria"] == "PENSIONISTA"
    assert {v["texto_original"]: v["linhas"] for v in tab[0]["variantes"]} == {"PENSAO": 1, "PENSÃO": 1, "PENSIONISTA": 2}
    assert all(a.valor_potencial == 0 and a.valor_envolvido == 0 for a in r.values())


@pg
def test_motor_integra_novas_regras(pg_carregado):
    from modulos.varredura import motor
    inserir(pg_carregado, "2026-09", "v1", 1000, 700, verbas=300)
    inserir(pg_carregado, "2026-09", "n1", 1000, -50)
    res = motor.varrer(pg_carregado, "2026-09", regras=["Q-01", "Q-02", "Q-04"])
    assert {i["codigo"]: (i["novas"], i.get("erro")) for i in res["regras"]} == {
        "Q-01": (2, None), "Q-02": (1, None), "Q-04": (1, None)}  # n1 também diverge no Q-01; 0100552 ganhou 2º nome (Q-04)
    with postgres.conectar(pg_carregado) as conn:
        linhas = conn.execute(f'SELECT regra, valor_potencial, valor_envolvido FROM "{pg_carregado.pg_esquema}".varredura_ocorrencia '
                              "ORDER BY regra, valor_envolvido").fetchall()
    assert [(r, float(p), float(v)) for r, p, v in linhas] == [("Q-01", 0, 300), ("Q-01", 0, 1050), ("Q-02", 0, 50), ("Q-04", 0, 0)]
    assert motor.varrer(pg_carregado, "2026-09", regras=["Q-01", "Q-02", "Q-04"])["regras"][0]["novas"] == 0  # idempotente
