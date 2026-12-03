"""Partes do LEIAME geradas a partir do catálogo (catalogo.toml), para a documentação não divergir do código.

`python main.py varredura documentar` reescreve o que está entre os marcadores; `--verificar` só confere
(o teste tests/test_documentacao.py falha se o LEIAME estiver desatualizado).
"""
import re
from pathlib import Path

from . import catalogo
from .regras.teto import carregar_tetos

LEIAME = Path(__file__).with_name("LEIAME.md")
NOME_CRIT = {"critica": "Crítica", "alta": "Alta", "media": "Média", "baixa": "Baixa"}


def _cel(v) -> str:
    if isinstance(v, bool):
        return "sim" if v else "não"
    if isinstance(v, list):
        v = ", ".join(str(x) for x in v) or "(vazia)"
    return str(v).replace("|", "\\|").replace("\n", " ")


def catalogo_md() -> str:
    linhas = ["| Regra | Nome | Versão | O que detecta | Valor | Solução recomendada | Responsável | Prioridade | Criticidade |",
              "|---|---|---|---|---|---|---|---:|---|"]
    for r in catalogo.carregar().values():
        valor = {"potencial": "**potencial**", "envolvido": "envolvido", "nenhum": "sem valor"}[r.tipo_de_valor]
        crit = NOME_CRIT[r.criticidade_padrao] + (f" (máx. {NOME_CRIT[r.criticidade_maxima]})" if r.criticidade_maxima else "")
        linhas.append("| " + " | ".join(_cel(x) for x in (
            r.codigo, r.nome, r.versao, r.descricao, f"{valor}: {r.valor_calculo}" if r.valor_calculo else valor,
            r.solucao_padrao, r.responsavel, r.prioridade, crit)) + " |")
    return "\n".join(linhas)


def parametros_md() -> str:
    linhas = ["| Regra | Parâmetro | Valor atual | O que é |", "|---|---|---|---|"]
    for r in catalogo.carregar().values():
        for nome, p in r.parametros.items():
            if p["a_validar"]:
                linhas.append(f"| {r.codigo} | `{nome}` | {_cel(p['valor'])} | {_cel(p.get('descricao', ''))} |")
    tetos, orgaos = carregar_tetos()
    for t in tetos:
        linhas.append(f"| teto | `{t.categoria}` desde {t.inicio}" + (f" até {t.fim}" if t.fim else "")
                      + f" | R$ {t.valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
                      + f" | {_cel(t.fonte)} (`parametros/teto.toml`; categorias por órgão: {len(orgaos)} definidas) |")
    fl = catalogo.fluxo()
    linhas.append(f"| fluxo | `regras_com_contraditorio` | {_cel(sorted(fl['regras_com_contraditorio']))} | confirmação de ocorrência histórica exige notificação e manifestação |")
    linhas.append(f"| fluxo | `prazo_manifestacao_minimo_dias` | {fl['prazo_manifestacao_minimo_dias']} | dias corridos de prazo para o servidor se manifestar |")
    linhas.append(f"| prazos | `feriados` | {_cel(sorted(str(d) for d in catalogo.feriados()))} | `parametros/feriados.toml`: calendário oficial do GDF |")
    linhas.append("| pontuação | `[pontuacao]` | ver catalogo.toml | pesos, faixas de valor e limites das classes |")
    a_validar = sum(p["a_validar"] for r in catalogo.carregar().values() for p in r.parametros.values())
    return "\n".join(linhas) + f"\n\n{a_validar} parâmetros de regra marcados `a_validar = true`, além do teto, do fluxo, dos feriados e da pontuação."


BLOCOS = {"catalogo": catalogo_md, "parametros": parametros_md}


def atualizar(texto: str) -> str:
    for nome, fn in BLOCOS.items():
        ini, fim = f"<!-- {nome}:inicio (gerado por: python main.py varredura documentar) -->", f"<!-- {nome}:fim -->"
        padrao = re.compile(re.escape(ini) + r".*?" + re.escape(fim), re.S)
        if not padrao.search(texto):
            raise ValueError(f"LEIAME sem os marcadores do bloco '{nome}'")
        texto = padrao.sub(lambda _: f"{ini}\n{fn()}\n{fim}", texto)
    return texto


def documentar(caminho: Path = LEIAME, verificar: bool = False) -> bool:
    """Devolve True se o LEIAME já estava em dia. Sem `verificar`, regrava quando não estava."""
    atual = caminho.read_text(encoding="utf-8")
    novo = atualizar(atual)
    if novo != atual and not verificar:
        caminho.write_text(novo, encoding="utf-8")
    return novo == atual
