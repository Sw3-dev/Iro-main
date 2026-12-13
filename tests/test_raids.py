"""Raids: regras (escudo, dano, cura, editar), parsing, vários bosses, encerrar + raidacontecendo, permissão, canal do painel, !raidstatus.
Sem rede e sem discord.py (stub): botões/modais são só objetos; as interações são falsas."""
import asyncio, re, sys, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class _Obj:
    def __init__(self, *a, **k): self.__dict__.update(k); self.children = []; self.args = a
    def add_item(self, i): self.children.append(i)
    def set_image(self, **k): self.image = k.get("url")
    def set_footer(self, **k): self.footer = k.get("text")


class _Modal(_Obj):
    def __init__(self, *a, **k): super().__init__(*a, **k); self.custom_id = k.get("custom_id")


try:
    import discord  # noqa
except ImportError:
    ui = types.SimpleNamespace(View=_Obj, Button=_Obj, Modal=_Modal, TextInput=lambda **k: types.SimpleNamespace(value=k.get("default") or "", **k))
    sys.modules["discord"] = types.SimpleNamespace(
        ui=ui, Embed=_Obj, Colour=int, AllowedMentions=types.SimpleNamespace(none=lambda: "none"), TextStyle=types.SimpleNamespace(short=1, paragraph=2),
        ButtonStyle=types.SimpleNamespace(danger=1, success=2, secondary=3, primary=4), InteractionType=types.SimpleNamespace(component=3))
import raids as R
from ccpy.store import MemoryStore
from ccpy.config import resolve_raid_panel, ConfigError

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


B = {"id": 1, "nome": "Kyuubi", "hp": 100000, "hp_max": 100000, "escudos": 0, "escudos_max": 0, "imagem": None, "channel_id": "10", "ativo": True}
Q = "@Fulano"

# ---- valores
t("parse 8000", R.parse_num("8000") == 8000)
t("parse 8.000", R.parse_num("8.000") == 8000)
t("parse 8k", R.parse_num("8k") == 8000)
t("parse inválido/vazio/relativo", R.parse_num("abc") is None and R.parse_num("") is None and R.parse_num("+5") is None)
t("parse mínimo 1 recusa 0", R.parse_num("0", 1) is None and R.parse_num("0", 0) == 0)
t("url ok", R.url_ok("https://x.com/a.png") and not R.url_ok("x.com/a.png") and not R.url_ok("ftp://a.b/c"))

# ---- dano / escudo
c, txt = R.regra_dano(B, 5000, Q)
t("dano reduz HP", c == {"hp": 95000} and "100.000 → 95.000" in txt and "causou 5.000" in txt, txt)
c, txt = R.regra_dano(dict(B, escudos=5, escudos_max=5), 9999, Q)
t("com escudo: sem dano, gasta 1 e ignora valor", c == {"escudos": 4} and "escudos 5 → 4" in txt and "ignorado" in txt, txt)
c, _ = R.regra_dano(dict(B, escudos=1), 10, Q)
t("escudo nunca < 0", c == {"escudos": 0})
c, txt = R.regra_dano(dict(B, hp=300), 5000, Q)
t("HP nunca < 0 e derrota", c == {"hp": 0} and "derrotado" in txt and "causou 300" in txt, txt)
try: R.regra_dano(dict(B, hp=0), 1, Q); t("dano em derrotado recusa", False)
except R.RaidErro: t("dano em derrotado recusa", True)

# ---- cura
c, _ = R.regra_cura(dict(B, hp=50000), 10000, Q)
t("cura soma", c == {"hp": 60000})
c, txt = R.regra_cura(dict(B, hp=99000), 5000, Q)
t("cura limitada ao máximo", c == {"hp": 100000} and "curou 1.000" in txt, txt)
try: R.regra_cura(B, 5, Q); t("cura com HP cheio recusa", False)
except R.RaidErro: t("cura com HP cheio recusa", True)

# ---- escudos pelos botões
try: R.regra_quebrar_escudo(B, Q); t("quebrar sem escudo recusa", False)
except R.RaidErro: t("quebrar sem escudo recusa", True)
c, _ = R.regra_quebrar_escudo(dict(B, escudos=2, escudos_max=3), Q)
t("quebrar escudo -1", c == {"escudos": 1})
c, _ = R.regra_add_escudo(dict(B, escudos=2, escudos_max=2), Q)
t("add escudo sobe escudos e máximo", c == {"escudos": 3, "escudos_max": 3})

# ---- editar (formulário)
c, txt = R.regra_editar(B, Q, nome="Shukaku", hp=80000)
t("editar nome e HP", c == {"nome": "Shukaku", "hp": 80000} and "Shukaku" in txt and "100.000 → 80.000" in txt, (c, txt))
c, _ = R.regra_editar(B, Q, hp=150000)
t("set HP acima do máximo sobe o máximo", c == {"hp": 150000, "hp_max": 150000}, c)
c, _ = R.regra_editar(dict(B, hp=100000), Q, hp_max=60000)
t("baixar só o máximo leva o HP junto", c == {"hp": 60000, "hp_max": 60000}, c)
c, _ = R.regra_editar(B, Q, hp=0)
t("HP 0 permitido (derrotado)", c == {"hp": 0})
c, _ = R.regra_editar(B, Q, escudos=3)
t("editar escudos sobe o máximo", c == {"escudos": 3, "escudos_max": 3}, c)
c, _ = R.regra_editar(dict(B, escudos=5, escudos_max=5), Q, escudos=2)
t("reduzir escudos mantém o máximo", c == {"escudos": 2, "escudos_max": 5}, c)
c, _ = R.regra_editar(B, Q, imagem="https://a.b/c.png")
t("trocar imagem", c == {"imagem": "https://a.b/c.png"})
c, _ = R.regra_editar(dict(B, imagem="https://a.b/c.png"), Q, imagem=None)
t("imagem vazia volta ao padrão", c == {"imagem": None})
try: R.regra_editar(B, Q, nome="Kyuubi", hp=100000, hp_max=100000, escudos=0, imagem=None); t("nada mudou recusa", False)
except R.RaidErro: t("nada mudou recusa", True)
kw = R.interpretar_formulario(B, "  Novo ", "80k", "", "2", "")
t("formulário: textos -> valores (vazio = não mexe)", kw == {"nome": "Novo", "hp": 80000, "escudos": 2, "imagem": None}, kw)
for rot, args in (("HP inválido", ("", "abc", "", "", "")), ("escudos > limite", ("", "", "", "1000", "")), ("link inválido", ("", "", "", "", "foto.png")),
                  ("máximo 0", ("", "", "0", "", "")), ("nome longo", ("x" * 61, "", "", "", ""))):
    try: R.interpretar_formulario(B, *args); t("formulário recusa " + rot, False)
    except R.RaidErro: t("formulário recusa " + rot, True)

# ---- barra e embeds
barra, pct = R.barra_hp(50, 100)
t("barra 50%", barra.count("█") == 10 and pct == 50)
t("barra: HP>0 nunca vazia", R.barra_hp(1, 10 ** 9)[0].count("█") == 1 and R.barra_hp(0, 10)[0].count("█") == 0)
e = R.montar_embed(dict(B, id=7))
t("embed: nome, HP com ponto, escudos, canal, placeholder", "Kyuubi" in e.title and "100.000 / 100.000" in e.description and "🛡️" in e.description
  and "<#10>" in e.description and e.image == R.IMAGEM_PADRAO and "#7" in e.footer, e.description)
t("embed derrotado", "DERROTADO" in R.montar_embed(dict(B, hp=0)).title)
t("embed encerrada", "ENCERRADA" in R.montar_embed(dict(B, ativo=False)).title)
cids = [i.custom_id for i in R.view_painel(7).children]
t("view: 6 botões com custom_id raid:<acao>:7", cids == [f"raid:{a}:7" for a in ("dano", "cura", "editar", "quebrar", "addesc", "encerrar")], cids)
m = R._form_editar(types.SimpleNamespace(), lambda u: 5, dict(B, nome="Kyuubi", escudos=2))
t("modal Editar: 5 campos já preenchidos", list(m.entradas) == ["nome", "hp", "hp_max", "escudos", "imagem"]
  and m.entradas["nome"].value == "Kyuubi" and m.entradas["hp"].value == "100000" and m.entradas["escudos"].value == "2" and m.custom_id == "raid:m:editar:1")

# ---- config do canal do painel
t("painel padrão", resolve_raid_panel({}) == 1581690177028493412)
t("painel do .env", resolve_raid_panel({"RAID_PANEL_CHANNEL_ID": "1234567890123456"}) == 1234567890123456)
try: resolve_raid_panel({"RAID_PANEL_CHANNEL_ID": "abc"}); t("painel inválido erra", False)
except ConfigError: t("painel inválido erra", True)


# ---- fluxo completo com bot/interações falsas
class Ch:
    def __init__(s, cid, ok=True): s.id, s.ok, s.sent, s.msgs = cid, ok, [], {}; s.guild = types.SimpleNamespace(me=None, id=5)
    def permissions_for(s, me): return types.SimpleNamespace(send_messages=s.ok)
    async def send(s, content=None, **k):
        if s.sent_fail: raise RuntimeError("sem permissão")
        m = Msg(len(s.sent) + 900 + s.id, s); s.sent.append((content if content is not None else k['embed'].description, k)); s.msgs[m.id] = m; return m
    async def fetch_message(s, mid): return s.msgs[int(mid)]
    sent_fail = False


class Msg:
    def __init__(s, mid, ch): s.id, s.ch, s.embed, s.view, s.deleted = mid, ch, None, "v", False
    async def edit(s, embed=None, view="keep"): s.embed = embed; s.view = view if view != "keep" else s.view
    async def delete(s): s.deleted = True


class Bot:
    def __init__(s, base, chans): s.base, s.locks, s.chs = base, {}, chans
    def get_channel(s, cid): return s.chs.get(int(cid))
    async def fetch_channel(s, cid): raise RuntimeError("nao existe")


class Resp:
    def __init__(s, i): s.i, s.done = i, False
    def is_done(s): return s.done
    async def defer(s, ephemeral=False): s.done = True
    async def send_message(s, texto=None, **k): s.done = True; s.i.replies.append(texto if texto is not None else k['embed'].description)
    async def send_modal(s, m): s.done = True; s.i.modal = m
    async def edit_message(s, content=None, view=None, embed=None): s.done = True; s.i.replies.append(content if content is not None else embed.description)


class Inter:
    def __init__(s, cid, ch, level=4, uid=1):
        s.data, s.channel, s.guild, s.replies, s.modal = {"custom_id": cid}, ch, types.SimpleNamespace(id=5), [], None
        s.user = types.SimpleNamespace(id=uid, mention=f"<@{uid}>", lvl=level); s.response = Resp(s)
        s.followup = types.SimpleNamespace(send=s._fu)
    async def _fu(s, texto=None, **k): s.replies.append(texto if texto is not None else k['embed'].description)


lvl = lambda u: u.lvl
PAINEL_ID = resolve_raid_panel({})


async def main():
    base = MemoryStore()
    raid_ch, painel = Ch(10), Ch(PAINEL_ID)
    bot = Bot(base, {10: raid_ch, PAINEL_ID: painel})

    # permissão: nível 3 não abre o formulário nem cria
    i = Inter("raid:novo", raid_ch, level=3); await R.on_component(bot, i, lvl)
    t("nível < 4: botão Iniciar recusado", i.modal is None and "administradores" in i.replies[0])
    i = Inter("raid:novo", raid_ch); await R.on_component(bot, i, lvl)
    t("admin: Iniciar abre o formulário", i.modal is not None and list(i.modal.entradas) == ["nome", "hp", "escudos", "imagem"])
    i = Inter("x", raid_ch, level=3); await R._criar(bot, i, lvl, {"nome": "K", "hp": "10", "escudos": "", "imagem": ""})
    t("nível < 4: envio do formulário recusado e nada gravado", "administradores" in i.replies[0] and not await base.raid_list())

    # criação inválida
    for rot, v in (("nome vazio", {"nome": "", "hp": "10", "escudos": "", "imagem": ""}), ("HP inválido", {"nome": "K", "hp": "abc", "escudos": "", "imagem": ""}),
                   ("HP zero", {"nome": "K", "hp": "0", "escudos": "", "imagem": ""}), ("link ruim", {"nome": "K", "hp": "10", "escudos": "", "imagem": "foto"}),
                   ("escudos ruins", {"nome": "K", "hp": "10", "escudos": "x", "imagem": ""})):
        i = Inter("x", raid_ch); await R._criar(bot, i, lvl, v)
        t("criar recusa " + rot, i.replies and "❌" in i.replies[0] and not await base.raid_list())

    # criação ok
    i = Inter("x", raid_ch); await R._criar(bot, i, lvl, {"nome": "Kyuubi", "hp": "100.000", "escudos": "2", "imagem": ""})
    bs = await base.raid_list()
    t("criar: grava boss com HP/escudos/painel", len(bs) == 1 and bs[0]["hp"] == bs[0]["hp_max"] == 100000 and bs[0]["escudos"] == bs[0]["escudos_max"] == 2
      and bs[0]["painel_message_id"] and bs[0]["painel_channel_id"] == str(PAINEL_ID) and bs[0]["criado_por"] == "1" and bs[0]["imagem"] is None, bs)
    t("criar: painel publicado e RAID START no canal", len(painel.sent) == 1 and len(raid_ch.sent) == 1 and "RAID START" in raid_ch.sent[0][1]["embed"].title)
    t("criar: raidacontecendo=true", (await base.load_scope("channel", "10")).get("raidacontecendo") == "true")
    bid = bs[0]["id"]
    painel_msg = painel.msgs[int(bs[0]["painel_message_id"])]

    # escudo: botão Dano -> modal; enviar -> gasta escudo, sem dano
    i = Inter(f"raid:dano:{bid}", raid_ch); await R.on_component(bot, i, lvl)
    t("Dano abre formulário", i.modal is not None and i.modal.custom_id == f"raid:m:dano:{bid}")
    i = Inter("x", raid_ch); await R._aplicar_valor(bot, i, lvl, "dano", bid, "5k")
    b = await base.raid_get(bid)
    t("escudo absorve: HP intacto, escudos 2→1", b["hp"] == 100000 and b["escudos"] == 1)
    t("log do escudo no canal da raid", "escudo" in raid_ch.sent[-1][0] and raid_ch.sent[-1][1]["allowed_mentions"] == "none", raid_ch.sent[-1][0])
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "dano", bid, "5k")     # escudos 1→0
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "dano", bid, "5.000")  # agora dano real
    b = await base.raid_get(bid)
    t("sem escudo: dano real", b["hp"] == 95000 and b["escudos"] == 0, b)
    t("log do dano com antes → depois", "causou 5.000 de dano em **Kyuubi**: HP 100.000 → 95.000" in raid_ch.sent[-1][0], raid_ch.sent[-1][0])
    t("painel atualizado", "95.000 / 100.000" in painel_msg.embed.description)
    i = Inter("x", raid_ch); await R._aplicar_valor(bot, i, lvl, "dano", bid, "abc")
    t("valor inválido: ephemeral e nada muda", "❌" in i.replies[0] and (await base.raid_get(bid))["hp"] == 95000)
    i = Inter("x", raid_ch, level=2); await R._aplicar_valor(bot, i, lvl, "dano", bid, "1k")
    t("nível<4 no envio do dano recusado", "administradores" in i.replies[0] and (await base.raid_get(bid))["hp"] == 95000)

    # cura limitada
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "cura", bid, "999k")
    t("cura limitada ao máximo", (await base.raid_get(bid))["hp"] == 100000)

    # editar pelo formulário
    i = Inter("x", raid_ch)
    await R._aplicar_edicao(bot, i, lvl, bid, {"nome": "Kyuubi Dourado", "hp": "120000", "hp_max": "100000", "escudos": "3", "imagem": "https://a.b/k.png"})
    b = await base.raid_get(bid)
    t("editar: nome, HP>máx sobe máx, escudos, imagem", b["nome"] == "Kyuubi Dourado" and b["hp"] == b["hp_max"] == 120000 and b["escudos"] == 3 and b["escudos_max"] == 3
      and b["imagem"] == "https://a.b/k.png", b)
    t("editar gera log", "editou **Kyuubi**" in raid_ch.sent[-1][0], raid_ch.sent[-1][0])
    i = Inter("x", raid_ch); await R._aplicar_edicao(bot, i, lvl, bid, {"nome": "Kyuubi Dourado", "hp": "120000", "hp_max": "120000", "escudos": "3", "imagem": "https://a.b/k.png"})
    t("editar sem mudança: aviso", "Nada mudou" in i.replies[0])
    for acao in ("quebrar", "addesc"):
        await R.on_component(bot, Inter(f"raid:{acao}:{bid}", raid_ch), lvl)
    t("botões de escudo: -1 e +1", (await base.raid_get(bid))["escudos"] == 3)

    # falha no log não desfaz
    raid_ch.sent_fail = True
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "dano", bid, "1k")    # escudos 3 -> 2 (absorve)
    t("log falhando não desfaz a alteração", (await base.raid_get(bid))["escudos"] == 2)
    raid_ch.sent_fail = False

    # autor do dano + leaderboard
    t("clique sem autor credita quem clicou (id 1)", (await base.raid_get(bid))["dano"] == {"1": 5000}, (await base.raid_get(bid)).get("dano"))
    i = Inter("raid:dano:%d" % bid, raid_ch); await R.on_component(bot, i, lvl)
    t("formulário de Dano tem campo Autor", list(i.modal.entradas) == ["valor", "autor"])
    i = Inter("raid:cura:%d" % bid, raid_ch); await R.on_component(bot, i, lvl)
    t("formulário de Cura não tem Autor", list(i.modal.entradas) == ["valor"])
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "cura", bid, "999k")
    await base.raid_update(bid, {"escudos": 0})                       # sem escudo, para o dano contar
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "dano", bid, "3k", "<@222222222222222222>")
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "dano", bid, "2k", "333333333333333333")
    await R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "dano", bid, "1k", "222222222222222222")
    d = (await base.raid_get(bid))["dano"]
    t("autor por menção e por ID; soma por jogador", d == {"1": 5000, "222222222222222222": 4000, "333333333333333333": 2000}, d)
    t("log mostra o autor e quem lançou", "<@222222222222222222>" in raid_ch.sent[-3][0] and "lançado por <@1>" in raid_ch.sent[-3][0], raid_ch.sent[-3][0])
    i = Inter("x", raid_ch); await R._aplicar_valor(bot, i, lvl, "dano", bid, "1k", "fulano")
    t("autor inválido recusado e nada muda", "Autor" in i.replies[0] and (await base.raid_get(bid))["dano"] == d)
    rk = R.ranking(await base.raid_get(bid))
    t("ranking ordenado com % e medalhas", rk[0].startswith("> [🥇] <@1>") and "(45%)" in rk[0] and rk[1].startswith("> [🥈] <@222222222222222222>") and rk[2].startswith("> [🥉]"), rk)
    desc = painel_msg.embed.description
    t("estilo [emoji] no painel", "> [❤️] **HP:**" in desc and "> [🛡️] **Escudos:**" in desc and "> [📍] **Canal da raid:**" in desc and "> **__Status__**" in desc, desc)
    t("estilo [emoji] no log", raid_ch.sent[-3][0].split("\n")[0].startswith("> [🗡️] ") and raid_ch.sent[-3][1]["embed"].title == "Log da raid", raid_ch.sent[-3][0])
    t("_linhas: emoji vira [emoji], texto puro e linhas > ficam", R._linhas("❌ erro\nsem emoji\n> **__X__**\n[🥇] a") == "> [❌] erro\nsem emoji\n> **__X__**\n> [🥇] a")
    t("painel mostra o ranking", "Ranking de dano" in painel_msg.embed.description and "<@222222222222222222>" in painel_msg.embed.description)
    c, _ = R.regra_dano(dict(B, hp=500, dano={"7": 10}), 5000, Q, "7")
    t("crédito = dano real (não o valor digitado) e acumula", c["dano"] == {"7": 510} and c["hp"] == 0, c)
    c, _ = R.regra_dano(dict(B, escudos=2), 5000, Q, "7")
    t("escudo absorve: ninguém recebe crédito", "dano" not in c and c == {"escudos": 1})
    c, _ = R.regra_dano(B, 100, Q)
    t("sem autor_id não registra ranking", "dano" not in c)
    t("parse_autor", R.parse_autor("<@!222222222222222222>") == "222222222222222222" and R.parse_autor("") is None)

    # vários bosses no canal + encerrar + raidacontecendo
    await R._criar(bot, Inter("x", raid_ch), lvl, {"nome": "Gaara", "hp": "8k", "escudos": "", "imagem": "https://a.b/g.png"})
    bs = await base.raid_list(5, 10)
    t("2 bosses ativos no mesmo canal", len(bs) == 2 and bs[1]["hp"] == 8000 and bs[1]["imagem"] == "https://a.b/g.png")
    bid2 = bs[1]["id"]
    i = Inter(f"raid:encerrar:{bid}", raid_ch); await R.on_component(bot, i, lvl)
    t("Encerrar pede confirmação (nada encerrado ainda)", "Encerrar a raid" in i.replies[0] and (await base.raid_get(bid))["ativo"])
    i = Inter(f"raid:encerrar_nao:{bid}", raid_ch); await R.on_component(bot, i, lvl)
    t("cancelar não encerra", (await base.raid_get(bid))["ativo"])
    i = Inter(f"raid:encerrar_ok:{bid}", raid_ch, level=3); await R.on_component(bot, i, lvl)
    t("nível<4 não confirma encerrar", (await base.raid_get(bid))["ativo"])
    i = Inter(f"raid:encerrar_ok:{bid}", raid_ch); await R.on_component(bot, i, lvl)
    t("encerrar: ativo=false, painel ENCERRADA sem botões", not (await base.raid_get(bid))["ativo"] and "ENCERRADA" in painel_msg.embed.title and painel_msg.view is None)
    t("raidacontecendo continua true (sobrou outro boss)", (await base.load_scope("channel", "10")).get("raidacontecendo") == "true")
    t("anúncio de encerramento no canal", "encerrou a raid" in raid_ch.sent[-1][0])
    i = Inter(f"raid:dano:{bid}", raid_ch); await R.on_component(bot, i, lvl)
    t("clique em raid encerrada: ephemeral 'já acabou', sem modal", i.modal is None and "já acabou" in i.replies[0])
    i = Inter("raid:dano:9999", raid_ch); await R.on_component(bot, i, lvl)
    t("boss inexistente: ephemeral 'já acabou'", "já acabou" in i.replies[0])
    i = Inter(f"raid:encerrar_ok:{bid2}", raid_ch); await R.on_component(bot, i, lvl)
    t("encerrar o último: raidacontecendo=false", (await base.load_scope("channel", "10")).get("raidacontecendo") == "false")

    # !raidstatus e comandos
    async def say(m, texto=None, **k): say.out.append((texto if texto is not None else k['embed'].description, k))
    say.out = []
    msg = types.SimpleNamespace(guild=types.SimpleNamespace(id=5), channel=types.SimpleNamespace(id=10), author=types.SimpleNamespace(lvl=0))
    adm = types.SimpleNamespace(guild=msg.guild, channel=msg.channel, author=types.SimpleNamespace(lvl=4), reply=None)
    await R.handle(bot, msg, "!raidstatus", "", lvl, say)
    t("!raidstatus sem raid ativa", "Nenhuma raid ativa" in say.out[-1][0])
    await R._criar(bot, Inter("x", raid_ch), lvl, {"nome": "Naruto", "hp": "1000", "escudos": "1", "imagem": ""})
    await R._criar(bot, Inter("x", raid_ch), lvl, {"nome": "Sasuke", "hp": "2000", "escudos": "", "imagem": ""})
    await R.handle(bot, msg, "!raidstatus", "", lvl, say)
    d = say.out[-1][1]["embed"].description
    t("!raidstatus lista os ativos do canal (livre p/ todos)", "Naruto" in d and "Sasuke" in d and "Kyuubi" not in d and "1.000 / 1.000" in d, d)
    msg2 = types.SimpleNamespace(guild=msg.guild, channel=types.SimpleNamespace(id=77), author=msg.author)
    await R.handle(bot, msg2, "!raidstatus", "", lvl, say)
    t("!raidstatus só do canal atual", "Nenhuma raid ativa" in say.out[-1][0])
    await R.handle(bot, adm, "!raidstart", "x", lvl, say)
    t("comando antigo (admin) avisa do painel", "!raid" in say.out[-1][0] and "substituído" in say.out[-1][0])
    for c in ("!raiddmg2", "!raidheal", "!raidrename", "!raidset2", "!raidstatus2"):
        await R.handle(bot, adm, c, "", lvl, say); t(f"{c} avisa do painel", "substituído" in say.out[-1][0])
    for c in ("!raid", "!raidstart", "!raiddmg", "!raidset2", "!raidstatus2"):
        await R.handle(bot, msg, c, "", lvl, say); t(f"{c} por não-admin recusado (só !raidstatus é público)", "administradores" in say.out[-1][0])
    t("estilo: título em texto puro (title) e descrição com > [emoji]", say.out[-1][1]["embed"].title == "Sem permissão" and say.out[-1][0].startswith("> [🚫] "), say.out[-1])
    await R.handle(bot, msg, "!raidstatus", "", lvl, say)
    t("!raidstatus segue público (nível 0)", "administradores" not in say.out[-1][0])

    # !raid [canal]: padrão = canal do comando; com id/menção = outro canal
    C20, C30 = 2000000000000000020, 3000000000000000030
    ch20 = Ch(C20); bot.chs[C20] = ch20
    bot.chs[C30] = Ch(C30); bot.chs[C30].guild = types.SimpleNamespace(me=None, id=99)         # canal de outro servidor
    replies = []
    async def reply(embed=None, view=None, mention_author=False): replies.append((embed.description, view))
    adm.reply = reply
    await R.handle(bot, adm, "!raid", "", lvl, say)
    t("!raid sem argumento: botão para o canal atual", "<#10>" in replies[-1][0] and replies[-1][1].children[0].custom_id == "raid:novo:10", replies[-1])
    await R.handle(bot, adm, "!raid", f"<#{C20}>", lvl, say)
    t("!raid <#id>: botão para o canal indicado", f"<#{C20}>" in replies[-1][0] and replies[-1][1].children[0].custom_id == f"raid:novo:{C20}")
    await R.handle(bot, adm, "!raid", f"{C20} resto", lvl, say)
    t("!raid <id>: aceita ID puro", replies[-1][1].children[0].custom_id == f"raid:novo:{C20}")
    n0 = len(replies)
    await R.handle(bot, adm, "!raid", "abc", lvl, say)
    t("!raid com canal inválido: erro, sem botão", len(replies) == n0 and "❌" in say.out[-1][0])
    await R.handle(bot, adm, "!raid", "999999999999999999", lvl, say)
    t("!raid canal inexistente: erro", len(replies) == n0 and "Não achei o canal" in say.out[-1][0])
    await R.handle(bot, adm, "!raid", str(C30), lvl, say)
    t("!raid canal de outro servidor: erro", len(replies) == n0 and "Não achei o canal" in say.out[-1][0])
    i = Inter(f"raid:novo:{C20}", raid_ch); await R.on_component(bot, i, lvl)
    t("botão novo:<canal> abre formulário com o canal no custom_id", i.modal is not None and i.modal.custom_id == f"raid:m:criar:{C20}")
    i = Inter("x", raid_ch); await R._criar(bot, i, lvl, {"nome": "Remoto", "hp": "5k", "escudos": "", "imagem": ""}, str(C20))
    rb = [b for b in await base.raid_list(5) if b["nome"] == "Remoto"]
    t("criar em outro canal: boss no canal 20, anúncio lá, raidacontecendo lá", len(rb) == 1 and rb[0]["channel_id"] == str(C20) and len(ch20.sent) == 1
      and "RAID START" in ch20.sent[0][1]["embed"].title and (await base.load_scope("channel", str(C20))).get("raidacontecendo") == "true", rb)
    antes = len(await base.raid_list(ativos=False))
    i = Inter("x", raid_ch); await R._criar(bot, i, lvl, {"nome": "Longe", "hp": "5k", "escudos": "", "imagem": ""}, str(C30))
    t("criar em canal de outro servidor: erro e nada salvo", "Não achei o canal" in i.replies[0] and len(await base.raid_list(ativos=False)) == antes)
    i = Inter("x", raid_ch); await R._criar(bot, i, lvl, {"nome": "Longe", "hp": "5k", "escudos": "", "imagem": ""}, "999999999999999999")
    t("criar em canal inexistente: erro e nada salvo", "Não achei o canal" in i.replies[0] and len(await base.raid_list(ativos=False)) == antes)
    t("parse_canal", R.parse_canal("<#1234567890123456>") == "1234567890123456" and R.parse_canal("") is None)

    # sem boss fantasma: canal do painel inexistente / sem permissão / envio do painel falha
    antes = len(await base.raid_list(ativos=False))
    bot2 = Bot(base, {10: raid_ch})
    i = Inter("x", raid_ch); await R._criar(bot2, i, lvl, {"nome": "Fantasma", "hp": "10", "escudos": "", "imagem": ""})
    t("painel inexistente: erro claro e nada salvo", "canal do painel" in i.replies[0] and len(await base.raid_list(ativos=False)) == antes, i.replies)
    sem = Ch(PAINEL_ID, ok=False); bot3 = Bot(base, {10: raid_ch, PAINEL_ID: sem})
    i = Inter("x", raid_ch); await R._criar(bot3, i, lvl, {"nome": "Fantasma", "hp": "10", "escudos": "", "imagem": ""})
    t("sem permissão no painel: erro e nada salvo", "permissão" in i.replies[0] and len(await base.raid_list(ativos=False)) == antes)
    falha = Ch(PAINEL_ID); falha.sent_fail = True; bot4 = Bot(base, {10: raid_ch, PAINEL_ID: falha})
    i = Inter("x", raid_ch); await R._criar(bot4, i, lvl, {"nome": "Fantasma", "hp": "10", "escudos": "", "imagem": ""})
    t("falha ao publicar o painel: boss removido (sem fantasma)", "**não** foi criada" in i.replies[0] and len(await base.raid_list(ativos=False)) == antes)

    # concorrência: 20 golpes simultâneos de 1.000 num boss de 10.000 -> exatamente 0, nunca negativo
    await R._criar(bot, Inter("x", raid_ch), lvl, {"nome": "Treino", "hp": "10000", "escudos": "", "imagem": ""})
    tid = (await base.raid_list(5, 10))[-1]["id"]
    await asyncio.gather(*[R._aplicar_valor(bot, Inter("x", raid_ch), lvl, "dano", tid, "1000") for _ in range(20)])
    t("20 golpes simultâneos: HP final 0, soma exata", (await base.raid_get(tid))["hp"] == 0)


asyncio.run(main())
print(f"{sum(res)}/{len(res)} passaram"); sys.exit(0 if all(res) else 1)
