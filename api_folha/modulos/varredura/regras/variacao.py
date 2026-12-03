"""Regras de variação (L), de componentes (I) e de verbas eventuais e judiciais (H).

São desvios estatísticos ou de histórico: valor envolvido (só o H-02 calcula potencial) e nunca decidem nada.
Base comum: `serie_vinculo`, uma CTE com o vínculo (órgão + matrícula) por competência e os valores do mês
anterior via LAG. `consecutivo` só é verdadeiro quando o mês anterior é o imediatamente anterior: se faltar um
mês, não se compara com um anterior distante.
"""
from nucleo.modelo import COMPONENTES
from nucleo.normalizacao import normalizar_situacao
from nucleo.postgres import Leitura
from ..regra import Achado
from .qualidade import _brl
from .teto import _anterior

PROVENTOS = [c for c, n in COMPONENTES.items() if n == "provento"]
ANTERIOR_SQL = "to_char(to_date(competencia, 'YYYY-MM') - interval '1 month', 'YYYY-MM')"
MES_SQL = "(left(competencia, 4)::int * 12 + right(competencia, 2)::int)"


def _componentes(nomes, permitidos=PROVENTOS) -> list[str]:
    """Nome de componente vira identificador no SQL: só aceita os da lista fixa."""
    ruins = [n for n in nomes if n not in permitidos]
    if ruins:
        raise ValueError(f"componentes inválidos: {ruins}")
    return list(nomes)


# Janela por vínculo com comparação de bytes: a collation do banco (Portuguese_Brazil) deixa a ordenação de
# 2,3 milhões de chaves de texto ~3× mais lenta, e a ordem só serve para agrupar o vínculo.
JANELA_VINCULO = 'PARTITION BY cod_orgao COLLATE "C", matricula COLLATE "C" ORDER BY competencia COLLATE "C"'


def serie_vinculo(e: str, colunas: list[str], extras: dict[str, str] | None = None) -> str:
    """CTEs `v` (vínculo por competência, linhas repetidas somadas) e `s` (com `<coluna>_ant` e `consecutivo`).

    Primeiro %s: lista de competências lidas (a janela mais o mês anterior a ela).
    Só números: o texto (órgão, cargo, situação) e os componentes do detalhe vêm de `detalhe_vinculo`, só para
    os candidatos. Com tudo junto, 9 meses levavam 41 s (agregação e ordenação em disco); assim, 15 s.
    ponytail: recalculada por regra (a transação das regras é READ ONLY e não aceita tabela temporária).
    """
    exprs = {**{c: c for c in colunas}, **(extras or {})}
    soma = ", ".join(f"sum({x}) AS {a}" for a, x in exprs.items())
    lags = ", ".join(f"lag({a}) OVER w AS {a}_ant" for a in exprs)
    return f"""v AS (SELECT competencia, cod_orgao, matricula, {soma}
                     FROM "{e}".remuneracao WHERE competencia = ANY(%s) GROUP BY 1, 2, 3),
               s AS (SELECT v.*, COALESCE(lag(competencia) OVER w = {ANTERIOR_SQL}, false) AS consecutivo,
                            lag(competencia) OVER w AS competencia_ant, {lags}
                     FROM v WINDOW w AS ({JANELA_VINCULO}))"""


def detalhe_vinculo(e: str, colunas: list[str], anterior: bool = True) -> str:
    """CTE `d`: texto e `colunas` somadas dos vínculos de `cand` (CTE com competencia, cod_orgao, matricula e
    competencia_ant), na competência e, com `anterior`, também no mês anterior."""
    chaves = "SELECT competencia, cod_orgao, matricula FROM cand" + (
        " UNION SELECT competencia_ant, cod_orgao, matricula FROM cand" if anterior else "")
    somas = "".join(f", sum(r.{c}) AS {c}" for c in colunas)
    return f"""d AS (SELECT r.competencia, r.cod_orgao, r.matricula, max(r.orgao) AS orgao, max(r.chave_pessoa) AS chave_pessoa,
                            max(r.cargo) AS cargo, max(r.situacao) AS situacao{somas}
                     FROM "{e}".remuneracao r JOIN ({chaves}) k USING (competencia, cod_orgao, matricula) GROUP BY 1, 2, 3)"""


def _base(parametros: dict) -> tuple[str, list[str]]:
    """Valor comparado por L-01 e L-02: bruto sem os componentes de `componentes_excluidos` (13º e férias caem em
    verbas eventuais e explicam a maior parte das variações; as regras H e I olham esses componentes)."""
    excl = _componentes(parametros.get("componentes_excluidos", []))
    return "bruto" + "".join(f" - {x}" for x in excl), excl


def _leitura(competencias: list[str]) -> list[str]:
    return [_anterior(competencias[0])] + competencias


def _pct(novo: float, antigo: float) -> float:
    return (novo - antigo) / antigo * 100 if antigo else 0.0


def _vinculo(r: dict, **kw) -> dict:
    """Campos de identificação do achado a partir de uma linha da série."""
    return dict(cod_orgao=r["cod_orgao"], orgao=r["orgao"], matricula=r["matricula"], chave_pessoa=r["chave_pessoa"],
                competencia=r["competencia"], **kw)


class L01:
    """Base do vínculo (bruto − `componentes_excluidos`) variou mais que `variacao_percentual` E mais que `piso_absoluto`
    sobre o mês anterior consecutivo. Com `so_aumentos`, só aumentos. Valor envolvido = |variação|.
    A memória mostra os componentes que mais explicam a variação.
    """
    codigo = "L-01"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        pct, piso = float(parametros.get("variacao_percentual", 0.40)), float(parametros.get("piso_absoluto", 3000))
        expr, excl = _base(parametros)
        sentido = "base - base_ant" if parametros.get("so_aumentos", True) else "abs(base - base_ant)"
        saida = []
        c.lote()
        atual = ", ".join(f"d.{k}" for k in PROVENTOS)
        ant = ", ".join(f"a.{k} AS {k}_ant" for k in PROVENTOS)
        for r in c.linhas(f"""WITH {serie_vinculo(c.e, ["bruto"], {"base": expr})},
                cand AS (SELECT * FROM s WHERE competencia = ANY(%s) AND consecutivo AND base_ant > 0
                           AND {sentido} >= %s AND {sentido} > %s * base_ant),
                {detalhe_vinculo(c.e, PROVENTOS)}
                SELECT cand.*, d.orgao, d.chave_pessoa, d.cargo, d.situacao, {atual}, {ant}
                FROM cand JOIN d USING (competencia, cod_orgao, matricula)
                JOIN d a ON a.competencia = cand.competencia_ant AND a.cod_orgao = cand.cod_orgao AND a.matricula = cand.matricula
                ORDER BY competencia, cod_orgao, matricula""", [_leitura(competencias), competencias, piso, pct]):
            delta = round(r["base"] - r["base_ant"], 2)
            comps = sorted(((k, round(r[k] - r[f"{k}_ant"], 2)) for k in PROVENTOS if k not in excl), key=lambda x: -abs(x[1]))
            explica = [(k, d) for k, d in comps if d][:3]
            saida.append(Achado(
                **_vinculo(r), chave_fato=f"{r['cod_orgao']}|{r['matricula']}", componente="bruto",
                descricao=(f"{'Bruto' if not excl else 'Bruto sem ' + ', '.join(excl)} variou {_pct(r['base'], r['base_ant']):+.0f}% "
                           f"(R$ {_brl(r['base_ant'])} → R$ {_brl(r['base'])})"),
                evidencia=[{"competencia": r["competencia_ant"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "bruto": r["bruto_ant"], **{k: r[f"{k}_ant"] for k in PROVENTOS if r[f"{k}_ant"]}},
                           {"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "cargo": r["cargo"], "situacao": r["situacao"], "bruto": r["bruto"],
                            **{k: r[k] for k in PROVENTOS if r[k]}}],
                valor_envolvido=abs(delta), trilhas=["AUD-089", "AUD-092"],
                memoria_calculo=(f"base = {expr}; {r['competencia_ant']} = {r['base_ant']:.2f} (bruto {r['bruto_ant']:.2f}); "
                                 f"{r['competencia']} = {r['base']:.2f} (bruto {r['bruto']:.2f}); "
                                 f"variação {delta:+.2f} ({_pct(r['base'], r['base_ant']):+.1f}%), limites {pct:.0%} e "
                                 f"R$ {piso:.2f}. Maiores variações por componente: "
                                 + ", ".join(f"{k} {d:+.2f}" for k, d in explica) + f". Valor envolvido = |variação| = R$ {abs(delta):.2f}")))
        return saida


class L02:
    """Bruto acima de mediana + k × MAD do grupo comparável (órgão + cargo + situação normalizada), grupo com
    `grupo_minimo` vínculos ou mais. Compara a base (bruto − `componentes_excluidos`). Grupo com MAD zero (todos iguais) fica de fora: qualquer diferença viraria
    alerta. MAD menor que `mad_minimo_relativo` da mediana (grupos de salário quase igual, como postos militares)
    usa esse piso: sem ele, R$ 100 de diferença num grupo homogêneo vira alerta. Valor envolvido = base − limite.
    """
    codigo = "L-02"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        k, minimo = float(parametros.get("k_mad", 6.0)), int(parametros.get("grupo_minimo", 30))
        mad_min = float(parametros.get("mad_minimo_relativo", 0.05))
        expr, excl = _base(parametros)
        textos = [r["situacao"] for r in c.linhas(
            f'SELECT DISTINCT situacao FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND situacao IS NOT NULL', [competencias])]
        saida = []
        for r in c.linhas(f"""
                WITH sit(texto, categoria) AS (SELECT * FROM unnest(%s::text[], %s::text[])),
                b AS (SELECT r.competencia, r.cod_orgao, r.orgao, r.matricula, r.chave_pessoa, COALESCE(r.cargo, '') AS cargo,
                             r.situacao, COALESCE(sit.categoria, '') AS categoria, r.bruto, {expr.replace("bruto", "r.bruto")} AS base
                      FROM "{c.e}".remuneracao r LEFT JOIN sit ON sit.texto = r.situacao WHERE r.competencia = ANY(%s)),
                g AS (SELECT competencia, cod_orgao, cargo, categoria, count(*) AS n,
                             percentile_cont(0.5) WITHIN GROUP (ORDER BY base) AS mediana
                      FROM b GROUP BY 1, 2, 3, 4 HAVING count(*) >= %s),
                m0 AS (SELECT g.competencia, g.cod_orgao, g.cargo, g.categoria, g.n, g.mediana,
                             percentile_cont(0.5) WITHIN GROUP (ORDER BY abs(b.base - g.mediana)) AS mad_bruto,
                             max(b.base) AS maximo
                      FROM g JOIN b USING (competencia, cod_orgao, cargo, categoria) GROUP BY 1, 2, 3, 4, 5, 6),
                m AS (SELECT m0.*, greatest(mad_bruto, %s * mediana) AS mad FROM m0 m0)
                SELECT b.*, m.n, round(m.mediana::numeric, 2) AS mediana, round(m.mad::numeric, 2) AS mad, round(m.mad_bruto::numeric, 2) AS mad_bruto,
                       round((m.mediana + %s * m.mad)::numeric, 2) AS limite, m.maximo
                FROM b JOIN m USING (competencia, cod_orgao, cargo, categoria)
                WHERE m.mad > 0 AND b.base > m.mediana + %s * m.mad
                ORDER BY competencia, cod_orgao, matricula""",
                [textos, [normalizar_situacao(t) for t in textos], competencias, minimo, mad_min, k, k]):
            excesso = round(r["base"] - r["limite"], 2)
            grupo = {"tipo": "grupo_comparavel", "cod_orgao": r["cod_orgao"], "cargo": r["cargo"], "situacao_normalizada": r["categoria"],
                     "vinculos": r["n"], "mediana": r["mediana"], "mad": r["mad"], "mad_observado": r["mad_bruto"], "k": k, "limite": r["limite"], "maximo": r["maximo"]}
            saida.append(Achado(
                **_vinculo(r), chave_fato=f"{r['cod_orgao']}|{r['matricula']}", componente="bruto",
                descricao=(f"{'Bruto' if not excl else 'Bruto sem ' + ', '.join(excl)} R$ {_brl(r['base'])} acima do padrão do grupo ({r['n']} vínculos de '{r['cargo']}', "
                           f"mediana R$ {_brl(r['mediana'])})"),
                evidencia=[{"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "cargo": r["cargo"], "situacao": r["situacao"], "bruto": r["bruto"], "base": r["base"]}, grupo],
                valor_envolvido=excesso, trilhas=["AUD-093"],
                memoria_calculo=(f"grupo = órgão {r['cod_orgao']} + cargo '{r['cargo']}' + situação '{r['categoria']}' "
                                 f"({r['n']} vínculos); mediana {r['mediana']:.2f}, MAD {r['mad_bruto']:.2f}"
                                 + (f" (piso {mad_min:.0%} da mediana: {r['mad']:.2f})" if r["mad"] > r["mad_bruto"] else "")
                                 + f"; limite = mediana + "
                                 f"{k:g} × MAD = {r['limite']:.2f}; base ({expr}) {r['base']:.2f}; valor envolvido = base - limite "
                                 f"= R$ {excesso:.2f}")))
        return saida


class L03:
    """Total bruto do órgão cresceu mais que `variacao_percentual` sobre o mês anterior, e o bruto médio por vínculo
    também (o número de vínculos não explica). Só órgãos com `vinculos_minimos`. Informativo; valor envolvido = crescimento.
    """
    codigo = "L-03"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        lim, minimo = float(parametros.get("variacao_percentual", 0.15)), int(parametros.get("vinculos_minimos", 30))
        somas = ", ".join(f"sum({p}) AS {p}" for p in PROVENTOS)
        lags = ", ".join(f"lag({p}) OVER w AS {p}_ant" for p in PROVENTOS)
        saida = []
        for r in c.linhas(f"""
                WITH o AS (SELECT competencia, cod_orgao, max(orgao) AS orgao, count(*) AS n, sum(bruto) AS total, {somas}
                           FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) GROUP BY 1, 2),
                s AS (SELECT o.*, COALESCE(lag(competencia) OVER w = {ANTERIOR_SQL}, false) AS consecutivo,
                             lag(competencia) OVER w AS competencia_ant, lag(n) OVER w AS n_ant, lag(total) OVER w AS total_ant, {lags}
                      FROM o WINDOW w AS (PARTITION BY cod_orgao COLLATE "C" ORDER BY competencia COLLATE "C"))
                SELECT * FROM s WHERE competencia = ANY(%s) AND consecutivo AND n_ant >= %s AND total_ant > 0
                  AND total > total_ant * (1 + %s) AND total / n > total_ant / n_ant * (1 + %s)
                ORDER BY competencia, cod_orgao""", [_leitura(competencias), competencias, minimo, lim, lim]):
            delta = round(r["total"] - r["total_ant"], 2)
            media, media_ant = r["total"] / r["n"], r["total_ant"] / r["n_ant"]
            comps = sorted(((p, round(r[p] - r[f"{p}_ant"], 2)) for p in PROVENTOS), key=lambda x: -abs(x[1]))[:3]
            saida.append(Achado(
                competencia=r["competencia"], cod_orgao=r["cod_orgao"], orgao=r["orgao"], chave_fato=r["cod_orgao"],
                descricao=f"Total do órgão cresceu {_pct(r['total'], r['total_ant']):+.0f}% (R$ {_brl(delta)}), vínculos {r['n_ant']} → {r['n']}",
                evidencia=[{"tipo": "serie_orgao", "competencia": r["competencia_ant"], "vinculos": r["n_ant"], "total": r["total_ant"],
                            "media": round(media_ant, 2)},
                           {"tipo": "serie_orgao", "competencia": r["competencia"], "vinculos": r["n"], "total": r["total"],
                            "media": round(media, 2), "variacao_por_componente": dict(comps)}],
                valor_envolvido=delta, trilhas=["AUD-094"],
                memoria_calculo=(f"total {r['competencia_ant']} = {r['total_ant']:.2f} ({r['n_ant']} vínculos, média {media_ant:.2f}); "
                                 f"{r['competencia']} = {r['total']:.2f} ({r['n']} vínculos, média {media:.2f}); crescimento do total "
                                 f"{_pct(r['total'], r['total_ant']):+.1f}% e da média {_pct(media, media_ant):+.1f}% (limite {lim:.0%}). "
                                 "Componentes que mais cresceram: " + ", ".join(f"{p} {d:+.2f}" for p, d in comps)
                                 + f". Valor envolvido = crescimento do total = R$ {delta:.2f}")))
        return saida


class I01:
    """Componente do vínculo que aparece pela primeira vez (nas competências carregadas) ou acima de média + k × desvio
    do próprio histórico. Nos dois casos exige `historico_minimo` competências anteriores do vínculo: sem isso, todo
    vínculo novo teria tudo "pela primeira vez". Valor abaixo de `piso_absoluto` não entra, e na faixa o valor também
    precisa passar a média em `piso_absoluto` (histórico constante tem desvio zero).
    Valor envolvido = valor do componente na competência.
    """
    codigo = "I-01"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        k, hist = float(parametros.get("k_desvio", 4.0)), int(parametros.get("historico_minimo", 6))
        piso = float(parametros.get("piso_absoluto", 1000.0))
        nomes = _componentes(parametros.get("componentes", []))
        if not nomes:
            return []
        valores = ", ".join(f"('{n}', {n})" for n in nomes)
        caso = "CASE a.componente " + " ".join(f"WHEN '{n}' THEN h.{n}" for n in nomes) + " END"
        saida = []
        # Só os pares (vínculo, componente) com valor na janela; o histórico é lido só para eles.
        # ponytail: linhas repetidas da mesma matrícula (Q-03) entram como meses a mais na média; count(DISTINCT) protege o mínimo.
        for r in c.linhas(f"""
                WITH a AS (SELECT r.competencia, r.cod_orgao, r.matricula, max(r.orgao) AS orgao, max(r.chave_pessoa) AS chave_pessoa,
                                  x.componente, sum(x.valor) AS valor
                           FROM "{c.e}".remuneracao r CROSS JOIN LATERAL (VALUES {valores}) AS x(componente, valor)
                           WHERE r.competencia = ANY(%s) AND x.valor > 0 GROUP BY 1, 2, 3, 6 HAVING sum(x.valor) >= %s),
                h AS (SELECT a.competencia, a.cod_orgao, a.matricula, a.componente,
                             count(DISTINCT h.competencia) AS n_hist, max({caso}) AS max_hist,
                             avg({caso}) AS media, stddev_pop({caso}) AS desvio
                      FROM a JOIN "{c.e}".remuneracao h ON h.cod_orgao = a.cod_orgao AND h.matricula = a.matricula
                                                       AND h.competencia < a.competencia
                      GROUP BY 1, 2, 3, 4)
                SELECT a.*, h.n_hist, round(h.max_hist, 2) AS max_hist, round(h.media, 2) AS media, round(h.desvio, 2) AS desvio
                FROM a JOIN h USING (competencia, cod_orgao, matricula, componente)
                WHERE h.n_hist >= %s AND (h.max_hist <= 0 OR (a.valor > h.media + %s * h.desvio AND a.valor - h.media >= %s))
                ORDER BY competencia, cod_orgao, matricula, componente""", [competencias, piso, hist, k, piso]):
            novo = r["max_hist"] <= 0
            limite = round(r["media"] + k * r["desvio"], 2)
            saida.append(Achado(
                **_vinculo(r), chave_fato=f"{r['cod_orgao']}|{r['matricula']}|{r['componente']}", componente=r["componente"],
                descricao=(f"{r['componente']} R$ {_brl(r['valor'])} pela primeira vez em {r['n_hist']} competências do vínculo" if novo else
                           f"{r['componente']} R$ {_brl(r['valor'])} acima da faixa histórica (média R$ {_brl(r['media'])})"),
                evidencia=[{"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "componente": r["componente"], "valor": r["valor"]},
                           {"tipo": "historico_do_vinculo", "competencias": r["n_hist"], "maximo": r["max_hist"],
                            "media": r["media"], "desvio": r["desvio"], "limite": None if novo else limite}],
                valor_envolvido=r["valor"], trilhas=["AUD-064", "AUD-069"],
                memoria_calculo=((f"{r['componente']} = {r['valor']:.2f}; nas {r['n_hist']} competências anteriores carregadas o "
                                  "vínculo nunca recebeu este componente") if novo else
                                 (f"{r['componente']} = {r['valor']:.2f}; histórico de {r['n_hist']} competências: média "
                                  f"{r['media']:.2f}, desvio {r['desvio']:.2f}; limite = média + {k:g} × desvio = {limite:.2f}"))
                                + f". Valor envolvido = valor do componente = R$ {r['valor']:.2f}"))
        return saida


class I02:
    """Total de um componente no governo todo cresceu mais que `variacao_percentual` sobre o mês anterior consecutivo."""
    codigo = "I-02"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        lim = float(parametros.get("variacao_percentual", 0.25))
        nomes = _componentes(parametros.get("componentes", PROVENTOS))
        tot = {(r["competencia"], n): (r[n], r[f"{n}_linhas"]) for r in c.linhas(
            f"""SELECT competencia, {", ".join(f"sum({n}) AS {n}, count(*) FILTER (WHERE {n} <> 0) AS {n}_linhas" for n in nomes)}
                FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) GROUP BY 1""", [_leitura(competencias)]) for n in nomes}
        saida = []
        for comp in competencias:
            ant = _anterior(comp)
            for n in nomes:
                if (comp, n) not in tot or (ant, n) not in tot:
                    continue  # mês anterior não carregado: não compara com um anterior distante
                (v, ln), (va, lna) = tot[(comp, n)], tot[(ant, n)]
                if va <= 0 or v <= va * (1 + lim):
                    continue
                delta = round(v - va, 2)
                saida.append(Achado(
                    competencia=comp, chave_fato=n, componente=None,
                    descricao=f"Total de {n} no governo cresceu {_pct(v, va):+.0f}% (R$ {_brl(va)} → R$ {_brl(v)})",
                    evidencia=[{"tipo": "serie_componente", "componente": n, "competencia": ant, "total": va, "linhas": lna},
                               {"tipo": "serie_componente", "componente": n, "competencia": comp, "total": v, "linhas": ln}],
                    valor_envolvido=delta, trilhas=["AUD-072"],
                    memoria_calculo=(f"total de {n}: {ant} = {va:.2f} ({lna} linhas), {comp} = {v:.2f} ({ln} linhas); "
                                     f"crescimento {_pct(v, va):+.1f}% (limite {lim:.0%}). Valor envolvido = R$ {delta:.2f}")))
        return saida


class H01:
    """Verba judicial, eventual ou de descontos a maior acima de `multiplo_basica` vezes a remuneração básica do vínculo.

    Só vínculos com remuneração básica positiva: sem básica não há referência (pensões e cedidos ficam de fora).
    Valor envolvido = valor do componente.
    """
    codigo = "H-01"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        mult = float(parametros.get("multiplo_basica", 3.0))
        nomes = _componentes(parametros.get("componentes", []))
        if not nomes:
            return []
        valores = ", ".join(f"('{n}', {n})" for n in nomes)
        saida = []
        for r in c.linhas(f"""
                WITH v AS (SELECT competencia, cod_orgao, matricula, max(orgao) AS orgao, max(chave_pessoa) AS chave_pessoa,
                                  max(cargo) AS cargo, max(situacao) AS situacao, sum(remuneracao_basica) AS basica,
                                  {", ".join(f"sum({n}) AS {n}" for n in nomes)}
                           FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND ({" OR ".join(f"{n} > 0" for n in nomes)})
                           GROUP BY 1, 2, 3)
                SELECT v.competencia, v.cod_orgao, v.matricula, v.orgao, v.chave_pessoa, v.cargo, v.situacao, v.basica,
                       x.componente, x.valor
                FROM v CROSS JOIN LATERAL (VALUES {valores}) AS x(componente, valor)
                WHERE v.basica > 0 AND x.valor > %s * v.basica
                ORDER BY 1, 2, 3, x.componente""", [competencias, mult]):
            vezes = r["valor"] / r["basica"]
            saida.append(Achado(
                **_vinculo(r), chave_fato=f"{r['cod_orgao']}|{r['matricula']}|{r['componente']}", componente=r["componente"],
                descricao=f"{r['componente']} R$ {_brl(r['valor'])} = {vezes:.1f}× a remuneração básica (R$ {_brl(r['basica'])})",
                evidencia=[{"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "cargo": r["cargo"], "situacao": r["situacao"], "remuneracao_basica": r["basica"],
                            r["componente"]: r["valor"]}],
                valor_envolvido=r["valor"], trilhas=["AUD-056", "AUD-063"],
                memoria_calculo=(f"{r['componente']} = {r['valor']:.2f}; remuneração básica = {r['basica']:.2f}; razão {vezes:.2f} "
                                 f"(limite {mult:g}×). Valor envolvido = valor do componente = R$ {r['valor']:.2f}")))
        return saida


class H02:
    """Mesmo valor (até o centavo) de verba eventual ou judicial em `repeticoes_minimas` competências consecutivas
    do mesmo vínculo. Valor potencial = valor de cada repetição; a primeira competência da sequência não conta.
    Sequência mais longa que `sequencia_maxima` é parcela continuada (decisão judicial paga todo mês), não
    duplicidade, e fica de fora. Lê o histórico carregado até o fim da janela para saber onde a sequência começa.
    """
    codigo = "H-02"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        minimo = int(parametros.get("repeticoes_minimas", 2))
        maximo = int(parametros.get("sequencia_maxima", 3))
        nomes = _componentes(parametros.get("componentes", []))
        if not nomes:
            return []
        valores = ", ".join(f"('{n}', {n})" for n in nomes)
        saida = []
        for r in c.linhas(f"""
                WITH v AS (SELECT competencia, cod_orgao, matricula, max(orgao) AS orgao, max(chave_pessoa) AS chave_pessoa,
                                  {", ".join(f"sum({n}) AS {n}" for n in nomes)}
                           FROM "{c.e}".remuneracao WHERE competencia <= %s AND ({" OR ".join(f"{n} > 0" for n in nomes)})
                           GROUP BY 1, 2, 3),
                u AS (SELECT v.competencia, v.cod_orgao, v.matricula, v.orgao, v.chave_pessoa, x.componente, x.valor,
                             {MES_SQL.replace("competencia", "v.competencia")} AS mes
                      FROM v CROSS JOIN LATERAL (VALUES {valores}) AS x(componente, valor) WHERE x.valor > 0),
                -- sequências: meses consecutivos com o mesmo valor têm o mesmo (mês − posição)
                i AS (SELECT u.*, mes - row_number() OVER (PARTITION BY cod_orgao, matricula, componente, valor ORDER BY mes) AS ilha FROM u),
                q AS (SELECT i.*, row_number() OVER g AS posicao, count(*) OVER (PARTITION BY cod_orgao, matricula, componente, valor, ilha) AS tamanho,
                             min(competencia) OVER (PARTITION BY cod_orgao, matricula, componente, valor, ilha) AS inicio
                      FROM i WINDOW g AS (PARTITION BY cod_orgao, matricula, componente, valor, ilha ORDER BY mes))
                SELECT * FROM q WHERE competencia = ANY(%s) AND posicao >= 2 AND tamanho BETWEEN %s AND %s
                ORDER BY competencia, cod_orgao, matricula, componente""", [competencias[-1], competencias, minimo, maximo]):
            saida.append(Achado(
                **_vinculo(r), chave_fato=f"{r['cod_orgao']}|{r['matricula']}|{r['componente']}", componente=r["componente"],
                descricao=f"{r['componente']} de R$ {_brl(r['valor'])} repetido desde {r['inicio']} ({r['posicao']}ª competência seguida)",
                evidencia=[{"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "componente": r["componente"], "valor": r["valor"], "inicio_sequencia": r["inicio"],
                            "posicao_na_sequencia": r["posicao"], "tamanho_sequencia": r["tamanho"]}],
                valor_potencial=r["valor"], trilhas=["AUD-060"],
                memoria_calculo=(f"{r['componente']} = {r['valor']:.2f} igual ao centavo desde {r['inicio']}; esta é a "
                                 f"{r['posicao']}ª competência seguida (sequência de {r['tamanho']} na janela lida, mínimo {minimo}). "
                                 f"A primeira não conta; valor potencial desta competência = R$ {r['valor']:.2f}")))
        return saida
