"""!instancia: mostra PID, máquina, pasta e armazenamento desta cópia (para achar o bot duplicado)."""
import asyncio, os, sys, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    import discord  # noqa
except ImportError:
    sys.modules["discord"] = types.SimpleNamespace(Embed=object, Colour=int, ButtonStyle=types.SimpleNamespace(), ui=types.SimpleNamespace(View=object, Button=object, Modal=object), File=object, HTTPException=Exception)
import natives

ok = bad = 0
def t(n, c):
    global ok, bad
    print(("PASS " if c else "FAIL ") + n); ok += bool(c); bad += (not c)

class Msg:
    def __init__(self, cmd): self.content, self.author, self.respostas = cmd, types.SimpleNamespace(id=1, roles=[]), []
    async def reply(self, text=None, **kw): self.respostas.append(text)

class Bot: base = type("SplitStore", (), {})()

async def main():
    m = Msg("!instancia")
    tratou = await natives.handle(Bot, m, lambda a: 5)
    r = m.respostas[-1] if m.respostas else ""
    t("!instancia é tratado como comando nativo", tratou is True)
    t("mostra o PID desta cópia", f"`{os.getpid()}`" in r)
    t("mostra a pasta e o armazenamento", str(ROOT) in r and "SplitStore" in r)
    m = Msg("!instância")
    await natives.handle(Bot, m, lambda a: 5)
    t("aceita também !instância (com acento)", bool(m.respostas) and "PID" in m.respostas[-1])
    m = Msg("!instancia")
    await natives.handle(Bot, m, lambda a: 1)
    t("quem não é staff recebe recusa e nenhuma informação", "permissão" in m.respostas[-1] and "PID" not in m.respostas[-1])

asyncio.run(main())
print(f"\n{ok}/{ok + bad} passaram"); sys.exit(1 if bad else 0)
