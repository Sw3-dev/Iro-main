"""Testa a ligação com o Supabase usando o mesmo backend do bot (SplitStore): conecta, grava em lote, lê e limpa.
Passa por todos os caminhos novos: coluna de player_status, jsonb de player_vars (rpc), server_vars e message_vars.
Uso: venv/bin/python tools/check_supabase.py"""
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
from ccpy.splitstore import SplitStore
from ccpy.store import ExecStore

TESTE = "selftest"


async def limpar(base):
    t = base.client.table
    await t("player_status").delete().eq("user_id", TESTE).execute()     # apaga player_vars junto (on delete cascade)
    await t("server_vars").delete().eq("guild_id", TESTE).execute()
    await t("channel_vars").delete().eq("channel_id", TESTE).execute()
    await t("message_vars").delete().eq("message_id", TESTE).execute()


async def main():
    base = SplitStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    try:
        await base.connect()
        ex = ExecStore(base)
        await ex.set("user", TESTE, "hpmáximo", "3520.5")        # coluna de player_status (hp_maximo_base)
        await ex.set("user", TESTE, "s-token", "7")              # coluna de player_status (s_token)
        await ex.set("user", TESTE, "variavelqualquer", "ok")    # jsonb de player_vars (via rpc)
        await ex.set("server", TESTE, "ping", "pong")
        await ex.set("channel", TESTE, "loot1", "espada")
        await ex.set("message", TESTE, "algo", "1")
        await ex.flush()
        assert await base.load_scope("user", TESTE) == {"hpmáximo": "3520.5", "s-token": "7", "variavelqualquer": "ok"}, "user"
        assert await base.load_scope("server", TESTE) == {"ping": "pong"}, "server"
        assert await base.load_scope("channel", TESTE) == {"loot1": "espada"}, "channel"
        assert await base.load_scope("message", TESTE) == {"algo": "1"}, "message"
        await limpar(base)
    except Exception as e:
        msg = str(e).lower()
        dica = ("rode o schema_v3.sql (tabela, função cc_merge_player_vars ou GRANT ausentes)"
                if "permission denied" in msg or "does not exist" in msg or "42501" in msg or "cc_merge_player_vars" in msg or "pgrst" in msg
                else "SUPABASE_KEY inválida: use a secret key (sb_secret_...) ou a service_role; se a lib reclamar do formato, rode pip install -U supabase"
                if "invalid" in msg or "401" in msg or "jwt" in msg else "veja a mensagem acima")
        try:
            await limpar(base)
        except Exception:
            pass
        sys.exit(f"FALHOU: {e!r}\n-> {dica}")
    print("OK: conexão, gravação em lote (status, jsonb, servidor, canal, mensagem), leitura e limpeza funcionando.")


asyncio.run(main())
