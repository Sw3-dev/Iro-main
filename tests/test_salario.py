"""Salário (!salario): só a patente mais alta conta, valores/XP, cooldown de 7 dias, reset individual e global, forçar e permissão de ADM.
Sem rede e sem Discord de verdade: MemoryStore e membros/mensagens falsos."""
import asyncio, sys, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class _Obj:
    def __init__(self, *a, **k): self.__dict__.update(k); self.args = a
    def set_footer(self, **k): self.footer = k.get("text")


try:
    import discord  # noqa
except ImportError:
    sys.modules["discord"] = types.SimpleNamespace(Embed=_Obj, Colour=int)
import salario as S
from ccpy import levels
from ccpy.store import MemoryStore

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


GENIN, CHUNNIN, RENEGADO, JOUNNIN, ELITE, ANBU, AKATSUKI = (1134285244346929233, 1134285245114499073, 1134285252957847672,
                                                            1134285247027085454, 1134285247962423356, 1134285249862443048, 1162522116797780098)


def membro(uid, *cargos, admin=False):
    return types.SimpleNamespace(id=uid, mention=f"<@{uid}>", roles=[types.SimpleNamespace(id=c) for c in cargos],
                                 guild_permissions=types.SimpleNamespace(administrator=admin))


class Bot:
    def __init__(self): self.base = MemoryStore(); self.locks = None


class Msg:
    def __init__(self, autor, membros=()):
        self.author = autor
        todos = {m.id: m for m in (autor, *membros)}
        self.guild = types.SimpleNamespace(id=1, get_member=todos.get)
        self.replies = []


async def say(m, text=None, embed=None): m.replies.append(dict(text=text, embed=embed))


def desc(m): return getattr(m.replies[-1]["embed"], "description", "") or m.replies[-1]["text"] or ""


# ---- faixa: só a mais alta conta
t("Genin+Chunnin+Anbu paga só Anbu", S.faixa_do(membro(1, GENIN, CHUNNIN, ANBU))[0] == "Anbu")
t("Renegado = faixa do Chunnin", S.faixa_do(membro(1, RENEGADO))[1][1:4] == (1500, 20, 0))
t("Akatsuki é Alto Escalão", S.faixa_do(membro(1, AKATSUKI, ELITE))[1][1:4] == (10000, 75, 10000))
t("sem patente = None", S.faixa_do(membro(1, 123)) is None)
t("XP só do Jounnin de Elite para cima", [f[3] > 0 for f in S.FAIXAS] == [True, True, True, False, False, False])


async def main():
    bot = Bot()
    T0 = 1_700_000_000
    anbu = membro(10, GENIN, CHUNNIN, ANBU)
    e = await S.pagar(bot, anbu, agora=T0)
    us = await bot.base.load_scope("user", "10")
    t("paga Ryo e S-Token da faixa mais alta (uma vez)", us.get("ryo") == "7500" and us.get("s-token") == "45" and "sryo" not in us, us)
    t("XP = Ryo para Anbu", (await levels.get_user(bot.base, "10"))["xp"] == 7500)
    t("embed: título e próximo salário", e.title == "Salário (Anbu)" and "Salário Recebido!" in e.description
      and f"<t:{T0 + S.COOLDOWN}:R>" in e.description, e.description)

    e = await S.pagar(bot, anbu, agora=T0 + 3600)
    us = await bot.base.load_scope("user", "10")
    t("em cooldown não paga e avisa a data", us.get("ryo") == "7500" and "já recebido" in e.description and f"<t:{T0 + S.COOLDOWN}:R>" in e.description)
    await S.pagar(bot, anbu, agora=T0 + S.COOLDOWN)
    t("após 7 dias paga de novo", (await bot.base.load_scope("user", "10")).get("ryo") == "15000")

    genin = membro(11, GENIN)
    await bot.base.upsert_many([("user", "11", "s-token", "2.5")])
    await S.pagar(bot, genin, agora=T0)
    us = await bot.base.load_scope("user", "11")
    t("Genin: sem XP e saldo decimal preservado", us.get("s-token") == "12.5" and "sryo" not in us and us.get("ryo") == "500"
      and (await levels.get_user(bot.base, "11"))["xp"] == 0, us)
    t("sem patente não paga", "não tem uma patente" in (await S.pagar(bot, membro(12), agora=T0)).description)

    # comandos: permissão, reset individual/global, forçar
    m = Msg(genin)
    await S.handle(bot, m, ["reset", "<@10>"], say)
    t("não-ADM não reseta", "Administrador" in desc(m))
    adm = membro(99, admin=True)
    m = Msg(adm, [genin, anbu])
    await S.handle(bot, m, ["reset", "<@11>"], say)
    t("ADM reseta um jogador", (await bot.base.load_scope("user", "11")).get(S.VAR_EM) == "0")
    await S.handle(bot, m, ["reset", "todos"], say)
    t("reset global libera quem estava em cooldown", S.proximo(await bot.base.load_scope("user", "10"), await S._reset_global(bot.base)) == 0)
    await S.handle(bot, m, ["forcar", "<@10>"], say)
    t("forçar paga o marcado", (await bot.base.load_scope("user", "10")).get("ryo") == "22500" and "Recebido" in desc(m))
    await S.handle(bot, m, ["forcar", "<@10>"], say)
    t("forçar paga mesmo em cooldown", (await bot.base.load_scope("user", "10")).get("ryo") == "30000")
    m = Msg(genin)
    await S.handle(bot, m, ["forcar"], say)
    t("não-ADM não força", "Administrador" in desc(m))


asyncio.run(main())
print(f"\n{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
