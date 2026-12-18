"""Recompensas (!recompensar): parse de valores, IDs 001-999, aplicar (S-Token/S-Ryo/XP/Ryo), recebidos, editar/remover, permissão.
Sem rede e sem Discord de verdade (stub): usa MemoryStore e um bot/mensagem falsos."""
import asyncio, sys, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class _Obj:
    def __init__(self, *a, **k): self.__dict__.update(k); self.children = []; self.args = a
    def add_item(self, i): self.children.append(i)
    def set_footer(self, **k): self.footer = k.get("text")


try:
    import discord  # noqa
except ImportError:
    ui = types.SimpleNamespace(View=_Obj, Button=_Obj, Modal=_Obj, TextInput=lambda **k: types.SimpleNamespace(value=k.get("default") or "", **k),
                               button=lambda **k: (lambda f: f))
    sys.modules["discord"] = types.SimpleNamespace(ui=ui, Embed=_Obj, Colour=int, TextStyle=types.SimpleNamespace(short=1, paragraph=2),
                                                   ButtonStyle=types.SimpleNamespace(danger=1, success=2, secondary=3, primary=4))
import recompensas as R
from ccpy import levels
from ccpy.store import MemoryStore

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


def run(c):
    return asyncio.run(c)


class Bot:
    def __init__(self): self.base = MemoryStore(); self.locks = None
    def get_user(self, i): return None
    async def fetch_user(self, i): raise RuntimeError("sem DM")


class Msg:
    def __init__(self, guild=1):
        self.author = types.SimpleNamespace(id=9)
        self.guild = types.SimpleNamespace(id=guild, name="G")
        self.channel = types.SimpleNamespace(id=5)
        self.replies = []
    async def reply(self, *a, **k): self.replies.append(k); return types.SimpleNamespace(edit=None)


async def say(m, text=None, embed=None): m.replies.append(dict(text=text, embed=embed))


# ---- parse
t("valor vazio = 0", R.parse_valor("") == 0)
t("valor 1.500 / 2k / 1,500", R.parse_valor("1.500") == 1500 and R.parse_valor("2k") == 2000 and R.parse_valor("1,500") == 1500)
for ruim in ("-5", "1.5", "abc", "10 000x", str(10 ** 10)):
    try: R.parse_valor(ruim); t(f"rejeita {ruim!r}", False)
    except R.ErroForm: t(f"rejeita {ruim!r}", True)
t("ler_valores com defaults 0", R.ler_valores({"xp": "50"}) == dict(stoken=0, sryo=0, xp=50, ryo=0))
t("parse_id", R.parse_id("007") == 7 and R.parse_id("999") == 999 and R.parse_id("0") is None and R.parse_id("1000") is None
  and R.parse_id("123456789012345678") is None and R.parse_id("lista") is None)
t("jogadores: menções e IDs únicos", R.jogadores("<@123456789012345678> <@!223456789012345678> 123456789012345678 x") == [123456789012345678, 223456789012345678])
t("cod com zeros", R.cod(7) == "007" and R.cod(123) == "123")
t("resumo só o que é > 0", "XP" in R.resumo(dict(xp=5)) and "S-Ryo" not in R.resumo(dict(xp=5)) and "vazia" in R.resumo({}))

# ---- store: IDs
async def ids():
    b = Bot()
    a = await b.base.recompensa_criar(dict(guild_id="1", nome="A", stoken=0, sryo=0, xp=0, ryo=0))
    c = await b.base.recompensa_criar(dict(guild_id="1", nome="B", stoken=0, sryo=0, xp=0, ryo=0))
    t("IDs automáticos 1, 2", (a["id"], c["id"]) == (1, 2))
    await b.base.recompensa_remover(1)
    d = await b.base.recompensa_criar(dict(guild_id="1", nome="C", stoken=0, sryo=0, xp=0, ryo=0))
    t("menor ID livre é reaproveitado", d["id"] == 1)
    for i in range(3, 1000):
        await b.base.recompensa_criar(dict(guild_id="1", nome=f"n{i}", stoken=0, sryo=0, xp=0, ryo=0))
    t("999 IDs em uso: devolve None", await b.base.recompensa_criar(dict(guild_id="1", nome="x")) is None)
    t("lista filtra por servidor", len(await b.base.recompensa_listar(1)) == 999 and await b.base.recompensa_listar(2) == [])
run(ids())

# ---- aplicar
async def aplicar():
    b = Bot()
    await b.base.upsert_many([("user", "10", "sryo", "100"), ("user", "10", "ryo", "5")])
    r = await R.aplicar(b, 10, dict(stoken=3, sryo=50, xp=200, ryo=1000))
    us = await b.base.load_scope("user", "10")
    t("aplicar soma S-Ryo, S-Token (inexistente=0) e Ryo", (us["sryo"], us["s-token"], us["ryo"]) == ("150", "3", "1005"), us)
    t("aplicar soma XP e sobe nível", int(us["xp"]) == 200 and r["xp"]["level"] == levels.level_from_xp(200) and r["estado"] == "ok", us)
    r2 = await R.aplicar(b, 11, dict(stoken=0, sryo=0, xp=0, ryo=0))
    t("recompensa vazia não cria variáveis", r2["estado"] == "ok" and await b.base.load_scope("user", "11") == {})

    writes = []
    orig = b.base.upsert_many
    async def spy(rows): writes.append(list(rows)); return await orig(rows)
    b.base.upsert_many = spy
    await R.aplicar(b, 12, dict(stoken=1, sryo=2, xp=0, ryo=3))
    t("moedas numa única escrita", len(writes) == 1 and len(writes[0]) == 3, writes)

    async def quebra(rows): raise RuntimeError("banco fora")
    b.base.upsert_many = quebra
    r3 = await R.aplicar(b, 13, dict(stoken=1, sryo=0, xp=10, ryo=0))
    t("falha ao gravar moedas = 'falha' (nada pago)", r3["estado"] == "falha")
    b.base.upsert_many = orig

    async def xp_quebra(*a, **k): raise RuntimeError("xp fora")
    ant = levels.add_xp
    levels.add_xp = xp_quebra
    r4 = await R.aplicar(b, 14, dict(stoken=0, sryo=7, xp=10, ryo=0))
    levels.add_xp = ant
    t("XP falha com moedas pagas = 'parcial'", r4["estado"] == "parcial" and (await b.base.load_scope("user", "14"))["sryo"] == "7")
run(aplicar())

# ---- comandos
async def comandos():
    b = Bot()
    m = Msg()
    await R.handle(b, m, "!recompensar", "lista", None, say, False)
    t("não-staff é recusado", "Sem permissão" in m.replies[-1]["embed"].title)
    row = await b.base.recompensa_criar(dict(guild_id="1", nome="Torneio", stoken=1, sryo=2, xp=30, ryo=4, criado_por="9"))
    a, c = 111111111111111111, 222222222222222222

    m = Msg()
    await R.handle(b, m, "!recompensar", f"{row['id']} <@{a}> <@{c}>", None, say, True)
    ua, uc = await b.base.load_scope("user", str(a)), await b.base.load_scope("user", str(c))
    t("aplica a programada a todos", ua.get("sryo") == "2" and uc.get("s-token") == "1" and ua.get("ryo") == "4" and ua.get("xp") == "30", ua)
    t("registra quem recebeu", await b.base.recompensa_recebidos(row["id"]) == {str(a), str(c)})

    m = Msg()
    d = 333333333333333333
    await R.handle(b, m, "!recompensar", f"001 <@{a}> <@{d}>", None, say, True)
    ua, ud = await b.base.load_scope("user", str(a)), await b.base.load_scope("user", str(d))
    t("quem já recebeu é pulado (não paga em dobro)", ua.get("sryo") == "2" and ud.get("sryo") == "2", (ua, ud))
    t("novo jogador entra no registro", await b.base.recompensa_recebidos(1) == {str(a), str(c), str(d)})

    m = Msg()
    await R.handle(b, m, "!recompensar", f"001 <@{a}>", None, say, True)
    t("todos já receberam: nada muda", (await b.base.load_scope("user", str(a))).get("sryo") == "2")

    m = Msg()
    await R.handle(b, m, "!recompensar", f"500 <@{a}>", None, say, True)
    t("ID inexistente avisa", "Não existe" in m.replies[-1]["embed"].description)
    m = Msg(guild=2)
    await R.handle(b, m, "!recompensar", f"001 <@{a}>", None, say, True)
    t("recompensa de outro servidor não vale", (await b.base.load_scope("user", str(a))).get("sryo") == "2")

    # ver / lista / editar via store / remover
    await b.base.recompensa_editar(1, dict(nome="Novo", sryo=9))
    t("editar mantém quem já recebeu", (await b.base.recompensa_obter(1))["sryo"] == 9 and len(await b.base.recompensa_recebidos(1)) == 3)
    await b.base.recompensa_remover(1)
    t("remover apaga a recompensa e o histórico", await b.base.recompensa_obter(1) is None and await b.base.recompensa_recebidos(1) == set())

    # limite de jogadores
    m = Msg()
    muitos = " ".join(f"<@{100000000000000000 + i}>" for i in range(R.MAX_JOGADORES + 1))
    row2 = await b.base.recompensa_criar(dict(guild_id="1", nome="X", stoken=0, sryo=1, xp=0, ryo=0))
    await R.handle(b, m, "!recompensar", f"{row2['id']} {muitos}", None, say, True)
    t("acima do limite não aplica a ninguém", (await b.base.load_scope("user", "100000000000000000")) == {})
run(comandos())

print(f"\n{sum(res)}/{len(res)} ok")
sys.exit(0 if all(res) else 1)
