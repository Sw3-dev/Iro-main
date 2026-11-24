"""Faz 1 requisição leve ao Supabase (evita a pausa de projetos free após 7 dias sem uso).

Lê SUPABASE_URL e SUPABASE_KEY do .env do projeto (ou do ambiente, se já estiverem definidos). Sai com código 1 se falhar.
Uso:      venv/bin/python tools/keepalive.py
Agendar:  cron do Linux, todo dia às 12h (tolera o PC desligado em alguns dias):
          0 12 * * * cd "/home/jotape/Projetos/IRO sw3/Iro-main" && venv/bin/python tools/keepalive.py >> keepalive.log 2>&1
"""
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ENV = Path(__file__).resolve().parent.parent / ".env"
try:
    from dotenv import load_dotenv
    load_dotenv(ENV, override=False)   # o ambiente (ex.: GitHub Actions) vence o .env
except ImportError:                    # sem python-dotenv (ex.: Python do sistema): lê o .env na mão
    if ENV.is_file():
        for linha in ENV.read_text(encoding="utf-8").splitlines():
            k, sep, v = linha.partition("=")
            k = k.strip()
            if sep and k and not k.startswith("#"):
                os.environ.setdefault(k, v.split(" #")[0].strip().strip('"').strip("'"))

stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
try:
    url, key = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_KEY"]
    req = urllib.request.Request(url + "/rest/v1/player_status?select=user_id&limit=1",
                                 headers={"apikey": key, "Authorization": "Bearer " + key})
    status = urllib.request.urlopen(req, timeout=20).status
except KeyError as e:
    sys.exit(f"{stamp} FALHOU: variável {e} não definida (.env ou ambiente)")
except (urllib.error.URLError, OSError) as e:      # HTTPError herda de URLError; mostramos só o motivo, nunca a chave
    sys.exit(f"{stamp} FALHOU: {e}")
print(f"{stamp} OK ({status})")