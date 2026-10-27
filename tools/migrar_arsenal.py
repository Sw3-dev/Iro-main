"""Move o arsenal local (vars.json.arsenal.json) para o Supabase.   Uso: python tools/migrar_arsenal.py"""
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env", override=True)
from ccpy.store import SupabaseStore


async def main():
    f = ROOT / "vars.json.arsenal.json"
    if not f.exists():
        sys.exit("Nada a migrar (arquivo não existe).")
    items = [v["payload"] for v in json.loads(f.read_text("utf-8")).values()]
    base = SupabaseStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    await base.connect()
    await base.save_arsenal(items, "migracao-local")
    print(f"{len(items)} comando(s) enviados ao Supabase.")


asyncio.run(main())