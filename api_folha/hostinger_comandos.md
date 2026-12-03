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

## 3b. Carga da folha no servidor

Funciona como a carga do Transferegov: um `.env` com a conexão e um comando que faz tudo. O comando baixa do portal o que mudou, grava no MySQL e confere linhas e valores com o arquivo.

### Primeira vez

**1. No seu computador** (PowerShell, dentro de `api_folha`): empacota e envia só os arquivos da carga.

```powershell
tar -czf carga.tgz carga_mysql.py run_carga.sh env-mysql-exemplo.txt nucleo/__init__.py nucleo/util.py nucleo/modelo.py modulos/dados_abertos/fonte.py modulos/dados_abertos/leitor.py
scp -P 65002 carga.tgz USUARIO_SSH@IP_SSH:~/
del carga.tgz
```

**2. No servidor:** descompacta em `~/folha` e cria o `.env`.

```bash
mkdir -p ~/folha && tar -xzf ~/carga.tgz -C ~/folha && rm ~/carga.tgz
cd ~/folha
cp env-mysql-exemplo.txt .env
nano .env          # preencha usuário, banco e senha do hPanel > Bancos de dados MySQL; Ctrl+O, Enter, Ctrl+X
chmod 600 .env     # só você lê
```

**3. Teste e carga:**

```bash
cd ~/folha
bash run_carga.sh testar     # deve dizer: Tabelas da carga encontradas: 3 de 3
bash run_carga.sh            # carga completa (1 a 3 minutos por mês)
```

Se fechar o terminal no meio, a carga para. Para rodar em segundo plano, use `nohup bash run_carga.sh > /dev/null 2>&1 &` e acompanhe com `tail -f logs/carga_*.log`.

### Uso no dia a dia

| Para | Comando (em `~/folha`) |
|---|---|
| Carregar o que mudou no portal | `bash run_carga.sh` |
| Ver o histórico das cargas | `bash run_carga.sh cargas` |
| Recarregar um mês | `bash run_carga.sh sincronizar --competencia 2026-09 --forcar` |
| Ver o log | `cat logs/carga_$(date +%F).log` |

Cada competência deve aparecer como `conciliada` no log; em 2026-09 são 264.117 linhas e bruto de R$ 3.701.374.122,09. O `FOLHA_CARGA_DESDE` do `.env` define a partir de que mês carregar. Cada mês ocupa cerca de 150 MB no banco, então confira o limite do plano antes de voltar até 2022.

### Agendamento (cron)

Em hPanel > Avançado > Tarefas Cron, crie uma tarefa diária com o comando:

```bash
bash /home/USUARIO_SSH/folha/run_carga.sh
```

O atalho escolhe sozinho o Python 3.11 da Hostinger (o `python3` padrão é o 3.6, antigo demais) e grava o log em `~/folha/logs/`.

### Alternativa: levar do seu PostgreSQL

Se preferir não baixar no servidor, exporte do PostgreSQL local com `python main.py dados_abertos mysql-exportar --desde 2026-01 --ate 2026-09`. Envie os arquivos de `dados\mysql\` para o servidor e carregue cada um com `gunzip -c ARQUIVO.sql.gz | mysql -u USUARIO_BANCO -p BANCO`.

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
