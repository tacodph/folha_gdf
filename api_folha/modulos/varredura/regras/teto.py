"""Regras de teto remuneratório (grupo B).

O teto vem de `parametros/teto.toml` (categoria e vigência), nunca do código. A base comparada com o teto é
bruto − componentes fora do teto (parâmetro do catálogo) − teto_redutor.
"""
import tomllib
from dataclasses import dataclass
from pathlib import Path

from nucleo.modelo import COMPONENTES
from nucleo.postgres import Leitura
from nucleo.util import validar_competencia
from ..regra import Achado
from .qualidade import COMPONENTES_JSON, LINHA_JSON, _brl

PADRAO_TETO = Path(__file__).resolve().parent.parent / "parametros" / "teto.toml"
GERAL = "geral"
LIMITACAO_PESSOA = ("chave_pessoa = hash de CPF mascarado + nome: homônimos com o mesmo CPF parcial colidem. "
                    "Vínculos em órgãos diferentes têm o maior risco de serem pessoas distintas.")


@dataclass(frozen=True)
class Teto:
    categoria: str
    valor: float
    inicio: str
    fim: str | None
    a_validar: bool
    fonte: str

    def vale_em(self, comp: str) -> bool:
        return self.inicio <= comp and (self.fim is None or comp <= self.fim)

    def como_dict(self) -> dict:
        return {"categoria": self.categoria, "valor": self.valor, "vigencia_inicio": self.inicio,
                "vigencia_fim": self.fim, "a_validar": self.a_validar}


def carregar_tetos(caminho: Path | None = None) -> tuple[list[Teto], dict[str, str]]:
    """(tetos, {cod_orgao: categoria}). Valor inválido ou vigências sobrepostas na mesma categoria param tudo."""
    caminho = Path(caminho or PADRAO_TETO)
    with open(caminho, "rb") as f:
        d = tomllib.load(f)
    tetos, erros = [], []
    for i, t in enumerate(d.get("teto", []), 1):
        try:
            inicio = validar_competencia(t["vigencia_inicio"])
            fim = validar_competencia(t["vigencia_fim"]) if t.get("vigencia_fim") else None
            valor = float(t["valor"])
            if valor <= 0 or (fim and fim < inicio) or not isinstance(t.get("a_validar"), bool):
                raise ValueError("valor > 0, vigencia_fim >= vigencia_inicio e a_validar true/false")
            tetos.append(Teto(str(t["categoria"]), valor, inicio, fim, t["a_validar"], t.get("fonte", "")))
        except (KeyError, ValueError, TypeError) as e:
            erros.append(f"[[teto]] nº {i}: {type(e).__name__}: {e}")
    for a in tetos:
        for b in tetos:
            if a is not b and a.categoria == b.categoria and a.inicio <= b.inicio and (a.fim is None or b.inicio <= a.fim):
                erros.append(f"categoria '{a.categoria}': vigências sobrepostas ({a.inicio}..{a.fim or 'aberta'} e {b.inicio})")
    if erros:
        raise ValueError(f"{caminho.name} inválido:\n  " + "\n  ".join(erros))
    return tetos, {str(k): str(v) for k, v in d.get("orgaos", {}).items()}


def tabela_tetos(tetos: list[Teto], competencias: list[str]) -> list[tuple[str, Teto]]:
    """[(competência, teto)] vigente por categoria. A categoria geral precisa cobrir todas as competências."""
    saida = []
    for comp in competencias:
        vigentes = [t for t in tetos if t.vale_em(comp)]
        if not any(t.categoria == GERAL for t in vigentes):
            raise ValueError(f"sem teto da categoria '{GERAL}' vigente em {comp} ({PADRAO_TETO.name})")
        saida += [(comp, t) for t in vigentes]
    return saida


def _base_sql(fora: list[str]) -> str:
    """Expressão SQL da base do teto. Só aceita nomes de componentes de provento (nada de texto livre no SQL)."""
    invalidos = [c for c in fora if COMPONENTES.get(c) != "provento"]
    if invalidos:
        raise ValueError(f"componentes_fora_do_teto inválidos: {invalidos}")
    return "bruto - teto_redutor" + "".join(f" - {c}" for c in fora)


def _com_teto(c: Leitura, competencias: list[str], parametros: dict, candidatos: str = "") -> tuple[str, list, dict]:
    """CTE `x`: linhas da janela com categoria, teto vigente e base. Devolve (sql, parâmetros, {(comp, cat): Teto}).

    `candidatos`: CTE `cand(competencia, chave_pessoa)` montada sobre `xs` (linhas da janela só com chaves e base,
    sem a junção com os tetos, que faz o planejador subestimar as linhas): `x` fica restrita a ela. Os parâmetros
    da CTE vão depois do sexto parâmetro (a lista de competências de `xs`).
    """
    tetos, orgaos = carregar_tetos()
    tab = tabela_tetos(tetos, competencias)
    base = _base_sql(list(parametros.get("componentes_fora_do_teto", [])))
    juncao = f"""FROM "{c.e}".remuneracao r LEFT JOIN o USING (cod_orgao)
                   JOIN t ON t.competencia = r.competencia AND t.categoria = COALESCE(o.categoria, '{GERAL}')
                   WHERE r.competencia = ANY(%s)"""
    previa = (f"""xs AS (SELECT competencia, chave_pessoa, cod_orgao, matricula, round({base}, 2) AS base
                    FROM "{c.e}".remuneracao WHERE competencia = ANY(%s)),
             {candidatos},""" if candidatos else "")
    sql = f"""
        WITH t(competencia, categoria, teto) AS (SELECT * FROM unnest(%s::text[], %s::text[], %s::numeric[])),
             o(cod_orgao, categoria) AS (SELECT * FROM unnest(%s::text[], %s::text[])),
             {previa}
             x AS (SELECT r.*, COALESCE(o.categoria, '{GERAL}') AS categoria, t.teto, round({base}, 2) AS base
                   {juncao.replace("WHERE", "JOIN cand ON cand.competencia = r.competencia AND cand.chave_pessoa = r.chave_pessoa WHERE") if candidatos else juncao})"""
    p = [[k for k, _ in tab], [t.categoria for _, t in tab], [t.valor for _, t in tab],
         list(orgaos), list(orgaos.values())] + ([competencias] if candidatos else []) + [competencias]
    return sql, p, {(k, t.categoria): t for k, t in tab}


def _fora(parametros: dict) -> str:
    fora = parametros.get("componentes_fora_do_teto", [])
    return f" - ({' + '.join(fora)})" if fora else ""


class B01:
    """Vínculo com base (bruto − componentes fora do teto − redutor) acima do teto vigente da categoria.

    Valor potencial por competência = excedente; a ocorrência (órgão + matrícula) soma as competências em que
    se repete, ou seja, excedente × competências quando o excedente é constante.
    `componente = teto_redutor`: o B-03 do mesmo vínculo e competência vira evidência deste achado.
    """
    codigo = "B-01"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        tol = float(parametros.get("tolerancia", 0.05))
        sql, p, tetos = _com_teto(c, competencias, parametros)
        saida = []
        for r in c.linhas(sql + f"""
                SELECT competencia, cod_orgao, orgao, matricula, chave_pessoa, categoria, teto, base, bruto, teto_redutor,
                       round(base - teto, 2) AS excedente, {LINHA_JSON} AS linha, {COMPONENTES_JSON} AS componentes
                FROM x WHERE base > teto + %s ORDER BY competencia, cod_orgao, matricula""", p + [tol]):
            t = tetos[(r["competencia"], r["categoria"])]
            fora = r["bruto"] - r["teto_redutor"] - r["base"]
            saida.append(Achado(
                chave_fato=f"{r['cod_orgao']}|{r['matricula']}", competencia=r["competencia"], cod_orgao=r["cod_orgao"],
                orgao=r["orgao"], matricula=r["matricula"], chave_pessoa=r["chave_pessoa"], componente="teto_redutor",
                descricao=f"Remuneração após o redutor R$ {_brl(r['base'])} acima do teto R$ {_brl(r['teto'])} "
                          f"(excedente R$ {_brl(r['excedente'])})",
                evidencia=[{**r["linha"], "componentes": {k: v for k, v in r["componentes"].items() if v},
                            "base_teto": r["base"], "teto": t.como_dict(), "excedente": r["excedente"]}],
                valor_potencial=r["excedente"], trilhas=["AUD-011", "AUD-017"],
                memoria_calculo=(f"base = bruto {r['bruto']:.2f} - redutor {r['teto_redutor']:.2f}"
                                 f" - fora do teto {fora:.2f} ({', '.join(parametros.get('componentes_fora_do_teto', [])) or 'nenhum'})"
                                 f" = {r['base']:.2f}; teto '{t.categoria}' vigente desde {t.inicio} = {t.valor:.2f}"
                                 f"{' (a validar)' if t.a_validar else ''}; excedente = {r['base']:.2f} - {t.valor:.2f} = "
                                 f"R$ {r['excedente']:.2f}")))
        return saida


class B02:
    """Pessoa (chave_pessoa) com 2+ vínculos cuja soma das bases passa do teto.

    Não soma o que o B-01 já cobre: excedente = soma − teto − Σ excedentes individuais dos vínculos que já passam
    do teto sozinhos. O teto da soma é o maior entre as categorias dos vínculos (conservador).
    Linhas repetidas da mesma matrícula (Q-03) contam uma vez só, pela de maior base.
    """
    codigo = "B-02"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        tol = float(parametros.get("tolerancia", 0.05))
        minimo = int(parametros.get("vinculos_minimos", 2))
        # filtro leve primeiro, só com números (linha repetida só aumenta a soma, então não perde ninguém); a linha
        # completa (com o JSON da evidência) é lida só para as pessoas candidatas. 9 meses: de 104 s para poucos segundos.
        c.lote()
        # candidato: soma acima do MENOR teto da janela (sobra gente, não falta); a conta exata é em `pessoa`
        cand = f"""cand AS (SELECT competencia, chave_pessoa FROM xs WHERE chave_pessoa IS NOT NULL GROUP BY 1, 2
                          HAVING count(*) >= %s AND min(cod_orgao || '|' || matricula) <> max(cod_orgao || '|' || matricula)
                             AND sum(base) > %s)"""
        sql, p, tab = _com_teto(c, competencias, parametros, cand)
        p = p[:6] + [minimo, min(t.valor for t in tab.values()) + tol] + p[6:]
        saida = []
        for g in c.linhas(sql + f""",
                v AS (SELECT DISTINCT ON (competencia, cod_orgao, matricula, chave_pessoa) x.* FROM x
                      ORDER BY competencia, cod_orgao, matricula, chave_pessoa, base DESC, x::text),  -- empate: a linha inteira decide
                pessoa AS (SELECT competencia, chave_pessoa FROM v GROUP BY 1, 2 HAVING count(*) >= %s AND sum(base) > max(teto) + %s)
                SELECT competencia, chave_pessoa, count(*) AS n, count(DISTINCT cod_orgao) AS orgaos, sum(base) AS soma,
                       max(teto) AS teto, COALESCE(sum(base - teto) FILTER (WHERE base > teto + %s), 0) AS coberto,
                       jsonb_agg({LINHA_JSON} || jsonb_build_object('base_teto', base, 'teto', teto, 'categoria', categoria,
                                 'orgao', orgao) ORDER BY base DESC, cod_orgao, matricula) AS vinculos
                FROM v JOIN pessoa USING (competencia, chave_pessoa) GROUP BY 1, 2""", p + [minimo, tol, tol]):
            excedente = round(g["soma"] - g["teto"] - g["coberto"], 2)
            if excedente <= tol:
                continue  # todo o excesso já está nos vínculos que o B-01 aponta
            principal = g["vinculos"][0]
            vinculos = [{**v, "orgao_diferente": v["cod_orgao"] != principal["cod_orgao"]} for v in g["vinculos"]]
            outros = sum(v["orgao_diferente"] for v in vinculos)
            saida.append(Achado(
                chave_fato=g["chave_pessoa"], competencia=g["competencia"], chave_pessoa=g["chave_pessoa"],
                cod_orgao=principal["cod_orgao"], orgao=principal["orgao"], matricula=principal["matricula"],
                descricao=(f"{g['n']} vínculos somam R$ {_brl(g['soma'])}, acima do teto R$ {_brl(g['teto'])}"
                           + (f"; {outros} vínculo(s) em outro órgão (risco de homônimo)" if outros else "")),
                evidencia=vinculos + [{"tipo": "limitacao", "texto": LIMITACAO_PESSOA,
                                       "vinculos_em_outro_orgao": outros, "orgaos": g["orgaos"]}],
                valor_potencial=excedente, trilhas=["AUD-014"],
                memoria_calculo=(f"soma das bases (bruto - redutor{_fora(parametros)}) dos {g['n']} vínculos = {g['soma']:.2f}; "
                                 f"teto (maior das categorias) = {g['teto']:.2f}; excedente já apontado pelo B-01 nos vínculos "
                                 f"= {g['coberto']:.2f}; excedente = {g['soma']:.2f} - {g['teto']:.2f} - {g['coberto']:.2f} "
                                 f"= R$ {excedente:.2f}. {LIMITACAO_PESSOA}")))
        return saida


class B03:
    """Mesmo vínculo, mês seguinte, bruto parecido (até `bruto_parecido`): redutor sumiu ou variou mais que `variacao_redutor`.

    Valor envolvido: o redutor do mês anterior (se sumiu) ou |variação|. Lê também a competência anterior à janela.
    `componente = teto_redutor`: se o B-01 apontar o mesmo vínculo e competência, este achado vira evidência dele.
    """
    codigo = "B-03"
    versao = "1.0.0"

    def achados(self, c: Leitura, competencias: list[str], parametros: dict) -> list[Achado]:
        if not competencias:
            return []
        var = float(parametros.get("variacao_redutor", 0.30))
        parecido = float(parametros.get("bruto_parecido", 0.10))
        leitura = [_anterior(competencias[0])] + competencias
        saida = []
        for r in c.linhas(f"""
                WITH k AS (SELECT DISTINCT cod_orgao, matricula FROM "{c.e}".remuneracao
                           WHERE competencia = ANY(%s) AND teto_redutor > 0),
                     v AS (SELECT competencia, cod_orgao, matricula, max(orgao) AS orgao, max(chave_pessoa) AS chave_pessoa,
                                  sum(bruto) AS bruto, sum(teto_redutor) AS redutor
                           FROM "{c.e}".remuneracao JOIN k USING (cod_orgao, matricula)
                           WHERE competencia = ANY(%s) GROUP BY 1, 2, 3),
                     s AS (SELECT v.*, lag(competencia) OVER w AS comp_ant, lag(bruto) OVER w AS bruto_ant,
                                  lag(redutor) OVER w AS redutor_ant
                           FROM v WINDOW w AS (PARTITION BY cod_orgao COLLATE "C", matricula COLLATE "C" ORDER BY competencia COLLATE "C"))
                SELECT * FROM s
                WHERE competencia = ANY(%s) AND redutor_ant > 0
                  AND comp_ant = to_char(to_date(competencia, 'YYYY-MM') - interval '1 month', 'YYYY-MM')
                  AND abs(bruto - bruto_ant) <= %s * bruto_ant
                  AND (redutor = 0 OR abs(redutor - redutor_ant) > %s * redutor_ant)
                ORDER BY competencia, cod_orgao, matricula""", [leitura, leitura, competencias, parecido, var]):
            sumiu = r["redutor"] == 0
            valor = round(r["redutor_ant"] if sumiu else abs(r["redutor"] - r["redutor_ant"]), 2)
            pct = (r["redutor"] - r["redutor_ant"]) / r["redutor_ant"] * 100
            vb = (r["bruto"] - r["bruto_ant"]) / r["bruto_ant"] * 100 if r["bruto_ant"] else 0.0
            saida.append(Achado(
                chave_fato=f"{r['cod_orgao']}|{r['matricula']}", competencia=r["competencia"], cod_orgao=r["cod_orgao"],
                orgao=r["orgao"], matricula=r["matricula"], chave_pessoa=r["chave_pessoa"], componente="teto_redutor",
                descricao=(f"Redutor zerado (era R$ {_brl(r['redutor_ant'])}) com bruto parecido" if sumiu else
                           f"Redutor variou {pct:+.0f}% (R$ {_brl(r['redutor_ant'])} → R$ {_brl(r['redutor'])}) com bruto parecido"),
                evidencia=[{"competencia": r["comp_ant"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "bruto": r["bruto_ant"], "teto_redutor": r["redutor_ant"]},
                           {"competencia": r["competencia"], "cod_orgao": r["cod_orgao"], "matricula": r["matricula"],
                            "bruto": r["bruto"], "teto_redutor": r["redutor"]}],
                valor_envolvido=valor, trilhas=["AUD-016..018"],
                memoria_calculo=(f"{r['comp_ant']}: bruto {r['bruto_ant']:.2f}, redutor {r['redutor_ant']:.2f}; "
                                 f"{r['competencia']}: bruto {r['bruto']:.2f} ({vb:+.1f}%, limite ±{parecido:.0%}), "
                                 f"redutor {r['redutor']:.2f} ({pct:+.1f}%, limite ±{var:.0%}). Valor envolvido = "
                                 + ("redutor anterior" if sumiu else "|variação do redutor|") + f" = R$ {valor:.2f}")))
        return saida


def _anterior(comp: str) -> str:
    a, m = map(int, comp.split("-"))
    return f"{a - 1}-12" if m == 1 else f"{a}-{m - 1:02d}"
