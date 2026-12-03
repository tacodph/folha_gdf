"""Pontuação, criticidade, modo sombra, calibração, promoção manual e amostra de controle (prompt 7)."""
import pytest

from conftest import PG_TESTE
from modulos.varredura import catalogo, motor, risco
from modulos.varredura.regra import Achado
from test_motor import _q, regras_falsas  # noqa: F401 (fixture)

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
PESOS = catalogo.pontuacao()


# ------------------------------------------------------------------ pontuação (entradas fixas)

def test_nota_critica_com_todos_os_fatores():
    nota, f = risco.pontuar(risco.Entrada(prioridade=9, valor_potencial=60000, meses=3, reincidente=True,
                                          regras_sobrepostas=["Q-03", "B-03", "B-03"], confirmadas=2, descartadas=1), PESOS)
    # 22,5 (prioridade 9) + 20 (R$ 20 mil/mês) + 9 (3 meses) + 10 (reincidência) + 7 (2 regras) + 7,5 (sem histórico)
    assert nota == 76.0 and risco.classe(nota, PESOS["classes"]) == "critica"
    assert f["valor"] == {"tipo": "potencial", "valor_mensal_medio": 20000, "pontos_faixa": 20, "multiplicador": 1.0, "pontos": 20}
    assert f["outras_regras"]["regras"] == ["B-03", "Q-03"] and not f["confiabilidade"]["com_historico"]


def test_valor_envolvido_vale_metade_da_faixa():
    nota, f = risco.pontuar(risco.Entrada(prioridade=4, valor_envolvido=12000), PESOS)
    assert f["valor"]["pontos"] == 7.5                              # faixa de R$ 5 mil = 15 × 0,5
    assert nota == 10 + 7.5 + 3 + 7.5 == 28 and risco.classe(nota, PESOS["classes"]) == "baixa"


def test_confiabilidade_historica_e_meses_limitados():
    nota, f = risco.pontuar(risco.Entrada(prioridade=8, valor_potencial=48000, meses=8, confirmadas=18, descartadas=2), PESOS)
    # 20 + 15 (R$ 6 mil/mês) + 18 (8 meses contam 6) + 13,5 (precisão 90% × 15)
    assert f["meses"]["contados"] == 6 and f["confiabilidade"]["precisao"] == 0.9
    assert nota == 66.5 and risco.classe(nota, PESOS["classes"]) == "alta"
    ruim, _ = risco.pontuar(risco.Entrada(prioridade=8, valor_potencial=48000, meses=8, confirmadas=2, descartadas=18), PESOS)
    assert ruim == 54.5 and risco.classe(ruim, PESOS["classes"]) == "media"   # regra que erra muito perde nota


def test_nota_limitada_a_100():
    nota, _ = risco.pontuar(risco.Entrada(prioridade=10, valor_potencial=10**7, meses=12, reincidente=True,
                                          regras_sobrepostas=["A-01", "B-01", "C-01"], confirmadas=20), PESOS)
    assert nota == 100


@pytest.mark.parametrize("nota, classe", [(75, "critica"), (74.99, "alta"), (55, "alta"), (35, "media"), (34.99, "baixa"), (0, "baixa")])
def test_limites_das_classes(nota, classe):
    assert risco.classe(nota, PESOS["classes"]) == classe


def test_sombra_rebaixa_e_registra_a_classe_original():
    assert risco.criticidade(80, PESOS, "sombra") == ("media", {"classe_pela_nota": "critica", "rebaixada_por_sombra": True,
                                                                  "criticidade": "media"})
    assert risco.criticidade(60, PESOS, "producao")[0] == "alta"
    assert risco.criticidade(20, PESOS, "sombra")[1]["rebaixada_por_sombra"] is False
    crit, reg = risco.criticidade(80, PESOS, "producao", "media", None)           # teto da regra (ex.: L-03)
    assert crit == "media" and reg["limitada_a"] == "media"
    assert risco.criticidade(40, PESOS, "producao", None, "alta")[0] == "media"   # teto nunca sobe


def test_pontuacao_invalida_no_catalogo(tmp_path):
    texto = catalogo.PADRAO.read_text(encoding="utf-8").replace("classes = { critica = 75, alta = 55, media = 35 }",
                                                                 "classes = { critica = 50, alta = 55, media = 35 }")
    arq = tmp_path / "c.toml"
    arq.write_text(texto, encoding="utf-8")
    with pytest.raises(catalogo.CatalogoInvalido, match="critica > alta > media"):
        catalogo.pontuacao(arq)


# ------------------------------------------------------------------ PostgreSQL: motor e calibração

def _achado(mat, comp="2026-09", pot=0.0, env=0.0, fato=None):
    return Achado(chave_fato=fato or f"o1|{mat}", competencia=comp, descricao="d", cod_orgao="o1", matricula=mat,
                  evidencia=[{"competencia": comp, "matricula": mat}], memoria_calculo="m", valor_potencial=pot, valor_envolvido=env)


@pg
def test_motor_grava_nota_fatores_e_sombra(pg_carregado, regras_falsas):
    regras_falsas(B_01=lambda: [_achado("m1", pot=200000)])
    motor.varrer(pg_carregado, "2026-09")
    (nota, crit, f), = _q(pg_carregado, "SELECT pontuacao, criticidade, fatores_pontuacao FROM {e}.varredura_ocorrencia")
    # 22,5 + 25 + 3 + 7,5 = 58: Alta pela nota, Média por estar em sombra
    assert float(nota) == 58 and crit == "media"
    assert f["classe_pela_nota"] == "alta" and f["rebaixada_por_sombra"] and f["modo"] == "sombra"
    assert set(f["fatores"]) == {"base", "valor", "meses", "reincidencia", "outras_regras", "confiabilidade"}
    _q(pg_carregado, "UPDATE {e}.varredura_regra_estado SET modo = 'producao' WHERE codigo = 'B-01'")
    regras_falsas(B_01=lambda: [_achado("m1", pot=200000), _achado("m1", "2026-08", pot=200000)])
    motor.varrer(pg_carregado, "2026-08", "2026-09")
    (nota, crit, f), = _q(pg_carregado, "SELECT pontuacao, criticidade, fatores_pontuacao FROM {e}.varredura_ocorrencia")
    assert float(nota) == 61 and crit == "alta" and not f["rebaixada_por_sombra"]   # +3 do 2º mês; R$ 200 mil/mês ainda


@pg
def test_reincidencia_e_teto_da_regra(pg_carregado, regras_falsas):
    regras_falsas(I_01=lambda: [_achado("m1", env=500, fato="o1|m1|hora_extra")])
    motor.varrer(pg_carregado, "2026-09")
    regras_falsas(I_01=lambda: [_achado("m1", env=500, fato="o1|m1|hora_extra"), _achado("m1", env=500, fato="o1|m1|valor_funcao")],
                  D_01=lambda: [_achado("m9", fato="pessoa")])
    motor.varrer(pg_carregado, "2026-09")
    r = {ch: (f["fatores"]["reincidencia"]["reincidente"], crit) for ch, f, crit in _q(
        pg_carregado, "SELECT chave, fatores_pontuacao, criticidade FROM {e}.varredura_ocorrencia")}
    assert r["I-01|o1|m1|hora_extra"][0] is False and r["I-01|o1|m1|valor_funcao"][0] is True
    assert r["D-01|pessoa"][1] == "baixa"


@pg
def test_reincidencia_nao_conta_ocorrencia_da_mesma_execucao(pg_carregado, regras_falsas):
    regras_falsas(I_01=lambda: [_achado("m1", env=500, fato="o1|m1|hora_extra"), _achado("m1", env=500, fato="o1|m1|valor_funcao")])
    motor.varrer(pg_carregado, "2026-09")
    r = motor.varrer(pg_carregado, "2026-09")                          # reprocessar não pode virar reincidência
    assert r["regras"][0]["atualizadas"] == 0
    assert {f["fatores"]["reincidencia"]["reincidente"] for (f,) in _q(
        pg_carregado, "SELECT fatores_pontuacao FROM {e}.varredura_ocorrencia")} == {False}


def _decidir(cfg, confirmadas, descartadas):
    _q(cfg, "UPDATE {e}.varredura_ocorrencia SET status = 'aberta'")
    _q(cfg, "UPDATE {e}.varredura_ocorrencia SET status = 'confirmada' WHERE id IN (SELECT id FROM {e}.varredura_ocorrencia ORDER BY id LIMIT %s)",
       [confirmadas])
    _q(cfg, "UPDATE {e}.varredura_ocorrencia SET status = 'descartada' WHERE id IN (SELECT id FROM {e}.varredura_ocorrencia "
            "WHERE status = 'aberta' ORDER BY id LIMIT %s)", [descartadas])


@pg
def test_calibrar_promover_rebaixar_e_amostra(pg_carregado, regras_falsas, monkeypatch, capsys):
    import main
    regras_falsas(Q_03=lambda: [_achado(f"m{i}", pot=100) for i in range(25)])
    motor.varrer(pg_carregado, "2026-09")
    _decidir(pg_carregado, 15, 4)                                     # 19 decisões: falta uma
    monkeypatch.setattr("builtins.input", lambda _: "Q-03")
    assert main.principal(["varredura", "promover", "Q-03"]) == 2
    assert "falta 1 decisão" in capsys.readouterr().out
    _decidir(pg_carregado, 15, 6)                                     # 21 decisões, precisão 71%
    main.principal(["varredura", "calibrar"])
    saida = capsys.readouterr().out
    assert "Q-03" in saida and "precisão 71% < 80%" in saida
    _decidir(pg_carregado, 17, 3)                                     # 20 decisões, precisão 85%: apta
    main.principal(["varredura", "calibrar"])
    linha = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("Q-03"))
    assert linha.split()[2:7] == ["25", "17", "3", "5", "85.0%"] and linha.endswith("SIM")
    monkeypatch.setattr("builtins.input", lambda _: "q-01")          # confirmação errada: nada muda
    assert main.principal(["varredura", "promover", "Q-03"]) == 2
    assert _q(pg_carregado, "SELECT modo FROM {e}.varredura_regra_estado WHERE codigo = 'Q-03'")[0][0] == "sombra"
    monkeypatch.setattr("builtins.input", lambda _: "q-03")
    assert main.principal(["varredura", "promover", "q-03", "--ator", "auditora", "--motivo", "20 decisões"]) == 0
    assert _q(pg_carregado, "SELECT modo, confirmadas, descartadas FROM {e}.varredura_regra_estado WHERE codigo = 'Q-03'")[0] == ("producao", 17, 3)
    assert main.principal(["varredura", "rebaixar", "Q-03", "--ator", "auditora"]) == 0
    eventos = _q(pg_carregado, "SELECT ocorrencia_id, ator, acao, detalhe FROM {e}.varredura_evento WHERE acao LIKE 'regra_%%' ORDER BY id")
    assert [(o, a, ac) for o, a, ac, _ in eventos] == [(None, "auditora", "regra_promovida"), (None, "auditora", "regra_rebaixada")]
    assert eventos[0][3]["precisao"] == 0.85 and eventos[0][3]["motivo"] == "20 decisões"
    # amostra de descartadas: mesma semente, mesma amostra, e cada sorteio fica na trilha
    capsys.readouterr()
    main.principal(["varredura", "amostra", "--regra", "Q-03", "--n", "2", "--semente", "7"])
    a1 = capsys.readouterr().out
    main.principal(["varredura", "amostra", "--regra", "Q-03", "--n", "2", "--semente", "7"])
    assert capsys.readouterr().out == a1 and "2 ocorrência(s) descartada(s)" in a1
    assert _q(pg_carregado, "SELECT count(*) FROM {e}.varredura_evento WHERE acao = 'amostra_controle'")[0][0] == 4
    ids = {i for (i,) in _q(pg_carregado, "SELECT ocorrencia_id FROM {e}.varredura_evento WHERE acao = 'amostra_controle'")}
    assert ids <= {i for (i,) in _q(pg_carregado, "SELECT id FROM {e}.varredura_ocorrencia WHERE status = 'descartada'")}


@pg
def test_ocorrencia_aberta_e_repontuada_quando_o_modo_muda(pg_carregado, regras_falsas):
    regras_falsas(B_01=lambda: [_achado("m1", pot=200000)])
    motor.varrer(pg_carregado, "2026-09")
    _q(pg_carregado, "UPDATE {e}.varredura_regra_estado SET modo = 'producao' WHERE codigo = 'B-01'")
    r = motor.varrer(pg_carregado, "2026-09")                         # mesmo fato, regra promovida
    assert r["regras"][0]["atualizadas"] == 1
    assert _q(pg_carregado, "SELECT criticidade, modo FROM {e}.varredura_ocorrencia")[0] == ("alta", "producao")
    criada, tri, dec = _q(pg_carregado, "SELECT criada_em, prazo_triagem, prazo_decisao FROM {e}.varredura_ocorrencia")[0]
    assert (tri, dec) == (motor.somar_dias_uteis(criada, 3), motor.somar_dias_uteis(criada, 10))   # prazos da Alta
    (det,), = _q(pg_carregado, "SELECT detalhe FROM {e}.varredura_evento WHERE acao = 'repontuada'")
    assert det["de"] == {"pontuacao": 58, "criticidade": "media", "modo": "sombra"} and det["para"]["criticidade"] == "alta"
    assert motor.varrer(pg_carregado, "2026-09")["regras"][0]["atualizadas"] == 0   # de novo: nada muda
