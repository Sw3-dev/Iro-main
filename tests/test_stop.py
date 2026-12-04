"""$stop: igual ao CC real (confirmado por teste no CC). Só $stop[...] COM colchetes para o comando;
$stop SEM colchetes é ignorado, como no CC. Este teste existe para ninguém "corrigir" isso sem testar no CC antes."""
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ccpy.parser import parse
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

class E:
    guild_id = channel_id = message_id = "x"; author_id = "1"; message_text = ""; button_id = ""; mention_ids = []

async def rodar(code):
    return await Run(E(), ExecStore(MemoryStore()), {}).execute(parse(code))

ok = bad = 0
def t(n, c):
    global ok, bad
    print(("PASS " if c else "FAIL ") + n); ok += bool(c); bad += (not c)

async def main():
    r = await rodar("antes $stop depois")
    t("$stop SEM colchetes é ignorado (igual ao CC)", r.stop is None and "depois" in (r.content or ""))
    r = await rodar("antes $stop[] depois")
    t("$stop[] COM colchetes para o comando", r.stop is not None)
    r = await rodar("$stop[mensagem]")
    t("$stop[texto] guarda o texto", r.stop is not None and r.stop.get("content") == "mensagem")
    r = await rodar("$if[1==1]\n$stop[x]\n$endIf\n$description[y]")
    t("$stop[...] dentro de $if para antes do resto", r.stop is not None and r.embed.get("description") != "y")
    r = await rodar("$if[1==2]\n$stop[x]\n$endIf\ndepois")
    t("$if falso não para", r.stop is None and "depois" in r.content)

asyncio.run(main())
print(f"\n{ok}/{ok + bad} passaram"); sys.exit(1 if bad else 0)
