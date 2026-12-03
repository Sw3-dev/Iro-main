"""UserLocks: não cresce para sempre e nunca solta um lock em uso."""
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ccpy.locks import UserLocks

ok = bad = 0
def t(n, c):
    global ok, bad
    print(("PASS " if c else "FAIL ") + n); ok += bool(c); bad += (not c)

async def main():
    L = UserLocks(limite=50)
    a = L.setdefault(1, asyncio.Lock())
    t("devolve sempre o mesmo lock do mesmo jogador", L.setdefault(1, asyncio.Lock()) is a)
    for i in range(2, 500):
        L.setdefault(i, asyncio.Lock())
    t("não passa muito do limite com 500 jogadores", len(L) <= 51)

    L = UserLocks(limite=5)
    seg = L.setdefault("preso", asyncio.Lock())
    await seg.acquire()
    for i in range(100):
        L.setdefault(i, asyncio.Lock())
    t("lock em uso nunca é descartado", L.get("preso") is seg and seg.locked())
    t("o mesmo jogador continua recebendo o mesmo lock", L.setdefault("preso", asyncio.Lock()) is seg)

    # quem está na fila de um lock travado também o mantém vivo
    espera = asyncio.create_task(seg.acquire()); await asyncio.sleep(0)
    for i in range(100, 200):
        L.setdefault(i, asyncio.Lock())
    t("lock com fila esperando é mantido", L.get("preso") is seg)
    seg.release(); await espera; seg.release()
    t("limpar() solta os livres", L.limpar() >= 1 and "preso" not in L)

    # comportamento de uso real: dois comandos do mesmo jogador não correm em paralelo
    L = UserLocks(limite=3); ordem = []
    async def cmd(nome):
        async with L.setdefault(7, asyncio.Lock()):
            ordem.append(nome + ":ini"); await asyncio.sleep(0.02); ordem.append(nome + ":fim")
    await asyncio.gather(cmd("a"), cmd("b"))
    t("dois comandos do mesmo jogador rodam um de cada vez", ordem == ["a:ini", "a:fim", "b:ini", "b:fim"])

asyncio.run(main())
print(f"\n{ok}/{ok + bad} passaram"); sys.exit(1 if bad else 0)
