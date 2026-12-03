-- Tabelas do módulo varredura (PostgreSQL). Idempotente.
-- {esquema} é trocado pelo esquema da configuração (FOLHA_PG_ESQUEMA, validado por nucleo.postgres.identificador).
-- Executado por "python main.py varredura criar" e na primeira execução da varredura.
-- O módulo só LÊ remuneracao e só ESCREVE nestas tabelas.

CREATE TABLE IF NOT EXISTS "{esquema}".varredura_execucao(
  id BIGSERIAL PRIMARY KEY,
  iniciada_em TIMESTAMPTZ NOT NULL DEFAULT now(),
  concluida_em TIMESTAMPTZ,
  competencia_inicio CHAR(7) NOT NULL,
  competencia_fim CHAR(7) NOT NULL,
  regras JSONB NOT NULL DEFAULT '[]',              -- [{"codigo": "Q-01", "versao": "1.0.0"}, ...]
  linhas_varridas BIGINT NOT NULL DEFAULT 0,
  ocorrencias_novas INTEGER NOT NULL DEFAULT 0,
  ocorrencias_atualizadas INTEGER NOT NULL DEFAULT 0,
  estado TEXT NOT NULL DEFAULT 'em_andamento' CHECK (estado IN ('em_andamento', 'concluida', 'falhou')),
  erro TEXT,
  CHECK (competencia_inicio <= competencia_fim));

CREATE TABLE IF NOT EXISTS "{esquema}".varredura_ocorrencia(
  id BIGSERIAL PRIMARY KEY,
  chave TEXT NOT NULL UNIQUE,                       -- regra + fato financeiro: chave de consolidação
  regra TEXT NOT NULL,
  regra_versao TEXT NOT NULL,
  execucao_id BIGINT REFERENCES "{esquema}".varredura_execucao(id),
  competencia_inicial CHAR(7) NOT NULL,
  competencia_final CHAR(7) NOT NULL,
  meses INTEGER NOT NULL DEFAULT 1 CHECK (meses >= 1),
  cod_orgao TEXT,
  orgao TEXT,
  matricula TEXT,
  chave_pessoa TEXT,
  descricao TEXT NOT NULL,
  evidencia JSONB NOT NULL DEFAULT '[]',            -- linhas de origem: competência, órgão, matrícula e valores
  memoria_calculo TEXT,                             -- passo a passo reproduzível
  trilhas TEXT[] NOT NULL DEFAULT '{}',             -- códigos AUD / etapas do VIF
  valor_mensal NUMERIC(14,2),
  valor_potencial NUMERIC(14,2) NOT NULL DEFAULT 0, -- só o que a regra calcula como possivelmente indevido
  valor_envolvido NUMERIC(14,2) NOT NULL DEFAULT 0, -- desvio sinalizado; nunca somado ao potencial
  pontuacao NUMERIC(5,2) CHECK (pontuacao BETWEEN 0 AND 100),
  fatores_pontuacao JSONB,                          -- por que a nota saiu assim (prompt 7)
  criticidade TEXT NOT NULL CHECK (criticidade IN ('critica', 'alta', 'media', 'baixa')),
  modo TEXT NOT NULL DEFAULT 'sombra' CHECK (modo IN ('sombra', 'producao')),
  solucao TEXT NOT NULL,
  responsavel TEXT NOT NULL,
  prazo_triagem TIMESTAMPTZ,
  prazo_decisao TIMESTAMPTZ,
  status TEXT NOT NULL DEFAULT 'aberta'
    CHECK (status IN ('aberta', 'em_analise', 'notificado', 'confirmada', 'descartada', 'regularizada')),
  valor_validado NUMERIC(14,2),
  decisor TEXT,
  criada_em TIMESTAMPTZ NOT NULL DEFAULT now(),
  atualizada_em TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (competencia_inicial <= competencia_final));

-- Prompt 2: o que cada competência contribuiu {"AAAA-MM": {valor_potencial, valor_envolvido, evidencia, memoria}}.
-- É a fonte da consolidação: evidência, memória, meses e valores da ocorrência são recalculados a partir daqui,
-- então reprocessar a mesma janela substitui a competência em vez de somar de novo.
ALTER TABLE "{esquema}".varredura_ocorrencia ADD COLUMN IF NOT EXISTS detalhe_competencias JSONB NOT NULL DEFAULT '{}';

-- Prompt 8: 'superada' = ocorrência aberta que a regra não encontrou mais ao reexecutar as competências dela
-- (regra recalibrada, ou o fato passou a ser evidência de outra regra). Fica no banco, fora dos relatórios.
ALTER TABLE "{esquema}".varredura_ocorrencia DROP CONSTRAINT IF EXISTS varredura_ocorrencia_status_check;
ALTER TABLE "{esquema}".varredura_ocorrencia ADD CONSTRAINT varredura_ocorrencia_status_check
  CHECK (status IN ('aberta', 'em_analise', 'notificado', 'confirmada', 'descartada', 'regularizada', 'superada'));

-- Prompt 9: contraditório e natureza da ocorrência no fluxo de decisão.
ALTER TABLE "{esquema}".varredura_ocorrencia ADD COLUMN IF NOT EXISTS prazo_manifestacao DATE;
ALTER TABLE "{esquema}".varredura_ocorrencia ADD COLUMN IF NOT EXISTS manifestacao TEXT;
ALTER TABLE "{esquema}".varredura_ocorrencia ADD COLUMN IF NOT EXISTS manifestacao_em TIMESTAMPTZ;
ALTER TABLE "{esquema}".varredura_ocorrencia ADD COLUMN IF NOT EXISTS manifestacao_ausente BOOLEAN NOT NULL DEFAULT false;
-- previa = da competência corrente (evita pagamento); historica = já paga (recuperação). Fixada na confirmação.
ALTER TABLE "{esquema}".varredura_ocorrencia ADD COLUMN IF NOT EXISTS natureza TEXT CHECK (natureza IN ('previa', 'historica'));

CREATE INDEX IF NOT EXISTS ix_vocor_comp_crit ON "{esquema}".varredura_ocorrencia(competencia_final, criticidade);
CREATE INDEX IF NOT EXISTS ix_vocor_orgao_status ON "{esquema}".varredura_ocorrencia(cod_orgao, status);
CREATE INDEX IF NOT EXISTS ix_vocor_regra_status ON "{esquema}".varredura_ocorrencia(regra, status);
CREATE INDEX IF NOT EXISTS ix_vocor_matricula ON "{esquema}".varredura_ocorrencia(matricula);

-- Trilha de auditoria: só se insere. ocorrencia_id é nulo em eventos da regra (ex.: promoção de modo).
CREATE TABLE IF NOT EXISTS "{esquema}".varredura_evento(
  id BIGSERIAL PRIMARY KEY,
  ocorrencia_id BIGINT REFERENCES "{esquema}".varredura_ocorrencia(id),
  quando TIMESTAMPTZ NOT NULL DEFAULT now(),
  ator TEXT NOT NULL,
  acao TEXT NOT NULL,
  detalhe JSONB);

CREATE INDEX IF NOT EXISTS ix_vevento_ocorrencia ON "{esquema}".varredura_evento(ocorrencia_id, quando);

CREATE OR REPLACE FUNCTION "{esquema}".varredura_evento_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'varredura_evento é somente inserção (trilha de auditoria): % não é permitido', TG_OP;
END $$;

CREATE OR REPLACE TRIGGER tg_varredura_evento_imutavel BEFORE UPDATE OR DELETE ON "{esquema}".varredura_evento
  FOR EACH ROW EXECUTE FUNCTION "{esquema}".varredura_evento_imutavel();

CREATE OR REPLACE TRIGGER tg_varredura_evento_sem_truncate BEFORE TRUNCATE ON "{esquema}".varredura_evento
  FOR EACH STATEMENT EXECUTE FUNCTION "{esquema}".varredura_evento_imutavel();

CREATE TABLE IF NOT EXISTS "{esquema}".varredura_regra_estado(
  codigo TEXT PRIMARY KEY,
  versao TEXT NOT NULL,
  modo TEXT NOT NULL DEFAULT 'sombra' CHECK (modo IN ('sombra', 'producao')),
  confirmadas INTEGER NOT NULL DEFAULT 0,
  descartadas INTEGER NOT NULL DEFAULT 0,
  atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now());
