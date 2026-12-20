"""!reputação: só ADM, resolve o título (sem acento / começo), grava alignmentTitulo (+ número da faixa), mostra e lista.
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
import reputacao as R
from ccpy.store import MemoryStore

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


ADM, JOG, ALVO = 1, 2, "333333333333333333"
level_of = lambda m: m.nivel


class Bot:
    def __init__(self): self.base = MemoryStore(); self.locks = None


class Msg:
    def __init__(self, nivel): self.author = types.SimpleNamespace(id=nivel, nivel=nivel); self.replies = []


async def say(m, text=None, embed=None): m.replies.append(dict(text=text, embed=embed))


def saida(m):
    r = m.replies[-1]
    return (r["text"] or "") + (getattr(r["embed"], "title", "") or "") + (getattr(r["embed"], "description", "") or "")


# ---- resolver
t("nome exato", R.resolver("Honrado")[0] == "Honrado")
t("sem acento e minúsculo", R.resolver("simpatico")[0] == "Simpático")
t("começo único", R.resolver("inimigo")[0] == "Inimigo Declarado")
t("com espaços", R.resolver("levemente neg")[0] == "Levemente Negativo")
t("começo ambíguo = None", R.resolver("levemente") is None)
t("desconhecido = None", R.resolver("xyz") is None and R.resolver("") is None)
t("título vazio/desconhecido no escopo = Neutro", R.titulo_de({})[0] == "Neutro" and R.titulo_de({"alignmenttitulo": "??"})[0] == "Neutro")
# o número gravado cai na mesma faixa do título (o Status Secundário antigo recalcula o título pelo número)
faixa = lambda a: next((n for n, _, _, v in R.TITULOS[:-1] if a >= v), "Inimigo Declarado")
t("número de cada título cai na faixa dele", all(faixa(v) == n for n, _, _, v in R.TITULOS))


async def main():
    bot = Bot()
    m = Msg(3)
    await R.handle(bot, m, [f"<@{ALVO}>", "perfeito"], level_of, say)
    t("sem Administrador: recusa e não grava", "permissão" in saida(m) and await bot.base.load_scope("user", ALVO) == {})

    m = Msg(4)
    await R.handle(bot, m, [], level_of, say)
    t("sem marcar: lista os títulos", "Inimigo Declarado" in saida(m) and "!reputação @jogador" in saida(m))

    m = Msg(4)
    await R.handle(bot, m, [f"<@{ALVO}>"], level_of, say)
    t("mostrar jogador sem título = Neutro", "Neutro" in saida(m))

    m = Msg(4)
    await R.handle(bot, m, [f"<@{ALVO}>", "inimigo"], level_of, say)
    us = await bot.base.load_scope("user", ALVO)
    t("define título e número da faixa", us.get("alignmenttitulo") == "Inimigo Declarado" and us.get("alignment") == "-21", us)
    t("embed mostra antes → depois e desceu", "Neutro → 💀 **Inimigo Declarado**" in saida(m) and "📉" in saida(m), saida(m))

    m = Msg(5)
    await R.handle(bot, m, [ALVO, "Honrado"], level_of, say)
    us = await bot.base.load_scope("user", ALVO)
    t("Command Creator e ID numérico funcionam; subiu", us.get("alignmenttitulo") == "Honrado" and "📈" in saida(m))

    m = Msg(4)
    await R.handle(bot, m, [f"<@!{ALVO}>", "abc"], level_of, say)
    t("título inválido avisa e não grava", "não encontrado" in saida(m)
      and (await bot.base.load_scope("user", ALVO)).get("alignmenttitulo") == "Honrado")


asyncio.run(main())
print(f"\n{sum(res)}/{len(res)} passaram"); sys.exit(0 if all(res) else 1)
