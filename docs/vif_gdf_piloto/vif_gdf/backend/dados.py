"""Gera uma base SINTÉTICA do tipo SIGRH (nenhum dado real) e cria o esquema do VIF-GDF."""
import random, sqlite3, hashlib

COMPETENCIAS = ["2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"]  # POC: 6 competências
CORRENTE = COMPETENCIAS[-1]  # prévia da folha (etapa preventiva)
ORGAOS = {"SEEC-PILOTO": 260, "SES-PILOTO": 220, "ADM-PILOTO": 120}
TETO = 46366.19  # parâmetro de teto (editável); validar valor vigente com a Folha

ESQUEMA = """
CREATE TABLE IF NOT EXISTS servidores(matricula TEXT PRIMARY KEY, cpf_mask TEXT, cpf_hash TEXT, nome TEXT,
  orgao TEXT, situacao TEXT, data_evento TEXT, tipo_evento TEXT, jornada INTEGER);
CREATE TABLE IF NOT EXISTS folha(matricula TEXT, competencia TEXT, bruto REAL, retroativo REAL, substituicao REAL,
  PRIMARY KEY(matricula, competencia));
CREATE TABLE IF NOT EXISTS afastamentos_titular(matricula TEXT, competencia TEXT);
CREATE TABLE IF NOT EXISTS ocorrencias(id INTEGER PRIMARY KEY AUTOINCREMENT, chave TEXT UNIQUE, regra TEXT, grupo TEXT,
  orgao TEXT, matricula TEXT, competencia TEXT, etapa TEXT, descricao TEXT, memoria TEXT, trilhas TEXT,
  valor_mensal REAL, meses INTEGER, valor_potencial REAL, pontuacao INTEGER, criticidade TEXT, modo TEXT,
  solucao TEXT, responsavel TEXT, status TEXT DEFAULT 'aberta', valor_validado REAL DEFAULT 0, decisor TEXT);
CREATE TABLE IF NOT EXISTS eventos(id INTEGER PRIMARY KEY AUTOINCREMENT, ocorrencia_id INTEGER, quando TEXT DEFAULT CURRENT_TIMESTAMP,
  ator TEXT, acao TEXT, detalhe TEXT);
CREATE TABLE IF NOT EXISTS regras(codigo TEXT PRIMARY KEY, nome TEXT, grupo TEXT, trilhas TEXT, modo TEXT DEFAULT 'sombra');
CREATE TABLE IF NOT EXISTS varreduras(id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT DEFAULT CURRENT_TIMESTAMP,
  registros INTEGER, soma_bruto REAL, conciliada INTEGER, ocorrencias INTEGER, ms INTEGER);
"""

def conectar(caminho):
    c = sqlite3.connect(caminho); c.row_factory = sqlite3.Row
    c.executescript(ESQUEMA); return c

def gerar(c, semente=7):
    rnd = random.Random(semente)
    for t in ("servidores", "folha", "afastamentos_titular"): c.execute(f"DELETE FROM {t}")
    n = 0; cpfs = []
    for orgao, qtd in ORGAOS.items():
        for _ in range(qtd):
            n += 1; mat = f"{1000000 + n}"
            cpf = f"{rnd.randint(10**10, 10**11 - 1)}"
            if cpfs and rnd.random() < 0.02: cpf = rnd.choice(cpfs)  # possível acumulação
            cpfs.append(cpf)
            h = hashlib.sha256(cpf.encode()).hexdigest()[:12]
            sit, ev, tev = "ativo", None, None
            r = rnd.random()
            if r < 0.025: sit, tev, ev = "desligado", rnd.choice(["exoneracao", "vacancia"]), "2026-07-15"
            elif r < 0.035: sit, tev, ev = "falecido", "obito", "2026-06-20"
            base = rnd.choice([6200, 8100, 9800, 12500, 15800, 21000, 30500])
            c.execute("INSERT INTO servidores VALUES(?,?,?,?,?,?,?,?,?)",
                      (mat, f"***{cpf[-5:-2]}.***-{cpf[-2:]}", h, f"Servidor {h[:6]}", orgao, sit, ev, tev, rnd.choice([20, 30, 40])))
            for comp in COMPETENCIAS:
                bruto, retro, subst = base * rnd.uniform(.97, 1.03), 0.0, 0.0
                if sit != "ativo" and comp > ev[:7]: bruto = base  # paga após o evento
                elif sit != "ativo" and comp == ev[:7]: pass
                if rnd.random() < 0.012: retro = base * rnd.uniform(4, 9)         # retroativo elevado
                if rnd.random() < 0.02:  subst = base * 0.35; 
                if rnd.random() < 0.01:  bruto = TETO * rnd.uniform(1.05, 1.5)    # acima do teto
                c.execute("INSERT INTO folha VALUES(?,?,?,?,?)", (mat, comp, round(bruto, 2), round(retro, 2), round(subst, 2)))
                if subst and rnd.random() < 0.45:  # substituição COM afastamento do titular (legítima)
                    c.execute("INSERT INTO afastamentos_titular VALUES(?,?)", (mat, comp))
    c.commit(); return n
