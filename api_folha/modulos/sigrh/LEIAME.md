# Módulo sigrh (esqueleto)

Conector futuro do SIGRH. Ainda sem código de extração porque depende de autorização da SEEC.

## O que precisa ser definido com a SEEC/SUTIC

1. Forma de acesso, na ordem de preferência do projeto PACIF: arquivo gerado pelo GDF (CSV/TXT com layout documentado), consulta somente leitura no Informix (JDBC/ODBC, usuário sem INSERT/UPDATE/DELETE) ou, no futuro, CDC.
2. Dicionário de dados: cadastro, vínculos, rubricas (código, natureza, incidências), lançamentos por competência, prévia da folha.
3. Totais de controle por órgão e competência, para conciliar cada carga.
4. Chave secreta de pseudonimização do CPF (HMAC), guardada no ambiente do GDF.

## Como vai se encaixar

- `extrair()` grava em `remuneracao` (mesmo modelo dos dados abertos), com `fonte = 'sigrh'`.
- Rubricas detalhadas vão para uma tabela nova `lancamento` (a criar no `esquema` deste módulo), que é o que as regras de varredura vão usar.
- A API (módulo consulta) não muda.
