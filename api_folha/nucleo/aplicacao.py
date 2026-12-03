"""Monta a aplicação FastAPI a partir dos módulos ativos. A API lê do PostgreSQL (banco/esquema do .env)."""
import logging

from fastapi import FastAPI

from . import postgres
from .config import Config
from .modulos import Modulo

log = logging.getLogger("folha")


def criar_app(config: Config, modulos: list[Modulo]) -> FastAPI:
    if config.destino != "postgres":
        raise RuntimeError(f"A API lê do PostgreSQL, mas FOLHA_DESTINO={config.destino!r}. "
                           "Defina FOLHA_DESTINO=postgres no .env (o DuckDB continua disponível só para a carga local).")
    app = FastAPI(
        title="API da Folha de Pagamento do GDF",
        description="Leitura do modelo canônico da folha (PostgreSQL). Somente leitura: cargas são feitas pela linha de comando.",
        version="0.2.0",
    )
    app.state.config = config
    try:
        faltando = postgres.tabelas_faltando(config)
    except Exception as e:  # banco fora do ar não impede subir; as rotas respondem 503 até voltar
        log.warning("PostgreSQL indisponível na inicialização (%s:%s): %s", config.pg_host, config.pg_porta, e)
        faltando = ["(sem conexão)"]
    app.state.esquema_pronto = not faltando
    if faltando:
        log.warning("Esquema %s sem %s. Rode: python main.py dados_abertos pg-criar", config.pg_esquema, ", ".join(faltando))

    @app.get("/saude", tags=["núcleo"])
    def saude():
        return {"status": "ok"}

    @app.get("/modulos", tags=["núcleo"])
    def listar_modulos():
        return [{"nome": m.nome, "descricao": m.descricao, "versao": m.versao,
                 "prefixo": m.prefixo or None, "comandos": sorted(m.comandos)} for m in modulos]

    for m in modulos:
        if m.rotas is not None:
            app.include_router(m.rotas, prefix=m.prefixo, tags=[m.nome])
    return app
