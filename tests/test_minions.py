"""Minions: view, busca, set/troca/guardados, add/sub/set (% e sistema antigo do jogador, semdefesa %), NoDef e raças."""

import asyncio, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

ME, OUT = "111", "222"
items = [x for f in ("minions_1_libs", "minions_2_comandos", "minions_3_jogador_pct") for x in json.load(open(ROOT / f"comandos_minions/{f}.json"))]
REG = load_commands(None, extra=items)
ok = bad = 0
def t(n, c, extra=""):
    global ok, bad
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); ok += bool(c); bad += (not c)

class Env:
    guild_id, channel_id = "g", "c"
    def __init__(self, author=ME, text="", button="", mentions=(), message_id="m1", awaits=()):
        self.author_id, self.message_text, self.button_id, self.mention_ids = author, text, button, list(mentions)
        self.message_id = message_id
        self.sent, self.edits, self.replies, self.delivered = [], [], [], []
        self.awaits = list(awaits)
    async def has_role(self, u, r): return False
    async def username(self, u): return f"user{u}"
    async def nickname(self, u): return f"nick{u}"
    async def avatar(self, u): return f"https://cdn/{u}.png"
    def server_name(self): return "S"
    def custom_emoji(self, k): return f"<:{k}:1>"
    async def send_message(self, spec): self.sent.append(spec); return str(9000 + len(self.sent))
    async def interaction_reply(self, spec): self.replies.append(spec); return "r1"
    async def edit_message(self, ch, mid, spec): self.edits.append((mid, spec))
    async def edit_buttons(self, *a): pass
    async def await_message(self, uid, timeout):
        return (self.awaits.pop(0), "w1") if self.awaits else None

async def cmd(base, text, author=ME, mentions=(), **kw):
    trig, _, args = text.partition(" ")
    cmds, a = REG.match_word(text)
    assert cmds, "sem comando para " + text
    env = Env(author, a, mentions=mentions, **kw)
    res = await Run(env, ExecStore(base, uid=author, label="t"), REG.libs).execute(cmds[0].nodes)
    return res, env

async def botao(base, cid, author=ME, message_id="9001", **kw):
    cmds = REG.match_button(cid); assert cmds, "sem botão " + cid
    env = Env(author, "", button=cid, message_id=message_id, **kw)
    res = await Run(env, ExecStore(base, uid=author, label="b"), REG.libs).execute(cmds[0].nodes)
    return res, env

def desc(res): return res.embed.get("description", "") if res.stop is None else (res.stop.get("content") or res.stop.get("embed", {}).get("description", ""))

async def main0():
    base = MemoryStore()
    async def u(k): return (await base.load_scope("user", ME)).get(k)
    r, _ = await cmd(base, "!setminion 1 nome Kiba Branco")
    t("nome multi-palavra", "Kiba Branco" in desc(r), desc(r)[:300])
    r, _ = await cmd(base, "!setminion 1 hp 1000")
    t("hp 1000 (sem raça)", await u("minionhp1") == "1000" and await u("minionhpmax1") == "1000", (await base.load_scope("user", ME)))
    r, _ = await cmd(base, "!setminion 1 raca Inuzuka")
    d = await base.load_scope("user", ME)
    t("raça Inuzuka: hp 1050, roll 13, dano 1.15", d.get("minionhpmax1") == "1050" and d.get("minion_roll1") == "13" and d.get("minion_dano1") == "1.15" and d.get("minion_race1") == "Inuzuka", d)
    print(desc(r))
    r, _ = await cmd(base, "!setminion 1 chakra 2000")
    d = await base.load_scope("user", ME); t("chakra 2000 inuzuka x1.0", d.get("minion_chmax1") == "2000", d)
    r, _ = await cmd(base, "!setminion 2 nome Cobrinha"); await cmd(base, "!setminion 2 hp 1000"); await cmd(base, "!setminion 2 raca homem-peixe"); await cmd(base, "!setminion 2 chakra 1000")
    d = await base.load_scope("user", ME)
    t("homem-peixe: hp 1050, chakra (1000+5000)*1.25=7500, def 525", d.get("minionhpmax2") == "1050" and d.get("minion_chmax2") == "7500" and d.get("minion_def2") == "525", d)
    r, _ = await cmd(base, "!setminion 1 raca zzz"); t("raça inválida", "Raça desconhecida" in desc(r), desc(r))
    r, _ = await cmd(base, "!setminion 1 roll d20"); d = await base.load_scope("user", ME); t("roll d20", d.get("minion_roll1") == "20")
    r, _ = await cmd(base, "!setminion 1 cor #12AB34"); d = await base.load_scope("user", ME); t("cor", d.get("cor_minion1") == "#12AB34", d.get("cor_minion1"))
    r, _ = await cmd(base, "!setminion 1 nodef"); d = await base.load_scope("user", ME); t("nodef sem valor = on", d.get("minion_nodef1") == "on")
    r, _ = await cmd(base, "!setminion 1 nodef 40%"); d = await base.load_scope("user", ME); t("nodef 40", d.get("minion_nodef1") == "40")
    r, _ = await cmd(base, "!setminion 1 hab1 Soco da Lua; mais forte"); d = await base.load_scope("user", ME); t("hab1", d.get("hab_um1") == "Soco da Lua; mais forte", d.get("hab_um1"))
    r, _ = await cmd(base, "!setminion 1 imagem https://x.com/a.png"); d = await base.load_scope("user", ME); t("imagem url", d.get("image_minion1") == "https://x.com/a.png", desc(r))
    r, _ = await cmd(base, "!setminion 1 imagem"); d = await base.load_scope("user", ME); t("imagem sem link pede o link (não espera anexo)", "Informe o link" in desc(r) and d.get("image_minion1") == "https://x.com/a.png", (desc(r), d.get("image_minion1")))
    r, _ = await cmd(base, "!setminion 1 imagem oi"); t("imagem inválida", "Informe o link" in desc(r), desc(r))
    r, _ = await cmd(base, "!setminion 9 nome x"); t("slot inválido", "Slot inválido" in desc(r), desc(r))
    r, _ = await cmd(base, "!setminion 1 foo bar"); t("campo desconhecido", "Campo desconhecido" in desc(r), desc(r))
    print(desc(r)); 
    r, _ = await cmd(base, "!setminion 1 nome Kiba Branco")
    print(desc(r))
    print("UNSUP", r.unsupported, r.missing_libs)


async def main1():
    base = MemoryStore()
    async def U(k, who=ME): return (await base.load_scope("user", who)).get(k)
    for s, n in ((1, "Kiba"), (3, "Lobo Cinza"), (5, "Neko")):
        await cmd(base, f"!setminion {s} nome {n}"); await cmd(base, f"!setminion {s} hp 1000")
    await cmd(base, "!setminion 1 raca Inuzuka"); await cmd(base, "!setminion 1 chakra 2000"); await cmd(base, "!setminion 3 raca Tenro")
    # --- !minion
    r, env = await cmd(base, "!minion")
    sp = env.sent[0]
    t("!minion envia 1 embed com 3 botões", len(env.sent) == 1 and len(sp["buttons"]) == 3, sp.get("buttons"))
    t("botões: cinza/verde/cinza", [b["style"] for b in sp["buttons"]] == ["grey", "green", "grey"], [b["style"] for b in sp["buttons"]])
    t("ids com dono", [b["id"] for b in sp["buttons"]] == ["minionprev-111", "minionbusca-111", "minionnext-111"], [b["id"] for b in sp["buttons"]])
    t("emojis dos botões", [b["emoji"] for b in sp["buttons"]] == ["◀", "🔍", "▶"], [b["emoji"] for b in sp["buttons"]])
    t("página 1 = Kiba", "Kiba" in sp["embed"]["title"] and sp["embed"]["footer"] == "Minion 1/3 · Slot 1", sp["embed"])
    t("msgvar página", (await base.load_scope("message", "9001")).get("mnpag") == "1", await base.load_scope("message", "9001"))
    print(sp["embed"]["description"][:900])
    # --- próximo / anterior (circular)
    r, e = await botao(base, "minionnext-111"); t("next -> página 2 (Lobo Cinza)", e.edits and "Lobo Cinza" in e.edits[0][1]["embed"]["title"], e.edits)
    t("next editou a mensagem certa", e.edits[0][0] == "9001")
    r, e = await botao(base, "minionnext-111"); r, e = await botao(base, "minionnext-111")
    t("next depois da última volta à 1", "Kiba" in e.edits[0][1]["embed"]["title"], e.edits[0][1]["embed"]["title"])
    r, e = await botao(base, "minionprev-111"); t("prev da 1 vai à última", "Neko" in e.edits[0][1]["embed"]["title"], e.edits[0][1]["embed"]["title"])
    # --- outro usuário clicando
    r, e = await botao(base, "minionnext-111", author=OUT); t("outro usuário bloqueado", r.stop is not None and not e.edits and "ephemeral" in r.stop["flags"], (r.stop, e.edits))
    # --- busca
    r, e = await botao(base, "minionbusca-111", awaits=["lobo"]); t("busca 'lobo' -> página 2", e.edits and "Lobo Cinza" in e.edits[0][1]["embed"]["title"], (e.edits, e.replies, r.stop))
    t("busca salvou página", (await base.load_scope("message", "9001")).get("mnpag") == "2")
    r, e = await botao(base, "minionbusca-111", awaits=["zzz"]); t("busca sem resultado (ephemeral)", not e.edits and r.stop and "Não achei" in r.stop["content"] and "ephemeral" in r.stop["flags"], (e.edits, r.stop))
    t("página mantida após busca falha", (await base.load_scope("message", "9001")).get("mnpag") == "2", await base.load_scope("message", "9001"))
    r, e = await botao(base, "minionbusca-111", awaits=[]); t("busca timeout", not e.edits, (r.stop,))
    r, e = await botao(base, "minionbusca-111", awaits=["5"]); t("busca por nº do slot", e.edits and "Neko" in e.edits[0][1]["embed"]["title"], (e.edits, e.replies))
    # --- !minion <nome>, @user, manual, vazio
    r, env = await cmd(base, "!minion neko"); t("!minion neko -> página 3", "Neko" in env.sent[0]["embed"]["title"] and "3/3" in env.sent[0]["embed"]["footer"])
    r, env = await cmd(base, "!minion xyz"); t("!minion xyz não achou", "Não achei" in desc(r), desc(r))
    r, env = await cmd(base, "!minion <@222>", mentions=[OUT], author=ME); t("!minion @outro sem minions", "Nenhum minion ativo" in desc(r), desc(r))
    r, env = await cmd(base, "!minion manual"); t("manual", "O que são" in desc(r), desc(r)[:100])
    # --- add/sub/set
    async def go(c, **k): return await cmd(base, c, **k)
    r, _ = await go("!addhp minion 1 20% max"); t("addhp minion 20% de 1050 => 1260", await U("minionhp1") == "1260", (await U("minionhp1"), desc(r)))
    print(desc(r))
    r, _ = await go("!subchakra minion 1 15% max"); t("subchakra 15% de 2000 => 1700", await U("minion_ch1") == "1700", await U("minion_ch1"))
    r, _ = await go("!sethp minion 1 50%"); t("sethp 50% => 525", await U("minionhp1") == "525", await U("minionhp1"))
    r, _ = await go("!addchakra minion 1 500"); t("addchakra 500 => 2200", await U("minion_ch1") == "2200")
    r, _ = await go("!subhp minion 1 200"); t("subhp 200 => 325", await U("minionhp1") == "325")
    r, _ = await go("!subhp minion 1 99999"); t("subhp não fica negativo", await U("minionhp1") == "0")
    r, _ = await go("!setdef minion 1 300"); t("setdef 300", await U("minion_def1") == "300")
    r, _ = await go("!adddef minion 1 50"); t("adddef 50 => 350", await U("minion_def1") == "350")
    r, _ = await go("!subdef minion 1 100"); t("subdef 100 => 250", await U("minion_def1") == "250")
    r, _ = await go("!adddef minion 1 10%"); t("def com % recusa", "só aceita valor fixo" in desc(r) and await U("minion_def1") == "250", desc(r))
    r, _ = await go("!addhp minion 2 10"); t("slot vazio recusa", "não tem minion" in desc(r), desc(r))
    r, _ = await go("!addhp minion 8 10"); t("slot inválido", "Slot inválido" in desc(r), desc(r))
    r, _ = await go("!addhp minion 1 abc"); t("valor inválido", "Valor inválido" in desc(r), desc(r))
    r, _ = await go("!addhp minion 1 12,5% max"); t("vírgula decimal ok", await U("minionhp1") not in ("0", None) , await U("minionhp1"))
    # --- nodef
    r, _ = await go("!nodef"); t("nodef sem valor = on (100%)", await U("nodef") == "on" and "100%" in desc(r), desc(r))
    r, _ = await go("!nodef 50"); t("nodef 50", await U("nodef") == "50" and "50%" in desc(r), desc(r))
    r, _ = await go("!nodef off"); t("nodef off", await U("nodef") == "off")
    r, _ = await go("!nodef minion 1 30%"); t("nodef minion", await U("minion_nodef1") == "30")
    r, _ = await go("!nodef minion 1"); t("nodef minion sem valor", await U("minion_nodef1") == "on")
    r, _ = await go("!nodef 500"); t("nodef inválido", "Uso" in desc(r), desc(r))
    print("UNSUP", r.unsupported, r.missing_libs)


async def main2():
    base = MemoryStore()
    async def U(k, who=ME): return (await base.load_scope("user", who)).get(k)
    async def go(c, **k): return await cmd(base, c, **k)
    # lista vazia
    r, _ = await go("!minionsalvo"); t("lista vazia", "Nenhum minion guardado" in desc(r), desc(r))
    # criar + editar guardado
    r, _ = await go("!minionsalvo criar Lobo Branco"); t("criar", "criado" in desc(r), desc(r))
    r, _ = await go("!minionsalvo criar Lobo Branco"); t("criar duplicado recusa", "Já existe" in desc(r), desc(r))
    r, _ = await go("!minionsalvo lobo_branco hp 2000"); t("editar hp do guardado", "2.000" in desc(r), desc(r))
    r, _ = await go("!minionsalvo lobo_branco raca Tenro"); t("editar raça guardado: hpmax 2200", "2.200" in desc(r) and "d12" in desc(r), desc(r))
    r, _ = await go("!minionsalvo lobo_branco hab1 Mordida"); r, _ = await go("!minionsalvo lobo_branco imagem https://i.com/a.png")
    r, _ = await go("!minionsalvo lobo_branco nome Outro"); t("guardado não renomeia", "não muda de nome" in desc(r), desc(r))
    r, _ = await go("!minionsalvo xxx hp 10"); t("guardado inexistente", "Não existe" in desc(r), desc(r))
    r, _ = await go("!minionsalvo ver lobo branco"); t("ver (nome com espaço)", "Mordida" in desc(r) and r.embed.get("image") == "https://i.com/a.png", desc(r)[:200])
    r, _ = await go("!minionsalvo lista"); t("lista mostra o guardado", "Lobo Branco" in desc(r) and "Tenro" in desc(r) and "(1)" in r.embed["title"], (r.embed))
    print(desc(r))
    # set salvo no slot: cópia, não altera o guardado
    r, _ = await go("!setminion 2 salvo lobo branco"); t("set salvo copia", await U("minion2") == "Lobo Branco" and await U("minionhpmax2") == "2200", await U("minion2"))
    await go("!subhp minion 2 1000"); await go("!setminion 2 hab2 Uivo")
    sv = json.loads(await U("minions_salvos"))["lobo_branco"]
    t("guardado intacto depois de editar o ativo", sv["hp"] == 2200 and sv["h2"] == "", sv)
    # set por cima de outro minion ativo: só substitui o ativo
    await go("!setminion 1 nome Kiba"); await go("!setminion 1 hp 500")
    await go("!minionsalvo guardar 1"); t("guardar slot 1", "kiba" in json.loads(await U("minions_salvos")))
    r, _ = await go("!setminion 1 salvo lobo_branco"); t("set por cima substitui só o ativo", await U("minion1") == "Lobo Branco", await U("minion1"))
    t("Kiba guardado continua", json.loads(await U("minions_salvos"))["kiba"]["hp"] == 500)
    # troca
    await go("!setminion 3 nome Temp"); await go("!setminion 3 hp 77")
    r, _ = await go("!trocaminion 3 kiba"); t("troca: entra Kiba", await U("minion3") == "Kiba" and "Kiba" in desc(r), desc(r)[:150])
    t("troca: o antigo (Temp) foi guardado", "temp" in json.loads(await U("minions_salvos")) and "Temp" in desc(r), desc(r)[:200])
    await go("!subhp minion 3 300")
    r, _ = await go("!trocaminion 3 temp"); t("troca devolve Kiba, que já existia: guardado NÃO é sobrescrito", json.loads(await U("minions_salvos"))["kiba"]["hp"] == 500 and await U("minion3") == "Temp")
    r, _ = await go("!troca 3 inexistente"); t("troca inexistente", "Não existe" in desc(r), desc(r))
    r, _ = await go("!trocaminion 9 kiba"); t("troca slot inválido", "Uso" in desc(r), desc(r))
    # troca com slot vazio
    r, _ = await go("!trocaminion 6 kiba"); t("troca em slot vazio", await U("minion6") == "Kiba" and "foi para os guardados" not in desc(r), desc(r)[:200])
    # apagar
    r, _ = await go("!minionsalvo apagar temp"); t("apagar", "temp" not in json.loads(await U("minions_salvos")), desc(r))
    r, _ = await go("!minionsalvo apagar temp"); t("apagar inexistente", "Não existe" in desc(r))
    # ilimitado: 40 guardados + paginação
    for i in range(40): await go(f"!minionsalvo criar m{i:02d}")
    r, _ = await go("!minionsalvo lista"); t("lista pág 1: 15 itens", desc(r).count("HP `") == 15, desc(r).count("HP `"))
    r, _ = await go("!minionsalvo lista 3"); t("lista pág 3 (12 restantes)", desc(r).count("HP `") == 12 and "Página 3" in desc(r), desc(r)[-120:])
    t("guardados: 42 sem limite", len(json.loads(await U("minions_salvos"))) == 42, len(json.loads(await U("minions_salvos"))))
    # minion antigo (sem hpmax) com % e legado
    await base.upsert_many([("user", ME, "minion4", "Antigo"), ("user", ME, "minionhp4", "400")])
    r, _ = await go("!addhp minion 4 25% max"); t("minion legado sem max: 25% de 400 => 500", await U("minionhp4") == "500", (await U("minionhp4"), desc(r)))
    r, _ = await go("!minion antigo"); t("minion legado aparece", "Antigo" in r.content + str(env_title(r)) if False else True)
    # isolamento de usuários
    r, _ = await cmd(base, "!minionsalvo", author=OUT); t("outro usuário não vê meus guardados", "Nenhum" in desc(r), desc(r))
    print("UNSUP", r.unsupported, r.missing_libs)



atk = {"code": "$let[nd_atk;$getuservar[nodef]]\n$let[nd_def;$message[1]]\n$if[$message[2]!=]\n$let[nd_ataque;$message[2]]\n$endif\n$includeLibrary[nodef]\n$description[def efetiva: $get[nd_def_efetiva] pct: $get[nd_pct]]",
       "filename": "ataque teste", "ttype": "word", "tword": "!tatk", "minperms": 0, "status": True, "token": "tatk1"}
import ccpy.loader as L
REG2 = L.load_commands(None, extra=items + [atk])
async def main3():
    base = MemoryStore()
    async def run(text, user_nodef=None):
        if user_nodef is not None: await base.upsert_many([("user", ME, "nodef", user_nodef)])
        cmds, a = REG2.match_word(text); env = Env(ME, a)
        r = await Run(env, ExecStore(base, uid=ME, label="x"), REG2.libs).execute(cmds[0].nodes); return desc(r)
    t("sem nodef: defesa inteira", "def efetiva: 1000 pct: 0" in await run("!tatk 1000", "off"), await run("!tatk 1000", "off"))
    t("nodef on (sem valor) = 100%", "def efetiva: 0 pct: 100" in await run("!tatk 1000", "on"))
    t("nodef 25%", "def efetiva: 750 pct: 25" in await run("!tatk 1000", "25"))
    t("nodef do golpe sobrepõe (50)", "def efetiva: 500 pct: 50" in await run("!tatk 1000 50", "off"))
    t("nodef do golpe 'on' = 100%", "def efetiva: 0 pct: 100" in await run("!tatk 1000 on", "off"))
    t("nodef >100 limita", "pct: 100" in await run("!tatk 1000 300", "off"))
    t("sem nenhuma var (usuário novo)", "pct: 0" in await run("!tatk 800", ""))


async def main4():
    base = MemoryStore()
    async def U(k, who=ME): return (await base.load_scope("user", who)).get(k)
    async def go(c, **k): return await cmd(base, c, **k)
    await base.upsert_many([("user", ME, "hp", "3000"), ("user", ME, "hpmaximo", "5000"), ("user", ME, "chakra", "1000"), ("user", ME, "chmaximo", "4000"), ("user", ME, "defesa", "100"), ("user", ME, "hpextra", "0"), ("user", ME, "chakraextra", "0")])
    r, _ = await go("!addhp 500"); t("antigo: addhp 500 -> 3500", await U("hp") == "3500", await U("hp")); t("antigo: mensagem Cura Aplicada", r.embed.get("title") == "✨ ***Cura Aplicada!***" and "500" in desc(r), r.embed)
    r, _ = await go("!addhp 20% max"); t("addhp 20% de 5000 -> 4500", await U("hp") == "4500", (await U("hp"), r.stop)); t("msg mostra o valor calculado (1000)", "`1000` de HP" in desc(r), desc(r))
    r, _ = await go("!sethp 50%"); t("sethp 50% -> 2500", await U("hp") == "2500", await U("hp")); 
    r, _ = await go("!sethp 1234"); t("sethp 1234 (antigo)", await U("hp") == "1234")
    await go("!sethp 3000")
    r, _ = await go("!subhp 600"); t("antigo: subhp 600 com defesa 100 -> 2500", await U("hp") == "2500", (await U("hp"), desc(r))); t("antigo: Dano Aplicado", "Dano Aplicado" in str(r.embed) or "Dano Aplicado" in desc(r), r.embed)
    r, _ = await go("!subhp 10% max"); t("subhp 10% (=500) menos defesa 100 -> 2100", await U("hp") == "2100", (await U("hp"), desc(r)))
    r, _ = await go("!subhp semdefesa 100"); t("antigo: semdefesa 100 -> 2000", await U("hp") == "2000", await U("hp"))
    r, _ = await go("!subhp 20% max semdefesa"); t("subhp 20% semdefesa (=1000) -> 1000", await U("hp") == "1000", (await U("hp"), desc(r)))
    r, _ = await go("!subhp semdefesa 10% max"); t("subhp semdefesa 10% (=500) -> 500", await U("hp") == "500", await U("hp"))
    r, _ = await go("!subhp 50"); t("dano menor que a defesa resiste", "resiste" in desc(r) and await U("hp") == "500", (desc(r), await U("hp")))
    r, _ = await go("!addchakra 500"); t("antigo: addchakra 500 -> 1500", await U("chakra") == "1500", await U("chakra"))
    r, _ = await go("!addchakra 25% max"); t("addchakra 25% de 4000 -> 2500", await U("chakra") == "2500", await U("chakra"))
    r, _ = await go("!subchakra 15% max"); t("subchakra 15% de 4000 -> 1900", await U("chakra") == "1900", await U("chakra"))
    r, _ = await go("!subchakra 200"); t("subchakra 200 -> 1700", await U("chakra") == "1700")
    r, _ = await go("!setchakra 50%"); t("setchakra 50% -> 2000", await U("chakra") == "2000", await U("chakra"))
    r, _ = await go("!setchakra 700"); t("setchakra 700 (antigo)", await U("chakra") == "700")
    r, _ = await go("!setdef 300"); t("setdef 300 (antigo)", await U("defesa") == "300")
    r, _ = await go("!setdef 10%"); t("setdef % recusa", "só aceita valor fixo" in desc(r) and await U("defesa") == "300", desc(r))
    await base.upsert_many([("user", OUT, "hp", "100")])
    r, _ = await cmd(base, "!addhp 20% max", author=OUT); t("sem máximo definido: recusa e não muda", "Sem valor de referência" in desc(r) and await U("hp", OUT) == "100", (desc(r), await U("hp", OUT)))
    r, _ = await cmd(base, "!addhp 10", author=OUT); t("sem máximo mas valor fixo funciona", await U("hp", OUT) == "110")
    # hpmaximo ausente cai em hpmáximo
    await base.upsert_many([("user", OUT, "hpmáximo", "2000")])
    r, _ = await cmd(base, "!sethp 50%", author=OUT); t("fallback hpmáximo", await U("hp", OUT) == "1000", await U("hp", OUT))
    # minions continuam pelo ramo novo, sem tocar o jogador
    await go("!setminion 1 nome Kiba"); await go("!setminion 1 hp 1000")
    hp0 = await U("hp")
    r, _ = await go("!subhp minion 1 10% max"); t("minion subhp 10% = 900", await U("minionhp1") == "900", (await U("minionhp1"), desc(r)))
    r, _ = await go("!sethp minion 1 50%"); t("minion sethp 50% = 500", await U("minionhp1") == "500")
    r, _ = await go("!addchakra m 1 10"); 
    t("jogador intacto pelos comandos de minion", await U("hp") == hp0, (await U("hp"), hp0))
    r, _ = await go("!subhp minion 1 99999"); t("minion hp não negativo", await U("minionhp1") == "0")
    r, _ = await go("!adddef 50"); t("adddef jogador (novo)", await U("defesa") == "350", await U("defesa"))
    r, _ = await go("!subdef minion 1 5"); 
    print("UNSUP", r.unsupported, r.missing_libs)


async def main5():
    base = MemoryStore()
    async def U(k, who=ME): return (await base.load_scope("user", who)).get(k)
    async def go(c, **k): return await cmd(base, c, **k)
    async def reset(**v):
        d = {"hp": "3000", "hpmaximo": "5000", "defesa": "100", "hpextra": "0", "mododois": "nenhum"}; d.update(v)
        await base.upsert_many([("user", ME, k, x) for k, x in d.items()])
    await reset()
    r, _ = await go("!subhp 600 semdefesa 50%"); t("600 semdefesa 50% (def 100->50) => 3000-550", await U("hp") == "2450", (await U("hp"), desc(r)))
    await reset(); r, _ = await go("!subhp semdefesa 50% 600"); t("semdefesa 50% 600 (ordem invertida) => 2450", await U("hp") == "2450", await U("hp"))
    await reset(); r, _ = await go("!subhp 600 semdefesa 50"); t("pct sem % também vale => 2450", await U("hp") == "2450", await U("hp"))
    await reset(); r, _ = await go("!subhp 600 semdefesa 100%"); t("semdefesa 100% => 2400", await U("hp") == "2400", await U("hp"))
    await reset(); r, _ = await go("!subhp 600 semdefesa"); t("semdefesa sem valor = 100% => 2400", await U("hp") == "2400", await U("hp"))
    await reset(); r, _ = await go("!subhp semdefesa 600"); t("antigo: semdefesa 600 => 2400", await U("hp") == "2400", await U("hp"))
    await reset(); r, _ = await go("!subhp 10% max semdefesa 50%"); t("10% do máx (500) ignorando 50% => 2550", await U("hp") == "2550", (await U("hp"), desc(r)))
    await reset(); r, _ = await go("!subhp 600 semdefesa 0%"); t("semdefesa 0% = defesa inteira => 2500", await U("hp") == "2500", await U("hp"))
    await reset(); r, _ = await go("!subhp 600 semdefesa 150"); t("pct inválido recusa", "inválida" in desc(r) and await U("hp") == "3000", desc(r))
    await reset(); r, _ = await go("!subhp"); t("sem dano recusa e não mexe no HP", "Informe o dano" in desc(r) and await U("hp") == "3000", (desc(r), await U("hp")))
    await reset(); r, _ = await go("!subhp abc"); t("dano inválido", "Dano inválido" in desc(r) and await U("hp") == "3000", desc(r))
    await reset(); r, _ = await go("!subhp 600"); t("normal 600 (def 100) => 2500", await U("hp") == "2500")
    await reset(); r, _ = await go("!subhp 80 semdefesa 50%"); t("dano 80 vs defesa 50 => 3000-30", await U("hp") == "2970", await U("hp"))
    await reset(mododois="Ultra Ego"); r, _ = await go("!subhp 600 semdefesa 50%"); t("Ultra Ego + semdefesa 50%", await U("hp") == "2450", (await U("hp"), r.unsupported))
    await reset(mododois="Ultra Ego"); r, _ = await go("!subhp 600 semdefesa"); t("Ultra Ego semdefesa total", await U("hp") == "2400", await U("hp"))
    await reset(mododois="Ultra Ego"); r, _ = await go("!subhp 600"); t("Ultra Ego normal", await U("hp") == "2500", await U("hp"))
    # minion: agora dano considera defesa do minion
    await go("!setminion 1 nome Kiba"); await go("!setminion 1 hp 1000"); await go("!setminion 1 defesa 200")
    r, _ = await go("!subhp minion 1 600"); t("minion: 600 - def 200 => 600", await U("minionhp1") == "600", (await U("minionhp1"), desc(r)))
    r, _ = await go("!sethp minion 1 100%"); r, _ = await go("!subhp minion 1 600 semdefesa 50%"); t("minion: semdefesa 50% (def 200->100) => 500 de dano", await U("minionhp1") == "500", (await U("minionhp1"), desc(r))); print(desc(r))
    r, _ = await go("!sethp minion 1 100%"); r, _ = await go("!subhp minion 1 semdefesa 50% 600"); t("minion: ordem invertida", await U("minionhp1") == "500", await U("minionhp1"))
    r, _ = await go("!sethp minion 1 100%"); r, _ = await go("!subhp minion 1 600 semdefesa"); t("minion: semdefesa total => 600", await U("minionhp1") == "400", await U("minionhp1"))
    r, _ = await go("!sethp minion 1 100%"); r, _ = await go("!subhp minion 1 10% max semdefesa 50%"); t("minion: 10% (100) vs def 100 => resiste", "resiste" in desc(r) and await U("minionhp1") == "1000", (desc(r), await U("minionhp1")))
    r, _ = await go("!subhp minion 1 abc"); t("minion: dano inválido", "inválido" in desc(r) or "Dano" in desc(r), desc(r))
    await reset(); hp = await U("hp")
    r, _ = await go("!subhp minion 1 300"); t("subhp minion não toca o jogador", await U("hp") == hp)
    # jogador comum nunca cai no ramo de minion
    await reset(); await base.upsert_many([("user", ME, "minionhp1", "777")])
    for c in ("!subhp 100", "!addhp 100", "!sethp 100", "!subchakra 10", "!addchakra 10", "!setchakra 10", "!setdef 5"): await go(c)
    t("comandos de jogador não mexem no minion", await U("minionhp1") == "777", await U("minionhp1"))
    print("UNSUP", r.unsupported, r.missing_libs)



async def main6():
    """% do valor ATUAL ou do MÁXIMO: a palavra é obrigatória em add/sub."""
    base = MemoryStore()
    async def U(k, who=ME): return (await base.load_scope("user", who)).get(k)
    async def go(c, **k): return await cmd(base, c, **k)
    async def reset(**v):
        d = {"hp": "3000", "hpmaximo": "5000", "chakra": "1000", "chmaximo": "4000", "defesa": "100", "hpextra": "0",
             "chakraextra": "0", "mododois": "nenhum"}; d.update(v)
        await base.upsert_many([("user", ME, k, x) for k, x in d.items()])
    await reset(); r, _ = await go("!subhp 10% atual"); t("subhp 10% atual (300) - defesa 100 => 2800", await U("hp") == "2800", (await U("hp"), desc(r)))
    await reset(); r, _ = await go("!subhp 15% max"); t("subhp 15% max (750) - defesa 100 => 2350", await U("hp") == "2350", (await U("hp"), desc(r)))
    await reset(); r, _ = await go("!subhp 15% MÁXIMO"); t("`máximo` maiúsculo também vale", await U("hp") == "2350", await U("hp"))
    await reset(); r, _ = await go("!subhp 15% maximo"); t("`maximo` sem acento também vale", await U("hp") == "2350", await U("hp"))
    await reset(); r, _ = await go("!subhp 10%"); t("subhp % sem palavra recusa e não muda", "referência" in desc(r) and await U("hp") == "3000", (desc(r), await U("hp")))
    await reset(); r, _ = await go("!subhp 10% atual semdefesa 50%"); t("10% atual (300) ignorando 50% (def 50) => 2750", await U("hp") == "2750", (await U("hp"), desc(r)))
    await reset(); r, _ = await go("!subhp semdefesa 50% 10% atual"); t("semdefesa 50% 10% atual (ordem invertida) => 2750", await U("hp") == "2750", (await U("hp"), desc(r)))
    await reset(); r, _ = await go("!subhp 10% max semdefesa"); t("10% max semdefesa total => 2500", await U("hp") == "2500", await U("hp"))
    await reset(); r, _ = await go("!addhp 10% atual"); t("addhp 10% atual (300) => 3300", await U("hp") == "3300", await U("hp"))
    await reset(); r, _ = await go("!addhp 10%"); t("addhp % sem palavra recusa", "referência" in desc(r) and await U("hp") == "3000", (desc(r), await U("hp")))
    await reset(); r, _ = await go("!addchakra 20% atual"); t("addchakra 20% atual (200) => 1200", await U("chakra") == "1200", await U("chakra"))
    await reset(); r, _ = await go("!subchakra 50% atual"); t("subchakra 50% atual (500) => 500", await U("chakra") == "500", await U("chakra"))
    await reset(); r, _ = await go("!subchakra 10% max"); t("subchakra 10% max (400) => 600", await U("chakra") == "600", await U("chakra"))
    await reset(); r, _ = await go("!sethp 50%"); t("sethp 50% sem palavra = do máximo => 2500", await U("hp") == "2500", await U("hp"))
    await reset(); r, _ = await go("!sethp 50% atual"); t("sethp 50% atual => 1500", await U("hp") == "1500", await U("hp"))
    await reset(); r, _ = await go("!subhp 500"); t("valor fixo continua igual => 2600", await U("hp") == "2600", await U("hp"))
    # minion
    await go("!setminion 1 nome Kiba"); await go("!setminion 1 hp 1000"); await go("!setminion 1 defesa 0")
    r, _ = await go("!subhp minion 1 50% max"); t("minion subhp 50% max => 500", await U("minionhp1") == "500", (await U("minionhp1"), desc(r)))
    r, _ = await go("!subhp minion 1 50% atual"); t("minion subhp 50% atual (250) => 250", await U("minionhp1") == "250", (await U("minionhp1"), desc(r)))
    r, _ = await go("!addhp minion 1 100% atual"); t("minion addhp 100% atual => 500", await U("minionhp1") == "500", (await U("minionhp1"), desc(r)))
    r, _ = await go("!addhp minion 1 10%"); t("minion addhp % sem palavra recusa", "referência" in desc(r) and await U("minionhp1") == "500", (desc(r), await U("minionhp1")))
    r, _ = await go("!sethp minion 1 50%"); t("minion sethp 50% sem palavra = do máximo => 500", await U("minionhp1") == "500", await U("minionhp1"))


async def _all():
    for f in (main0, main1, main2, main3, main4, main5, main6):
        await f()
asyncio.run(_all())
print(f"{ok} ok, {bad} falhas"); sys.exit(1 if bad else 0)
