"""Rotas HTTP do módulo dados_abertos (somente leitura: histórico de cargas e qualidade, no PostgreSQL)."""
from fastapi import APIRouter, Depends, Query

from nucleo.dependencias import conexao

rotas = APIRouter()


@rotas.get("/cargas", summary="Histórico de cargas com conciliação")
def listar_cargas(somente_ativas: bool = False, c=Depends(conexao)):
    sql = ("SELECT id, referencia AS competencia, arquivo, versao_origem, iniciada_em, linhas_origem, linhas_carregadas, "
           "bruto_origem, bruto_carregado, liquido_origem, liquido_carregado, conciliada, ativa, observacao "
           f'FROM "{c.e}".carga WHERE fonte = \'dados_abertos\'' + (" AND ativa" if somente_ativas else "") + " ORDER BY referencia, id")
    return c.linhas(sql)


@rotas.get("/qualidade", summary="Verificações de qualidade da carga ativa de cada competência")
def qualidade(competencia: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), c=Depends(conexao)):
    sql = ("SELECT k.referencia AS competencia, q.verificacao, q.descricao, q.quantidade "
           f'FROM "{c.e}".dados_abertos_qualidade q JOIN "{c.e}".carga k ON k.id = q.carga_id WHERE k.ativa')
    p = []
    if competencia:
        sql += " AND k.referencia = %s"; p.append(competencia)
    return c.linhas(sql + " ORDER BY k.referencia, q.verificacao", p)
