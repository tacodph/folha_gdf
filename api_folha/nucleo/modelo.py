"""Modelo canônico: o formato comum para o qual todo conector converte seus dados.

A API e as futuras regras de varredura leem só estas tabelas, nunca o formato
da fonte. Trocar SIGRH por SIGEPE-DF = escrever outro conector, sem mexer aqui.
"""

# Componentes de valor que aparecem na remuneração, com a natureza de cada um.
# A lista nasce dos dados abertos; o conector SIGRH vai detalhar em rubricas.
COMPONENTES = {
    "remuneracao_basica": "provento",
    "beneficios": "provento",
    "valor_funcao": "provento",
    "comissao_conselheiro": "provento",
    "hora_extra": "provento",
    "verbas_eventuais": "provento",
    "verbas_judiciais": "provento",
    "descontos_a_maior": "provento",   # devolução de desconto feito a maior
    "licenca_premio": "provento",
    "outros_recebimentos": "provento",
    "irrf": "desconto",
    "seg_social": "desconto",
    "teto_redutor": "desconto",
    "outros_descontos_obrigatorios": "desconto",
    "pagamentos_a_maior": "desconto",  # reposição de pagamento feito a maior
}

_colunas_valor = ",\n  ".join(f"{c} DECIMAL(14,2) NOT NULL DEFAULT 0" for c in COMPONENTES)

ESQUEMA = [
    """CREATE TABLE IF NOT EXISTS carga(
  id INTEGER PRIMARY KEY,
  fonte TEXT NOT NULL,              -- módulo que carregou (ex.: dados_abertos)
  referencia TEXT NOT NULL,         -- o que foi carregado (ex.: competência 2026-09)
  arquivo TEXT,
  versao_origem TEXT,               -- data de modificação na origem, para detectar reprocessamento
  iniciada_em TIMESTAMP DEFAULT current_timestamp,
  linhas_origem BIGINT,
  linhas_carregadas BIGINT,
  bruto_origem DECIMAL(18,2),
  bruto_carregado DECIMAL(18,2),
  liquido_origem DECIMAL(18,2),
  liquido_carregado DECIMAL(18,2),
  conciliada BOOLEAN,
  ativa BOOLEAN DEFAULT TRUE,       -- só a última carga de cada referência fica ativa
  observacao TEXT
)""",
    "CREATE SEQUENCE IF NOT EXISTS carga_seq START 1",
    f"""CREATE TABLE IF NOT EXISTS remuneracao(
  carga_id INTEGER NOT NULL,
  fonte TEXT NOT NULL,
  competencia TEXT NOT NULL,        -- AAAA-MM
  cod_orgao TEXT NOT NULL,
  orgao TEXT,
  matricula TEXT NOT NULL,
  chave_pessoa TEXT,
  cpf_mascarado TEXT,
  nome TEXT,
  cargo TEXT,
  funcao TEXT,
  situacao TEXT,
  {_colunas_valor},
  bruto DECIMAL(14,2) NOT NULL DEFAULT 0,
  liquido DECIMAL(14,2) NOT NULL DEFAULT 0
)""",
    "CREATE INDEX IF NOT EXISTS ix_rem_comp ON remuneracao(competencia, cod_orgao)",
    "CREATE INDEX IF NOT EXISTS ix_rem_mat ON remuneracao(matricula)",
    # Visão em formato longo (um componente por linha): é o formato que as regras
    # e o "explique este contracheque" usam, e o mesmo que o SIGRH terá por rubrica.
    "CREATE OR REPLACE VIEW remuneracao_item AS SELECT competencia, cod_orgao, matricula, componente, valor, "
    "CASE " + " ".join(f"WHEN componente = '{c}' THEN '{n}'" for c, n in COMPONENTES.items()) + " END AS natureza "
    f"FROM (UNPIVOT remuneracao ON {', '.join(COMPONENTES)} INTO NAME componente VALUE valor) WHERE valor <> 0",
]
