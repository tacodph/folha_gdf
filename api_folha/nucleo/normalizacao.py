"""Normalização de textos cadastrais dos dados abertos (situação funcional).

A origem escreve a mesma situação de formas diferentes (PENSAO, PENSÃO, PENSIONISTA). `normalizar_situacao`
devolve a categoria única; o texto original continua sendo o que vai para a evidência.
"""
import re
import unicodedata

# Sinônimos conhecidos, na forma já sem acento e em maiúsculas. Só entra aqui o que a Folha confirmou ser o mesmo.
SINONIMOS = {
    "PENSAO": "PENSIONISTA",
    "PENSIONISTA": "PENSIONISTA",
    "PENSIONISTAS": "PENSIONISTA",
}


def chave_texto(texto: str | None) -> str:
    """Sem acento, maiúsculas, espaços colapsados e sem espaço nas pontas."""
    s = unicodedata.normalize("NFKD", texto or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip().upper()


def normalizar_situacao(texto: str | None) -> str:
    """Categoria da situação ('' quando vazia). PENSAO, PENSÃO e PENSIONISTA dão a mesma categoria."""
    k = chave_texto(texto)
    return SINONIMOS.get(k, k)
