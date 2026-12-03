"""Configuração única, lida de variáveis de ambiente (com valores padrão)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _carregar_env(caminho: Path) -> None:
    """Lê o arquivo `.env` (CHAVE=valor por linha) sem sobrescrever variáveis já definidas.

    O `.env` guarda a senha do banco fora do código e fora do git (está no .gitignore).
    """
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8-sig").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        valor = valor.strip().strip('"').strip("'")
        os.environ.setdefault(chave.strip(), valor)


_carregar_env(RAIZ / ".env")


def _lista(valor: str) -> list[str]:
    return [v.strip() for v in valor.split(",") if v.strip()]


@dataclass(frozen=True)
class Config:
    # Banco analítico (DuckDB). Um arquivo só, fácil de copiar e versionar fora do git.
    banco: Path = field(default_factory=lambda: Path(os.environ.get("FOLHA_BANCO", RAIZ / "dados" / "folha.duckdb")))
    # Pasta onde os arquivos baixados ficam guardados (cache bruto, nunca alterado).
    pasta_brutos: Path = field(default_factory=lambda: Path(os.environ.get("FOLHA_BRUTOS", RAIZ / "dados" / "brutos")))
    # Módulos ativos, na ordem de carga. Desligar um módulo = tirar o nome daqui.
    modulos: list[str] = field(default_factory=lambda: _lista(os.environ.get("FOLHA_MODULOS", "dados_abertos,consulta,varredura")))
    host: str = field(default_factory=lambda: os.environ.get("FOLHA_HOST", "127.0.0.1"))
    porta: int = field(default_factory=lambda: int(os.environ.get("FOLHA_PORTA", "8000")))
    # Onde a carga grava: 'duckdb' (arquivo local, padrão) ou 'postgres' (banco vifgdf, esquema vifgdf).
    destino: str = field(default_factory=lambda: os.environ.get("FOLHA_DESTINO", "duckdb").lower())
    # PostgreSQL. A senha vem só de variável de ambiente ou do .env, nunca do código.
    pg_host: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_HOST", "localhost"))
    pg_porta: int = field(default_factory=lambda: int(os.environ.get("FOLHA_PG_PORTA", "5432")))
    pg_banco: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_BANCO", "vifgdf"))
    pg_esquema: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_ESQUEMA", "vifgdf"))
    pg_usuario: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_USUARIO", "postgres"))
    pg_senha: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_SENHA") or os.environ.get("PGPASSWORD", ""), repr=False)
    pg_sslmode: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_SSLMODE", "prefer"))
    # Rotas de escrita da varredura (decisões): desligadas por padrão, porque a API ainda não tem autenticação.
    # Usam um usuário de banco próprio, com permissão só nas tabelas varredura_* (sql/varredura_usuario_escrita.sql).
    varredura_escrita: bool = field(default_factory=lambda: os.environ.get("FOLHA_VARREDURA_ESCRITA", "") == "1")
    pg_usuario_escrita: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_USUARIO_ESCRITA", ""))
    pg_senha_escrita: str = field(default_factory=lambda: os.environ.get("FOLHA_PG_SENHA_ESCRITA", ""), repr=False)
    # Limite de linhas por página nas consultas.
    limite_max: int = field(default_factory=lambda: int(os.environ.get("FOLHA_LIMITE_MAX", "1000")))


def carregar() -> Config:
    return Config()
