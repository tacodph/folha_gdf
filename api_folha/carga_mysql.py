"""Carga completa no MySQL/MariaDB, para servidor sem PostgreSQL (ex.: Hostinger): baixa do portal e grava nas tabelas.

Só usa a biblioteca padrão do Python (3.10 ou mais novo) e o cliente `mysql` da linha de comando: não precisa de pip.
As tabelas vêm de sql/mysql/vifgdf_criar_tabelas.sql. Mesmas regras da carga do PostgreSQL (carga_pg.py):
uma transação por competência, conciliação com os totais lidos do arquivo, carga não conciliada não substitui a
anterior, qualidade em dados_abertos_qualidade.

Configuração no `.env` desta pasta (modelo: env-mysql-exemplo.txt). Uso, pelo atalho que escolhe o Python certo:
    bash run_carga.sh testar      conexão e tabelas
    bash run_carga.sh             carga completa (run): baixa o que mudou no portal e grava
    bash run_carga.sh cargas      histórico das cargas

Arquivos no servidor: este, run_carga.sh, nucleo/ e modulos/dados_abertos/{fonte,leitor}.py (ver hostinger_comandos.md).
"""
import argparse
import os
import re
import subprocess
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"Precisa de Python 3.10 ou mais novo (este é {sys.version.split()[0]}).")

RAIZ = Path(__file__).resolve().parent


def ler_env(caminho: Path) -> None:
    """Lê FOLHA_MYSQL_* e FOLHA_CARGA_* do .env, sem sobrescrever o ambiente (stdlib, sem python-dotenv)."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        chave, _, valor = linha.strip().partition("=")
        if chave.strip().startswith(("FOLHA_MYSQL_", "FOLHA_CARGA_")) and valor:
            os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


ler_env(RAIZ / ".env")
if os.environ.get("FOLHA_MYSQL_SENHA") and not os.environ.get("MYSQL_PWD"):
    os.environ["MYSQL_PWD"] = os.environ["FOLHA_MYSQL_SENHA"]  # o cliente mysql lê daqui: a senha não aparece na linha de comando

sys.path[:0] = [str(RAIZ), str(RAIZ / "modulos" / "dados_abertos")]  # fonte e leitor sem o __init__ do pacote (FastAPI, DuckDB)

import fonte  # noqa: E402
import leitor  # noqa: E402
from nucleo.modelo import COMPONENTES  # noqa: E402
from nucleo.util import chave_pessoa, literal_mysql as lit, validar_competencia  # noqa: E402

LOTE = 1000
NUMERICAS = [*COMPONENTES, "bruto", "liquido"]
TEXTOS = ["orgao", "cpf_mascarado", "nome", "cargo", "funcao", "situacao"]
_NUM = re.compile(r"-?[0-9.]*(,[0-9]*)?")


class ErroMysql(RuntimeError):
    pass


def mysql(args, consulta: str | None = None, entrada=None) -> list[list[str]]:
    """Roda o cliente mysql. `entrada` é um iterável de trechos SQL enviados aos poucos (carga grande sem memória)."""
    cmd = ["mysql", "--batch", "--skip-column-names", "--default-character-set=utf8mb4", "-h", args.host, "-u", args.usuario]
    cmd += ["-e", consulta, args.banco] if consulta else [args.banco]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        for trecho in entrada or ():
            p.stdin.write(trecho)
    except BrokenPipeError:  # o mysql parou num erro: a mensagem vem no stderr
        pass
    except BaseException:  # erro no CSV no meio da carga: derruba o mysql sem COMMIT (a transação é desfeita)
        p.kill()
        p.wait()
        raise
    saida, erro = p.communicate()
    if p.returncode:
        raise ErroMysql(erro.strip() or f"mysql saiu com código {p.returncode}")
    return [linha.split("\t") for linha in saida.splitlines()]


def _numero(texto: str, coluna: str, n: int) -> str:
    t = texto.strip()
    if not _NUM.fullmatch(t):
        raise ValueError(f"Linha {n}, coluna {coluna}: {t!r} fora do formato numérico brasileiro")
    t = t.replace(".", "").replace(",", ".")
    return str(Decimal(t)) if t not in ("", "-", ".", "-.") else "0"


def sql_carga(caminho: Path, competencia: str, versao: str = ""):
    """Gera o SQL de uma competência em trechos. Devolve (gerador, totais_origem)."""
    validar_competencia(competencia)
    cod = leitor.detectar_codificacao(caminho)
    colunas = leitor.ler_cabecalho(caminho, cod)
    origem = leitor.totais_origem(caminho, cod, colunas)
    idx = {c: i for i, c in enumerate(colunas)}
    F, C = lit(leitor.FONTE), lit(competencia)
    cab = (f"INSERT INTO remuneracao (carga_id, fonte, competencia, cod_orgao, matricula, chave_pessoa, {', '.join(TEXTOS)}, "
           f"{', '.join(NUMERICAS)}) VALUES\n")

    def gerar():
        yield ("SET NAMES utf8mb4;\nSET time_zone = '+00:00';\nSET autocommit = 0;\nSTART TRANSACTION;\n"
               f"INSERT INTO carga (fonte, referencia, arquivo, versao_origem, ativa) VALUES ({F}, {C}, {lit(caminho.name)}, {lit(versao)}, 0);\n"
               "SET @id = LAST_INSERT_ID();\n")
        divergentes, lote = 0, []
        with open(caminho, encoding=cod, newline="") as f:
            next(f)
            for n, linha in enumerate(f, start=2):
                if not linha.strip():
                    continue
                p = linha.rstrip("\r\n").split(";")
                if len(p) != len(colunas):
                    raise ValueError(f"Linha {n}: {len(p)} campos, esperado {len(colunas)}")
                txt = {c: (p[idx[c]].strip() or None) if c in idx else None for c in TEXTOS}
                try:
                    divergentes += f"{int(p[idx['ano']]):04d}-{int(p[idx['mes']]):02d}" != competencia
                except ValueError:
                    divergentes += 1
                valores = [_numero(p[idx[c]], c, n) if c in idx else "0" for c in NUMERICAS]
                lote.append(f"(@id, {F}, {C}, {lit(p[idx['cod_orgao']].strip())}, {lit(p[idx['matricula']].strip())}, "
                            f"{lit(chave_pessoa(txt['cpf_mascarado'] or '', txt['nome'] or ''))}, "
                            + ", ".join(lit(txt[c]) for c in TEXTOS) + ", " + ", ".join(valores) + ")")
                if len(lote) == LOTE:
                    yield cab + ",\n".join(lote) + ";\n"
                    lote = []
        if lote:
            yield cab + ",\n".join(lote) + ";\n"
        ok_ant = f"@ok AND fonte = {F} AND referencia = {C} AND ativa AND id <> @id"
        yield ("SELECT count(*), COALESCE(sum(bruto), 0), COALESCE(sum(liquido), 0) INTO @n, @b, @l FROM remuneracao WHERE carga_id = @id;\n"
               f"SET @ok = (@n = {origem['linhas']} AND ABS(@b - {origem['bruto']:.2f}) < 0.01 "
               f"AND ABS(@l - {origem['liquido']:.2f}) < 0.01 AND {divergentes} = 0);\n"
               # não conciliada: fica só o registro da tentativa; conciliada: substitui a carga ativa anterior
               "DELETE FROM remuneracao WHERE carga_id = @id AND NOT @ok;\n"
               f"DELETE FROM remuneracao WHERE carga_id IN (SELECT id FROM carga WHERE {ok_ant});\n"
               f"UPDATE carga SET ativa = 0 WHERE {ok_ant};\n")
        for codigo, (descricao, condicao) in leitor.VERIFICACOES.items():
            de = (f"(SELECT count(*) n FROM remuneracao WHERE carga_id = @id GROUP BY cod_orgao, matricula HAVING count(*) > 1) d"
                  if condicao is None else f"remuneracao WHERE carga_id = @id AND ({condicao})")
            conta = "COALESCE(sum(n - 1), 0)" if condicao is None else "count(*)"
            yield f"INSERT INTO dados_abertos_qualidade SELECT @id, {lit(codigo)}, {lit(descricao)}, {conta} FROM {de} HAVING @ok;\n"
        yield (f"UPDATE carga SET linhas_origem = {origem['linhas']}, linhas_carregadas = @n, bruto_origem = {origem['bruto']:.2f}, "
               f"bruto_carregado = @b, liquido_origem = {origem['liquido']:.2f}, liquido_carregado = @l, conciliada = @ok, ativa = @ok, "
               f"observacao = IF(@ok, NULL, CONCAT('Divergência: origem {origem['linhas']} linhas / bruto {origem['bruto']:.2f}; banco ', "
               f"@n, ' / ', @b, '; linhas com MÊS/ANO diferente da competência: {divergentes}')) WHERE id = @id;\n"
               "COMMIT;\nSELECT @id, @ok, @n, @b, @l;\n")

    return gerar(), origem


def carregar(args, caminho: Path, competencia: str, versao: str = "") -> bool:
    gerador, _ = sql_carga(caminho, competencia, versao)
    (id_, ok, n, bruto, liquido), = mysql(args, entrada=gerador)
    if ok == "1":
        print(f"{competencia}: {n} linhas, bruto R$ {float(bruto):,.2f}, conciliada (carga {id_})")
    else:
        obs = mysql(args, f"SELECT observacao FROM carga WHERE id = {int(id_)}")
        print(f"{competencia}: NÃO conciliada (descartada, carga {id_}). {obs[0][0] if obs else ''}")
    return ok == "1"


def ativas(args) -> set[tuple[str, str]]:
    return {(r[0], r[1]) for r in mysql(args, f"SELECT referencia, COALESCE(versao_origem, '') FROM carga "
                                              f"WHERE fonte = {lit(leitor.FONTE)} AND ativa")}


def sincronizar(args) -> int:
    carregadas, falhas = ativas(args), []
    pasta = Path(args.pasta)
    recursos = [r for r in fonte.listar_recursos()
                if (not args.competencia or r.competencia == args.competencia)
                and (not args.desde or r.competencia >= args.desde) and (not args.ate or r.competencia <= args.ate)]
    pendentes = [r for r in recursos if args.forcar or (r.competencia, r.modificado) not in carregadas]
    if not pendentes:
        print("Tudo atualizado.")
    for r in pendentes:
        try:
            caminho, _ = fonte.baixar(r, pasta)
            if not carregar(args, caminho, r.competencia, r.modificado):
                falhas.append(r.competencia)
            elif args.apagar_csv:
                caminho.unlink()
                caminho.with_suffix(".json").unlink(missing_ok=True)
        except (fonte.ErroDownload, ErroMysql, ValueError, leitor.FormatoInvalido) as e:
            falhas.append(r.competencia)
            print(f"{r.competencia}: FALHOU - {e}")
    if falhas:
        print(f"\n{len(falhas)} competência(s) com problema: {', '.join(falhas)}")
    return 1 if falhas else 0


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Carga dos dados abertos de remuneração no MySQL/MariaDB.")
    p.add_argument("comando", nargs="?", default="run", choices=["run", "testar", "sincronizar", "carregar", "cargas"],
                   help="run (padrão) = sincronizar desde FOLHA_CARGA_DESDE, apagando cada CSV depois de carregado")
    p.add_argument("--host", default=os.environ.get("FOLHA_MYSQL_HOST", "localhost"))
    p.add_argument("--usuario", default=os.environ.get("FOLHA_MYSQL_USUARIO"))
    p.add_argument("--banco", default=os.environ.get("FOLHA_MYSQL_BANCO"))
    p.add_argument("--competencia", type=validar_competencia)
    p.add_argument("--desde", type=validar_competencia)
    p.add_argument("--ate", type=validar_competencia)
    p.add_argument("--arquivo", type=Path, help="carregar: CSV avulso (exige --competencia)")
    p.add_argument("--pasta", default=str(RAIZ / "dados" / "brutos"), help="onde baixar os CSVs")
    p.add_argument("--forcar", action="store_true", help="recarrega mesmo se a versão do portal já estiver carregada")
    p.add_argument("--apagar-csv", action="store_true", help="apaga o CSV depois de carregar com sucesso (economiza disco)")
    a = p.parse_args(argv)
    if not a.usuario or not a.banco:
        p.error(f"preencha FOLHA_MYSQL_USUARIO, FOLHA_MYSQL_BANCO e FOLHA_MYSQL_SENHA em {RAIZ / '.env'} (modelo: env-mysql-exemplo.txt)")
    if a.comando == "run":
        a.desde = a.desde or os.environ.get("FOLHA_CARGA_DESDE") or None
        a.apagar_csv = True
        print(f"Carga iniciada em {datetime.now():%d/%m/%Y %H:%M}, desde {a.desde or 'o início'}.")
    try:
        if a.comando == "testar":
            ((versao, tabelas),) = mysql(a, "SELECT VERSION(), (SELECT count(*) FROM information_schema.tables WHERE table_schema = DATABASE() "
                                            "AND table_name IN ('carga', 'remuneracao', 'dados_abertos_qualidade'))")
            print(f"Conectado: {versao}. Tabelas da carga encontradas: {tabelas} de 3.")
            return 0 if tabelas == "3" else 1
        if a.comando == "cargas":
            for r in mysql(a, "SELECT id, referencia, linhas_carregadas, bruto_carregado, conciliada, ativa, iniciada_em FROM carga ORDER BY referencia, id"):
                print("\t".join(r))
            return 0
        if a.comando == "carregar":
            if not a.arquivo or not a.competencia:
                p.error("carregar exige --arquivo e --competencia")
            return 0 if carregar(a, a.arquivo, a.competencia) else 1
        return sincronizar(a)
    except ErroMysql as e:
        print(f"Erro do MySQL: {e}")
        return 1
    except FileNotFoundError as e:
        if e.filename == "mysql":
            print("Cliente 'mysql' não encontrado no PATH.")
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
