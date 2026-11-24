#!/usr/bin/env bash
# Agenda o keepalive no cron (todo dia às 12h). Pode rodar de novo sem duplicar.
# Uso: bash tools/instalar_keepalive.sh [remover]
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PY="$DIR/venv/bin/python"; [ -x "$PY" ] || PY="$(command -v python3)"
MARCA="# iro-keepalive:$DIR"
LINHA="0 12 * * * cd \"$DIR\" && \"$PY\" tools/keepalive.py >> keepalive.log 2>&1 $MARCA"

atual="$(crontab -l 2>/dev/null | grep -vF "$MARCA")"
if [ "$1" = "remover" ]; then
    printf '%s\n' "$atual" | crontab -
    echo "Agendamento removido."; exit 0
fi
printf '%s\n%s\n' "$atual" "$LINHA" | sed '/^$/d' | crontab -
echo "Agendado: todo dia às 12h usando $PY"
echo "Teste agora:  \"$PY\" \"$DIR/tools/keepalive.py\""