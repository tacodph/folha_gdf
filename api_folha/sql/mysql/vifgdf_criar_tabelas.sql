-- Criação das tabelas do vifgdf no MySQL 8.0.16+ ou MariaDB 10.2+ (inclui hospedagem compartilhada, ex.: Hostinger).
-- Tradução de sql/vifgdf_criar_tabelas.sql (carga) e modulos/varredura/sql/varredura.sql (varredura) do PostgreSQL.
-- Idempotente: pode rodar mais de uma vez. Roda DENTRO de um banco já existente (não cria o banco):
--   phpMyAdmin: selecione o banco (na Hostinger, o criado no hPanel, ex.: u123456_vifgdf) > Importar > este arquivo.
--   Linha de comando: mysql -u USUARIO -p NOME_DO_BANCO < vifgdf_criar_tabelas.sql
-- Os gatilhos da trilha ficam no fim: se a hospedagem não permitir gatilhos, só eles falham; as tabelas já estarão criadas.
-- Atenção: só cria a estrutura. A API (nucleo/postgres.py, regras da varredura) é escrita para o PostgreSQL
-- e não roda sobre o MySQL.
--
-- Diferenças em relação ao PostgreSQL:
-- - Esquema vira banco (o banco em que o script é executado).
-- - BIGSERIAL vira BIGINT AUTO_INCREMENT; JSONB e TEXT[] viram JSON; TIMESTAMPTZ vira TIMESTAMP(6)
--   (guarda o instante em UTC, como o timestamptz; limite em 2038).
-- - Colunas de texto que entram em índice, chave ou CHECK viram VARCHAR (o MySQL não indexa TEXT inteiro).
-- - Índices ficam dentro do CREATE TABLE (o MySQL não tem CREATE INDEX IF NOT EXISTS), e as colunas que o
--   PostgreSQL acrescenta por ALTER TABLE (prompts 2, 8 e 9) já entram na criação.
-- - A trilha varredura_evento é protegida por gatilhos de UPDATE e DELETE. O MySQL não tem gatilho de TRUNCATE:
--   quem não tem o privilégio DROP na tabela não consegue truncá-la (veja varredura_usuario_escrita.sql).

-- ---------------------------------------------------------------------------------------------------------------
-- Carga de remuneração (módulo dados_abertos)
-- ---------------------------------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS carga(
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  fonte VARCHAR(50) NOT NULL,
  referencia VARCHAR(50) NOT NULL,
  arquivo TEXT,
  versao_origem TEXT,
  iniciada_em TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  linhas_origem BIGINT,
  linhas_carregadas BIGINT,
  bruto_origem DECIMAL(18,2),
  bruto_carregado DECIMAL(18,2),
  liquido_origem DECIMAL(18,2),
  liquido_carregado DECIMAL(18,2),
  conciliada BOOLEAN,
  ativa BOOLEAN NOT NULL DEFAULT FALSE,
  observacao TEXT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS remuneracao(
  carga_id BIGINT NOT NULL,
  fonte VARCHAR(50) NOT NULL,
  competencia CHAR(7) NOT NULL,
  cod_orgao VARCHAR(20) NOT NULL,
  orgao TEXT,
  matricula VARCHAR(30) NOT NULL,
  chave_pessoa VARCHAR(64),
  cpf_mascarado VARCHAR(20),
  nome TEXT,
  cargo TEXT,
  funcao TEXT,
  situacao TEXT,
  remuneracao_basica DECIMAL(14,2) NOT NULL DEFAULT 0,
  beneficios DECIMAL(14,2) NOT NULL DEFAULT 0,
  valor_funcao DECIMAL(14,2) NOT NULL DEFAULT 0,
  comissao_conselheiro DECIMAL(14,2) NOT NULL DEFAULT 0,
  hora_extra DECIMAL(14,2) NOT NULL DEFAULT 0,
  verbas_eventuais DECIMAL(14,2) NOT NULL DEFAULT 0,
  verbas_judiciais DECIMAL(14,2) NOT NULL DEFAULT 0,
  descontos_a_maior DECIMAL(14,2) NOT NULL DEFAULT 0,
  licenca_premio DECIMAL(14,2) NOT NULL DEFAULT 0,
  outros_recebimentos DECIMAL(14,2) NOT NULL DEFAULT 0,
  irrf DECIMAL(14,2) NOT NULL DEFAULT 0,
  seg_social DECIMAL(14,2) NOT NULL DEFAULT 0,
  teto_redutor DECIMAL(14,2) NOT NULL DEFAULT 0,
  outros_descontos_obrigatorios DECIMAL(14,2) NOT NULL DEFAULT 0,
  pagamentos_a_maior DECIMAL(14,2) NOT NULL DEFAULT 0,
  bruto DECIMAL(14,2) NOT NULL DEFAULT 0,
  liquido DECIMAL(14,2) NOT NULL DEFAULT 0,
  CONSTRAINT fk_rem_carga FOREIGN KEY (carga_id) REFERENCES carga(id),
  INDEX ix_rem_comp_orgao (competencia, cod_orgao),
  INDEX ix_rem_matricula (matricula),
  INDEX ix_rem_pessoa (chave_pessoa, competencia),
  INDEX ix_rem_carga (carga_id),
  INDEX ix_rem_comp_bruto (competencia, bruto, matricula)  -- sem DESC: MariaDB < 10.8 não aceita; o índice é lido nos dois sentidos
) ENGINE=InnoDB;

-- Uma linha por componente diferente de zero (o PostgreSQL usa CROSS JOIN LATERAL (VALUES ...)).
-- Sem LATERAL, para rodar também no MariaDB (hospedagens compartilhadas como a Hostinger).
CREATE OR REPLACE VIEW remuneracao_item AS
SELECT competencia, cod_orgao, matricula, 'remuneracao_basica' AS componente, remuneracao_basica AS valor, 'provento' AS natureza FROM remuneracao WHERE remuneracao_basica <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'beneficios', beneficios, 'provento' FROM remuneracao WHERE beneficios <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'valor_funcao', valor_funcao, 'provento' FROM remuneracao WHERE valor_funcao <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'comissao_conselheiro', comissao_conselheiro, 'provento' FROM remuneracao WHERE comissao_conselheiro <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'hora_extra', hora_extra, 'provento' FROM remuneracao WHERE hora_extra <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'verbas_eventuais', verbas_eventuais, 'provento' FROM remuneracao WHERE verbas_eventuais <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'verbas_judiciais', verbas_judiciais, 'provento' FROM remuneracao WHERE verbas_judiciais <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'descontos_a_maior', descontos_a_maior, 'provento' FROM remuneracao WHERE descontos_a_maior <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'licenca_premio', licenca_premio, 'provento' FROM remuneracao WHERE licenca_premio <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'outros_recebimentos', outros_recebimentos, 'provento' FROM remuneracao WHERE outros_recebimentos <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'irrf', irrf, 'desconto' FROM remuneracao WHERE irrf <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'seg_social', seg_social, 'desconto' FROM remuneracao WHERE seg_social <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'teto_redutor', teto_redutor, 'desconto' FROM remuneracao WHERE teto_redutor <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'outros_descontos_obrigatorios', outros_descontos_obrigatorios, 'desconto' FROM remuneracao WHERE outros_descontos_obrigatorios <> 0
UNION ALL SELECT competencia, cod_orgao, matricula, 'pagamentos_a_maior', pagamentos_a_maior, 'desconto' FROM remuneracao WHERE pagamentos_a_maior <> 0;

CREATE TABLE IF NOT EXISTS dados_abertos_qualidade(
  carga_id BIGINT NOT NULL,
  verificacao VARCHAR(100) NOT NULL,
  descricao TEXT,
  quantidade BIGINT,
  CONSTRAINT fk_daq_carga FOREIGN KEY (carga_id) REFERENCES carga(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------------------------------------------
-- Varredura (módulo varredura): só lê remuneracao e só escreve nas tabelas varredura_*
-- ---------------------------------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS varredura_execucao(
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  iniciada_em TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  concluida_em TIMESTAMP(6) NULL,
  competencia_inicio CHAR(7) NOT NULL,
  competencia_fim CHAR(7) NOT NULL,
  regras JSON NOT NULL DEFAULT (JSON_ARRAY()),        -- [{"codigo": "Q-01", "versao": "1.0.0"}, ...]
  linhas_varridas BIGINT NOT NULL DEFAULT 0,
  ocorrencias_novas INT NOT NULL DEFAULT 0,
  ocorrencias_atualizadas INT NOT NULL DEFAULT 0,
  estado VARCHAR(20) NOT NULL DEFAULT 'em_andamento',
  erro TEXT,
  CONSTRAINT ck_vexec_estado CHECK (estado IN ('em_andamento', 'concluida', 'falhou')),
  CONSTRAINT ck_vexec_janela CHECK (competencia_inicio <= competencia_fim)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS varredura_ocorrencia(
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  chave VARCHAR(255) NOT NULL,                        -- regra + fato financeiro: chave de consolidação
  regra VARCHAR(10) NOT NULL,
  regra_versao VARCHAR(20) NOT NULL,
  execucao_id BIGINT,
  competencia_inicial CHAR(7) NOT NULL,
  competencia_final CHAR(7) NOT NULL,
  meses INT NOT NULL DEFAULT 1,
  cod_orgao VARCHAR(20),
  orgao TEXT,
  matricula VARCHAR(30),
  chave_pessoa VARCHAR(64),
  descricao TEXT NOT NULL,
  evidencia JSON NOT NULL DEFAULT (JSON_ARRAY()),     -- linhas de origem: competência, órgão, matrícula e valores
  memoria_calculo TEXT,                               -- passo a passo reproduzível
  trilhas JSON NOT NULL DEFAULT (JSON_ARRAY()),       -- códigos AUD / etapas do VIF (TEXT[] no PostgreSQL)
  valor_mensal DECIMAL(14,2),
  valor_potencial DECIMAL(14,2) NOT NULL DEFAULT 0,   -- só o que a regra calcula como possivelmente indevido
  valor_envolvido DECIMAL(14,2) NOT NULL DEFAULT 0,   -- desvio sinalizado; nunca somado ao potencial
  pontuacao DECIMAL(5,2),
  fatores_pontuacao JSON,                             -- por que a nota saiu assim
  criticidade VARCHAR(10) NOT NULL,
  modo VARCHAR(10) NOT NULL DEFAULT 'sombra',
  solucao TEXT NOT NULL,
  responsavel TEXT NOT NULL,
  prazo_triagem TIMESTAMP(6) NULL,
  prazo_decisao TIMESTAMP(6) NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'aberta',
  valor_validado DECIMAL(14,2),
  decisor TEXT,
  criada_em TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  atualizada_em TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  -- o que cada competência contribuiu {"AAAA-MM": {valor_potencial, valor_envolvido, evidencia, memoria}}
  detalhe_competencias JSON NOT NULL DEFAULT (JSON_OBJECT()),
  -- contraditório e natureza (previa = competência corrente; historica = já paga), fixada na confirmação
  prazo_manifestacao DATE,
  manifestacao TEXT,
  manifestacao_em TIMESTAMP(6) NULL,
  manifestacao_ausente BOOLEAN NOT NULL DEFAULT FALSE,
  natureza VARCHAR(10),
  CONSTRAINT uq_vocor_chave UNIQUE (chave),
  CONSTRAINT fk_vocor_execucao FOREIGN KEY (execucao_id) REFERENCES varredura_execucao(id),
  CONSTRAINT ck_vocor_meses CHECK (meses >= 1),
  CONSTRAINT ck_vocor_pontuacao CHECK (pontuacao BETWEEN 0 AND 100),
  CONSTRAINT ck_vocor_criticidade CHECK (criticidade IN ('critica', 'alta', 'media', 'baixa')),
  CONSTRAINT ck_vocor_modo CHECK (modo IN ('sombra', 'producao')),
  CONSTRAINT varredura_ocorrencia_status_check CHECK (status IN
    ('aberta', 'em_analise', 'notificado', 'confirmada', 'descartada', 'regularizada', 'superada')),
  CONSTRAINT ck_vocor_natureza CHECK (natureza IN ('previa', 'historica')),
  CONSTRAINT ck_vocor_janela CHECK (competencia_inicial <= competencia_final),
  INDEX ix_vocor_comp_crit (competencia_final, criticidade),
  INDEX ix_vocor_orgao_status (cod_orgao, status),
  INDEX ix_vocor_regra_status (regra, status),
  INDEX ix_vocor_matricula (matricula)
) ENGINE=InnoDB;

-- Trilha de auditoria: só se insere. ocorrencia_id é nulo em eventos da regra (ex.: promoção de modo).
CREATE TABLE IF NOT EXISTS varredura_evento(
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  ocorrencia_id BIGINT,
  quando TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  ator TEXT NOT NULL,
  acao VARCHAR(50) NOT NULL,
  detalhe JSON,
  CONSTRAINT fk_vevento_ocorrencia FOREIGN KEY (ocorrencia_id) REFERENCES varredura_ocorrencia(id),
  INDEX ix_vevento_ocorrencia (ocorrencia_id, quando)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS varredura_regra_estado(
  codigo VARCHAR(10) PRIMARY KEY,
  versao VARCHAR(20) NOT NULL,
  modo VARCHAR(10) NOT NULL DEFAULT 'sombra',
  confirmadas INT NOT NULL DEFAULT 0,
  descartadas INT NOT NULL DEFAULT 0,
  atualizado_em TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  CONSTRAINT ck_vregra_modo CHECK (modo IN ('sombra', 'producao'))
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------------------------------------------
-- Gatilhos da trilha (por último: algumas hospedagens exigem privilégio extra para criar gatilho)
-- ---------------------------------------------------------------------------------------------------------------

DROP TRIGGER IF EXISTS tg_varredura_evento_sem_update;
CREATE TRIGGER tg_varredura_evento_sem_update BEFORE UPDATE ON varredura_evento FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'varredura_evento é somente inserção (trilha de auditoria): UPDATE não é permitido';

DROP TRIGGER IF EXISTS tg_varredura_evento_sem_delete;
CREATE TRIGGER tg_varredura_evento_sem_delete BEFORE DELETE ON varredura_evento FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'varredura_evento é somente inserção (trilha de auditoria): DELETE não é permitido';
