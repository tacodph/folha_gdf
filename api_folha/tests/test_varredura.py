"""Módulo varredura, prompt 1: catálogo, tabelas, trilha imutável e rota de regras."""
import psycopg
import pytest

from conftest import PG_TESTE
from modulos.varredura import catalogo, tabelas

CODIGOS = ["Q-01", "Q-02", "Q-03", "Q-04", "B-01", "B-02", "B-03", "L-01", "L-02", "L-03",
           "I-01", "I-02", "H-01", "H-02", "E-01", "E-02", "J-01", "D-01"]
pg = pytest.mark.skipif(not PG_TESTE, reason="defina FOLHA_PG_TESTE=1 para testar no PostgreSQL")

REGRA_OK = """
[regra.X-01]
nome = "n"
versao = "1.0.0"
grupo = "g"
trilhas = ["AUD-001"]
descricao = "d"
evidencia_minima = "e"
solucao_padrao = "s"
responsavel = "r"
prioridade = 1
criticidade_padrao = "baixa"
tipo_de_valor = "nenhum"
"""


def test_catalogo_real_valido():
    cat = catalogo.carregar()
    assert list(cat) == CODIGOS
    q01, b01, d01 = cat["Q-01"], cat["B-01"], cat["D-01"]
    assert q01.solucao_padrao == "Reconciliar com a Folha a regra de cálculo do líquido e corrigir a origem ou o layout de extração"
    assert q01.responsavel == "Folha / TI" and q01.tipo_de_valor == "envolvido" and q01.parametro("tolerancia") == 0.05
    assert b01.trilhas == ["AUD-011", "AUD-017"] and b01.responsavel == "Folha / Central de Teto" and b01.tipo_de_valor == "potencial"
    assert d01.tipo_de_valor == "nenhum" and d01.criticidade_padrao == "baixa"
    assert [c for c, r in cat.items() if r.tipo_de_valor == "potencial"] == ["Q-03", "B-01", "B-02", "H-02", "E-01", "E-02"]


@pytest.mark.parametrize("texto, trecho", [
    (REGRA_OK.replace('responsavel = "r"\n', ""), "falta o campo 'responsavel'"),
    (REGRA_OK.replace('"nenhum"', '"talvez"'), "tipo_de_valor"),
    (REGRA_OK.replace('"baixa"', '"urgente"'), "criticidade_padrao"),
    (REGRA_OK.replace("prioridade = 1", "prioridade = 11"), "prioridade"),
    (REGRA_OK + 'parametros = { x = { valor = 1 } }\n', "a_validar"),
    (REGRA_OK + 'campo_errado = 1\n', "campo desconhecido"),
    (REGRA_OK.replace("X-01", "x1"), "código fora do padrão"),
    (REGRA_OK + REGRA_OK, "repetido"),
    ("", "nenhuma regra"),
])
def test_catalogo_invalido_falha_com_mensagem(tmp_path, texto, trecho):
    arq = tmp_path / "c.toml"
    arq.write_text(texto, encoding="utf-8")
    with pytest.raises(catalogo.CatalogoInvalido, match=trecho):
        catalogo.carregar(arq)


def test_catalogo_minimo_carrega(tmp_path):
    arq = tmp_path / "c.toml"
    arq.write_text(REGRA_OK, encoding="utf-8")
    assert catalogo.carregar(arq)["X-01"].parametros == {}


@pytest.fixture
def pg_varredura(pg_carregado):
    import main
    assert main.principal(["varredura", "criar"]) == 0
    assert main.principal(["varredura", "criar"]) == 0  # idempotente
    return pg_carregado


@pg
def test_tabelas_criadas_e_regras_em_sombra(pg_varredura):
    from nucleo import postgres
    c = postgres.abrir_leitura(pg_varredura)
    with c.conn:
        assert tabelas.existem(c)
        assert tabelas.modos(c) == {codigo: "sombra" for codigo in CODIGOS}
        indices = {r["indexname"] for r in c.linhas("SELECT indexname FROM pg_indexes WHERE schemaname = %s", [c.e])}
        assert {"ix_vocor_comp_crit", "ix_vocor_orgao_status", "ix_vocor_regra_status", "ix_vocor_matricula"} <= indices


@pg
@pytest.mark.parametrize("sql", ["UPDATE {e}.varredura_evento SET ator = 'outro'",
                                 "DELETE FROM {e}.varredura_evento",
                                 "TRUNCATE {e}.varredura_evento"])
def test_evento_e_somente_insercao(pg_varredura, sql):
    from nucleo import postgres
    e = pg_varredura.pg_esquema
    with postgres.conectar(pg_varredura) as conn:
        conn.execute(f"INSERT INTO {e}.varredura_evento(ator, acao) VALUES ('teste', 'gerada')")
        conn.commit()
        with pytest.raises(psycopg.errors.RaiseException, match="somente inserção"):
            conn.execute(sql.format(e=e))
        conn.rollback()
        assert conn.execute(f"SELECT count(*) FROM {e}.varredura_evento").fetchone()[0] == 1


@pg
def test_rota_regras(pg_varredura, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setenv("FOLHA_MODULOS", "dados_abertos,consulta,varredura")
    r = TestClient(main.criar_app()).get("/varredura/regras").json()
    assert [x["codigo"] for x in r] == CODIGOS
    assert {x["modo"] for x in r} == {"sombra"}
    assert r[0]["parametros"]["tolerancia"] == {"valor": 0.05, "a_validar": True,
                                                "descricao": "R$ por linha aceitos como arredondamento da origem"}


@pg
def test_comandos_regras_e_estado(pg_varredura, capsys):
    import main
    assert main.principal(["varredura", "regras"]) == 0
    saida = capsys.readouterr().out
    assert "Q-01" in saida and "D-01" in saida and "18 regras" in saida
    assert main.principal(["varredura", "estado"]) == 0
    assert "Execuções: nenhuma" in capsys.readouterr().out


def test_regras_sem_banco_mostra_catalogo(cfg, capsys, monkeypatch):
    import main
    from nucleo import postgres

    def sem_banco(cfg):
        raise psycopg.OperationalError("conexão recusada")
    monkeypatch.setattr(postgres, "abrir_leitura", sem_banco)
    assert main.principal(["varredura", "regras"]) == 0
    assert "sem acesso ao banco" in capsys.readouterr().out
