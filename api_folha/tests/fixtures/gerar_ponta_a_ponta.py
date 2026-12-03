"""Gera as fixtures do teste de ponta a ponta (prompt 10): 2026-03 a 2026-09, no formato do Portal (Latin-1, ';', vírgula).

Cada caso dispara uma regra do catálogo; `limpo` não pode gerar nada. Rode de dentro de api_folha:
    python tests/fixtures/gerar_ponta_a_ponta.py
Os valores esperados (potencial de 2026-09 por regra) estão em ESPERADO_2026_09, usados pelo teste.
"""
from pathlib import Path

PASTA = Path(__file__).parent / "ponta_a_ponta"
COMPS = ["2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09"]
CAB = ("NOME;CPF;ÓRGÃO;CARGO;FUNÇÃO;SITUAÇÃO;MÊS;ANO;CÓDIGO DO ÓRGÃO;MATRÍCULA;REMUNERAÇÃO BÁSICA;BENEFÍCIOS;VALOR DA FUNÇÃO;"
       "COMISSÃO CONSELHEIRO;HORA EXTRA;VERBAS EVENTUAIS;VERBAS JUDICIAIS;DESCONTOS A MAIOR;LICENÇA PRÊMIO;IRRF;SEG. SOCIAL;"
       "TETO REDUTOR;OUTROS RECEBIMENTOS;OUTROS DESCONTOS OBRIGATÓRIOS;PAGAMENTOS A MAIOR;BRUTO;LÍQUIDO")
PROVENTOS = ["remuneracao_basica", "beneficios", "valor_funcao", "comissao_conselheiro", "hora_extra", "verbas_eventuais",
             "verbas_judiciais", "descontos_a_maior", "licenca_premio", "outros_recebimentos"]
DESCONTOS = ["irrf", "seg_social", "teto_redutor", "outros_descontos_obrigatorios", "pagamentos_a_maior"]
ORDEM = ["remuneracao_basica", "beneficios", "valor_funcao", "comissao_conselheiro", "hora_extra", "verbas_eventuais",
         "verbas_judiciais", "descontos_a_maior", "licenca_premio", "irrf", "seg_social", "teto_redutor", "outros_recebimentos",
         "outros_descontos_obrigatorios", "pagamentos_a_maior"]
A, B, C = ("0100001", "ORGAO PONTA A PONTA A"), ("0200002", "ORGAO PONTA A PONTA B"), ("0300003", "ORGAO PONTA A PONTA C")
TETO = 46366.19
EXCEDENTE = round(60000 - TETO, 2)
ESPERADO_2026_09 = {"B-01": EXCEDENTE, "B-02": EXCEDENTE, "Q-03": 2000.0, "H-02": 2500.0, "E-01": 2000.0, "E-02": 500.0}


def _br(v: float) -> str:
    return f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def linha(comp, orgao, mat, cargo, situacao="ATIVO", funcao="", nome=None, cpf=None, ajuste_liquido=0.0, **v) -> str:
    ano, mes = comp.split("-")
    bruto = round(sum(v.get(p, 0) for p in PROVENTOS), 2)
    liquido = round(bruto - sum(v.get(d, 0) for d in DESCONTOS) + ajuste_liquido, 2)
    n = sum(map(ord, mat)) % 900000 + 100000
    return ";".join([nome or f"PESSOA PONTA A PONTA {mat.upper()}", cpf or f"***{n:06d}**", orgao[1], cargo, funcao, situacao,
                     str(int(mes)), ano, orgao[0], mat] + [_br(v.get(c, 0)) for c in ORDEM] + [_br(bruto), _br(liquido)])


def competencia(comp: str) -> list[str]:
    ult, penult = comp == "2026-09", comp == "2026-08"
    L = []
    # grupo comparável: 35 analistas do órgão A (o primeiro é o caso limpo) + os casos l01, l02, i01 e h01
    for i in range(35):
        L.append(linha(comp, A, "limpo" if i == 0 else f"g{i:02d}", "ANALISTA", remuneracao_basica=5000 + i * 10))
    L.append(linha(comp, A, "l01", "ANALISTA", remuneracao_basica=12000 if ult else 6000))                  # L-01 (e L-02 absorvida)
    L.append(linha(comp, A, "l02", "ANALISTA", remuneracao_basica=13000))                                   # L-02
    L.append(linha(comp, A, "i01", "ANALISTA", remuneracao_basica=5000, hora_extra=3500 if ult else 0))     # I-01: 1ª vez
    L.append(linha(comp, A, "h01", "ANALISTA", remuneracao_basica=5000, verbas_judiciais=20000 if ult else 0))  # H-01 (e L-01)
    # L-03: órgão B cresce 20% com os mesmos vínculos
    for i in range(30):
        L.append(linha(comp, B, f"t{i:02d}", "TECNICO", remuneracao_basica=3600 if ult else 3000))
    # I-02: outros recebimentos do governo crescem 50%
    for i in range(10):
        L.append(linha(comp, A, f"r{i}", "AGENTE", remuneracao_basica=2000, outros_recebimentos=1500 if ult else 1000))
    L.append(linha(comp, A, "q01", "AUXILIAR", remuneracao_basica=3000, ajuste_liquido=-100 if ult else 0))  # Q-01
    if ult:
        L.append(linha(comp, A, "q02", "AUXILIAR", remuneracao_basica=1000, pagamentos_a_maior=1500))       # Q-02: líquido < 0
        L.append(linha(comp, A, "q03", "AUXILIAR", remuneracao_basica=2000))                                # Q-03: linha repetida
        L.append(linha(comp, A, "q04", "AUXILIAR", cpf="12345678901", remuneracao_basica=2000))             # Q-04: CPF sem máscara
        L.append(linha(comp, A, "b02a", "PROFESSOR", nome="PESSOA DOIS VINCULOS", cpf="***222222**", remuneracao_basica=30000))
        L.append(linha(comp, C, "b02c", "MEDICO", nome="PESSOA DOIS VINCULOS", cpf="***222222**", remuneracao_basica=30000))  # B-02, D-01
    L.append(linha(comp, A, "q03", "AUXILIAR", remuneracao_basica=2000))
    L.append(linha(comp, A, "b01", "PROCURADOR", remuneracao_basica=60000))                                 # B-01 todo mês
    L.append(linha(comp, C, "b03", "AUDITOR", remuneracao_basica=49000 if ult else 48300,
                   teto_redutor=2700 if ult else 2000))                                                    # B-03: redutor +35%
    L.append(linha(comp, A, "h02", "AUXILIAR", remuneracao_basica=3000, verbas_eventuais=2500 if (ult or penult) else 0))  # H-02
    L.append(linha(comp, A, "e01a", "AUXILIAR", remuneracao_basica=3000, valor_funcao=2000))                # E-01 (a)
    L.append(linha(comp, A, "e01b", "AUXILIAR", funcao="CHEFE", remuneracao_basica=3000))                   # E-01 (b)
    L.append(linha(comp, A, "e02", "ASSISTENTE", situacao="APOSENTADO", remuneracao_basica=4000,
                   hora_extra=500 if ult else 0))                                                          # E-02
    L.append(linha(comp, A, "j01", "ASSISTENTE", situacao="APOSENTADO", remuneracao_basica=4000 if ult else 8000))  # J-01
    L.append(linha(comp, A, "d01a", "AUXILIAR", nome="PESSOA ACUMULA", cpf="***333333**", remuneracao_basica=2000))
    L.append(linha(comp, B, "d01b", "TECNICO", nome="PESSOA ACUMULA", cpf="***333333**", remuneracao_basica=2000))  # D-01
    return L


def gerar() -> list[Path]:
    PASTA.mkdir(exist_ok=True)
    feitos = []
    for comp in COMPS:
        p = PASTA / f"remuneracao_{comp}.csv"
        p.write_text("\n".join([CAB, *competencia(comp)]) + "\n", encoding="latin-1", newline="")
        feitos.append(p)
    return feitos


if __name__ == "__main__":
    for p in gerar():
        print(p)
