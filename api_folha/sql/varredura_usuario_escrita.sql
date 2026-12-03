-- Usuário de banco para as rotas de ESCRITA da varredura (decisões humanas). Rode como dono do esquema (psql).
-- Só pode gravar nas tabelas varredura_*; lê varredura_* e nada mais. A senha NÃO vai neste arquivo:
-- defina com \password vifgdf_varredura_escrita no psql e copie para FOLHA_PG_SENHA_ESCRITA no .env.
-- A trilha (varredura_evento) só aceita INSERT: o gatilho do esquema bloqueia UPDATE, DELETE e TRUNCATE.

CREATE ROLE vifgdf_varredura_escrita LOGIN;
GRANT CONNECT ON DATABASE vifgdf TO vifgdf_varredura_escrita;
GRANT USAGE ON SCHEMA vifgdf TO vifgdf_varredura_escrita;
GRANT SELECT ON vifgdf.varredura_ocorrencia, vifgdf.varredura_evento, vifgdf.varredura_execucao,
                vifgdf.varredura_regra_estado TO vifgdf_varredura_escrita;
GRANT UPDATE (status, decisor, valor_validado, natureza, prazo_manifestacao, manifestacao, manifestacao_em,
              manifestacao_ausente, atualizada_em) ON vifgdf.varredura_ocorrencia TO vifgdf_varredura_escrita;
GRANT INSERT ON vifgdf.varredura_evento TO vifgdf_varredura_escrita;
GRANT USAGE ON SEQUENCE vifgdf.varredura_evento_id_seq TO vifgdf_varredura_escrita;
