"""Rotas HTTP do módulo varredura. Leitura sempre sem nomes.

Escrita (decisão humana e manifestação): desligada por padrão, porque a API não tem autenticação. Só com
FOLHA_VARREDURA_ESCRITA=1, e por um usuário de banco próprio (FOLHA_PG_USUARIO_ESCRITA), diferente do de leitura.
Autenticação com perfis (VIF, seção 11) é pré-requisito antes de uso real.
"""
import dataclasses
import logging
import os
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel

from nucleo import postgres
from nucleo.dependencias import conexao
from . import catalogo, fluxo, relatorio as rel, tabelas

log = logging.getLogger("folha.varredura")
rotas = APIRouter()
if os.environ.get("FOLHA_VARREDURA_ESCRITA") == "1":
    log.warning("Rotas de ESCRITA da varredura LIGADAS (FOLHA_VARREDURA_ESCRITA=1) sem autenticação: "
                "use só em ambiente controlado.")
COMP = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="AAAA-MM")
CRIT = Literal["critica", "alta", "media", "baixa"]
STATUS = Literal["aberta", "em_analise", "notificado", "confirmada", "descartada", "regularizada", "superada"]


def _pronto(c):
    if not tabelas.existem(c):
        raise HTTPException(503, "Tabelas da varredura não existem. Rode: python main.py varredura executar ...")
    return c


def leitura(c=Depends(conexao)):
    return _pronto(c)


@rotas.get("/regras", summary="Catálogo de regras com versão, modo, solução e responsável")
def regras(c=Depends(conexao)):
    modos = tabelas.modos(c)
    return [{**r.como_dict(), "modo": modos.get(r.codigo, "sombra")} for r in catalogo.carregar().values()]


@rotas.get("/ocorrencias", summary="Ocorrências que tocam a competência, priorizadas (sem nomes)")
def ocorrencias(request: Request, competencia: str = COMP, orgao: str | None = None, regra: str | None = None,
                criticidade: CRIT | None = None, status: STATUS | None = None,
                limite: int = Query(100, ge=1), pagina: int = Query(1, ge=1), c=Depends(leitura)):
    limite = min(limite, request.app.state.config.limite_max)
    itens = rel.ocorrencias(c, competencia, orgao, regra.upper() if regra else None, criticidade, status, limite, pagina)
    return {"competencia": competencia, "pagina": pagina, "limite": limite, "itens": itens}


@rotas.get("/ocorrencias/{id_}", summary="Ficha da ocorrência (sem nomes)")
def ficha(id_: int, c=Depends(leitura)):
    f = rel.ficha(c, id_)
    if f is None:
        raise HTTPException(404, "Ocorrência não encontrada")
    return f


@rotas.get("/resumo", summary="Relatório executivo da competência")
def resumo(competencia: str = COMP, orgao: str | None = None, c=Depends(leitura)):
    return rel.resumo(c, competencia, orgao)


@rotas.get("/matriz", summary="Matriz de divergências e soluções")
def matriz(competencia: str = COMP, orgao: str | None = None, c=Depends(leitura)):
    return rel.matriz(c, competencia, orgao)


@rotas.get("/relatorio", summary="Relatório gerado: md, html (autossuficiente) ou csv (matriz)")
def relatorio(competencia: str = COMP, formato: Literal["md", "html", "csv"] = "html", orgao: str | None = None, c=Depends(leitura)):
    nome = f"relatorio_{competencia}{'_orgao_' + orgao if orgao else ''}"
    if formato == "csv":
        corpo, tipo, nome = rel.csv_matriz(rel.matriz(c, competencia, orgao)), "text/csv; charset=utf-8", nome.replace("relatorio", "matriz")
    else:
        doc = rel.documento(c, competencia, orgao)
        corpo, tipo = (doc.md(), "text/markdown; charset=utf-8") if formato == "md" else (doc.html(), "text/html; charset=utf-8")
    return Response(corpo, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}.{formato}"'})


# ------------------------------------------------------------------ escrita (desligada por padrão)

class Decisao(BaseModel):
    status: Literal["em_analise", "notificado", "confirmada", "descartada", "regularizada"]
    ator: str
    nota: str
    valor_validado: float | None = None
    prazo_manifestacao: date | None = None


class Manifestacao(BaseModel):
    ator: str
    nota: str
    texto: str | None = None
    ausente: bool = False


def escrita(request: Request):
    """Conexão de escrita própria (autocommit; o fluxo abre a transação). 403 se desligada."""
    cfg = request.app.state.config
    if not cfg.varredura_escrita:
        raise HTTPException(403, "Rotas de escrita desligadas. A API não tem autenticação: só ligue com "
                                 "FOLHA_VARREDURA_ESCRITA=1 em ambiente controlado.")
    if not cfg.pg_usuario_escrita or not cfg.pg_senha_escrita:
        raise HTTPException(503, "Defina FOLHA_PG_USUARIO_ESCRITA e FOLHA_PG_SENHA_ESCRITA no .env.")
    if cfg.pg_usuario_escrita == cfg.pg_usuario:
        raise HTTPException(503, "O usuário de escrita deve ser diferente do de leitura (FOLHA_PG_USUARIO).")
    conn = postgres.conectar(dataclasses.replace(cfg, pg_usuario=cfg.pg_usuario_escrita, pg_senha=cfg.pg_senha_escrita),
                             autocommit=True)
    try:
        yield conn, postgres.identificador(cfg.pg_esquema)
    finally:
        conn.close()


def _executar(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except fluxo.NaoEncontrada as ex:
        raise HTTPException(404, str(ex))
    except fluxo.ErroFluxo as ex:
        raise HTTPException(409, str(ex))


@rotas.post("/ocorrencias/{id_}/decisao", summary="Registra a decisão humana (transição de status). Desligada por padrão")
def decisao(id_: int, d: Decisao, w=Depends(escrita)):
    conn, e = w
    r = _executar(fluxo.decidir, conn, e, id_, d.status, d.ator, d.nota, d.valor_validado, d.prazo_manifestacao)
    log.info("varredura: ocorrência %s %s → %s por %s", id_, r["de"], r["para"], d.ator)
    return r


@rotas.post("/ocorrencias/{id_}/manifestacao", summary="Anexa a manifestação do servidor ou registra a ausência. Desligada por padrão")
def manifestacao(id_: int, m: Manifestacao, w=Depends(escrita)):
    conn, e = w
    return _executar(fluxo.manifestar, conn, e, id_, m.ator, m.nota, m.texto, m.ausente)


@rotas.get("/ocorrencias/{id_}/eventos", summary="Trilha de eventos da ocorrência")
def eventos(id_: int, c=Depends(leitura)):
    ev = fluxo.eventos(c, id_)
    if ev is None:
        raise HTTPException(404, "Ocorrência não encontrada")
    return ev
