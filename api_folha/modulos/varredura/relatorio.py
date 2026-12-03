"""Relatório de divergências: executivo, matriz de divergências e soluções, por órgão, ficha e qualidade/calibração.

Consultas (somente leitura) devolvem dicionários; `documento` monta um `Doc` (títulos, parágrafos, tabelas) que
sai em Markdown e em HTML autossuficiente (CSS embutido, sem nada externo: abre com duplo clique). CSV para planilha.

Regras de apresentação:
- O valor de uma ocorrência numa competência é só o que ela contribuiu naquele mês (`detalhe_competencias`), e
  cada ocorrência consolidada aparece uma vez: nada soma duas vezes.
- Potencial e envolvido sempre em colunas separadas, com a nota que explica a diferença.
- Ocorrência `superada` (a regra não encontrou mais o fato) não entra.
- Sem nome. `identificar=True` traz o nome nas listas de ocorrências e nas fichas; quem chama registra o evento.
"""
import csv
import html
import io
import json
import re
from datetime import datetime
from pathlib import Path

from nucleo.config import RAIZ
from nucleo.postgres import Leitura
from . import calibracao, catalogo

AVISO = ("Planejamento técnico sujeito à validação humana. Nenhuma ocorrência é conclusão, nem autoriza suspensão, "
         "desconto ou cobrança sem análise, notificação do servidor e prazo de manifestação.")
NOTA_VALORES = ("**Valor potencial** é o que a regra calcula como possivelmente indevido (excedente de teto, parcela sem "
                "fundamento, repetição). **Valor envolvido** é o montante do desvio sinalizado (variação, diferença): não é "
                "indevido por si e nunca entra na soma do potencial. Cada ocorrência conta uma vez; na competência entra só "
                "o que ela contribuiu naquele mês.")
ORDEM_CRIT = {"critica": 0, "alta": 1, "media": 2, "baixa": 3}
NOME_CRIT = {"critica": "Crítica", "alta": "Alta", "media": "Média", "baixa": "Baixa"}
PASTA = RAIZ / "dados" / "relatorios"


# ------------------------------------------------------------------ formatação

def brl(v, simbolo: bool = True) -> str:
    """R$ 1.234.567,89 (negativo: -R$ 1,00)."""
    v = float(v or 0)
    s = f"{abs(v):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("-" if v < 0 else "") + ("R$ " if simbolo else "") + s


def num(v) -> str:
    """Inteiro com ponto de milhar: 12.345."""
    return f"{int(v or 0):,}".replace(",", ".")


def _num_csv(v) -> str:
    return f"{float(v or 0):.2f}".replace(".", ",")


class Doc:
    """Blocos simples renderizados em Markdown e HTML."""

    def __init__(self, titulo: str):
        self.titulo, self.blocos = titulo, []

    def h(self, nivel: int, texto: str):
        self.blocos.append(("h", nivel, texto))

    def p(self, texto: str):
        self.blocos.append(("p", texto))

    def tabela(self, cab: list[str], linhas: list[list], direita: set[int] = frozenset()):
        self.blocos.append(("t", cab, [[("" if x is None else str(x)) for x in l] for l in linhas], set(direita)))

    def bruto(self, trecho_html: str):
        """HTML já escapado por quem chama (ex.: links do índice). Não sai no Markdown."""
        self.blocos.append(("r", trecho_html))

    def md(self) -> str:
        out = [f"# {self.titulo}", ""]
        for b in self.blocos:
            if b[0] == "r":
                continue
            if b[0] == "h":
                out += ["#" * b[1] + " " + b[2], ""]
            elif b[0] == "p":
                out += [b[1], ""]
            else:
                _, cab, linhas, dir_ = b
                esc = lambda x: x.replace("|", "\\|").replace("\n", " ")
                out.append("| " + " | ".join(esc(c) for c in cab) + " |")
                out.append("|" + "|".join("---:" if i in dir_ else "---" for i in range(len(cab))) + "|")
                out += ["| " + " | ".join(esc(x) for x in l) + " |" for l in linhas] or ["| " + " | ".join(["—"] * len(cab)) + " |"]
                out.append("")
        return "\n".join(out)

    def html(self) -> str:
        def inline(t: str) -> str:  # só **negrito** do Markdown
            partes = html.escape(t).split("**")
            return "".join(f"<strong>{x}</strong>" if i % 2 else x for i, x in enumerate(partes))
        corpo = []
        for b in self.blocos:
            if b[0] == "h":
                corpo.append(f"<h{b[1]}>{inline(b[2])}</h{b[1]}>")
            elif b[0] == "p":
                corpo.append(f"<p>{inline(b[1])}</p>")
            elif b[0] == "r":
                corpo.append(b[1])
            else:
                _, cab, linhas, dir_ = b
                th = "".join(f'<th{" class=n" if i in dir_ else ""}>{html.escape(c)}</th>' for i, c in enumerate(cab))
                trs = "".join("<tr>" + "".join(f'<td{" class=n" if i in dir_ else ""}>{inline(x)}</td>' for i, x in enumerate(l)) + "</tr>"
                              for l in linhas) or f'<tr><td colspan="{len(cab)}">nenhuma</td></tr>'
                corpo.append(f'<div class="t"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>')
        return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{html.escape(self.titulo)}</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;margin:24px auto;max-width:1200px;padding:0 16px;color:#1d2733;background:#fff;line-height:1.45}}
h1{{font-size:1.6em;border-bottom:3px solid #1f4e79;padding-bottom:6px}} h2{{color:#1f4e79;margin-top:1.8em}} h3{{color:#33475b}}
.t{{overflow-x:auto}} table{{border-collapse:collapse;width:100%;font-size:.9em;margin:8px 0 16px}}
th,td{{border:1px solid #d0d7de;padding:5px 8px;vertical-align:top;text-align:left}} th{{background:#eef3f8}}
td.n,th.n{{text-align:right;white-space:nowrap}} tr:nth-child(even) td{{background:#f8fafc}}
a{{color:#1f4e79}} summary{{cursor:pointer;font-weight:600;margin:8px 0}}
p{{margin:.5em 0}} @media print{{body{{margin:0}} h2{{page-break-after:avoid}}}}
</style></head><body><h1>{html.escape(self.titulo)}</h1>
{chr(10).join(corpo)}
</body></html>
"""


# ------------------------------------------------------------------ consultas

def _base(e: str, orgao: str | None) -> str:
    """CTE `o`: ocorrências válidas que tocam a competência, com o valor do mês (pot_mes, env_mes)."""
    return f"""o AS (SELECT o.*, COALESCE((o.detalhe_competencias -> %(comp)s ->> 'valor_potencial')::numeric, 0) AS pot_mes,
                            COALESCE((o.detalhe_competencias -> %(comp)s ->> 'valor_envolvido')::numeric, 0) AS env_mes
                     FROM "{e}".varredura_ocorrencia o
                     WHERE o.detalhe_competencias ? %(comp)s AND o.status <> 'superada'
                       {"AND o.cod_orgao = %(orgao)s" if orgao else ""})"""


def _p(comp: str, orgao: str | None, **kw) -> dict:
    return {"comp": comp, "orgao": orgao, **kw}


def resumo(c: Leitura, comp: str, orgao: str | None = None) -> dict:
    e, p = c.e, _p(comp, orgao)
    (folha,) = c.linhas(f"""SELECT COALESCE(sum(bruto), 0) AS bruto, COALESCE(sum(liquido), 0) AS liquido, count(*) AS linhas,
                                   count(DISTINCT (cod_orgao, matricula)) AS vinculos
                            FROM "{e}".remuneracao WHERE competencia = %(comp)s {"AND cod_orgao = %(orgao)s" if orgao else ""}""", p)
    ex = c.linhas(f"""SELECT id, concluida_em, regras FROM "{e}".varredura_execucao
                      WHERE estado = 'concluida' AND competencia_inicio <= %(comp)s AND competencia_fim >= %(comp)s
                      ORDER BY concluida_em DESC LIMIT 1""", p)
    w = f"WITH {_base(e, orgao)}"
    (tot,) = c.linhas(f"""{w} SELECT count(*) AS ocorrencias, COALESCE(sum(pot_mes), 0) AS potencial, COALESCE(sum(env_mes), 0) AS envolvido,
                                COALESCE(sum(valor_potencial), 0) AS potencial_acumulado, COALESCE(sum(valor_envolvido), 0) AS envolvido_acumulado,
                                COALESCE(sum(valor_validado) FILTER (WHERE status IN ('confirmada', 'regularizada')), 0) AS validado,
                                COALESCE(sum(valor_validado) FILTER (WHERE natureza = 'previa' AND status IN ('confirmada', 'regularizada')), 0) AS evitado,
                                COALESCE(sum(valor_validado) FILTER (WHERE natureza = 'historica' AND status = 'regularizada'), 0) AS recuperado,
                                count(*) FILTER (WHERE fatores_pontuacao ->> 'classe_pela_nota' IN ('critica', 'alta')
                                                 AND criticidade NOT IN ('critica', 'alta')) AS rebaixadas_sombra
                         FROM o""", p)
    crit = c.linhas(f"""{w} SELECT criticidade, count(*) AS n, sum(pot_mes) AS potencial, sum(env_mes) AS envolvido FROM o GROUP BY 1""", p)
    orgaos = c.linhas(f"""{w} SELECT cod_orgao, max(orgao) AS orgao, count(*) AS n, sum(pot_mes) AS potencial, sum(env_mes) AS envolvido
                          FROM o WHERE cod_orgao IS NOT NULL GROUP BY 1 ORDER BY 4 DESC, 5 DESC, 3 DESC LIMIT 10""", p)
    regras = c.linhas(f"""{w} SELECT regra, count(*) AS n, sum(pot_mes) AS potencial, sum(env_mes) AS envolvido
                          FROM o GROUP BY 1 ORDER BY 3 DESC, 4 DESC, 2 DESC LIMIT 10""", p)
    comps = [r["competencia"] for r in c.linhas(f"""SELECT DISTINCT competencia FROM "{e}".remuneracao WHERE competencia <= %(comp)s
                                                    ORDER BY 1 DESC LIMIT 6""", p)][::-1]
    evol = {r["k"]: r for r in c.linhas(f"""
        SELECT d.k, count(*) AS n, sum((d.v ->> 'valor_potencial')::numeric) AS potencial, sum((d.v ->> 'valor_envolvido')::numeric) AS envolvido
        FROM "{e}".varredura_ocorrencia o, jsonb_each(o.detalhe_competencias) AS d(k, v)
        WHERE d.k = ANY(%(comps)s) AND o.status <> 'superada' {"AND o.cod_orgao = %(orgao)s" if orgao else ""} GROUP BY 1""",
        _p(comp, orgao, comps=comps))}
    lider = c.linhas(f"""{w} SELECT id, regra, criticidade, pontuacao, cod_orgao, orgao, matricula, chave_pessoa, descricao,
                                pot_mes, env_mes, responsavel, prazo_decisao, status
                         FROM o WHERE criticidade IN ('critica', 'alta')
                         ORDER BY CASE criticidade WHEN 'critica' THEN 0 ELSE 1 END, pontuacao DESC, id LIMIT 50""", p)
    return {"competencia": comp, "orgao": orgao, "folha": folha, "execucao": ex[0] if ex else None, "totais": tot,
            "por_criticidade": sorted(crit, key=lambda r: ORDEM_CRIT[r["criticidade"]]), "orgaos": orgaos, "regras": regras,
            "evolucao": [{"competencia": k, **{x: (evol[k][x] if k in evol else 0) for x in ("n", "potencial", "envolvido")}} for k in comps],
            "lideranca": lider}


def matriz(c: Leitura, comp: str, orgao: str | None = None) -> list[dict]:
    """Uma linha por regra do catálogo, ordenada por valor potencial (depois envolvido e ocorrências)."""
    cat, prazos = catalogo.carregar(), catalogo.prazos()
    w = f"WITH {_base(c.e, orgao)}"
    agg = {r["regra"]: r for r in c.linhas(f"""{w}
        SELECT regra, count(*) AS n, count(DISTINCT COALESCE(cod_orgao, '') || '|' || COALESCE(matricula, chave_pessoa, chave)) AS vinculos,
               sum(pot_mes) AS potencial, sum(env_mes) AS envolvido, mode() WITHIN GROUP (ORDER BY criticidade) AS criticidade
        FROM o GROUP BY 1""", _p(comp, orgao))}
    tipicas = {r["regra"]: r for r in c.linhas(f"""{w}
        SELECT DISTINCT ON (regra) regra, id, cod_orgao, matricula, descricao, pot_mes, env_mes
        FROM o ORDER BY regra, pot_mes DESC, env_mes DESC, pontuacao DESC NULLS LAST, id""", _p(comp, orgao))}
    linhas = []
    for cod, r in cat.items():
        a, t = agg.get(cod, {}), tipicas.get(cod)
        crit = a.get("criticidade") or r.criticidade_padrao
        tipica = (f"#{t['id']} {t['descricao']} (órgão {t['cod_orgao'] or '—'}" + (f", matrícula {t['matricula']}" if t["matricula"] else "")
                  + ")") if t else ""
        linhas.append({"regra": cod, "nome": r.nome, "versao": r.versao, "ocorrencias": a.get("n", 0), "vinculos": a.get("vinculos", 0),
                       "valor_potencial": float(a.get("potencial") or 0), "valor_envolvido": float(a.get("envolvido") or 0),
                       "evidencia_tipica": tipica, "solucao": r.solucao_padrao, "responsavel": r.responsavel,
                       "criticidade_frequente": crit, "prazo_triagem_dias_uteis": prazos[crit][0], "prazo_decisao_dias_uteis": prazos[crit][1]})
    return sorted(linhas, key=lambda l: (-l["valor_potencial"], -l["valor_envolvido"], -l["ocorrencias"], l["regra"]))


def ocorrencias(c: Leitura, comp: str, orgao: str | None = None, regra: str | None = None, criticidade: str | None = None,
                status: str | None = None, limite: int | None = None, pagina: int = 1) -> list[dict]:
    """Lista priorizada (criticidade, nota, valor), sem nome."""
    filtros = "".join(f" AND {col} = %({col})s" for col, v in (("regra", regra), ("criticidade", criticidade), ("status", status)) if v)
    pag = f"LIMIT {int(limite)} OFFSET {int(limite) * (max(1, int(pagina)) - 1)}" if limite else ""
    return c.linhas(f"""WITH {_base(c.e, orgao)}
        SELECT id, regra, regra_versao, criticidade, pontuacao, status, competencia_inicial, competencia_final, meses,
               cod_orgao, orgao, matricula, chave_pessoa, descricao, pot_mes AS valor_potencial_competencia,
               env_mes AS valor_envolvido_competencia, valor_potencial, valor_envolvido, responsavel, prazo_triagem, prazo_decisao
        FROM o WHERE true {filtros}
        ORDER BY CASE criticidade WHEN 'critica' THEN 0 WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END,
                 pontuacao DESC NULLS LAST, pot_mes DESC, env_mes DESC, id {pag}""",
        _p(comp, orgao, regra=regra, criticidade=criticidade, status=status))


def ficha(c: Leitura, id_: int) -> dict | None:
    rs = c.linhas(f'SELECT * FROM "{c.e}".varredura_ocorrencia WHERE id = %s', [id_])
    if not rs:
        return None
    o = rs[0]
    r = catalogo.carregar().get(o["regra"])
    eventos = c.linhas(f'SELECT quando, ator, acao, detalhe FROM "{c.e}".varredura_evento WHERE ocorrencia_id = %s ORDER BY id', [id_])
    return {
        "identificacao": {k: o[k] for k in ("id", "chave", "regra", "regra_versao", "competencia_inicial", "competencia_final",
                                            "cod_orgao", "orgao", "matricula", "chave_pessoa", "trilhas", "modo")}
                         | {"nome_regra": r.nome if r else None},
        "divergencia": {"encontrado": o["descricao"], "esperado": r.esperado if r else None, "regra": r.descricao if r else None},
        "evidencia": o["evidencia"],
        "memoria_calculo": o["memoria_calculo"],
        "impacto": {k: o[k] for k in ("valor_mensal", "meses", "valor_potencial", "valor_envolvido")}
                   | {"por_competencia": {k: {"valor_potencial": v["valor_potencial"], "valor_envolvido": v["valor_envolvido"]}
                                          for k, v in sorted(o["detalhe_competencias"].items())}},
        "criticidade": {"classe": o["criticidade"], "pontuacao": o["pontuacao"], "fatores": o["fatores_pontuacao"]},
        "tratamento": {k: o[k] for k in ("solucao", "responsavel", "prazo_triagem", "prazo_decisao")},
        "historico": eventos,
        "resultado": {k: o[k] for k in ("status", "valor_validado", "decisor")},
    }


def qualidade(c: Leitura, comp: str) -> dict:
    q = c.linhas(f"""WITH {_base(c.e, None)} SELECT id, regra, descricao, pot_mes, env_mes FROM o
                     WHERE regra IN ('Q-01', 'Q-02', 'Q-03', 'Q-04') ORDER BY regra, env_mes DESC, pot_mes DESC, id""", _p(comp, None))
    return {"qualidade": q, "calibracao": calibracao.resumo(c.conn, c.e, atualizar=False)}


def nomes(c: Leitura, chaves: list[tuple[str, str, str]]) -> dict[tuple, str]:
    """{(competência, órgão, matrícula): nome}: só para `identificar`."""
    if not chaves:
        return {}
    cs, os_, ms = zip(*chaves)
    return {(r["competencia"], r["cod_orgao"], r["matricula"]): r["nome"].strip() for r in c.linhas(
        f"""SELECT DISTINCT ON (competencia, cod_orgao, matricula) competencia, cod_orgao, matricula, nome FROM "{c.e}".remuneracao
            WHERE (competencia, cod_orgao, matricula) IN (SELECT * FROM unnest(%s::text[], %s::text[], %s::text[]))""",
        [list(cs), list(os_), list(ms)])}


# ------------------------------------------------------------------ documentos

def _rodape(d: Doc, cat: dict) -> None:
    d.h(2, "Notas")
    d.p(NOTA_VALORES)
    d.p(f"Gerado em {datetime.now().astimezone():%d/%m/%Y %H:%M}. Versão das regras: "
        + ", ".join(f"{r.codigo} {r.versao}" for r in cat.values()) + ".")
    d.p(f"**Aviso:** {AVISO}")


def documento(c: Leitura, comp: str, orgao: str | None = None, identificar: bool = False) -> Doc:
    cat = catalogo.carregar()
    r = resumo(c, comp, orgao)
    t, f = r["totais"], r["folha"]
    d = Doc(f"Varredura da folha: competência {comp}" + (f", órgão {orgao}" if orgao else ""))
    d.h(2, "1. Relatório executivo")
    ex = r["execucao"]
    d.tabela(["Item", "Valor"], [
        ["Folha analisada (bruto)", brl(f["bruto"])], ["Folha analisada (líquido)", brl(f["liquido"])],
        ["Vínculos varridos", num(f["vinculos"])],
        ["Execução da varredura", f"#{ex['id']} de {ex['concluida_em']:%d/%m/%Y %H:%M}" if ex else "nenhuma execução cobre esta competência"],
        ["Ocorrências na competência", num(t["ocorrencias"])],
        ["Valor potencial na competência", brl(t["potencial"])], ["Valor envolvido na competência", brl(t["envolvido"])],
        ["Valor potencial acumulado dessas ocorrências (todas as competências)", brl(t["potencial_acumulado"])],
        ["Valor validado (confirmadas e regularizadas)", brl(t["validado"])],
        ["Valor evitado (prévias confirmadas: pagamento não feito)", brl(t["evitado"])],
        ["Valor recuperado (históricas regularizadas)", brl(t["recuperado"])],
    ], {1})
    if ex:
        d.h(3, "Regras executadas")
        d.tabela(["Regra", "Versão", "Modo", "Erro"], [[i["codigo"], i["versao"], i["modo"], i.get("erro") or ""] for i in ex["regras"]])
    d.h(3, "Ocorrências por criticidade")
    d.tabela(["Criticidade", "Ocorrências", "Valor potencial", "Valor envolvido"],
             [[NOME_CRIT[x["criticidade"]], num(x["n"]), brl(x["potencial"]), brl(x["envolvido"])] for x in r["por_criticidade"]], {1, 2, 3})
    d.h(3, "10 órgãos de maior exposição")
    d.tabela(["Órgão", "Nome", "Ocorrências", "Valor potencial", "Valor envolvido"],
             [[x["cod_orgao"], (x["orgao"] or "").strip(), num(x["n"]), brl(x["potencial"]), brl(x["envolvido"])] for x in r["orgaos"]], {2, 3, 4})
    d.h(3, "10 regras de maior impacto")
    d.tabela(["Regra", "Nome", "Ocorrências", "Valor potencial", "Valor envolvido"],
             [[x["regra"], cat[x["regra"]].nome if x["regra"] in cat else "", num(x["n"]), brl(x["potencial"]), brl(x["envolvido"])]
              for x in r["regras"]], {2, 3, 4})
    d.h(3, "Evolução (últimas 6 competências)")
    d.tabela(["Competência", "Ocorrências", "Valor potencial", "Valor envolvido"],
             [[x["competencia"], num(x["n"]), brl(x["potencial"]), brl(x["envolvido"])] for x in r["evolucao"]], {1, 2, 3})
    d.p("A evolução mostra o que as execuções registraram em cada competência: mês em que só algumas regras rodaram "
        "aparece com menos ocorrências (veja `varredura_execucao`).")
    d.h(3, "Decisões que exigem a liderança")
    if r["lideranca"]:
        d.tabela(["#", "Regra", "Criticidade", "Nota", "Órgão", "Matrícula", "Divergência", "Potencial", "Envolvido", "Responsável", "Decisão até"],
                 [[x["id"], x["regra"], NOME_CRIT[x["criticidade"]], x["pontuacao"], x["cod_orgao"], x["matricula"], x["descricao"],
                   brl(x["pot_mes"]), brl(x["env_mes"]), x["responsavel"], f"{x['prazo_decisao']:%d/%m/%Y}" if x["prazo_decisao"] else ""]
                  for x in r["lideranca"]], {3, 7, 8})
    else:
        d.p("Nenhuma ocorrência Crítica ou Alta: todas as regras estão em modo sombra ou nenhuma nota passou de Média.")
    if t["rebaixadas_sombra"]:
        d.p(f"{t['rebaixadas_sombra']} ocorrência(s) teriam classe Alta ou Crítica pela nota e foram rebaixadas para Média por a "
            "regra estar em modo sombra (precisão ainda não validada).")

    d.h(2, "2. Matriz de divergências e soluções")
    m = matriz(c, comp, orgao)
    d.tabela(["Regra", "Divergência", "Ocorrências", "Vínculos", "Valor potencial", "Valor envolvido", "Evidência típica",
              "Solução recomendada", "Responsável", "Prazo (dias úteis): triagem / decisão"],
             [[x["regra"], x["nome"], num(x["ocorrencias"]), num(x["vinculos"]), brl(x["valor_potencial"]), brl(x["valor_envolvido"]),
               x["evidencia_tipica"], x["solucao"], x["responsavel"],
               f"{x['prazo_triagem_dias_uteis']} / {x['prazo_decisao_dias_uteis']} ({NOME_CRIT[x['criticidade_frequente']]})"]
              for x in m], {2, 3, 4, 5})

    if orgao:
        d.h(2, f"3. Ocorrências do órgão {orgao} (priorizadas)")
        lista = ocorrencias(c, comp, orgao)
        nm = nomes(c, [(comp, x["cod_orgao"], x["matricula"]) for x in lista if x["matricula"]]) if identificar else {}
        d.tabela(["#", "Regra", "Criticidade", "Nota", "Status", "Matrícula"] + (["Nome"] if identificar else [])
                 + ["Divergência", "Potencial", "Envolvido", "Responsável", "Triagem até", "Decisão até"],
                 [[x["id"], x["regra"], NOME_CRIT[x["criticidade"]], x["pontuacao"], x["status"], x["matricula"] or x["chave_pessoa"]]
                  + ([nm.get((comp, x["cod_orgao"], x["matricula"]), "")] if identificar else [])
                  + [x["descricao"], brl(x["valor_potencial_competencia"]), brl(x["valor_envolvido_competencia"]), x["responsavel"],
                     f"{x['prazo_triagem']:%d/%m/%Y}" if x["prazo_triagem"] else "", f"{x['prazo_decisao']:%d/%m/%Y}" if x["prazo_decisao"] else ""]
                  for x in lista], {3, 7 + identificar, 8 + identificar})

    qd = qualidade(c, comp)
    d.h(2, f"{4 if orgao else 3}. Qualidade de dados e calibração")
    d.tabela(["#", "Regra", "Achado", "Potencial", "Envolvido"],
             [[x["id"], x["regra"], x["descricao"], brl(x["pot_mes"]), brl(x["env_mes"])] for x in qd["qualidade"]], {3, 4})
    prom = catalogo.promocao()
    d.p(f"Precisão por regra (confirmadas ÷ decididas). Promoção a produção, sempre manual: {prom['decisoes_minimas']} decisões "
        f"ou mais e precisão de pelo menos {prom['precisao_minima']:.0%}.")
    d.tabela(["Regra", "Modo", "Geradas", "Confirmadas", "Descartadas", "Em aberto", "Precisão", "Apta a promover"],
             [[x["codigo"], x["modo"], num(x["geradas"]), num(x["confirmadas"]), num(x["descartadas"]), num(x["em_aberto"]),
               "—" if x["precisao"] is None else f"{x['precisao']:.1%}".replace(".", ","), "sim" if x["apta"] else f"não ({x['falta']})"]
              for x in qd["calibracao"]], {2, 3, 4, 5, 6})
    _rodape(d, cat)
    return d


def documento_ficha(f: dict, nome: str | None = None) -> Doc:
    i, dv, imp, cr, tr, res = f["identificacao"], f["divergencia"], f["impacto"], f["criticidade"], f["tratamento"], f["resultado"]
    d = Doc(f"Ficha da ocorrência #{i['id']}: {i['regra']}")
    d.h(2, "Identificação")
    d.tabela(["Campo", "Valor"], [["Código", i["chave"]], ["Regra e versão", f"{i['regra']} {i['regra_versao']} ({i['nome_regra']})"],
                                 ["Competências", f"{i['competencia_inicial']} a {i['competencia_final']}"],
                                 ["Órgão", f"{i['cod_orgao'] or ''} {(i['orgao'] or '').strip()}"], ["Matrícula", i["matricula"] or ""],
                                 ["Chave técnica da pessoa", i["chave_pessoa"] or ""]] + ([["Nome", nome]] if nome else [])
             + [["Trilhas", ", ".join(i["trilhas"] or [])], ["Modo da regra", i["modo"]]])
    d.h(2, "Divergência")
    d.tabela(["", ""], [["Encontrado", dv["encontrado"]], ["Esperado", dv["esperado"] or ""], ["O que a regra detecta", dv["regra"] or ""]])
    d.h(2, "Evidência (linhas de origem)")
    d.tabela(["#", "Conteúdo"], [[n + 1, "; ".join(f"{k}: {v}" for k, v in ev.items() if k != "memoria_calculo")]
                                 for n, ev in enumerate(f["evidencia"])])
    d.h(2, "Memória de cálculo")
    for linha in (f["memoria_calculo"] or "").splitlines():
        d.p(linha)
    d.h(2, "Impacto")
    d.tabela(["Competência", "Valor potencial", "Valor envolvido"],
             [[k, brl(v["valor_potencial"]), brl(v["valor_envolvido"])] for k, v in imp["por_competencia"].items()]
             + [[f"Total ({imp['meses']} mês(es); mensal atual {brl(imp['valor_mensal'])})", brl(imp["valor_potencial"]), brl(imp["valor_envolvido"])]],
             {1, 2})
    d.h(2, "Criticidade")
    fat = (cr["fatores"] or {})
    d.p(f"Classe **{NOME_CRIT.get(cr['classe'], cr['classe'])}**, nota {cr['pontuacao'] if cr['pontuacao'] is not None else '—'}"
        + (f" (pela nota seria {NOME_CRIT[fat['classe_pela_nota']]}; rebaixada por modo sombra)" if fat.get("rebaixada_por_sombra") else "")
        + (f" (limitada a {NOME_CRIT[fat['limitada_a']]})" if fat.get("limitada_a") else "") + ".")
    d.tabela(["Fator", "Detalhe", "Pontos"], [[k, "; ".join(f"{a}: {b}" for a, b in v.items() if a != "pontos"), v["pontos"]]
                                             for k, v in (fat.get("fatores") or {}).items()], {2})
    d.h(2, "Tratamento")
    d.tabela(["", ""], [["Solução recomendada", tr["solucao"]], ["Responsável", tr["responsavel"]],
                        ["Triagem até", f"{tr['prazo_triagem']:%d/%m/%Y}" if tr["prazo_triagem"] else ""],
                        ["Decisão até", f"{tr['prazo_decisao']:%d/%m/%Y}" if tr["prazo_decisao"] else ""]])
    d.h(2, "Histórico de decisões")
    d.tabela(["Quando", "Quem", "Ação", "Detalhe"], [[f"{h['quando']:%d/%m/%Y %H:%M}", h["ator"], h["acao"],
                                                      json.dumps(h["detalhe"], ensure_ascii=False)[:300]] for h in f["historico"]])
    d.h(2, "Resultado")
    d.tabela(["Status", "Valor validado", "Decisor"], [[res["status"], brl(res["valor_validado"]) if res["valor_validado"] is not None else "",
                                                       res["decisor"] or ""]], {1})
    _rodape(d, catalogo.carregar())
    return d


def csv_texto(cab: list[str], linhas: list[list]) -> str:
    """CSV para Excel em português: ponto e vírgula, decimal com vírgula, BOM UTF-8."""
    s = io.StringIO()
    w = csv.writer(s, delimiter=";", lineterminator="\r\n")
    w.writerow(cab)
    w.writerows(linhas)
    return "\ufeff" + s.getvalue()


def csv_matriz(m: list[dict]) -> str:
    cab = ["regra", "nome", "versao", "ocorrencias", "vinculos", "valor_potencial", "valor_envolvido", "evidencia_tipica",
           "solucao", "responsavel", "criticidade_frequente", "prazo_triagem_dias_uteis", "prazo_decisao_dias_uteis"]
    return csv_texto(cab, [[_num_csv(x[k]) if k.startswith("valor") else x[k] for k in cab] for x in m])


def csv_ocorrencias(lista: list[dict], nm: dict | None = None, comp: str = "") -> str:
    cab = ["id", "regra", "regra_versao", "criticidade", "pontuacao", "status", "competencia_inicial", "competencia_final", "meses",
           "cod_orgao", "matricula", "chave_pessoa", "descricao", "valor_potencial_competencia", "valor_envolvido_competencia",
           "valor_potencial", "valor_envolvido", "responsavel", "prazo_triagem", "prazo_decisao"]
    linhas = []
    for x in lista:
        l = [_num_csv(x[k]) if k.startswith("valor") else (f"{x[k]:%Y-%m-%d}" if k.startswith("prazo") and x[k] else x[k]) for k in cab]
        if nm is not None:
            l.append(nm.get((comp, x["cod_orgao"], x["matricula"]), ""))
        linhas.append(l)
    return csv_texto(cab + (["nome"] if nm is not None else []), linhas)


# ------------------------------------------------------------------ gravação em arquivos

def gerar(c: Leitura, comp: str, orgao: str | None = None, formatos=("md", "csv", "html"), saida: Path | None = None,
          identificar: bool = False, fichas: int = 50) -> list[Path]:
    """Grava os arquivos em `saida` (padrão dados/relatorios/AAAA-MM/) e devolve a lista.

    Fichas (JSON e, com html, HTML) das `fichas` ocorrências de maior nota da competência (ou do órgão) e de todas
    as Críticas e Altas.
    """
    pasta = Path(saida) if saida else PASTA / comp
    pasta.mkdir(parents=True, exist_ok=True)
    sufixo = comp + (f"_orgao_{orgao}" if orgao else "") + ("_identificado" if identificar else "")
    feitos = []

    def grava(nome: str, texto: str):
        p = pasta / nome
        p.write_text(texto, encoding="utf-8", newline="")
        feitos.append(p)

    doc = documento(c, comp, orgao, identificar)
    if "md" in formatos:
        grava(f"relatorio_{sufixo}.md", doc.md())
    if "html" in formatos:
        grava(f"relatorio_{sufixo}.html", doc.html())
    lista = ocorrencias(c, comp, orgao)
    nm = nomes(c, [(comp, x["cod_orgao"], x["matricula"]) for x in lista if x["matricula"]]) if identificar else None
    if "csv" in formatos:
        grava(f"matriz_{sufixo}.csv", csv_matriz(matriz(c, comp, orgao)))
        grava(f"ocorrencias_{sufixo}.csv", csv_ocorrencias(lista, nm, comp))
    escolhidas = sorted(lista, key=lambda x: (-(x["pontuacao"] or 0), x["id"]))[:fichas]
    escolhidas += [x for x in lista if x["criticidade"] in ("critica", "alta") and x not in escolhidas]
    for x in escolhidas:
        f = ficha(c, x["id"])
        nome = nm.get((f["identificacao"]["competencia_final"], x["cod_orgao"], x["matricula"])) if nm else None
        if nm is not None and nome is None and x["matricula"]:
            nome = nomes(c, [(f["identificacao"]["competencia_final"], x["cod_orgao"], x["matricula"])]).get(
                (f["identificacao"]["competencia_final"], x["cod_orgao"], x["matricula"]))
        base = f"fichas{'_identificadas' if identificar else ''}/ocorrencia_{x['id']}"
        (pasta / base).parent.mkdir(exist_ok=True)
        grava(f"{base}.json", json.dumps(f | ({"nome": nome} if nome else {}), ensure_ascii=False, indent=2, default=str))
        if "html" in formatos:
            grava(f"{base}.html", documento_ficha(f, nome).html())
    return feitos


# ------------------------------------------------------------------ índice para publicação

def _a(href: str, texto: str) -> str:
    return f'<a href="{html.escape(href)}">{html.escape(texto)}</a>'


ARQ_EXPLICACAO = "como_ler_o_relatorio.html"


def explicacao() -> Doc:
    """Página fixa que explica o relatório e a ficha (mesmo conteúdo da seção do LEIAME), para quem lê sem acesso ao código."""
    def ul(itens: list[str]) -> str:
        def inline(t: str) -> str:
            return "".join(f"<strong>{x}</strong>" if i % 2 else x for i, x in enumerate(html.escape(t).split("**")))
        return "<ul>" + "".join(f"<li>{inline(i)}</li>" for i in itens) + "</ul>"

    d = Doc("Como ler o relatório da varredura da folha")
    d.p(AVISO)
    d.h(2, "O que é")
    d.p("A varredura compara a folha de cada competência com o que se espera dela e registra **ocorrências**: pontos em que a "
        "folha diverge do esperado. Cada relatório mostra o que está diferente, quanto isso representa, com que evidência, "
        "qual a solução recomendada e quem responde por ela. Os relatórios não trazem nome de servidor.")
    d.h(2, "Seções do relatório")
    d.bruto(ul([
        "**1. Relatório executivo:** folha analisada, número de ocorrências, valores potencial e envolvido, órgãos e regras de "
        "maior impacto, evolução das últimas competências e as decisões que exigem a liderança.",
        "**2. Matriz de divergências e soluções:** uma linha por regra, com a divergência, a evidência típica, a solução "
        "recomendada, o responsável e os prazos (em dias úteis) de triagem e de decisão.",
        "**3. Ocorrências do órgão** (só no relatório de um órgão): a lista priorizada pela nota.",
        "**Qualidade de dados e calibração:** problemas de cadastro e, por regra, quantas ocorrências foram confirmadas ou "
        "descartadas e se a regra já pode sair do modo sombra.",
    ]))
    d.h(2, "Valor potencial e valor envolvido")
    d.p(NOTA_VALORES)
    d.p("As duas colunas ficam sempre separadas e o valor envolvido nunca entra na soma do potencial. Ocorrência **superada** "
        "(a regra não encontrou mais o fato) não entra no relatório.")
    d.h(2, "Criticidade e modo sombra")
    d.p("Cada ocorrência recebe uma **nota** e, por ela, uma classe: Crítica, Alta, Média ou Baixa. Enquanto uma regra está em "
        "**modo sombra** (precisão ainda não validada com a Folha), o que seria Crítica ou Alta aparece como Média, e a ficha "
        "mostra a classe pela nota. A promoção da regra a produção é sempre uma decisão humana.")
    d.h(2, "Arquivos gerados por competência")
    d.tabela(["Arquivo", "Conteúdo"], [
        ["relatorio_AAAA-MM.html e .md", "O relatório completo. O HTML abre com duplo clique, sem depender de nada externo"],
        ["matriz_AAAA-MM.csv, ocorrencias_AAAA-MM.csv", "Para planilha: ponto e vírgula, decimal com vírgula"],
        ["fichas/ocorrencia_<id>.html e .json", "A ficha de cada ocorrência: as 50 de maior nota e todas as Críticas e Altas"],
    ])
    d.p("Na competência, cada ocorrência conta uma vez e só com o que contribuiu naquele mês.")
    d.h(2, "Como ler uma ficha")
    d.p("A ficha tem oito partes:")
    d.bruto(ul([
        "**1. Identificação:** código (chave), regra e versão, competências, órgão, matrícula ou chave técnica da pessoa, "
        "trilhas e modo.",
        "**2. Divergência:** o **encontrado** (descrição do achado) ao lado do **esperado** (campo esperado do catálogo).",
        "**3. Evidência:** as linhas de origem (competência, órgão, matrícula, componentes e valores, sem nome), mais blocos "
        "como o grupo comparável (estatísticas do grupo), o histórico do vínculo, a regra sobreposta (outra regra que apontou o "
        "mesmo fato e entrou só como evidência) e a limitação (por exemplo, homônimos na chave da pessoa).",
        "**4. Memória de cálculo:** uma linha por competência, com os números usados e o limite aplicado, para refazer a conta à mão.",
        "**5. Impacto:** valor potencial e valor envolvido por competência, o total e o valor mensal atual.",
        "**6. Criticidade:** a classe e a nota, com cada fator e seus pontos; se foi rebaixada por estar em sombra; "
        "se foi limitada pelo teto da regra.",
        "**7. Tratamento:** solução recomendada, responsável e prazos.",
        "**8. Histórico e resultado:** os eventos (gerada, atualizada, decisões, manifestação), o status, o valor validado e o decisor.",
    ]))
    d.h(2, "Cuidados")
    d.bruto(ul([
        "Uma ocorrência é um indício a verificar, não uma conclusão. Nada aqui autoriza suspensão, desconto ou cobrança sem "
        "análise, notificação do servidor e prazo de manifestação.",
        "Os relatórios não têm nome, mas têm matrícula e valores: guarde-os em local com acesso controlado.",
    ]))
    return d


def indice(pasta: Path = PASTA) -> Path:
    """Grava `pasta/index.html` com links para os relatórios, CSVs e fichas já gerados (só lê arquivos, não o banco).

    Arquivos identificados (`_identificado`, `fichas_identificadas/`) ficam de fora: têm nomes e não são publicados.
    """
    doc = Doc("Varredura da folha: relatórios")
    doc.p("Relatórios pseudonimizados (sem nome de servidor). " + AVISO)
    doc.bruto(f'<p>{_a(ARQ_EXPLICACAO, "Como ler o relatório e a ficha de ocorrência")}: explicação das seções, dos valores e da ficha.</p>')
    comps = sorted((d for d in pasta.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}", d.name)), reverse=True)
    if not comps:
        doc.p("Nenhum relatório gerado ainda.")
    for d in comps:
        fichas = []
        for j in sorted((d / "fichas").glob("ocorrencia_*.json")):
            f = json.loads(j.read_text(encoding="utf-8"))
            fichas.append((f, j.with_suffix(".html")))
        nome_orgao = {f["identificacao"]["cod_orgao"]: f["identificacao"]["orgao"] for f, _ in fichas if f["identificacao"].get("orgao")}
        linhas = []
        for h in sorted(d.glob("relatorio_*.html")):
            m = re.fullmatch(r"relatorio_(\d{4}-\d{2})(?:_orgao_(\w+))?\.html", h.name)
            if not m:  # _identificado e outros fora do padrão
                continue
            org = m.group(2)
            sufixo = h.name[len("relatorio_"):-len(".html")]
            abrang = f"Órgão {org}" + (f" — {nome_orgao[org]}" if org in nome_orgao else "") if org else "Todo o governo"
            arqs = [(f"{d.name}/{h.name}", "HTML")] + [(f"{d.name}/{n}", r) for n, r in
                    ((f"relatorio_{sufixo}.md", "Markdown"), (f"matriz_{sufixo}.csv", "Matriz (CSV)"),
                     (f"ocorrencias_{sufixo}.csv", "Ocorrências (CSV)")) if (d / n).exists()]
            linhas.append((org is not None, org or "", f"<tr><td>{html.escape(abrang)}</td><td>{' · '.join(_a(u, r) for u, r in arqs)}</td></tr>"))
        doc.h(2, f"Competência {d.name}")
        doc.bruto('<div class="t"><table><thead><tr><th>Relatório</th><th>Arquivos</th></tr></thead><tbody>'
                  + ("".join(l for *_, l in sorted(linhas)) or '<tr><td colspan="2">nenhum</td></tr>') + "</tbody></table></div>")
        if fichas:
            fichas.sort(key=lambda x: (-(x[0]["criticidade"].get("pontuacao") or 0), x[0]["identificacao"]["id"]))
            trs = "".join(
                f'<tr><td>{_a(f"{d.name}/fichas/{h.name}", "#" + str(f["identificacao"]["id"])) if h.exists() else f["identificacao"]["id"]}</td>'
                f'<td>{html.escape(f["identificacao"]["regra"])}</td><td>{html.escape(f["identificacao"].get("cod_orgao") or "—")}</td>'
                f'<td>{html.escape(f["identificacao"].get("matricula") or "—")}</td>'
                f'<td class=n>{f["criticidade"].get("pontuacao") or 0:.1f}</td><td>{html.escape(f["divergencia"]["encontrado"])}</td></tr>'
                for f, h in fichas)
            doc.bruto(f"<details><summary>Fichas de ocorrência ({num(len(fichas))}), da maior nota para a menor</summary>"
                      '<div class="t"><table><thead><tr><th>#</th><th>Regra</th><th>Órgão</th><th>Matrícula</th><th class=n>Nota</th>'
                      f"<th>Divergência</th></tr></thead><tbody>{trs}</tbody></table></div></details>")
    doc.p(f"Índice gerado em {datetime.now():%d/%m/%Y %H:%M} por python main.py varredura indice.")
    saida = pasta / "index.html"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / ARQ_EXPLICACAO).write_text(explicacao().html(), encoding="utf-8", newline="")
    saida.write_text(doc.html(), encoding="utf-8", newline="")
    return saida
