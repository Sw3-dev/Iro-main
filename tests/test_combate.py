"""Testes do gasto de chakra: registro do último gasto e !anular."""
import asyncio
import sys
import types
from pathlib import Path

try:
    import discord  # noqa: F401
except ImportError:
    d = types.ModuleType("discord")
    d.Embed = type("Embed", (), {"__init__": lambda s, **k: None, "add_field": lambda s, **k: None})
    d.Colour = lambda v: v
    d.File = lambda fp, name: types.SimpleNamespace(fp=fp, name=name)
    sys.modules["discord"] = d

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import natives
from test_parity import FakeEnv, REG
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

ME = "111"


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


class Msg:
    def __init__(self):
        self.author, self.sent = types.SimpleNamespace(id=int(ME)), []

    async def reply(self, text=None, embed=None, mention_author=False):
        self.sent.append(text)


class Bot:
    def __init__(self, base):
        self.base, self.locks = base, {}


async def rodar(base, trigger):
    cmds, args = REG.match_word(trigger)
    store = ExecStore(base, uid=ME, label=cmds[0].filename)
    return await Run(FakeEnv(args), store, REG.libs).execute(cmds[0].nodes)


async def main():
    r = []
    base = MemoryStore()
    await base.upsert_many([("user", ME, "chakra", "5000"), ("user", ME, "danoextra", "1.1")])

    await rodar(base, "!zushi 1")
    v = await base.load_scope("user", ME)
    r += [ok(v["chakra"] == "3750", "chakra 5000 -> 3750"),
          ok(v["ultimogasto"] == "1250" and v["ultimogasto_cmd"] == "Gravidade" and v["ultimogasto_ts"].isdigit(),
             "ultimogasto/cmd/ts gravados")]

    b2 = MemoryStore()
    await b2.upsert_many([("user", ME, "chakra", "100")])
    ex = ExecStore(b2, uid=ME, label="Cura")
    await ex.set("user", ME, "chakra", "900")
    await ex.flush()
    r.append(ok("ultimogasto" not in await b2.load_scope("user", ME), "ganho de chakra não gera registro"))

    bot, m = Bot(base), Msg()
    await base.upsert_many([("user", ME, "chakra", "3000")])      # mudou no meio: soma, não seta
    await natives._anular(bot, m)
    v = await base.load_scope("user", ME)
    r += [ok(v["chakra"] == "4250" and v["ultimogasto"] == "0", "!anular soma o gasto ao chakra atual e zera o registro"),
          ok("Gravidade" in m.sent[0], "!anular cita o comando")]
    await natives._anular(bot, m)
    r.append(ok("Não há" in m.sent[1] and (await base.load_scope("user", ME))["chakra"] == "4250", "!anular duas vezes não devolve de novo"))

    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)