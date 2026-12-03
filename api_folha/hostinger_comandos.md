# Comandos para a Hostinger (SSH)

Troque antes de rodar:

| No texto | Por | Onde achar |
|---|---|---|
| `USUARIO_SSH` | usuário SSH (ex.: `u123456789`) | hPanel > Avançado > Acesso SSH |
| `IP_SSH` | IP do servidor | mesma tela |
| `DOMINIO` | domínio do site (ex.: `meusite.com.br`) | hPanel > Sites |
| `BANCO` | nome do banco (ex.: `u123456789_vifgdf`) | hPanel > Bancos de dados MySQL |
| `USUARIO_BANCO` | usuário do banco (ex.: `u123456789_vif`) | mesma tela |

A porta SSH da Hostinger é **65002**. Nenhuma senha vai neste arquivo: os comandos pedem a senha na hora.

## 1. Enviar os arquivos (no seu computador, PowerShell, dentro de `folha_pagamento`)

```powershell
# script das tabelas
scp -P 65002 api_folha\sql\mysql\vifgdf_criar_tabelas.sql USUARIO_SSH@IP_SSH:~/

# relatórios (cria public_html/relatorios/ com o index.html)
scp -P 65002 -r api_folha\dados\relatorios USUARIO_SSH@IP_SSH:~/domains/DOMINIO/public_html/
```

## 2. Entrar no servidor

```powershell
ssh -p 65002 USUARIO_SSH@IP_SSH
```

Daqui em diante, tudo roda no servidor (bash).

## 3. Criar as tabelas

```bash
# versão do banco (MySQL ou MariaDB) — guarde a resposta se der erro
mysql -u USUARIO_BANCO -p -e "SELECT VERSION();"

# cria as tabelas, a view e os gatilhos (idempotente: pode repetir)
mysql -u USUARIO_BANCO -p BANCO < ~/vifgdf_criar_tabelas.sql

# confere: devem aparecer 8 itens (7 tabelas e a view remuneracao_item) e 2 gatilhos
mysql -u USUARIO_BANCO -p BANCO -e "SHOW FULL TABLES; SHOW TRIGGERS;"

# o script não é mais necessário no servidor
rm ~/vifgdf_criar_tabelas.sql
```

Se só os gatilhos falharem (erro de privilégio `SUPER` ou `TRIGGER`), as tabelas já foram criadas. Nesse caso, a trilha `varredura_evento` fica sem a proteção contra `UPDATE` e `DELETE`.

## 4. Proteger os relatórios com senha

```bash
cd ~/domains/DOMINIO/public_html/relatorios

# nunca publicar arquivos com nome de servidor
find . -name '*_identificado*' -delete
rm -rf */fichas_identificadas

# arquivo de senhas FORA do public_html; o openssl pede a senha (digite duas vezes)
mkdir -p ~/.htpasswds
printf 'auditoria:%s\n' "$(openssl passwd -apr1)" > ~/.htpasswds/relatorios
chmod 644 ~/.htpasswds/relatorios

# exige usuário e senha na pasta, sem listagem de diretório e sem indexação por buscadores
cat > .htaccess <<EOF
AuthType Basic
AuthName "Relatorios da varredura"
AuthUserFile $HOME/.htpasswds/relatorios
Require valid-user
Options -Indexes
Header set X-Robots-Tag "noindex, nofollow"
EOF

# confere: deve responder 401 (pede senha)
curl -sI https://DOMINIO/relatorios/ | head -1
```

Para acrescentar outra pessoa (troque `nome`):

```bash
printf 'nome:%s\n' "$(openssl passwd -apr1)" >> ~/.htpasswds/relatorios
```

Abra `https://DOMINIO/relatorios/` no navegador, entre com `auditoria` e a senha, e confira se o índice abre.

## 5. Atualizar os relatórios depois

No seu computador, gere de novo (`python main.py varredura relatorio --competencia AAAA-MM`) e reenvie só a pasta da competência e o índice:

```powershell
scp -P 65002 -r api_folha\dados\relatorios\AAAA-MM USUARIO_SSH@IP_SSH:~/domains/DOMINIO/public_html/relatorios/
scp -P 65002 api_folha\dados\relatorios\index.html USUARIO_SSH@IP_SSH:~/domains/DOMINIO/public_html/relatorios/
```

O `.htaccess` continua valendo. Se a pasta local tiver arquivos `_identificado`, repita a limpeza do passo 4 no servidor.
