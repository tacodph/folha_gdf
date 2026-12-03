"""Motor de varredura: conciliação, regras determinísticas, consolidação, risco e impacto. Somente leitura sobre a folha."""
import json, time
from dados import COMPETENCIAS, CORRENTE, TETO

REGRAS = [
 ("R-A", "Pagamento após desligamento, vacância ou óbito (regra-mãe)", "A", "AUD-001..003, AUD-004, AUD-019, AUD-078",
  "Corrigir situação funcional, cessar pagamento antes do fechamento (preventivo) ou instaurar reposição ao erário (histórico), após validação humana", "Gestão de Pessoas do órgão"),
 ("R-B", "Remuneração acima do teto", "B", "AUD-011..018",
  "Reaplicar redutor, reclassificar rubricas e recalcular competências", "Folha / Central de Teto"),
 ("R-D", "Acumulação: mesmo CPF em mais de um vínculo com jornada somada acima de 60h", "D", "AUD-025..030",
  "Notificar o servidor para opção ou comprovação de compatibilidade", "Gestão de Pessoas / Corregedoria"),
 ("R-G", "Substituição paga sem afastamento do titular", "G", "AUD-049..055",
  "Ajustar período, cancelar lançamento indevido e reprocessar", "Gestão de Pessoas da unidade"),
 ("R-H", "Retroativo de valor elevado (acima de 3x a remuneração mensal)", "H", "AUD-056..063",
  "Revisar memória de cálculo e segurar o lançamento até validação", "Folha / Jurídico"),
]
PESO_VALOR = [(100000, 40), (30000, 30), (10000, 20), (0, 10)]
BASE_REGRA = {"R-A": 30, "R-B": 22, "R-D": 18, "R-G": 18, "R-H": 25}

def semear_regras(c):
    for cod, nome, g, tr, _, _ in REGRAS:
        c.execute("INSERT OR IGNORE INTO regras(codigo,nome,grupo,trilhas) VALUES(?,?,?,?)", (cod, nome, g, tr))

def conciliar(c):
    """Compara contagem e soma da carga com a origem (aqui, a própria tabela de origem simulada)."""
    r = c.execute("SELECT COUNT(*) n, ROUND(SUM(bruto+retroativo+substituicao),2) s FROM folha").fetchone()
    return r["n"], r["s"], True

def _classe(p, modo):
    cl = "Crítica" if p >= 75 else "Alta" if p >= 55 else "Média" if p >= 35 else "Baixa"
    if modo == "sombra" and cl in ("Crítica", "Alta"): cl = "Média"  # regra sem precisão validada não gera alerta alto
    return cl

def _pontuar(regra, valor, meses, etapa, externa, modo):
    pv = next(p for lim, p in PESO_VALOR if valor >= lim)
    p = BASE_REGRA[regra] + pv + min(meses, 6) * 2 + (10 if etapa == "preventiva" else 0) + (8 if externa else 0)
    return min(p, 100), _classe(min(p, 100), modo)

def _sol(cod): return next((s, r) for c_, _, _, _, s, r in REGRAS if c_ == cod)

def varrer(c):
    t0 = time.time(); semear_regras(c)
    modo = {r["codigo"]: r["modo"] for r in c.execute("SELECT codigo, modo FROM regras")}
    achados = {}  # chave -> dict ; consolidação: um fato financeiro = uma ocorrência principal

    def registrar(regra, mat, orgao, comps, valores, desc, memoria, trilha, externa=False):
        chave = f"{regra}|{mat}"
        a = achados.setdefault(chave, dict(regra=regra, mat=mat, orgao=orgao, comps=set(), valor=0.0, desc=desc, mem=[], trilhas=set(), ext=externa))
        for comp, v in zip(comps, valores):
            if comp not in a["comps"]: a["comps"].add(comp); a["valor"] += v
        a["mem"].append(memoria); a["trilhas"].add(trilha)

    S = {r["matricula"]: r for r in c.execute("SELECT * FROM servidores")}
    F = c.execute("SELECT * FROM folha").fetchall()
    afast = {(r["matricula"], r["competencia"]) for r in c.execute("SELECT * FROM afastamentos_titular")}
    for f in F:
        s = S[f["matricula"]]; mat, comp = f["matricula"], f["competencia"]
        if s["situacao"] != "ativo" and comp > s["data_evento"][:7]:
            tr = {"exoneracao": "AUD-001", "vacancia": "AUD-003", "obito": "AUD-019"}[s["tipo_evento"]]
            registrar("R-A", mat, s["orgao"], [comp], [f["bruto"]], f"Pagamento após {s['tipo_evento']} ({s['data_evento']})",
                      f"{comp}: bruto {f['bruto']:.2f} pago após evento em {s['data_evento']}", tr, externa=s["tipo_evento"] == "obito")
            if s["tipo_evento"] == "obito": achados[f"R-A|{mat}"]["trilhas"] |= {"AUD-004", "AUD-078"}  # trilhas sobrepostas anexadas
        if f["bruto"] > TETO:
            exc = f["bruto"] - TETO
            registrar("R-B", mat, s["orgao"], [comp], [exc], "Remuneração acima do teto", f"{comp}: {f['bruto']:.2f} - teto {TETO:.2f} = {exc:.2f}", "AUD-011")
        if f["substituicao"] > 0 and (mat, comp) not in afast:
            registrar("R-G", mat, s["orgao"], [comp], [f["substituicao"]], "Substituição sem afastamento do titular",
                      f"{comp}: substituição {f['substituicao']:.2f} sem afastamento registrado", "AUD-049")
        if f["retroativo"] > 3 * f["bruto"]:
            registrar("R-H", mat, s["orgao"], [comp], [f["retroativo"]], "Retroativo de valor elevado",
                      f"{comp}: retroativo {f['retroativo']:.2f} > 3 x bruto {f['bruto']:.2f}", "AUD-056")
    por_cpf = {}
    for s in S.values(): por_cpf.setdefault(s["cpf_hash"], []).append(s)
    for vinc in por_cpf.values():
        if len(vinc) > 1 and sum(v["jornada"] for v in vinc) > 60:
            for v in vinc:
                outro = next(o for o in vinc if o is not v)
                val = c.execute("SELECT bruto FROM folha WHERE matricula=? AND competencia=?", (v["matricula"], CORRENTE)).fetchone()["bruto"]
                registrar("R-D", v["matricula"], v["orgao"], [CORRENTE], [val], "Vínculos simultâneos com jornada incompatível",
                          f"Jornada somada {sum(x['jornada'] for x in vinc)}h com a matrícula {outro['matricula']}", "AUD-025", externa=True)

    novos = 0
    for chave, a in achados.items():
        comps = sorted(a["comps"]); meses = len(comps)
        etapa = "preventiva" if CORRENTE in comps else "historica"
        mensal = round(a["valor"] / meses, 2); pot = round(a["valor"], 2)
        pont, cl = _pontuar(a["regra"], pot, meses, etapa, a["ext"], modo[a["regra"]])
        sol, resp = _sol(a["regra"]); g = next(r[2] for r in REGRAS if r[0] == a["regra"])
        if c.execute("SELECT 1 FROM ocorrencias WHERE chave=?", (chave,)).fetchone():
            c.execute("UPDATE ocorrencias SET valor_mensal=?,meses=?,valor_potencial=?,pontuacao=?,criticidade=?,modo=?,memoria=?,trilhas=? WHERE chave=? AND status IN ('aberta','em_analise')",
                      (mensal, meses, pot, pont, cl, modo[a["regra"]], "\n".join(a["mem"]), ", ".join(sorted(a["trilhas"])), chave)); continue
        cur = c.execute("""INSERT INTO ocorrencias(chave,regra,grupo,orgao,matricula,competencia,etapa,descricao,memoria,trilhas,valor_mensal,meses,
                           valor_potencial,pontuacao,criticidade,modo,solucao,responsavel) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (chave, a["regra"], g, a["orgao"], a["mat"], comps[-1], etapa, a["desc"], "\n".join(a["mem"]), ", ".join(sorted(a["trilhas"])),
                         mensal, meses, pot, pont, cl, modo[a["regra"]], sol, resp))
        c.execute("INSERT INTO eventos(ocorrencia_id,ator,acao,detalhe) VALUES(?,?,?,?)", (cur.lastrowid, "motor", "gerada", f"{a['regra']} em modo {modo[a['regra']]}"))
        novos += 1
    n, soma, ok = conciliar(c)
    c.execute("INSERT INTO varreduras(registros,soma_bruto,conciliada,ocorrencias,ms) VALUES(?,?,?,?,?)", (n, soma, int(ok), novos, int((time.time() - t0) * 1000)))
    c.commit(); return dict(registros=n, soma=soma, conciliada=ok, ocorrencias_novas=novos, ms=int((time.time() - t0) * 1000))

TRANSICOES = {"aberta": {"em_analise", "descartada"}, "em_analise": {"notificado", "confirmada", "descartada"},
              "notificado": {"confirmada", "descartada"}, "confirmada": {"regularizada"}, "descartada": set(), "regularizada": set()}

def calibrar(c):
    """Modo sombra: a regra só vai a produção com >=10 decisões e precisão >= 80% (confirmadas / decididas)."""
    for r in c.execute("SELECT codigo FROM regras").fetchall():
        d = c.execute("SELECT SUM(status IN ('confirmada','regularizada')) ok, SUM(status='descartada') nok FROM ocorrencias WHERE regra=?", (r["codigo"],)).fetchone()
        ok, nok = d["ok"] or 0, d["nok"] or 0
        if ok + nok >= 10: c.execute("UPDATE regras SET modo=? WHERE codigo=?", ("producao" if ok / (ok + nok) >= .8 else "sombra", r["codigo"]))
    c.commit()

def transitar(c, oc_id, novo, ator, valor_validado=None, nota=""):
    o = c.execute("SELECT * FROM ocorrencias WHERE id=?", (oc_id,)).fetchone()
    if not o: raise ValueError("Ocorrência não encontrada")
    if novo not in TRANSICOES[o["status"]]: raise ValueError(f"Transição inválida: {o['status']} → {novo}")
    if not ator.strip(): raise ValueError("Informe o agente público responsável pela decisão")
    if novo == "confirmada" and o["etapa"] == "historica" and o["status"] != "notificado":
        raise ValueError("Efeito sobre direito do servidor: notifique e aguarde a manifestação (contraditório) antes de confirmar")
    if novo == "confirmada":
        v = o["valor_potencial"] if valor_validado is None else float(valor_validado)
        if v < 0 or v > o["valor_potencial"]: raise ValueError("Valor validado deve estar entre 0 e o valor potencial")
        c.execute("UPDATE ocorrencias SET valor_validado=? WHERE id=?", (v, oc_id))
    c.execute("UPDATE ocorrencias SET status=?, decisor=COALESCE(?,decisor) WHERE id=?", (novo, ator if novo in ("confirmada", "descartada") else None, oc_id))
    c.execute("INSERT INTO eventos(ocorrencia_id,ator,acao,detalhe) VALUES(?,?,?,?)", (oc_id, ator, novo, nota)); c.commit(); calibrar(c)
