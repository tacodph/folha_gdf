#!/bin/bash
# Carga da folha no MySQL: baixa do portal o que mudou e grava nas tabelas. Configuração no .env desta pasta.
#   bash run_carga.sh            carga completa (é o comando do cron)
#   bash run_carga.sh testar     confere conexão e tabelas
#   bash run_carga.sh cargas     histórico das cargas
# Escolhe sozinho um Python 3.10+ (na Hostinger o python3 padrão é o 3.6). Log em logs/carga_AAAA-MM-DD.log.
cd "$(dirname "$0")" || exit 1
for PY in /opt/alt/python313/bin/python3 /opt/alt/python312/bin/python3 /opt/alt/python311/bin/python3 \
          /opt/alt/python310/bin/python3 python3.13 python3.12 python3.11 python3.10 python3; do
  command -v "$PY" >/dev/null 2>&1 && "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && break
done
mkdir -p logs
"$PY" carga_mysql.py "$@" 2>&1 | tee -a "logs/carga_$(date +%F).log"
exit "${PIPESTATUS[0]}"
