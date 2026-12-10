"""!addryo / !subryo / !setryo (CC, comandos_loja/ryo_comandos.json)."""
import asyncio, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

REG = load_commands(None, extra=json.load(open(ROOT / "comandos_loja" / "ryo_comandos.json")))
ME, OUT = "111", "222"
ok = bad = 0


def t(n, c, extra=""):
    global ok, bad
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); ok += bool(c); bad += (not c)


class Env:
    guild_id, channel_id, message_id = "g", "c", "m"
    def __init__(self, text, mentions=()):
        self.author_id, self.message_text, self.button_id, self.mention_ids = ME, text, "", list(mentions)
    async def has_role(self, u, r): return False
    async def username(self, u): return f"user{u}"
    async def nickname(self, u): return f"nick{u}"
    async def avatar(self, u): return "x"
    def server_name(self): return "S"
    def custom_emoji(self, k): return f"<:{k}:1>"


async def cmd(base, text, mentions=()):
    cmds, args = REG.match_word(text)
    res = await Run(Env(args, mentions), ExecStore(base, uid=ME, label="t"), REG.libs).execute(cmds[0].nodes)
    await asyncio.sleep(0)
    return res


async def saldo(base, uid):
    return (await base.load_scope("user", uid)).get("ryo")


async def main():
    b = MemoryStore()
    r = await cmd(b, "!addryo 500")
    t("add: soma 500 (saldo vazio = 0)", await saldo(b, ME) == "500", await saldo(b, ME))
    t("add: embed com título e saldo", "Ryo" in (r.embed or {}).get("title", "") and "500" in str((r.embed or {}).get("footer")), r.embed)
    await cmd(b, "!addryo abc"); await cmd(b, "!addryo")
    t("add: valor inválido não altera", await saldo(b, ME) == "500")
    await cmd(b, "!subryo 200")
    t("sub: tira 200", await saldo(b, ME) == "300", await saldo(b, ME))
    await cmd(b, "!subryo 9999")
    t("sub: não deixa ficar negativo", await saldo(b, ME) == "300", await saldo(b, ME))
    await cmd(b, "!setryo 50")
    t("set: define 50", await saldo(b, ME) == "50", await saldo(b, ME))
    await cmd(b, "!addryo <@222> 70", [OUT])
    t("add em outro jogador: só ele muda", await saldo(b, OUT) == "70" and await saldo(b, ME) == "50", (await saldo(b, OUT), await saldo(b, ME)))
    await cmd(b, "!setryo <@222> 10", [OUT])
    await cmd(b, "!subryo <@222> 3", [OUT])
    t("set/sub em outro jogador", await saldo(b, OUT) == "7", await saldo(b, OUT))
    t("todos exigem permissão 3", all(c.minperms == 3 for c in [REG.match_word(f"!{o}ryo 1")[0][0] for o in ("add", "sub", "set")]))

asyncio.run(main())
print(f"{ok}/{ok + bad} passaram"); sys.exit(1 if bad else 0)
