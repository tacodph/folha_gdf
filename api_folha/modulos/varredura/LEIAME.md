# Módulo varredura

Varre a folha de todas as competências carregadas e produz ocorrências auditáveis de divergência: o que está diferente do esperado, quanto custa, com que evidência, a solução recomendada e o responsável pela providência. Baseado no projeto VIF-GDF (Varredura Integral da Folha).

## O que faz e o que não faz

| Faz | Não faz |
|---|---|
| Lê `remuneracao` (dados abertos) e roda 18 regras em SQL em lote | Não altera a origem: só escreve nas tabelas `varredura_*` |
| Registra cada achado como ocorrência com regra e versão, evidência, memória de cálculo, valor, solução, responsável e prazo | Não decide nada: suspensão, desconto ou cobrança são sempre decisão humana, fora do sistema |
| Separa valor **potencial** (possivelmente indevido, calculável) de valor **envolvido** (desvio sinalizado) | Não soma o mesmo fato duas vezes: sobreposição e consolidação garantem uma ocorrência por fato |
| Pontua o risco (0 a 100) e classifica; regra nova fica em **modo sombra** | Não promove regra a produção sozinho: a promoção é manual, com 20 decisões e 80% de precisão |
| Gera relatório executivo, matriz de divergências e soluções, lista por órgão, fichas e qualidade/calibração | Não mostra nome: pseudonimizado por padrão; nome só com `--identificar`, registrado na trilha |
| Registra decisões humanas com contraditório e trilha imutável | Não autentica usuários: escrita pela API desligada até existir autenticação com perfis (VIF, seção 11) |
| Usa só o que os dados abertos têm | Não cobre o que depende do SIGRH (rubrica, data de ato, jornada, óbito): veja o fim deste documento |

## Uso

```powershell
python main.py varredura criar                      # tabelas (idempotente) e estado das regras
python main.py varredura regras                     # catálogo: versão, modo, tipo de valor, criticidade, responsável
python main.py varredura executar --desde 2026-01 --ate 2026-09 [--regra B-01,B-03]
python main.py varredura estado                     # execuções e ocorrências por regra e status
python main.py varredura relatorio --competencia 2026-09 [--orgao COD] [--formato md,csv,html] [--saida pasta] [--fichas 50]
python main.py varredura relatorio --competencia 2026-09 --orgao COD --identificar --ator NOME --motivo "..."
python main.py varredura indice                     # dados/relatorios/index.html com links (o relatorio já o atualiza)
python main.py varredura vencidas [--orgao COD] [--regra B-01]          # prazos de triagem, decisão ou manifestação vencidos
python main.py varredura calibrar                   # decisões, precisão e se a regra está apta a promover
python main.py varredura promover B-01 [--ator X --motivo "..."]        # pede o código digitado
python main.py varredura rebaixar B-01 [--ator X]
python main.py varredura amostra --regra B-01 --n 30 [--semente 7]      # descartadas para reavaliar (falso negativo)
python main.py varredura teto-observado --competencia 2026-09           # valores frequentes de bruto − redutor
python main.py varredura documentar [--verificar]   # regera as tabelas deste LEIAME a partir do catalogo.toml
```

Para publicar os relatórios num servidor estático (ex.: Hostinger), envie o conteúdo de `dados/relatorios/` (com o `index.html`) para uma pasta do site **protegida por senha** no painel. Os relatórios não têm nome, mas têm matrícula e valores. As páginas levam `noindex`, para buscadores não as listarem. O índice nunca lista arquivos `_identificado` nem `fichas_identificadas/`; não envie esses arquivos.

Rodar só algumas regras (`--regra`) é útil para testar, mas a sobreposição só compara regras da mesma execução: para os números oficiais, rode todas juntas.

Rotas (com `varredura` em `FOLHA_MODULOS`), todas sem nomes:

| Rota | O que devolve |
|---|---|
| `GET /varredura/regras` | Catálogo com parâmetros e modo |
| `GET /varredura/ocorrencias?competencia=&orgao=&regra=&criticidade=&status=&limite=&pagina=` | Lista priorizada |
| `GET /varredura/ocorrencias/{id}` | Ficha (JSON) |
| `GET /varredura/ocorrencias/{id}/eventos` | Trilha da ocorrência |
| `GET /varredura/resumo?competencia=` / `GET /varredura/matriz?competencia=` | Executivo / matriz |
| `GET /varredura/relatorio?competencia=&formato=md\|html\|csv` | Arquivo gerado na hora |
| `POST /varredura/ocorrencias/{id}/decisao` e `/manifestacao` | **Escrita, desligada por padrão** (veja "Fluxo de decisão") |

## Arquivos e tabelas

| Arquivo | O que é |
|---|---|
| `catalogo.toml` | As 18 regras, com solução, responsável, trilhas, prioridade, criticidade, tipo de valor, parâmetros; e `[prazos]`, `[pontuacao]`, `[promocao]`, `[fluxo]` |
| `catalogo.py` | Carrega e valida o TOML; qualquer erro para tudo, com a lista de problemas |
| `parametros/teto.toml`, `parametros/feriados.toml` | Teto por categoria e vigência; feriados que não contam como dia útil |
| `regra.py` | Contrato: `Achado` e o protocolo `Regra` |
| `regras/` | Implementações (`qualidade`, `teto`, `variacao`, `situacao`), registradas em `regras/__init__.py` |
| `motor.py` | `varrer()`: roda, sobrepõe, consolida, pontua e grava |
| `risco.py`, `calibracao.py` | Pontuação e classe; decisões, precisão, promoção e amostra |
| `relatorio.py`, `documentacao.py` | Relatórios e fichas; tabelas geradas deste LEIAME |
| `fluxo.py` | Decisão humana: transições, contraditório, manifestação, prazos vencidos |
| `sql/varredura.sql` | DDL idempotente das tabelas |
| `../../sql/varredura_usuario_escrita.sql` | Modelo do usuário de banco de escrita (sem senha) |

| Tabela | Conteúdo |
|---|---|
| `varredura_execucao` | Uma linha por varredura: janela, regras com versão, modo, tempo e erro de cada uma |
| `varredura_ocorrencia` | Um fato por linha (`chave` = regra + fato): evidência (JSONB), memória, valores por competência (`detalhe_competencias`), nota e fatores, classe, prazos, status, decisão, manifestação |
| `varredura_evento` | Trilha de auditoria. **Só aceita inserção** (gatilho bloqueia UPDATE, DELETE e TRUNCATE) |
| `varredura_regra_estado` | Modo (sombra ou produção) e decisões contadas de cada regra |

## Como o motor funciona

1. **Trava e execução.** Uma varredura por vez em cada esquema (`pg_try_advisory_lock`). A execução é registrada em `varredura_execucao`.
2. **Leitura.** Cada regra roda numa conexão **READ ONLY**. Exceção ou versão diferente da do catálogo viram erro daquela regra, e as outras seguem.
3. **Sobreposição.** Achados de regras diferentes com o mesmo órgão, matrícula, competência e `componente` são o mesmo fato. Fica a de maior `prioridade`, e as outras viram evidência (`regra_sobreposta`), sem somar valor.
4. **Consolidação.** A mesma chave (regra + fato) vira uma ocorrência com várias competências. `detalhe_competencias` guarda a contribuição de cada mês, e tudo é recalculado a partir dele.
5. **Gravação**, numa transação por regra, com `FOR UPDATE`:
   - **Nova:** recebe solução, responsável e prazos.
   - **Aberta:** é recalculada.
   - **Com decisão humana:** só ganha competências novas.
   - **Fato que a regra não encontrou mais:** a competência sai da ocorrência; sem nenhuma competência, ela fica `superada`.
   - Cada mudança gera um evento. Reprocessar a mesma janela não muda nada: há teste de reprodutibilidade.
6. **Pontuação** (veja abaixo). Os prazos seguem a classe atual e contam da criação da ocorrência.

## Catálogo de regras

Gerado de `catalogo.toml`. Criticidade é a referência da regra; a classe de cada ocorrência vem da nota.

<!-- catalogo:inicio (gerado por: python main.py varredura documentar) -->
| Regra | Nome | Versão | O que detecta | Valor | Solução recomendada | Responsável | Prioridade | Criticidade |
|---|---|---|---|---|---|---|---:|---|
| Q-01 | Líquido diferente de bruto menos descontos | 1.0.0 | Líquido diferente de bruto menos descontos | envolvido: \|diferença\| | Reconciliar com a Folha a regra de cálculo do líquido e corrigir a origem ou o layout de extração | Folha / TI | 3 | Média |
| Q-02 | Líquido negativo ou bruto zerado em situação com pagamento | 1.0.0 | Líquido negativo, ou bruto zero ou negativo em situação com pagamento | envolvido: valor da linha (líquido ou bruto) | Verificar se é acerto, reposição ou erro de lançamento; corrigir no sistema de origem | Folha | 4 | Média |
| Q-03 | Matrícula duplicada no mesmo órgão e competência | 1.1.0 | Matrícula duplicada no mesmo órgão e competência | **potencial**: valor da linha repetida (mesma pessoa); pessoas diferentes na mesma matrícula vão como envolvido | Eliminar duplicidade ou justificar (ex.: dois cargos legítimos com mesma matrícula) | Gestão de Pessoas do órgão / TI | 6 | Alta |
| Q-04 | Inconsistência cadastral | 1.0.0 | Situação vazia, código de órgão com mais de um nome (ou o inverso), CPF fora do padrão | sem valor: sem valor | Saneamento cadastral em lote e bloqueio na origem | Gestão de Pessoas / TI | 1 | Baixa |
| B-01 | Remuneração acima do teto após o redutor | 1.0.0 | Bruto menos redutor acima do teto vigente da categoria | **potencial**: excedente × competências | Reaplicar o redutor, reclassificar componentes, recalcular competências | Folha / Central de Teto | 9 | Alta |
| B-02 | Soma dos vínculos acima do teto | 1.0.0 | Soma dos vínculos da mesma pessoa acima do teto | **potencial**: excedente | Aplicar o teto sobre a soma, após confirmar que é a mesma pessoa | Folha / Central de Teto | 8 | Alta |
| B-03 | Redutor ausente ou com variação brusca | 1.0.0 | Redutor ausente ou muito diferente em relação ao mês anterior para o mesmo vínculo | envolvido: redutor do mês anterior (ou a variação) | Revisar o cálculo do redutor na competência | Folha / Central de Teto | 6 | Média |
| L-01 | Variação atípica do bruto do vínculo | 1.0.0 | Variação do bruto do vínculo acima do limite parametrizado entre competências | envolvido: variação do bruto | Análise dirigida: confirmar ou descartar | Auditoria / Folha | 4 | Média |
| L-02 | Bruto fora do padrão do grupo comparável | 1.0.0 | Bruto fora do padrão do grupo comparável (órgão + cargo + situação) | envolvido: bruto acima de mediana + k × MAD | Análise dirigida | Auditoria / Folha | 4 | Média |
| L-03 | Crescimento atípico do total do órgão | 1.0.0 | Crescimento atípico do total do órgão | envolvido: crescimento do total do órgão | Informativo para a liderança | Auditoria | 2 | Baixa (máx. Média) |
| I-01 | Componente novo ou fora da faixa histórica do vínculo | 1.0.0 | Componente que aparece pela primeira vez para o vínculo, ou valor fora da faixa histórica dele | envolvido: valor do componente | Verificar o fato gerador e o ato que o originou | Folha / Gestão de rubricas | 5 | Média |
| I-02 | Crescimento expressivo do gasto de um componente | 1.0.0 | Crescimento expressivo do gasto total de um componente | envolvido: crescimento do total do componente | Informativo para a liderança | Folha | 2 | Baixa (máx. Média) |
| H-01 | Verba eventual ou judicial desproporcional | 1.0.0 | VERBAS JUDICIAIS, VERBAS EVENTUAIS ou DESCONTOS A MAIOR acima de múltiplo parametrizado da remuneração básica | envolvido: valor do componente | Revisar o cálculo antes do pagamento; segurar o lançamento até validar | Folha / Jurídico | 7 | Alta |
| H-02 | Valor eventual ou judicial repetido | 1.0.0 | Mesmo valor eventual ou judicial repetido em competências sucessivas | **potencial**: repetições (a primeira ocorrência não conta) | Verificar duplicidade | Folha | 8 | Alta |
| E-01 | Parcela de função sem função informada | 1.0.0 | VALOR DA FUNÇÃO ou COMISSÃO CONSELHEIRO sem função informada, ou função sem valor | **potencial**: valor da parcela (caso a); caso b sem valor, criticidade Baixa | Regularizar o ato ou cessar a parcela | Gestão de Pessoas / Folha | 6 | Média |
| E-02 | Aposentado ou pensionista com parcela de atividade | 1.0.0 | Aposentado ou pensionista com hora extra, valor de função ou comissão | **potencial**: valor da parcela | Cessar a parcela de fato gerador extinto, ou regularizar o ato | Previdência / Folha | 7 | Alta |
| J-01 | Alteração abrupta de provento de inativo | 1.0.0 | Alteração abrupta do provento de aposentado ou pensionista | envolvido: variação do bruto | Revisão do provento e do fundamento legal | Previdência | 5 | Média |
| D-01 | Pessoa com mais de um vínculo pago | 1.0.0 | Pessoa com dois ou mais vínculos pagos na competência. A compatibilidade da acumulação (cargos acumuláveis, jornada) depende do caso concreto: a regra só sinaliza. O CPF mascarado pode juntar homônimos na mesma chave_pessoa. | sem valor: sem valor | Triagem e notificação para opção ou comprovação de compatibilidade (cargos e jornada). A compatibilidade depende do caso concreto; só sinal, severidade baixa. | Gestão de Pessoas / Corregedoria | 2 | Baixa (máx. Baixa) |
<!-- catalogo:fim -->

## Pontuação, criticidade e modo sombra

Nota de 0 a 100 (`risco.py`, pesos em `[pontuacao]`):

| Fator | Cálculo | Máximo |
|---|---|---|
| base | prioridade da regra × 2,5 | 25 |
| valor | faixa do valor mensal médio (R$ 100 → 5, 1 mil → 10, 5 mil → 15, 20 mil → 20, 100 mil → 25); envolvido vale metade | 25 |
| meses | 3 por mês afetado, até 6 | 18 |
| reincidência | o vínculo já tinha outra ocorrência desta regra, gravada antes | 10 |
| outras regras | 3,5 por regra que apontou o mesmo fato, até 2 | 7 |
| confiabilidade | 15 × precisão das decisões (50% até haver 5 decisões) | 15 |

- **Classes:** Crítica ≥ 75, Alta ≥ 55, Média ≥ 35, Baixa abaixo disso.
- **Tetos de classe**, que só rebaixam:
  - regra em sombra não passa de Média;
  - `criticidade_maxima` da regra (D-01 Baixa, L-03 e I-02 Média);
  - `criticidade_maxima` do achado (E-01 b).
- **Promoção a produção:** só manual (`promover`), com 20 decisões ou mais e precisão de pelo menos 80%. Promover e rebaixar gravam evento.
- **Repontuação:** uma ocorrência aberta cuja nota ou classe mudou é repontuada (evento `repontuada`).

## Fluxo de decisão humana

> **Pré-requisito antes de uso real: autenticação com perfis (VIF, seção 11).** Hoje o `ator` é declarado por quem chama. Por isso a escrita pela API fica **desligada por padrão** (403).

| De | Para |
|---|---|
| aberta | em_analise, descartada |
| em_analise | notificado, confirmada, descartada |
| notificado | confirmada, descartada |
| confirmada | regularizada |

- **Ator, nota e evento:** toda ação exige `ator` e `nota` e grava o evento na mesma transação, com `FOR UPDATE`. Qualquer outra transição é rejeitada.
- **Contraditório:** ocorrência **histórica** de regra em `[fluxo].regras_com_contraditorio` só vai a `confirmada` depois de `notificado`. É preciso `prazo_manifestacao` e a manifestação anexada, ou a ausência registrada depois do prazo.
- **Valor validado:** só na confirmação, entre 0 e o valor potencial.
  - Valor evitado: prévias (competência corrente) confirmadas.
  - Valor recuperado: históricas regularizadas.
- **Prazos:** Crítica 1/5, Alta 3/10, Média 10/30, Baixa 22/60 dias úteis (triagem/decisão), sem fins de semana e sem as datas de `parametros/feriados.toml`.
- **Ligar a escrita, só em ambiente controlado:**
  1. Crie o usuário com `sql/varredura_usuario_escrita.sql`. A senha é definida com `\password` no psql, nunca no arquivo.
  2. No `.env`, defina `FOLHA_VARREDURA_ESCRITA=1`, `FOLHA_PG_USUARIO_ESCRITA` e `FOLHA_PG_SENHA_ESCRITA`. O usuário precisa ser diferente do de leitura.
  3. Enquanto a escrita estiver ligada, a API grava um aviso no log.

## Relatório e como ler uma ficha

`relatorio` grava em `dados/relatorios/AAAA-MM/` (fora do git):

| Arquivo | Conteúdo |
|---|---|
| `relatorio_AAAA-MM.md` e `.html` | O HTML é autossuficiente. Seções: executivo, matriz de divergências e soluções, lista do órgão (com `--orgao`), qualidade de dados e calibração, notas |
| `matriz_AAAA-MM.csv`, `ocorrencias_AAAA-MM.csv` | Ponto e vírgula, decimal com vírgula |
| `fichas/ocorrencia_<id>.json` e `.html` | As 50 de maior nota e todas as Críticas e Altas |

Na competência, cada ocorrência conta uma vez e só com o que contribuiu naquele mês. Ocorrência `superada` não entra.

A ficha tem oito partes:

1. **Identificação:** código (`chave`), regra e versão, competências, órgão, matrícula ou chave técnica da pessoa, trilhas e modo.
2. **Divergência:** o **encontrado** (descrição do achado) ao lado do **esperado** (campo `esperado` do catálogo).
3. **Evidência:** as linhas de origem (competência, órgão, matrícula, componentes e valores, sem nome), mais blocos com `tipo`:
   - `grupo_comparavel`: estatísticas do grupo;
   - `historico_do_vinculo`;
   - `regra_sobreposta`: outra regra que apontou o mesmo fato e entrou só como evidência;
   - `limitacao`: por exemplo, homônimos na `chave_pessoa`.
4. **Memória de cálculo:** uma linha por competência (`[AAAA-MM] ...`), com os números usados e o limite aplicado, para refazer a conta à mão.
5. **Impacto:** valor potencial e valor envolvido por competência, o total e o valor mensal atual.
6. **Criticidade:**
   - a classe e a nota, com cada fator e seus pontos;
   - se foi rebaixada por estar em sombra (`classe_pela_nota` mostra a classe sem o rebaixamento);
   - se foi limitada pelo teto da regra.
7. **Tratamento:** solução recomendada, responsável e prazos.
8. **Histórico e resultado:** os eventos (gerada, atualizada, decisões, manifestação), o status, o valor validado e o decisor.

## Parâmetros a validar com a Folha e a PGDF

Gerado de `catalogo.toml`, `parametros/teto.toml` e `parametros/feriados.toml`. Todo parâmetro de regra com `a_validar = true` é ponto de partida conservador, e não valor validado.

<!-- parametros:inicio (gerado por: python main.py varredura documentar) -->
| Regra | Parâmetro | Valor atual | O que é |
|---|---|---|---|
| Q-01 | `tolerancia` | 0.05 | R$ por linha aceitos como arredondamento da origem |
| Q-01 | `repeticao_minima` | 20 | quantas linhas com a mesma diferença bastam para tratá-la como valor fixo (ex.: R$ 26,33 em 2026-09) |
| Q-02 | `situacoes_sem_pagamento` | CEDIDO, DEMITIDO, AFASTADO, REQUISITADO, REQUISITADA, AFASTADO/LIC. S/ REMUN. P/ CARGO DE DIRETOR CONGLOMERADO, AFASTADO/CESSÃO DE FUNCIONÁRIOS SEM REMUNERAÇÃO, AFASTADO/LICENÇA SEM REMUNERAÇÃO PARA FUNÇÃO DE DIRETOR, AFASTADO/LICENÇA INTERESSE, AFASTADO/SUSPENSÃO CONTRATO DE TRABALHO, AFASTADO/SUSPENSÃO POR PAD, AFASTADO/FALTA NÃO ABONADA | situações (texto original) em que bruto zero é esperado |
| B-01 | `componentes_fora_do_teto` | beneficios, verbas_eventuais, licenca_premio | componentes que não entram na base do teto (indenizatórios, 13º e férias, licença-prêmio em pecúnia). Com a lista vazia, base = bruto − redutor |
| B-01 | `tolerancia` | 0.05 | R$ acima do teto aceitos como arredondamento |
| B-02 | `componentes_fora_do_teto` | beneficios, verbas_eventuais, licenca_premio | componentes que não entram na base do teto (indenizatórios, 13º e férias, licença-prêmio em pecúnia). Com a lista vazia, base = bruto − redutor |
| B-02 | `tolerancia` | 0.05 | R$ acima do teto aceitos como arredondamento |
| B-03 | `variacao_redutor` | 0.3 | variação relativa do redutor entre meses consecutivos |
| B-03 | `bruto_parecido` | 0.1 | variação máxima do bruto para considerar o mês comparável |
| L-01 | `variacao_percentual` | 0.4 | variação relativa sobre o mês anterior |
| L-01 | `piso_absoluto` | 5000.0 | variação mínima em R$ (3.000 dava ~1% das linhas; 5.000 fica nos maiores valores) |
| L-01 | `componentes_excluidos` | verbas_eventuais, licenca_premio | componentes fora da comparação (13º e férias caem em verbas eventuais; H-01, H-02 e I-01 olham esses componentes) |
| L-01 | `so_aumentos` | sim | só aumentos: redução de bruto não é pagamento a maior |
| L-02 | `k_mad` | 8.0 | múltiplo do desvio absoluto mediano (6 dava 2,8% das linhas) |
| L-02 | `grupo_minimo` | 30 | vínculos mínimos no grupo comparável |
| L-02 | `componentes_excluidos` | verbas_eventuais, licenca_premio | componentes fora da comparação (13º e férias caem em verbas eventuais; H-01, H-02 e I-01 olham esses componentes) |
| L-02 | `mad_minimo_relativo` | 0.1 | piso do MAD como fração da mediana (grupos de salário quase igual) |
| L-03 | `variacao_percentual` | 0.15 | crescimento do total sobre o mês anterior |
| L-03 | `vinculos_minimos` | 30 | órgãos menores oscilam muito e ficam de fora |
| I-01 | `k_desvio` | 6.0 | múltiplo do desvio padrão histórico do vínculo (4 dava 1,05% das linhas) |
| I-01 | `historico_minimo` | 6 | competências de histórico exigidas para a faixa |
| I-01 | `componentes` | hora_extra, valor_funcao, comissao_conselheiro, verbas_judiciais, licenca_premio, outros_recebimentos | componentes analisados. Sem verbas_eventuais: 13º e férias aparecem 'pela primeira vez' todo ano (eram 14 mil alertas por mês); H-01 e H-02 olham esse componente |
| I-01 | `piso_absoluto` | 3000.0 | valor mínimo do componente, e R$ acima da média exigidos na faixa (histórico constante tem desvio zero) |
| I-02 | `variacao_percentual` | 0.25 | crescimento do total no governo sobre o mês anterior |
| I-02 | `componentes` | remuneracao_basica, beneficios, valor_funcao, comissao_conselheiro, hora_extra, verbas_eventuais, verbas_judiciais, descontos_a_maior, licenca_premio, outros_recebimentos | componentes acompanhados |
| H-01 | `multiplo_basica` | 3.0 | vezes a remuneração básica |
| H-01 | `componentes` | verbas_judiciais, verbas_eventuais, descontos_a_maior | componentes analisados |
| H-02 | `repeticoes_minimas` | 2 | competências consecutivas com o mesmo valor |
| H-02 | `componentes` | verbas_eventuais, verbas_judiciais | componentes analisados |
| H-02 | `sequencia_maxima` | 3 | sequência mais longa é parcela continuada (ex.: decisão judicial paga todo mês), não duplicidade |
| E-01 | `funcoes_sem_funcao` | S/NIVEL FUNCAO, S/ATIVIDADE FUNCAO, SEM FUNCAO | textos de função tratados como função vazia (comparados sem acento e sem diferença de maiúsculas) |
| E-02 | `situacoes_inativas` | APOSENTADO, PENSIONISTA | categorias de situação (normalizada) tratadas como inativo |
| E-02 | `situacoes_excluidas` | OUTROS, TRABALHANDO | situações fora da regra (comparadas pela categoria normalizada) |
| E-02 | `componentes` | hora_extra, valor_funcao, comissao_conselheiro | parcelas de atividade analisadas |
| J-01 | `variacao_percentual` | 0.25 | variação do bruto entre competências consecutivas |
| J-01 | `competencias_reajuste` | (vazia) | competências AAAA-MM de reajuste geral, ignoradas |
| J-01 | `situacoes_inativas` | APOSENTADO, PENSIONISTA | categorias de situação (normalizada) tratadas como inativo; precisa valer nos dois meses |
| J-01 | `componentes_excluidos` | verbas_eventuais, licenca_premio | fora da base comparada: com verbas eventuais (13º) seriam ~15 mil alertas por mês (13% dos inativos); licença-prêmio de inativo é em geral conversão paga uma vez |
| teto | `geral` desde 2022-01 | R$ 46.366,19 | Subsídio de ministro do STF vigente em 2025-02 (Lei 14.520/2023), aplicado a toda a janela como padrão provisório. Antes de 2025-02 o subsídio era menor: cadastrar as vigências reais. (`parametros/teto.toml`; categorias por órgão: 0 definidas) |
| fluxo | `regras_com_contraditorio` | B-01, B-02, D-01, E-01, E-02, H-02, J-01, Q-03 | confirmação de ocorrência histórica exige notificação e manifestação |
| fluxo | `prazo_manifestacao_minimo_dias` | 10 | dias corridos de prazo para o servidor se manifestar |
| prazos | `feriados` | (vazia) | `parametros/feriados.toml`: calendário oficial do GDF |
| pontuação | `[pontuacao]` | ver catalogo.toml | pesos, faixas de valor e limites das classes |

38 parâmetros de regra marcados `a_validar = true`, além do teto, do fluxo, dos feriados e da pontuação.
<!-- parametros:fim -->

Decisões técnicas que também precisam de validação:

- **Prioridade e criticidade de referência:** de cada regra, e os pesos de `[pontuacao]`, são propostas da equipe técnica.
- **Teto (B-01 e B-02):**
  - R$ 46.366,19 desde 2022-01 é provisório. Os dados sugerem subteto de 90,25% (R$ 41.845,49) em parte dos órgãos, e estatais independentes (BRB, CAESB, Terracap) podem estar fora do teto.
  - B-02 soma os vínculos, mas o STF (Temas 377, 384 e 359) aplica o teto por vínculo na acumulação lícita e separa a pensão.
- **Tolerâncias e limites:** Q-01 (R$ 0,05 e 20 linhas para "valor fixo"), limites de variação de L, I, H e J, e o MAD mínimo do L-02.
- **Situações que dispensam pagamento (Q-02) e situações inativas (E-02, J-01):** a normalização só junta PENSAO, PENSÃO e PENSIONISTA. `ATIVO` e `ATIVO PERMANENTE` continuam separados.
- **Calendário de reajustes:** `J-01.competencias_reajuste` está vazio.
- **E-02:** 97% das ocorrências têm o mesmo valor de função em todos os meses carregados, o que parece parcela incorporada. Falta saber se a regra deve ignorar parcela estável.
- **"Competência corrente":** para prévia × histórica, é a última varrida. Com dados abertos, tudo já foi pago.
- **Histórico disponível:** I-01 e H-02 só enxergam o histórico carregado.

## Como acrescentar uma regra

1. **Catálogo:** `[regra.X-NN]` em `catalogo.toml`, com nome, versão `1.0.0`, grupo, trilhas, descrição, `esperado`, evidência mínima, solução, responsável, prioridade, criticidade, tipo de valor e cálculo. Cada parâmetro vai com `a_validar = true` quando não estiver validado. Rode `python main.py varredura regras` para validar.
2. **Classe:** em `regras/<grupo>.py`, com `codigo`, `versao` (igual à do catálogo) e `achados(c, competencias, parametros) -> list[Achado]`.
   - SQL em lote, tabelas qualificadas com `c.e` e valores como `%s`. Nome de componente só da lista fixa (`_componentes`).
   - Evidência sem nome e memória de cálculo reproduzível.
   - Valor **potencial** só se a regra calcula o indevido; senão, **envolvido**.
   - `componente` preenchido quando outra regra pode apontar o mesmo fato.
   - `chave_fato` estável, porque é a chave de consolidação.
3. **Registro:** acrescente a classe em `regras/__init__.py`.
4. **Testes** (`tests/`, dados sintéticos): verdadeiro positivo, falso positivo evitado, fixtures limpas sem alerta, consolidação no motor. Acrescente um caso ao gerador de ponta a ponta (`tests/fixtures/gerar_ponta_a_ponta.py`).
5. **Calibração com dados reais:** acima de 1% das linhas é falha de calibração. Ache a causa antes de cortar.
6. **Documentação:** `python main.py varredura documentar` e `python -m pytest -q`.
7. **Modo sombra:** a regra entra em sombra sozinha (`varredura_regra_estado`). Só vai para produção pelo `promover`, depois das decisões humanas.

Mudou a lógica de uma regra existente? Suba a versão no catálogo e na classe. As ocorrências abertas são recalculadas, e as decididas ficam como estão.

## O que depende do SIGRH (fora do primeiro ciclo)

Os dados abertos não trazem rubrica, data de ato, jornada, data de óbito ou desligamento, nem identificador de pessoa sem colisão. Por isso ficam para quando houver acesso ao SIGRH:

| Grupo | Por que depende do SIGRH |
|---|---|
| A | Precisa da data do ato (concessão, nomeação, exoneração) para confrontar com o pagamento |
| C | Precisa de data de óbito e de desligamento (pagamento após o fato) |
| F, G, M | Trilhas da matriz do VIF que exigem bases do SIGRH ou externas, sem equivalente nos dados abertos |
| D (restante) | Compatibilidade de acumulação exige jornada e carga horária; a D-01 só sinaliza vínculos múltiplos |
| H (restante) | Verbas eventuais e judiciais por rubrica e processo, e não só por componente agregado |
| I (restante) | Análise por rubrica individual, e não só pelos 15 componentes |
| J (restante) | Fundamento legal e data da aposentadoria ou pensão, para conferir o provento |

O identificador técnico de pessoa do SIGRH também resolveria a limitação da `chave_pessoa` (CPF mascarado + nome), que pode juntar homônimos em B-02 e D-01.

## Desempenho medido (29/11/2026)

PostgreSQL 17 local (Windows, `shared_buffers` 256 MB, `work_mem` 256 MB na sessão das regras). Janela de 2026-01 a 2026-09: 2.344.212 linhas e 18 regras.

| Regra | Antes | Depois | O que mudou |
|---|---:|---:|---|
| B-02 | 101,7 s | 8,1 s | Filtro de candidatos sem a junção com os tetos (a estimativa caía para 11 mil linhas e o planejador ordenava 2,3 milhões); linha completa só para os candidatos; só junções por hash |
| D-01 | 71,3 s | 26,1 s | Pessoas candidatas primeiro (só chaves); texto e JSON só delas. A maior parte do tempo que sobra é gravar 26 mil ocorrências com 9 meses de evidência |
| L-01 | 46,1 s | 19,3 s | Série só com números e janela com `COLLATE "C"`; texto e componentes só dos candidatos (`detalhe_vinculo`) |
| J-01 | 36,3 s | 19,3 s | Idem |
| L-02 | 19,8 s | 18,3 s | — |
| I-01 | 14,3 s | 13,1 s | — |
| demais | < 14 s | < 13 s | — |
| **total** | **351,9 s** | **157,8 s** | |

O que achamos com `EXPLAIN (ANALYZE, BUFFERS)`:
- **Collation:** ordenar 2,3 milhões de chaves de texto com a collation do banco (`Portuguese_Brazil.1252`) custava 15 s em memória. Com `COLLATE "C"`, que só agrupa e não muda o resultado, custa uma fração disso.
- **Estimativas baixas:** o planejador estimava os candidatos em centenas, quando eram dezenas de milhares, e escolhia laço aninhado. Na L-01 em 9 meses isso dava 6 minutos. `Leitura.lote()` (`SET LOCAL enable_nestloop = off`) vale só dentro da transação de cada regra, que o motor desfaz em seguida.
- **Índices:** nenhum índice novo foi preciso, e a tabela `remuneracao` não foi tocada.

Memória:
- O pico do processo Python é de 2,05 GB, porque a D-01 monta 212 mil achados com a lista de vínculos antes de consolidar.
- O PostgreSQL gravou 2,1 GB em arquivos temporários (eram 4,7 GB), em agregações de 2,3 milhões de grupos.
- Se a janela crescer muito (2022 a 2026, 57 meses), rodar por blocos de meses mantém o pico baixo, porque a consolidação junta as competências entre execuções.

**Reprodutibilidade:** duas execuções seguidas da janela completa dão 0 novas e 0 atualizadas. Isso exigiu três correções:
- achados ordenados por conteúdo antes da consolidação, porque linhas repetidas empatam no SQL;
- desempate pela linha inteira no `DISTINCT ON` da B-02;
- reincidência que não conta ocorrências da mesma execução.

**Números reais de 2026-09** (ocorrências que tocam a competência; valor só do mês):

| Regra | Ocorrências | Valor potencial | Valor envolvido |
|---|---:|---:|---:|
| E-02 | 2.685 | R$ 8.606.114,53 | — |
| B-02 | 965 | R$ 8.317.767,98 | — |
| B-01 | 751 | R$ 8.090.457,78 | — |
| E-01 | 1.946 | R$ 2.596.717,48 | — |
| H-02 | 536 | R$ 943.036,37 | — |
| Q-03 | 12 | R$ 12.346,29 | R$ 9.488,54 |
| I-01 | 2.424 | — | R$ 66.219.324,10 |
| I-02 | 2 | — | R$ 26.922.607,48 |
| L-01 | 1.828 | — | R$ 25.161.649,57 |
| J-01 | 1.300 | — | R$ 24.929.741,10 |
| L-02 | 1.261 | — | R$ 5.719.085,62 |
| H-01 | 252 | — | R$ 4.712.151,02 |
| Q-01 | 6 | — | R$ 1.786.640,97 |
| B-03 | 78 | — | R$ 257.237,96 |
| L-03 | 1 | — | R$ 139.106,15 |
| Q-02 | 120 | — | R$ 90.896,44 |
| D-01 | 23.911 | — | — |
| Q-04 | 5 | — | — |
| **Total** | **38.083** | **R$ 28.566.440,43** | **R$ 155.947.928,95** |

Folha de 2026-09: R$ 3,70 bilhões brutos e 264.105 vínculos. Nenhuma ocorrência é Crítica ou Alta, porque todas as regras estão em sombra; 3.402 teriam Alta pela nota.

**Calibração feita nos prompts 5 e 6:** regra acima de 1% das linhas foi tratada como falha. A causa foi investigada antes do corte:

| Regra | Primeira versão | Causa | Ajuste |
|---|---|---|---|
| L-01 | 6,4% | 13º e férias (verbas eventuais) | base sem verbas eventuais e licença-prêmio, só aumentos, piso de R$ 5.000 |
| I-01 | 8% | verbas eventuais "pela primeira vez" todo ano | sem verbas eventuais, mínimo de R$ 3.000, k = 6 |
| L-02 | 2,8% | grupos de salário quase igual (postos militares) | MAD mínimo de 10% da mediana, k = 8 |
| H-02 | 1,7% | verba judicial igual todo mês (parcela continuada) | sequência de no máximo 3 meses |
| J-01 | 13% dos inativos | 13º em verbas eventuais | base sem verbas eventuais e licença-prêmio |

A D-01 (9% das linhas) ficou assim de propósito: é a lista de triagem, sem valor e Baixa; o recorte para análise é o destaque, com 3 vínculos ou mais.

## Testes

```powershell
python -m pytest -q                           # sem PostgreSQL: testes puros
$env:FOLHA_PG_TESTE=1; python -m pytest -q    # com PostgreSQL, em esquemas temporários (nunca no vifgdf)
python tests/fixtures/gerar_ponta_a_ponta.py  # regera as fixtures de ponta a ponta (2026-03 a 2026-09)
```

O teste de ponta a ponta carrega as fixtures pela carga real, roda as 18 regras, gera o relatório e confere:
- que toda regra dispara e que o caso `limpo` não aparece;
- que o potencial é exatamente o dos fatos esperados, cada um uma vez;
- a sobreposição, as fichas e o total do relatório.

O de reprodutibilidade roda duas vezes a mesma janela e compara ocorrências e relatório, que só mudam na data de geração e no número da execução.
