"""!travarxp (CC) + bloqueio do XP por mensagem (ccpy.levels.award_message_xp)."""
import asyncio, json, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy import levels as L
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

REG = load_commands(None, extra=json.load(open(ROOT / "comandos_loja" / "travar_xp.json")))
G, U = "999", "111"
res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


class Env:
    channel_id, message_id, button_id, mention_ids = "c", "m", "", []
    def __init__(self, text): self.guild_id, self.author_id, self.message_text = G, "42", text
    async def has_role(self, u, r): return False
    async def username(self, u): return "u"
    async def nickname(self, u): return "n"
    async def avatar(self, u): return "x"
    def server_name(self): return "S"
    def custom_emoji(self, k): return f"<:{k}:1>"


async def cmd(base, text):
    cmds, a = REG.match_word(text)
    r = await Run(Env(a), ExecStore(base, uid="42", label="t"), REG.libs).execute(cmds[0].nodes)
    return (r.embed or {}).get("description", "")


async def main():
    L.guild_allowed = lambda g: True
    b = MemoryStore()
    gain = await L.award_message_xp(b, U, G, now=1000.0, rng=random.Random(1), chars=10)
    t("sem trava: ganha XP", gain is not None and gain["gain"] > 0)
    d = await cmd(b, "!travarxp")
    t("!travarxp sem argumento trava", "TRAVADO" in d and (await b.load_scope("server", G)).get("xp_travado") == "true", d)
    xp0 = (await L.get_user(b, U))["xp"]
    r = await L.award_message_xp(b, U, G, now=2000.0, rng=random.Random(1), chars=10)
    r2 = await L.award_message_xp(b, "222", G, now=2000.0, rng=random.Random(1), chars=10)
    t("travado: ninguém ganha XP", r is None and r2 is None and (await L.get_user(b, U))["xp"] == xp0)
    d = await cmd(b, "!travarxp ver")
    t("ver não altera", "TRAVADO" in d and (await b.load_scope("server", G)).get("xp_travado") == "true", d)
    d = await cmd(b, "!travarxp off")
    t("off libera", "LIBERADO" in d and (await b.load_scope("server", G)).get("xp_travado") == "false", d)
    r = await L.award_message_xp(b, U, G, now=3000.0, rng=random.Random(1), chars=10)
    t("liberado: volta a ganhar", r is not None and r["gain"] > 0)
    await cmd(b, "!travarxp"); t("alterna: liberado -> travado", await L.xp_travado(b, G))
    await cmd(b, "!travarxp"); t("alterna: travado -> liberado", not await L.xp_travado(b, G))
    await cmd(b, "!travarxp on"); t("on trava", await L.xp_travado(b, G))
    t("minperms 3", REG.match_word("!travarxp")[0][0].minperms == 3)

asyncio.run(main())
print(f"{sum(res)}/{len(res)} passaram"); sys.exit(0 if all(res) else 1)
