#!/usr/bin/env bash
# Prepara o ambiente (se preciso) e liga o bot. Uso: bash iniciar.sh
cd "$(dirname "$0")" || exit 1
[ -f .env ] || { echo "Falta o arquivo .env (copie o .env.example para .env e preencha DISCORD_TOKEN)."; exit 1; }
if [ ! -x venv/bin/python ] || ! venv/bin/python -m pip --version >/dev/null 2>&1; then
  echo "Criando ambiente virtual..."
  rm -rf venv
  /usr/bin/python3 -m venv venv || { echo "Instale: sudo apt install python3-venv python3-pip"; exit 1; }
fi
venv/bin/python -m pip install -q -r requirements.txt
# Painel interativo se estiver num terminal; bot puro em serviço/systemd ou com --simples
if [ -t 0 ] && [ -t 1 ] && [ -z "$SEM_PAINEL" ] && [ "$1" != "--simples" ]; then
  exec venv/bin/python tools/painel.py
else
  exec venv/bin/python bot.py
fi