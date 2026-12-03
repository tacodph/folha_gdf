"""Dependências FastAPI compartilhadas pelos módulos."""
from fastapi import HTTPException, Request

from . import postgres


def conexao(request: Request):
    """Uma conexão PostgreSQL somente leitura por requisição (`postgres.Leitura`).

    ponytail: sem pool; abrir conexão custa poucos ms em rede local e o uso é interno e de baixo volume.
    Se a API passar a atender muitos usuários, trocar por psycopg_pool.ConnectionPool aqui (único ponto).
    """
    estado = request.app.state
    if not estado.esquema_pronto:  # rechecado a cada requisição até existir: não exige reiniciar após pg-criar
        estado.esquema_pronto = not postgres.tabelas_faltando(estado.config)
        if not estado.esquema_pronto:
            raise HTTPException(503, "Esquema sem as tabelas da carga. Rode: python main.py dados_abertos pg-criar")
    c = postgres.abrir_leitura(estado.config)
    try:
        yield c
    finally:
        c.conn.close()
