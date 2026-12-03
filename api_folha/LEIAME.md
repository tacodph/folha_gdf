# API da Folha do GDF

API de leitura da folha de pagamento do GDF, organizada em **núcleo** (código geral) e **módulos** (uma pasta por fonte ou função). Primeira fonte: o CSV público "Remuneração dos Servidores" do Portal de Dados Abertos (jan/2022 em diante).

## Estrutura

```
api_folha/
  main.py                 ponto de entrada único (CLI e API)
  nucleo/                 código geral, usado por todos os módulos
    config.py             configuração por variáveis de ambiente
    modelo.py             modelo canônico (tabelas carga e remuneracao, visão remuneracao_item)
    postgres.py           conexão PostgreSQL, DDL do esquema e sessão de leitura da API
    banco.py              conexão DuckDB (só para carga local e testes)
    modulos.py            contrato Modulo + carregador
    aplicacao.py          monta a API FastAPI com as rotas dos módulos ativos
    dependencias.py       conexão PostgreSQL somente leitura por requisição
    util.py               números no formato BR, competência, chave de pessoa
  modulos/
    dados_abertos/        conector do CSV de dados.df.gov.br (baixar, carregar, conciliar, qualidade)
    consulta/             API de consulta (não sabe de onde vieram os dados)
    sigrh/                esqueleto do conector SIGRH (desligado, aguardando acesso)
    varredura/            varredura VIF: 18 regras, ocorrências auditáveis, relatório e fluxo de decisão (ver modulos/varredura/LEIAME.md)
  tests/                  testes com CSV sintético no mesmo formato do real
```

Regras da organização:

- Módulo depende só do `nucleo`, nunca de outro módulo.
- Cada módulo declara, no seu `__init__.py`, um `MODULO = Modulo(...)` com: tabelas próprias (`esquema`), rotas HTTP (`rotas` + `prefixo`) e comandos de linha de comando (`comandos`).
- Os módulos ativos na API são definidos por `FOLHA_MODULOS` (padrão `dados_abertos,consulta,varredura`). Os comandos de qualquer módulo rodam mesmo se ele estiver desligado na API.
- Para criar um módulo novo: copiar a pasta `modulos/sigrh`, trocar o nome e preencher o `MODULO`.

## Instalação (Windows, PowerShell)

```powershell
cd "D:\ProjetosSandro\Fazenda GDF\api\folha_pagamento\api_folha"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest -q                          # 55 passed, 69 skipped (PostgreSQL e API ficam ignorados)
$env:FOLHA_PG_TESTE=1; python -m pytest -q   # 124 passed, num esquema temporário
```

## Uso

```powershell
python main.py modulos                                   # lista os módulos
python main.py dados_abertos recursos                    # competências disponíveis no portal
python main.py dados_abertos sincronizar --desde 2026-01 # baixa e carrega o que mudou
python main.py dados_abertos cargas                      # histórico de cargas
python main.py api                                       # abre http://127.0.0.1:8000/docs
python main.py varredura executar --desde 2026-01 --ate 2026-09   # varredura VIF (ver modulos/varredura/LEIAME.md)
python main.py varredura relatorio --competencia 2026-09          # relatório em dados
elatorios6-09```

O módulo `varredura` está ligado na API por padrão (rotas `/varredura/...`, só leitura); para desligá-lo, tire-o de `FOLHA_MODULOS` no `.env`. As rotas de escrita (decisões) têm uma segunda trava, `FOLHA_VARREDURA_ESCRITA=1`, e só devem ser ligadas depois de existir autenticação com perfis.

Para carregar todo o histórico: `python main.py dados_abertos sincronizar` (cerca de 57 arquivos). Os CSVs ficam em `dados\brutos\`.

A API lê só do PostgreSQL e exige `FOLHA_DESTINO=postgres`; com `duckdb` ela se recusa a subir. O destino DuckDB (`dados\folha.duckdb`) continua valendo para carga local de teste.

## Banco de dados: PostgreSQL, banco vifgdf, esquema vifgdf

A carga pode gravar direto no PostgreSQL. Copie `.env.exemplo` para `.env` (o `.env` não vai para o git) e preencha:

```
FOLHA_DESTINO=postgres
FOLHA_PG_HOST=...          FOLHA_PG_PORTA=5432
FOLHA_PG_BANCO=vifgdf      FOLHA_PG_ESQUEMA=vifgdf
FOLHA_PG_USUARIO=...       FOLHA_PG_SENHA=...
```

```powershell
pip install -r requirements.txt                       # inclui psycopg
python main.py dados_abertos pg-testar                # confere conexão, esquema e permissões, sem gravar
python main.py dados_abertos pg-criar                 # cria esquema e tabelas (idempotente)
python main.py dados_abertos sincronizar --desde 2026-01 --destino postgres
python main.py dados_abertos carregar --arquivo "C:\\caminho\\arquivo.csv" --competencia 2026-09 --destino postgres
python main.py dados_abertos pg-cargas
python main.py dados_abertos mysql-exportar --desde 2026-01 --ate 2026-09   # .sql.gz por competência para MySQL/MariaDB (ver hostinger_comandos.md)
# carga direto num servidor só com MySQL (ex.: Hostinger), sem pip: python3 carga_mysql.py sincronizar (ver hostinger_comandos.md)
```

Tabelas criadas no esquema `vifgdf`: `carga` (uma linha por arquivo, com os totais da origem e do banco), `remuneracao` (uma linha por vínculo e competência, as mesmas colunas de `nucleo/modelo.py`), `dados_abertos_qualidade` e a visão `remuneracao_item` (um componente por linha).

Como a carga funciona: o CSV vai por `COPY` para uma tabela temporária, é convertido (vírgula decimal, textos sem espaços, `chave_pessoa`) e inserido em `remuneracao`, tudo em uma transação. Se linhas, bruto e líquido não baterem com o arquivo, ou se MÊS/ANO não forem a competência informada, nada fica em `remuneracao` (só o registro da tentativa em `carga`). Recarregar a mesma competência substitui a carga anterior. Número fora do formato brasileiro interrompe a carga com a coluna e exemplos.

Permissões mínimas do usuário: `CREATE` no banco (ou o DBA cria o esquema antes) e `CREATE`/`USAGE` no esquema.

### Leitura pela API

- Uma conexão `psycopg` por requisição, em transação `READ ONLY`, com `search_path` no esquema configurado; no SQL as tabelas também vão qualificadas com o esquema. Sem pool: o uso é interno e de baixo volume, e abrir conexão em rede local custa poucos ms. Se o volume crescer, troque por `psycopg_pool` em `nucleo/dependencias.py` (único ponto).
- Valores monetários (`NUMERIC`) saem no JSON como **número** (float), em todas as rotas.
- Na inicialização a API confere se `carga`, `remuneracao` e `dados_abertos_qualidade` existem no esquema. Se faltar algo (ou o banco estiver fora do ar), as rotas de dados respondem **503** com "rode: python main.py dados_abertos pg-criar", e a checagem se repete a cada requisição até o esquema existir.
- Filtros de texto (`orgao`, `cargo`, `nome`, `situacao`, `funcao`) ignoram maiúsculas e acentos.

Tempos medidos (28/11/2026, PostgreSQL 17 local no Windows, 9 competências reais, 2,34 milhões de linhas, mediana de 5 chamadas pela API):

| Rota | Tempo | Onde vai o tempo |
|---|---|---|
| `GET /orgaos` | ~340 ms | ~140 ms abrindo a conexão, ~170 ms de agregação da competência |
| `GET /remuneracoes?cargo=professor&limite=100` | ~900 ms | `COUNT` com `LIKE '%...%'` varre a competência inteira (índice B-tree não ajuda) |
| `GET /pessoas/{chave}/vinculos` | ~150 ms | quase tudo é a abertura da conexão (a consulta usa `ix_rem_pessoa`) |

Índice acrescentado: `ix_rem_comp_bruto (competencia, bruto DESC, matricula)`, que leva a lista sem filtro de ~320 para ~150 ms. Dois ganhos ficam para quando o volume pedir: um pool de conexões (`psycopg_pool`, economiza os ~140 ms por requisição, que no Windows o PostgreSQL gasta criando um processo por conexão) e índice trigrama (`pg_trgm`, exige `CREATE EXTENSION`) para os filtros de texto.

Testes no PostgreSQL (opcionais): `FOLHA_PG_TESTE=1` com as variáveis `FOLHA_PG_*` apontando para um banco descartável. Os testes criam e removem um esquema temporário próprio e não tocam no `vifgdf`: o `conftest.py` força `FOLHA_DESTINO=duckdb` e um esquema fictício nos testes de carga, mesmo que o `.env` diga `postgres` (antes isso não acontecia, e os testes gravavam as fixtures no `vifgdf`).

## Endpoints

| Rota | O que devolve |
|---|---|
| `GET /saude`, `GET /modulos` | Estado e módulos ativos |
| `GET /competencias` | Competências carregadas com vínculos, pessoas, órgãos, bruto e líquido |
| `GET /orgaos?competencia=` | Totais por órgão |
| `GET /remuneracoes?competencia=&cod_orgao=&orgao=&cargo=&nome=&situacao=&bruto_min=&ordem=&limite=&pagina=` | Lista paginada com filtros |
| `GET /remuneracoes/{competencia}/{cod_orgao}/{matricula}` | "Explique este contracheque": composição e variação contra o mês anterior |
| `GET /servidores/{matricula}/historico` | Série mensal da matrícula |
| `GET /pessoas/{chave_pessoa}/vinculos` | Todos os vínculos da mesma pessoa no mês (base para teto e acumulação) |
| `GET /dados-abertos/cargas` | Cargas com conciliação |
| `GET /dados-abertos/qualidade` | Verificações de qualidade por competência |

Sem `competencia`, as rotas usam a última carregada.

## Como a carga é controlada

1. O cabeçalho é validado: coluna nova ou faltando faz a carga parar com erro claro (editar `leitor.MAPA`).
2. O arquivo é somado linha a linha em Python (contagem, bruto e líquido) e comparado com o que entrou no banco. Se não bater, ou se MÊS/ANO das linhas não for a competência do arquivo, a carga é descartada e só a tentativa fica registrada.
3. Uma recarga da mesma competência (o portal reprocessa arquivos) substitui a anterior.
4. Verificações de qualidade gravadas por carga: bruto diferente da soma dos proventos, líquido diferente de bruto menos descontos, líquido negativo, matrícula duplicada e CPF ausente.

## Limites dos dados abertos

- CPF vem mascarado (`***123456**`). A `chave_pessoa` combina CPF mascarado e nome para cruzar vínculos; pode haver colisões raras (homônimos com o mesmo trecho de CPF).
- Os valores vêm agrupados (15 componentes), sem rubrica. Rubricas só virão do SIGRH.
- A classificação de cada componente como provento ou desconto (`nucleo/modelo.py`) foi deduzida das linhas de amostra. A verificação de qualidade vai mostrar, com os dados reais, se alguma classificação está errada.
- Cerca de 2 meses de atraso em relação à folha.

## Varredura da folha (módulo `varredura`)

Primeiro ciclo do VIF-GDF sobre os dados abertos:
- **Regras e ocorrências:** 18 regras (qualidade, teto, variação, componentes, verbas eventuais e judiciais, função e situação, vínculos), todas em modo sombra. Cada ocorrência tem evidência, memória de cálculo, valor potencial ou envolvido, solução, responsável, prazo e nota de risco.
- **Relatório:** executivo, matriz de divergências e soluções, por órgão, fichas, qualidade e calibração.
- **Decisão humana:** com contraditório, em trilha só de inserção.

O módulo só lê `remuneracao` e só escreve nas tabelas `varredura_*`. Detalhes, catálogo, parâmetros a validar e o que depende do SIGRH estão em `modulos/varredura/LEIAME.md`.

## Próximos módulos sugeridos

- `sigrh`: o conector real, quando houver acesso. Destrava os grupos do VIF que dependem de rubrica, data de ato, jornada e óbito.
- Autenticação com perfis (VIF, seção 11): pré-requisito para ligar as rotas de escrita da varredura.
