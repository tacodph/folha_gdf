"""Fluxo de decisão humana (prompt 9): transições, contraditório, valor validado, trilha imutável, rotas de escrita."""
import secrets
from datetime import date, datetime, timedelta

import psycopg
import pytest
from psycopg import sql

from conftest import PG_TESTE
from modulos.varredura import fluxo, motor
from modulos.varredura.regra import Achado
from test_motor import _q, regras_falsas  # noqa: F401 (fixture)

pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
HOJE = date(2026, 12, 1)


def test_dias_uteis_com_feriado():
    sexta = datetime(2026, 12, 18, 10)
    assert motor.somar_dias_uteis(sexta, 5, set()).date() == date(2026, 12, 25)
    assert motor.somar_dias_uteis(sexta, 5, {date(2026, 12, 25)}).date() == date(2026, 12, 28)


def test_transicoes_fixas():
    assert fluxo.TRANSICOES == {"aberta": {"em_analise", "descartada"}, "em_analise": {"notificado", "confirmada", "descartada"},
                                "notificado": {"confirmada", "descartada"}, "confirmada": {"regularizada"}}


def _a(mat, comp, pot=0.0, env=0.0):
    return Achado(chave_fato=f"o1|{mat}", competencia=comp, descricao=f"achado {mat}", cod_orgao="o1", matricula=mat,
                  evidencia=[{"competencia": comp}], memoria_calculo="m", valor_potencial=pot, valor_envolvido=env)


@pytest.fixture
def ocs(pg_carregado, regras_falsas):
    """B-01 histórica (2026-08) e prévia (2026-09, a competência corrente), L-01 histórica só com valor envolvido."""
    regras_falsas(B_01=lambda: [_a("hist", "2026-08", 1000), _a("prev", "2026-09", 500)],
                  L_01=lambda: [_a("env", "2026-08", env=300)])
    motor.varrer(pg_carregado, "2026-08", "2026-09")
    ids = {m: i for m, i in _q(pg_carregado, "SELECT matricula, id FROM {e}.varredura_ocorrencia")}
    return pg_carregado, ids


def _conn(cfg):
    from nucleo import postgres
    return postgres.conectar(cfg), postgres.identificador(cfg.pg_esquema)


def _status(cfg, id_):
    return _q(cfg, "SELECT status FROM {e}.varredura_ocorrencia WHERE id = %s", [id_])[0][0]


@pg
def test_transicoes_validas_e_invalidas(ocs):
    cfg, ids = ocs
    conn, e = _conn(cfg)
    with conn:
        for status, trecho in (("confirmada", "aberta → confirmada não permitida"), ("regularizada", "descartada, em_analise")):
            with pytest.raises(fluxo.ErroFluxo, match=trecho):
                fluxo.decidir(conn, e, ids["prev"], status, "auditora", "nota")
        for ator, nota, trecho in (("", "n", "ator"), ("a", " ", "nota")):
            with pytest.raises(fluxo.ErroFluxo, match=trecho):
                fluxo.decidir(conn, e, ids["prev"], "em_analise", ator, nota)
        with pytest.raises(fluxo.NaoEncontrada):
            fluxo.decidir(conn, e, 999999, "em_analise", "a", "n")
        fluxo.decidir(conn, e, ids["prev"], "em_analise", "auditora", "triagem")
        r = fluxo.decidir(conn, e, ids["prev"], "confirmada", "auditora", "pagamento seria indevido", valor_validado=500, hoje=HOJE)
        assert r["natureza"] == "previa"                              # competência corrente: não exige contraditório
        fluxo.decidir(conn, e, ids["prev"], "regularizada", "folha", "lançamento corrigido")
        with pytest.raises(fluxo.ErroFluxo, match="estado final"):
            fluxo.decidir(conn, e, ids["prev"], "descartada", "auditora", "n")
        fluxo.decidir(conn, e, ids["env"], "descartada", "auditora", "explicado por 13º")
        with pytest.raises(fluxo.ErroFluxo, match="nenhuma"):
            fluxo.decidir(conn, e, ids["env"], "em_analise", "auditora", "reabrir")
    ev = _q(cfg, "SELECT ator, acao, detalhe FROM {e}.varredura_evento WHERE ocorrencia_id = %s AND acao = 'decisao' ORDER BY id", [ids["prev"]])
    assert [(a, d["de"], d["para"]) for a, _, d in ev] == [("auditora", "aberta", "em_analise"), ("auditora", "em_analise", "confirmada"),
                                                           ("folha", "confirmada", "regularizada")]
    assert ev[1][2]["valor_validado"] == 500 and ev[0][2]["nota"] == "triagem"
    assert _q(cfg, "SELECT status, decisor, valor_validado, natureza FROM {e}.varredura_ocorrencia WHERE id = %s",
              [ids["prev"]])[0] == ("regularizada", "folha", 500, "previa")


@pg
def test_contraditorio_obrigatorio(ocs):
    cfg, ids = ocs
    h = ids["hist"]
    conn, e = _conn(cfg)
    with conn:
        fluxo.decidir(conn, e, h, "em_analise", "auditora", "triagem")
        with pytest.raises(fluxo.ErroFluxo, match="Contraditório obrigatório"):
            fluxo.decidir(conn, e, h, "confirmada", "auditora", "n", valor_validado=100, hoje=HOJE)
        with pytest.raises(fluxo.ErroFluxo, match="exige prazo_manifestacao"):
            fluxo.decidir(conn, e, h, "notificado", "auditora", "n", hoje=HOJE)
        with pytest.raises(fluxo.ErroFluxo, match="pelo menos 10 dias"):
            fluxo.decidir(conn, e, h, "notificado", "auditora", "n", prazo_manifestacao=HOJE + timedelta(days=9), hoje=HOJE)
        prazo = HOJE + timedelta(days=10)
        fluxo.decidir(conn, e, h, "notificado", "auditora", "ofício 12/2026", prazo_manifestacao=prazo, hoje=HOJE)
        with pytest.raises(fluxo.ErroFluxo, match="anexe a manifestação"):
            fluxo.decidir(conn, e, h, "confirmada", "auditora", "n", valor_validado=100, hoje=HOJE)
        with pytest.raises(fluxo.ErroFluxo, match="depois do prazo"):
            fluxo.manifestar(conn, e, h, "auditora", "n", ausente=True, hoje=prazo)
        with pytest.raises(fluxo.ErroFluxo, match="um dos dois"):
            fluxo.manifestar(conn, e, h, "auditora", "n", texto="x", ausente=True, hoje=prazo)
        fluxo.manifestar(conn, e, h, "protocolo", "sem resposta", ausente=True, hoje=prazo + timedelta(days=1))
        r = fluxo.decidir(conn, e, h, "confirmada", "auditora", "mantido", valor_validado=800, hoje=prazo + timedelta(days=1))
        assert r["natureza"] == "historica"
        fluxo.decidir(conn, e, h, "regularizada", "folha", "reposição em 3 parcelas")
        # regra fora da lista de contraditório (L-01, só valor envolvido): confirma direto, valor validado 0
        fluxo.decidir(conn, e, ids["env"], "em_analise", "auditora", "n")
        with pytest.raises(fluxo.ErroFluxo, match=r"entre 0 e o valor potencial da ocorrência \(R\$ 0.00\)"):
            fluxo.decidir(conn, e, ids["env"], "confirmada", "auditora", "n", valor_validado=1, hoje=HOJE)
        fluxo.decidir(conn, e, ids["env"], "confirmada", "auditora", "n", valor_validado=0, hoje=HOJE)
    acoes = [a for (a,) in _q(cfg, "SELECT acao FROM {e}.varredura_evento WHERE ocorrencia_id = %s ORDER BY id", [h])]
    assert acoes == ["gerada", "decisao", "decisao", "manifestacao", "decisao", "decisao"]
    from nucleo import postgres
    from modulos.varredura import relatorio as rel
    c = postgres.abrir_leitura(cfg)
    with c.conn:
        t = rel.resumo(c, "2026-08")["totais"]
    assert (float(t["recuperado"]), float(t["evitado"])) == (800, 0)


@pg
def test_valor_validado_fora_da_faixa_e_atomicidade(ocs):
    cfg, ids = ocs
    p = ids["prev"]
    conn, e = _conn(cfg)
    with conn:
        fluxo.decidir(conn, e, p, "em_analise", "auditora", "n")
        for v in (500.01, -1):
            with pytest.raises(fluxo.ErroFluxo, match="entre 0 e o valor potencial"):
                fluxo.decidir(conn, e, p, "confirmada", "auditora", "n", valor_validado=v, hoje=HOJE)
        with pytest.raises(fluxo.ErroFluxo, match="exige valor_validado"):
            fluxo.decidir(conn, e, p, "confirmada", "auditora", "n", hoje=HOJE)
        with pytest.raises(fluxo.ErroFluxo, match="só é informado na confirmação"):
            fluxo.decidir(conn, e, p, "descartada", "auditora", "n", valor_validado=10)
    assert _status(cfg, p) == "em_analise"                            # decisão rejeitada não muda nada nem grava evento
    assert _q(cfg, "SELECT count(*) FROM {e}.varredura_evento WHERE ocorrencia_id = %s", [p])[0][0] == 2


@pg
def test_trilha_imutavel_e_trava_contra_decisao_simultanea(ocs):
    cfg, ids = ocs
    for sql in ("UPDATE {e}.varredura_evento SET ator = 'x'", "DELETE FROM {e}.varredura_evento"):
        with pytest.raises(psycopg.errors.RaiseException, match="somente inserção"):
            _q(cfg, sql)
    a, e = _conn(cfg)
    b, _ = _conn(cfg)
    with a, b:
        a.execute(f'SELECT id FROM "{e}".varredura_ocorrencia WHERE id = %s FOR UPDATE', [ids["prev"]])   # outra decisão em curso
        b.execute("SET lock_timeout = '300ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            fluxo.decidir(b, e, ids["prev"], "em_analise", "auditora", "n")
    assert _status(cfg, ids["prev"]) == "aberta"


@pg
def test_vencidas(ocs, capsys):
    import main
    cfg, ids = ocs
    assert main.principal(["varredura", "vencidas"]) == 0 and "Nenhuma" in capsys.readouterr().out
    _q(cfg, "UPDATE {e}.varredura_ocorrencia SET prazo_triagem = now() - interval '1 day' WHERE id = %s", [ids["env"]])
    _q(cfg, "UPDATE {e}.varredura_ocorrencia SET status = 'notificado', prazo_manifestacao = current_date - 1 WHERE id = %s", [ids["hist"]])
    main.principal(["varredura", "vencidas"])
    saida = capsys.readouterr().out
    assert "2 ocorrência(s)" in saida and "triagem" in saida and "manifestacao" in saida
    linha = next(l for l in saida.splitlines() if l.strip().startswith(str(ids["hist"])))
    assert "B-01" in linha and "hist" in linha


@pg
def test_rotas_de_escrita(ocs, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    from nucleo import postgres
    cfg, ids = ocs
    monkeypatch.setenv("FOLHA_MODULOS", "dados_abertos,consulta,varredura")
    corpo = {"status": "em_analise", "ator": "auditora", "nota": "triagem"}
    cli = TestClient(main.criar_app())
    r = cli.post(f"/varredura/ocorrencias/{ids['prev']}/decisao", json=corpo)
    assert r.status_code == 403 and "desligadas" in r.json()["detail"]               # desligada por padrão
    assert cli.get(f"/varredura/ocorrencias/{ids['prev']}/eventos").json()[0]["acao"] == "gerada"
    monkeypatch.setenv("FOLHA_VARREDURA_ESCRITA", "1")
    assert TestClient(main.criar_app()).post(f"/varredura/ocorrencias/{ids['prev']}/decisao", json=corpo).status_code == 503
    monkeypatch.setenv("FOLHA_PG_USUARIO_ESCRITA", cfg.pg_usuario)
    monkeypatch.setenv("FOLHA_PG_SENHA_ESCRITA", "x")
    r = TestClient(main.criar_app()).post(f"/varredura/ocorrencias/{ids['prev']}/decisao", json=corpo)
    assert r.status_code == 503 and "diferente" in r.json()["detail"]
    # usuário de escrita de verdade, só com permissão nas tabelas varredura_* (modelo de sql/varredura_usuario_escrita.sql)
    papel, senha, e = f"teste_escrita_{secrets.token_hex(4)}", secrets.token_urlsafe(16), cfg.pg_esquema
    with postgres.conectar(cfg, autocommit=True) as adm:
        adm.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(papel), sql.Literal(senha)))
        adm.execute(f'GRANT USAGE ON SCHEMA "{e}" TO {papel}')
        adm.execute(f'GRANT SELECT ON "{e}".varredura_ocorrencia, "{e}".varredura_evento, "{e}".varredura_execucao TO {papel}')
        adm.execute(f'GRANT UPDATE (status, decisor, valor_validado, natureza, prazo_manifestacao, manifestacao, manifestacao_em, '
                    f'manifestacao_ausente, atualizada_em) ON "{e}".varredura_ocorrencia TO {papel}')
        adm.execute(f'GRANT INSERT ON "{e}".varredura_evento TO {papel}')
        adm.execute(f'GRANT USAGE ON SEQUENCE "{e}".varredura_evento_id_seq TO {papel}')
    try:
        monkeypatch.setenv("FOLHA_PG_USUARIO_ESCRITA", papel)
        monkeypatch.setenv("FOLHA_PG_SENHA_ESCRITA", senha)
        cli = TestClient(main.criar_app())
        r = cli.post(f"/varredura/ocorrencias/{ids['prev']}/decisao", json=corpo)
        assert r.status_code == 200 and r.json()["para"] == "em_analise"
        r = cli.post(f"/varredura/ocorrencias/{ids['prev']}/decisao", json={**corpo, "status": "regularizada"})
        assert r.status_code == 409 and "não permitida" in r.json()["detail"]
        assert cli.post("/varredura/ocorrencias/999999/decisao", json=corpo).status_code == 404
        assert cli.post(f"/varredura/ocorrencias/{ids['prev']}/decisao", json={**corpo, "status": "suspensa"}).status_code == 422
        r = cli.post(f"/varredura/ocorrencias/{ids['prev']}/decisao",
                     json={**corpo, "status": "confirmada", "valor_validado": 500, "nota": "indevido"})
        assert r.status_code == 200 and r.json()["natureza"] == "previa"
        ev = cli.get(f"/varredura/ocorrencias/{ids['prev']}/eventos").json()
        assert [x["acao"] for x in ev] == ["gerada", "decisao", "decisao"] and ev[-1]["ator"] == "auditora"
        import dataclasses
        escrita = dataclasses.replace(cfg, pg_usuario=papel, pg_senha=senha)
        with postgres.conectar(escrita) as w:                                         # não toca na origem
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                w.execute(f'UPDATE "{e}".remuneracao SET bruto = 0')
    finally:
        with postgres.conectar(cfg, autocommit=True) as adm:
            adm.execute(f"DROP OWNED BY {papel}")
            adm.execute(f"DROP ROLE {papel}")
