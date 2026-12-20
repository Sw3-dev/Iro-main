"""!reputação: só ADM, pontos -25..25 → título pela faixa, escolha pelo título (sem acento / começo), mostra e lista.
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


# ---- faixas
t("faixas cobrem -25..25 sem buraco nem sobreposição",
  sorted(p for f in R.FAIXAS for p in range(f[3], f[4] + 1)) == list(range(-25, 26)))
for p, nome in [(25, "Perfeito"), (24, "Honrado"), (20, "Honrado"), (19, "Aliado"), (10, "Simpático"), (9, "Levemente Positivo"),
                (4, "Neutro"), (0, "Neutro"), (-1, "Levemente Negativo"), (-5, "Levemente Negativo"), (-6, "Suspeito"),
                (-11, "Hostil"), (-16, "Perigoso"), (-20, "Perigoso"), (-21, "Inimigo Declarado"), (-24, "Inimigo Declarado"),
                (-25, "Irredimível")]:
    t(f"{p:>4} pontos -> {nome}", R.faixa_por_pontos(p)[0] == nome)
t("pontos gravados inválidos/vazios = 0; fora da faixa é limitado", R.pontos_de({}) == 0 and R.pontos_de({"alignment": "x"}) == 0
  and R.pontos_de({"alignment": "-40"}) == -25)

# ---- resolver
t("nome exato", R.resolver("Honrado")[0] == "Honrado")
t("sem acento e minúsculo", R.resolver("irredimivel")[0] == "Irredimível")
t("começo único", R.resolver("inimigo")[0] == "Inimigo Declarado")
t("com espaços", R.resolver("levemente neg")[0] == "Levemente Negativo")
t("começo ambíguo = None", R.resolver("levemente") is None)
t("desconhecido = None", R.resolver("xyz") is None and R.resolver("") is None)
t("limiar: Honrado 20, Suspeito -6, Irredimível -25, Neutro 0",
  [R.limiar(R.resolver(n)) for n in ("honrado", "suspeito", "irredimivel", "neutro")] == [20, -6, -25, 0])


async def main():
    bot = Bot()
    us = lambda: bot.base.load_scope("user", ALVO)
    m = Msg(3)
    await R.handle(bot, m, [f"<@{ALVO}>", "10"], level_of, say)
    t("sem Administrador: recusa e não grava", "permissão" in saida(m) and await us() == {})

    m = Msg(4)
    await R.handle(bot, m, [], level_of, say)
    t("sem marcar: lista as faixas", "Irredimível" in saida(m) and "[set|add|sub]" in saida(m))

    m = Msg(4)
    await R.handle(bot, m, [f"<@{ALVO}>"], level_of, say)
    t("mostrar jogador sem nada gravado = 0 / Neutro", "Neutro" in saida(m) and "**0**" in saida(m))

    m = Msg(4)
    await R.handle(bot, m, [f"<@{ALVO}>", "-25"], level_of, say)
    d = await us()
    t("pontos -25 gravam Irredimível", d.get("alignment") == "-25" and d.get("alignmenttitulo") == "Irredimível", d)
    t("embed mostra antes → depois e a troca de título", "0 → **-25**" in saida(m) and "(Neutro → Irredimível)" in saida(m), saida(m))

    m = Msg(5)
    await R.handle(bot, m, [ALVO, "honrado"], level_of, say)
    d = await us()
    t("título direto põe os pontos no início da faixa", d.get("alignment") == "20" and d.get("alignmenttitulo") == "Honrado" and "📈" in saida(m), d)

    m = Msg(4)
    await R.handle(bot, m, [f"<@{ALVO}>", "23"], level_of, say)
    await R.handle(bot, m, [f"<@{ALVO}>", "Honrado"], level_of, say)
    t("título da faixa em que já está mantém os pontos", (await us()).get("alignment") == "23")

    m = Msg(4)
    await R.handle(bot, m, [f"<@{ALVO}>", "sub", "5"], level_of, say)
    t("sub 5: 23 -> 18 (Aliado)", (await us()).get("alignment") == "18" and (await us()).get("alignmenttitulo") == "Aliado" and "📉" in saida(m))
    await R.handle(bot, m, ["add", f"<@{ALVO}>", "4"], level_of, say)
    t("add 4 (modo antes da menção): 18 -> 22", (await us()).get("alignment") == "22")
    await R.handle(bot, m, [f"<@{ALVO}>", "add", "10"], level_of, say)
    t("add passa do teto: limita em 25 (Perfeito)", (await us()).get("alignment") == "25" and (await us()).get("alignmenttitulo") == "Perfeito")
    await R.handle(bot, m, [f"<@{ALVO}>", "SUB", "60"], level_of, say)
    t("sub passa do piso: limita em -25 (Irredimível)", (await us()).get("alignment") == "-25" and (await us()).get("alignmenttitulo") == "Irredimível")
    await R.handle(bot, m, [f"<@{ALVO}>", "set", "23"], level_of, say)
    t("set 23 explícito", (await us()).get("alignment") == "23")
    await R.handle(bot, m, [f"<@{ALVO}>", "add", "honrado"], level_of, say)
    t("add com título avisa e não grava", "Use um número" in saida(m) and (await us()).get("alignment") == "23")

    for ruim, aviso in (("26", "vai de -25 a 25"), ("-30", "vai de -25 a 25"), ("abc", "nem um título")):
        m = Msg(4)
        await R.handle(bot, m, [f"<@!{ALVO}>", ruim], level_of, say)
        t(f"'{ruim}' avisa e não grava", aviso in saida(m) and (await us()).get("alignment") == "23", saida(m))


asyncio.run(main())
print(f"\n{sum(res)}/{len(res)} passaram"); sys.exit(0 if all(res) else 1)
