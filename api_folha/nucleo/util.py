"""Funções utilitárias usadas por mais de um módulo."""
import hashlib
import re
import unicodedata


def sem_acento(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalizar_cabecalho(texto: str) -> str:
    """'CÓDIGO DO ÓRGÃO' -> 'CODIGO_DO_ORGAO'. Usado para mapear colunas de qualquer fonte."""
    t = sem_acento(texto).upper().strip()
    return re.sub(r"[^A-Z0-9]+", "_", t).strip("_")


def numero_br(texto: str | None) -> float:
    """'1.234,56' -> 1234.56 ; ',00' -> 0.0 ; '' -> 0.0"""
    if texto is None:
        return 0.0
    t = texto.strip()
    if not t:
        return 0.0
    return float(t.replace(".", "").replace(",", "."))


def competencia(ano: int | str, mes: int | str) -> str:
    """Competência no formato canônico AAAA-MM."""
    return f"{int(ano):04d}-{int(mes):02d}"


def validar_competencia(valor: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", valor or ""):
        raise ValueError(f"Competência inválida: {valor!r} (use AAAA-MM)")
    return valor


def chave_pessoa(cpf_mascarado: str, nome: str) -> str:
    """Identificador técnico de pessoa para cruzar vínculos.

    Os dados abertos trazem o CPF mascarado (***123456**), então o CPF sozinho
    não identifica a pessoa; a combinação com o nome reduz colisões. Para dados
    do SIGRH (CPF completo), o conector deve usar HMAC com chave secreta
    guardada no ambiente do GDF, nunca um hash simples.
    """
    base = f"{cpf_mascarado.strip()}|{sem_acento(nome).upper().strip()}"
    return hashlib.sha256(base.encode()).hexdigest()[:16]
