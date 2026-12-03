"""Regras de função (E-01), de situação (E-02, J-01) e de vínculos da mesma pessoa (D-01).

A situação é comparada pela categoria normalizada (`normalizar_situacao`: PENSAO, PENSÃO e PENSIONISTA são uma só);
o texto original vai para a evidência e para a memória de cálculo. Como o SQL compara o texto original, as regras
leem os textos distintos da janela, classificam em Python e passam a lista como parâmetro.
"""
from nucleo.normalizacao import chave_texto, normalizar_situacao
from nucleo.postgres import Leitura
from ..regra import Achado
from .qualidade import _brl
from .teto import LIMITACAO_PESSOA, _anterior
from .variacao import _base, _componentes, _pct, _vinculo, detalhe_vinculo, serie_vinculo

PARCELAS_FUNCAO = ["valor_funcao", "comissao_conselheiro"]
PARCELAS_ATIVIDADE = ["hora_extra", "valor_funcao", "comissao_conselheiro"]


def _situacoes(c: Leitura, competencias: list[str], categorias, excluidas=()) -> list[str]:
    """Textos originais de `situacao` na janela cuja categoria está em `categorias` e não em `excluidas`."""
    cats = {normalizar_situacao(x) for x in categorias}
    fora = {normalizar_situacao(x) for x in excluidas}
    return sorted(r["situacao"] for r in c.linhas(
        f'SELECT DISTINCT situacao FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND situacao IS NOT NULL', [competencias])
        if normalizar_situacao(r["situacao"]) in cats - fora)


def _sem_funcao(c: Leitura, competencias: list[str], textos) -> list[str]:
    """Textos de `funcao` da janela que equivalem a função vazia (ex.: 'S/NIVEL FUNCAO')."""
    alvo = {chave_texto(t) for t in textos}
    return sorted(r["funcao"] for r in c.linhas(
        f'SELECT DISTINCT funcao FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND funcao IS NOT NULL', [competencias])
        if chave_texto(r["funcao"]) in alvo)


VAZIA_SQL = "(COALESCE(trim(funcao), '') = '' OR funcao = ANY(%s))"


def _linha(r: dict, *campos) -> dict:
    return {"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"], "cargo": r["cargo"],
            "funcao": r["funcao"], "situacao": r["situacao"], **{k: r[k] for k in campos}}


class E01:
    """(a) `valor_funcao` ou `comissao_conselheiro` > 0 com função vazia (ou um dos textos de `funcoes_sem_funcao`):
    um achado por parcela, valor potencial = valor da parcela. (b) Função preenchida sem `valor_funcao` nem
    `comissao_conselheiro` (nenhuma parcela que a explique): só informativo, sem valor e criticidade Baixa.
    """
    codigo = "E-01"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        vazias = _sem_funcao(c, competencias, parametros.get("funcoes_sem_funcao", []))
        saida = []
        for r in c.linhas(f"""
                WITH v AS (SELECT competencia, cod_orgao, matricula, max(orgao) AS orgao, max(chave_pessoa) AS chave_pessoa,
                                  max(cargo) AS cargo, max(funcao) AS funcao, max(situacao) AS situacao,
                                  bool_and({VAZIA_SQL}) AS vazia, sum(valor_funcao) AS valor_funcao,
                                  sum(comissao_conselheiro) AS comissao_conselheiro, sum(bruto) AS bruto
                           FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) GROUP BY 1, 2, 3)
                SELECT * FROM v WHERE (vazia AND (valor_funcao > 0 OR comissao_conselheiro > 0))
                                   OR (NOT vazia AND valor_funcao = 0 AND comissao_conselheiro = 0)
                ORDER BY competencia, cod_orgao, matricula""", [vazias, competencias]):
            vinculo = f"{r['cod_orgao']}|{r['matricula']}"
            if not r["vazia"]:
                saida.append(Achado(
                    **_vinculo(r), chave_fato=f"funcao_sem_valor|{vinculo}", criticidade_maxima="baixa",
                    descricao=f"Função '{r['funcao']}' informada sem valor de função nem comissão (informativo)",
                    evidencia=[_linha(r, "valor_funcao", "comissao_conselheiro", "bruto")], trilhas=["AUD-031", "AUD-086"],
                    memoria_calculo=(f"funcao = '{r['funcao']}'; valor_funcao = 0,00 e comissao_conselheiro = 0,00. "
                                     "Caso (b), só informativo: cadastro de função sem parcela correspondente. Sem valor")))
                continue
            for p in PARCELAS_FUNCAO:
                if r[p] <= 0:
                    continue
                saida.append(Achado(
                    **_vinculo(r), chave_fato=f"sem_funcao|{vinculo}|{p}", componente=p,
                    descricao=f"{p} R$ {_brl(r[p])} sem função informada" + (f" (função '{r['funcao']}')" if r["funcao"] else ""),
                    evidencia=[_linha(r, p, "bruto")], valor_potencial=r[p], trilhas=["AUD-031", "AUD-086"],
                    memoria_calculo=(f"{p} = {r[p]:.2f}; funcao = '{r['funcao'] or ''}' (vazia ou equivalente a sem função). "
                                     f"Caso (a): valor potencial = valor da parcela na competência = R$ {r[p]:.2f}")))
        return saida


class E02:
    """Situação normalizada em `situacoes_inativas` (aposentado, pensionista) com hora extra, valor de função ou
    comissão maiores que zero. Um achado por parcela (para a sobreposição com E-01 e I-01 não somar o mesmo valor),
    valor potencial = valor da parcela. `situacoes_excluidas` ficam de fora. A evidência conta em quantas
    competências carregadas a parcela teve exatamente o mesmo valor (parcela estável sugere incorporação).
    """
    codigo = "E-02"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        textos = _situacoes(c, competencias, parametros.get("situacoes_inativas", ["APOSENTADO", "PENSIONISTA"]),
                            parametros.get("situacoes_excluidas", []))
        nomes = _componentes(parametros.get("componentes", PARCELAS_ATIVIDADE))
        if not textos or not nomes:
            return []
        valores = ", ".join(f"('{n}', {n})" for n in nomes)
        caso = "CASE x.componente " + " ".join(f"WHEN '{n}' THEN h.{n}" for n in nomes) + " END"
        saida = []
        for r in c.linhas(f"""
                WITH v AS (SELECT competencia, cod_orgao, matricula, max(orgao) AS orgao, max(chave_pessoa) AS chave_pessoa,
                                  max(cargo) AS cargo, max(funcao) AS funcao, max(situacao) AS situacao, sum(bruto) AS bruto,
                                  {", ".join(f"sum({n}) AS {n}" for n in nomes)}
                           FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND situacao = ANY(%s)
                             AND ({" OR ".join(f"{n} > 0" for n in nomes)}) GROUP BY 1, 2, 3),
                x AS (SELECT v.*, x.componente, x.valor FROM v CROSS JOIN LATERAL (VALUES {valores}) AS x(componente, valor)
                      WHERE x.valor > 0)
                SELECT x.*, (SELECT count(DISTINCT h.competencia) FROM "{c.e}".remuneracao h
                             WHERE h.cod_orgao = x.cod_orgao AND h.matricula = x.matricula AND {caso} = x.valor) AS meses_mesmo_valor,
                            (SELECT count(DISTINCT h.competencia) FROM "{c.e}".remuneracao h
                             WHERE h.cod_orgao = x.cod_orgao AND h.matricula = x.matricula) AS meses_carregados
                FROM x ORDER BY competencia, cod_orgao, matricula, componente""", [competencias, textos]):
            p = r["componente"]
            sit = normalizar_situacao(r["situacao"])
            saida.append(Achado(
                **_vinculo(r), chave_fato=f"{r['cod_orgao']}|{r['matricula']}|{p}", componente=p,
                descricao=f"{sit.capitalize()} com {p} R$ {_brl(r['valor'])} (situação '{r['situacao']}')",
                evidencia=[{**_linha(r, "bruto"), p: r["valor"], "situacao_normalizada": sit,
                            "meses_com_mesmo_valor": r["meses_mesmo_valor"], "meses_carregados": r["meses_carregados"]}],
                valor_potencial=r["valor"], trilhas=["AUD-005", "AUD-076"],
                memoria_calculo=(f"situação original '{r['situacao']}' → categoria {sit}; {p} = {r['valor']:.2f}. "
                                 f"Mesmo valor em {r['meses_mesmo_valor']} de {r['meses_carregados']} competências carregadas do vínculo. "
                                 f"Valor potencial = valor da parcela na competência = R$ {r['valor']:.2f}. "
                                 "Pode ser falso positivo por situação cadastrada errada ou parcela incorporada")))
        return saida


class J01:
    """Aposentado ou pensionista (nos dois meses) com base (bruto − `componentes_excluidos`) variando mais que
    `variacao_percentual`, para cima ou para baixo, sobre o mês anterior consecutivo. Competências de
    `competencias_reajuste` não entram. Quem mudou de situação (ex.: aposentou no mês) fica de fora. Valor envolvido = |variação|.
    """
    codigo = "J-01"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        reajuste = set(parametros.get("competencias_reajuste", []))
        comps = [x for x in competencias if x not in reajuste]
        if not comps:
            return []
        lim = float(parametros.get("variacao_percentual", 0.25))
        expr, excl = _base(parametros)
        textos = _situacoes(c, _janela(comps), parametros.get("situacoes_inativas", ["APOSENTADO", "PENSIONISTA"]))
        if not textos:
            return []
        saida = []
        c.lote()
        # o %s do CASE vem antes do da janela na ordem do SQL gerado por serie_vinculo
        for r in c.linhas(f"""WITH {serie_vinculo(c.e, ["bruto"], {"base": expr, "inativo": "CASE WHEN situacao = ANY(%s) THEN 1 ELSE 0 END"})},
                cand AS (SELECT * FROM s WHERE competencia = ANY(%s) AND consecutivo AND inativo > 0 AND inativo_ant > 0
                           AND base_ant > 0 AND abs(base - base_ant) > %s * base_ant),
                {detalhe_vinculo(c.e, [], anterior=False)}
                SELECT cand.*, d.orgao, d.chave_pessoa, d.cargo, d.situacao FROM cand JOIN d USING (competencia, cod_orgao, matricula)
                ORDER BY competencia, cod_orgao, matricula""", [textos, _janela(comps), comps, lim]):
            delta = round(r["base"] - r["base_ant"], 2)
            saida.append(Achado(
                **_vinculo(r), chave_fato=f"{r['cod_orgao']}|{r['matricula']}", componente="bruto",
                descricao=(f"Provento de {normalizar_situacao(r['situacao']).lower()} variou {_pct(r['base'], r['base_ant']):+.0f}% "
                           f"(R$ {_brl(r['base_ant'])} → R$ {_brl(r['base'])})"),
                evidencia=[{"competencia": r["competencia_ant"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "bruto": r["bruto_ant"], "base": r["base_ant"]},
                           {"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "cargo": r["cargo"], "situacao": r["situacao"], "bruto": r["bruto"], "base": r["base"]}],
                valor_envolvido=abs(delta), trilhas=["AUD-075"],
                memoria_calculo=(f"situação '{r['situacao']}' → {normalizar_situacao(r['situacao'])} nas duas competências; "
                                 f"base = {expr}; {r['competencia_ant']} = {r['base_ant']:.2f}, {r['competencia']} = {r['base']:.2f}; "
                                 f"variação {delta:+.2f} ({_pct(r['base'], r['base_ant']):+.1f}%, limite {lim:.0%}); "
                                 f"competências de reajuste ignoradas: {sorted(reajuste) or 'nenhuma'}. "
                                 f"Valor envolvido = |variação| = R$ {abs(delta):.2f}")))
        return saida


def _janela(comps: list[str]) -> list[str]:
    """Competências lidas: cada uma e a anterior (as de reajuste podem abrir buracos na lista)."""
    return sorted({x for c_ in comps for x in (c_, _anterior(c_))})


class D01:
    """Pessoa (`chave_pessoa`) com `vinculos_minimos` ou mais vínculos pagos (bruto > 0) na competência. Só sinal:
    sem valor e criticidade máxima Baixa, porque a acumulação é lícita em vários casos e os dados abertos não trazem
    jornada. A partir de `destaque_vinculos` vínculos, a pessoa vai em destaque.
    """
    codigo = "D-01"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        minimo, destaque = int(parametros.get("vinculos_minimos", 2)), int(parametros.get("destaque_vinculos", 3))
        saida = []
        c.lote()
        # Primeiro as pessoas com linhas pagas em 2+ vínculos (só chaves, sem texto); depois o detalhe só delas.
        # Todo vínculo com soma positiva tem ao menos uma linha positiva, então o filtro não perde ninguém.
        for g in c.linhas(f"""
                WITH cand AS (SELECT competencia, chave_pessoa FROM "{c.e}".remuneracao
                              WHERE competencia = ANY(%s) AND chave_pessoa IS NOT NULL AND bruto > 0 GROUP BY 1, 2
                              HAVING min(cod_orgao || '|' || matricula) <> max(cod_orgao || '|' || matricula)),
                v AS (SELECT r.competencia, r.chave_pessoa, r.cod_orgao, r.matricula, max(r.orgao) AS orgao, max(r.cargo) AS cargo,
                             max(r.situacao) AS situacao, sum(r.bruto) AS bruto
                      FROM "{c.e}".remuneracao r JOIN cand USING (competencia, chave_pessoa)
                      GROUP BY 1, 2, 3, 4 HAVING sum(r.bruto) > 0)
                SELECT competencia, chave_pessoa, count(*) AS n, count(DISTINCT cod_orgao) AS orgaos, sum(bruto) AS soma,
                       jsonb_agg(jsonb_build_object('competencia', competencia, 'cod_orgao', cod_orgao, 'orgao', orgao,
                                 'matricula', matricula, 'cargo', cargo, 'situacao', situacao, 'bruto', bruto)
                                 ORDER BY bruto DESC, cod_orgao, matricula) AS vinculos
                FROM v GROUP BY 1, 2 HAVING count(*) >= %s ORDER BY 1, 2""", [competencias, minimo]):
            vs, em_destaque = g["vinculos"], g["n"] >= destaque
            p = vs[0]
            sits = sorted({normalizar_situacao(x["situacao"]) or "(vazia)" for x in vs})
            saida.append(Achado(
                chave_fato=g["chave_pessoa"], competencia=g["competencia"], chave_pessoa=g["chave_pessoa"],
                cod_orgao=p["cod_orgao"], orgao=p["orgao"], matricula=p["matricula"], criticidade_maxima="baixa",
                descricao=(("DESTAQUE: " if em_destaque else "") + f"Pessoa com {g['n']} vínculos pagos em {g['orgaos']} órgão(s) "
                           f"(situações: {' + '.join(sits)})"),
                evidencia=vs + [{"tipo": "destaque" if em_destaque else "resumo", "vinculos": g["n"], "orgaos": g["orgaos"],
                                 "soma_bruto": g["soma"], "situacoes": sits},
                                {"tipo": "limitacao", "texto": LIMITACAO_PESSOA}],
                trilhas=["AUD-008"],
                memoria_calculo=(f"chave_pessoa com {g['n']} vínculos (órgão + matrícula) com bruto > 0 na competência: "
                                 + "; ".join(f"{x['cod_orgao']}/{x['matricula']} {x['cargo'] or ''} ({x['situacao'] or ''}) "
                                             f"R$ {float(x['bruto']):.2f}" for x in vs)
                                 + (f". Destaque: {destaque} ou mais vínculos" if em_destaque else "")
                                 + ". Sem valor: a compatibilidade (cargos, jornada) depende do caso concreto")))
        return saida
