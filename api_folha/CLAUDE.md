# Projeto: API da folha do GDF, módulo `varredura`

Você trabalha em `api_folha/`, uma API Python (FastAPI) sobre **PostgreSQL** (banco `vifgdf`, esquema `vifgdf`) organizada em `nucleo/` (código geral) e `modulos/<nome>/` (um módulo por pasta). Leia `LEIAME.md`, `nucleo/modelo.py`, `nucleo/postgres.py`, `nucleo/config.py`, `nucleo/modulos.py`, `modulos/dados_abertos/` e `modulos/consulta/` antes de escrever código, e siga o mesmo estilo (português, tipos, funções pequenas, sem dependências novas sem necessidade).

## Objetivo do módulo
Varrer a folha de todas as competências carregadas e produzir um relatório de divergências: o que está diferente do esperado, quanto custa e com que evidência, com a solução recomendada e o responsável pela providência para cada tipo de divergência. Baseado no documento "Projeto de Varredura Integral da Folha de Pagamento (VIF-GDF)".

## Princípios inegociáveis (do VIF)
1. Somente leitura sobre a tabela `remuneracao`: o módulo nunca altera dados de origem.
2. Todo achado é uma ocorrência auditável: regra e versão, competência, evidência (linhas de origem), memória de cálculo reproduzível, valor, solução e responsável.
3. Um mesmo fato financeiro gera uma única ocorrência principal. Trilhas sobrepostas entram como evidência, para não somar o valor duas vezes.
4. Validação humana antes de qualquer medida (suspensão, desconto, cobrança). Nenhum código decide sozinho. Antes de confirmar efeito sobre direito do servidor, exigir notificação e prazo de manifestação (contraditório).
5. Toda regra nova entra em **modo sombra** (executa e registra, mas nunca gera alerta Crítico ou Alto) até ter precisão validada.
6. Relatórios saem pseudonimizados por padrão (matrícula e `chave_pessoa`, sem nome). Nome só em perfil autorizado.
7. Valor potencial só soma o que a regra consegue calcular como possivelmente indevido. O que é só desvio vai em valor envolvido, separado.

## Banco de dados
- PostgreSQL, banco `vifgdf`, esquema `vifgdf`. Conexão por `nucleo/postgres.py` (`conectar(cfg)`), configurada em `.env` (`FOLHA_PG_HOST`, `FOLHA_PG_PORTA`, `FOLHA_PG_BANCO`, `FOLHA_PG_ESQUEMA`, `FOLHA_PG_USUARIO`, `FOLHA_PG_SENHA`, `FOLHA_PG_SSLMODE`). Nunca escreva senha em código, teste ou documentação.
- Sempre qualifique tabelas com o esquema vindo da configuração (`identificador(cfg.pg_esquema)`), nunca monte SQL com texto livre. Valores entram como parâmetros (`%s`).
- Escreva SQL do PostgreSQL (CTEs, funções de janela, `percentile_cont`, `jsonb`, `date_trunc`). O código legado do módulo `consulta` ainda usa DuckDB: o Prompt 0B migra.
- DDL idempotente (`CREATE ... IF NOT EXISTS`), tipos `NUMERIC(14,2)` para dinheiro, `TIMESTAMPTZ` para datas e `JSONB` para evidência.
- Cargas e varreduras gravam em transação. Regra de leitura: o módulo só lê `remuneracao` e só escreve nas tabelas `varredura_*`.
- Testes de PostgreSQL rodam com `FOLHA_PG_TESTE=1` num banco descartável, criando e removendo um esquema temporário (veja `tests/test_postgres.py`). Nunca apague nem altere o esquema `vifgdf` em teste.

## Dados reais (set/2026): o que existe e o que não existe
- Tabela `vifgdf.remuneracao` (uma linha por vínculo e competência): `competencia`, `cod_orgao`, `orgao`, `matricula`, `chave_pessoa`, `cpf_mascarado`, `nome`, `cargo`, `funcao`, `situacao`, 15 componentes decimais (`remuneracao_basica`, `beneficios`, `valor_funcao`, `comissao_conselheiro`, `hora_extra`, `verbas_eventuais`, `verbas_judiciais`, `descontos_a_maior`, `licenca_premio`, `outros_recebimentos`, `irrf`, `seg_social`, `teto_redutor`, `outros_descontos_obrigatorios`, `pagamentos_a_maior`), `bruto`, `liquido`.
- Cerca de 264 mil linhas por competência, 117 órgãos, 57 competências (2022-01 a 2026-09). A varredura precisa ser eficiente: use SQL do PostgreSQL em lote, não laços em Python por linha.
- `bruto` = soma dos 10 componentes de provento. `liquido` deveria ser bruto menos os 5 descontos, mas difere em cerca de 0,9% das linhas.
- Não existem: rubrica, data de ato, jornada, data de óbito ou desligamento. Não crie regras que dependam disso.
- CPF vem mascarado. `chave_pessoa` = hash de CPF mascarado + nome: pode haver colisão entre homônimos. Regras que cruzam vínculos devem registrar essa limitação na evidência.
- `situacao` tem variantes (`PENSAO`/`PENSÃO`, `ATIVO PERMANENTE`, `TRABALHANDO`, vazia). Normalize antes de usar.
- O teto remuneratório varia por categoria e vigência. Nunca fixar valor no código: parâmetro em arquivo de configuração versionado, marcado "a validar com Folha e PGDF".

## Convenções de entrega
- Cada prompt entrega código, testes (pytest, com dados sintéticos pequenos) e atualiza `LEIAME.md` do módulo.
- Rode `python -m pytest -q` e mostre o resultado antes de dizer que terminou.
- Não faça commit sem eu pedir. Não instale dependências fora de `requirements.txt` sem avisar.
- Se uma decisão de negócio não estiver clara (limite, múltiplo, teto), crie o parâmetro com valor padrão conservador, marque como `a_validar = true` e liste no final da resposta.
