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

## 3b. Carga completa no servidor (baixa do portal e grava nas tabelas)

O script `carga_mysql.py` roda na Hostinger. Ele faz a carga inteira lá: lista as competências no Portal de Dados Abertos, baixa o CSV que mudou e grava no MySQL. Cada competência entra numa transação, com conferência de linhas, bruto e líquido contra o arquivo. Uma carga que não confere não substitui a anterior. As verificações de qualidade são as mesmas da carga no PostgreSQL.

Ele só precisa do Python 3.10 ou mais novo e do cliente `mysql`, que já existem no SSH; não usa `pip`.

**Espaço:** cada competência ocupa cerca de 150 MB no banco (com índices). Nove meses dão cerca de 1,5 GB, e o histórico desde 2022 passa de 8 GB. Confira o limite do seu plano em hPanel > Bancos de dados antes de carregar tudo.

### Enviar o script (no seu computador, PowerShell, dentro de `api_folha`)

Só os arquivos que a carga usa; o `.env` e os dados não vão.

```powershell
tar -czf carga_mysql.tgz carga_mysql.py nucleo/__init__.py nucleo/util.py nucleo/modelo.py modulos/dados_abertos/fonte.py modulos/dados_abertos/leitor.py
scp -P 65002 carga_mysql.tgz USUARIO_SSH@IP_SSH:~/
del carga_mysql.tgz
```

### Preparar (no servidor, uma vez)

```bash
python3 --version          # precisa ser 3.10 ou mais novo; se não for, veja: ls /usr/bin/python3*
mkdir -p ~/folha && tar -xzf ~/carga_mysql.tgz -C ~/folha && rm ~/carga_mysql.tgz
cd ~/folha
```

### Rodar a carga (no servidor)

```bash
cd ~/folha
export FOLHA_MYSQL_USUARIO=USUARIO_BANCO FOLHA_MYSQL_BANCO=BANCO
read -rsp 'Senha do banco: ' MYSQL_PWD; echo; export MYSQL_PWD    # só nesta sessão

python3 carga_mysql.py testar      # versão do banco e se as 3 tabelas da carga existem

# carga: roda em segundo plano para não parar se o SSH cair; --apagar-csv libera o disco a cada mês carregado
nohup python3 carga_mysql.py sincronizar --desde 2026-01 --apagar-csv > carga.log 2>&1 &
tail -f carga.log                  # acompanha (Ctrl+C sai do tail, a carga continua)

python3 carga_mysql.py cargas      # histórico: id, competência, linhas, bruto, conciliada, ativa
unset MYSQL_PWD
```

- Cada competência deve aparecer como `conciliada` no `carga.log`. Exemplo de 2026-09: 264.117 linhas, bruto R$ 3.701.374.122,09.
- O `sincronizar` só baixa o que mudou no portal desde a última carga, então pode rodar de novo à vontade. Para o histórico todo, use `--desde 2022-01`. Para um mês só, `--competencia 2026-09`. Para recarregar mesmo sem mudança, `--forcar`.
- O tempo por competência é de 1 a 3 minutos: cerca de 10 s para gerar o SQL e o restante para o MySQL gravar.

### Atualização automática todo mês (opcional)

O cron não consegue digitar a senha, então ela precisa ficar num arquivo do servidor que só você lê:

```bash
nano ~/.my.cnf        # escreva as 2 linhas abaixo, com a senha do banco no lugar de SENHA
#   [client]
#   password=SENHA
chmod 600 ~/.my.cnf
```

Depois, em hPanel > Avançado > Tarefas Cron, crie uma tarefa diária (o portal publica o mês com atraso variável) com o comando:

```bash
cd ~/folha && FOLHA_MYSQL_USUARIO=USUARIO_BANCO FOLHA_MYSQL_BANCO=BANCO python3 carga_mysql.py sincronizar --desde 2026-01 --apagar-csv >> ~/folha/carga.log 2>&1
```

### Alternativa: levar do seu PostgreSQL

Se preferir não baixar no servidor, exporte do PostgreSQL local:

```powershell
python main.py dados_abertos mysql-exportar --desde 2026-01 --ate 2026-09
ssh -p 65002 USUARIO_SSH@IP_SSH "mkdir -p ~/carga"
scp -P 65002 dados\mysql\vifgdf_*.sql.gz USUARIO_SSH@IP_SSH:~/carga/
```

No servidor, carregue com `gunzip -c ~/carga/vifgdf_2026-09.sql.gz | mysql -u USUARIO_BANCO BANCO`.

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
