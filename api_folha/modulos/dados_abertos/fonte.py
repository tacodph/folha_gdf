"""Acesso ao Portal de Dados Abertos do GDF (dados.df.gov.br).

O portal não é CKAN. Ele tem uma API JSON própria (descoberta em 28/11/2026):
  GET /o/dados-abertos/v1.0/datasets/<slug>
    -> resourceDetails[]: id, name ("2026-09 - Remuneração dos Servidores"),
       format ("CSV"), lastModified, downloadUrl
"""
import json
import re
import shutil
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path

PORTAL = "https://dados.df.gov.br"
CONJUNTO = "portal-da-transparencia-remuneracao-dos-servidores"
AGENTE = "api-folha-gdf/0.1 (dados abertos)"
TEMPO_LIMITE = 120


class ErroDownload(RuntimeError):
    pass


@dataclass
class Recurso:
    competencia: str
    id: str
    nome: str
    modificado: str
    url: str


def _abrir(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept": "*/*"})
    try:
        return urllib.request.urlopen(req, timeout=TEMPO_LIMITE)
    except urllib.error.HTTPError as e:
        raise ErroDownload(f"HTTP {e.code} {e.reason or ''} em {url}".strip()) from e
    except urllib.error.URLError as e:
        raise ErroDownload(f"Falha de rede em {url}: {e.reason}") from e


def interpretar_metadados(meta: dict) -> list[Recurso]:
    recursos = []
    for r in meta.get("resourceDetails", []):
        m = re.match(r"\s*(\d{4})-(\d{2})\b", r.get("name", ""))
        if (r.get("format") or "").upper() != "CSV" or not m:
            continue  # dicionário de dados, fluxo etc.
        url = r["downloadUrl"]
        recursos.append(Recurso(competencia=f"{m[1]}-{m[2]}", id=r["id"], nome=r["name"],
                                modificado=r.get("lastModified", ""),
                                url=url if url.startswith("http") else PORTAL + url))
    return sorted(recursos, key=lambda r: r.competencia)


def listar_recursos() -> list[Recurso]:
    with _abrir(f"{PORTAL}/o/dados-abertos/v1.0/datasets/{CONJUNTO}") as resp:
        return interpretar_metadados(json.load(resp))


def caminho_local(pasta: Path, competencia: str) -> Path:
    return pasta / f"remuneracao_{competencia}.csv"


def versao_local(pasta: Path, competencia: str) -> str | None:
    meta = caminho_local(pasta, competencia).with_suffix(".json")
    if meta.exists():
        return json.loads(meta.read_text(encoding="utf-8")).get("modificado")
    return None


def baixar(recurso: Recurso, pasta: Path, forcar: bool = False) -> tuple[Path, bool]:
    """Baixa o CSV se ainda não existe ou se mudou na origem. Retorna (caminho, baixou?)."""
    pasta.mkdir(parents=True, exist_ok=True)
    destino = caminho_local(pasta, recurso.competencia)
    if not forcar and destino.exists() and versao_local(pasta, recurso.competencia) == recurso.modificado:
        return destino, False
    temp = destino.with_suffix(".parcial")
    with _abrir(recurso.url) as resp, open(temp, "wb") as f:
        shutil.copyfileobj(resp, f, length=1 << 20)
    temp.replace(destino)
    destino.with_suffix(".json").write_text(json.dumps(asdict(recurso), ensure_ascii=False, indent=2), encoding="utf-8")
    return destino, True
