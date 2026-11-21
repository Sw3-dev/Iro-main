"""Testes do sistema de níveis/XP: curva, XP por mensagem, boost, HP por faixa, comandos de staff e integração com !rs."""
import asyncio
import random
import sys
import types
from pathlib import Path

try:
    import discord  # noqa: F401
except ImportError:  # ambiente de teste sem discord.py
    d = types.ModuleType("discord")

    class Embed:
        def __init__(self, **k):
            self.__dict__.update(k)

        def set_author(self, **k): self.author = k
        def set_thumbnail(self, **k): pass
        def set_footer(self, **k): pass

    d.Embed, d.Colour, d.File = Embed, (lambda v: v), (lambda fp, name: None)
    d.HTTPException = type("HTTPException", (Exception,), {})
    sys.modules["discord"] = d

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import natives
from ccpy import levels as L
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

U = 123456789012345678
STAFF = 1507026116723081236   # Testers


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


class Msg:
    def __init__(self, content, roles=(STAFF,), lvl=0):
        self.content, self.sent, self.embeds = content, [], []
        self.author = types.SimpleNamespace(id=7, mention="<@7>", roles=[types.SimpleNamespace(id=r) for r in roles])
        self.guild = types.SimpleNamespace(id=555, get_member=lambda i: None)
        self.channel = types.SimpleNamespace(send=self._send)
        self.lvl = lvl

    async def _send(self, t): self.sent.append(t)

    async def reply(self, t=None, embed=None, mention_author=False, file=None):
        self.sent.append(t if embed is None else embed)


class Bot:
    def __init__(self): self.base = MemoryStore()


async def cmd(bot, text, **kw):
    m = Msg(text, **kw)
    await natives.handle(bot, m, lambda a: m.lvl)
    return m.sent[0] if m.sent else None


class Env:
    guild_id, channel_id, message_id, button_id = "555", "c", "m", ""

    def __init__(self, bot, uid, discord_roles=()):
        self.bot, self.author_id, self.message_text, self.mention_ids = bot, str(uid), "", []
        self.dr, self.cache, self.sent, self.edits = {str(r) for r in discord_roles}, {}, [], []

    async def has_role(self, uid, rid):
        own = await natives.role_override(self.bot.base, uid, rid, self.cache)
        return own if own is not None else rid in self.dr

    async def username(self, u): return "u"
    async def nickname(self, u): return "n"
    async def avatar(self, u): return "a"
    def server_name(self): return "S"
    def custom_emoji(self, k): return "e"
    async def send_message(self, spec): self.sent.append(spec); return "1"
    async def edit_embed(self, *a): self.edits.append(a)


async def main():
    r = []
    # ---- curva e faixas
    r.append(ok(all(L.level_from_xp(L.total_xp(i)) == i and (i == 0 or L.level_from_xp(L.total_xp(i) - 1) == i - 1)
                    for i in range(0, 101)), "curva: level_from_xp é o inverso de total_xp (0..100)"))
    r.append(ok(L.tier_for(0)[1:] == (2000, 1000) and L.tier_for(9)[1:] == (2000, 1000) and L.tier_for(10)[1:] == (3200, 1600)
                and L.tier_for(47)[1:] == (12000, 6000) and L.tier_for(100)[1:] == (32000, 16000), "faixas de HP/Chakra por nível"))
    # ---- XP por mensagem, cooldown e boost
    base = MemoryStore(); L._LAST.clear()
    rng = random.Random(1)
    a = await L.award_message_xp(base, U, 555, now=1000, rng=rng)
    r.append(ok(a and 15 <= a["gain"] <= 40 and a["xp"] == a["gain"], f"mensagem dá 15-40 de XP ({a and a['gain']})"))
    r.append(ok(await L.award_message_xp(base, U, 555, now=1000 + L.COOLDOWN_S - 1, rng=rng) is None, f"cooldown de {L.COOLDOWN_S}s bloqueia"))
    r.append(ok(await L.award_message_xp(base, U, 555, now=1000 + L.COOLDOWN_S + 1, rng=rng) is not None, f"depois de {L.COOLDOWN_S}s dá XP de novo"))
    await L.set_user_boost(base, U, 50); await L.set_server_boost(base, 555, 20)
    class Fix:  # sorteio fixo em 40
        def randint(self, a, b): return 40
    L._LAST.clear(); before = (await L.get_user(base, U))["xp"]
    a = await L.award_message_xp(base, U, 555, now=5000, rng=Fix())
    r.append(ok(a["gain"] == 68 and a["boost"] == 70, "boost: 40 × (1 + 50% + 20%) = 68"))
    await L.set_user_boost(base, U, 500)
    r.append(ok((await L.get_user(base, U))["boost"] == 100, "boost limitado a 100%"))
    # ---- HP por faixa (preserva dano tomado)
    base = MemoryStore()
    await L.set_level(base, U, 10)    # jogador no nível 10 (faixa 3200/1600) antes de ter as variáveis de status
    await base.upsert_many([("user", str(U), k, v) for k, v in
                            {"hp": "3000", "hpmaximo": "3200", "hpmáximo": "3200", "chakra": "1600", "chmaximo": "1600", "chakramáximo": "1600",
                             "metadechakramax": "800", "umquartochakramax": "400"}.items()])
    res = await L.set_level(base, U, 20)
    d = await base.load_scope("user", str(U))
    r.append(ok(d["hp"] == "3800" and d["hpmaximo"] == "4000" and d["chakra"] == "2000" and d["metadechakramax"] == "1000"
                and d["nivel"] == "20", "setlevel 10→20: HP 3000→3800 (dano de 200 preservado), máximos 4000/2000"))
    await L.set_level(base, U, 25); await L.set_level(base, U, 20)
    d = await base.load_scope("user", str(U))
    r.append(ok(d["hp"] == "3800", "subir e descer de faixa é reversível"))
    await L.set_level(base, U, 22); d2 = await base.load_scope("user", str(U))
    r.append(ok(d2["hp"] == "3800", "mesma faixa: HP não muda"))
    r2 = await L.set_level(MemoryStore(), 999, 50)
    r.append(ok(r2["applied"] == [], "usuário sem variáveis de HP: nada é criado"))
    # ---- comandos de staff
    bot = Bot()
    s = await cmd(bot, f"!setlevel <@{U}> 40"); r.append(ok("nível 40" in s, "!setlevel"))
    s = await cmd(bot, f"!addxp <@{U}> 1000"); r.append(ok("1000" not in s and (await L.get_user(bot.base, U))["xp"] == L.total_xp(40) + 1000, "!addxp"))
    s = await cmd(bot, f"!subxp <@{U}> 500"); r.append(ok((await L.get_user(bot.base, U))["xp"] == L.total_xp(40) + 500, "!subxp"))
    s = await cmd(bot, f"!subxp <@{U}> 999999999"); r.append(ok((await L.get_user(bot.base, U))["xp"] == 0, "!subxp não passa de 0"))
    s = await cmd(bot, f"!addlevel {U} 5"); r.append(ok((await L.get_user(bot.base, U))["level"] == 5, "!addlevel (por ID)"))
    s = await cmd(bot, f"!sublevel <@{U}> 3"); r.append(ok((await L.get_user(bot.base, U))["level"] == 2, "!sublevel"))
    s = await cmd(bot, f"!setlevel <@{U}> 101"); r.append(ok("0 a 100" in s, "!setlevel recusa 101"))
    s = await cmd(bot, f"!setxp <@{U}> 4675"); r.append(ok((await L.get_user(bot.base, U))["level"] == 10, "!setxp 4675 = nível 10"))
    s = await cmd(bot, f"!resetxp <@{U}>"); r.append(ok((await L.get_user(bot.base, U))["xp"] == 0, "!resetxp"))
    s = await cmd(bot, f"!setlevel <@{U}> 40", roles=(), lvl=0); r.append(ok("não tem permissão" in s, "sem cargo autorizado: recusado"))
    s = await cmd(bot, f"!setlevel <@{U}> 40", roles=(), lvl=5); r.append(ok("nível 40" in s, "Command Creator (.env) passa"))
    # boost
    s = await cmd(bot, f"!xpboost <@{U}> 50"); r.append(ok((await L.get_user(bot.base, U))["boost"] == 50, "!xpboost usuário 50%"))
    s = await cmd(bot, "!xpboost @everyone 25"); r.append(ok(await L.get_server_boost(bot.base, 555) == 25, "!xpboost @everyone 25%"))
    s = await cmd(bot, f"!xpboost <@{U}> 150"); r.append(ok("Uso" in s, "!xpboost recusa >100"))
    s = await cmd(bot, f"!xpboost ver {U}"); r.append(ok("total **+75%**" in s, "!xpboost ver: 50% + 25% = 75%"))
    s = await cmd(bot, f"!xpboost <@{U}> 0"); r.append(ok((await L.get_user(bot.base, U))["boost"] == 0, "!xpboost 0 remove"))
    # jogador
    s = await cmd(bot, "!level", roles=()); r.append(ok(hasattr(s, "description") and "Nível" in s.description, "!level mostra o cartão"))
    await L.set_level(bot.base, 31, 12)
    s = await cmd(bot, "!top", roles=()); r.append(ok("<@%d>" % U in s.description or "<@31>" in s.description, "!top lista o ranking"))
    # ---- integração: Reset Status (do zip) usa o nível no lugar dos cargos de nível
    zip_path = ROOT / "comandos.zip"
    if not zip_path.exists():
        print("SKIP integração com !rs (comandos.zip ausente)")
    else:
        reg = load_commands(str(zip_path)); rs = next(c for c in reg.commands if c.token == "KbCPn")
        async def rodar(level, discord_roles=()):
            b = Bot()
            if level is not None: await L.set_level(b.base, U, level)
            await Run(Env(b, U, discord_roles), ExecStore(b.base), reg.libs).execute(rs.nodes)
            v = await b.base.load_scope("user", str(U)); return v.get("hp"), v.get("chakra")
        r.append(ok(await rodar(40) == ("12000", "6000"), "!rs com nível 40 → 12000 HP / 6000 Chakra"))
        r.append(ok(await rodar(3) == ("2000", "1000"), "!rs com nível 3 → 2000 / 1000"))
        r.append(ok(await rodar(100) == ("32000", "16000"), "!rs com nível 100 → 32000 / 16000 (ID do zip incluído)"))
        r.append(ok(await rodar(3, discord_roles={1529861458475880508}) == ("2000", "1000"), "cargo Command Makers do Discord não dá mais HP 32000"))
        r.append(ok(await rodar(None) == ("2000", "1000"), "jogador novo (nível 0) → 2000 / 1000"))
    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
