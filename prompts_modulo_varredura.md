# Prompts para criar o módulo `varredura` (relatório de divergências, custo, evidência, solução e responsável)

Base: projeto VIF-GDF (seções 5 a 10), CSVs reais de remuneração (jan a set/2026) e a API modular já criada em `api_folha/`.

## Como usar

1. Abra o Claude Code na pasta `api_folha/`.
2. Salve o **Prompt 0** como `api_folha/CLAUDE.md`. Ele vale para todas as sessões seguintes, então você não precisa colá-lo de novo.
3. Configure o banco: copie `.env.exemplo` para `.env`, preencha host, usuário e senha, e rode `python main.py dados_abertos pg-testar` (veja "Banco de dados" abaixo). A senha fica só no `.env`, nunca nos prompts.
4. Cole o **Prompt 0B** (leitura da API em PostgreSQL) e depois os prompts **1 a 10 na ordem**, um por sessão ou conversa. Cada um termina com testes, e só vale passar ao próximo com `python -m pytest -q` verde.
5. Entre um prompt e outro, rode `python main.py varredura ...` com os dados reais para conferir se a saída faz sentido. O prompt 7 (calibração) depende disso.

## Banco de dados: PostgreSQL, banco `vifgdf`, esquema `vifgdf`

Tudo que o módulo usa fica no banco **vifgdf**, esquema **vifgdf**. A carga do CSV já grava lá (`--destino postgres`, ou `FOLHA_DESTINO=postgres` no `.env`), e o módulo `varredura` cria as tabelas dele no mesmo esquema.

| Item | Valor |
|---|---|
| Banco / esquema | `vifgdf` / `vifgdf` (configuráveis por `FOLHA_PG_BANCO` e `FOLHA_PG_ESQUEMA`) |
| Conexão | `FOLHA_PG_HOST`, `FOLHA_PG_PORTA`, `FOLHA_PG_USUARIO`, `FOLHA_PG_SENHA`, `FOLHA_PG_SSLMODE` no arquivo `.env` (fora do git) |
| Tabelas da carga | `vifgdf.carga` (uma linha por arquivo carregado, com conciliação), `vifgdf.remuneracao` (uma linha por vínculo e competência), `vifgdf.dados_abertos_qualidade` |
| Visão | `vifgdf.remuneracao_item`: um componente por linha (provento ou desconto), usada pelas regras e pelo "explique este contracheque" |
| Tabelas do módulo (prompt 1) | `vifgdf.varredura_execucao`, `varredura_ocorrencia`, `varredura_evento`, `varredura_regra_estado` |
| Permissões mínimas do usuário | `CREATE` no banco (para criar o esquema, ou o DBA cria antes) e `CREATE`/`USAGE` no esquema. Para o usuário que só lê relatórios: `SELECT` nas tabelas. |

Carregar os CSVs (de dentro de `api_folha/`):

```powershell
python main.py dados_abertos pg-testar          # confere conexão, esquema e permissões, sem gravar nada
python main.py dados_abertos pg-criar           # cria esquema e tabelas (também acontece na 1ª carga)
python main.py dados_abertos sincronizar --desde 2026-01 --destino postgres
python main.py dados_abertos pg-cargas          # histórico de cargas com conciliação
```

A carga usa `COPY` para o PostgreSQL e roda numa transação por arquivo. Se o total de linhas, o bruto ou o líquido carregados não bater com o arquivo, nada fica gravado em `remuneracao`: só o registro da tentativa em `carga`. Recarregar uma competência substitui a anterior.

## O que os dados abertos permitem e o que não permitem

Perfil que fiz do CSV de **set/2026** (264.117 linhas, 117 órgãos, 238.815 pessoas), que orienta o que cada prompt pede:

| Achado nos dados reais | Consequência para o módulo |
|---|---|
| `BRUTO` é exatamente a soma dos 10 componentes de provento, em todas as linhas | A classificação provento/desconto em `nucleo/modelo.py` está certa para proventos. A verificação de bruto serve de controle de carga. |
| `LÍQUIDO` difere de `BRUTO` menos descontos em **2.420 linhas** (0,9%) em set/2026. Em 91 delas a diferença é exatamente `VERBAS EVENTUAIS` (entram no bruto e não no líquido). Em jan/2026 são ~2.600 linhas com diferença líquida somada de cerca de R$ 8,3 milhões. | Regra Q-01 de conciliação interna, e uma pergunta para a Folha: o que explica a diferença? |
| 31 linhas com líquido negativo, 131 com bruto zero ou negativo, 12 matrículas duplicadas no mesmo órgão | Regras de qualidade Q-02 e Q-03 |
| 2.172 linhas com bruto acima de R$ 46.366,19 e 3.024 com `TETO REDUTOR`. O bruto menos o redutor se repete em poucos valores (R$ 41.845,49 em 422 linhas, R$ 41.766,85 e R$ 44.785,49), o que sugere mais de um teto em uso. | Regras do grupo B com **teto parametrizado por vigência e categoria**. Não fixar um valor no código. |
| 23.918 pessoas com mais de um vínculo (1.303 com três ou mais). O CPF vem mascarado, então a identificação é por `chave_pessoa` (CPF mascarado + nome). | Soma de vínculos para teto e sinal de acumulação, com alerta de colisão por homônimos |
| Pelo menos 12 variantes de `SITUAÇÃO` (listei as 12 mais frequentes), incluindo `PENSAO`/`PENSÃO` (acento diferente) e 387 linhas vazias | Normalização de situação antes de qualquer regra |
| Os valores vêm em 15 componentes, **sem rubrica, sem data de ato, sem jornada, sem data de óbito ou desligamento** | Não dá para fazer só com dados abertos: grupos A (data do ato), C (óbito), D completo (jornada), F, G e M. Ficam no catálogo como "aguardando SIGRH". |

## Catálogo das regras do primeiro ciclo

"Valor potencial" é o valor possivelmente indevido que a regra consegue calcular. Quando a regra só sinaliza um desvio, o valor vai em "valor envolvido" e não entra na soma do potencial (para não inflar o resultado).

| Regra | Trilhas VIF/AUD | O que detecta | Evidência | Solução recomendada | Responsável | Valor |
|---|---|---|---|---|---|---|
| **Q-01** | Etapa 3 do VIF (qualidade) | Líquido diferente de bruto menos descontos | Linha da competência, componentes, diferença | Reconciliar com a Folha a regra de cálculo do líquido e corrigir a origem ou o layout de extração | Folha / TI | envolvido: \|diferença\| |
| **Q-02** | Etapa 3 / AUD-088 | Líquido negativo, ou bruto zero ou negativo em situação com pagamento | Linha, situação | Verificar se é acerto, reposição ou erro de lançamento; corrigir no sistema de origem | Folha | envolvido |
| **Q-03** | AUD-079..088 | Matrícula duplicada no mesmo órgão e competência | As linhas duplicadas | Eliminar duplicidade ou justificar (ex.: dois cargos legítimos com mesma matrícula) | Gestão de Pessoas do órgão / TI | potencial: valor da linha repetida |
| **Q-04** | AUD-084, AUD-088 | Situação vazia, código de órgão com mais de um nome (ou o inverso), CPF fora do padrão | Linhas e variantes encontradas | Saneamento cadastral em lote e bloqueio na origem | Gestão de Pessoas / TI | sem valor |
| **B-01** | AUD-011, AUD-017 | Bruto menos redutor acima do teto vigente da categoria | Composição por componente, teto aplicado, excedente | Reaplicar o redutor, reclassificar componentes, recalcular competências | Folha / Central de Teto | potencial: excedente × competências |
| **B-02** | AUD-014 | Soma dos vínculos da mesma pessoa acima do teto | Vínculos, valores e soma | Aplicar o teto sobre a soma, após confirmar que é a mesma pessoa | Folha / Central de Teto | potencial: excedente |
| **B-03** | AUD-016..018 | Redutor ausente ou muito diferente em relação ao mês anterior para o mesmo vínculo | Série do redutor | Revisar o cálculo do redutor na competência | Folha / Central de Teto | envolvido |
| **L-01** | AUD-089, AUD-092 | Variação do bruto do vínculo acima do limite parametrizado entre competências | Série individual | Análise dirigida: confirmar ou descartar | Auditoria / Folha | envolvido |
| **L-02** | AUD-093 | Bruto fora do padrão do grupo comparável (órgão + cargo + situação) | Distribuição do grupo, posição do vínculo | Análise dirigida | Auditoria / Folha | envolvido |
| **L-03** | AUD-094 | Crescimento atípico do total do órgão | Série do órgão | Informativo para a liderança | Auditoria | envolvido |
| **I-01** | AUD-064, AUD-069 | Componente que aparece pela primeira vez para o vínculo, ou valor fora da faixa histórica dele | Série do componente | Verificar o fato gerador e o ato que o originou | Folha / Gestão de rubricas | envolvido |
| **I-02** | AUD-072 | Crescimento expressivo do gasto total de um componente | Série do componente | Informativo para a liderança | Folha | envolvido |
| **H-01** | AUD-056, AUD-063 | `VERBAS JUDICIAIS`, `VERBAS EVENTUAIS` ou `DESCONTOS A MAIOR` acima de múltiplo parametrizado da remuneração básica | Valores e memória de cálculo | Revisar o cálculo antes do pagamento; segurar o lançamento até validar | Folha / Jurídico | envolvido |
| **H-02** | AUD-060 | Mesmo valor eventual ou judicial repetido em competências sucessivas | Série | Verificar duplicidade | Folha | potencial: repetições |
| **E-01** | AUD-031, AUD-086 | `VALOR DA FUNÇÃO` ou `COMISSÃO CONSELHEIRO` sem função informada, ou função sem valor | Linha | Regularizar o ato ou cessar a parcela | Gestão de Pessoas / Folha | potencial: valor da parcela |
| **E-02** | AUD-005, AUD-076 | Aposentado ou pensionista com hora extra, valor de função ou comissão | Linha, situação | Cessar a parcela de fato gerador extinto, ou regularizar o ato | Previdência / Folha | potencial: valor da parcela |
| **J-01** | AUD-075 | Alteração abrupta do provento de aposentado ou pensionista | Série | Revisão do provento e do fundamento legal | Previdência | envolvido |
| **D-01** | AUD-008 | Pessoa com dois ou mais vínculos pagos na competência | Vínculos | Triagem: confirmar que é acumulação lícita (jornada e cargos). Só sinal, severidade baixa. | Gestão de Pessoas / Corregedoria | sem valor |

Fora do primeiro ciclo (dependem do SIGRH ou de bases externas): grupos A, C, F, G e M, e o restante de D, H, I e J.

---

## Prompt 0: contexto fixo (salvar como `api_folha/CLAUDE.md`)

````text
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
````

---

## Prompt 0B: migrar a leitura da API (módulo `consulta`) para o PostgreSQL vifgdf

````text
Hoje a carga já grava no PostgreSQL (esquema vifgdf), mas `modulos/consulta/` e `nucleo/dependencias.py` ainda leem do DuckDB. Migre a leitura para o PostgreSQL.

1. `nucleo/dependencias.py`: a dependência `conexao` passa a abrir uma conexão `psycopg` (via `nucleo.postgres.conectar`) por requisição, com `search_path` no esquema configurado. Use um pool simples (`psycopg_pool`, se preferir, adicionando a dependência ao `requirements.txt`) ou uma conexão por requisição se o volume for baixo; explique a escolha. Transação somente leitura (`SET TRANSACTION READ ONLY`).
2. `modulos/consulta/consultas.py`: reescreva o SQL em PostgreSQL. Trocas necessárias: `any_value(x)` por `max(x)`; `SELECT * EXCLUDE (carga_id)` por lista explícita de colunas; `strip_accents(upper(x)) LIKE ...` por `translate(upper(x), 'ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ', 'AAAAAEEEEIIIIOOOOOUUUUCN') LIKE ...` (as colunas de texto são de nomes e cargos em maiúsculas; o filtro deve ignorar acento); `?` por `%s`; `DECIMAL` devolvido como `Decimal` deve virar `float` ou string no JSON (decida e seja consistente); `ROUND(AVG(x), 2)` com cast `::numeric`. Todas as tabelas qualificadas com o esquema configurado.
3. Cada rota continua com o mesmo caminho e o mesmo formato de resposta. `GET /dados-abertos/cargas` e `/qualidade` passam a ler `vifgdf.carga` e `vifgdf.dados_abertos_qualidade`.
4. `nucleo/aplicacao.py`: na inicialização, em vez de criar o arquivo DuckDB, confira o esquema (`SELECT 1 FROM information_schema.tables ...`) e, se faltar, responda 503 nas rotas com a mensagem "rode: python main.py dados_abertos pg-criar".
5. Mantenha o destino DuckDB funcionando para a carga (útil para teste local), mas a API passa a depender de `FOLHA_DESTINO=postgres`. Se estiver em duckdb, a API deve avisar na inicialização e falhar com mensagem clara, não ficar meio funcional.
6. Reescreva `tests/test_api.py` para rodar contra um esquema temporário no PostgreSQL (`FOLHA_PG_TESTE=1`), carregando as fixtures com `carga_pg`. Os mesmos casos de hoje (competências, órgãos, filtros e paginação, explique contracheque, histórico, vínculos da pessoa, rotas de cargas e qualidade) devem passar sem mudar as asserções.
7. Meça o tempo de `GET /orgaos`, `GET /remuneracoes?cargo=...&limite=100` e `GET /pessoas/{chave}/vinculos` com 6 competências reais carregadas (cerca de 1,6 milhão de linhas) e crie os índices que faltarem (já existem em competência+órgão, matrícula, pessoa+competência). Informe os tempos.
8. Atualize o `LEIAME.md`.
````

---

## Prompt 1: esqueleto do módulo, modelo de dados e catálogo de regras

````text
Crie o módulo `modulos/varredura/` seguindo o contrato de `nucleo/modulos.py` (variável `MODULO = Modulo(...)`, prefixo `/varredura`, comandos de linha de comando). Ainda não implemente regras de detecção; esta etapa entrega a base.

1. Tabelas no banco `vifgdf`, esquema `vifgdf` (PostgreSQL; DDL em `modulos/varredura/sql/varredura.sql` com o nome do esquema vindo da configuração, executado por `python main.py varredura criar` e também na primeira execução; idempotente com `CREATE TABLE IF NOT EXISTS`). Use `BIGSERIAL` nas chaves, `NUMERIC(14,2)` nos valores, `TIMESTAMPTZ` nas datas e `JSONB` na evidência e nos fatores da nota. Índices em (competencia_final, criticidade), (cod_orgao, status), (regra, status) e (matricula). `varredura_evento` não permite UPDATE nem DELETE (crie um gatilho que levante erro). As tabelas:
   - `varredura_execucao`: id, iniciada_em, concluida_em, competencia_inicio, competencia_fim, regras (lista com versões), linhas_varridas, ocorrencias_novas, ocorrencias_atualizadas, estado ('em_andamento','concluida','falhou'), erro.
   - `varredura_ocorrencia`: id, chave (única: regra + fato; é a chave de consolidação), regra, regra_versao, execucao_id, competencia_inicial, competencia_final, meses (inteiro), cod_orgao, orgao, matricula, chave_pessoa, descricao, evidencia (JSON: lista de linhas de origem com competência, órgão, matrícula e valores), memoria_calculo (texto passo a passo), trilhas (lista de códigos AUD), valor_mensal, valor_potencial, valor_envolvido, pontuacao, criticidade, modo ('sombra' ou 'producao'), solucao, responsavel, prazo_triagem, prazo_decisao, status ('aberta','em_analise','notificado','confirmada','descartada','regularizada'), valor_validado, decisor, criada_em, atualizada_em.
   - `varredura_evento`: id, ocorrencia_id, quando, ator, acao, detalhe (trilha de auditoria; só se insere).
   - `varredura_regra_estado`: codigo, versao, modo ('sombra' ou 'producao'), confirmadas, descartadas, atualizado_em.
2. Catálogo de regras em `modulos/varredura/catalogo.toml` (use `tomllib`, que é da biblioteca padrão do Python 3.13). Uma tabela por regra com: código, nome, versão, grupo, trilhas AUD, descrição, evidência_minima, solucao_padrao, responsavel, prioridade, criticidade_padrao, parâmetros (valores padrão, cada um com `a_validar`), tipo_de_valor ('potencial','envolvido' ou 'nenhum'). Preencha com as regras Q-01 a Q-04, B-01 a B-03, L-01 a L-03, I-01, I-02, H-01, H-02, E-01, E-02, J-01 e D-01 conforme a tabela de catálogo abaixo. Solução, responsável e trilhas devem ser exatamente os da tabela.
3. `catalogo.py`: carrega e valida o TOML (campos obrigatórios, códigos únicos, tipo de valor válido). Falha com mensagem clara se faltar algo.
4. Comandos: `python main.py varredura regras` (lista o catálogo com versão e modo) e `python main.py varredura estado` (resumo de execuções e ocorrências).
5. Rotas somente leitura: `GET /varredura/regras`. A conexão vem de `nucleo/postgres.py`; o módulo nunca escreve em `vifgdf.remuneracao`.
6. Testes (com `FOLHA_PG_TESTE=1`, esquema temporário): catálogo válido, catálogo inválido falha, tabelas criadas, gatilho impede UPDATE e DELETE em eventos, rota de regras.

Catálogo (cole aqui a tabela "Catálogo das regras do primeiro ciclo" do documento prompts_modulo_varredura.md).
````

---

## Prompt 2: contrato de regra e motor de varredura

````text
Implemente o motor em `modulos/varredura/motor.py` e o contrato em `modulos/varredura/regra.py`.

Contrato: uma regra é uma classe com `codigo`, `versao` e um método `achados(conexao, competencias, parametros)` que devolve uma lista de `Achado`: chave_fato (identifica o fato financeiro: ex. "matricula|orgao|componente"), competencia, cod_orgao, matricula, chave_pessoa, descricao, evidencia (lista de dicts com as linhas de origem e valores), memoria_calculo (texto), valor_potencial ou valor_envolvido, trilhas (lista de AUD). As regras consultam o PostgreSQL (esquema vifgdf) em SQL em lote e nunca fazem INSERT, UPDATE ou DELETE em `remuneracao`.

Motor (cada varredura grava numa única transação por regra e janela):
1. `varrer(competencia_inicio, competencia_fim, regras=None)` roda as regras ativas, registra uma linha em `varredura_execucao` e devolve o resumo.
2. **Consolidação**: achados com a mesma `chave` (regra + chave_fato) viram uma única ocorrência com várias competências. `meses` é o número de competências distintas, `valor_potencial` soma sem repetir competência, e trilhas sobrepostas são unidas. Se duas regras distintas apontam para o mesmo fato financeiro (mesma matrícula, órgão e competência e mesmo componente), a de maior prioridade vira a principal e a outra entra como evidência, sem somar o valor duas vezes. Escreva um teste exatamente para isso.
3. **Idempotência**: rodar duas vezes a mesma janela não duplica ocorrências. Ocorrência já em análise, confirmada, descartada ou regularizada não é sobrescrita (só ganha novas competências na evidência, com evento na trilha). Ocorrência `aberta` é atualizada.
4. Cada ocorrência recebe solução, responsável e prazos copiados do catálogo (`solucao_padrao`, `responsavel`) na criação, e um evento "gerada" com a versão da regra.
5. Regra que lança exceção não derruba as outras: a execução registra o erro da regra e segue.
6. Comando: `python main.py varredura executar --desde AAAA-MM --ate AAAA-MM [--regra Q-01]`. Imprime, por regra, ocorrências geradas, valor potencial e valor envolvido, e o tempo.
7. Desempenho: uma varredura de 6 competências (cerca de 1,6 milhão de linhas) com as regras de qualidade deve levar poucos segundos. Meça e informe.

Testes com dados sintéticos pequenos: consolidação, idempotência, não sobrescrever decisão humana, erro isolado por regra.

Implemente também a regra Q-03 (matrícula duplicada) como primeira regra real, para validar o motor ponta a ponta.
````

---

## Prompt 3: regras de qualidade e cadastro (Q-01, Q-02, Q-04)

````text
Implemente as regras Q-01, Q-02 e Q-04 do catálogo em `modulos/varredura/regras/qualidade.py`, cada uma com seus parâmetros em `catalogo.toml`.

Q-01 (líquido diferente de bruto menos descontos): para cada linha, esperado = bruto − (irrf + seg_social + teto_redutor + outros_descontos_obrigatorios + pagamentos_a_maior). Diferença com tolerância parametrizada (padrão R$ 0,05). A evidência mostra todos os componentes. Além do achado por linha, classifique a causa provável na memória de cálculo: (a) diferença igual a `verbas_eventuais`; (b) diferença igual a `outros_descontos_obrigatorios`; (c) diferença múltipla de um mesmo valor fixo repetido em muitas linhas; (d) outra. Agrupe as linhas da mesma causa e mesma competência numa ocorrência-resumo, com amostra de até 20 linhas na evidência e a contagem total. Motivo: em set/2026 são cerca de 2.400 linhas, 1.500 delas com diferença múltipla de R$ 26,33, e isso deve virar poucos achados legíveis, não 2.400 linhas de ruído.

Q-02: líquido negativo, ou bruto zero ou negativo, em situação que normalmente recebe (ativo, aposentado, pensionista). Situações de afastamento sem pagamento ficam fora (liste quais no TOML como parâmetro).

Q-04: (a) situação vazia; (b) um `cod_orgao` com mais de um nome, ou um nome com mais de um código; (c) `cpf_mascarado` fora do padrão `***dddddd**`; (d) variantes da mesma situação (ex.: `PENSAO` e `PENSÃO`). Para (d), produza uma sugestão de tabela de normalização em vez de ocorrência por linha.

Crie `nucleo/normalizacao.py` (ou `modulos/varredura/normalizacao.py` se preferir manter local) com `normalizar_situacao()` e use nas outras regras. Mapeie `PENSAO`, `PENSÃO` e `PENSIONISTA` para a mesma categoria, mantendo o texto original na evidência.

Rode contra os dados reais carregados (`python main.py varredura executar --desde 2026-09 --ate 2026-09`) e mostre: quantas ocorrências por regra, valor envolvido total e três exemplos de ficha. Depois liste o que ficou duvidoso para eu levar à Folha.
````

---

## Prompt 4: regras de teto (B-01, B-02, B-03)

````text
Implemente B-01, B-02 e B-03 em `modulos/varredura/regras/teto.py`.

Parâmetros em `modulos/varredura/parametros/teto.toml`, versionado e com vigência: lista de tetos com `valor`, `categoria` (ex.: 'geral'), `vigencia_inicio`, `vigencia_fim` e `a_validar = true`. Use como padrão provisório R$ 46.366,19 desde 2022-01 e deixe claro no arquivo que **o teto aplicável no DF deve ser confirmado com a Folha e a PGDF** (nos dados reais, o bruto menos o redutor se repete em R$ 41.845,49, R$ 41.766,85 e R$ 44.785,49, o que sugere tetos ou subtetos diferentes por categoria). Inclua um comando `python main.py varredura teto-observado --competencia AAAA-MM` que lista os valores mais frequentes de (bruto − teto_redutor) entre as linhas com redutor, com contagem, para ajudar a descobrir o teto real por categoria.

B-01: por vínculo, (bruto − teto_redutor) maior que o teto vigente da categoria + tolerância. Valor potencial = excedente × competências consecutivas. Memória de cálculo: bruto, redutor, teto usado, excedente.

B-02: por `chave_pessoa` e competência, soma de (bruto − teto_redutor) dos vínculos acima do teto, quando a pessoa tem 2 ou mais vínculos. Exclua os casos já cobertos por B-01 no mesmo vínculo (consolidação). A evidência lista todos os vínculos. Registre a limitação de identificação (CPF mascarado + nome) e anote na ocorrência os vínculos cujo órgão é diferente, porque são os de maior risco de homônimo.

B-03: para o mesmo vínculo, `teto_redutor` zerado quando estava positivo no mês anterior com bruto parecido, ou variação do redutor acima de percentual parametrizado (padrão 30%).

Casos de teste sintéticos: abaixo do teto, acima com redutor suficiente, acima sem redutor, duas matrículas somando acima do teto, redutor que some, e mudança de vigência do teto no meio da janela.

Rode com os dados reais de 2026-09 e mostre os números por regra e o valor potencial. Alerte se B-01 e B-02 somarem o mesmo fato.
````

---

## Prompt 5: regras de variação e de componentes (L-01 a L-03, I-01, I-02, H-01, H-02)

````text
Implemente em `modulos/varredura/regras/variacao.py` as regras L-01, L-02, L-03, I-01, I-02, H-01 e H-02. Todas são desvios estatísticos ou de histórico: usam `valor_envolvido`, não `valor_potencial`, e nunca decidem nada.

Pré-requisito: uma visão ou tabela temporária com a competência anterior de cada vínculo (`cod_orgao` + `matricula`), calculada com função de janela do PostgreSQL (`LAG`), para evitar junções repetidas. Compare só competências consecutivas; se faltar um mês, não compare com o anterior distante.

L-01: variação percentual do bruto em relação ao mês anterior acima do limite (padrão 40%) e variação absoluta acima de piso (padrão R$ 3.000), para não alertar sobre salários pequenos.

L-02: bruto do vínculo acima de `mediana + k × MAD` do grupo (use `percentile_cont(0.5) WITHIN GROUP (ORDER BY ...)`) comparável (órgão + cargo + situação normalizada), com grupo de no mínimo 30 vínculos e k padrão 6. Registre o tamanho do grupo e as estatísticas na evidência.

L-03: crescimento do total de um órgão acima de limite (padrão 15%) em relação ao mês anterior, quando o número de vínculos não explica a variação. Ocorrência informativa, criticidade máxima Média.

I-01: um componente (`hora_extra`, `valor_funcao`, `verbas_eventuais` etc.) que aparece pela primeira vez na vida do vínculo (considerando só as competências carregadas), ou valor acima de `média histórica + k × desvio` do próprio vínculo (exigir pelo menos 6 competências de histórico).

I-02: crescimento do total de um componente, no governo todo, acima do limite (padrão 25%) de um mês para o outro.

H-01: `verbas_judiciais`, `verbas_eventuais` ou `descontos_a_maior` acima de N vezes `remuneracao_basica` (padrão 3).

H-02: mesmo valor (igual até o centavo) em `verbas_eventuais` ou `verbas_judiciais` em 2 ou mais competências consecutivas para o mesmo vínculo. Potencial = valor das repetições (a primeira ocorrência não conta).

Importante: parâmetros todos em `catalogo.toml` com `a_validar = true`. Saída esperada: número razoável de ocorrências. Se uma regra gerar mais de 1% das linhas, trate como falha de calibração: reduza o escopo (ex.: só os maiores valores) e explique. Mostre as contagens reais por regra para 2026-08 e 2026-09 e liste as três regras mais ruidosas.
````

---

## Prompt 6: regras de situação, função e vínculos (E-01, E-02, J-01, D-01)

````text
Implemente E-01, E-02, J-01 e D-01 em `modulos/varredura/regras/situacao.py`.

E-01: (a) `valor_funcao` ou `comissao_conselheiro` maior que zero com `funcao` vazia; (b) `funcao` preenchida com `valor_funcao` zero e sem outra explicação (apenas informativo, severidade Baixa). Valor potencial só no caso (a): o valor da parcela por competência.

E-02: situação normalizada aposentado ou pensionista com `hora_extra`, `valor_funcao` ou `comissao_conselheiro` maiores que zero. Valor potencial = soma dessas parcelas por competência. Exclua categorias parametrizadas (ex.: situações 'OUTROS', 'TRABALHANDO') e registre na memória de cálculo qual situação original foi encontrada. Esta regra pode gerar falso positivo por cadastro de situação errado, então nasce em modo sombra e o responsável sugerido é Previdência / Folha.

J-01: aposentado ou pensionista com variação do bruto acima do limite (padrão 25%) entre competências consecutivas, ignorando meses de reajuste geral (parâmetro: lista de competências de reajuste, padrão vazia, a validar). Valor envolvido apenas.

D-01: pessoa (`chave_pessoa`) com 2 ou mais vínculos pagos na mesma competência. Evidência: vínculos, órgãos, cargos e valores. Sem valor. Criticidade máxima Baixa, porque acumulação é lícita em vários casos e os dados abertos não trazem jornada. A solução é "triagem e notificação para opção ou comprovação de compatibilidade", e o texto da regra deve citar que a compatibilidade depende do caso concreto. Agrupe pessoas com três ou mais vínculos em destaque. Registre que o CPF mascarado pode juntar homônimos.

Para cada regra, testes sintéticos de verdadeiro positivo, falso positivo evitado e consolidação. Rode com os dados reais de 2026-09 e traga contagens e três exemplos de ficha por regra, sem nomes.
````

---

## Prompt 7: pontuação, criticidade, modo sombra e calibração

````text
Implemente `modulos/varredura/risco.py` e `modulos/varredura/calibracao.py`, e ligue-os ao motor.

Pontuação de 0 a 100 por ocorrência, somando (pesos em `catalogo.toml`, ajustáveis): base da regra (prioridade no catálogo), faixa de valor potencial (ou envolvido, com peso menor), número de meses afetados (máx. 6), reincidência (mesmo vínculo e regra em ocorrência anterior), evidência de mais de uma regra, e confiabilidade histórica da regra (taxa de confirmação, quando já houver decisões). Classes: Crítica ≥ 75, Alta ≥ 55, Média ≥ 35, Baixa abaixo disso. Guarde os fatores que compuseram a nota em `varredura_ocorrencia` (JSON), para a ficha mostrar por que a nota saiu assim.

Modo sombra: regra em sombra nunca gera Crítica ou Alta (rebaixa para Média e registra a classe original). Passa a 'producao' só com pelo menos 20 decisões humanas e precisão (confirmadas ÷ decididas) ≥ 80%, medida em `varredura_regra_estado`. Comando `python main.py varredura calibrar` mostra, por regra: ocorrências geradas, confirmadas, descartadas, em aberto, precisão e se está apta a promover. A promoção é sempre manual: `python main.py varredura promover <REGRA>` (pede confirmação digitada) e `rebaixar <REGRA>`. Registre cada mudança em evento.

Amostragem de controle: comando `python main.py varredura amostra --regra X --n 30` sorteia ocorrências descartadas para um auditor reavaliar (detecção de falso negativo), com semente fixa opcional.

Critérios de aceite: testes de pontuação (dados de entrada fixos geram nota e classe esperadas), de rebaixamento por modo sombra e de promoção e rebaixamento manuais.
````

---

## Prompt 8: relatório de divergências (custo, evidência, solução e responsável)

````text
Implemente o relatório em `modulos/varredura/relatorio.py`, com saídas em Markdown, CSV e HTML (HTML autossuficiente, sem recursos externos, que abre com duplo clique no Windows).

Comando: `python main.py varredura relatorio --competencia AAAA-MM [--orgao COD] [--formato md,csv,html] [--saida pasta]`. Saída padrão em `dados/relatorios/AAAA-MM/`.

1. **Relatório executivo (mensal)**: folha analisada (R$ bruto e líquido), vínculos varridos, regras executadas e em que modo, ocorrências por criticidade, valor potencial, valor envolvido, valor validado, valor evitado e recuperado, 10 órgãos de maior exposição, 10 regras de maior impacto, evolução em relação às últimas 6 competências, e uma seção "Decisões que exigem a liderança" com as ocorrências Críticas e Altas.
2. **Matriz de divergências e soluções** (o centro do pedido): uma linha por regra com ocorrências, quantidade de vínculos, valor potencial, valor envolvido, **evidência típica** (um exemplo resumido), **solução recomendada**, **responsável**, prazo de triagem e de decisão. Ordenada por valor potencial. Valores em R$ no formato brasileiro.
3. **Relatório por órgão**: lista priorizada de ocorrências do órgão (status, responsável, prazo, valor), sem nomes.
4. **Ficha da ocorrência** (uma por ocorrência, em HTML e JSON): identificação (código, regra e versão, competência, órgão, matrícula ou chave técnica), divergência (o encontrado e o esperado), evidência (linhas de origem com competência, componentes e valores), memória de cálculo passo a passo reproduzível, impacto (valor mensal, meses, potencial, envolvido), criticidade com os fatores da nota, solução recomendada, responsável e prazo, histórico de decisões, resultado.
5. **Relatório de qualidade de dados e calibração**: resultados de Q-01 a Q-04 e a tabela de precisão por regra do prompt 7.

Regras de apresentação: nunca somar valor potencial de ocorrências consolidadas duas vezes; mostrar "valor potencial" e "valor envolvido" em colunas separadas e explicar a diferença numa nota de rodapé; rodapé com a data da geração, versão das regras e aviso de que o relatório é planejamento técnico sujeito à validação humana. Nomes de servidores só aparecem com a opção `--identificar` e com registro em evento (quem pediu e quando).

Rotas: `GET /varredura/ocorrencias` (filtros: competência, órgão, regra, criticidade, status, paginação), `GET /varredura/ocorrencias/{id}` (ficha), `GET /varredura/resumo?competencia=`, `GET /varredura/matriz?competencia=`, `GET /varredura/relatorio?competencia=&formato=` (devolve o arquivo gerado).

Testes: conteúdo da matriz bate com o banco; consolidação não duplica valor; ausência de nome no padrão; formatação monetária brasileira. Gere um exemplo real para 2026-09 (com os dados já carregados) e mostre o início do Markdown.
````

---

## Prompt 9: fluxo de tratamento, contraditório e trilha de auditoria

````text
Implemente o fluxo de decisão humana em `modulos/varredura/fluxo.py` e rotas de escrita em `modulos/varredura/rotas.py`.

Estados e transições (rejeite qualquer outra): aberta → em_analise ou descartada; em_analise → notificado, confirmada ou descartada; notificado → confirmada ou descartada; confirmada → regularizada. Regras:
- Toda transição exige `ator` (agente público responsável) e `nota`, e grava um evento (somente inserção, sem UPDATE ou DELETE em eventos).
- **Contraditório**: ocorrência de tipo histórico que afete direito do servidor (reposição, suspensão de parcela, cessação) só pode ir a `confirmada` passando por `notificado`, com `prazo_manifestacao` registrado e manifestação (texto) anexada ou ausência registrada depois do prazo.
- `valor_validado` na confirmação: entre 0 e o valor potencial. Só ele entra nos indicadores de valor evitado ou recuperado. Valor evitado = ocorrência da competência corrente (prévia) confirmada; valor recuperado = histórica regularizada.
- Prazos por criticidade (do VIF): Crítica (preventiva) triagem em 1 dia útil e decisão antes do fechamento; Alta triagem 3 dias úteis e decisão 10; Média 10 e 30; Baixa lote mensal e 60. Calcule dia útil ignorando fins de semana (feriados em arquivo de parâmetros, vazio por padrão). Comando `python main.py varredura vencidas` lista as ocorrências com prazo vencido.
- Nenhum endpoint ou comando decide suspensão, desconto ou cobrança. O módulo só registra a decisão tomada por humano.

Rotas: `POST /varredura/ocorrencias/{id}/decisao` (corpo: status, ator, nota, valor_validado opcional, prazo_manifestacao opcional) e `GET /varredura/ocorrencias/{id}/eventos`. Como a API hoje não tem autenticação, **bloqueie as rotas de escrita por padrão** e só habilite com `FOLHA_VARREDURA_ESCRITA=1`, com aviso no log; deixe registrado no `LEIAME.md` que a autenticação com perfis (VIF seção 11) é pré-requisito antes de uso real. As rotas de escrita usam uma conexão de escrita própria, com um usuário de banco separado do usuário de leitura (variáveis `FOLHA_PG_USUARIO_ESCRITA` e `FOLHA_PG_SENHA_ESCRITA` no `.env`, com permissão só nas tabelas `varredura_*`). Registre a transição e o evento na mesma transação e use `SELECT ... FOR UPDATE` na ocorrência para evitar duas decisões simultâneas.

Testes: transições válidas e inválidas, contraditório obrigatório, valor_validado fora da faixa, trilha de eventos imutável, rota de escrita desligada por padrão.
````

---

## Prompt 10: desempenho, testes de ponta a ponta e documentação

````text
Feche o módulo `varredura`.

1. Teste de ponta a ponta: carregue as fixtures de `tests/fixtures/` (estenda-as com casos que disparem cada regra do catálogo e um caso limpo), execute a varredura, gere o relatório e verifique matriz, fichas, totais e que o valor potencial total não duplica fatos.
2. Desempenho com dados reais no banco vifgdf: rode a varredura das competências 2026-01 a 2026-09 (cerca de 2,4 milhões de linhas). Meça tempo por regra e memória. Se alguma regra passar de 30 segundos, otimize (índices no PostgreSQL, `EXPLAIN (ANALYZE, BUFFERS)` para achar o gargalo, tabelas temporárias, evitar `SELECT *`). Registre os tempos no `LEIAME.md` do módulo.
3. Reprodutibilidade: rodar duas vezes a mesma janela gera as mesmas ocorrências e o mesmo relatório (exceto data de geração). Teste isso.
4. Documentação em `modulos/varredura/LEIAME.md`: o que o módulo faz e não faz, catálogo de regras (gerado a partir do TOML, não digitado), parâmetros a validar com a Folha e a PGDF (teto por categoria, tolerâncias, limites de variação, situações que dispensam pagamento, calendário de reajustes), como acrescentar uma regra nova (checklist: classe, catálogo, testes, entra em sombra), como ler uma ficha, e a lista do que depende do SIGRH (grupos A, C, F, G, M e o restante de D, H, I, J).
5. Atualize o `LEIAME.md` principal e `python main.py modulos` para listar o módulo, e acrescente `varredura` ao padrão de `FOLHA_MODULOS` apenas se eu confirmar.
6. Entregue ao final: resumo do que foi construído, resultado dos testes, tempos medidos, os números reais de 2026-09 por regra (ocorrências, potencial, envolvido) e a lista priorizada de perguntas para a Folha e a PGDF.
````

---

## Perguntas para levar à Folha e à PGDF (os prompts deixam como parâmetros a validar)

1. Qual é o teto aplicável e para quais categorias? Os dados sugerem mais de um valor em uso.
2. Por que o líquido difere do bruto menos descontos em ~0,9% das linhas? Existe um desconto ou crédito fixo (R$ 26,33) que o layout de extração não traz?
3. `VERBAS EVENTUAIS` entram no bruto e às vezes ficam de fora do líquido: é pagamento em outra folha?
4. Quais situações recebem pagamento normalmente (para Q-02) e quais podem ter parcela de função ou hora extra (para E-02)?
5. Quais competências tiveram reajuste geral (para J-01)?
6. A identificação por CPF mascarado + nome é suficiente para as regras de teto e acumulação, ou o SIGRH pode fornecer um identificador técnico de pessoa?
7. O que o Jurídico entende por prazo prescricional e boa-fé para as ocorrências históricas (afeta o que vira "reposição")?

## Limites

- Os números do perfil vêm de uma leitura direta do CSV de set/2026 (e de jan/2026 para a diferença de líquido), sem passar pelo módulo de carga. Podem mudar quando você carregar tudo.
- Os limites de cada regra (40%, 3 vezes, 25% etc.) são pontos de partida conservadores, não parâmetros validados. É para isso que existe o modo sombra.
- O catálogo e as soluções seguem a matriz do VIF; a leitura jurídica delas (reposição ao erário, prescrição, acumulação) precisa da PGDF.
