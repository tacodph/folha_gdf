"""API HTTP (somente biblioteca padrão) + entrega do front-end. Execução: python backend/servidor.py"""
import json, os, re, csv, io, sqlite3, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
sys.path.insert(0, os.path.dirname(__file__))
import dados, motor

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANCO = os.path.join(RAIZ, "vif_gdf.db"); FRONT = os.path.join(RAIZ, "frontend")

def db(): return dados.conectar(BANCO)

def resumo(c):
    q = lambda s, *a: c.execute(s, a).fetchone()
    tot = q("SELECT COUNT(*) n, COALESCE(SUM(valor_potencial),0) pot FROM ocorrencias")
    ev = q("SELECT COALESCE(SUM(valor_validado),0) v FROM ocorrencias WHERE etapa='preventiva' AND status IN ('confirmada','regularizada')")["v"]
    rec = q("SELECT COALESCE(SUM(valor_validado),0) v FROM ocorrencias WHERE etapa='historica' AND status='regularizada'")["v"]
    ana = q("SELECT COALESCE(SUM(valor_potencial),0) v FROM ocorrencias WHERE status IN ('aberta','em_analise','notificado')")["v"]
    ult = q("SELECT * FROM varreduras ORDER BY id DESC LIMIT 1")
    L = lambda s: [dict(r) for r in c.execute(s)]
    return dict(ocorrencias=tot["n"], potencial=tot["pot"], sob_analise=ana, evitado=ev, recuperado=rec,
        matriculas=q("SELECT COUNT(*) n FROM servidores")["n"], ultima=dict(ult) if ult else None,
        por_criticidade=L("SELECT criticidade k, COUNT(*) n, ROUND(SUM(valor_potencial),2) v FROM ocorrencias GROUP BY criticidade"),
        por_orgao=L("SELECT orgao k, COUNT(*) n, ROUND(SUM(valor_potencial),2) v FROM ocorrencias GROUP BY orgao ORDER BY v DESC"),
        por_regra=L("""SELECT o.regra k, r.nome, r.modo, COUNT(*) n, ROUND(SUM(valor_potencial),2) v,
            SUM(status IN ('confirmada','regularizada')) conf, SUM(status='descartada') desc FROM ocorrencias o JOIN regras r ON r.codigo=o.regra GROUP BY o.regra ORDER BY v DESC"""))

class H(BaseHTTPRequestHandler):
    def _j(self, obj, code=200, tipo="application/json"):
        corpo = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", tipo + "; charset=utf-8"); self.send_header("Content-Length", str(len(corpo)))
        self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers(); self.wfile.write(corpo)
    def log_message(self, *a): pass
    def do_GET(self):
        u = urlparse(self.path); qs = parse_qs(u.query); c = db()
        try:
            if u.path == "/api/resumo": return self._j(resumo(c))
            if u.path == "/api/ocorrencias":
                w, p = [], []
                for k in ("orgao", "regra", "criticidade", "status", "etapa"):
                    if qs.get(k, [""])[0]: w.append(f"{k}=?"); p.append(qs[k][0])
                sql = "SELECT id,regra,orgao,matricula,competencia,etapa,descricao,valor_potencial,pontuacao,criticidade,modo,status,responsavel FROM ocorrencias"
                sql += (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY pontuacao DESC, valor_potencial DESC LIMIT 500"
                return self._j([dict(r) for r in c.execute(sql, p)])
            m = re.fullmatch(r"/api/ocorrencias/(\d+)", u.path)
            if m:
                o = c.execute("SELECT o.*, s.cpf_mask, s.nome FROM ocorrencias o JOIN servidores s ON s.matricula=o.matricula WHERE o.id=?", (m[1],)).fetchone()
                if not o: return self._j({"erro": "Não encontrada"}, 404)
                d = dict(o); d["eventos"] = [dict(e) for e in c.execute("SELECT quando,ator,acao,detalhe FROM eventos WHERE ocorrencia_id=? ORDER BY id", (m[1],))]
                d["proximos"] = sorted(motor.TRANSICOES[o["status"]]); return self._j(d)
            if u.path == "/api/exportar.csv":
                b = io.StringIO(); w = csv.writer(b); rows = c.execute("SELECT id,regra,orgao,matricula,competencia,etapa,criticidade,valor_potencial,valor_validado,status,solucao,responsavel FROM ocorrencias ORDER BY pontuacao DESC")
                w.writerow([d[0] for d in rows.description]); w.writerows([tuple(r) for r in rows])
                return self._j(b.getvalue().encode("utf-8-sig"), tipo="text/csv")
            arq = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            cam = os.path.normpath(os.path.join(FRONT, arq))
            if cam.startswith(FRONT) and os.path.isfile(cam):
                return self._j(open(cam, "rb").read(), tipo="text/html" if cam.endswith(".html") else "text/plain")
            self._j({"erro": "Não encontrado"}, 404)
        finally: c.close()
    def do_POST(self):
        u = urlparse(self.path); c = db()
        try:
            n = int(self.headers.get("Content-Length", 0)); corpo = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/varredura": return self._j(motor.varrer(c))
            if u.path == "/api/dados-sinteticos":
                c.executescript("DELETE FROM ocorrencias; DELETE FROM eventos; DELETE FROM varreduras; DELETE FROM regras;")
                return self._j({"matriculas": dados.gerar(c)})
            m = re.fullmatch(r"/api/ocorrencias/(\d+)/decisao", u.path)
            if m:
                motor.transitar(c, int(m[1]), corpo.get("status", ""), corpo.get("ator", ""), corpo.get("valor_validado"), corpo.get("nota", ""))
                return self._j({"ok": True})
            self._j({"erro": "Não encontrado"}, 404)
        except ValueError as e: self._j({"erro": str(e)}, 422)
        except (json.JSONDecodeError, KeyError): self._j({"erro": "Requisição inválida"}, 400)
        finally: c.close()

if __name__ == "__main__":
    c = db()
    if not c.execute("SELECT 1 FROM servidores LIMIT 1").fetchone(): dados.gerar(c); motor.varrer(c)
    c.close(); porta = int(os.environ.get("PORTA", 8000))
    print(f"VIF-GDF Piloto em http://127.0.0.1:{porta}  (dados sintéticos; somente leitura sobre a folha)")
    ThreadingHTTPServer(("127.0.0.1", porta), H).serve_forever()
