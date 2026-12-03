"""Regras de teto B-01, B-02 e B-03 (prompt 4), com linhas sintéticas sobre as fixtures."""
import pytest

from conftest import PG_TESTE
from test_qualidade import inserir, rodar
from modulos.varredura.regras import teto

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
TETO = 46366.19
OUTRO = ("0100652", "SECRETARIA DE ESTADO DE EDUCACAO")


def arquivo_teto(tmp_path, monkeypatch, texto):
    p = tmp_path / "teto.toml"
    p.write_text(texto, encoding="utf-8")
    monkeypatch.setattr(teto, "PADRAO_TETO", p)
    return p


# ------------------------------------------------------------------ arquivo de teto

def test_arquivo_padrao_valido_e_marcado_a_validar():
    tetos, orgaos = teto.carregar_tetos()
    geral = [t for t in tetos if t.categoria == "geral"]
    assert geral and all(t.a_validar for t in tetos) and geral[0].valor == TETO
    assert teto.tabela_tetos(tetos, ["2022-01", "2026-09"])[0][1].valor == TETO


def test_vigencias_sobrepostas_e_falta_de_teto(tmp_path, monkeypatch):
    arquivo_teto(tmp_path, monkeypatch, """
[[teto]]
categoria = "geral"
valor = 100
vigencia_inicio = "2026-01"
vigencia_fim = "2026-06"
a_validar = true
[[teto]]
categoria = "geral"
valor = 200
vigencia_inicio = "2026-06"
a_validar = true
""")
    with pytest.raises(ValueError, match="sobrepostas"):
        teto.carregar_tetos()
    with pytest.raises(ValueError, match="sem teto"):
        teto.tabela_tetos([teto.Teto("geral", 1.0, "2026-01", "2026-06", True, "")], ["2026-07"])


def test_componente_fora_do_teto_so_aceita_provento():
    assert teto._base_sql(["beneficios"]) == "bruto - teto_redutor - beneficios"
    for ruim in (["irrf"], ["bruto; DROP TABLE x"]):
        with pytest.raises(ValueError):
            teto._base_sql(ruim)


# ------------------------------------------------------------------ regras (PostgreSQL)

@pg
def test_fixtures_nao_geram_achados_de_teto(pg_carregado):
    for cod in ("B-01", "B-02", "B-03"):
        assert rodar(pg_carregado, cod, ("2026-08", "2026-09")) == [], cod


@pg
def test_b01_casos(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "abaixo", 40000, 30000)
    inserir(c, "2026-09", "redutor_ok", 60000, 30000, teto_redutor=round(60000 - TETO, 2))
    inserir(c, "2026-09", "sem_redutor", 50000, 30000)
    inserir(c, "2026-09", "eventual", 50000, 30000, verbas=10000)       # 13º/férias fora do teto: base 40 mil
    r = {a.matricula: a for a in rodar(c, "B-01")}
    assert set(r) == {"sem_redutor"}
    a = r["sem_redutor"]
    assert a.valor_potencial == round(50000 - TETO, 2) and a.componente == "teto_redutor"
    assert a.evidencia[0]["teto"]["a_validar"] is True and "nome" not in a.evidencia[0]
    assert "excedente = 50000.00 - 46366.19" in a.memoria_calculo


@pg
def test_b02_soma_vinculos_sem_repetir_o_b01(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "x1", 30000, 0, pessoa="px")
    inserir(c, "2026-09", "x2", 25000, 0, pessoa="px", orgao=OUTRO)    # dois órgãos: risco de homônimo
    inserir(c, "2026-09", "y1", 50000, 0, pessoa="py")                 # já passa sozinho: B-01 cobre 3.633,81
    inserir(c, "2026-09", "y2", 10000, 0, pessoa="py")
    inserir(c, "2026-09", "z1", 50000, 0, pessoa="pz")                 # todo o excesso já está no B-01
    inserir(c, "2026-09", "z2", 0.01, 0, pessoa="pz")
    inserir(c, "2026-09", "w1", 20000, 0, pessoa="pw")                 # soma abaixo do teto
    inserir(c, "2026-09", "w2", 20000, 0, pessoa="pw")
    r = {a.chave_pessoa: a for a in rodar(c, "B-02")}
    assert set(r) == {"px", "py"}
    assert r["px"].valor_potencial == round(55000 - TETO, 2)
    assert r["py"].valor_potencial == round(60000 - TETO - (50000 - TETO), 2) == 10000
    vinc = [e for e in r["px"].evidencia if "matricula" in e]
    assert [v["orgao_diferente"] for v in vinc] == [False, True] and "homônimo" in r["px"].descricao
    assert r["px"].evidencia[-1]["tipo"] == "limitacao" and "py" not in r["px"].descricao
    b01 = {a.chave_pessoa: a.valor_potencial for a in rodar(c, "B-01")}
    assert round(b01["py"] + r["py"].valor_potencial, 2) == round(60000 - TETO, 2)  # B-01 + B-02 = excesso real, sem duplicar


@pg
def test_b03_redutor_some_e_varia(pg_carregado):
    c = pg_carregado
    red = round(60000 - TETO, 2)
    inserir(c, "2026-08", "some", 60000, 0, teto_redutor=red)
    inserir(c, "2026-09", "some", 60500, 0)                              # bruto parecido, redutor zerado
    inserir(c, "2026-08", "varia", 40000, 0, teto_redutor=1000)
    inserir(c, "2026-09", "varia", 40000, 0, teto_redutor=500)           # -50%
    inserir(c, "2026-08", "estavel", 40000, 0, teto_redutor=1000)
    inserir(c, "2026-09", "estavel", 40000, 0, teto_redutor=900)         # -10%: dentro do limite
    inserir(c, "2026-08", "bruto_mudou", 60000, 0, teto_redutor=red)
    inserir(c, "2026-09", "bruto_mudou", 30000, 0)                       # bruto caiu 50%: não é comparável
    r = {a.matricula: a for a in rodar(c, "B-03", ("2026-09",))}         # 2026-08 entra só como mês anterior
    assert set(r) == {"some", "varia"}
    assert r["some"].valor_envolvido == red and r["varia"].valor_envolvido == 500
    assert [e["competencia"] for e in r["some"].evidencia] == ["2026-08", "2026-09"]


@pg
def test_b01_e_b03_mesmo_fato_viram_uma_ocorrencia(pg_carregado):
    from modulos.varredura import motor
    from test_motor import _q
    c = pg_carregado
    inserir(c, "2026-08", "some", 60000, 0, teto_redutor=round(60000 - TETO, 2))
    inserir(c, "2026-09", "some", 60000, 0)
    res = motor.varrer(c, "2026-08", "2026-09", regras=["B-01", "B-03"])
    assert res["absorvidos_por_sobreposicao"] == 1
    linhas = _q(c, "SELECT regra, valor_potencial, valor_envolvido, evidencia FROM {e}.varredura_ocorrencia")
    assert len(linhas) == 1
    regra, pot, env, evid = linhas[0]
    assert (regra, float(pot), float(env)) == ("B-01", round(60000 - TETO, 2), 0)
    assert [x["regra"] for x in evid if x.get("tipo") == "regra_sobreposta"] == ["B-03"]


@pg
def test_mudanca_de_vigencia_e_categoria_sem_teto(pg_carregado, tmp_path, monkeypatch):
    arquivo_teto(tmp_path, monkeypatch, """
[[teto]]
categoria = "geral"
valor = 40000
vigencia_inicio = "2022-01"
vigencia_fim = "2026-08"
a_validar = true
[[teto]]
categoria = "geral"
valor = 45000
vigencia_inicio = "2026-09"
a_validar = true
[orgaos]
"0999999" = "estatal_independente"
""")
    c = pg_carregado
    for comp in ("2026-08", "2026-09"):
        inserir(c, comp, "v", 42000, 0)
        inserir(c, comp, "estatal", 90000, 0, orgao=("0999999", "ESTATAL"))   # categoria sem teto: fora da regra
    r = rodar(c, "B-01", ("2026-08", "2026-09"))
    assert [(a.competencia, a.matricula, a.valor_potencial) for a in r] == [("2026-08", "v", 2000)]  # 2026-09: teto 45 mil


@pg
def test_comando_teto_observado(pg_carregado, capsys):
    import main
    inserir(pg_carregado, "2026-09", "r1", 50000, 0, teto_redutor=round(50000 - 41845.49, 2))
    inserir(pg_carregado, "2026-09", "r2", 52000, 0, teto_redutor=round(52000 - 41845.49, 2))
    assert main.principal(["varredura", "teto-observado", "--competencia", "2026-09"]) == 0
    out = capsys.readouterr().out
    assert "41.845,49" in out and "90.25%" in out and "2 linhas com teto_redutor" in out
