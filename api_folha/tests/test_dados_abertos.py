import json

import pytest

from nucleo import banco
from modulos.dados_abertos import carga, fonte, leitor
from conftest import FIXTURES


def test_cabecalho_real_mapeado():
    caminho = FIXTURES / "remuneracao_2026-09.csv"
    cod = leitor.detectar_codificacao(caminho)
    assert cod == "latin-1"
    cols = leitor.ler_cabecalho(caminho, cod)
    assert cols[0] == "nome" and cols[-1] == "liquido" and len(cols) == 27


def test_coluna_desconhecida_falha(tmp_path):
    arq = tmp_path / "x.csv"
    arq.write_text("NOME;COLUNA NOVA\nA;B\n", encoding="latin-1")
    with pytest.raises(leitor.FormatoInvalido):
        leitor.ler_cabecalho(arq, "latin-1")


def test_carga_conciliada_e_qualidade(carregado):
    with banco.sessao(carregado.banco, somente_leitura=True) as c:
        cargas = banco.linhas(c, "SELECT * FROM carga ORDER BY id")
        assert [k["conciliada"] for k in cargas] == [True, True]
        assert cargas[1]["linhas_carregadas"] == 21
        q = {r["verificacao"]: r["quantidade"] for r in banco.linhas(
            c, "SELECT * FROM dados_abertos_qualidade WHERE carga_id = ?", [cargas[1]["id"]])}
        assert q["bruto_diferente_soma_proventos"] == 0
        assert q["liquido_diferente_bruto_menos_descontos"] == 0
        # valores com vírgula decimal convertidos corretamente
        v = c.execute("SELECT verbas_eventuais FROM remuneracao WHERE competencia='2026-09' AND matricula='01182303'").fetchone()[0]
        assert float(v) == 5701.51


def test_recarga_substitui_anterior(carregado):
    with banco.sessao(carregado.banco) as c:
        carga.carregar_arquivo(c, FIXTURES / "remuneracao_2026-09.csv", "2026-09", "v2")
        assert c.execute("SELECT COUNT(*) FROM remuneracao WHERE competencia='2026-09'").fetchone()[0] == 21
        ativas = c.execute("SELECT COUNT(*) FROM carga WHERE referencia='2026-09' AND ativa").fetchone()[0]
        assert ativas == 1


def test_competencia_errada_nao_concilia(carregado):
    with banco.sessao(carregado.banco) as c:
        r = carga.carregar_arquivo(c, FIXTURES / "remuneracao_2026-09.csv", "2026-07")
        assert not r["conciliada"]
        assert c.execute("SELECT COUNT(*) FROM remuneracao WHERE competencia='2026-07'").fetchone()[0] == 0


def test_metadados_do_portal():
    meta = {"resourceDetails": [
        {"name": "Dicionário de Dados", "format": "HTML", "id": "a", "downloadUrl": "/x"},
        {"name": "2026-09 - Remuneração dos Servidores", "format": "CSV", "id": "b",
         "lastModified": "2026-11-27T16:02:42Z", "downloadUrl": "/o/dados-abertos/v1.0/datasets/s/resources/b/download"},
        {"name": "2022-01 - Remuneração dos Servidores", "format": "CSV", "id": "c", "lastModified": "x", "downloadUrl": "/y"},
    ]}
    rs = fonte.interpretar_metadados(meta)
    assert [r.competencia for r in rs] == ["2022-01", "2026-09"]
    assert rs[1].url.startswith("https://dados.df.gov.br/o/dados-abertos/")
