"""API contra um esquema temporário no PostgreSQL (FOLHA_PG_TESTE=1); sem isso os testes com `cliente` são ignorados."""
import pytest

from conftest import PG_TESTE


def test_api_exige_destino_postgres(cfg):
    import main
    with pytest.raises(RuntimeError, match="FOLHA_DESTINO=postgres"):
        main.criar_app()


@pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")
def test_esquema_ausente_responde_503(cfg, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setenv("FOLHA_DESTINO", "postgres")
    monkeypatch.setenv("FOLHA_PG_ESQUEMA", "teste_inexistente_x")
    r = TestClient(main.criar_app()).get("/competencias")
    assert r.status_code == 503 and "pg-criar" in r.json()["detail"]


def test_saude_e_modulos(cliente):
    assert cliente.get("/saude").json() == {"status": "ok"}
    nomes = [m["nome"] for m in cliente.get("/modulos").json()]
    assert nomes == ["dados_abertos", "consulta"]


def test_competencias_e_orgaos(cliente):
    comps = cliente.get("/competencias").json()
    assert [c["competencia"] for c in comps] == ["2026-08", "2026-09"]
    assert comps[1]["vinculos"] == 21 and comps[1]["pessoas"] == 20
    orgs = cliente.get("/orgaos").json()  # padrão: última competência
    assert len(orgs) == 2


def test_remuneracoes_filtros_e_paginacao(cliente):
    r = cliente.get("/remuneracoes", params={"cargo": "professor"}).json()
    assert r["total"] == 1 and r["itens"][0]["matricula"] == "09990001"
    r = cliente.get("/remuneracoes", params={"limite": 5, "pagina": 2}).json()
    assert r["total"] == 21 and len(r["itens"]) == 5
    assert cliente.get("/remuneracoes", params={"competencia": "2026-13"}).status_code == 422


def test_explique_contracheque(cliente):
    d = cliente.get("/remuneracoes/2026-09/0100190/01182303").json()
    comp = {x["componente"]: x for x in d["composicao"]}
    assert comp["verbas_eventuais"]["valor"] == 5701.51
    assert comp["verbas_eventuais"]["valor_anterior"] == 0
    assert d["competencia_anterior"] == "2026-08"
    assert cliente.get("/remuneracoes/2026-09/0100190/00000000").status_code == 404


def test_historico_e_vinculos(cliente):
    h = cliente.get("/servidores/01182303/historico").json()
    assert [x["competencia"] for x in h] == ["2026-08", "2026-09"]
    assert h[1]["variacao_bruto"] == 5701.51
    chave = cliente.get("/remuneracoes", params={"cargo": "professor"}).json()["itens"][0]["chave_pessoa"]
    v = cliente.get(f"/pessoas/{chave}/vinculos").json()
    assert v["vinculos"] == 2


def test_rotas_do_modulo_dados_abertos(cliente):
    assert len(cliente.get("/dados-abertos/cargas").json()) == 2
    q = cliente.get("/dados-abertos/qualidade", params={"competencia": "2026-09"}).json()
    assert {x["verificacao"] for x in q} >= {"liquido_negativo", "matricula_duplicada"}
