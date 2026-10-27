"""Testa a ligação com o Supabase: conecta, grava em lote, lê e limpa.   Uso: python tools/check_supabase.py"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass
from ccpy.store import ExecStore, SupabaseStore


async def main():
    base = SupabaseStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    try:
        await base.connect()
        ex = ExecStore(base)
        await ex.set("server", "selftest", "ping", "pong")
        await ex.set("server", "selftest", "hpmáximo", "3520.5")
        await ex.flush()
        back = await base.load_scope("server", "selftest")
        assert back == {"ping": "pong", "hpmáximo": "3520.5"}, back
        await base.client.table(base.table).delete().eq("scope", "server").eq("scope_id", "selftest").execute()
    except Exception as e:
        msg = str(e).lower()
        dica = ("rode o schema.sql (tabela/GRANT ausentes)" if "permission denied" in msg or "does not exist" in msg or "42501" in msg
                else "SUPABASE_KEY inválida: use a secret key (sb_secret_...) ou a service_role; se a lib reclamar do formato, rode pip install -U supabase"
                if "invalid" in msg or "401" in msg or "jwt" in msg else "veja a mensagem acima")
        sys.exit(f"FALHOU: {e}\n-> {dica}")
    print("OK: conexão, gravação em lote, leitura e limpeza funcionando.")


asyncio.run(main())
