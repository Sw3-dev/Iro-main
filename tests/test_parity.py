"""Testes de paridade com os 3 comandos de amostra (Gravidade, Status, Reset Status)."""
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

REG = load_commands(Path(__file__).parent / "samples")
ME, OTHER = "111", "222"


class FakeEnv:
    guild_id, channel_id, message_id, button_id = "g1", "c1", "m1", ""

    def __init__(self, text="", author=ME, roles=(), mentions=()):
        self.author_id, self.message_text, self.roles, self.mention_ids = author, text, set(roles), list(mentions)
        self.sent, self.edits = [], []

    async def has_role(self, uid, rid): return rid in self.roles
    async def username(self, uid): return f"user{uid}"
    async def nickname(self, uid): return f"nick{uid}"
    async def avatar(self, uid): return f"https://cdn/{uid}.png"
    def server_name(self): return "Servidor"
    def custom_emoji(self, key): return f"<:{key}:1>"

    async def send_message(self, spec):
        self.sent.append(spec)
        return "sent1"

    async def edit_embed(self, ch, mid, spec, n):
        self.edits.append((ch, mid, spec, n))


async def run(trigger, text, base, **kw):
    cmds, args = REG.match_word(f"{trigger} {text}".strip())
    assert cmds, f"trigger {trigger} não encontrada"
    env = FakeEnv(args, **kw)
    store = ExecStore(base)
    res = await Run(env, store, REG.libs).execute(cmds[0].nodes)
    env.avisos = store.avisos
    return res, env


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return cond


async def main():
    results = []
    base = MemoryStore()
    await base.upsert_many([("user", ME, "chakra", "5000"), ("user", ME, "danoextra", "1.1")])

    # ---- Gravidade ----
    r, _ = await run("!zushiton", "", base)
    results += [ok(r.embed.get("title") == "Zushiton" and "Peso do Julgamento" in r.embed["description"], "Gravidade: menu"),
                ok(r.embed.get("color") == "#6E3AB6" and r.embed.get("footer") == "Zushiton - Estilo Gravidade", "Gravidade: cor/footer")]
    r, _ = await run("!zushi", "1", base)
    d = r.embed["description"]
    results += [ok("Dano Dado: `4.950`" in d and "Chakra Gasto: `1.250`" in d, "Gravidade 1: dano 4500*1.1=4.950, chakra 1.250"),
                ok((await base.load_scope("user", ME))["chakra"] == "3750", "Gravidade 1: chakra 5000-1250=3750"),
                ok(r.embed.get("image", "").endswith("zushi1.gif"), "Gravidade 1: imagem")]
    r, _ = await run("!gravidade", "add 3", base)
    results.append(ok("+`3` Stacks!" in r.embed["description"] and "Stacks Atuais: `3`" in r.embed["description"], "Gravidade add 3"))
    r, _ = await run("!zushiton", "sub 1", base)
    results.append(ok("Stacks Atuais: `2`" in r.embed["description"], "Gravidade sub 1 -> 2"))
    r, _ = await run("!zushiton", "5", base)
    results += [ok("Dano Dado: `31.400`" in r.embed["description"], "Gravidade 5: 22000*1.1+2*3600=31.400"),
                ok((await base.load_scope("user", ME))["zushitonpeso"] == "0", "Gravidade 5: consome stacks")]
    r, _ = await run("!zushiton", "9", base)
    results.append(ok(r.stop and "Esse Comando não existe" in r.stop["content"] and not r.embed, "Gravidade 9: $stop"))

    # ---- Status ----
    st = {"hp": "2000", "chakra": "400", "hpextra": "0", "chakraextra": "0", "danoextra": "1.1", "defesa": "0", "subs": "3",
          "rolldef": "10", "rolldefadd": "0", "rollofe": "10", "rollofeadd": "0", "modo3": "0", "modog": "0",
          "modoum": "Modo A", "mododois": "Modo B", "metadechakramax": "500", "umquartochakramax": "100", "chmaximo": "1000",
          "chpextra2": "-300", "cchextra2": "0", "cdanextra2": "-0.2", "defextra2": "0", "modo2": "1"}
    await base.upsert_many([("user", ME, k, v) for k, v in st.items()])
    r, env = await run("!status", "", base)
    d = r.embed["description"]
    after = await base.load_scope("user", ME)
    results += [ok(r.embed["title"] == "📊 Status de user111", "Status: título"),
                ok("HP:__** 2.000 `(+-300)`" in d.replace("\n", " ") or "2.000" in d, "Status: HP formatado"),
                ok(after.get("danoextra") == "0.9", "Status: modo 2 desativado pelo check automático (dano 1.1-0.2)"),
                ok("METADE DO CHAKRA MÁXIMO" not in d, "Status: o bloco de modo do CC foi trocado pelo check automático"),
                ok(any("MODO 2 DESATIVADO" in a for _, a in env.avisos), "Status: aviso de modo por chakra vai para o canal"),
                ok(after.get("mododois") == "nenhum" and after.get("modo2") == "0", "Status: mododois=nenhum, modo2=0"),
                ok(any(b["id"] == "statussecundario-111" for b in r.buttons), "Status: botão statussecundario-<id>"),
                ok(after.get("fotodorgshinobi") == "https://cdn/111.png" and after.get("nome") == "user111", "Status: statusbase via $includeLibrary")]

    # ---- Reset Status ----
    await base.upsert_many([("user", ME, "alignment", "0")])
    r, env = await run("!rs", "", base, roles={"1134636706398740540", "1476212093781938217"})
    after = await base.load_scope("user", ME)
    results += [ok(len(env.sent) == 1 and "Resetando" in env.sent[0]["embed"]["description"], "Reset: $sendMessage inicial"),
                ok(len(env.edits) == 1 and "totalmente resetados" in env.edits[0][2]["embed"]["description"]
                   and env.edits[0][1] == "sent1", "Reset: $editEmbed na mensagem enviada"),
                ok(re.fullmatch(r"Terminado em \d+ Segundos", env.edits[0][2]["embed"]["footer"] or "") is not None, "Reset: footer com tempo"),
                ok(after["hp"].startswith("3520") and after["chakra"].startswith("1760"), f"Reset: HP/Chakra nível + raça Humano (+10%) -> {after['hp']}/{after['chakra']}"),
                ok(after["raca"] == "Humano/Shinobi" and after["defesa"].startswith("550"), "Reset: raça e defesa (500*1.10)"),
                ok(after["hpmáximo"] == "3200" and after["hpmaximo"] == after["hp"] and after["metadechakramax"] == "800",
                   "Reset: hpmáximo/metade do chakra calculados ANTES da raça (igual ao original)")]
    print(f"\n{sum(results)}/{len(results)} passaram | skipped: {REG.skipped}")
    return all(results)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
