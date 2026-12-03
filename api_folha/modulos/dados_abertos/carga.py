"""Carga de um CSV de remuneração no modelo canônico, com conciliação e qualidade."""
from pathlib import Path

import duckdb

from nucleo.modelo import COMPONENTES
from nucleo.util import validar_competencia
from . import leitor

FONTE = "dados_abertos"
TOLERANCIA = 0.05  # R$ por linha, para arredondamentos da origem

ESQUEMA = [
    """CREATE TABLE IF NOT EXISTS dados_abertos_qualidade(
  carga_id INTEGER, verificacao TEXT, descricao TEXT, quantidade BIGINT)""",
]

PROVENTOS = [c for c, n in COMPONENTES.items() if n == "provento"]
DESCONTOS = [c for c, n in COMPONENTES.items() if n == "desconto"]


def _num(col: str) -> str:
    # ',00' -> 0.00 ; '1.234,56' -> 1234.56 ; vazio -> 0
    return f"COALESCE(TRY_CAST(REPLACE(REPLACE(NULLIF(TRIM({col}), ''), '.', ''), ',', '.') AS DECIMAL(14,2)), 0)"


def _txt(col: str) -> str:
    return f"NULLIF(TRIM({col}), '')"


VERIFICACOES = {
    "bruto_diferente_soma_proventos": (
        "Bruto diferente da soma dos componentes de provento",
        f"ABS(bruto - ({' + '.join(PROVENTOS)})) > {TOLERANCIA}"),
    "liquido_diferente_bruto_menos_descontos": (
        "Líquido diferente de bruto menos descontos",
        f"ABS(liquido - (bruto - ({' + '.join(DESCONTOS)}))) > {TOLERANCIA}"),
    "liquido_negativo": ("Líquido negativo", "liquido < 0"),
    "matricula_duplicada": ("Mesma matrícula e órgão mais de uma vez na competência", None),
    "sem_cpf": ("Linha sem CPF mascarado", "cpf_mascarado IS NULL"),
}


def carregar_arquivo(c: duckdb.DuckDBPyConnection, caminho: Path, competencia: str, versao_origem: str = "") -> dict:
    validar_competencia(competencia)
    cod = leitor.detectar_codificacao(caminho)
    colunas = leitor.ler_cabecalho(caminho, cod)
    origem = leitor.totais_origem(caminho, cod, colunas)
    enc_duck = "latin-1" if cod == "latin-1" else "utf-8"

    tipos = ", ".join(f"'{n}': 'VARCHAR'" for n in colunas)
    c.execute(f"""CREATE OR REPLACE TEMP TABLE _bruto AS SELECT * FROM read_csv(?, delim=';', header=true,
                  columns={{{tipos}}}, encoding='{enc_duck}', quote='', escape='', auto_detect=false)""",
              [str(caminho)])

    presentes = set(colunas)
    sel_valores = ", ".join(f"{_num(cn) if cn in presentes else '0'} AS {cn}" for cn in [*COMPONENTES, "bruto", "liquido"])
    sel_txt = ", ".join(f"{_txt(cn) if cn in presentes else 'NULL'} AS {cn}" for cn in ["orgao", "cpf_mascarado", "nome", "cargo", "funcao", "situacao"])

    c.execute("BEGIN")
    try:
        carga_id = c.execute("SELECT nextval('carga_seq')").fetchone()[0]
        # Competência do arquivo deve bater com MÊS/ANO das linhas.
        divergentes = c.execute(
            "SELECT COUNT(*) FROM _bruto WHERE printf('%04d-%02d', TRY_CAST(TRIM(ano) AS INT), TRY_CAST(TRIM(mes) AS INT)) <> ?",
            [competencia]).fetchone()[0]
        c.execute(f"""INSERT INTO remuneracao(carga_id, fonte, competencia, cod_orgao, matricula, chave_pessoa,
                        orgao, cpf_mascarado, nome, cargo, funcao, situacao, {', '.join(COMPONENTES)}, bruto, liquido)
                      SELECT ?, ?, ?, TRIM(cod_orgao), TRIM(matricula),
                             substr(sha256(coalesce(TRIM(cpf_mascarado), '') || '|' || upper(strip_accents(coalesce(TRIM(nome), '')))), 1, 16),
                             {sel_txt}, {sel_valores}
                      FROM _bruto""", [carga_id, FONTE, competencia])
        car = c.execute("SELECT COUNT(*), COALESCE(SUM(bruto),0), COALESCE(SUM(liquido),0) FROM remuneracao WHERE carga_id = ?",
                        [carga_id]).fetchone()
        conciliada = (car[0] == origem["linhas"] and abs(float(car[1]) - origem["bruto"]) < 0.01
                      and abs(float(car[2]) - origem["liquido"]) < 0.01 and divergentes == 0)
        obs = None if conciliada else (
            f"Divergência: origem {origem['linhas']} linhas / bruto {origem['bruto']:.2f}; "
            f"banco {car[0]} / {float(car[1]):.2f}; linhas com MÊS/ANO diferente da competência: {divergentes}")
        c.execute("""INSERT INTO carga(id, fonte, referencia, arquivo, versao_origem, linhas_origem, linhas_carregadas,
                       bruto_origem, bruto_carregado, liquido_origem, liquido_carregado, conciliada, ativa, observacao)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  [carga_id, FONTE, competencia, caminho.name, versao_origem, origem["linhas"], car[0],
                   origem["bruto"], car[1], origem["liquido"], car[2], conciliada, conciliada, obs])
        if not conciliada:
            # Regra do projeto: carga sem conciliação não segue. Fica só o registro da tentativa.
            c.execute("DELETE FROM remuneracao WHERE carga_id = ?", [carga_id])
        else:
            anteriores = [r[0] for r in c.execute(
                "SELECT id FROM carga WHERE fonte = ? AND referencia = ? AND ativa AND id <> ?",
                [FONTE, competencia, carga_id]).fetchall()]
            for antigo in anteriores:
                c.execute("DELETE FROM remuneracao WHERE carga_id = ?", [antigo])
                c.execute("UPDATE carga SET ativa = FALSE WHERE id = ?", [antigo])
            _qualidade(c, carga_id)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    finally:
        c.execute("DROP TABLE IF EXISTS _bruto")
    return {"carga_id": carga_id, "competencia": competencia, "conciliada": conciliada, "linhas": car[0],
            "bruto": float(car[1]), "liquido": float(car[2]), "observacao": obs}


def _qualidade(c: duckdb.DuckDBPyConnection, carga_id: int) -> None:
    for codigo, (descricao, condicao) in VERIFICACOES.items():
        if condicao is None:
            n = c.execute("""SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) n FROM remuneracao WHERE carga_id = ?
                             GROUP BY cod_orgao, matricula HAVING COUNT(*) > 1)""", [carga_id]).fetchone()[0]
        else:
            n = c.execute(f"SELECT COUNT(*) FROM remuneracao WHERE carga_id = ? AND ({condicao})", [carga_id]).fetchone()[0]
        c.execute("INSERT INTO dados_abertos_qualidade VALUES (?,?,?,?)", [carga_id, codigo, descricao, n])
