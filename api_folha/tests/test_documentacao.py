"""LEIAME do módulo gerado a partir do catálogo (prompt 10)."""
from modulos.varredura import catalogo, documentacao


def test_leiame_em_dia_com_o_catalogo():
    assert documentacao.documentar(verificar=True), "LEIAME desatualizado: rode python main.py varredura documentar"


def test_tabelas_geradas_cobrem_o_catalogo():
    cat = catalogo.carregar()
    tabela = documentacao.catalogo_md()
    assert all(f"| {c} | {r.nome} | {r.versao} |" in tabela for c, r in cat.items())
    params = documentacao.parametros_md()
    a_validar = [(c, n) for c, r in cat.items() for n, p in r.parametros.items() if p["a_validar"]]
    assert all(f"| {c} | `{n}` |" in params for c, n in a_validar) and "| teto | `geral`" in params


def test_marcador_ausente_falha():
    import pytest
    with pytest.raises(ValueError, match="marcadores"):
        documentacao.atualizar("sem marcadores")
