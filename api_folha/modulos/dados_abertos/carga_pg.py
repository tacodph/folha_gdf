"""Carga do CSV de remuneração no PostgreSQL (banco vifgdf, esquema vifgdf).

Fluxo: o CSV é copiado como texto para uma tabela temporária (COPY, rápido) e
daí convertido para a tabela `remuneracao` do esquema, dentro de uma única
transação. A conciliação compara o resultado com os totais lidos direto do
arquivo; se não bater, a transação grava só o registro da tentativa.
"""
import re
from pathlib import Path

import psycopg

from nucleo.modelo import COMPONENTES
from nucleo.postgres import identificador
from nucleo.util import validar_competencia
from . import leitor
from .carga import FONTE, VERIFICACOES

_ACENTOS = "áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ"
_SEM = "aaaaaeeeeiiiiooooouuuucnAAAAAEEEEIIIIOOOOOUUUUCN"
_PADRAO_NUM = r"^-?[0-9.]*(,[0-9]*)?$"
_BLOCO = 1 << 20


def _num(col: str) -> str:
    return f"COALESCE(NULLIF(replace(replace(btrim({col}), '.', ''), ',', '.'), '')::numeric, 0)"


def _txt(col: str) -> str:
    return f"NULLIF(btrim({col}), '')"


def carregar_arquivo_pg(conn: psycopg.Connection, esquema: str, caminho: Path, competencia: str, versao_origem: str = "") -> dict:
    e = identificador(esquema)
    validar_competencia(competencia)
    cod = leitor.detectar_codificacao(caminho)
    colunas = leitor.ler_cabecalho(caminho, cod)
    origem = leitor.totais_origem(caminho, cod, colunas)
    codificacao_pg = "LATIN1" if cod == "latin-1" else "UTF8"
    presentes = set(colunas)
    numericas = [c for c in [*COMPONENTES, "bruto", "liquido"] if c in presentes]

    try:
        with conn.cursor() as cur:
            cur.execute("CREATE TEMP TABLE _stg (" + ", ".join(f"{c} TEXT" for c in colunas) + ") ON COMMIT DROP")
            copia = (f"COPY _stg ({', '.join(colunas)}) FROM STDIN WITH (FORMAT csv, DELIMITER ';', HEADER true, "
                     f"QUOTE E'\\001', ENCODING '{codificacao_pg}')")
            with cur.copy(copia) as cp, open(caminho, "rb") as f:
                while bloco := f.read(_BLOCO):
                    cp.write(bloco)

            # Valores fora do formato brasileiro (1.234,56) param a carga com mensagem clara, em vez de erro de cast.
            for c in numericas:
                cur.execute(f"SELECT btrim({c}) FROM _stg WHERE btrim({c}) !~ %s LIMIT 3", [_PADRAO_NUM])
                ruins = [r[0] for r in cur.fetchall()]
                if ruins:
                    raise ValueError(f"Coluna {c}: valores fora do formato numérico brasileiro, ex.: {ruins}")

            cur.execute(f"""INSERT INTO "{e}".carga(fonte, referencia, arquivo, versao_origem, ativa)
                            VALUES (%s, %s, %s, %s, FALSE) RETURNING id""", [FONTE, competencia, caminho.name, versao_origem])
            carga_id = cur.fetchone()[0]

            cur.execute("SELECT count(*) FROM _stg WHERE lpad(btrim(ano), 4, '0') || '-' || lpad(btrim(mes), 2, '0') <> %s", [competencia])
            divergentes = cur.fetchone()[0]

            sel_txt = ", ".join(f"{_txt(c) if c in presentes else 'NULL'}" for c in ["orgao", "cpf_mascarado", "nome", "cargo", "funcao", "situacao"])
            sel_val = ", ".join(_num(c) if c in presentes else "0" for c in [*COMPONENTES, "bruto", "liquido"])
            chave = (f"substr(encode(sha256(convert_to(coalesce(btrim(cpf_mascarado), '') || '|' || "
                     f"upper(translate(coalesce(btrim(nome), ''), '{_ACENTOS}', '{_SEM}')), 'UTF8')), 'hex'), 1, 16)")
            cur.execute(f"""INSERT INTO "{e}".remuneracao(carga_id, fonte, competencia, cod_orgao, matricula, chave_pessoa,
                              orgao, cpf_mascarado, nome, cargo, funcao, situacao, {', '.join(COMPONENTES)}, bruto, liquido)
                            SELECT %s, %s, %s, btrim(cod_orgao), btrim(matricula), {chave}, {sel_txt}, {sel_val} FROM _stg""",
                        [carga_id, FONTE, competencia])

            cur.execute(f'SELECT count(*), coalesce(sum(bruto), 0), coalesce(sum(liquido), 0) FROM "{e}".remuneracao WHERE carga_id = %s', [carga_id])
            linhas, bruto, liquido = cur.fetchone()
            conciliada = (linhas == origem["linhas"] and abs(float(bruto) - origem["bruto"]) < 0.01
                          and abs(float(liquido) - origem["liquido"]) < 0.01 and divergentes == 0)
            obs = None if conciliada else (
                f"Divergência: origem {origem['linhas']} linhas / bruto {origem['bruto']:.2f}; banco {linhas} / {float(bruto):.2f}; "
                f"linhas com MÊS/ANO diferente da competência: {divergentes}")

            if conciliada:
                cur.execute(f'SELECT id FROM "{e}".carga WHERE fonte = %s AND referencia = %s AND ativa AND id <> %s', [FONTE, competencia, carga_id])
                for (antigo,) in cur.fetchall():
                    cur.execute(f'DELETE FROM "{e}".remuneracao WHERE carga_id = %s', [antigo])
                    cur.execute(f'UPDATE "{e}".carga SET ativa = FALSE WHERE id = %s', [antigo])
                _qualidade(cur, e, carga_id)
            else:
                cur.execute(f'DELETE FROM "{e}".remuneracao WHERE carga_id = %s', [carga_id])

            cur.execute(f"""UPDATE "{e}".carga SET linhas_origem=%s, linhas_carregadas=%s, bruto_origem=%s, bruto_carregado=%s,
                              liquido_origem=%s, liquido_carregado=%s, conciliada=%s, ativa=%s, observacao=%s WHERE id=%s""",
                        [origem["linhas"], linhas, origem["bruto"], bruto, origem["liquido"], liquido, conciliada, conciliada, obs, carga_id])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"carga_id": carga_id, "competencia": competencia, "conciliada": conciliada, "linhas": linhas,
            "bruto": float(bruto), "liquido": float(liquido), "observacao": obs}


def _qualidade(cur, e: str, carga_id: int) -> None:
    for codigo, (descricao, condicao) in VERIFICACOES.items():
        if condicao is None:
            cur.execute(f"""SELECT coalesce(sum(n - 1), 0) FROM (SELECT count(*) n FROM "{e}".remuneracao WHERE carga_id = %s
                            GROUP BY cod_orgao, matricula HAVING count(*) > 1) d""", [carga_id])
        else:
            cur.execute(f'SELECT count(*) FROM "{e}".remuneracao WHERE carga_id = %s AND ({condicao})', [carga_id])
        n = cur.fetchone()[0]
        cur.execute(f'INSERT INTO "{e}".dados_abertos_qualidade VALUES (%s, %s, %s, %s)', [carga_id, codigo, descricao, n])


def cargas_ativas(conn: psycopg.Connection, esquema: str) -> set[tuple[str, str]]:
    e = identificador(esquema)
    with conn.cursor() as cur:
        cur.execute(f'SELECT referencia, coalesce(versao_origem, \'\') FROM "{e}".carga WHERE fonte = %s AND ativa', [FONTE])
        return {(r[0], r[1]) for r in cur.fetchall()}
