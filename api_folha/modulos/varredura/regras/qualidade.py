"""Regras de qualidade de dados (grupo Q)."""
from collections import Counter, defaultdict

from nucleo.modelo import COMPONENTES
from nucleo.normalizacao import chave_texto, normalizar_situacao
from nucleo.postgres import Leitura
from ..regra import Achado

# Colunas de cada linha de origem que vão para a evidência. Nunca o nome (relatórios pseudonimizados).
LINHA_JSON = ("jsonb_build_object('competencia', competencia, 'cod_orgao', cod_orgao, 'matricula', matricula, "
              "'chave_pessoa', chave_pessoa, 'cargo', cargo, 'funcao', funcao, 'situacao', situacao, "
              "'bruto', bruto, 'liquido', liquido)")

# Componentes da linha como JSON (para a evidência do Q-01).
COMPONENTES_JSON = "jsonb_build_object(" + ", ".join(f"'{c}', {c}" for c in COMPONENTES) + ")"
DESCONTOS_Q01 = ("irrf", "seg_social", "teto_redutor", "outros_descontos_obrigatorios", "pagamentos_a_maior")


def _brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


class Q03:
    """Matrícula repetida no mesmo órgão e competência.

    Mesma pessoa (uma chave_pessoa): valor potencial = bruto das linhas repetidas, sem contar a de maior bruto
    (considerada a legítima). Pessoas diferentes na mesma matrícula: é colisão cadastral, não pagamento repetido;
    o mesmo valor vai como envolvido, para não inflar o potencial.
    Fato: órgão + matrícula; a mesma duplicidade em várias competências vira uma ocorrência só.
    """
    codigo = "Q-03"
    versao = "1.1.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        # Primeiro só as chaves duplicadas (agregação leve); a evidência em JSON só é montada para elas.
        grupos = c.linhas(f"""
            WITH dup AS (SELECT competencia, cod_orgao, matricula FROM "{c.e}".remuneracao WHERE competencia = ANY(%s)
                         GROUP BY competencia, cod_orgao, matricula HAVING count(*) > 1)
            SELECT competencia, cod_orgao, matricula, max(orgao) AS orgao, count(*) AS n,
                   sum(bruto) AS soma, max(bruto) AS maior, count(DISTINCT chave_pessoa) AS pessoas, max(chave_pessoa) AS chave_pessoa,
                   jsonb_agg({LINHA_JSON} ORDER BY bruto DESC, cargo) AS linhas
            FROM "{c.e}".remuneracao JOIN dup USING (competencia, cod_orgao, matricula)
            GROUP BY competencia, cod_orgao, matricula""", [competencias])
        saida = []
        for g in grupos:
            repetido = round(g["soma"] - g["maior"], 2)
            mesma = g["pessoas"] == 1
            saida.append(Achado(
                chave_fato=f"{g['cod_orgao']}|{g['matricula']}",
                competencia=g["competencia"], cod_orgao=g["cod_orgao"], orgao=g["orgao"], matricula=g["matricula"],
                chave_pessoa=g["chave_pessoa"] if mesma else None,
                descricao=(f"Matrícula {g['matricula']} aparece {g['n']} vezes no órgão {g['cod_orgao']}"
                           + ("" if mesma else f", com {g['pessoas']} pessoas diferentes")),
                evidencia=g["linhas"], trilhas=["AUD-079..088"],
                valor_potencial=repetido if mesma else 0.0, valor_envolvido=0.0 if mesma else repetido,
                memoria_calculo=(f"{g['n']} linhas com a mesma matrícula; soma do bruto R$ {g['soma']:.2f}; "
                                 f"maior bruto R$ {g['maior']:.2f} (tratada como legítima); "
                                 f"repetido = {g['soma']:.2f} - {g['maior']:.2f} = R$ {repetido:.2f}; "
                                 + ("mesma pessoa em todas as linhas: entra como valor potencial" if mesma else
                                    f"{g['pessoas']} pessoas distintas (chave_pessoa): colisão cadastral, "
                                    "entra como valor envolvido e não como potencial")),
            ))
        return saida


class Q01:
    """Líquido diferente de bruto menos descontos.

    esperado = bruto - (irrf + seg_social + teto_redutor + outros_descontos_obrigatorios + pagamentos_a_maior).
    Diferença acima da tolerância é divergência. Em vez de uma ocorrência por linha (milhares por mês), as linhas
    de mesma causa e mesma competência viram UMA ocorrência-resumo, com amostra e contagem total. Causas:
      a) |diferença| = verbas eventuais da linha (o líquido não as inclui);
      b) |diferença| = outros descontos obrigatórios da linha (o líquido não os deduz);
      c) |diferença| é um valor fixo que se repete em muitas linhas (ou múltiplo dele);
      d) outra, sem padrão.
    """
    codigo = "Q-01"
    versao = "1.0.0"
    MAX_MULTIPLO = 10   # c) até quantas vezes o valor fixo ainda conta como múltiplo dele

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        tol = float(parametros.get("tolerancia", 0.05))
        amostra = int(parametros.get("amostra_maxima", 20))
        minimo = int(parametros.get("repeticao_minima", 20))
        descontos = " + ".join(DESCONTOS_Q01)
        linhas = c.linhas(f"""
            WITH l AS (SELECT *, bruto - ({descontos}) AS esperado FROM "{c.e}".remuneracao WHERE competencia = ANY(%s))
            SELECT competencia, cod_orgao, matricula, chave_pessoa, situacao, bruto, liquido, verbas_eventuais,
                   outros_descontos_obrigatorios, round(esperado, 2) AS esperado, round(liquido - esperado, 2) AS diferenca,
                   {COMPONENTES_JSON} AS componentes
            FROM l WHERE abs(liquido - esperado) > %s""", [competencias, tol])
        por_comp = defaultdict(list)
        for ln in linhas:
            por_comp[ln["competencia"]].append(ln)
        saida = []
        for comp, lns in por_comp.items():
            for causa, grupo in self._classificar(lns, tol, minimo).items():
                saida.append(self._achado(comp, causa, grupo, tol, amostra))
        return saida

    def _classificar(self, lns: list[dict], tol: float, minimo: int) -> dict[tuple, list[dict]]:
        eps = 0.01
        grupos: dict[tuple, list[dict]] = defaultdict(list)
        resto = []
        for ln in lns:
            d = abs(ln["diferenca"])
            if ln["verbas_eventuais"] > 0 and abs(d - ln["verbas_eventuais"]) <= eps:
                grupos[("verbas_eventuais", None)].append(ln)
            elif ln["outros_descontos_obrigatorios"] > 0 and abs(d - ln["outros_descontos_obrigatorios"]) <= eps:
                grupos[("outros_descontos", None)].append(ln)
            else:
                resto.append(ln)
        # c) valores fixos: os mais repetidos, do menor para o maior; um valor que é múltiplo de uma base entra nela.
        contagem = Counter(abs(ln["diferenca"]) for ln in resto)
        bases: list[float] = []
        for v in sorted(v for v, n in contagem.items() if n >= minimo):
            if self._base_de(v, bases) is None:
                bases.append(v)
        for ln in resto:
            b = self._base_de(abs(ln["diferenca"]), bases)
            grupos[("valor_fixo", b) if b else ("outra", None)].append(ln)
        return grupos

    def _base_de(self, v: float, bases: list[float]) -> float | None:
        for b in bases:
            k = round(v / b)
            if 1 <= k <= self.MAX_MULTIPLO and abs(v - k * b) <= 0.01 * k:
                return b
        return None

    def _achado(self, comp: str, causa: tuple, grupo: list[dict], tol: float, amostra: int) -> Achado:
        tipo, base = causa
        n = len(grupo)
        total = round(sum(abs(g["diferenca"]) for g in grupo), 2)
        pos = sum(1 for g in grupo if g["diferenca"] > 0)
        liquido_soma = round(sum(g["diferenca"] for g in grupo), 2)
        orgaos = len({g["cod_orgao"] for g in grupo})
        if tipo == "verbas_eventuais":
            chave, rotulo = "verbas_eventuais", "diferença igual às verbas eventuais (líquido não as inclui)"
        elif tipo == "outros_descontos":
            chave, rotulo = "outros_descontos", "diferença igual a outros descontos obrigatórios (líquido não os deduz)"
        elif tipo == "valor_fixo":
            chave, rotulo = f"valor_fixo_{base:.2f}", f"diferença múltipla do valor fixo R$ {_brl(base)}"
        else:
            chave, rotulo = "outra", "diferença sem causa identificada"
        amostrados = sorted(grupo, key=lambda g: (-abs(g["diferenca"]), g["cod_orgao"], g["matricula"]))[:amostra]
        evidencia = [{"tipo": "resumo", "competencia": comp, "causa": rotulo, "linhas": n, "na_amostra": len(amostrados),
                      "diferenca_positiva": pos, "diferenca_negativa": n - pos, "orgaos": orgaos,
                      "soma_diferencas": liquido_soma, "soma_absoluta": total}]
        evidencia += [{"competencia": comp, "cod_orgao": g["cod_orgao"], "matricula": g["matricula"],
                       "chave_pessoa": g["chave_pessoa"], "situacao": g["situacao"], "bruto": g["bruto"],
                       "liquido": g["liquido"], "esperado": g["esperado"], "diferenca": g["diferenca"],
                       "componentes": {k: v for k, v in g["componentes"].items() if v}} for g in amostrados]
        memoria = (f"esperado = bruto - (irrf + seg_social + teto_redutor + outros_descontos_obrigatorios + pagamentos_a_maior); "
                   f"divergente se |líquido - esperado| > R$ {tol:.2f}. Causa: {rotulo}. {n} linhas em {orgaos} órgãos "
                   f"({pos} com líquido acima do esperado, {n - pos} abaixo); soma das diferenças R$ {liquido_soma:.2f}; "
                   f"valor envolvido = soma de |diferença| = R$ {total:.2f}.")
        if tipo == "valor_fixo":
            mult = Counter(round(abs(g["diferenca"]) / base) for g in grupo)
            memoria += " Múltiplos do valor fixo: " + ", ".join(f"{k}x = {v} linhas" for k, v in sorted(mult.items())) + "."
        return Achado(chave_fato=chave, competencia=comp,
                      descricao=f"Líquido diverge de bruto menos descontos em {n} linhas ({rotulo})",
                      evidencia=evidencia, memoria_calculo=memoria, valor_envolvido=total,
                      trilhas=["Etapa 3 do VIF (qualidade)"])


class Q02:
    """Líquido negativo, ou bruto zero/negativo em situação que normalmente recebe pagamento.

    Situações em `situacoes_sem_pagamento` (parâmetro, comparadas pela categoria normalizada) são excluídas do
    teste de bruto: bruto zero ali é esperado. Líquido negativo é sempre achado. Valor: |líquido| se negativo,
    senão |bruto|. Fato: órgão + matrícula (linhas repetidas da mesma matrícula na competência somam).
    """
    codigo = "Q-02"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        sem_pagto = {normalizar_situacao(s) for s in parametros.get("situacoes_sem_pagamento", [])}
        linhas = c.linhas(f"""
            SELECT competencia, cod_orgao, orgao, matricula, chave_pessoa, situacao, bruto, liquido, {LINHA_JSON} AS linha
            FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND (liquido < 0 OR bruto <= 0)
            ORDER BY competencia, cod_orgao, matricula""", [competencias])
        grupos = defaultdict(list)
        for ln in linhas:
            liq_neg = ln["liquido"] < 0
            if not liq_neg and normalizar_situacao(ln["situacao"]) in sem_pagto:
                continue
            grupos[(ln["competencia"], ln["cod_orgao"], ln["matricula"])].append((ln, liq_neg))
        saida = []
        for (comp, org, mat), itens in grupos.items():
            motivos, valor = [], 0.0
            for ln, liq_neg in itens:
                if liq_neg:
                    motivos.append(f"líquido negativo R$ {ln['liquido']:.2f}")
                    valor += abs(ln["liquido"])
                else:
                    motivos.append(f"bruto R$ {ln['bruto']:.2f} na situação '{(ln['situacao'] or '').strip() or '(vazia)'}'")
                    valor += abs(ln["bruto"])
            p = itens[0][0]
            saida.append(Achado(
                chave_fato=f"{org}|{mat}", competencia=comp, cod_orgao=org, orgao=p["orgao"], matricula=mat,
                chave_pessoa=p["chave_pessoa"],
                descricao="; ".join(motivos), evidencia=[i[0]["linha"] for i in itens], trilhas=["Etapa 3", "AUD-088"],
                valor_envolvido=round(valor, 2),
                memoria_calculo=("; ".join(motivos) + f". Valor envolvido R$ {valor:.2f} (|líquido| se negativo, senão |bruto|). "
                                 "Bruto zero só é testado fora das situações sem pagamento do catálogo.")))
        return saida


class Q04:
    """Inconsistência cadastral. Não tem valor: cada tipo vira UMA ocorrência-resumo por competência (ou por código/nome).

    a) situação vazia; b) código de órgão com mais de um nome, ou nome com mais de um código;
    c) CPF mascarado fora do padrão `***dddddd**`; d) variantes da mesma situação (PENSAO/PENSÃO/PENSIONISTA):
    gera tabela de normalização sugerida na evidência, em vez de uma ocorrência por linha.
    """
    codigo = "Q-04"
    versao = "1.0.0"
    TRILHAS = ["AUD-084", "AUD-088"]

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        amostra = int(parametros.get("amostra_maxima", 20))
        padrao = parametros.get("padrao_cpf", r"^\*\*\*[0-9]{6}\*\*$")
        saida = []
        saida += self._resumo_sql(c, competencias, amostra, "situacao_vazia",
                                  "COALESCE(btrim(situacao), '') = ''", [], "Situação vazia")
        saida += self._resumo_sql(c, competencias, amostra, "cpf_fora_padrao",
                                  "cpf_mascarado IS NULL OR cpf_mascarado !~ %s", [padrao],
                                  f"CPF mascarado fora do padrão {padrao}")
        saida += self._orgaos(c, competencias)
        saida += self._variantes_situacao(c, competencias)
        return saida

    def _resumo_sql(self, c, competencias, amostra, chave, condicao, params, rotulo) -> list[Achado]:
        saida = []
        for r in c.linhas(f"""
                SELECT competencia, count(*) AS n, count(DISTINCT cod_orgao) AS orgaos,
                       (array_agg({LINHA_JSON} || jsonb_build_object('cpf_mascarado', cpf_mascarado)
                                  ORDER BY cod_orgao, matricula))[1:%s] AS amostra
                FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND ({condicao})
                GROUP BY competencia ORDER BY competencia""", [amostra, competencias] + params):
            n = r["n"]
            saida.append(Achado(
                chave_fato=chave, competencia=r["competencia"],
                descricao=f"{rotulo}: {n} linhas em {r['orgaos']} órgãos",
                evidencia=[{"tipo": "resumo", "linhas": n, "na_amostra": len(r["amostra"]), "orgaos": r["orgaos"]}] + r["amostra"],
                memoria_calculo=f"{rotulo}. {n} linhas; amostra das {len(r['amostra'])} primeiras por órgão e matrícula. Sem valor financeiro.",
                trilhas=self.TRILHAS))
        return saida

    def _orgaos(self, c, competencias) -> list[Achado]:
        saida = []
        for r in c.linhas(f"""
                SELECT competencia, cod_orgao, count(DISTINCT btrim(orgao)) AS nomes,
                       jsonb_agg(DISTINCT jsonb_build_object('nome', btrim(orgao))) AS variantes, count(*) AS linhas
                FROM "{c.e}".remuneracao WHERE competencia = ANY(%s)
                GROUP BY competencia, cod_orgao HAVING count(DISTINCT btrim(orgao)) > 1""", [competencias]):
            saida.append(Achado(
                chave_fato=f"codigo_com_varios_nomes|{r['cod_orgao']}", competencia=r["competencia"], cod_orgao=r["cod_orgao"],
                descricao=f"Código de órgão {r['cod_orgao']} com {r['nomes']} nomes diferentes",
                evidencia=[{"cod_orgao": r["cod_orgao"], "nome": v["nome"]} for v in r["variantes"]],
                memoria_calculo=f"{r['linhas']} linhas do código {r['cod_orgao']} trazem {r['nomes']} nomes distintos.",
                trilhas=self.TRILHAS))
        for r in c.linhas(f"""
                SELECT competencia, btrim(orgao) AS nome, count(DISTINCT cod_orgao) AS codigos,
                       array_agg(DISTINCT cod_orgao) AS lista, count(*) AS linhas
                FROM "{c.e}".remuneracao WHERE competencia = ANY(%s) AND btrim(COALESCE(orgao, '')) <> ''
                GROUP BY competencia, btrim(orgao) HAVING count(DISTINCT cod_orgao) > 1""", [competencias]):
            saida.append(Achado(
                chave_fato=f"nome_com_varios_codigos|{chave_texto(r['nome'])}", competencia=r["competencia"], orgao=r["nome"],
                descricao=f"Órgão '{r['nome']}' com {r['codigos']} códigos diferentes",
                evidencia=[{"nome": r["nome"], "cod_orgao": cod} for cod in r["lista"]],
                memoria_calculo=f"{r['linhas']} linhas com o mesmo nome de órgão usam {r['codigos']} códigos: {', '.join(r['lista'])}.",
                trilhas=self.TRILHAS))
        return saida

    def _variantes_situacao(self, c, competencias) -> list[Achado]:
        por_comp = defaultdict(lambda: defaultdict(Counter))   # comp -> categoria -> {texto original: linhas}
        for r in c.linhas(f"""SELECT competencia, btrim(situacao) AS texto, count(*) AS n FROM "{c.e}".remuneracao
                              WHERE competencia = ANY(%s) AND btrim(COALESCE(situacao, '')) <> '' GROUP BY 1, 2""", [competencias]):
            por_comp[r["competencia"]][normalizar_situacao(r["texto"])][r["texto"]] += r["n"]
        saida = []
        for comp, cats in por_comp.items():
            tabela = [{"categoria": cat, "variantes": [{"texto_original": t, "linhas": n} for t, n in sorted(v.items())]}
                      for cat, v in sorted(cats.items()) if len(v) > 1]
            if not tabela:
                continue
            linhas_afetadas = sum(x["linhas"] for t in tabela for x in t["variantes"])
            saida.append(Achado(
                chave_fato="variantes_situacao", competencia=comp,
                descricao=f"{len(tabela)} situações escritas de mais de uma forma ({linhas_afetadas} linhas)",
                evidencia=[{"tipo": "tabela_normalizacao_sugerida", **t} for t in tabela],
                memoria_calculo=("Textos de situação que diferem só por acento, caixa, espaço ou sinônimo conhecido "
                                 "(nucleo/normalizacao.py) foram agrupados em uma categoria. A evidência é a tabela de "
                                 "normalização sugerida: padronizar na origem para a categoria indicada."),
                trilhas=self.TRILHAS))
        return saida
