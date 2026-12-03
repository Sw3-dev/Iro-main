#!/usr/bin/env bash
# Instala o Iro como serviço do systemd: sobe com o servidor, reinicia sozinho se cair, logs no journald.
# O bot roda como o SEU usuário (nunca como root/sudo). O sudo só é usado aqui, para gravar o arquivo do serviço.
#
# Uso:  bash tools/instalar_servico.sh            instala e liga
#       bash tools/instalar_servico.sh simular    só mostra o arquivo do serviço (não instala nada)
#       bash tools/instalar_servico.sh remover    desliga e remove
# Depois:  sudo systemctl status iro   |   journalctl -u iro -f   |   sudo systemctl restart iro
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PY="$DIR/venv/bin/python"
USUARIO="${SUDO_USER:-$(id -un)}"
NOME="iro"
ARQ="/etc/systemd/system/$NOME.service"

[ "$USUARIO" = "root" ] && { echo "Rode como o seu usuário normal (não como root): o bot não deve rodar como administrador."; exit 1; }

unidade() {
cat <<UNIT
[Unit]
Description=Iro (ccpy) - bot do Discord
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USUARIO
WorkingDirectory=$DIR
Environment=PYTHONUNBUFFERED=1
ExecStart="$PY" "$DIR/bot.py"
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
}

if [ "${1:-}" = "simular" ]; then
    echo "# $ARQ"; unidade; exit 0
fi

if [ "${1:-}" = "remover" ]; then
    sudo systemctl disable --now "$NOME" 2>/dev/null
    sudo rm -f "$ARQ" && sudo systemctl daemon-reload
    echo "Serviço removido."; exit 0
fi

command -v systemctl >/dev/null || { echo "Este computador não usa systemd. Use o 'bash iniciar.sh --simples' ou o gerenciador do seu host."; exit 1; }
[ -f "$DIR/.env" ] || { echo "Falta o arquivo .env em $DIR (copie o .env.example e preencha)."; exit 1; }
[ -x "$PY" ] || { echo "Falta o venv. Rode antes:  bash iniciar.sh  (cria o venv e instala as dependências; feche com Ctrl+C)"; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || { echo "Precisa de Python 3.12 ou mais novo no venv."; exit 1; }
[ -d "$DIR/fonts" ] && [ -d "$DIR/assets" ] || echo "AVISO: faltam as pastas fonts/ ou assets/ (imagens e fontes dos comandos)."
[ -f "$DIR/comandos.zip" ] || echo "AVISO: não achei o comandos.zip em $DIR (sem ele só o arsenal do banco carrega)."

chmod 600 "$DIR/.env" && echo ".env agora só pode ser lido por $USUARIO (chmod 600)."

unidade | sudo tee "$ARQ" >/dev/null || { echo "Não consegui gravar $ARQ"; exit 1; }
sudo systemctl daemon-reload
sudo systemctl enable --now "$NOME"
sleep 3
sudo systemctl --no-pager --lines=8 status "$NOME" || true
echo
echo "Pronto. Logs ao vivo:  journalctl -u $NOME -f   (procure a linha 'STORE=split')"
echo "O backup e o keepalive usam cron:  bash tools/instalar_backup.sh  e  bash tools/instalar_keepalive.sh"
