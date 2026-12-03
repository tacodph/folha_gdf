"""SQL gerado pela carga no MySQL (carga_mysql.py). Não há MySQL nos testes: confere o texto e os totais."""
import pytest

import carga_mysql
from conftest import FIXTURES

CSV = FIXTURES / "ponta_a_ponta" / "remuneracao_2026-09.csv"


def test_sql_carga_gera_transacao_conciliacao_e_qualidade():
    gerador, origem = carga_mysql.sql_carga(CSV, "2026-09", "v1")
    sql = "".join(gerador)
    assert sql.startswith("SET NAMES utf8mb4;") and sql.rstrip().endswith("SELECT @id, @ok, @n, @b, @l;")
    assert sql.count("(@id, 'dados_abertos', '2026-09', ") == origem["linhas"]
    assert f"SET @ok = (@n = {origem['linhas']} AND ABS(@b - {origem['bruto']:.2f}) < 0.01" in sql and "AND 0 = 0);" in sql
    assert sql.count("INSERT INTO dados_abertos_qualidade") == 5 and "COMMIT;" in sql
    assert "'PESSOA PONTA A PONTA LIMPO'" in sql  # textos sem espaços e com aspas simples


def test_sql_carga_conta_competencia_divergente_e_recusa_numero_invalido(tmp_path):
    cab, *linhas = CSV.read_text(encoding="latin-1").splitlines()
    outra = linhas[0].replace(";9;2026;", ";8;2026;")
    (tmp_path / "a.csv").write_text("\n".join([cab, outra, *linhas[1:]]) + "\n", encoding="latin-1")
    assert "AND 1 = 0);" in "".join(carga_mysql.sql_carga(tmp_path / "a.csv", "2026-09")[0])
    ruim = linhas[0].split(";")
    ruim[10] = "12a,00"
    (tmp_path / "b.csv").write_text("\n".join([cab, ";".join(ruim)]) + "\n", encoding="latin-1")
    with pytest.raises(ValueError, match="fora do formato"):
        "".join(carga_mysql.sql_carga(tmp_path / "b.csv", "2026-09")[0])
