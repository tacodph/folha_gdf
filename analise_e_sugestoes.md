# Análise dos documentos e sugestões: API da folha do GDF

Data: 28/11/2026

## 1. O que foi analisado

| Documento | Do que se trata |
|---|---|
| `Projeto Análise de Folha.pdf` (PACIF-GDF, 26 p.) | Projeto-base de uma plataforma de auditoria contínua da folha, desacoplada do SIGRH, com 110 trilhas (AUD-001 a AUD-110), arquitetura, LGPD, POC, fases e modelo de negócio (inclusive contrato de eficiência da Lei 14.133/2021). |
| `Projeto de Varredura Integral... VIF-GDF.docx` | Detalhamento operacional do PACIF: três varreduras (histórica, preventiva, pós-folha), método em 8 etapas, matriz divergência × solução, ficha da ocorrência, SLAs, cronograma de 26 semanas. Já traz uma revisão crítica do PACIF. |
| `Parecer AGU sobre PDI em Órgãos Públicos.pdf` | Parecer 00002/2023/CP-CT&I/PGF/AGU sobre acordo de parceria para PD&I (Lei 10.973/2004, Decreto 9.283/2018), com minutas padrão. Não trata de folha: serve como possível caminho jurídico de contratação/parceria. |
| `vif_gdf_piloto.zip` | Piloto em Python puro (SQLite + `http.server` + HTML). Base sintética, 5 regras (R-A, R-B, R-D, R-G, R-H), consolidação, pontuação, modo sombra, fluxo de decisão com contraditório e exportação CSV. |

Executei o piloto com a semente padrão: 600 matrículas, 3.600 registros, 129 ocorrências em 14 ms, todas em "Média" ou "Baixa" porque as regras começam em modo sombra (comportamento correto pelo desenho).

## 2. Leitura geral

Os documentos são consistentes e maduros no que diz respeito a governança: leitura somente, validação humana, contraditório, versionamento de regras, consolidação de trilhas sobrepostas, LGPD. O VIF já corrige as principais lacunas do PACIF.

O ponto fraco não é o desenho, é o **caminho crítico de acesso aos dados**. Tudo depende de:

1. acesso de leitura ao SIGRH (XGEN/COBOL sobre Informix 11.5, segundo o PACIF), que exige autorização formal da SEEC/SUTIC;
2. bases externas (óbitos, SIAPE, eSocial/RAIS), que exigem convênio e base legal;
3. um instrumento jurídico de contratação ou parceria.

Enquanto isso não existe, não há dado real, e sem dado real não há número de impacto para convencer quem decide. A sugestão abaixo ataca exatamente isso.

## 3. Pontos de atenção encontrados

### 3.1 Nos documentos

- **Tecnologia do SIGRH.** O PACIF afirma XGEN/COBOL + Informix 11.5 FC4 e componentes .NET/C#, citando documentação da SEEC. Isso é coerente com a pesquisa anterior (apresentação SIGEPE-DF de 2019: XGEN, "ambiente caracter"). Vale anexar o link exato da fonte no ETP, porque o PDTIC da SEEC também cita Oracle/Exadata e ADABAS/Natural sem dizer a qual sistema pertencem.
- **SIGEPE-DF.** Os dois documentos tratam a migração como "eventual". O SIGEPE-DF é o sistema oficial desde o Decreto 39.588/2018, com contrato de 2018. Antes de investir no conector SIGRH, é preciso saber em que estágio está a migração: se estiver próxima, o conector deve nascer pensando no SIGEPE (provavelmente com API/serviços), e o SIGRH vira só fonte histórica.
- **Volumes.** Nenhum documento estima matrículas, linhas de rubrica por mês ou anos de histórico. Isso define infraestrutura e janela. Os CSVs abertos de remuneração já permitem uma primeira estimativa de vínculos por órgão e mês (ver seção 4).
- **Referências normativas de 2026** (Decretos 48.899, 48.901, 48.902, IN SGDI 01/2026): o próprio VIF pede conferência no SINJ-DF. Concordo; não consegui verificá-las.
- **Modelo de remuneração por resultado.** O contrato de eficiência (Lei 14.133, art. 6º, LIII e art. 39) é viável, mas exige linha de base antes do edital, o que só a POC com dados reais fornece. Há um ciclo: a POC precisa de contrato, e o contrato precisa da linha de base da POC. A parceria de PD&I (seção 5) ou uma POC interna resolvem esse ciclo.

### 3.2 No piloto (código)

O piloto cumpre o que promete (demonstrar o fluxo). Para virar base de produto, estes são os pontos a corrigir:

| # | Ponto | Por que importa | Sugestão |
|---|---|---|---|
| 1 | Modelo de dados sem rubricas: a folha tem só `bruto`, `retroativo`, `substituicao` por matrícula/competência. | Quase todas as 110 trilhas (teto, gratificações, previdência, IR, rubricas) dependem de linha de rubrica. | Tabela `lancamento(matricula, competencia, rubrica, valor, sinal, referencia, sequencia)` e catálogo `rubrica(codigo, natureza, incide_teto, incide_prev, incide_ir, vigencia)`. |
| 2 | `conciliar()` compara a tabela com ela mesma e sempre retorna `True`. | A regra "carga sem conciliação não segue" fica sem efeito. | Receber os totais de controle da origem (arquivo de controle ou relatório oficial da folha) e comparar por órgão e competência. |
| 3 | Regra de teto (R-B) aplica o limite ao bruto de cada vínculo. | O teto incide sobre a soma dos vínculos e exclui verbas indenizatórias; analisar por vínculo gera falso positivo e falso negativo. | Somar por CPF e considerar só rubricas com `incide_teto`. |
| 4 | `TETO = 46.366,19` | Esse é o subsídio de ministro do STF. No DF, o limite do Executivo distrital é, em regra, o subsídio de desembargador do TJDFT (subteto). A confirmar com a Folha/PGDF. | Parâmetro com vigência por categoria. |
| 5 | Acumulação (R-D) usa limite fixo de 60h semanais. | O STF (Tema 1081) firmou que a acumulação lícita depende só da compatibilidade de horários no caso concreto, não de limite fixo de jornada. | Tratar 60h apenas como sinal para triagem (criticidade Média/Baixa) e verificar o tipo de cargo (art. 37, XVI, CF). |
| 6 | API sem autenticação; `POST /api/dados-sinteticos` apaga ocorrências. | Aceitável em demonstração local, nunca fora dela. | Autenticação (Keycloak/gov.br), perfis do PACIF (seção 18) e remoção do endpoint destrutivo em produção. |
| 7 | A verificação de caminho do front (`cam.startswith(FRONT)`) aceita pastas com prefixo igual (ex.: `frontend_x`). | Pequena falha de travessia de diretório. | Comparar com `FRONT + os.sep` ou usar `os.path.commonpath`. |
| 8 | `cpf_hash` é SHA-256 sem segredo, truncado em 12 caracteres. | CPF tem só 10^11 possibilidades: o hash é reversível por força bruta, então não é pseudonimização de verdade. | HMAC com chave guardada no ambiente do GDF (o conector pseudonimiza, a plataforma nunca vê a chave). |

O front-end escapa os campos de texto antes de montar o HTML, o que está correto.

## 4. Fontes de dados: o que dá para usar agora e o que depende de autorização

| Fonte | Acesso | Conteúdo | Uso no projeto |
|---|---|---|---|
| **CSV "Remuneração dos Servidores"** (dados.df.gov.br, Portal da Transparência) | Público, hoje | Mensal, jan/2022 a set/2026, cerca de 2 meses de atraso. Não há API CKAN (`/api/3` responde 404). | Primeira ingestão real, estimativa de volume, regras que não precisam de rubrica (variação atípica, teto aparente, grupo comparável). |
| **SIGRH** (extração por arquivo ou leitura Informix via JDBC/ODBC) | Autorização SEEC/SUTIC | Cadastro, rubricas, histórico, prévia da folha | Núcleo da varredura integral |
| **SIGEPE-DF** | Autorização, estágio a confirmar | Sucessor do SIGRH | Segundo conector; pode substituir o primeiro |
| **SIRC/SISOBI (óbitos)**, **SIAPE**, **eSocial/RAIS** | Convênio + base legal | Óbitos, vínculos federais e privados | Trilhas C e D (as de maior valor), caminho crítico |
| **DODF / SEI** | Público (DODF) / autorização (SEI) | Atos de nomeação, exoneração, aposentadoria | Evidência de "data do ato" (grupo A) |

Os dados abertos não substituem o SIGRH: são agregados por servidor, sem rubrica detalhada e com atraso. Mas são suficientes para provar a arquitetura e produzir números iniciais sem pedir nada a ninguém.

## 5. Caminho sugerido

### 5.1 Ideia central

Construir **uma API de folha com modelo canônico próprio**, alimentada por conectores substituíveis, e colocar o motor de varredura (o VIF) em cima dela. Começar pelo conector de dados abertos, que não depende de autorização, e plugar o SIGRH quando o acesso sair.

```
 [CSV dados abertos] [SIGRH arquivos/Informix] [SIGEPE-DF] [óbitos, SIAPE...]
          \                    |                    |              /
           +------------ conectores (um por fonte) ---------------+
                                    |
              staging + conciliação + qualidade de dados
                                    |
        modelo canônico: servidor, vínculo, competência, lançamento, rubrica
                                    |
              +---------------------+---------------------+
              |                                           |
      API de folha (leitura)                 motor VIF (regras + ocorrências)
      /servidores /competencias               /ocorrencias /varreduras
      /remuneracoes /explique-contracheque    /regras /decisoes
```

A API de folha e o motor ficam separados: a API serve dados (com perfis e pseudonimização), o motor consome a API ou o banco analítico e produz ocorrências. Assim a mesma API atende o portal, o BI e outros sistemas autorizados, e a troca SIGRH → SIGEPE afeta só o conector.

### 5.2 Pilha recomendada

Mantém Python, como no piloto, e segue as tecnologias de referência do PACIF:

- **API:** FastAPI (OpenAPI automático, validação com Pydantic).
- **Banco:** PostgreSQL para ocorrências/workflow; DuckDB ou ClickHouse para o histórico analítico (DuckDB lê CSV/Parquet direto e basta para o volume do GDF na fase inicial).
- **Ingestão:** scripts Python versionados, depois Airflow ou Dagster; dbt para transformações; Great Expectations ou testes dbt para qualidade.
- **Regras:** manter o motor em Python, mas com regras declaradas em arquivo (YAML) com código, versão, parâmetros e vigência, como pedem as seções 29 e 30 do PACIF.
- **Segurança:** Keycloak (ou gov.br/IAM do GDF), HMAC de CPF no conector, logs de auditoria em tabela somente-inserção.
- **Entrega:** Docker, para rodar igual no ambiente do GDF, híbrido ou externo (modalidades A, B e C do PACIF).

### 5.3 Fases

| Fase | Duração indicativa | Entregas | Depende de |
|---|---|---|---|
| **0. Prova com dados abertos** | 3 a 4 semanas | Conector dos CSVs 2022-2026; modelo canônico; API `/remuneracoes`, `/orgaos`, `/competencias`; 3 a 5 regras que funcionam sem rubrica (variação atípica individual e de grupo, teto aparente por CPF, vínculos múltiplos); painel com volumes reais por órgão | Nada |
| **1. Pedido de acesso e jurídico** (em paralelo à fase 0) | 4 a 8 semanas | Ofício à SEEC com o protótipo da fase 0; dicionário de dados do SIGRH; layout de extração; status do SIGEPE-DF; escolha do instrumento (seção 6) | SEEC, PGDF |
| **2. Conector SIGRH (histórico)** | 5 semanas | Extração por arquivo de 6 competências; conciliação real; tabela de lançamentos por rubrica | Fase 1 |
| **3. POC VIF** | 4 semanas | Regras dos grupos A, B, G, H com rubricas; ocorrências validadas pela equipe do GDF; linha de base de economia | Fase 2 |
| **4. Bases externas e preventivo** | depois | Óbitos e acumulação (grupos C, D); varredura da prévia da folha | Convênios |

A fase 0 é o passo que mais muda o jogo: transforma o projeto de documento em sistema funcionando com dado real do GDF, e é o melhor argumento para conseguir o acesso da fase 1.

## 6. Caminho jurídico (onde entra o parecer da AGU)

O parecer da AGU trata do **acordo de parceria para PD&I** (art. 9º da Lei 10.973/2004). Ele é útil se o projeto for feito com uma ICT, por exemplo uma universidade, e não como compra de solução pronta. Três observações:

1. O parecer é da PGF e orienta órgãos federais. Para o GDF, vale a legislação distrital de inovação e o entendimento da PGDF. O próprio parecer (ementa, item VIII) diz que, com recursos de ente estadual ou distrital, usa-se o acordo de parceria "caso não tenha sido ainda editada legislação específica do ente". É preciso confirmar o que a lei distrital de CT&I prevê.
2. O acordo de PD&I pressupõe risco tecnológico e atividade conjunta de pesquisa. Uma plataforma de auditoria de folha tem partes de pesquisa (detecção de anomalias, IA explicável) e partes de produto conhecido (ETL, workflow). A justificativa técnica precisa destacar a parte de pesquisa.
3. Comparação rápida dos instrumentos possíveis:

| Instrumento | Quando faz sentido | Observação |
|---|---|---|
| Acordo de parceria PD&I (Lei 10.973, art. 9º) | Desenvolvimento conjunto com universidade/ICT | Resolve o ciclo POC/contrato; exige definir propriedade intelectual e acesso a dados com LGPD (cláusula de dados pessoais das minutas) |
| Encomenda tecnológica (Lei 10.973, art. 20) | Problema com risco tecnológico, solução inexistente no mercado | Mais pesado; pagamento mesmo sem sucesso total |
| CPSI (LC 182/2021, Marco das Startups) | Testar solução inovadora de startup ou empresa, até 12 meses | Bom para a POC; depois permite contrato de fornecimento sem nova licitação |
| Contrato de eficiência (Lei 14.133) | Solução madura, economia mensurável | Exige linha de base, que só a POC produz |
| Desenvolvimento interno (SEEC/CGDF) | Equipe própria disponível | Sem contratação; a fase 0 já pode ser oferecida como contribuição |

Sugestão: POC via acordo de PD&I ou CPSI, e só depois, com a linha de base medida, um contrato de eficiência. Isso deve ser validado com a PGDF.

## 7. Próximos passos concretos

1. **Baixar os CSVs de remuneração 2022-2026** e montar o conector + modelo canônico (fase 0). Posso fazer isso a seguir, se quiser.
2. Reorganizar o piloto VIF para ler do modelo canônico em vez de `dados.gerar`, corrigindo os pontos 1 a 8 da seção 3.2.
3. Confirmar o estágio do SIGEPE-DF com a SEEC (define se o conector principal é SIGRH ou SIGEPE).
4. Confirmar o teto aplicável e o tratamento de acumulação com a Folha e a PGDF.
5. Escolher o instrumento jurídico e preparar o ofício de acesso aos dados, usando a fase 0 como demonstração.

## 8. Limites desta análise

- Não acessei o SIGRH nem documentação técnica interna; a pilha XGEN/COBOL/Informix vem do PACIF e de fonte pública de 2019.
- As normas distritais de 2026 citadas nos documentos e a lei distrital de CT&I não foram conferidas no SINJ-DF.
- Teto do DF e Tema 1081 do STF estão citados de memória e devem ser confirmados pelo Jurídico antes de virarem parâmetro de regra.
