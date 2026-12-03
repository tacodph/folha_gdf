"""Rotas HTTP do módulo consulta."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from nucleo.dependencias import conexao
from . import consultas

rotas = APIRouter()
COMP = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="AAAA-MM; padrão: última carregada")


def _comp(c, competencia: str | None) -> str:
    comp = competencia or consultas.ultima_competencia(c)
    if not comp:
        raise HTTPException(404, "Nenhuma competência carregada. Rode: python main.py dados_abertos sincronizar")
    return comp


@rotas.get("/competencias", summary="Competências carregadas, com totais")
def competencias(c=Depends(conexao)):
    return consultas.competencias(c)


@rotas.get("/orgaos", summary="Totais por órgão numa competência")
def orgaos(competencia: str | None = COMP, c=Depends(conexao)):
    return consultas.orgaos(c, _comp(c, competencia))


@rotas.get("/remuneracoes", summary="Lista paginada de remunerações com filtros")
def remuneracoes(request: Request, competencia: str | None = COMP,
                 cod_orgao: str | None = None, orgao: str | None = None, matricula: str | None = None,
                 chave_pessoa: str | None = None, nome: str | None = None, cargo: str | None = None,
                 funcao: str | None = None, situacao: str | None = None,
                 bruto_min: float | None = None, bruto_max: float | None = None,
                 ordem: Literal["bruto", "liquido", "nome", "matricula"] = "bruto",
                 limite: int = Query(100, ge=1), pagina: int = Query(1, ge=1), c=Depends(conexao)):
    limite = min(limite, request.app.state.config.limite_max)
    filtros = dict(cod_orgao=cod_orgao, orgao=orgao, matricula=matricula, chave_pessoa=chave_pessoa, nome=nome,
                   cargo=cargo, funcao=funcao, situacao=situacao, bruto_min=bruto_min, bruto_max=bruto_max)
    return consultas.remuneracoes(c, _comp(c, competencia), filtros, ordem, limite, pagina)


@rotas.get("/remuneracoes/{competencia}/{cod_orgao}/{matricula}", summary="Explique este contracheque")
def detalhe(competencia: str, cod_orgao: str, matricula: str, c=Depends(conexao)):
    d = consultas.detalhe(c, competencia, cod_orgao, matricula)
    if d is None:
        raise HTTPException(404, "Remuneração não encontrada")
    return d


@rotas.get("/servidores/{matricula}/historico", summary="Série histórica de uma matrícula")
def historico(matricula: str, cod_orgao: str | None = None, c=Depends(conexao)):
    h = consultas.historico(c, matricula, cod_orgao)
    if not h:
        raise HTTPException(404, "Matrícula não encontrada")
    return h


@rotas.get("/pessoas/{chave_pessoa}/vinculos", summary="Todos os vínculos da mesma pessoa numa competência")
def vinculos(chave_pessoa: str, competencia: str | None = COMP, c=Depends(conexao)):
    return consultas.vinculos_pessoa(c, chave_pessoa, _comp(c, competencia))
