"""Calibração das regras: decisões humanas, precisão, promoção manual de modo e amostragem de controle.

- Decidida = confirmada, regularizada (confirmada e já corrigida) ou descartada. Precisão = confirmadas ÷ decididas.
- Apta a promover: pelo menos `decisoes_minimas` decisões e precisão ≥ `precisao_minima` ([promocao] no catálogo).
- Promover e rebaixar mudam `varredura_regra_estado.modo` e gravam um evento na trilha (`ocorrencia_id` nulo).
  Nunca há promoção automática: só pelo comando, com confirmação digitada.
- Amostra: sorteia ocorrências descartadas de uma regra para um auditor reavaliar (busca de falso negativo).
"""
import random

import psycopg
from psycopg.types.json import Jsonb

from . import catalogo

CONFIRMADAS = ("confirmada", "regularizada")
EM_ABERTO = ("aberta", "em_analise", "notificado")


def atualizar_contagens(conn: psycopg.Connection, e: str) -> dict[str, dict]:
    """Recalcula `confirmadas` e `descartadas` de cada regra a partir do status das ocorrências e devolve
    {regra: {confirmadas, descartadas}}. Só grava quando o número mudou."""
    with conn.cursor() as cur:
        cur.execute(f"""UPDATE "{e}".varredura_regra_estado s SET confirmadas = c.conf, descartadas = c.desc_, atualizado_em = now()
                        FROM (SELECT r.codigo, count(o.id) FILTER (WHERE o.status = ANY(%s)) AS conf,
                                     count(o.id) FILTER (WHERE o.status = 'descartada') AS desc_
                              FROM "{e}".varredura_regra_estado r LEFT JOIN "{e}".varredura_ocorrencia o ON o.regra = r.codigo
                              GROUP BY r.codigo) c
                        WHERE s.codigo = c.codigo AND (s.confirmadas, s.descartadas) IS DISTINCT FROM (c.conf, c.desc_)""",
                    [list(CONFIRMADAS)])
        cur.execute(f'SELECT codigo, confirmadas, descartadas FROM "{e}".varredura_regra_estado')
        r = {c: {"confirmadas": a, "descartadas": b} for c, a, b in cur.fetchall()}
    conn.commit()
    return r


def resumo(conn: psycopg.Connection, e: str, atualizar: bool = True) -> list[dict]:
    """Por regra do estado: modo, geradas, confirmadas, descartadas, em aberto, precisão e se está apta.
    `atualizar=False` para conexão somente leitura (relatório); a contagem vem das ocorrências de qualquer jeito.
    Ocorrência `superada` não conta como gerada."""
    crit = catalogo.promocao()
    if atualizar:
        atualizar_contagens(conn, e)
    linhas = conn.execute(f"""
        SELECT r.codigo, r.versao, r.modo, count(o.id) AS geradas,
               count(o.id) FILTER (WHERE o.status = ANY(%s)) AS confirmadas,
               count(o.id) FILTER (WHERE o.status = 'descartada') AS descartadas,
               count(o.id) FILTER (WHERE o.status = ANY(%s)) AS em_aberto
        FROM "{e}".varredura_regra_estado r
        LEFT JOIN "{e}".varredura_ocorrencia o ON o.regra = r.codigo AND o.status <> 'superada'
        GROUP BY 1, 2, 3 ORDER BY 1""", [list(CONFIRMADAS), list(EM_ABERTO)]).fetchall()
    saida = []
    for codigo, versao, modo, geradas, conf, desc, aberto in linhas:
        decididas = conf + desc
        precisao = conf / decididas if decididas else None
        apta = decididas >= crit["decisoes_minimas"] and precisao is not None and precisao >= crit["precisao_minima"]
        saida.append({"codigo": codigo, "versao": versao, "modo": modo, "geradas": geradas, "confirmadas": conf,
                      "descartadas": desc, "em_aberto": aberto, "decididas": decididas, "precisao": precisao,
                      "apta": apta, "falta": _falta(decididas, precisao, crit)})
    return saida


def _falta(decididas: int, precisao: float | None, crit: dict) -> str:
    motivos = []
    if decididas < crit["decisoes_minimas"]:
        motivos.append(f"{crit['decisoes_minimas'] - decididas} decisão(ões)")
    if precisao is not None and precisao < crit["precisao_minima"]:
        motivos.append(f"precisão {precisao:.0%} < {crit['precisao_minima']:.0%}")
    return ", ".join(motivos)


def mudar_modo(conn: psycopg.Connection, e: str, codigo: str, para: str, ator: str, motivo: str = "") -> dict:
    """Muda o modo de uma regra e grava o evento, numa transação. Promover exige a regra apta."""
    if para not in ("producao", "sombra"):
        raise ValueError(f"modo inválido: {para}")
    linha = next((r for r in resumo(conn, e) if r["codigo"] == codigo), None)
    if linha is None:
        raise ValueError(f"Regra {codigo} não está em varredura_regra_estado. Rode: python main.py varredura criar")
    if linha["modo"] == para:
        raise ValueError(f"{codigo} já está em {para}.")
    if para == "producao" and not linha["apta"]:
        raise ValueError(f"{codigo} não está apta a promover: falta {linha['falta']}.")
    detalhe = {"regra": codigo, "versao": linha["versao"], "de": linha["modo"], "para": para, "decididas": linha["decididas"],
               "confirmadas": linha["confirmadas"], "precisao": linha["precisao"], "motivo": motivo}
    conn.execute(f'UPDATE "{e}".varredura_regra_estado SET modo = %s, atualizado_em = now() WHERE codigo = %s', [para, codigo])
    conn.execute(f'INSERT INTO "{e}".varredura_evento(ocorrencia_id, ator, acao, detalhe) VALUES (NULL, %s, %s, %s)',
                 [ator, "regra_promovida" if para == "producao" else "regra_rebaixada", Jsonb(detalhe)])
    conn.commit()  # mudança de modo e evento juntos
    return detalhe


def amostra(conn: psycopg.Connection, e: str, codigo: str, n: int, semente: int | None = None, ator: str = "auditor") -> list[dict]:
    """Sorteia até `n` ocorrências descartadas da regra (mesma semente, mesma amostra) e registra o sorteio na trilha."""
    ids = [r[0] for r in conn.execute(f"""SELECT id FROM "{e}".varredura_ocorrencia
                                           WHERE regra = %s AND status = 'descartada' ORDER BY id""", [codigo]).fetchall()]
    escolhidos = sorted(random.Random(semente).sample(ids, min(n, len(ids))))
    if not escolhidos:
        return []
    linhas = conn.execute(f"""SELECT id, chave, competencia_inicial, competencia_final, cod_orgao, matricula, chave_pessoa,
                                     descricao, valor_potencial, valor_envolvido, decisor
                              FROM "{e}".varredura_ocorrencia WHERE id = ANY(%s) ORDER BY id""", [escolhidos]).fetchall()
    cols = ("id", "chave", "competencia_inicial", "competencia_final", "cod_orgao", "matricula", "chave_pessoa",
            "descricao", "valor_potencial", "valor_envolvido", "decisor")
    with conn.cursor() as cur:
        cur.executemany(
            f'INSERT INTO "{e}".varredura_evento(ocorrencia_id, ator, acao, detalhe) VALUES (%s, %s, %s, %s)',
            [(i, ator, "amostra_controle", Jsonb({"regra": codigo, "n": n, "semente": semente, "descartadas": len(ids)}))
             for i in escolhidos])
    conn.commit()
    return [dict(zip(cols, r)) for r in linhas]
