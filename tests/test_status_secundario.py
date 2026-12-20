"""Status Secundário (botão do !status): o campo Alinhamento mostra o título gravado pelo !reputação (alignmentTitulo)
e os pontos de reputação (alignment) de quem é mostrado. Usa o comandos.zip do projeto (se não existir, o teste é pulado)."""
import asyncio, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

ZIP = ROOT / "comandos.zip"
if not ZIP.exists():
    print("comandos.zip não encontrado: teste pulado"); sys.exit(0)
NOVO = json.loads((ROOT / "comandos_corrigidos" / "Status Secundário-25JCo.json").read_text("utf-8"))
REG_ANTIGO = load_commands(ZIP)
REG = load_commands(ZIP, extra=[NOVO])
ME, OUTRO = "111", "222"

ok = bad = 0
def t(n, c):
    global ok, bad
    print(("PASS " if c else "FAIL ") + n); ok += bool(c); bad += (not c)

class Env:
    guild_id, channel_id, message_id = "g", "c", "m"
    def __init__(self, author=ME, text="", button="", mentions=()):
        self.author_id, self.message_text, self.button_id, self.mention_ids = author, text, button, list(mentions)
        self.replies = []
    async def has_role(self, u, r): return False
    async def username(self, u): return f"user{u}"
    async def nickname(self, u): return f"nick{u}"
    async def avatar(self, u): return f"https://cdn/{u}.png"
    def server_name(self): return "S"
    def custom_emoji(self, k): return f"<:{k}:1>"
    async def interaction_reply(self, spec): self.replies.append(spec); return "r1"
    async def edit_buttons(self, *a): pass

async def clicar(reg, base, quem=ME, dono=ME):
    cmd = reg.match_button(f"statussecundario-{dono}")[0]
    env = Env(author=quem, button=f"statussecundario-{dono}")
    res = await Run(env, ExecStore(base), reg.libs, cmd_key=cmd.filename).execute(cmd.nodes)
    return res, env

def titulo(res):
    d = (res.embed or {}).get("description", "")
    return d.split("Alinhamento:__** ")[1].split("\n")[0].strip() if "Alinhamento:__** " in d else None

async def novo_base(tit_me=None, tit_outro=None, marcado=ME):
    b = MemoryStore()
    rows = [("user", ME, "mençaousuariomarcado", marcado), ("user", ME, "nome", "Eu"), ("user", OUTRO, "nome", "Outro")]
    if tit_me is not None: rows.append(("user", ME, "alignmenttitulo", tit_me))
    if tit_outro is not None: rows.append(("user", OUTRO, "alignmenttitulo", tit_outro))
    await b.upsert_many(rows)
    return b


async def main():
    # o defeito original: o título não acompanhava o que a staff definia (o !align set em outro jogador não mexia no título)
    b = await novo_base(tit_me="Neutro")
    await b.upsert_many([("user", ME, "alignment", "25")])
    res, _ = await clicar(REG_ANTIGO, b)
    t("ANTES: reputação 25 com título gravado 'Neutro' não mostrava 'Perfeito' (defeito confirmado)", titulo(res) != "Perfeito")

    for tit in ("Perfeito", "Levemente Negativo", "Inimigo Declarado"):
        res, _ = await clicar(REG, await novo_base(tit_me=tit))
        t(f"título gravado '{tit}' aparece no Status Secundário", titulo(res) == tit)

    res, _ = await clicar(REG, await novo_base())
    t("sem título gravado -> Neutro (e não 'undefined')", titulo(res) == "Neutro")
    b = await novo_base(tit_me="Irredimível")
    await b.upsert_many([("user", ME, "alignment", "-25")])
    res, _ = await clicar(REG, b)
    t("mostra título e pontos (Irredimível, -25)", titulo(res) == "Irredimível" and "**__Reputação:__** -25" in res.embed["description"])
    res, _ = await clicar(REG, await novo_base())
    t("sem pontos gravados mostra 0", "**__Reputação:__** 0" in res.embed["description"])

    res, _ = await clicar(REG, await novo_base(tit_me="Hostil", tit_outro="Aliado", marcado=OUTRO))
    t("status de jogador marcado mostra o título dele", titulo(res) == "Aliado")

    res, _ = await clicar(REG, await novo_base(tit_me="Simpático", marcado="undefined"))
    t("marcação 'undefined' usa quem clicou (sem erro)", titulo(res) == "Simpático")

    b = await novo_base(tit_me="Perfeito")
    res, env = await clicar(REG, b, quem=OUTRO, dono=ME)
    t("quem não é o dono recebe o aviso 'Só quem usou !status...'", "Só quem usou !status" in str(env.replies))

    b = await novo_base(tit_me="Suspeito")
    await clicar(REG, b)
    t("o botão não reescreve o título gravado", (await ExecStore(b).get("user", ME, "alignmenttitulo")) == "Suspeito")

asyncio.run(main())
print(f"\n{ok}/{ok + bad} passaram"); sys.exit(1 if bad else 0)
