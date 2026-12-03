"""Leitura e validação do CSV de remuneração (formato do Portal da Transparência).

Formato observado (set/2026): separador ';', codificação Latin-1, decimal com
vírgula (',00'), textos com espaços à direita, CPF mascarado (***123456**).
"""
from pathlib import Path

from nucleo.modelo import COMPONENTES
from nucleo.util import normalizar_cabecalho, numero_br

# Só biblioteca padrão neste arquivo: ele também é usado por carga_mysql.py, que roda em servidor sem as dependências da API.
FONTE = "dados_abertos"
TOLERANCIA = 0.05  # R$ por linha, para arredondamentos da origem
PROVENTOS = [c for c, n in COMPONENTES.items() if n == "provento"]
DESCONTOS = [c for c, n in COMPONENTES.items() if n == "desconto"]

# Verificações de qualidade gravadas em dados_abertos_qualidade (SQL válido em DuckDB, PostgreSQL e MySQL).
VERIFICACOES = {
    "bruto_diferente_soma_proventos": (
        "Bruto diferente da soma dos componentes de provento",
        f"ABS(bruto - ({' + '.join(PROVENTOS)})) > {TOLERANCIA}"),
    "liquido_diferente_bruto_menos_descontos": (
        "Líquido diferente de bruto menos descontos",
        f"ABS(liquido - (bruto - ({' + '.join(DESCONTOS)}))) > {TOLERANCIA}"),
    "liquido_negativo": ("Líquido negativo", "liquido < 0"),
    "matricula_duplicada": ("Mesma matrícula e órgão mais de uma vez na competência", None),
    "sem_cpf": ("Linha sem CPF mascarado", "cpf_mascarado IS NULL"),
}

# Cabeçalho normalizado da fonte -> coluna canônica
MAPA = {
    "NOME": "nome", "CPF": "cpf_mascarado", "ORGAO": "orgao", "CARGO": "cargo", "FUNCAO": "funcao",
    "SITUACAO": "situacao", "MES": "mes", "ANO": "ano", "CODIGO_DO_ORGAO": "cod_orgao", "MATRICULA": "matricula",
    "REMUNERACAO_BASICA": "remuneracao_basica", "BENEFICIOS": "beneficios", "VALOR_DA_FUNCAO": "valor_funcao",
    "COMISSAO_CONSELHEIRO": "comissao_conselheiro", "HORA_EXTRA": "hora_extra", "VERBAS_EVENTUAIS": "verbas_eventuais",
    "VERBAS_JUDICIAIS": "verbas_judiciais", "DESCONTOS_A_MAIOR": "descontos_a_maior", "LICENCA_PREMIO": "licenca_premio",
    "IRRF": "irrf", "SEG_SOCIAL": "seg_social", "TETO_REDUTOR": "teto_redutor",
    "OUTROS_RECEBIMENTOS": "outros_recebimentos", "OUTROS_DESCONTOS_OBRIGATORIOS": "outros_descontos_obrigatorios",
    "PAGAMENTOS_A_MAIOR": "pagamentos_a_maior", "BRUTO": "bruto", "LIQUIDO": "liquido",
}
OBRIGATORIAS = {"matricula", "cod_orgao", "mes", "ano", "bruto", "liquido"}


class FormatoInvalido(ValueError):
    pass


def detectar_codificacao(caminho: Path) -> str:
    amostra = caminho.read_bytes()[: 1 << 16]
    if amostra.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        amostra.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "latin-1"


def ler_cabecalho(caminho: Path, codificacao: str) -> list[str]:
    with open(caminho, encoding=codificacao, newline="") as f:
        primeira = f.readline().rstrip("\r\n")
    colunas = []
    for bruto in primeira.split(";"):
        norm = normalizar_cabecalho(bruto)
        if norm not in MAPA:
            raise FormatoInvalido(f"Coluna desconhecida no CSV: {bruto!r} (normalizada {norm!r}). Atualize leitor.MAPA.")
        colunas.append(MAPA[norm])
    faltando = OBRIGATORIAS - set(colunas)
    if faltando:
        raise FormatoInvalido(f"Colunas obrigatórias ausentes: {sorted(faltando)}")
    return colunas


def totais_origem(caminho: Path, codificacao: str, colunas: list[str]) -> dict:
    """Contagem e somas lidas direto do arquivo, linha a linha, sem passar pelo banco.

    Servem de controle independente: a carga só é considerada conciliada se o
    banco tiver exatamente as mesmas linhas e somas.
    """
    i_bruto, i_liq = colunas.index("bruto"), colunas.index("liquido")
    linhas, bruto, liquido = 0, 0.0, 0.0
    with open(caminho, encoding=codificacao, newline="") as f:
        next(f)
        for linha in f:
            if not linha.strip():
                continue
            partes = linha.rstrip("\r\n").split(";")
            linhas += 1
            bruto += numero_br(partes[i_bruto])
            liquido += numero_br(partes[i_liq])
    return {"linhas": linhas, "bruto": round(bruto, 2), "liquido": round(liquido, 2)}
