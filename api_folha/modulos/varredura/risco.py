"""Pontuação de risco (0 a 100) e criticidade da ocorrência.

Nota = soma de seis fatores, com os pesos de [pontuacao] em catalogo.toml:
  base (prioridade da regra), valor (faixa do valor mensal médio; envolvido vale `fator_envolvido` da faixa),
  meses afetados (até `meses_maximo`), reincidência (o vínculo já tinha outra ocorrência desta regra),
  outras regras que apontaram o mesmo fato, e confiabilidade histórica da regra (precisão das decisões humanas).
Classe pela nota: Crítica, Alta, Média ou Baixa (limites em `classes`). Depois vêm os tetos, que só rebaixam:
regra em modo sombra não passa de Média, e a regra ou o achado podem ter `criticidade_maxima`.
Tudo que compôs a nota vai em `fatores`, que a ficha mostra.
"""
from dataclasses import dataclass, field

ORDEM = ("baixa", "media", "alta", "critica")


@dataclass
class Entrada:
    prioridade: int
    valor_potencial: float = 0.0
    valor_envolvido: float = 0.0
    meses: int = 1
    reincidente: bool = False
    regras_sobrepostas: list[str] = field(default_factory=list)
    confirmadas: int = 0
    descartadas: int = 0


def _faixa(valor: float, faixas) -> float:
    pontos = 0.0
    for a_partir_de, p in faixas:
        if valor >= a_partir_de:
            pontos = float(p)
    return pontos


def pontuar(x: Entrada, pesos: dict) -> tuple[float, dict]:
    """(nota, fatores). Nota arredondada a 2 casas e limitada a 0..100."""
    meses = max(1, x.meses)
    if x.valor_potencial > 0:
        tipo, mensal, mult = "potencial", x.valor_potencial / meses, 1.0
    else:
        tipo, mensal, mult = "envolvido", x.valor_envolvido / meses, float(pesos["fator_envolvido"])
    decididas = x.confirmadas + x.descartadas
    com_historico = decididas >= pesos["confiabilidade_decisoes_minimas"]
    precisao = x.confirmadas / decididas if decididas else None
    taxa = precisao if com_historico else float(pesos["confiabilidade_sem_historico"])
    outras = sorted(set(x.regras_sobrepostas))
    f = {
        "base": {"prioridade": x.prioridade, "pontos": x.prioridade * pesos["pontos_por_prioridade"]},
        "valor": {"tipo": tipo, "valor_mensal_medio": round(mensal, 2), "pontos_faixa": _faixa(mensal, pesos["faixas_valor"]),
                  "multiplicador": mult, "pontos": _faixa(mensal, pesos["faixas_valor"]) * mult},
        "meses": {"meses": x.meses, "contados": min(meses, pesos["meses_maximo"]),
                  "pontos": min(meses, pesos["meses_maximo"]) * pesos["pontos_por_mes"]},
        "reincidencia": {"reincidente": x.reincidente, "pontos": pesos["reincidencia"] if x.reincidente else 0},
        "outras_regras": {"regras": outras,
                          "pontos": min(len(outras), pesos["regras_sobrepostas_maximo"]) * pesos["pontos_por_regra_sobreposta"]},
        "confiabilidade": {"decididas": decididas, "confirmadas": x.confirmadas,
                           "precisao": None if precisao is None else round(precisao, 4), "com_historico": com_historico,
                           "taxa_usada": round(taxa, 4), "pontos": pesos["confiabilidade"] * taxa},
    }
    for v in f.values():
        v["pontos"] = round(float(v["pontos"]), 2)
    nota = round(min(100.0, max(0.0, sum(v["pontos"] for v in f.values()))), 2)
    return nota, f


def classe(nota: float, limites: dict) -> str:
    for c in ("critica", "alta", "media"):
        if nota >= limites[c]:
            return c
    return "baixa"


def criticidade(nota: float, pesos: dict, modo: str, *maximas: str | None) -> tuple[str, dict]:
    """Classe final e o registro de cada rebaixamento. Sombra: nunca Crítica nem Alta."""
    original = classe(nota, pesos["classes"])
    crit, reg = original, {"classe_pela_nota": original}
    if modo == "sombra" and ORDEM.index(crit) > ORDEM.index("media"):
        crit = "media"
    reg["rebaixada_por_sombra"] = crit != original
    for m in maximas:
        if m and ORDEM.index(crit) > ORDEM.index(m):
            crit, reg["limitada_a"] = m, m
    reg["criticidade"] = crit
    return crit, reg
