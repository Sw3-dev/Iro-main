"""Status Secundário (botão do !status): o título de Alinhamento tem que acompanhar a reputação de quem é mostrado.
Também testa o comando temporário !talign. Usa o comandos.zip do projeto (se não existir, o teste é pulado)."""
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
TESTE = json.loads((ROOT / "comandos_teste" / "Teste Alinhamento-tali1.json").read_text("utf-8"))
REG_ANTIGO = load_commands(ZIP)
REG = load_commands(ZIP, extra=[NOVO, TESTE])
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

async def novo_base(ali_me=None, ali_outro=None, marcado=ME):
    b = MemoryStore()
    rows = [("user", ME, "mençaousuariomarcado", marcado), ("user", ME, "nome", "Eu"), ("user", OUTRO, "nome", "Outro")]
    if ali_me is not None: rows.append(("user", ME, "alignment", str(ali_me)))
    if ali_outro is not None: rows.append(("user", OUTRO, "alignment", str(ali_outro)))
    await b.upsert_many(rows)
    return b

FAIXAS = [(100, "Perfeito"), (25, "Perfeito"), (24, "Honrado"), (20, "Honrado"), (19, "Aliado"), (15, "Aliado"), (14, "Simpático"),
          (10, "Simpático"), (9, "Levemente Positivo"), (5, "Levemente Positivo"), (4, "Neutro"), (0, "Neutro"),
          (-1, "Levemente Negativo"), (-5, "Levemente Negativo"), (-6, "Suspeito"), (-10, "Suspeito"), (-11, "Hostil"),
          (-15, "Hostil"), (-16, "Perigoso"), (-20, "Perigoso"), (-21, "Inimigo Declarado"), (-99, "Inimigo Declarado")]

async def main():
    # o defeito original: o título não acompanha a reputação
    res, _ = await clicar(REG_ANTIGO, await novo_base(ali_me=25))
    t("ANTES da correção: reputação 25 não virava 'Perfeito' (defeito confirmado)", titulo(res) != "Perfeito")

    for valor, esperado in FAIXAS:
        res, _ = await clicar(REG, await novo_base(ali_me=valor))
        t(f"reputação {valor:>4} -> {esperado}", titulo(res) == esperado)

    res, _ = await clicar(REG, await novo_base())
    t("sem reputação gravada -> Neutro (e não 'undefined')", titulo(res) == "Neutro")
    res, _ = await clicar(REG, await novo_base(ali_me=7.5))
    t("reputação decimal (7.5) cai numa faixa", titulo(res) == "Levemente Positivo")

    # status de outro jogador (marcado): usa a reputação DELE, não a de quem clicou
    res, _ = await clicar(REG, await novo_base(ali_me=-30, ali_outro=22, marcado=OUTRO))
    t("status de jogador marcado mostra o título da reputação dele", titulo(res) == "Honrado")
    t("...e a reputação mostrada é a dele", "**__Reputação:__** 22" in res.embed["description"])

    # sem marcação gravada ('undefined'): cai em quem clicou
    res, _ = await clicar(REG, await novo_base(ali_me=12, marcado="undefined"))
    t("marcação 'undefined' usa quem clicou (sem erro)", titulo(res) == "Simpático")

    # outra pessoa clicando: recebe o aviso. (O $stop sem colchetes é ignorado, igual ao CC: o comando segue depois do aviso.)
    b = await novo_base(ali_me=25)
    res, env = await clicar(REG, b, quem=OUTRO, dono=ME)
    t("quem não é o dono recebe o aviso 'Só quem usou !status...'", "Só quem usou !status" in str(env.replies))

    # o título gravado fica coerente para quem o título é mostrado
    b = await novo_base(ali_me=-8)
    await clicar(REG, b)
    t("título gravado na variável alignmentTitulo bate com o mostrado", (await ExecStore(b).get("user", ME, "alignmenttitulo")) == "Suspeito")

    # ---- comando de teste !talign ----
    b = await novo_base(ali_me=3)
    async def talign(texto, autor=ME, mentions=()):
        cmds, args = REG.match_word(f"!talign {texto}".strip())
        env = Env(author=autor, text=args, mentions=mentions)
        return await Run(env, ExecStore(b), REG.libs).execute(cmds[0].nodes)
    ex = lambda uid, k: ExecStore(b).get("user", uid, k)
    r = await talign("25")
    t("!talign 25 define a reputação e guarda o valor original", await ex(ME, "alignment") == "25" and await ex(ME, "alignment_bak") == "3")
    r = await talign("-7")
    t("!talign de novo NÃO sobrescreve o valor original guardado", await ex(ME, "alignment") == "-7" and await ex(ME, "alignment_bak") == "3")
    res, _ = await clicar(REG, b)
    t("depois de !talign -7, o Status Secundário mostra 'Suspeito'", titulo(res) == "Suspeito")
    r = await talign("voltar")
    t("!talign voltar devolve o valor original", await ex(ME, "alignment") == "3")
    r = await talign("voltar")
    t("!talign voltar sem nada guardado avisa e não quebra", "Nada para devolver" in r.embed["description"])
    r = await talign("18", mentions=[OUTRO])
    t("!talign 18 @jogador altera só o jogador marcado", await ex(OUTRO, "alignment") == "18" and await ex(ME, "alignment") == "3")
    r = await talign("abc")
    t("!talign com texto inválido mostra a ajuda", "Use `!talign" in r.embed["description"])

asyncio.run(main())
print(f"\n{ok}/{ok + bad} passaram"); sys.exit(1 if bad else 0)
