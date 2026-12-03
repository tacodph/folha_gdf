"""Catálogo de regras (catalogo.toml): carga e validação.

Qualquer problema (campo faltando, tipo errado, código repetido) para a carga com uma
mensagem que lista todos os erros de uma vez, com o código da regra.
"""
import re
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

PADRAO = Path(__file__).with_name("catalogo.toml")
CRITICIDADES = ("critica", "alta", "media", "baixa")
TIPOS_VALOR = ("potencial", "envolvido", "nenhum")
OBRIGATORIOS = {"nome": str, "versao": str, "grupo": str, "trilhas": list, "descricao": str, "evidencia_minima": str,
                "solucao_padrao": str, "responsavel": str, "prioridade": int, "criticidade_padrao": str, "tipo_de_valor": str}
OPCIONAIS = {"valor_calculo": str, "esperado": str, "parametros": dict, "criticidade_maxima": str}
_CODIGO = re.compile(r"^[A-Z]-\d{2}$")
_VERSAO = re.compile(r"^\d+\.\d+\.\d+$")


class CatalogoInvalido(ValueError):
    pass


@dataclass(frozen=True)
class Regra:
    codigo: str
    nome: str
    versao: str
    grupo: str
    trilhas: list[str]
    descricao: str
    evidencia_minima: str
    solucao_padrao: str
    responsavel: str
    prioridade: int
    criticidade_padrao: str
    tipo_de_valor: str
    valor_calculo: str = ""
    esperado: str = ""                                        # o que seria normal (ficha: encontrado × esperado)
    criticidade_maxima: str | None = None                     # a regra nunca passa desta classe (ex.: D-01 baixa)
    parametros: dict[str, dict] = field(default_factory=dict)  # nome -> {valor, a_validar, descricao}

    def parametro(self, nome: str):
        return self.parametros[nome]["valor"]

    def como_dict(self) -> dict:
        return asdict(self)


def _erros_regra(codigo: str, d) -> list[str]:
    if not isinstance(d, dict):
        return [f"{codigo}: deve ser uma tabela [regra.{codigo}]"]
    erros = [] if _CODIGO.fullmatch(codigo) else [f"{codigo}: código fora do padrão X-00"]
    for campo, tipo in OBRIGATORIOS.items():
        if campo not in d:
            erros.append(f"{codigo}: falta o campo '{campo}'")
        elif not isinstance(d[campo], tipo) or isinstance(d[campo], bool) or d[campo] in ("", []):
            erros.append(f"{codigo}: '{campo}' deve ser {tipo.__name__} não vazio")
    for campo in d.keys() - OBRIGATORIOS.keys() - OPCIONAIS.keys():
        erros.append(f"{codigo}: campo desconhecido '{campo}'")
    for campo, tipo in OPCIONAIS.items():
        if campo in d and not isinstance(d[campo], tipo):
            erros.append(f"{codigo}: '{campo}' deve ser {tipo.__name__}")
    if isinstance(d.get("versao"), str) and not _VERSAO.fullmatch(d["versao"]):
        erros.append(f"{codigo}: versao '{d['versao']}' fora do padrão 1.0.0")
    if isinstance(d.get("trilhas"), list) and not all(isinstance(t, str) and t for t in d["trilhas"]):
        erros.append(f"{codigo}: 'trilhas' deve ser lista de textos")
    if isinstance(d.get("prioridade"), int) and not 1 <= d["prioridade"] <= 10:
        erros.append(f"{codigo}: 'prioridade' deve estar entre 1 e 10")
    if d.get("criticidade_padrao") not in CRITICIDADES:
        erros.append(f"{codigo}: 'criticidade_padrao' deve ser um de {CRITICIDADES}")
    if "criticidade_maxima" in d and d["criticidade_maxima"] not in CRITICIDADES:
        erros.append(f"{codigo}: 'criticidade_maxima' deve ser um de {CRITICIDADES}")
    if d.get("tipo_de_valor") not in TIPOS_VALOR:
        erros.append(f"{codigo}: 'tipo_de_valor' deve ser um de {TIPOS_VALOR}")
    parametros = d.get("parametros", {})
    for nome, p in parametros.items() if isinstance(parametros, dict) else []:
        if not isinstance(p, dict) or "valor" not in p or not isinstance(p.get("a_validar"), bool):
            erros.append(f"{codigo}: parâmetro '{nome}' precisa de 'valor' e 'a_validar' (true/false)")
    return erros


def _ler(caminho: Path) -> dict:
    try:
        return tomllib.loads(Path(caminho).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:  # inclui código repetido: o TOML não aceita a mesma tabela duas vezes
        raise CatalogoInvalido(f"{caminho}: TOML inválido ({e}). Código de regra repetido também cai aqui.") from e


def prazos(caminho: Path = PADRAO) -> dict[str, tuple[int, int]]:
    """{criticidade: (dias úteis para triagem, dias úteis para decisão)}."""
    p = _ler(caminho).get("prazos", {})
    try:
        return {c: (int(p[c]["triagem_dias_uteis"]), int(p[c]["decisao_dias_uteis"])) for c in CRITICIDADES}
    except (KeyError, TypeError, ValueError) as e:
        raise CatalogoInvalido(f"{caminho}: [prazos] precisa de triagem_dias_uteis e decisao_dias_uteis para {CRITICIDADES}") from e


def pontuacao(caminho: Path = PADRAO) -> dict:
    """Pesos de [pontuacao], validados: faixas crescentes e classes em ordem."""
    p = _ler(caminho).get("pontuacao")
    chaves = ("pontos_por_prioridade", "faixas_valor", "fator_envolvido", "pontos_por_mes", "meses_maximo", "reincidencia",
              "pontos_por_regra_sobreposta", "regras_sobrepostas_maximo", "confiabilidade", "confiabilidade_decisoes_minimas",
              "confiabilidade_sem_historico", "classes")
    faltam = [k for k in chaves if not isinstance(p, dict) or k not in p]
    if faltam:
        raise CatalogoInvalido(f"{caminho}: [pontuacao] sem {', '.join(faltam)}")
    limites = [f[0] for f in p["faixas_valor"]]
    c = p["classes"]
    if limites != sorted(limites) or not all(len(f) == 2 for f in p["faixas_valor"]):
        raise CatalogoInvalido(f"{caminho}: [pontuacao].faixas_valor deve ser [[a partir de, pontos], ...] em ordem crescente")
    if not (isinstance(c, dict) and c.keys() == {"critica", "alta", "media"} and c["critica"] > c["alta"] > c["media"]):
        raise CatalogoInvalido(f"{caminho}: [pontuacao].classes precisa de critica > alta > media")
    return p


def fluxo(caminho: Path = PADRAO) -> dict:
    p = _ler(caminho).get("fluxo", {})
    try:
        return {"regras_com_contraditorio": set(p["regras_com_contraditorio"]),
                "prazo_manifestacao_minimo_dias": int(p["prazo_manifestacao_minimo_dias"])}
    except (KeyError, TypeError, ValueError) as e:
        raise CatalogoInvalido(f"{caminho}: [fluxo] precisa de regras_com_contraditorio e prazo_manifestacao_minimo_dias") from e


def feriados(caminho: Path = PADRAO.parent / "parametros" / "feriados.toml") -> set:
    """Datas (date) que não contam como dia útil."""
    from datetime import date
    if not Path(caminho).exists():
        return set()
    try:
        return {date.fromisoformat(d) for d in _ler(caminho).get("datas", [])}
    except (TypeError, ValueError) as e:
        raise CatalogoInvalido(f"{caminho}: datas devem ser 'AAAA-MM-DD'") from e


def promocao(caminho: Path = PADRAO) -> dict:
    p = _ler(caminho).get("promocao", {})
    try:
        return {"decisoes_minimas": int(p["decisoes_minimas"]), "precisao_minima": float(p["precisao_minima"])}
    except (KeyError, TypeError, ValueError) as e:
        raise CatalogoInvalido(f"{caminho}: [promocao] precisa de decisoes_minimas e precisao_minima") from e


def carregar(caminho: Path = PADRAO) -> dict[str, Regra]:
    """Lê e valida o catálogo. Devolve {código: Regra} na ordem do arquivo."""
    dados = _ler(caminho)
    regras = dados.get("regra")
    if not isinstance(regras, dict) or not regras:
        raise CatalogoInvalido(f"{caminho}: nenhuma regra encontrada (esperado [regra.<CÓDIGO>])")
    erros = [e for codigo, d in regras.items() for e in _erros_regra(codigo, d)]
    if erros:
        raise CatalogoInvalido(f"{caminho}: catálogo inválido:\n  " + "\n  ".join(erros))
    return {codigo: Regra(codigo=codigo, **d) for codigo, d in regras.items()}
