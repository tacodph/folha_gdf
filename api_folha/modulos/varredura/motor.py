"""Motor da varredura: roda as regras numa janela de competências e grava ocorrências consolidadas.

Fluxo de `varrer`:
1. Registra a execução (`varredura_execucao`, estado em_andamento).
2. Cada regra roda numa conexão READ ONLY; exceção numa regra é registrada e as outras seguem.
3. Mesmo fato financeiro apontado por duas regras (órgão, matrícula, competência, componente): fica a de maior
   prioridade; a outra entra como evidência, sem somar valor (`sobrepor`).
4. Achados com a mesma chave (regra + fato) viram uma ocorrência com várias competências (`consolidar`).
5. Grava por regra numa transação: ocorrência nova é criada; `aberta` é atualizada; ocorrência já tocada por
   humano (em_analise, notificado, confirmada, descartada, regularizada) só ganha competências novas na evidência,
   com evento na trilha. Reprocessar a mesma janela não muda nada nem gera evento.
   Ocorrência aberta perde as competências da janela que a regra não encontrou mais; sem nenhuma, vira `superada`.
6. Pontuação e criticidade (`risco`): nota de 0 a 100 com os fatores guardados em `fatores_pontuacao`; regra em
   sombra não passa de Média. A confiabilidade usa as decisões contadas em `varredura_regra_estado`.
"""
import json
import time
from collections import defaultdict
from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from nucleo import postgres
from nucleo.config import Config
from nucleo.util import validar_competencia
from . import calibracao, catalogo, risco, tabelas
from .regra import Achado
from .regras import REGRAS

ATOR = "motor"
TRAVA = 20260001  # pg_advisory_lock(TRAVA, hashtext(esquema)): uma varredura por vez em cada esquema; solta ao fechar a conexão
INSERIR = ("chave", "regra", "regra_versao", "execucao_id", "competencia_inicial", "competencia_final", "meses",
           "cod_orgao", "orgao", "matricula", "chave_pessoa", "descricao", "evidencia", "memoria_calculo", "trilhas",
           "valor_mensal", "valor_potencial", "valor_envolvido", "pontuacao", "fatores_pontuacao", "criticidade", "modo",
           "solucao", "responsavel", "prazo_triagem", "prazo_decisao", "detalhe_competencias", "criada_em")
# Ocorrência aberta: tudo é recalculado, menos solução e responsável (copiados na criação). Prazos contam da criação.
ATUALIZAR_ABERTA = tuple(c for c in INSERIR if c not in ("chave", "regra", "solucao", "responsavel", "criada_em"))
# Ocorrência com decisão humana: só a evidência cresce; valores, criticidade e status ficam como estão.
# Ocorrência aberta sem fato novo, mas com nota, classe ou modo diferente (decisões novas, promoção, pesos): só a pontuação.
# Os prazos seguem a classe: mudou a classe, recalcula a partir da criação da ocorrência.
REPONTUAR = ("pontuacao", "fatores_pontuacao", "criticidade", "modo", "prazo_triagem", "prazo_decisao")
ATUALIZAR_DECIDIDA = ("competencia_inicial", "competencia_final", "meses", "evidencia", "memoria_calculo", "detalhe_competencias")


def somar_dias_uteis(inicio: datetime, dias: int, feriados: set | None = None) -> datetime:
    """`dias` dias úteis depois de `inicio`: pula sábado, domingo e as datas de parametros/feriados.toml."""
    fer = catalogo.feriados() if feriados is None else feriados
    d = inicio
    while dias > 0:
        d += timedelta(days=1)
        dias -= d.weekday() < 5 and d.date() not in fer
    return d


def ordenar(achados: list[Achado]) -> list[Achado]:
    """Ordena os achados por conteúdo. O SQL pode devolver linhas empatadas em qualquer ordem (ex.: matrícula repetida,
    Q-03), e a ordem define a evidência consolidada e a descrição: sem isto, reprocessar mudaria a ocorrência."""
    return sorted(achados, key=lambda a: (a.competencia, a.chave_fato, a.componente or "", a.descricao,
                                          json.dumps(a.evidencia, sort_keys=True, default=str)))


def sobrepor(achados: dict[str, list[Achado]], prioridade: dict[str, int]) -> int:
    """Mesmo fato financeiro em regras diferentes: a de maior prioridade fica, as outras viram evidência dela.

    Altera `achados` no lugar e devolve quantos achados foram absorvidos.
    ponytail: compara só achados da mesma execução; rodar regras sobrepostas em execuções separadas não consolida.
    """
    por_fato = defaultdict(list)
    for codigo, lista in achados.items():
        for a in lista:
            if a.componente:
                por_fato[(a.cod_orgao, a.matricula, a.competencia, a.componente)].append((codigo, a))
    absorvidos = set()
    for grupo in por_fato.values():
        if len({codigo for codigo, _ in grupo}) < 2:
            continue
        grupo.sort(key=lambda x: (-prioridade[x[0]], x[0]))
        principal_codigo, principal = grupo[0]
        for codigo, a in grupo[1:]:
            if codigo == principal_codigo:
                continue  # mesma regra: a consolidação cuida
            principal.evidencia.append({"tipo": "regra_sobreposta", "regra": codigo, "competencia": a.competencia,
                                        "descricao": a.descricao, "valor_potencial": a.valor_potencial,
                                        "valor_envolvido": a.valor_envolvido, "memoria_calculo": a.memoria_calculo})
            principal.trilhas = list(dict.fromkeys(principal.trilhas + a.trilhas))
            absorvidos.add(id(a))
    for codigo in achados:
        achados[codigo] = [a for a in achados[codigo] if id(a) not in absorvidos]
    return len(absorvidos)


def consolidar(codigo: str, achados: list[Achado]) -> dict[str, dict]:
    """{chave: ocorrência} com `comps` = o que cada competência contribuiu. A mesma competência não soma duas vezes."""
    ocs: dict[str, dict] = {}
    for a in sorted(achados, key=lambda a: a.competencia):  # a última competência define descrição e identificação
        chave = f"{codigo}|{a.chave_fato}"
        oc = ocs.setdefault(chave, {"chave": chave, "trilhas": [], "comps": {}})
        oc.update(cod_orgao=a.cod_orgao, orgao=a.orgao, matricula=a.matricula, chave_pessoa=a.chave_pessoa, descricao=a.descricao,
                  criticidade_maxima=a.criticidade_maxima)
        oc["trilhas"] = list(dict.fromkeys(oc["trilhas"] + a.trilhas))
        d = oc["comps"].get(a.competencia)
        if d is None:
            oc["comps"][a.competencia] = {"valor_potencial": round(a.valor_potencial, 2), "valor_envolvido": round(a.valor_envolvido, 2),
                                          "evidencia": list(a.evidencia), "memoria": a.memoria_calculo}
        else:
            d["valor_potencial"] = max(d["valor_potencial"], round(a.valor_potencial, 2))
            d["valor_envolvido"] = max(d["valor_envolvido"], round(a.valor_envolvido, 2))
            d["evidencia"] += a.evidencia
            d["memoria"] += "\n" + a.memoria_calculo
    return ocs


def totais(comps: dict[str, dict]) -> dict:
    """Campos derivados da ocorrência, sempre recalculados a partir das competências."""
    ks = sorted(comps)
    ultima = comps[ks[-1]]
    return {"competencia_inicial": ks[0], "competencia_final": ks[-1], "meses": len(ks),
            "valor_potencial": round(sum(c["valor_potencial"] for c in comps.values()), 2),
            "valor_envolvido": round(sum(c["valor_envolvido"] for c in comps.values()), 2),
            "valor_mensal": ultima["valor_potencial"] or ultima["valor_envolvido"],
            "evidencia": Jsonb([e for k in ks for e in comps[k]["evidencia"]]),
            "memoria_calculo": "\n".join(f"[{k}] {comps[k]['memoria']}" for k in ks),
            "detalhe_competencias": Jsonb(comps)}


def pontuar(regra: catalogo.Regra, modo: str, pesos: dict, estado: dict, t: dict, maxima: str | None,
            reincidente: bool) -> dict:
    """Campos de pontuação da ocorrência a partir dos totais (`totais`)."""
    outras = [e["regra"] for e in t["evidencia"].obj if e.get("tipo") == "regra_sobreposta"]
    nota, fatores = risco.pontuar(risco.Entrada(
        prioridade=regra.prioridade, valor_potencial=t["valor_potencial"], valor_envolvido=t["valor_envolvido"],
        meses=t["meses"], reincidente=reincidente, regras_sobrepostas=outras,
        confirmadas=estado.get("confirmadas", 0), descartadas=estado.get("descartadas", 0)), pesos)
    crit, reg = risco.criticidade(nota, pesos, modo, regra.criticidade_maxima, maxima)
    return {"pontuacao": nota, "criticidade": crit, "fatores_pontuacao": Jsonb({"nota": nota, **reg, "modo": modo, "fatores": fatores})}


def _set(colunas) -> str:
    return ", ".join(f"{c} = %({c})s" for c in colunas) + ", atualizada_em = now()"


def _anteriores(cur, e: str, regra: str) -> dict[tuple, list[tuple]]:
    """{(órgão, matrícula): [(criada_em, chave), ...]} das ocorrências já gravadas desta regra, para a reincidência."""
    cur.execute(f'SELECT cod_orgao, matricula, criada_em, chave FROM "{e}".varredura_ocorrencia WHERE regra = %s AND matricula IS NOT NULL', [regra])
    d = defaultdict(list)
    for o, m, i, ch in cur.fetchall():
        d[(o, m)].append((i, ch))
    return d


def _superar(cur, e: str, regra: catalogo.Regra, ocs: dict[str, dict], janela: list[str], execucao_id: int) -> int:
    """Ocorrências abertas desta regra com competência na janela que a regra não reencontrou: tira essas competências;
    se não sobrar nenhuma, a ocorrência vira `superada`. As que ainda têm competência fora da janela são recalculadas."""
    cur.execute(f"""SELECT chave, detalhe_competencias FROM "{e}".varredura_ocorrencia WHERE regra = %s AND status = 'aberta'
                    AND detalhe_competencias ?| %s AND NOT (chave = ANY(%s)) FOR UPDATE""", [regra.codigo, janela, list(ocs)])
    restos, superadas, eventos = [], [], []
    for chave, det in cur.fetchall():
        fica = {k: v for k, v in det.items() if k not in janela}
        saiu = sorted(k for k in det if k in janela)
        if fica:
            restos.append({"chave": chave, **totais(fica)})
        else:
            superadas.append(chave)
        eventos.append((chave, "superada" if not fica else "atualizada",
                        {"execucao_id": execucao_id, "competencias_removidas": saiu, "regra_versao": regra.versao,
                         "motivo": "a regra não encontrou mais o fato nessas competências"}))
    if restos:
        cur.executemany(f'UPDATE "{e}".varredura_ocorrencia SET {_set(ATUALIZAR_DECIDIDA)} WHERE chave = %(chave)s', restos)
    if superadas:
        cur.execute(f"UPDATE \"{e}\".varredura_ocorrencia SET status = 'superada', atualizada_em = now() WHERE chave = ANY(%s)", [superadas])
    _eventos(cur, e, eventos)
    return len(eventos)


def _eventos(cur, e: str, eventos: list) -> None:
    if eventos:
        cur.executemany(f'INSERT INTO "{e}".varredura_evento(ocorrencia_id, ator, acao, detalhe) '
                        f'SELECT id, %s, %s, %s FROM "{e}".varredura_ocorrencia WHERE chave = %s',
                        [(ATOR, acao, Jsonb(det), chave) for chave, acao, det in eventos])


def _gravar(w, e: str, regra: catalogo.Regra, modo: str, prazos: dict, ocs: dict[str, dict], execucao_id: int,
            pesos: dict, estado: dict, janela: list[str]) -> tuple[int, int]:
    agora, fer = datetime.now().astimezone(), catalogo.feriados()
    with w.cursor() as cur:
        superadas = _superar(cur, e, regra, ocs, janela, execucao_id) if janela else 0
        if not ocs:
            return 0, superadas
        cur.execute(f'SELECT chave, status, detalhe_competencias, regra_versao, id, pontuacao, criticidade, modo, criada_em, prazo_triagem FROM "{e}".varredura_ocorrencia '
                    f'WHERE chave = ANY(%s) FOR UPDATE', [list(ocs)])
        existentes = {r[0]: r[1:] for r in cur.fetchall()}
        anteriores = _anteriores(cur, e, regra.codigo)

        def reincide(chave: str, oc: dict) -> bool:
            """Outra ocorrência desta regra no mesmo vínculo, criada numa execução anterior à desta (as da mesma
            execução têm o mesmo `criada_em` e não contam uma para a outra, nem agora nem ao reprocessar)."""
            proprio = existentes[chave][7] if chave in existentes else agora
            return any(cr < proprio and ch != chave for cr, ch in anteriores.get((oc["cod_orgao"], oc["matricula"]), []))

        novas, abertas, decididas, repontuadas, eventos = [], [], [], [], []
        for chave, oc in ocs.items():
            base = {"chave": chave, "regra": regra.codigo, "regra_versao": regra.versao, "execucao_id": execucao_id,
                    "cod_orgao": oc["cod_orgao"], "orgao": oc["orgao"], "matricula": oc["matricula"],
                    "chave_pessoa": oc["chave_pessoa"], "descricao": oc["descricao"], "trilhas": oc["trilhas"], "modo": modo}
            nota = lambda t: pontuar(regra, modo, pesos, estado, t, oc.get("criticidade_maxima"), reincide(chave, oc))
            if chave not in existentes:
                t = totais(oc["comps"])
                n = nota(t)
                triagem, decisao = prazos[n["criticidade"]]
                novas.append({**base, **t, **n, "solucao": regra.solucao_padrao, "responsavel": regra.responsavel,
                              "prazo_triagem": somar_dias_uteis(agora, triagem, fer), "prazo_decisao": somar_dias_uteis(agora, decisao, fer),
                              "criada_em": agora})
                eventos.append((chave, "gerada", {"execucao_id": execucao_id, "regra_versao": regra.versao,
                                                  "competencias": sorted(oc["comps"])}))
                continue
            status, antigas, versao_antiga, _, nota_antiga, crit_antiga, modo_antigo, criada, prazo_antigo = existentes[chave]
            if status == "aberta":
                # competência da janela que a regra não reencontrou sai; as de fora da janela ficam
                comps = {**{k: v for k, v in antigas.items() if k not in janela}, **oc["comps"]}
                t = totais(comps)
                n = nota(t)
                tri, dec = prazos[n["criticidade"]]
                n.update(prazo_triagem=somar_dias_uteis(criada, tri, fer), prazo_decisao=somar_dias_uteis(criada, dec, fer))
                if comps == antigas and versao_antiga == regra.versao:
                    atual = (None if nota_antiga is None else float(nota_antiga), crit_antiga, modo_antigo)
                    if atual != (n["pontuacao"], n["criticidade"], modo) or prazo_antigo != n["prazo_triagem"]:
                        repontuadas.append({"chave": chave, "modo": modo, **n})
                        eventos.append((chave, "repontuada", {"execucao_id": execucao_id, "de": dict(zip(("pontuacao", "criticidade", "modo"), atual)),
                                                              "para": {"pontuacao": n["pontuacao"], "criticidade": n["criticidade"], "modo": modo},
                                                              "prazo_triagem": [str(prazo_antigo), str(n["prazo_triagem"])]}))
                    continue
                abertas.append({**base, **t, **n})
                mudou = sorted(k for k in comps if antigas.get(k) != comps[k])
                eventos.append((chave, "atualizada", {"execucao_id": execucao_id, "competencias": mudou,
                                                      "regra_versao": [versao_antiga, regra.versao]}))
            else:
                novos = {k: v for k, v in oc["comps"].items() if k not in antigas}
                if novos:
                    decididas.append({"chave": chave, **totais({**antigas, **novos})})
                    eventos.append((chave, "novas_competencias", {
                        "execucao_id": execucao_id, "status": status,
                        "competencias": {k: {"valor_potencial": v["valor_potencial"], "valor_envolvido": v["valor_envolvido"]}
                                         for k, v in sorted(novos.items())},
                        "observacao": "ocorrência com decisão humana: valores e status mantidos"}))
        if novas:
            cur.executemany(f'INSERT INTO "{e}".varredura_ocorrencia({", ".join(INSERIR)}) '
                            f'VALUES ({", ".join(f"%({c})s" for c in INSERIR)})', novas)
        if abertas:
            cur.executemany(f'UPDATE "{e}".varredura_ocorrencia SET {_set(ATUALIZAR_ABERTA)} WHERE chave = %(chave)s', abertas)
        if repontuadas:
            cur.executemany(f'UPDATE "{e}".varredura_ocorrencia SET {_set(REPONTUAR)} WHERE chave = %(chave)s', repontuadas)
        if decididas:
            cur.executemany(f'UPDATE "{e}".varredura_ocorrencia SET {_set(ATUALIZAR_DECIDIDA)} WHERE chave = %(chave)s', decididas)
        _eventos(cur, e, eventos)
    return len(novas), len(abertas) + len(decididas) + len(repontuadas) + superadas


def varrer(cfg: Config, competencia_inicio: str, competencia_fim: str | None = None, regras: list[str] | None = None) -> dict:
    inicio, fim = validar_competencia(competencia_inicio), validar_competencia(competencia_fim or competencia_inicio)
    if inicio > fim:
        raise ValueError(f"Janela invertida: {inicio} > {fim}")
    cat, prazos, pesos = catalogo.carregar(), catalogo.prazos(), catalogo.pontuacao()
    codigos = list(dict.fromkeys(regras)) if regras else [c for c in cat if c in REGRAS]
    faltando = [c for c in codigos if c not in REGRAS or c not in cat]
    if faltando:
        raise ValueError(f"Regra(s) sem implementação ou fora do catálogo: {', '.join(faltando)}. "
                         f"Implementadas: {', '.join(sorted(REGRAS))}")
    e = postgres.identificador(cfg.pg_esquema)
    with postgres.conectar(cfg) as w:
        tabelas.criar(w, e, cat)
        decisoes = calibracao.atualizar_contagens(w, e)
        if not w.execute("SELECT pg_try_advisory_lock(%s, hashtext(%s))", [TRAVA, e]).fetchone()[0]:
            raise RuntimeError(f"Outra varredura está em andamento no esquema {e}. Aguarde ela terminar.")
        execucao_id = w.execute(f'INSERT INTO "{e}".varredura_execucao(competencia_inicio, competencia_fim, regras) '
                                f'VALUES (%s, %s, %s) RETURNING id',
                                [inicio, fim, Jsonb([{"codigo": c, "versao": cat[c].versao} for c in codigos])]).fetchone()[0]
        w.commit()
        info = {c: {"codigo": c, "versao": cat[c].versao, "modo": "sombra", "erro": None, "ocorrencias": 0, "novas": 0,
                    "atualizadas": 0, "valor_potencial": 0.0, "valor_envolvido": 0.0, "segundos": 0.0} for c in codigos}
        try:
            l = postgres.abrir_leitura(cfg)
            # Agregações sobre ~1,6 milhão de linhas: com o work_mem padrão (4 MB) o agrupamento vai para disco.
            l.conn.execute("SET work_mem = '256MB'")
            l.conn.commit()
            with l.conn:
                competencias = [r["competencia"] for r in l.linhas(
                    f'SELECT DISTINCT competencia FROM "{e}".remuneracao WHERE competencia BETWEEN %s AND %s ORDER BY 1', [inicio, fim])]
                linhas = l.valor(f'SELECT count(*) FROM "{e}".remuneracao WHERE competencia BETWEEN %s AND %s', [inicio, fim])
                modos = tabelas.modos(l)
                achados: dict[str, list[Achado]] = {}
                for c in codigos:
                    info[c]["modo"] = modos.get(c, "sombra")
                    t0 = time.perf_counter()
                    try:
                        impl = REGRAS[c]
                        if impl.versao != cat[c].versao:
                            raise RuntimeError(f"versão no código ({impl.versao}) difere da do catálogo ({cat[c].versao})")
                        achados[c] = impl.achados(l, competencias, {n: p["valor"] for n, p in cat[c].parametros.items()})
                    except Exception as ex:  # uma regra com erro não derruba as outras
                        info[c]["erro"] = f"{type(ex).__name__}: {ex}"
                    finally:
                        l.conn.rollback()
                        info[c]["segundos"] = time.perf_counter() - t0
            for c in achados:  # ordem determinística: linhas empatadas no SQL não mudam evidência nem descrição
                achados[c] = ordenar(achados[c])
            absorvidos = sobrepor(achados, {c: cat[c].prioridade for c in achados})
            for c, lista in achados.items():
                t0 = time.perf_counter()
                ocs = consolidar(c, lista)
                try:
                    with w.transaction():
                        info[c]["novas"], info[c]["atualizadas"] = _gravar(w, e, cat[c], info[c]["modo"], prazos, ocs, execucao_id,
                                                                            pesos, decisoes.get(c, {}), competencias)
                except Exception as ex:
                    info[c]["erro"] = f"gravação: {type(ex).__name__}: {ex}"
                    continue
                finally:
                    info[c]["segundos"] += time.perf_counter() - t0
                tot = [totais(o["comps"]) for o in ocs.values()]
                info[c].update(ocorrencias=len(ocs), valor_potencial=round(sum(t["valor_potencial"] for t in tot), 2),
                               valor_envolvido=round(sum(t["valor_envolvido"] for t in tot), 2))
            erros = "; ".join(f"{c}: {i['erro']}" for c, i in info.items() if i["erro"]) or None
            w.execute(f"""UPDATE "{e}".varredura_execucao SET concluida_em = now(), estado = 'concluida', erro = %s,
                          linhas_varridas = %s, ocorrencias_novas = %s, ocorrencias_atualizadas = %s, regras = %s WHERE id = %s""",
                      [erros, linhas, sum(i["novas"] for i in info.values()), sum(i["atualizadas"] for i in info.values()),
                       Jsonb(list(info.values())), execucao_id])
            w.commit()
        except Exception as ex:
            w.rollback()
            w.execute(f"UPDATE \"{e}\".varredura_execucao SET concluida_em = now(), estado = 'falhou', erro = %s WHERE id = %s",
                      [f"{type(ex).__name__}: {ex}", execucao_id])
            w.commit()
            raise
    return {"execucao_id": execucao_id, "competencia_inicio": inicio, "competencia_fim": fim, "competencias": competencias,
            "linhas_varridas": linhas, "absorvidos_por_sobreposicao": absorvidos, "regras": list(info.values())}
