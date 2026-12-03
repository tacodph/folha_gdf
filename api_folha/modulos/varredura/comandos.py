"""Comandos de linha de comando do módulo varredura."""
import argparse

from nucleo import postgres
from nucleo.config import Config
from nucleo.util import validar_competencia
from . import catalogo, tabelas


def criar(cfg: Config, argv: list[str]) -> int:
    regras = catalogo.carregar()
    with postgres.conectar(cfg) as conn:
        tabelas.criar(conn, cfg.pg_esquema, regras)
    print(f"Esquema {cfg.pg_esquema}: tabelas {', '.join(tabelas.TABELAS)} prontas; {len(regras)} regras no estado.")
    return 0


def regras(cfg: Config, argv: list[str]) -> int:
    cat = catalogo.carregar()
    try:
        c = postgres.abrir_leitura(cfg)
        with c.conn:
            modos = tabelas.modos(c)
    except Exception as e:  # o catálogo é útil mesmo sem banco
        print(f"(sem acesso ao banco: {e}; modo mostrado é o padrão)")
        modos = {}
    print(f"{'código':7} {'versão':7} {'modo':9} {'valor':10} {'crit.':6} {'responsável':32} nome")
    for r in cat.values():
        print(f"{r.codigo:7} {r.versao:7} {modos.get(r.codigo, 'sombra'):9} {r.tipo_de_valor:10} "
              f"{r.criticidade_padrao:6} {r.responsavel:32} {r.nome}")
    a_validar = sum(p["a_validar"] for r in cat.values() for p in r.parametros.values())
    print(f"\n{len(cat)} regras; {a_validar} parâmetros a validar com a Folha e a PGDF.")
    return 0


def estado(cfg: Config, argv: list[str]) -> int:
    c = postgres.abrir_leitura(cfg)
    with c.conn:
        if not tabelas.existem(c):
            print("Tabelas da varredura não existem. Rode: python main.py varredura criar")
            return 1
        ex = c.linhas(f"""SELECT estado, count(*) AS n, max(iniciada_em) AS ultima
                          FROM "{c.e}".varredura_execucao GROUP BY estado ORDER BY estado""")
        print("Execuções:", ", ".join(f"{x['estado']} {x['n']} (última {x['ultima']:%Y-%m-%d %H:%M})" for x in ex) or "nenhuma")
        oc = c.linhas(f"""SELECT regra, status, count(*) AS n, sum(valor_potencial) AS potencial, sum(valor_envolvido) AS envolvido
                          FROM "{c.e}".varredura_ocorrencia GROUP BY regra, status ORDER BY regra, status""")
        if not oc:
            print("Ocorrências: nenhuma")
        for x in oc:
            print(f"  {x['regra']:6} {x['status']:12} {x['n']:7}  potencial R$ {x['potencial']:>16,.2f}  envolvido R$ {x['envolvido']:>16,.2f}")
    return 0


def executar(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="varredura executar", description="Roda as regras implementadas numa janela de competências.")
    p.add_argument("--desde", type=validar_competencia, required=True, help="primeira competência AAAA-MM")
    p.add_argument("--ate", type=validar_competencia, help="última competência AAAA-MM (padrão: igual a --desde)")
    p.add_argument("--regra", action="append", help="só esta regra (pode repetir, ou separar por vírgula)")
    a = p.parse_args(argv)
    regras = [r.strip().upper() for item in a.regra or [] for r in item.split(",") if r.strip()] or None
    from . import motor
    try:
        r = motor.varrer(cfg, a.desde, a.ate, regras)
    except (ValueError, RuntimeError) as e:
        print(e)
        return 2
    print(f"Execução {r['execucao_id']}: {r['competencia_inicio']} a {r['competencia_fim']}, "
          f"{len(r['competencias'])} competência(s), {_brl(r['linhas_varridas'])[:-3]} linhas varridas")
    if not r["competencias"]:
        print("Nenhuma competência carregada nessa janela. Rode: python main.py dados_abertos sincronizar")
    print(f"{'regra':6} {'modo':8} {'ocorr.':>7} {'novas':>6} {'atualiz.':>8} {'potencial (R$)':>18} {'envolvido (R$)':>18} {'tempo':>7}")
    for i in r["regras"]:
        print(f"{i['codigo']:6} {i['modo']:8} {i['ocorrencias']:7} {i['novas']:6} {i['atualizadas']:8} "
              f"{_brl(i['valor_potencial']):>18} {_brl(i['valor_envolvido']):>18} {i['segundos']:6.1f}s")
        if i["erro"]:
            print(f"       ERRO: {i['erro']}")
    if r["absorvidos_por_sobreposicao"]:
        print(f"{r['absorvidos_por_sobreposicao']} achado(s) de regras sobrepostas entraram como evidência da regra principal.")
    return 1 if any(i["erro"] for i in r["regras"]) else 0


def teto_observado(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="varredura teto-observado",
                                description="Valores mais frequentes de (bruto − teto_redutor) nas linhas com redutor: pistas do teto real.")
    p.add_argument("--competencia", type=validar_competencia, required=True, help="competência AAAA-MM")
    p.add_argument("--limite", type=int, default=15, help="quantos valores mostrar (padrão 15)")
    a = p.parse_args(argv)
    from .regras.teto import GERAL, carregar_tetos
    geral = next((t for t in carregar_tetos()[0] if t.categoria == GERAL and t.vale_em(a.competencia)), None)
    c = postgres.abrir_leitura(cfg)
    with c.conn:
        linhas = c.linhas(f"""
            SELECT round(bruto - teto_redutor, 2) AS valor, count(*) AS linhas, count(DISTINCT cod_orgao) AS orgaos,
                   string_agg(DISTINCT left(btrim(orgao), 40), '; ') AS nomes
            FROM "{c.e}".remuneracao WHERE competencia = %s AND teto_redutor > 0
            GROUP BY 1 ORDER BY 2 DESC, 1 DESC LIMIT %s""", [a.competencia, a.limite])
        total = c.valor(f'SELECT count(*) FROM "{c.e}".remuneracao WHERE competencia = %s AND teto_redutor > 0', [a.competencia])
    print(f"{a.competencia}: {total} linhas com teto_redutor > 0. Teto geral no arquivo: "
          + (f"R$ {_brl(geral.valor)}" if geral else "nenhum vigente"))
    print(f"{'bruto − redutor (R$)':>21} {'linhas':>7} {'órgãos':>6} {'% do teto':>9}  órgãos (amostra)")
    for r in linhas:
        pct = f"{r['valor'] / geral.valor:9.2%}" if geral else f"{'':9}"
        nomes = r["nomes"] if len(r["nomes"]) <= 90 else r["nomes"][:87] + "..."
        print(f"{_brl(r['valor']):>21} {r['linhas']:7} {r['orgaos']:6} {pct}  {nomes}")
    return 0


def calibrar(cfg: Config, argv: list[str]) -> int:
    argparse.ArgumentParser(prog="varredura calibrar", description="Decisões e precisão por regra, e se está apta a promover.").parse_args(argv)
    from . import calibracao
    crit = catalogo.promocao()
    with postgres.conectar(cfg) as conn:
        tabelas.criar(conn, cfg.pg_esquema, catalogo.carregar())
        linhas = calibracao.resumo(conn, postgres.identificador(cfg.pg_esquema))
    print(f"Promoção a produção: {crit['decisoes_minimas']} decisões ou mais e precisão ≥ {crit['precisao_minima']:.0%}. Sempre manual.")
    print(f"{'regra':6} {'modo':9} {'geradas':>8} {'confirm.':>8} {'descart.':>8} {'em aberto':>9} {'precisão':>8}  apta")
    for r in linhas:
        prec = f"{r['precisao']:8.1%}" if r["precisao"] is not None else f"{'—':>8}"
        apta = "SIM" if r["apta"] else f"não ({r['falta']})"
        print(f"{r['codigo']:6} {r['modo']:9} {r['geradas']:8} {r['confirmadas']:8} {r['descartadas']:8} {r['em_aberto']:9} {prec}  {apta}")
    return 0


def _mudar_modo(cfg: Config, argv: list[str], para: str) -> int:
    nome = "promover" if para == "producao" else "rebaixar"
    p = argparse.ArgumentParser(prog=f"varredura {nome}", description=f"{'Promove a regra a produção' if para == 'producao' else 'Volta a regra a modo sombra'} (registrado na trilha).")
    p.add_argument("regra", help="código da regra, ex.: Q-03")
    p.add_argument("--ator", default=None, help="quem decide (padrão: usuário do sistema)")
    p.add_argument("--motivo", default="", help="justificativa registrada no evento")
    a = p.parse_args(argv)
    import getpass
    from . import calibracao
    codigo, ator = a.regra.strip().upper(), a.ator or getpass.getuser()
    if para == "producao":
        print(f"Promover {codigo} a produção: as próximas ocorrências poderão sair Crítica ou Alta.")
        if input(f"Digite o código da regra ({codigo}) para confirmar: ").strip().upper() != codigo:
            print("Confirmação não confere. Nada foi alterado.")
            return 2
    try:
        with postgres.conectar(cfg) as conn:
            d = calibracao.mudar_modo(conn, postgres.identificador(cfg.pg_esquema), codigo, para, ator, a.motivo)
    except ValueError as e:
        print(e)
        return 2
    print(f"{codigo}: {d['de']} → {d['para']} (ator {ator}; evento gravado na trilha). "
          "Ocorrências já abertas mantêm a classe até a próxima atualização.")
    return 0


def promover(cfg: Config, argv: list[str]) -> int:
    return _mudar_modo(cfg, argv, "producao")


def rebaixar(cfg: Config, argv: list[str]) -> int:
    return _mudar_modo(cfg, argv, "sombra")


def amostra(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="varredura amostra", description="Sorteia ocorrências descartadas para reavaliação (falso negativo).")
    p.add_argument("--regra", required=True)
    p.add_argument("--n", type=int, default=30)
    p.add_argument("--semente", type=int, default=None, help="mesma semente, mesma amostra")
    p.add_argument("--ator", default=None)
    a = p.parse_args(argv)
    import getpass
    from . import calibracao
    codigo = a.regra.strip().upper()
    with postgres.conectar(cfg) as conn:
        linhas = calibracao.amostra(conn, postgres.identificador(cfg.pg_esquema), codigo, a.n, a.semente, a.ator or getpass.getuser())
    if not linhas:
        print(f"{codigo}: nenhuma ocorrência descartada para sortear.")
        return 0
    print(f"{codigo}: {len(linhas)} ocorrência(s) descartada(s) sorteada(s)" + (f" (semente {a.semente})" if a.semente is not None else "")
          + ". Sorteio registrado na trilha.")
    print(f"{'id':>8} {'competências':15} {'órgão':8} {'matrícula':12} {'pessoa':17} {'potencial':>14} {'envolvido':>14}  decisor | descrição")
    for r in linhas:
        print(f"{r['id']:8} {r['competencia_inicial']}..{r['competencia_final'][5:]:5} {r['cod_orgao'] or '':8} {r['matricula'] or '':12} "
              f"{r['chave_pessoa'] or '':17} {_brl(r['valor_potencial']):>14} {_brl(r['valor_envolvido']):>14}  {r['decisor'] or ''} | {r['descricao']}")
    return 0


def relatorio(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="varredura relatorio", description="Relatório de divergências (executivo, matriz, órgão, fichas, qualidade).")
    p.add_argument("--competencia", type=validar_competencia, required=True)
    p.add_argument("--orgao", help="código do órgão: acrescenta a lista priorizada do órgão")
    p.add_argument("--formato", default="md,csv,html", help="md, csv e/ou html, separados por vírgula")
    p.add_argument("--saida", help="pasta de saída (padrão: dados/relatorios/AAAA-MM/)")
    p.add_argument("--fichas", type=int, default=50, help="fichas das N ocorrências de maior nota (padrão 50), além das Críticas e Altas")
    p.add_argument("--identificar", action="store_true", help="inclui nomes; o pedido fica registrado na trilha")
    p.add_argument("--ator", default=None, help="quem pede a identificação (padrão: usuário do sistema)")
    p.add_argument("--motivo", default="", help="motivo da identificação (registrado no evento)")
    a = p.parse_args(argv)
    formatos = {f.strip().lower() for f in a.formato.split(",") if f.strip()}
    if not formatos or formatos - {"md", "csv", "html"}:
        print("Formato inválido: use md, csv e/ou html.")
        return 2
    import getpass
    from pathlib import Path
    from psycopg.types.json import Jsonb
    from . import relatorio as rel
    e = postgres.identificador(cfg.pg_esquema)
    if a.identificar:  # o registro vem antes da geração: quem pediu e quando fica na trilha mesmo se a geração falhar
        ator = a.ator or getpass.getuser()
        with postgres.conectar(cfg) as conn:
            conn.execute(f'INSERT INTO "{e}".varredura_evento(ocorrencia_id, ator, acao, detalhe) VALUES (NULL, %s, %s, %s)',
                         [ator, "identificacao_nominal", Jsonb({"competencia": a.competencia, "orgao": a.orgao, "formatos": sorted(formatos),
                                                                 "saida": a.saida, "motivo": a.motivo})])
        print(f"Identificação nominal registrada na trilha (ator {ator}).")
    c = postgres.abrir_leitura(cfg)
    with c.conn:
        if not tabelas.existem(c):
            print("Tabelas da varredura não existem. Rode: python main.py varredura executar ...")
            return 1
        arquivos = rel.gerar(c, a.competencia, a.orgao, formatos, Path(a.saida) if a.saida else None, a.identificar, a.fichas)
    pasta = arquivos[0].parent if arquivos else None
    fichas = sum("fichas" in f.parent.name for f in arquivos)
    print(f"{len(arquivos)} arquivo(s) em {pasta}: " + ", ".join(f.name for f in arquivos if "fichas" not in f.parent.name)
          + (f" e {fichas} de fichas" if fichas else ""))
    if not a.saida:
        print(f"Índice atualizado: {rel.indice()}")
    return 0


def indice(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="varredura indice", description="Gera dados/relatorios/index.html com links para os relatórios já gerados (para publicar a pasta).")
    p.add_argument("--pasta", help="pasta dos relatórios (padrão: dados/relatorios/)")
    a = p.parse_args(argv)
    from pathlib import Path
    from . import relatorio as rel
    print(f"Índice gerado: {rel.indice(Path(a.pasta)) if a.pasta else rel.indice()}")
    return 0


def vencidas(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="varredura vencidas", description="Ocorrências com prazo de triagem, decisão ou manifestação vencido.")
    p.add_argument("--orgao")
    p.add_argument("--regra")
    p.add_argument("--limite", type=int, default=200)
    a = p.parse_args(argv)
    from . import fluxo
    c = postgres.abrir_leitura(cfg)
    with c.conn:
        if not tabelas.existem(c):
            print("Tabelas da varredura não existem. Rode: python main.py varredura criar")
            return 1
        linhas = fluxo.vencidas(c, orgao=a.orgao, regra=a.regra.upper() if a.regra else None, limite=a.limite)
    if not linhas:
        print("Nenhuma ocorrência com prazo vencido.")
        return 0
    print(f"{len(linhas)} ocorrência(s) com prazo vencido" + (f" (mostrando até {a.limite})" if len(linhas) == a.limite else "") + ":")
    print(f"{'id':>8} {'regra':6} {'crit.':6} {'status':11} {'vencido':12} {'venceu em':10} {'órgão':8} {'matrícula':12} responsável | descrição")
    for r in linhas:
        print(f"{r['id']:8} {r['regra']:6} {r['criticidade']:6} {r['status']:11} {r['prazo_vencido']:12} {r['venceu_em']:%d/%m/%Y} "
              f"{r['cod_orgao'] or '':8} {r['matricula'] or r['chave_pessoa'] or '':12} {r['responsavel']} | {r['descricao']}")
    return 0


def documentar(cfg: Config, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="varredura documentar", description="Regera no LEIAME o catálogo e os parâmetros a validar, a partir do TOML.")
    p.add_argument("--verificar", action="store_true", help="só confere; sai com 1 se o LEIAME estiver desatualizado")
    a = p.parse_args(argv)
    from . import documentacao
    em_dia = documentacao.documentar(verificar=a.verificar)
    print("LEIAME em dia com o catálogo." if em_dia else ("LEIAME desatualizado: rode python main.py varredura documentar."
                                                         if a.verificar else f"LEIAME atualizado: {documentacao.LEIAME}"))
    return 1 if a.verificar and not em_dia else 0


def _brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


COMANDOS = {"criar": criar, "regras": regras, "estado": estado, "executar": executar, "teto-observado": teto_observado,
            "calibrar": calibrar, "promover": promover, "rebaixar": rebaixar, "amostra": amostra, "relatorio": relatorio, "indice": indice, "vencidas": vencidas, "documentar": documentar}
