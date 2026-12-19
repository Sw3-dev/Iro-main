"""Testes do sistema de níveis/XP: curva, XP por mensagem, boost, HP por faixa, comandos de staff e integração com !rs."""
import asyncio
import random
import sys
import types
from pathlib import Path

try:
    import discord  # noqa: F401
except ImportError:  # ambiente de teste sem discord.py
    d = types.ModuleType("discord")

    class Embed:
        def __init__(self, **k):
            self.__dict__.update(k)

        def set_author(self, **k): self.author = k
        def set_thumbnail(self, **k): pass
        def set_footer(self, **k): pass

    d.Embed, d.Colour, d.File = Embed, (lambda v: v), (lambda fp, name: None)
    d.HTTPException = type("HTTPException", (Exception,), {})
    sys.modules["discord"] = d

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import natives
import discord
from ccpy import levels as L
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore

U = 123456789012345678
STAFF = 1507026116723081236   # Testers


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


class Msg:
    def __init__(self, content, roles=(STAFF,), lvl=0):
        self.content, self.sent, self.embeds = content, [], []
        self.author = types.SimpleNamespace(id=7, mention="<@7>", roles=[types.SimpleNamespace(id=r) for r in roles])
        self.guild = types.SimpleNamespace(id=555, get_member=lambda i: None)
        self.channel = types.SimpleNamespace(send=self._send)
        self.lvl = lvl

    async def _send(self, t): self.sent.append(t)

    async def reply(self, t=None, embed=None, mention_author=False, file=None, view=None):
        self.sent.append(t if embed is None else embed)
        self.view = view


class Bot:
    def __init__(self): self.base = MemoryStore()


LAST = {}


async def cmd(bot, text, **kw):
    m = Msg(text, **kw)
    LAST["msg"] = m
    await natives.handle(bot, m, lambda a: m.lvl)
    return m.sent[0] if m.sent else None


class Env:
    guild_id, channel_id, message_id, button_id = "555", "c", "m", ""

    def __init__(self, bot, uid, discord_roles=()):
        self.bot, self.author_id, self.message_text, self.mention_ids = bot, str(uid), "", []
        self.dr, self.cache, self.sent, self.edits = {str(r) for r in discord_roles}, {}, [], []

    async def has_role(self, uid, rid):
        own = await natives.role_override(self.bot.base, uid, rid, self.cache)
        return own if own is not None else rid in self.dr

    async def username(self, u): return "u"
    async def nickname(self, u): return "n"
    async def avatar(self, u): return "a"
    def server_name(self): return "S"
    def custom_emoji(self, k): return "e"
    async def send_message(self, spec): self.sent.append(spec); return "1"
    async def edit_embed(self, *a): self.edits.append(a)


async def main():
    r = []
    # ---- curva e faixas
    r.append(ok(all(L.level_from_xp(L.total_xp(i)) == i and (i == 0 or L.level_from_xp(L.total_xp(i) - 1) == i - 1)
                    for i in range(0, 101)), "curva: level_from_xp é o inverso de total_xp (0..100)"))
    r.append(ok(L.tier_for(0)[1:] == (2000, 1000) and L.tier_for(9)[1:] == (2000, 1000) and L.tier_for(10)[1:] == (3200, 1600)
                and L.tier_for(47)[1:] == (12000, 6000) and L.tier_for(100)[1:] == (32000, 16000), "faixas de HP/Chakra por nível"))
    # ---- curva nova: (L+1)*1000 até o 99, 10*L*L do 100 em diante; sem teto só com Unlimited
    r.append(ok(L.xp_to_next(0) == 1000 and L.xp_to_next(1) == 2000 and L.xp_to_next(99) == 100000 and L.xp_to_next(100) == 100000
                and L.xp_to_next(101) == 102010 and L.xp_to_next(150) == 225000, "custo: (L+1)*1000 até 99; 10*L*L a partir do 100"))
    r.append(ok(L.total_xp(100) == 5050000 and L.total_xp(101) == 5150000 and L.total_xp(102) == 5150000 + 102010, "acumulado nos níveis 100-102"))
    r.append(ok(all(L.level_from_xp(L.total_xp(i), True) == i and L.level_from_xp(L.total_xp(i) - 1, True) == i - 1
                    for i in (101, 150, 400, 999, 9999)), "level_from_xp(unlimited) inverte total_xp acima de 100"))
    r.append(ok(L.level_from_xp(L.total_xp(150)) == 100 and L.clamp_level(150) == 100 and L.clamp_level(150, True) == 150, "sem Unlimited o nível trava em 100"))
    r.append(ok([L.tier_for(x)[1] for x in (90, 100, 109, 110, 119, 120, 200)] == [32000, 32000, 32000, 33000, 33000, 34000, 42000]
                and L.tier_for(120)[1:] == (34000, 18000), "HP/Chakra base: +1000 a cada 10 níveis a partir do 110"))
    r.append(ok(L.next_tier(95)[0] == 110 and L.next_tier(110)[0] == 120 and L.next_tier(125) == (130, 35000, 19000), "next_tier acima de 100"))
    # ---- canais sem XP
    ch = lambda i, cat=None, parent=None: types.SimpleNamespace(id=i, category_id=cat, parent=parent)
    rp = ch(1, cat=777)
    r.append(ok(L.canal_da_xp(rp), "canal de RP dá XP"))
    r.append(ok(not L.canal_da_xp(ch(2, cat=None)), "canal fora de categoria não dá XP"))
    r.append(ok(not L.canal_da_xp(ch(3, cat=1134285413478055956)) and not L.canal_da_xp(ch(4, cat=1134285419635294208)), "categorias bloqueadas não dão XP"))
    r.append(ok(not L.canal_da_xp(ch(1134285531849703435, cat=777)) and not L.canal_da_xp(ch(1134285536455036959, cat=777)), "canais específicos não dão XP"))
    r.append(ok(L.canal_da_xp(ch(9, cat=777, parent=rp)) and not L.canal_da_xp(ch(9, cat=777, parent=ch(5, cat=1138984918467227819))), "thread herda a regra do canal-pai"))
    # ---- cache: quase nada de banco por mensagem; XP em lote
    class Conta(MemoryStore):
        def __init__(self): super().__init__(); self.leit = self.escr = 0
        async def load_scope(self, s, i): self.leit += 1; return await super().load_scope(s, i)
        async def upsert_many(self, rows): self.escr += 1; return await super().upsert_many(rows)
    cb = Conta(); L._LAST.clear(); rg = random.Random(3)
    t0 = 1000.0
    for rodada in range(3):                      # 5 jogadores x 3 rodadas (uma por cooldown)
        for u in range(31, 36):
            await L.award_message_xp(cb, u, 555, now=t0 + rodada * (L.COOLDOWN_S + 1), rng=rg)
    r.append(ok(cb.leit == 5 + 3 and cb.escr == 0, f"15 mensagens com XP: 5 leituras de jogador + 3 do servidor (1/min), 0 escritas (leu {cb.leit}, gravou {cb.escr})"))
    r.append(ok((await cb.load_scope("user", "31")).get("xp") is None, "XP ainda não foi para o banco antes do flush"))
    gravados = await L.flush(cb)
    d31 = await cb.load_scope("user", "31")
    r.append(ok(gravados == 5 and int(d31["xp"]) == (await L.get_user(cb, 31))["xp"] and d31["nivel"] == "0" and cb.escr == 1, "flush grava xp+nivel em lote (1 escrita)"))
    r.append(ok(await L.flush(cb) == 0 and cb.escr == 1, "flush sem pendências não toca no banco"))
    for _ in range(3):      # mensagem dentro do cooldown nem lê o servidor
        await L.award_message_xp(cb, 31, 555, now=t0 + 10 * (L.COOLDOWN_S + 1) + 1, rng=rg)
    L._LAST.clear(); n0 = cb.leit
    class F:
        def randint(self, a, b): return b
    await L.set_xp(cb, 31, L.total_xp(1) - 5)
    a = await L.award_message_xp(cb, 31, 555, now=t0 + 5000, rng=F())
    r.append(ok(a["level"] == 1 and (await cb.load_scope("user", "31"))["nivel"] == "1", "subir de nível grava na hora (nivel no banco certo)"))
    # ---- XP gravado pelo site (fora do bot) não pode ser apagado pela memória do bot
    async def site_da(base, uid, qtd):
        x = int((await base.load_scope("user", uid)).get("xp", 0)) + qtd
        await base.upsert_many([("user", uid, "xp", str(x))])
    async def no_banco(base, uid): return int((await base.load_scope("user", uid))["xp"])
    cs = MemoryStore(); L._LAST.clear(); U50 = L.total_xp(50)
    for u in ("71", "72", "73", "74", "75", "76"):
        await cs.upsert_many([("user", u, "xp", str(U50)), ("user", u, "nivel", "50")]); await L.get_user(cs, u)
    await site_da(cs, "71", 10000)
    await L.award_message_xp(cs, 71, 555, now=1.0, rng=F()); await L.flush(cs)
    r.append(ok(await no_banco(cs, "71") == U50 + 10050, "prêmio do site antes da mensagem: flush soma os dois"))
    await L.award_message_xp(cs, 72, 555, now=1.0, rng=F()); await site_da(cs, "72", 10000); await L.flush(cs)
    r.append(ok(await no_banco(cs, "72") == U50 + 10050 and (await L.get_user(cs, 72))["xp"] == U50 + 10050, "prêmio do site com XP pendente na memória: soma os dois"))
    await L.set_xp(cs, 73, L.total_xp(51) - 10); await site_da(cs, "73", 10000)
    a = await L.award_message_xp(cs, 73, 555, now=1.0, rng=F())
    r.append(ok(await no_banco(cs, "73") == L.total_xp(51) - 10 + 10050 == a["xp"], "prêmio do site + mensagem que sobe de nível"))
    await site_da(cs, "74", 10000)
    r.append(ok((await L.get_user(cs, 74, fresco=True))["xp"] == U50 + 10000, "!level mostra o prêmio do site na hora"))
    await L.add_xp(cs, 74, 5); await site_da(cs, "74", -3000); await L.add_xp(cs, 74, 5)
    r.append(ok(await no_banco(cs, "74") == U50 + 7010, "!addxp depois de prêmio e de remoção pelo site"))
    await site_da(cs, "75", 10000); await L.set_xp(cs, 75, 1234); await L.flush(cs)
    r.append(ok(await no_banco(cs, "75") == 1234 and (await L.get_user(cs, 75, fresco=True))["xp"] == 1234, "!setxp define o total exato"))
    await L.award_message_xp(cs, 76, 555, now=1.0, rng=F()); real = cs.upsert_many
    async def grava_e_cai(rows): await real(rows); raise ConnectionError("sem resposta")
    cs.upsert_many = grava_e_cai
    try: await L.flush(cs); caiu = False
    except ConnectionError: caiu = True
    cs.upsert_many = real; await site_da(cs, "76", 0); await L.flush(cs)
    r.append(ok(caiu and await no_banco(cs, "76") == U50 + 50, "gravação sem resposta que chegou ao banco não conta em dobro"))
    # cap: sem Unlimited para no 100; com Unlimited segue
    cu = MemoryStore(); L._LAST.clear()
    await L.set_xp(cu, 41, L.total_xp(100))
    r.append(ok(await L.award_message_xp(cu, 41, 555, now=1.0, rng=F()) is None, "nível 100 sem Unlimited: não ganha XP"))
    await cu.upsert_many([("user", "41", "quebroulimite3", "true")]); await L.invalidar(cu, 41)
    a = await L.award_message_xp(cu, 41, 555, now=2.0, rng=F())
    r.append(ok(a is not None and a["gain"] == 50, "com Unlimited passa do 100"))
    await L.set_level(cu, 41, 109); a = await L.set_level(cu, 41, 110)
    r.append(ok(a["tier"][1:] == (33000, 17000) and a["old_tier"][1:] == (32000, 16000), "set_level 109→110 muda a faixa (+1000 base)"))
    s = await cmd(Bot_ := Bot(), f"!setlevel <@{U}> 150")
    r.append(ok("Unlimited" in s, "!setlevel >100 recusado sem Unlimited"))
    await Bot_.base.upsert_many([("user", str(U), "quebroulimite3", "true")]); await L.invalidar(Bot_.base, U)
    s = await cmd(Bot_, f"!setlevel <@{U}> 150"); r.append(ok("nível 150" in s and (await L.get_user(Bot_.base, U))["level"] == 150, "!setlevel 150 com Unlimited"))
    # ---- !travarxp (variável de servidor escrita por fora): vale depois da validade do cache do servidor
    ct = MemoryStore(); L._LAST.clear()
    r.append(ok(await L.award_message_xp(ct, 51, 555, now=1000.0, rng=F()) is not None, "sem trava: ganha XP"))
    await ct.upsert_many([("server", "555", "xp_travado", "true")])
    r.append(ok(await L.award_message_xp(ct, 52, 555, now=1000.0 + L.CACHE_SERVER_S + 1, rng=F()) is None, "trava vale após a validade do cache"))
    # ---- boost com prazo, lista e comando
    class Fix:  # sorteio fixo no teto do intervalo (= X)
        def randint(self, a, b): return b
    r.append(ok(L.parse_duracao("30m") == 1800 and L.parse_duracao("2h") == 7200 and L.parse_duracao("1d12h") == 129600
                and L.parse_duracao("50") is None and L.parse_duracao("abc") is None and L.parse_duracao("0m") is None
                and L.parse_duracao("999d") is None, "parse_duracao: 30m, 2h, 1d12h; recusa número puro/lixo/0/mais de 365 dias"))
    r.append(ok(L.fmt_duracao(7200) == "2h" and L.fmt_duracao(129600) == "1d12h" and L.fmt_duracao(30) == "1m", "fmt_duracao"))
    cb2 = MemoryStore(); L._LAST.clear(); agora = __import__("time").time()
    await L.set_user_boost(cb2, 61, 50, agora + 3600); await L.set_server_boost(cb2, 555, 20, agora + 3600)
    a = await L.award_message_xp(cb2, 61, 555, now=1000.0, rng=Fix(), chars=250)
    r.append(ok(a["boost"] == 70, "boost com prazo em vigor soma (jogador 50% + servidor 20%)"))
    await cb2.upsert_many([("user", "61", "xpboost_ate", str(int(agora) - 5)), ("server", "555", "xpboost_ate", str(int(agora) - 5))])
    await L.invalidar(cb2, 61); L._LAST.clear()
    a = await L.award_message_xp(cb2, 61, 555, now=5000.0, rng=Fix(), chars=250)
    r.append(ok(a["boost"] == 0 and a["gain"] == 250, "boost vencido não conta (jogador nem servidor)"))
    r.append(ok((await L.get_server_boost(cb2, 555)) == 0 and (await L.get_user(cb2, 61))["boost"] == 0, "get_user/get_server_boost ignoram o vencido"))
    await L.set_user_boost(cb2, 62, 30); await L.set_user_boost(cb2, 63, 80, agora + 60); await L.set_user_boost(cb2, 64, 10, agora - 10)
    lista = await L.listar_boosts(cb2)
    r.append(ok([x[0] for x in lista] == ["63", "62"] and lista[1][2] == 0, "listar_boosts: só os em vigor, do maior para o menor"))
    bt = Bot()
    s = await cmd(bt, f"!xpboost <@{U}> 40 2h")
    d = await bt.base.load_scope("user", str(U))
    r.append(ok("2h" in s and d["xpboost"] == "40" and agora + 7000 < int(d["xpboost_ate"]) < agora + 7300, "!xpboost @jogador 40 2h grava % e prazo"))
    s = await cmd(bt, "!xpboost @everyone 25 30m"); ds = await bt.base.load_scope("server", "555")
    r.append(ok(ds["xpboost"] == "25" and int(ds["xpboost_ate"]) > agora, "!xpboost @everyone 25 30m"))
    s = await cmd(bt, f"!xpboost ver {U}"); r.append(ok("+40%" in s and "+25%" in s and "total **+65%**" in s, "!xpboost ver mostra prazo e total"))
    s = await cmd(bt, f"!xpboost <@{U}> 0"); d = await bt.base.load_scope("user", str(U))
    r.append(ok(d["xpboost"] == "0" and d["xpboost_ate"] == "0", "!xpboost @jogador 0 remove boost e prazo"))
    s = await cmd(bt, f"!xpboost <@{U}> 50 abc"); r.append(ok("Uso" in s or "50%" in s, "token de duração inválido não quebra o comando"))
    if hasattr(discord_mod := sys.modules["discord"], "ui"):
        import xpboost_lista
        guild = types.SimpleNamespace(id=555, get_member=lambda i: types.SimpleNamespace(display_name=f"jog{i}"))
        v = xpboost_lista.ListaBoosts(types.SimpleNamespace(base=cb2), 7, guild)
        await v.recarregar()
        r.append(ok(len(v.itens) == 2 and "<@63>" in v.embed().description and v.sel is None, "lista de boosts: embed com os jogadores"))
        v.sel = "63"; v._montar()
        r.append(ok(not any(getattr(c, "label", "") == "🗑️ Remover" and c.disabled for c in v.children), "botão Remover habilita ao escolher um jogador"))
        await v._remover(types.SimpleNamespace(response=types.SimpleNamespace(edit_message=lambda **k: asyncio.sleep(0))))
        r.append(ok([x[0] for x in v.itens] == ["62"] and v.sel is None, "botão Remover tira o boost e atualiza a lista"))
    # ---- !level de quem é Unlimited: cor dourada e barra com os emojis UNL
    bu = Bot()
    await bu.base.upsert_many([("user", str(U), "quebroulimite3", "true")])
    await L.set_xp(bu.base, U, L.total_xp(120) + 50000)
    emb = await cmd(bu, f"!level <@{U}>", roles=())
    r.append(ok("BarraesqcheiaUNL" in emb.description and "BarradirvaziaUNL" in emb.description and "/ 100" not in emb.description, "!level Unlimited: barra com os emojis UNL e sem '/ 100'"))
    r.append(ok(emb.colour.value == 0xD4AF37, "!level Unlimited: cor #D4AF37"))
    # ---- !level enxuto: limite/HP/Chakra/boost só no botão "Mostrar mais"
    if hasattr(discord_mod, "ui"):
        v = LAST["msg"].view
        r.append(ok("Limite atual" not in emb.description and "HP base" not in emb.description and "Próxima faixa" not in emb.description, "!level: cartão sem limite/HP/faixa"))
        r.append(ok("Limite atual" in v.detalhes.description and "HP base" in v.detalhes.description and v.botao.label == "Mostrar mais", "botão 'Mostrar mais' guarda os detalhes"))
        edits = []
        async def edit_message(**k): edits.append(k)
        await v._alternar(types.SimpleNamespace(response=types.SimpleNamespace(edit_message=edit_message)))
        r.append(ok(edits[-1]["embed"] is v.detalhes and v.botao.label == "Voltar", "clique: mostra os detalhes e vira 'Voltar'"))
        await v._alternar(types.SimpleNamespace(response=types.SimpleNamespace(edit_message=edit_message)))
        r.append(ok(edits[-1]["embed"] is v.principal and v.botao.label == "Mostrar mais", "Voltar: mostra o cartão com a barra de novo"))
    emb = await cmd(Bot(), "!level", roles=())
    r.append(ok("UNL" not in emb.description and emb.colour.value == 0x9B59B6, "!level normal: barra e cor roxa de sempre"))
    # ---- XP por mensagem, cooldown e boost
    base = MemoryStore(); L._LAST.clear()
    rng = random.Random(1)
    a = await L.award_message_xp(base, U, 555, now=1000, rng=rng)
    r.append(ok(a and a["gain"] == 50 and a["xp"] == 50, f"mensagem curta (0 caracteres) dá 50 de XP ({a and a['gain']})"))
    r.append(ok(await L.award_message_xp(base, U, 555, now=1000 + L.COOLDOWN_S - 1, rng=rng) is None, f"cooldown de {L.COOLDOWN_S}s bloqueia"))
    r.append(ok(await L.award_message_xp(base, U, 555, now=1000 + L.COOLDOWN_S + 1, rng=rng) is not None, f"depois de {L.COOLDOWN_S}s dá XP de novo"))
    await L.set_user_boost(base, U, 50); await L.set_server_boost(base, 555, 20)
    class Fix:  # sorteio fixo no teto do intervalo (= X)
        def randint(self, a, b): return b
    L._LAST.clear(); before = (await L.get_user(base, U))["xp"]
    a = await L.award_message_xp(base, U, 555, now=5000, rng=Fix(), chars=250)
    r.append(ok(a["gain"] == 425 and a["boost"] == 70, "boost: 250 × (1 + 50% + 20%) = 425"))
    L._LAST.clear()
    a = await L.award_message_xp(base, U, 555, now=6000, rng=Fix(), chars=250, extra_boost=80)
    r.append(ok(a["boost"] == 150 and a["gain"] == 625, "cargo +80% soma com jogador 50% e servidor 20%: 250 × 2,5 = 625"))
    L._LAST.clear()
    a = await L.award_message_xp(base, U, 555, now=7000, rng=Fix(), chars=1000)
    r.append(ok(a["boost"] == 50 + 20 + 20 and a["gain"] == 475, "mensagem de 1000 caracteres: X limitado a 250, +20% de tamanho: 250 × 1,9"))
    r.append(ok(L.sortear_xp(10, Fix()) == 50 and L.sortear_xp(120, Fix()) == 120 and L.sortear_xp(9999, Fix()) == 250, "X = caracteres limitado a 50..250"))
    r.append(ok(L.boost_de_cargos(types.SimpleNamespace(roles=[types.SimpleNamespace(id=1134285403021643836)])) == 80
                and L.boost_de_cargos(types.SimpleNamespace(roles=[])) == 0, "boost_de_cargos: +80% só com o cargo"))
    await L.set_user_boost(base, U, 500)
    r.append(ok((await L.get_user(base, U))["boost"] == 100, "boost limitado a 100%"))
    # ---- HP por faixa (preserva dano tomado)
    base = MemoryStore()
    await L.set_level(base, U, 10)    # jogador no nível 10 (faixa 3200/1600) antes de ter as variáveis de status
    await base.upsert_many([("user", str(U), k, v) for k, v in
                            {"hp": "3000", "hpmaximo": "3200", "hpmáximo": "3200", "chakra": "1600", "chmaximo": "1600", "chakramáximo": "1600",
                             "metadechakramax": "800", "umquartochakramax": "400"}.items()])
    res = await L.set_level(base, U, 20)
    d = await base.load_scope("user", str(U))
    r.append(ok(d["hp"] == "3800" and d["hpmaximo"] == "4000" and d["chakra"] == "2000" and d["metadechakramax"] == "1000"
                and d["nivel"] == "20", "setlevel 10→20: HP 3000→3800 (dano de 200 preservado), máximos 4000/2000"))
    await L.set_level(base, U, 25); await L.set_level(base, U, 20)
    d = await base.load_scope("user", str(U))
    r.append(ok(d["hp"] == "3800", "subir e descer de faixa é reversível"))
    await L.set_level(base, U, 22); d2 = await base.load_scope("user", str(U))
    r.append(ok(d2["hp"] == "3800", "mesma faixa: HP não muda"))
    r2 = await L.set_level(MemoryStore(), 999, 50)
    r.append(ok(r2["applied"] == [], "usuário sem variáveis de HP: nada é criado"))
    # ---- comandos de staff
    bot = Bot()
    s = await cmd(bot, f"!setlevel <@{U}> 40"); r.append(ok("nível 40" in s, "!setlevel"))
    s = await cmd(bot, f"!addxp <@{U}> 1000"); r.append(ok("1000" not in s and (await L.get_user(bot.base, U))["xp"] == L.total_xp(40) + 1000, "!addxp"))
    s = await cmd(bot, f"!subxp <@{U}> 500"); r.append(ok((await L.get_user(bot.base, U))["xp"] == L.total_xp(40) + 500, "!subxp"))
    s = await cmd(bot, f"!subxp <@{U}> 999999999"); r.append(ok((await L.get_user(bot.base, U))["xp"] == 0, "!subxp não passa de 0"))
    s = await cmd(bot, f"!addlevel {U} 5"); r.append(ok((await L.get_user(bot.base, U))["level"] == 5, "!addlevel (por ID)"))
    s = await cmd(bot, f"!sublevel <@{U}> 3"); r.append(ok((await L.get_user(bot.base, U))["level"] == 2, "!sublevel"))
    s = await cmd(bot, f"!setlevel <@{U}> 101"); r.append(ok("0 a 100" in s, "!setlevel recusa 101"))
    s = await cmd(bot, f"!setxp <@{U}> {L.total_xp(10)}"); r.append(ok((await L.get_user(bot.base, U))["level"] == 10, "!setxp (início do nível 10) = nível 10"))
    s = await cmd(bot, f"!resetxp <@{U}>"); r.append(ok((await L.get_user(bot.base, U))["xp"] == 0, "!resetxp"))
    s = await cmd(bot, f"!setlevel <@{U}> 40", roles=(), lvl=0); r.append(ok("não tem permissão" in s, "sem cargo autorizado: recusado"))
    s = await cmd(bot, f"!setlevel <@{U}> 40", roles=(), lvl=5); r.append(ok("nível 40" in s, "Command Creator (.env) passa"))
    # boost
    s = await cmd(bot, f"!xpboost <@{U}> 50"); r.append(ok((await L.get_user(bot.base, U))["boost"] == 50, "!xpboost usuário 50%"))
    s = await cmd(bot, "!xpboost @everyone 25"); r.append(ok(await L.get_server_boost(bot.base, 555) == 25, "!xpboost @everyone 25%"))
    s = await cmd(bot, f"!xpboost <@{U}> 150"); r.append(ok("Uso" in s, "!xpboost recusa >100"))
    s = await cmd(bot, f"!xpboost ver {U}"); r.append(ok("total **+75%**" in s, "!xpboost ver: 50% + 25% = 75%"))
    s = await cmd(bot, f"!xpboost <@{U}> 0"); r.append(ok((await L.get_user(bot.base, U))["boost"] == 0, "!xpboost 0 remove"))
    # jogador
    s = await cmd(bot, "!level", roles=()); r.append(ok(hasattr(s, "description") and "Nível" in s.description, "!level mostra o cartão"))
    await L.set_level(bot.base, 31, 12)
    s = await cmd(bot, "!top", roles=()); r.append(ok("<@%d>" % U in s.description or "<@31>" in s.description, "!top lista o ranking"))
    # ---- integração: Reset Status (do zip) usa o nível no lugar dos cargos de nível
    zip_path = ROOT / "comandos.zip"
    if not zip_path.exists():
        print("SKIP integração com !rs (comandos.zip ausente)")
    else:
        reg = load_commands(str(zip_path)); rs = next(c for c in reg.commands if c.token == "KbCPn")
        async def rodar(level, discord_roles=()):
            b = Bot()
            if level is not None: await L.set_level(b.base, U, level)
            await Run(Env(b, U, discord_roles), ExecStore(b.base), reg.libs).execute(rs.nodes)
            v = await b.base.load_scope("user", str(U)); return v.get("hp"), v.get("chakra")
        r.append(ok(await rodar(40) == ("12000", "6000"), "!rs com nível 40 → 12000 HP / 6000 Chakra"))
        r.append(ok(await rodar(3) == ("2000", "1000"), "!rs com nível 3 → 2000 / 1000"))
        r.append(ok(await rodar(100) == ("32000", "16000"), "!rs com nível 100 → 32000 / 16000 (ID do zip incluído)"))
        r.append(ok(await rodar(3, discord_roles={1529861458475880508}) == ("2000", "1000"), "cargo Command Makers do Discord não dá mais HP 32000"))
        r.append(ok(await rodar(None) == ("2000", "1000"), "jogador novo (nível 0) → 2000 / 1000"))
    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
