"""Regras de variação e componentes L-01 a L-03, I-01, I-02, H-01 e H-02 (prompt 5), com linhas sintéticas."""
import pytest

from conftest import PG_TESTE
from test_qualidade import inserir, rodar
from modulos.varredura.regras import variacao

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
REGRAS_PROMPT5 = ("L-01", "L-02", "L-03", "I-01", "I-02", "H-01", "H-02")
GRUPO = ("0999999", "ORGAO SINTETICO")


def test_componente_invalido_nao_entra_no_sql():
    assert variacao._componentes(["hora_extra"]) == ["hora_extra"]
    for ruim in (["irrf"], ["hora_extra; DROP TABLE x"]):
        with pytest.raises(ValueError):
            variacao._componentes(ruim)


def test_serie_marca_consecutivo_pelo_mes_imediatamente_anterior():
    sql = variacao.serie_vinculo("e", ["bruto"], {"base": "bruto - verbas_eventuais"})
    assert "lag(competencia) OVER w = to_char(to_date(competencia, 'YYYY-MM') - interval '1 month'" in sql
    assert "sum(bruto - verbas_eventuais) AS base" in sql and "lag(base) OVER w AS base_ant" in sql


@pg
def test_fixtures_nao_geram_alertas(pg_carregado):
    for cod in REGRAS_PROMPT5:
        assert rodar(pg_carregado, cod, ("2026-08", "2026-09")) == [], cod


@pg
def test_l01(pg_carregado):
    c = pg_carregado
    for mat, b8, b9, ev in (("sobe", 10000, 20000, 0), ("pequeno", 2000, 4000, 0), ("eventual", 10000, 30000, 20000),
                            ("desce", 20000, 5000, 0)):
        inserir(c, "2026-08", mat, b8, 0, remuneracao_basica=b8)
        inserir(c, "2026-09", mat, b9, 0, remuneracao_basica=b9 - ev, verbas=ev)
    inserir(c, "2026-07", "salto", 10000, 0)                          # sem 2026-08: não compara com mês distante
    inserir(c, "2026-09", "salto", 20000, 0)
    r = {a.matricula: a for a in rodar(c, "L-01")}
    assert set(r) == {"sobe"}                                         # pequeno: abaixo do piso; eventual: 13º/férias fora
    assert r["sobe"].valor_envolvido == 10000 and "remuneracao_basica +10000.00" in r["sobe"].memoria_calculo
    assert {a.matricula for a in rodar(c, "L-01", so_aumentos=False)} == {"sobe", "desce"}


@pg
def test_l02_grupo_comparavel_com_situacao_normalizada(pg_carregado):
    c = pg_carregado
    for i in range(30):                                               # PENSAO e PENSÃO formam um grupo só de 32
        inserir(c, "2026-09", f"g{i}", 5000 + i * 10, 0, situacao="PENSAO" if i % 2 else "PENSÃO", orgao=GRUPO)
    inserir(c, "2026-09", "alto", 50000, 0, situacao="PENSÃO", orgao=GRUPO)
    inserir(c, "2026-09", "quase", 6000, 0, situacao="PENSAO", orgao=GRUPO)
    for i in range(10):                                               # grupo pequeno: fora
        inserir(c, "2026-09", f"p{i}", 1000, 0, situacao="ATIVO", orgao=GRUPO)
    inserir(c, "2026-09", "alto_pequeno", 90000, 0, situacao="ATIVO", orgao=GRUPO)
    (a,) = rodar(c, "L-02")
    g = a.evidencia[1]
    assert a.matricula == "alto" and g["vinculos"] == 32 and g["situacao_normalizada"] == "PENSIONISTA"
    assert g["mad"] == round(g["mediana"] * 0.10, 2) > g["mad_observado"]   # grupo homogêneo: vale o piso do MAD
    assert a.valor_envolvido == round(50000 - g["limite"], 2)


@pg
def test_l03_crescimento_do_orgao_nao_explicado_pelos_vinculos(pg_carregado):
    c = pg_carregado
    for i in range(30):
        inserir(c, "2026-08", f"a{i}", 1000, 0, orgao=("0888888", "CRESCE"))
        inserir(c, "2026-09", f"a{i}", 1500, 0, orgao=("0888888", "CRESCE"))
        inserir(c, "2026-08", f"b{i}", 1000, 0, orgao=("0777777", "CONTRATOU"))
    for i in range(40):
        inserir(c, "2026-09", f"b{i}", 1000, 0, orgao=("0777777", "CONTRATOU"))   # +33% no total, média igual
    (a,) = rodar(c, "L-03")
    assert a.cod_orgao == "0888888" and a.valor_envolvido == 15000 and a.chave_fato == "0888888"


@pg
def test_i01_componente_novo_ou_fora_da_faixa(pg_carregado):
    c = pg_carregado
    hist = ["2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08"]
    for comp in hist:
        inserir(c, comp, "novo", 8000, 0)
        inserir(c, comp, "faixa", 8000, 0, valor_funcao=1000)
        inserir(c, comp, "perto", 8000, 0, valor_funcao=1000)
    for comp in hist[-2:]:
        inserir(c, comp, "curto", 8000, 0)                            # só 2 meses de histórico
    inserir(c, "2026-09", "novo", 12000, 0, hora_extra=4000)
    inserir(c, "2026-09", "faixa", 12000, 0, valor_funcao=5000)
    inserir(c, "2026-09", "perto", 10500, 0, valor_funcao=3500)       # +2.500 sobre a média: abaixo do piso
    inserir(c, "2026-09", "curto", 12000, 0, hora_extra=4000)
    r = {a.matricula: a for a in rodar(c, "I-01")}
    assert set(r) == {"novo", "faixa"}
    assert "primeira vez em 6 competências" in r["novo"].descricao and r["novo"].componente == "hora_extra"
    assert r["faixa"].evidencia[1]["media"] == 1000 and r["faixa"].valor_envolvido == 5000


@pg
def test_i02_crescimento_de_componente_no_governo(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-08", "he", 1000, 0, hora_extra=1000)
    inserir(c, "2026-09", "he", 900000, 0, hora_extra=900000)
    r = {a.chave_fato: a for a in rodar(c, "I-02")}
    assert "hora_extra" in r and r["hora_extra"].evidencia[1]["linhas"] >= 1
    assert all(a.competencia == "2026-09" and a.valor_potencial == 0 for a in r.values())


@pg
def test_h01(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "alto", 6000, 0, remuneracao_basica=1000, verbas_judiciais=5000)
    inserir(c, "2026-09", "ok", 3500, 0, remuneracao_basica=1000, verbas_judiciais=2500)
    inserir(c, "2026-09", "sem_basica", 5000, 0, verbas_judiciais=5000)
    (a,) = rodar(c, "H-01")
    assert (a.matricula, a.componente, a.valor_envolvido) == ("alto", "verbas_judiciais", 5000)


@pg
def test_h02_repeticao_e_parcela_continuada(pg_carregado):
    c = pg_carregado
    for comp in ("2026-07", "2026-08", "2026-09"):
        inserir(c, comp, "rep", 700, 0, verbas_judiciais=700)
        inserir(c, comp, "centavo", 700, 0, verbas_judiciais=700 + (0.01 if comp == "2026-08" else 0))
    for comp in ("2026-06", "2026-07", "2026-08", "2026-09"):
        inserir(c, comp, "continua", 900, 0, verbas_judiciais=900)    # 4 meses seguidos: parcela continuada
    r = rodar(c, "H-02", ("2026-08", "2026-09"))
    assert [(a.matricula, a.competencia, a.valor_potencial) for a in r] == [("rep", "2026-08", 700), ("rep", "2026-09", 700)]
    assert r[0].evidencia[0]["inicio_sequencia"] == "2026-07"        # a primeira (2026-07) não conta
    assert [a.matricula for a in rodar(c, "H-02", ("2026-08", "2026-09"), sequencia_maxima=12)] == ["continua", "rep"] * 2


@pg
def test_h01_e_h02_mesmo_fato_fica_o_h02(pg_carregado):
    from modulos.varredura import motor
    from test_motor import _q
    c = pg_carregado
    for comp in ("2026-08", "2026-09"):
        inserir(c, comp, "dup", 6000, 0, remuneracao_basica=1000, verbas_judiciais=5000)
    res = motor.varrer(c, "2026-08", "2026-09", regras=["H-01", "H-02"])
    assert res["absorvidos_por_sobreposicao"] == 1
    linhas = {r: (comps, float(p), float(v), ev) for r, comps, p, v, ev in _q(
        c, "SELECT regra, competencia_final, valor_potencial, valor_envolvido, evidencia FROM {e}.varredura_ocorrencia")}
    assert linhas["H-02"][:3] == ("2026-09", 5000, 0)                 # H-02 (prioridade 8) fica com o potencial
    assert [x["regra"] for x in linhas["H-02"][3] if x.get("tipo") == "regra_sobreposta"] == ["H-01"]
    assert linhas["H-01"][:3] == ("2026-08", 0, 5000)                 # 2026-08 só o H-01 aponta (1ª da sequência)
