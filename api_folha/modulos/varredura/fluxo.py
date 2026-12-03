"""Fluxo de decisão humana sobre as ocorrências: transições, contraditório e trilha.

O módulo só registra decisões tomadas por pessoas. Nenhuma função suspende, desconta ou cobra nada.

Transições aceitas (qualquer outra é rejeitada):
    aberta → em_analise | descartada
    em_analise → notificado | confirmada | descartada
    notificado → confirmada | descartada
    confirmada → regularizada

- Toda ação exige `ator` (agente público responsável) e `nota`, e grava um evento na mesma transação, com a
  ocorrência travada por `SELECT ... FOR UPDATE` (duas decisões simultâneas não passam).
- Contraditório: ocorrência histórica (competência anterior à corrente) de regra em `[fluxo].regras_com_contraditorio`
  só vai a `confirmada` depois de `notificado`, com prazo de manifestação e com a manifestação anexada ou a ausência
  registrada depois do prazo. Ocorrência notificada, de qualquer regra, também precisa disso para ser confirmada.
- Natureza (fixada na confirmação): `previa` se a ocorrência é da competência corrente (a mais recente varrida),
  `historica` se não. Valor evitado = `valor_validado` das prévias confirmadas ou regularizadas; valor recuperado =
  `valor_validado` das históricas regularizadas.
- `valor_validado` só na confirmação, entre 0 e o valor potencial da ocorrência.
"""
from datetime import date, datetime

import psycopg
from psycopg.types.json import Jsonb

from . import catalogo

TRANSICOES = {
    "aberta": {"em_analise", "descartada"},
    "em_analise": {"notificado", "confirmada", "descartada"},
    "notificado": {"confirmada", "descartada"},
    "confirmada": {"regularizada"},
}


class ErroFluxo(ValueError):
    """Decisão rejeitada; a mensagem diz por quê."""


class NaoEncontrada(ErroFluxo):
    """A ocorrência não existe."""


def _obrigatorios(ator: str, nota: str) -> tuple[str, str]:
    ator, nota = (ator or "").strip(), (nota or "").strip()
    if not ator:
        raise ErroFluxo("Informe o ator: o agente público responsável pela decisão.")
    if not nota:
        raise ErroFluxo("Informe a nota: a justificativa da decisão.")
    return ator, nota


def _travar(cur, e: str, id_: int) -> dict:
    cur.execute(f"""SELECT id, regra, status, competencia_final, valor_potencial, prazo_manifestacao, manifestacao,
                           manifestacao_ausente, natureza FROM "{e}".varredura_ocorrencia WHERE id = %s FOR UPDATE""", [id_])
    r = cur.fetchone()
    if r is None:
        raise NaoEncontrada(f"Ocorrência {id_} não encontrada.")
    return dict(zip(("id", "regra", "status", "competencia_final", "valor_potencial", "prazo_manifestacao", "manifestacao",
                     "manifestacao_ausente", "natureza"), r))


def competencia_corrente(cur, e: str) -> str | None:
    """A competência mais recente já varrida (fim da última execução concluída)."""
    cur.execute(f"SELECT max(competencia_fim) FROM \"{e}\".varredura_execucao WHERE estado = 'concluida'")
    return cur.fetchone()[0]


def _fechar(conn: psycopg.Connection) -> None:
    """Em conexão sem autocommit, `transaction()` é savepoint: o commit fecha a transação de fato."""
    if not conn.autocommit:
        conn.commit()


def _evento(cur, e: str, id_: int, ator: str, acao: str, detalhe: dict) -> None:
    cur.execute(f'INSERT INTO "{e}".varredura_evento(ocorrencia_id, ator, acao, detalhe) VALUES (%s, %s, %s, %s)',
                [id_, ator, acao, Jsonb(detalhe)])


def decidir(conn: psycopg.Connection, e: str, id_: int, status: str, ator: str, nota: str,
            valor_validado: float | None = None, prazo_manifestacao: date | None = None, hoje: date | None = None) -> dict:
    """Aplica uma transição e grava o evento `decisao`, numa transação. Devolve {de, para, ...}."""
    ator, nota = _obrigatorios(ator, nota)
    hoje = hoje or date.today()
    regras = catalogo.fluxo()
    with conn.transaction(), conn.cursor() as cur:
        o = _travar(cur, e, id_)
        de = o["status"]
        if status not in TRANSICOES.get(de, set()):
            permitidas = sorted(TRANSICOES.get(de, set()))
            raise ErroFluxo(f"Transição {de} → {status} não permitida. A partir de '{de}': "
                            + (", ".join(permitidas) if permitidas else "nenhuma (estado final)") + ".")
        if valor_validado is not None and status != "confirmada":
            raise ErroFluxo("valor_validado só é informado na confirmação.")
        if prazo_manifestacao is not None and status != "notificado":
            raise ErroFluxo("prazo_manifestacao só é informado na notificação.")
        campos = {"status": status, "decisor": ator}
        detalhe = {"de": de, "para": status, "nota": nota}
        if status == "notificado":
            minimo = regras["prazo_manifestacao_minimo_dias"]
            if prazo_manifestacao is None:
                raise ErroFluxo("Notificação exige prazo_manifestacao (data limite para o servidor se manifestar).")
            if (prazo_manifestacao - hoje).days < minimo:
                raise ErroFluxo(f"prazo_manifestacao deve ser pelo menos {minimo} dias depois de hoje ({hoje:%d/%m/%Y}).")
            campos["prazo_manifestacao"] = prazo_manifestacao
            detalhe["prazo_manifestacao"] = prazo_manifestacao.isoformat()
        if status == "confirmada":
            corrente = competencia_corrente(cur, e)
            natureza = "previa" if corrente and o["competencia_final"] >= corrente else "historica"
            if de != "notificado" and natureza == "historica" and o["regra"] in regras["regras_com_contraditorio"]:
                raise ErroFluxo(f"Contraditório obrigatório: ocorrência histórica de {o['regra']} afeta direito do servidor. "
                                "Notifique (status notificado, com prazo_manifestacao) antes de confirmar.")
            if de == "notificado" and not (o["manifestacao"] or o["manifestacao_ausente"]):
                raise ErroFluxo("Antes de confirmar, anexe a manifestação do servidor ou registre a ausência dela depois do prazo "
                                f"({o['prazo_manifestacao']:%d/%m/%Y}).")
            if valor_validado is None:
                raise ErroFluxo("Confirmação exige valor_validado (0 se nada for indevido).")
            pot = float(o["valor_potencial"] or 0)
            if not 0 <= float(valor_validado) <= pot:
                raise ErroFluxo(f"valor_validado deve ficar entre 0 e o valor potencial da ocorrência (R$ {pot:.2f}).")
            campos.update(valor_validado=round(float(valor_validado), 2), natureza=natureza)
            detalhe.update(valor_validado=round(float(valor_validado), 2), natureza=natureza, competencia_corrente=corrente)
        cur.execute(f'UPDATE "{e}".varredura_ocorrencia SET {", ".join(f"{k} = %s" for k in campos)}, atualizada_em = now() '
                    f'WHERE id = %s', [*campos.values(), id_])
        _evento(cur, e, id_, ator, "decisao", detalhe)
    _fechar(conn)
    return {"id": id_, **detalhe}


def manifestar(conn: psycopg.Connection, e: str, id_: int, ator: str, nota: str, texto: str | None = None,
               ausente: bool = False, hoje: date | None = None) -> dict:
    """Anexa a manifestação do servidor ou registra a ausência dela (só depois do prazo). Só em `notificado`."""
    ator, nota = _obrigatorios(ator, nota)
    hoje = hoje or date.today()
    texto = (texto or "").strip()
    if bool(texto) == bool(ausente):
        raise ErroFluxo("Informe o texto da manifestação ou ausente=true, um dos dois.")
    with conn.transaction(), conn.cursor() as cur:
        o = _travar(cur, e, id_)
        if o["status"] != "notificado":
            raise ErroFluxo(f"Manifestação só em ocorrência notificada (status atual: {o['status']}).")
        if ausente and hoje <= o["prazo_manifestacao"]:
            raise ErroFluxo(f"Ausência só pode ser registrada depois do prazo ({o['prazo_manifestacao']:%d/%m/%Y}).")
        if ausente:
            cur.execute(f'UPDATE "{e}".varredura_ocorrencia SET manifestacao_ausente = true, manifestacao_em = now(), '
                        f'atualizada_em = now() WHERE id = %s', [id_])
            detalhe = {"ausente": True, "nota": nota, "prazo_manifestacao": o["prazo_manifestacao"].isoformat()}
        else:
            cur.execute(f'UPDATE "{e}".varredura_ocorrencia SET manifestacao = %s, manifestacao_em = now(), atualizada_em = now() '
                        f'WHERE id = %s', [texto, id_])
            detalhe = {"texto": texto, "nota": nota, "no_prazo": hoje <= o["prazo_manifestacao"]}
        _evento(cur, e, id_, ator, "manifestacao", detalhe)
    _fechar(conn)
    return {"id": id_, **detalhe}


def eventos(c, id_: int) -> list[dict] | None:
    """Trilha da ocorrência (`Leitura`); None se ela não existe."""
    if not c.valor(f'SELECT count(*) FROM "{c.e}".varredura_ocorrencia WHERE id = %s', [id_]):
        return None
    return c.linhas(f'SELECT id, quando, ator, acao, detalhe FROM "{c.e}".varredura_evento WHERE ocorrencia_id = %s ORDER BY id', [id_])


def vencidas(c, agora: datetime | None = None, orgao: str | None = None, regra: str | None = None, limite: int = 200) -> list[dict]:
    """Ocorrências com prazo vencido: triagem (aberta), decisão (em análise ou notificada) e manifestação
    (notificada, prazo passado sem manifestação nem ausência registrada)."""
    agora = agora or datetime.now().astimezone()
    filtros = (" AND cod_orgao = %(orgao)s" if orgao else "") + (" AND regra = %(regra)s" if regra else "")
    return c.linhas(f"""
        SELECT id, regra, criticidade, status, cod_orgao, matricula, chave_pessoa, descricao, responsavel,
               CASE WHEN status = 'aberta' AND prazo_triagem < %(agora)s THEN 'triagem'
                    WHEN status = 'notificado' AND prazo_manifestacao < %(agora)s::date
                         AND manifestacao IS NULL AND NOT manifestacao_ausente THEN 'manifestacao'
                    ELSE 'decisao' END AS prazo_vencido,
               CASE WHEN status = 'aberta' THEN prazo_triagem
                    WHEN status = 'notificado' AND prazo_manifestacao < %(agora)s::date
                         AND manifestacao IS NULL AND NOT manifestacao_ausente THEN prazo_manifestacao::timestamptz
                    ELSE prazo_decisao END AS venceu_em
        FROM "{c.e}".varredura_ocorrencia
        WHERE ((status = 'aberta' AND prazo_triagem < %(agora)s)
            OR (status IN ('em_analise', 'notificado') AND prazo_decisao < %(agora)s)
            OR (status = 'notificado' AND prazo_manifestacao < %(agora)s::date AND manifestacao IS NULL AND NOT manifestacao_ausente))
          {filtros}
        ORDER BY venceu_em, CASE criticidade WHEN 'critica' THEN 0 WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END, id
        LIMIT %(limite)s""", {"agora": agora, "orgao": orgao, "regra": regra, "limite": limite})
