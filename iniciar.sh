#!/usr/bin/env bash
# Prepara o ambiente (se preciso) e liga o bot. Uso: bash iniciar.sh
cd "$(dirname "$0")" || exit 1
[ -f .env ] || { echo "Falta o arquivo .env (copie o .env.example para .env e preencha DISCORD_TOKEN)."; exit 1; }
if [ ! -x venv/bin/python ] || ! venv/bin/python -m pip --version >/dev/null 2>&1; then
  echo "Criando ambiente virtual..."
  rm -rf venv
  /usr/bin/python3 -m venv venv || { echo "Instale: sudo apt install python3-venv python3-pip"; exit 1; }
fi
venv/bin/python -c "import discord, dotenv" 2>/dev/null || venv/bin/python -m pip install -r requirements.txt
exec venv/bin/python bot.py
