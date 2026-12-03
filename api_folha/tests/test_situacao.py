"""Regras de função, situação e vínculos E-01, E-02, J-01 e D-01 (prompt 6), com linhas sintéticas."""
import pytest

from conftest import PG_TESTE
from test_qualidade import inserir, rodar
from modulos.varredura import catalogo, motor

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
REGRAS_PROMPT6 = ("E-01", "E-02", "J-01", "D-01")


def test_criticidade_do_achado_so_rebaixa():
    from modulos.varredura import risco
    pesos, cat = catalogo.pontuacao(), catalogo.carregar()
    assert risco.criticidade(90, pesos, "producao", None, "baixa")[0] == "baixa"            # E-01 (b)
    assert risco.criticidade(90, pesos, "producao", cat["D-01"].criticidade_maxima)[0] == "baixa"
    assert risco.criticidade(40, pesos, "producao", None, "alta")[0] == "media"             # teto nunca sobe


def test_d01_texto_da_regra():
    d01 = catalogo.carregar()["D-01"]
    assert "opção ou comprovação de compatibilidade" in d01.solucao_padrao and "caso concreto" in d01.solucao_padrao
    assert "homônimos" in d01.descricao


@pg
def test_fixtures_nao_geram_alertas(pg_carregado):
    for cod in ("E-01", "E-02", "J-01"):
        assert rodar(pg_carregado, cod, ("2026-08", "2026-09")) == [], cod
    # a fixture tem de propósito uma pessoa com dois vínculos (0100552 e 0100190): verdadeiro positivo da D-01
    d01 = rodar(pg_carregado, "D-01", ("2026-08", "2026-09"))
    assert [(a.competencia, a.cod_orgao, a.evidencia[1]["cod_orgao"]) for a in d01] == [
        ("2026-08", "0100190", "0100552"), ("2026-09", "0100190", "0100552")]


@pg
def test_e01(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "vazia", 3000, 0, valor_funcao=2000)                              # (a) sem função
    inserir(c, "2026-09", "texto", 3000, 0, funcao="S/Nível Função", valor_funcao=1500)     # (a) texto de "sem função"
    inserir(c, "2026-09", "conselho", 3000, 0, comissao_conselheiro=800)                    # (a) comissão sem função
    inserir(c, "2026-09", "chefe", 3000, 0, funcao="CHEFE", valor_funcao=1000)             # ok: função com valor
    inserir(c, "2026-09", "sem_valor", 3000, 0, funcao="GERENTE")                          # (b) informativo
    inserir(c, "2026-09", "conselheiro", 3000, 0, funcao="CONSELHEIRO", comissao_conselheiro=500)  # ok: comissão explica
    r = {a.chave_fato: a for a in rodar(c, "E-01")}
    assert set(r) == {"sem_funcao|0100552|vazia|valor_funcao", "sem_funcao|0100552|texto|valor_funcao",
                      "sem_funcao|0100552|conselho|comissao_conselheiro", "funcao_sem_valor|0100552|sem_valor"}
    assert r["sem_funcao|0100552|vazia|valor_funcao"].valor_potencial == 2000
    b = r["funcao_sem_valor|0100552|sem_valor"]
    assert (b.valor_potencial, b.valor_envolvido, b.criticidade_maxima, b.componente) == (0, 0, "baixa", None)


@pg
def test_e02(pg_carregado):
    c = pg_carregado
    for comp in ("2026-08", "2026-09"):
        inserir(c, comp, "apo", 6000, 0, situacao="APOSENTADO", funcao="CHEFE", valor_funcao=1000)
    inserir(c, "2026-09", "apo", 300, 0, situacao="APOSENTADO", hora_extra=300)            # linha repetida: soma no vínculo
    inserir(c, "2026-09", "pen", 3000, 0, situacao="PENSÃO", funcao="CHEFE", valor_funcao=500)
    inserir(c, "2026-09", "trab", 3000, 0, situacao="TRABALHANDO", hora_extra=900)         # não é inativo
    inserir(c, "2026-09", "ativo", 3000, 0, hora_extra=900)
    inserir(c, "2026-09", "apo_ok", 3000, 0, situacao="APOSENTADO")
    r = {a.chave_fato: a for a in rodar(c, "E-02")}
    assert set(r) == {"0100552|apo|valor_funcao", "0100552|apo|hora_extra", "0100552|pen|valor_funcao"}
    apo = r["0100552|apo|valor_funcao"]
    assert apo.valor_potencial == 1000 and apo.evidencia[0]["meses_com_mesmo_valor"] == 2
    pen = r["0100552|pen|valor_funcao"]
    assert pen.evidencia[0]["situacao_normalizada"] == "PENSIONISTA" and "situação original 'PENSÃO'" in pen.memoria_calculo
    assert {a.matricula for a in rodar(c, "E-02", situacoes_excluidas=["PENSAO"])} == {"apo"}


@pg
def test_j01(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-08", "cai", 10000, 0, situacao="APOSENTADO")
    inserir(c, "2026-09", "cai", 6000, 0, situacao="APOSENTADO")                           # -40%
    inserir(c, "2026-08", "decimo", 10000, 0, situacao="PENSAO")
    inserir(c, "2026-09", "decimo", 18000, 0, situacao="PENSÃO", verbas=8000)              # 13º em verbas eventuais
    inserir(c, "2026-08", "aposentou", 10000, 0, situacao="ATIVO")
    inserir(c, "2026-09", "aposentou", 5000, 0, situacao="APOSENTADO")                     # mudou de situação: fora
    inserir(c, "2026-08", "pouco", 10000, 0, situacao="APOSENTADO")
    inserir(c, "2026-09", "pouco", 12000, 0, situacao="APOSENTADO")                        # +20%
    inserir(c, "2026-07", "salto", 10000, 0, situacao="APOSENTADO")
    inserir(c, "2026-09", "salto", 20000, 0, situacao="APOSENTADO")                        # sem 2026-08
    (a,) = rodar(c, "J-01")
    assert (a.matricula, a.valor_envolvido, a.componente) == ("cai", 4000, "bruto") and "-40" in a.descricao
    assert rodar(c, "J-01", competencias_reajuste=["2026-09"]) == []


@pg
def test_d01(pg_carregado):
    c = pg_carregado
    inserir(c, "2026-09", "x1", 5000, 0, pessoa="px", orgao=("0100552", "SAUDE"))
    inserir(c, "2026-09", "x2", 3000, 0, pessoa="px", orgao=("0100652", "EDUCACAO"), situacao="PENSÃO")
    for i in range(3):
        inserir(c, "2026-09", f"y{i}", 1000 + i, 0, pessoa="py")
    inserir(c, "2026-09", "z1", 5000, 0, pessoa="pz")
    inserir(c, "2026-09", "z2", 0, 0, pessoa="pz")                                         # vínculo sem pagamento
    r = {a.chave_fato: a for a in rodar(c, "D-01") if a.chave_fato in ("px", "py", "pz")}   # sem a pessoa da fixture
    assert set(r) == {"px", "py"}
    x, y = r["px"], r["py"]
    assert x.matricula == "x1" and x.valor_potencial == x.valor_envolvido == 0 and x.criticidade_maxima == "baixa"
    assert [v["matricula"] for v in x.evidencia[:2]] == ["x1", "x2"] and x.evidencia[2]["situacoes"] == ["ATIVO", "PENSIONISTA"]
    assert x.evidencia[-1]["tipo"] == "limitacao" and all("nome" not in e for e in x.evidencia)
    assert y.descricao.startswith("DESTAQUE") and y.evidencia[3]["tipo"] == "destaque"
    assert not x.descricao.startswith("DESTAQUE")


@pg
def test_consolidacao_no_motor(pg_carregado):
    from test_motor import _q
    c = pg_carregado
    for comp in ("2026-08", "2026-09"):
        inserir(c, comp, "apo", 6000, 0, situacao="APOSENTADO", valor_funcao=1000)          # E-01 (a) e E-02: mesmo fato
        inserir(c, comp, "a1", 5000, 0, pessoa="pa")
        inserir(c, comp, "a2", 5000, 0, pessoa="pa", orgao=("0100652", "EDUCACAO"))
    inserir(c, "2026-09", "ger", 3000, 0, funcao="GERENTE")                                # E-01 (b)
    res = motor.varrer(c, "2026-08", "2026-09", regras=list(REGRAS_PROMPT6))
    assert res["absorvidos_por_sobreposicao"] == 2                                          # E-01 (a) nos dois meses
    linhas = {(r, ch.split("|")[1]): (crit, meses, float(p), ev) for r, ch, crit, meses, p, ev in _q(
        c, "SELECT regra, chave, criticidade, meses, valor_potencial, evidencia FROM {e}.varredura_ocorrencia")}
    crit, meses, pot, ev = linhas[("E-02", "0100552")]
    assert (crit, meses, pot) == ("media", 2, 2000)                                         # Alta em sombra vira Média
    assert [x["regra"] for x in ev if x.get("tipo") == "regra_sobreposta"] == ["E-01", "E-01"]
    assert not any(r == "E-01" and k == "sem_funcao" for r, k in linhas)                    # potencial não soma duas vezes
    assert linhas[("E-01", "funcao_sem_valor")][:3] == ("baixa", 1, 0)
    assert linhas[("D-01", "pa")][:3] == ("baixa", 2, 0)                                    # uma ocorrência, dois meses
