"""Comandos de linha de comando do módulo dados_abertos."""
import argparse
from pathlib import Path

from nucleo import banco
from nucleo.config import Config
from nucleo.util import validar_competencia
from . import carga, fonte


def _filtrar(recursos, desde=None, ate=None, competencia=None):
    return [r for r in recursos
            if (not competencia or r.competencia == competencia)
            and (not desde or r.competencia >= desde) and (not ate or r.competencia <= ate)]


def _args_destino(p: argparse.ArgumentParser):
    p.add_argument("--destino", choices=["duckdb", "postgres"],
                   help="onde gravar (padrão: FOLHA_DESTINO, ou duckdb). 'postgres' grava no banco/esquema do .env")


def _args_periodo(p: argparse.ArgumentParser):
    p.add_argument("--competencia", type=validar_competencia, help="uma competência AAAA-MM")
    p.add_argument("--desde", type=validar_competencia, help="primeira competência AAAA-MM")
    p.add_argument("--ate", type=validar_competencia, help="última competência AAAA-MM")


def recursos(cfg: Config, argv: list[str]) -> int:
    for r in fonte.listar_recursos():
        local = fonte.versao_local(cfg.pasta_brutos, r.competencia)
        estado = "baixado" if local == r.modificado else ("desatualizado" if local else "-")
        print(f"{r.competencia}  modificado {r.modificado}  local: {estado}")
    return 0


def baixar(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="dados_abertos baixar"); _args_periodo(p)
    p.add_argument("--forcar", action="store_true")
    a = p.parse_args(argv)
    falhas = []
    for r in _filtrar(fonte.listar_recursos(), a.desde, a.ate, a.competencia):
        try:
            caminho, novo = fonte.baixar(r, cfg.pasta_brutos, a.forcar)
            print(f"{r.competencia}: {'baixado' if novo else 'já estava atualizado'} -> {caminho}")
        except fonte.ErroDownload as e:
            falhas.append(r.competencia)
            print(f"{r.competencia}: FALHOU - {e}")
    if falhas:
        print(f"\n{len(falhas)} competência(s) não baixadas: {', '.join(falhas)}")
    return 1 if falhas else 0


def _destino(cfg: Config, a) -> str:
    return getattr(a, "destino", None) or cfg.destino


def _mostrar(comp: str, r: dict) -> int:
    situacao = "conciliada" if r["conciliada"] else "NÃO conciliada (descartada)"
    print(f"{comp}: {r['linhas']} linhas, bruto R$ {r['bruto']:,.2f}, {situacao}")
    if r["observacao"]:
        print("   ", r["observacao"])
    return 0 if r["conciliada"] else 1


def _carregar_lista(cfg: Config, itens: list[tuple[str, Path, str]], destino: str = "duckdb") -> int:
    falhas = 0
    if destino == "postgres":
        from nucleo import postgres
        from . import carga_pg
        with postgres.conectar(cfg) as conn:
            postgres.criar_esquema(conn, cfg.pg_esquema)
            print(f"Destino: PostgreSQL {cfg.pg_host}:{cfg.pg_porta} banco {cfg.pg_banco}, esquema {cfg.pg_esquema}")
            for comp, caminho, versao in itens:
                falhas += _mostrar(comp, carga_pg.carregar_arquivo_pg(conn, cfg.pg_esquema, caminho, comp, versao))
        return 1 if falhas else 0
    from .carga import ESQUEMA
    banco.criar(cfg.banco, ESQUEMA)
    with banco.sessao(cfg.banco) as c:
        for comp, caminho, versao in itens:
            falhas += _mostrar(comp, carga.carregar_arquivo(c, caminho, comp, versao))
    return 1 if falhas else 0


def carregar(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="dados_abertos carregar",
                                description="Carrega CSVs já baixados (ou um arquivo avulso com --arquivo).")
    _args_periodo(p); _args_destino(p)
    p.add_argument("--arquivo", type=Path, help="CSV avulso; exige --competencia")
    a = p.parse_args(argv)
    dest = _destino(cfg, a)
    if a.arquivo:
        if not a.competencia:
            p.error("--arquivo exige --competencia")
        return _carregar_lista(cfg, [(a.competencia, a.arquivo, "")], dest)
    itens = []
    for caminho in sorted(cfg.pasta_brutos.glob("remuneracao_*.csv")):
        comp = caminho.stem.removeprefix("remuneracao_")
        if (not a.competencia or comp == a.competencia) and (not a.desde or comp >= a.desde) and (not a.ate or comp <= a.ate):
            itens.append((comp, caminho, fonte.versao_local(cfg.pasta_brutos, comp) or ""))
    if not itens:
        print(f"Nenhum CSV em {cfg.pasta_brutos}. Rode antes: python main.py dados_abertos baixar")
        return 1
    return _carregar_lista(cfg, itens, dest)


def sincronizar(cfg: Config, argv: list[str]) -> int:
    """Baixa o que mudou na origem e carrega só esses arquivos."""
    p = argparse.ArgumentParser(prog="dados_abertos sincronizar"); _args_periodo(p); _args_destino(p)
    a = p.parse_args(argv)
    dest = _destino(cfg, a)
    if dest == "postgres":
        from nucleo import postgres
        from . import carga_pg
        with postgres.conectar(cfg) as conn:
            postgres.criar_esquema(conn, cfg.pg_esquema)
            carregadas = carga_pg.cargas_ativas(conn, cfg.pg_esquema)
    else:
        from .carga import ESQUEMA
        banco.criar(cfg.banco, ESQUEMA)
        with banco.sessao(cfg.banco) as c:
            carregadas = {(ref, ver or "") for ref, ver in c.execute(
                "SELECT referencia, versao_origem FROM carga WHERE fonte = 'dados_abertos' AND ativa").fetchall()}
    itens, falhas = [], []
    for r in _filtrar(fonte.listar_recursos(), a.desde, a.ate, a.competencia):
        try:
            caminho, _ = fonte.baixar(r, cfg.pasta_brutos)
        except fonte.ErroDownload as e:
            falhas.append(r.competencia)
            print(f"{r.competencia}: FALHOU - {e}")
            continue
        if (r.competencia, r.modificado) not in carregadas:
            itens.append((r.competencia, caminho, r.modificado))
    codigo = _carregar_lista(cfg, itens, dest) if itens else 0
    if not itens and not falhas:
        print("Tudo atualizado.")
    if falhas:
        print(f"\n{len(falhas)} competência(s) não baixadas: {', '.join(falhas)}")
    return 1 if (falhas or codigo) else 0


def pg_testar(cfg: Config, argv: list[str]) -> int:
    """Confere host, banco, esquema e permissões do PostgreSQL, sem gravar nada."""
    from nucleo import postgres
    try:
        r = postgres.testar(cfg)
    except Exception as e:  # mensagem direta; nunca imprime a senha
        print(f"Falha ao conectar em {cfg.pg_host}:{cfg.pg_porta}, banco {cfg.pg_banco}, usuário {cfg.pg_usuario}: {e}")
        return 1
    for k, v in r.items():
        print(f"{k}: {v}")
    if not r["esquema_existe"] and not r["pode_criar_esquema_no_banco"]:
        print("O esquema não existe e o usuário não pode criá-lo: peça ao DBA para criar o esquema ou conceder CREATE no banco.")
        return 1
    return 0


def pg_criar(cfg: Config, argv: list[str]) -> int:
    """Cria o esquema e as tabelas (idempotente). Também acontece sozinho na primeira carga."""
    from nucleo import postgres
    with postgres.conectar(cfg) as conn:
        postgres.criar_esquema(conn, cfg.pg_esquema)
    print(f"Esquema {cfg.pg_esquema} pronto no banco {cfg.pg_banco}: tabelas carga, remuneracao, dados_abertos_qualidade e visão remuneracao_item.")
    return 0


def pg_cargas(cfg: Config, argv: list[str]) -> int:
    from nucleo import postgres
    e = postgres.identificador(cfg.pg_esquema)
    with postgres.conectar(cfg) as conn, conn.cursor() as cur:
        cur.execute(f'SELECT id, referencia, linhas_carregadas, bruto_carregado, conciliada, ativa, iniciada_em '
                    f'FROM "{e}".carga ORDER BY referencia, id')
        for r in cur.fetchall():
            print(r)
    return 0


def mysql_exportar(cfg: Config, argv: list[str]) -> int:
    """Gera um .sql.gz por competência com a carga ativa do PostgreSQL, para carregar num MySQL/MariaDB."""
    p = argparse.ArgumentParser(prog="dados_abertos mysql-exportar",
                                description="Exporta a carga do PostgreSQL para arquivos .sql.gz do MySQL (ver hostinger_comandos.md).")
    _args_periodo(p)
    p.add_argument("--saida", type=Path, help="pasta (padrão: dados/mysql/)")
    a = p.parse_args(argv)
    from nucleo import postgres
    from nucleo.config import RAIZ
    from . import exportar_mysql
    pasta = a.saida or RAIZ / "dados" / "mysql"
    with postgres.conectar(cfg) as conn:
        comps = [c for c in exportar_mysql.competencias(conn, cfg.pg_esquema)
                 if (not a.competencia or c == a.competencia) and (not a.desde or c >= a.desde) and (not a.ate or c <= a.ate)]
        if not comps:
            print("Nenhuma carga ativa no período.")
            return 1
        for comp in comps:
            caminho, n = exportar_mysql.exportar(conn, cfg.pg_esquema, comp, pasta)
            print(f"{comp}: {n} linhas -> {caminho} ({caminho.stat().st_size / 1e6:.1f} MB)")
    return 0


def cargas(cfg: Config, argv: list[str]) -> int:
    with banco.sessao(cfg.banco, somente_leitura=True) as c:
        for r in banco.linhas(c, "SELECT id, referencia, linhas_carregadas, bruto_carregado, conciliada, ativa, iniciada_em "
                                 "FROM carga WHERE fonte = 'dados_abertos' ORDER BY referencia, id"):
            print(r)
    return 0


COMANDOS = {"recursos": recursos, "baixar": baixar, "carregar": carregar, "sincronizar": sincronizar, "cargas": cargas,
            "pg-testar": pg_testar, "pg-criar": pg_criar, "pg-cargas": pg_cargas, "mysql-exportar": mysql_exportar}
