"""Faz 1 requisição leve ao Supabase (evita a pausa de projetos free após 7 dias sem uso).
Agende no cron / GitHub Actions: SUPABASE_URL e SUPABASE_KEY no ambiente."""
import os
import urllib.request

req = urllib.request.Request(os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/player_status?select=user_id&limit=1",
                             headers={"apikey": os.environ["SUPABASE_KEY"], "Authorization": "Bearer " + os.environ["SUPABASE_KEY"]})
print(urllib.request.urlopen(req, timeout=20).status)
