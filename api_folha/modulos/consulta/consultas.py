"""SQL de consulta sobre o modelo canônico (PostgreSQL). Separado das rotas para ser reutilizado (ex.: módulo varredura).

Cada função recebe um `postgres.Leitura`: `c.e` é o esquema já validado, usado para qualificar as tabelas.
NUMERIC chega como float (ver `postgres.abrir_leitura`).
"""
from nucleo.modelo import COMPONENTES
from nucleo.postgres import Leitura

ORDENS = {"bruto": "bruto DESC", "liquido": "liquido DESC", "nome": "nome", "matricula": "matricula"}
_COM, _SEM = "ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ", "AAAAAEEEEIIIIOOOOOUUUUCN"
COLUNAS = ["competencia", "cod_orgao", "orgao", "matricula", "chave_pessoa", "cpf_mascarado", "nome", "cargo",
           "funcao", "situacao", *COMPONENTES, "bruto", "liquido"]


def _sem_acento(expr: str) -> str:
    return f"translate(upper({expr}), '{_COM}', '{_SEM}')"


def competencias(c: Leitura) -> list[dict]:
    return c.linhas(f"""SELECT competencia, COUNT(*) AS vinculos, COUNT(DISTINCT chave_pessoa) AS pessoas,
                               COUNT(DISTINCT cod_orgao) AS orgaos, SUM(bruto) AS bruto, SUM(liquido) AS liquido
                        FROM "{c.e}".remuneracao GROUP BY competencia ORDER BY competencia""")


def ultima_competencia(c: Leitura) -> str | None:
    return c.valor(f'SELECT MAX(competencia) FROM "{c.e}".remuneracao')


def orgaos(c: Leitura, competencia: str) -> list[dict]:
    return c.linhas(f"""SELECT cod_orgao, max(orgao) AS orgao, COUNT(*) AS vinculos,
                               SUM(bruto) AS bruto, SUM(liquido) AS liquido,
                               ROUND(AVG(bruto)::numeric, 2) AS bruto_medio, MAX(bruto) AS bruto_maximo
                        FROM "{c.e}".remuneracao WHERE competencia = %s GROUP BY cod_orgao ORDER BY bruto DESC""", [competencia])


def remuneracoes(c: Leitura, competencia: str, filtros: dict, ordem: str, limite: int, pagina: int) -> dict:
    where, p = ["competencia = %s"], [competencia]
    for campo in ("cod_orgao", "matricula", "chave_pessoa"):
        if filtros.get(campo):
            where.append(f"{campo} = %s"); p.append(filtros[campo])
    for campo in ("orgao", "cargo", "nome", "situacao", "funcao"):
        if filtros.get(campo):
            where.append(f"{_sem_acento(campo)} LIKE '%%' || {_sem_acento('%s')} || '%%'"); p.append(filtros[campo])
    if filtros.get("bruto_min") is not None:
        where.append("bruto >= %s"); p.append(filtros["bruto_min"])
    if filtros.get("bruto_max") is not None:
        where.append("bruto <= %s"); p.append(filtros["bruto_max"])
    cond = " AND ".join(where)
    total = c.valor(f'SELECT COUNT(*) FROM "{c.e}".remuneracao WHERE {cond}', p)
    itens = c.linhas(f"""SELECT competencia, cod_orgao, orgao, matricula, chave_pessoa, cpf_mascarado, nome, cargo,
                                funcao, situacao, bruto, liquido
                         FROM "{c.e}".remuneracao WHERE {cond} ORDER BY {ORDENS[ordem]}, matricula
                         LIMIT %s OFFSET %s""", p + [limite, (pagina - 1) * limite])
    return {"competencia": competencia, "total": total, "pagina": pagina, "limite": limite, "itens": itens}


def detalhe(c: Leitura, competencia: str, cod_orgao: str, matricula: str) -> dict | None:
    """Registro e composição ("explique este contracheque"), com a variação sobre a competência anterior."""
    cols = ", ".join(COLUNAS)
    r = c.linhas(f'SELECT {cols} FROM "{c.e}".remuneracao WHERE competencia = %s AND cod_orgao = %s AND matricula = %s',
                 [competencia, cod_orgao, matricula])
    if not r:
        return None
    atual = r[0]
    ant = c.linhas(f"""SELECT {cols} FROM "{c.e}".remuneracao WHERE cod_orgao = %s AND matricula = %s AND competencia < %s
                       ORDER BY competencia DESC LIMIT 1""", [cod_orgao, matricula, competencia])
    anterior = ant[0] if ant else None
    composicao = []
    for comp, natureza in COMPONENTES.items():
        v = atual[comp]
        va = anterior[comp] if anterior else None
        if v or va:
            composicao.append({"componente": comp, "natureza": natureza, "valor": v,
                               "valor_anterior": va, "variacao": round(v - va, 2) if va is not None else None})
    for comp in COMPONENTES:
        atual.pop(comp)
    atual["composicao"] = composicao
    atual["competencia_anterior"] = anterior["competencia"] if anterior else None
    atual["duplicidades"] = len(r) - 1  # mesma matrícula/órgão repetida na fonte
    return atual


def historico(c: Leitura, matricula: str, cod_orgao: str | None) -> list[dict]:
    sql = f"""SELECT competencia, cod_orgao, orgao, cargo, funcao, situacao, bruto, liquido,
                     bruto - LAG(bruto) OVER (PARTITION BY cod_orgao ORDER BY competencia) AS variacao_bruto
              FROM "{c.e}".remuneracao WHERE matricula = %s"""
    p = [matricula]
    if cod_orgao:
        sql += " AND cod_orgao = %s"; p.append(cod_orgao)
    return c.linhas(sql + " ORDER BY cod_orgao, competencia", p)


def vinculos_pessoa(c: Leitura, chave_pessoa: str, competencia: str) -> dict:
    itens = c.linhas(f"""SELECT cod_orgao, orgao, matricula, cargo, funcao, situacao, bruto, liquido
                         FROM "{c.e}".remuneracao WHERE chave_pessoa = %s AND competencia = %s ORDER BY bruto DESC""",
                     [chave_pessoa, competencia])
    return {"chave_pessoa": chave_pessoa, "competencia": competencia, "vinculos": len(itens),
            "bruto_total": round(sum(i["bruto"] for i in itens), 2), "itens": itens}
