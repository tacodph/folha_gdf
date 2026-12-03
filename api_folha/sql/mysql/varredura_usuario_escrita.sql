-- Usuário de banco para as rotas de ESCRITA da varredura (decisões humanas), versão MySQL 8.
-- Tradução de sql/varredura_usuario_escrita.sql. Rode como administrador, depois de vifgdf_criar_tabelas.sql:
--   mysql -u root -p < varredura_usuario_escrita.sql
-- Só pode gravar nas tabelas varredura_*; lê varredura_* e nada mais.
-- Exige um administrador do servidor (CREATE USER e GRANT). Em hospedagem compartilhada (ex.: Hostinger) isso não
-- roda: crie o usuário no hPanel. O hPanel não restringe por coluna, então lá o usuário terá mais acesso que este.
-- Os GRANTs usam o banco "vifgdf": troque pelo nome real do banco se for outro.
--
-- A senha NÃO vai neste arquivo. O usuário nasce bloqueado; para liberar, rode à mão no cliente mysql:
--   ALTER USER 'vifgdf_varredura_escrita'@'localhost' IDENTIFIED BY '<senha>' ACCOUNT UNLOCK;
-- e copie a senha para FOLHA_PG_SENHA_ESCRITA no .env.
--
-- Host: 'localhost' aceita só conexões da própria máquina. Se a API rodar em outro servidor, troque pelo
-- endereço dela (ex.: 'vifgdf_varredura_escrita'@'10.0.0.5') nas linhas abaixo.
--
-- Diferenças em relação ao PostgreSQL: não há CONNECT nem USAGE ON SCHEMA, e o AUTO_INCREMENT dispensa o
-- privilégio de sequência. A trilha (varredura_evento) só aceita INSERT pelos gatilhos de UPDATE e DELETE;
-- TRUNCATE fica impedido porque o usuário não recebe DROP.

CREATE USER IF NOT EXISTS 'vifgdf_varredura_escrita'@'localhost' ACCOUNT LOCK;

GRANT SELECT ON vifgdf.varredura_ocorrencia TO 'vifgdf_varredura_escrita'@'localhost';
GRANT SELECT ON vifgdf.varredura_evento TO 'vifgdf_varredura_escrita'@'localhost';
GRANT SELECT ON vifgdf.varredura_execucao TO 'vifgdf_varredura_escrita'@'localhost';
GRANT SELECT ON vifgdf.varredura_regra_estado TO 'vifgdf_varredura_escrita'@'localhost';
GRANT UPDATE (status, decisor, valor_validado, natureza, prazo_manifestacao, manifestacao, manifestacao_em,
              manifestacao_ausente, atualizada_em) ON vifgdf.varredura_ocorrencia TO 'vifgdf_varredura_escrita'@'localhost';
GRANT INSERT ON vifgdf.varredura_evento TO 'vifgdf_varredura_escrita'@'localhost';
