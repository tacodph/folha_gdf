from nucleo import modulos, util


def test_numero_br():
    assert util.numero_br(",00") == 0.0
    assert util.numero_br("1.234,56") == 1234.56
    assert util.numero_br("  ") == 0.0
    assert util.numero_br("-10,5") == -10.5


def test_normalizar_cabecalho():
    assert util.normalizar_cabecalho("CÓDIGO DO ÓRGÃO") == "CODIGO_DO_ORGAO"
    assert util.normalizar_cabecalho("SEG. SOCIAL") == "SEG_SOCIAL"


def test_modulos_descobertos_e_carregaveis():
    nomes = modulos.disponiveis()
    assert {"dados_abertos", "consulta", "sigrh"} <= set(nomes)
    for m in modulos.carregar(nomes):
        assert m.nome in nomes
