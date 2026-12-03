-- Criação das tabelas da carga de remuneração no banco vifgdf, esquema vifgdf (PostgreSQL).
-- Gerado a partir de nucleo/postgres.py (ddl_base). Idempotente: pode rodar mais de uma vez.
-- Rodar conectado ao banco vifgdf, por exemplo no pgAdmin (Query Tool) ou: psql -d vifgdf -f vifgdf_criar_tabelas.sql
-- O comando "python main.py dados_abertos pg-criar" faz exatamente o mesmo.

CREATE SCHEMA IF NOT EXISTS "vifgdf";

CREATE TABLE IF NOT EXISTS "vifgdf".carga(
  id BIGSERIAL PRIMARY KEY,
  fonte TEXT NOT NULL,
  referencia TEXT NOT NULL,
  arquivo TEXT,
  versao_origem TEXT,
  iniciada_em TIMESTAMPTZ NOT NULL DEFAULT now(),
  linhas_origem BIGINT,
  linhas_carregadas BIGINT,
  bruto_origem NUMERIC(18,2),
  bruto_carregado NUMERIC(18,2),
  liquido_origem NUMERIC(18,2),
  liquido_carregado NUMERIC(18,2),
  conciliada BOOLEAN,
  ativa BOOLEAN NOT NULL DEFAULT FALSE,
  observacao TEXT);

CREATE TABLE IF NOT EXISTS "vifgdf".remuneracao(
  carga_id BIGINT NOT NULL REFERENCES "vifgdf".carga(id),
  fonte TEXT NOT NULL,
  competencia CHAR(7) NOT NULL,
  cod_orgao TEXT NOT NULL,
  orgao TEXT,
  matricula TEXT NOT NULL,
  chave_pessoa TEXT,
  cpf_mascarado TEXT,
  nome TEXT,
  cargo TEXT,
  funcao TEXT,
  situacao TEXT,
  remuneracao_basica NUMERIC(14,2) NOT NULL DEFAULT 0,
  beneficios NUMERIC(14,2) NOT NULL DEFAULT 0,
  valor_funcao NUMERIC(14,2) NOT NULL DEFAULT 0,
  comissao_conselheiro NUMERIC(14,2) NOT NULL DEFAULT 0,
  hora_extra NUMERIC(14,2) NOT NULL DEFAULT 0,
  verbas_eventuais NUMERIC(14,2) NOT NULL DEFAULT 0,
  verbas_judiciais NUMERIC(14,2) NOT NULL DEFAULT 0,
  descontos_a_maior NUMERIC(14,2) NOT NULL DEFAULT 0,
  licenca_premio NUMERIC(14,2) NOT NULL DEFAULT 0,
  outros_recebimentos NUMERIC(14,2) NOT NULL DEFAULT 0,
  irrf NUMERIC(14,2) NOT NULL DEFAULT 0,
  seg_social NUMERIC(14,2) NOT NULL DEFAULT 0,
  teto_redutor NUMERIC(14,2) NOT NULL DEFAULT 0,
  outros_descontos_obrigatorios NUMERIC(14,2) NOT NULL DEFAULT 0,
  pagamentos_a_maior NUMERIC(14,2) NOT NULL DEFAULT 0,
  bruto NUMERIC(14,2) NOT NULL DEFAULT 0,
  liquido NUMERIC(14,2) NOT NULL DEFAULT 0);

CREATE INDEX IF NOT EXISTS ix_rem_comp_orgao ON "vifgdf".remuneracao(competencia, cod_orgao);

CREATE INDEX IF NOT EXISTS ix_rem_matricula ON "vifgdf".remuneracao(matricula);

CREATE INDEX IF NOT EXISTS ix_rem_pessoa ON "vifgdf".remuneracao(chave_pessoa, competencia);

CREATE INDEX IF NOT EXISTS ix_rem_carga ON "vifgdf".remuneracao(carga_id);

CREATE INDEX IF NOT EXISTS ix_rem_comp_bruto ON "vifgdf".remuneracao(competencia, bruto DESC, matricula);

CREATE OR REPLACE VIEW "vifgdf".remuneracao_item AS
SELECT r.competencia, r.cod_orgao, r.matricula, v.componente, v.valor, v.natureza
FROM "vifgdf".remuneracao r
CROSS JOIN LATERAL (VALUES
    ('remuneracao_basica', r.remuneracao_basica, 'provento'),
    ('beneficios', r.beneficios, 'provento'),
    ('valor_funcao', r.valor_funcao, 'provento'),
    ('comissao_conselheiro', r.comissao_conselheiro, 'provento'),
    ('hora_extra', r.hora_extra, 'provento'),
    ('verbas_eventuais', r.verbas_eventuais, 'provento'),
    ('verbas_judiciais', r.verbas_judiciais, 'provento'),
    ('descontos_a_maior', r.descontos_a_maior, 'provento'),
    ('licenca_premio', r.licenca_premio, 'provento'),
    ('outros_recebimentos', r.outros_recebimentos, 'provento'),
    ('irrf', r.irrf, 'desconto'),
    ('seg_social', r.seg_social, 'desconto'),
    ('teto_redutor', r.teto_redutor, 'desconto'),
    ('outros_descontos_obrigatorios', r.outros_descontos_obrigatorios, 'desconto'),
    ('pagamentos_a_maior', r.pagamentos_a_maior, 'desconto')
) AS v(componente, valor, natureza)
WHERE v.valor <> 0;

CREATE TABLE IF NOT EXISTS "vifgdf".dados_abertos_qualidade(
  carga_id BIGINT NOT NULL REFERENCES "vifgdf".carga(id),
  verificacao TEXT NOT NULL,
  descricao TEXT,
  quantidade BIGINT);
