# VIF-GDF · Projeto Piloto (Python)

Implementação de referência do piloto: POC histórica (6 competências) + etapa preventiva (competência corrente).
**Usa apenas dados sintéticos.** Sem dependências externas (Python 3.9+).

    python backend/servidor.py        # abre em http://127.0.0.1:8000  (PORTA=9000 para trocar)

- `backend/dados.py`: base sintética tipo SIGRH e esquema SQLite
- `backend/motor.py`: conciliação, regras R-A (regra-mãe de óbito/desligamento), R-B, R-D, R-G, R-H, consolidação, pontuação, modo sombra, fluxo de decisão
- `backend/servidor.py`: API HTTP e entrega do front-end
- `frontend/index.html`: painel, filtros, ficha da ocorrência e decisão

Para uso real: trocar `dados.gerar` por extração somente leitura do SIGRH, validar teto, regras e prazos com Folha e Jurídico,
e colocar autenticação, perfis por órgão, TLS e logs imutáveis na frente da API (ver seções 10 e 11 do documento).
