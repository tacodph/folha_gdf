"""Motor da varredura (prompt 2): consolidação, sobreposição entre regras, idempotência, decisão humana e erro isolado."""
import pytest

from conftest import PG_TESTE
from modulos.varredura import motor
from modulos.varredura.regra import Achado

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")


def achado(comp, potencial=0.0, envolvido=0.0, matricula="m1", componente=None, trilhas=("AUD-X",)):
    return Achado(chave_fato=f"o1|{matricula}", competencia=comp, descricao=f"achado {comp}", cod_orgao="o1",
                  matricula=matricula, evidencia=[{"competencia": comp, "matricula": matricula, "valor": potencial}],
                  memoria_calculo=f"cálculo {comp}", valor_potencial=potencial, valor_envolvido=envolvido,
                  trilhas=list(trilhas), componente=componente)


class Falsa:
    """Regra de teste: devolve os achados de `fn()` (ou levanta a exceção)."""
    def __init__(self, codigo, fn):
        from modulos.varredura import catalogo
        self.codigo, self.fn, self.versao = codigo, fn, catalogo.carregar()[codigo].versao

    def achados(self, c, competencias, parametros):
        return self.fn()


# ------------------------------------------------------------------ funções puras

def test_consolidar_varias_competencias_sem_repetir():
    ocs = motor.consolidar("Q-03", [achado("2026-09", 50), achado("2026-08", 100), achado("2026-08", 100),
                                    achado("2026-08", 30, matricula="m2")])
    assert len(ocs) == 2
    t = motor.totais(ocs["Q-03|o1|m1"]["comps"])
    assert (t["meses"], t["competencia_inicial"], t["competencia_final"]) == (2, "2026-08", "2026-09")
    assert t["valor_potencial"] == 150  # 2026-08 aparece duas vezes e conta uma
    assert t["valor_mensal"] == 50 and t["memoria_calculo"].startswith("[2026-08]")


def test_sobrepor_mesmo_fato_fica_so_a_regra_principal():
    a = {"Q-03": [achado("2026-09", 100, componente="bruto", trilhas=["AUD-079..088"])],
         "B-01": [achado("2026-09", 100, componente="bruto", trilhas=["AUD-011"])],
         "L-01": [achado("2026-09", 0, 70, componente="hora_extra")]}  # outro componente: não sobrepõe
    assert motor.sobrepor(a, {"Q-03": 6, "B-01": 9, "L-01": 4}) == 1
    assert a["Q-03"] == [] and len(a["B-01"]) == 1 and len(a["L-01"]) == 1
    principal = a["B-01"][0]
    assert principal.trilhas == ["AUD-011", "AUD-079..088"]
    assert principal.evidencia[-1]["tipo"] == "regra_sobreposta" and principal.evidencia[-1]["regra"] == "Q-03"


def test_dias_uteis_pula_fim_de_semana():
    from datetime import datetime
    sexta = datetime(2026, 11, 27, 10)
    assert motor.somar_dias_uteis(sexta, 1).day == 30  # segunda
    assert motor.somar_dias_uteis(sexta, 6).day == 7   # segunda seguinte (dezembro)


def test_regra_desconhecida_falha(cfg):
    with pytest.raises(ValueError, match="Z-99"):
        motor.varrer(cfg, "2026-09", regras=["Z-99"])


# ------------------------------------------------------------------ PostgreSQL

def _q(cfg, sql, p=None):
    from nucleo import postgres
    with postgres.conectar(cfg) as conn:
        cur = conn.execute(sql.format(e=cfg.pg_esquema), p or [])
        r = cur.fetchall() if cur.description else None
        conn.commit()
        return r


@pytest.fixture
def regras_falsas(monkeypatch):
    def usar(**fns):
        monkeypatch.setattr(motor, "REGRAS", {c.replace("_", "-"): Falsa(c.replace("_", "-"), f) for c, f in fns.items()})
    return usar


@pg
def test_duas_regras_mesmo_fato_uma_ocorrencia_sem_somar_valor(pg_carregado, regras_falsas):
    regras_falsas(Q_03=lambda: [achado("2026-09", 100, componente="bruto")],
                  B_01=lambda: [achado("2026-09", 100, componente="bruto", trilhas=["AUD-011"])])
    r = motor.varrer(pg_carregado, "2026-09")
    assert r["absorvidos_por_sobreposicao"] == 1
    linhas = _q(pg_carregado, "SELECT regra, valor_potencial, trilhas, evidencia FROM {e}.varredura_ocorrencia")
    assert len(linhas) == 1
    regra, potencial, trilhas, evidencia = linhas[0]
    assert regra == "B-01" and float(potencial) == 100  # B-01 (prioridade 9) é a principal; Q-03 (6) vira evidência
    assert set(trilhas) == {"AUD-011", "AUD-X"}
    assert [x["regra"] for x in evidencia if x.get("tipo") == "regra_sobreposta"] == ["Q-03"]


@pg
def test_idempotente_e_atualiza_aberta(pg_carregado, regras_falsas):
    valor = {"v": 100}
    regras_falsas(Q_03=lambda: [achado("2026-08", valor["v"]), achado("2026-09", 40)])
    r1 = motor.varrer(pg_carregado, "2026-08", "2026-09")
    r2 = motor.varrer(pg_carregado, "2026-08", "2026-09")
    assert (r1["regras"][0]["novas"], r2["regras"][0]["novas"], r2["regras"][0]["atualizadas"]) == (1, 0, 0)
    assert _q(pg_carregado, "SELECT count(*) FROM {e}.varredura_ocorrencia")[0][0] == 1
    assert _q(pg_carregado, "SELECT count(*) FROM {e}.varredura_evento")[0][0] == 1  # só o 'gerada'
    valor["v"] = 200
    assert motor.varrer(pg_carregado, "2026-08", "2026-09")["regras"][0]["atualizadas"] == 1
    (pot, meses, status), = _q(pg_carregado, "SELECT valor_potencial, meses, status FROM {e}.varredura_ocorrencia")
    assert (float(pot), meses, status) == (240, 2, "aberta")
    assert [a for (a,) in _q(pg_carregado, "SELECT acao FROM {e}.varredura_evento ORDER BY id")] == ["gerada", "atualizada"]


@pg
def test_nao_sobrescreve_decisao_humana(pg_carregado, regras_falsas):
    achados = [achado("2026-08", 100)]
    regras_falsas(Q_03=lambda: achados)
    motor.varrer(pg_carregado, "2026-08")
    _q(pg_carregado, "UPDATE {e}.varredura_ocorrencia SET status = 'confirmada', valor_validado = 100, decisor = 'auditor'")
    achados[:] = [achado("2026-08", 999), achado("2026-09", 50)]  # valor mudou na competência já decidida + competência nova
    r = motor.varrer(pg_carregado, "2026-08", "2026-09")
    assert r["regras"][0]["atualizadas"] == 1
    (pot, meses, fim, status, det), = _q(pg_carregado, "SELECT valor_potencial, meses, competencia_final, status, "
                                                       "detalhe_competencias FROM {e}.varredura_ocorrencia")
    assert (float(pot), meses, fim, status) == (100, 2, "2026-09", "confirmada")
    assert det["2026-08"]["valor_potencial"] == 100 and det["2026-09"]["valor_potencial"] == 50
    (acao, detalhe), = _q(pg_carregado, "SELECT acao, detalhe FROM {e}.varredura_evento WHERE acao <> 'gerada'")
    assert acao == "novas_competencias" and list(detalhe["competencias"]) == ["2026-09"]
    assert motor.varrer(pg_carregado, "2026-08", "2026-09")["regras"][0]["atualizadas"] == 0  # nada novo: nada muda


@pg
def test_erro_de_uma_regra_nao_derruba_as_outras(pg_carregado, regras_falsas):
    def quebra():
        raise ZeroDivisionError("divisão por zero")
    regras_falsas(Q_03=quebra, B_01=lambda: [achado("2026-09", 10)])
    r = motor.varrer(pg_carregado, "2026-09")
    info = {i["codigo"]: i for i in r["regras"]}
    assert "ZeroDivisionError" in info["Q-03"]["erro"] and info["B-01"]["novas"] == 1
    (estado, erro), = _q(pg_carregado, "SELECT estado, erro FROM {e}.varredura_execucao")
    assert estado == "concluida" and erro.startswith("Q-03: ZeroDivisionError")


@pg
def test_q03_ponta_a_ponta(pg_carregado, capsys):
    import main
    # Duplica a linha da matrícula 01182303 nas duas competências do esquema temporário.
    _q(pg_carregado, "INSERT INTO {e}.remuneracao SELECT * FROM {e}.remuneracao WHERE matricula = '01182303'")
    (b08,), (b09,) = _q(pg_carregado, "SELECT bruto FROM {e}.remuneracao WHERE matricula = '01182303' "
                                      "GROUP BY competencia, bruto ORDER BY competencia")
    assert main.principal(["varredura", "executar", "--desde", "2026-08", "--ate", "2026-09", "--regra", "q-03"]) == 0
    assert "Q-03" in capsys.readouterr().out
    (regra, meses, pot, crit, fatores, evid, solucao, prazo), = _q(
        pg_carregado, "SELECT regra, meses, valor_potencial, criticidade, fatores_pontuacao, evidencia, solucao, prazo_triagem "
                      "FROM {e}.varredura_ocorrencia")
    assert (regra, meses) == ("Q-03", 2) and float(pot) == float(b08 + b09)
    assert crit == fatores["classe_pela_nota"] == "media" and 35 <= float(fatores["nota"]) < 55       # pontuação do prompt 7
    assert fatores["fatores"]["meses"]["contados"] == 2 and fatores["modo"] == "sombra"
    assert solucao.startswith("Eliminar duplicidade") and prazo is not None
    assert len(evid) == 4 and all("nome" not in x for x in evid)
    assert _q(pg_carregado, "SELECT count(*) FROM {e}.remuneracao")[0][0] == 44  # motor não altera a origem


@pg
def test_fato_que_sumiu_na_reexecucao_e_superado(pg_carregado, regras_falsas):
    achados = [achado("2026-08", 100), achado("2026-09", 100), achado("2026-09", 30, matricula="m2")]
    regras_falsas(Q_03=lambda: achados)
    motor.varrer(pg_carregado, "2026-08", "2026-09")
    achados[:] = [achado("2026-09", 100)]                 # regra recalibrada: m1 só em 2026-09, m2 sumiu
    motor.varrer(pg_carregado, "2026-08", "2026-09")
    r = {ch: (st, m, float(p)) for ch, st, m, p in _q(pg_carregado, "SELECT chave, status, meses, valor_potencial FROM {e}.varredura_ocorrencia")}
    assert r == {"Q-03|o1|m1": ("aberta", 1, 100), "Q-03|o1|m2": ("superada", 1, 30)}
    (det,), = _q(pg_carregado, "SELECT detalhe FROM {e}.varredura_evento WHERE acao = 'superada'")
    assert det["competencias_removidas"] == ["2026-09"]
    motor.varrer(pg_carregado, "2026-09")                  # janela menor: m1 fica como está
    assert _q(pg_carregado, "SELECT count(*) FROM {e}.varredura_evento")[0][0] == 4   # 2 geradas, 1 atualizada, 1 superada


def test_ordem_das_linhas_nao_muda_a_ocorrencia():
    a = achado("2026-09", 100, componente="bruto")
    b = achado("2026-09", 100, componente="bruto")
    b.evidencia = [{"competencia": "2026-09", "matricula": "m1", "cargo": "outro cargo"}]   # linha repetida (Q-03)
    ida, volta = motor.consolidar("B-01", motor.ordenar([a, b])), motor.consolidar("B-01", motor.ordenar([b, a]))
    assert ida == volta and len(ida["B-01|o1|m1"]["comps"]["2026-09"]["evidencia"]) == 2
