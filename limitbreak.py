"""!limitebreak <usuário> <níveis> — Limit Break automático.

Regras (anúncio da staff):
  - só no nível 100; até 3 limit breaks por personagem (Limit 1, Limit 2, Unlimited), sempre na ordem;
  - retroceder de 1 a 33 níveis; custo = 10 S-Ryo por nível (máx. 330), pago em S-Ryo, S-Token ou os dois;
  - cada limite exige uma patente (cargo do Discord) ou uma mais alta (progressão). Sem ela o custo sobe 50% (CONDICAO_BURLADA);
    só no Unlimited (limite 3, exige Anbu ou mais alto) o custo dobra (20 S-Ryo por nível retrocedido);
  - quebrar o Unlimited remove o cap de nível 100 do jogador (ccpy/levels.py: `quebroulimite3`).
Os buffs NÃO são aplicados aqui: o Reset Status do CC (`!rs`) já lê as variáveis que este comando grava
(quebroulimite1..3, NiveisRetrocedidos1..3, limiteatual) e aplica HP/Chakra/defesa/dano/subs.
Quem paga: o próprio jogador. Staff pode abrir o menu para outro jogador; o valor sai do saldo do jogador alvo.
"""
import asyncio
import logging
import math

import discord

import leth_shop as L
from ccpy import levels
from ccpy.util import fmt

log = logging.getLogger("ccpy.limitbreak")

COMANDOS = {"!limitebreak"}          # o !limitbreak antigo (manual, do CC) continua existindo para a staff
EXPIRA = L.EXPIRA
NIVEL_PARA_QUEBRAR = 100
MIN_NIVEIS, MAX_NIVEIS = 1, 33
CUSTO_POR_NIVEL = 10
CONDICAO_BURLADA = {1: 1.5, 2: 1.5, 3: 2.0}   # sem a patente exigida: custo x1,5 (Limite 1 e 2) ou x2 (Unlimited)

# limite -> (nome, ids dos cargos aceitos {id: nome}, cor, imagem, cargo "Upgrade" do !cargo, texto)
LIMITES = {
    1: ("Limite 1", {1134285245114499073: "Chunnin", 1134285252957847672: "Renegado"}, 0xFF4500,
        "https://images-ext-1.discordapp.net/external/gnB2s0UxTtEHRzWnsIBAFnvBVd0MowhhMsgY2zyczeI/https/i.redd.it/eijtr5d4ytoe1.gif?width=1139&height=612",
        "limitbroken1", "liberou o Limite 1! Níveis retrocedidos: **{n}**. Um passo mais próximo do verdadeiro poder ninja."),
    2: ("Limite 2", {1134285247027085454: "Jounnin", 1134285251846352906: "Nukenin"}, 0xFF6347,
        "https://images-ext-1.discordapp.net/external/D4P_kCOSMC1ToTQEWUowdoq1V4LGFDWmpYVnlu1sn8k/https/i.pinimg.com/originals/62/96/b1/6296b18781593a9b10074d7b26b362b3.gif",
        "limitbroken2", "rompeu o Limite 2! Níveis retrocedidos: **{n}**. A jornada do shinobi não conhece limites."),
    3: ("Unlimited", {1134285249862443048: "Anbu", 1134285250516750388: "Capitão Anbu",
                      1162522116797780098: "Akatsuki", 1134285256523001877: "Kamakuri"}, 0xFF0000,
        "https://media.discordapp.net/attachments/1162477963049181466/1470133590087172176/99d1ec8b1fce6845f422f3796b002688.gif?ex=698a3019&is=6988de99&hm=ab49f9e3cd110479d0108f8cf7a7eded1b990742fd16fdb2ee2e08e5d07a12bc",
        "unlimited", "destruiu o Unlimited! Níveis retrocedidos: **{n}**. A lenda do shinobi cresce a cada batalha."),
}
BUFFS = {1: "+100 ❤️ e +100 🌀 por nível · 500 defesa inata · 10% dano extra inato",
         2: "+100 ❤️ e +100 🌀 por nível · 1500 defesa inata · 20% dano extra inato · 4 usos de subs",
         3: "+100 ❤️ e +100 🌀 por nível · 2500 defesa inata total · 35% dano extra inato total · 5 usos de subs"}


# ------------------------------------------------------------------ regras (puras, testáveis)
def _quebrou(d, k):
    return str(d.get(f"quebroulimite{k}", "")).strip().lower() == "true"


def proximo_limite(d):
    """1, 2 ou 3 = próximo limite a quebrar; None = os 3 já foram quebrados."""
    for k in (1, 2, 3):
        if not _quebrou(d, k):
            return k
    return None


def acrescimo(limite):
    """Texto do acréscimo sem a patente: '+50%' ou '+100%'."""
    return f"+{round((CONDICAO_BURLADA[limite] - 1) * 100)}%"


def custo(niveis, tem_patente, limite=1):
    base = CUSTO_POR_NIVEL * niveis
    return base if tem_patente else math.ceil(base * CONDICAO_BURLADA[limite])


def patente_do(member, limite):
    """Nome da patente que atende o limite (ou None). As patentes são uma progressão: a do limite OU uma mais alta vale."""
    ids = {i: n for k in range(limite, 4) for i, n in LIMITES[k][1].items()}
    for r in getattr(member, "roles", ()) or ():
        if r.id in ids:
            return ids[r.id]
    return None


def validar(d, nivel, niveis):
    """Devolve (limite, erro). `d` = variáveis do jogador, `nivel` = nível atual."""
    if not MIN_NIVEIS <= niveis <= MAX_NIVEIS:
        return None, f"Escolha de **{MIN_NIVEIS} a {MAX_NIVEIS}** níveis para retroceder."
    lim = proximo_limite(d)
    if lim is None:
        return None, "Esse personagem já usou os **3 limit breaks**."
    if nivel < NIVEL_PARA_QUEBRAR:
        return None, f"Só é possível quebrar o limite no **nível {NIVEL_PARA_QUEBRAR}** (nível atual: {nivel})."
    return lim, None


def _estado(d):
    linhas = []
    for k in (1, 2, 3):
        nome = LIMITES[k][0]
        linhas.append(f"• {nome}: {'✅ ' + str(d.get(f'niveisretrocedidos{k}', 0)) + ' níveis' if _quebrou(d, k) else '—'}")
    return "\n".join(linhas)


# ------------------------------------------------------------------ gravação
async def aplicar(bot, uid, niveis, pago_sryo, pago_stoken):
    """Revalida tudo sob a trava do jogador, cobra e grava o limit break. Devolve dict com o resultado; levanta L.ErroLoja."""
    uid = str(uid)
    base = bot.base
    async with bot.locks.setdefault(int(uid), asyncio.Lock()):
        d = await base.load_scope("user", uid)
        u = await levels.get_user(base, uid)
        lim, erro = validar(d, u["level"], niveis)
        if erro:
            raise L.ErroLoja(erro)
        sr, stk = L._saldo(d, L.VAR_SRYO), L._saldo(d, L.VAR_STOKEN)
        if pago_sryo < 0 or pago_stoken < 0 or sr < pago_sryo or stk < pago_stoken:
            raise L.ErroLoja("Saldo insuficiente para esse pagamento.")
        rows = [("user", uid, f"quebroulimite{lim}", "true"),
                ("user", uid, f"niveisretrocedidos{lim}", str(niveis)),
                ("user", uid, "limiteatual", str(lim)),
                ("user", uid, f"cargo_{LIMITES[lim][4]}", "1")]          # cargo "Upgrade" do !cargo
        if pago_sryo:
            rows.append(("user", uid, L.VAR_SRYO, fmt(sr - pago_sryo)))
        if pago_stoken:
            rows.append(("user", uid, L.VAR_STOKEN, fmt(stk - pago_stoken)))
        try:
            await L._gravar(base, rows)             # cobrança + limite numa gravação só
        except Exception:
            log.exception("limitbreak: falha ao gravar para %s (nada deve ter sido cobrado)", uid)
            raise L.ErroLoja("Não consegui concluir agora. **Nada foi cobrado.** Tente de novo em instantes.")
        try:
            r = await levels.set_level(base, uid, NIVEL_PARA_QUEBRAR - niveis)
        except Exception:
            log.exception("limitbreak: limite gravado mas o nível de %s NÃO foi reduzido", uid)
            antigo = [("user", uid, f"quebroulimite{lim}", str(d.get(f"quebroulimite{lim}", "false"))),
                      ("user", uid, f"niveisretrocedidos{lim}", str(d.get(f"niveisretrocedidos{lim}", 0))),
                      ("user", uid, "limiteatual", str(d.get("limiteatual", 0))),
                      ("user", uid, f"cargo_{LIMITES[lim][4]}", str(d.get(f"cargo_{LIMITES[lim][4]}", "0"))),
                      ("user", uid, L.VAR_SRYO, fmt(sr)), ("user", uid, L.VAR_STOKEN, fmt(stk))]
            try:
                await L._gravar(base, antigo)       # desfaz: devolve o dinheiro e o estado
                await levels.invalidar(base, uid)
            except Exception:
                log.error("limitbreak: NÃO consegui desfazer o limite %s de <@%s>. Confira saldo e variáveis.", lim, uid)
            raise L.ErroLoja("Não consegui reduzir o nível. **Nada foi cobrado.** Tente de novo em instantes.")
        await levels.invalidar(base, uid)           # recarrega com o limite novo (cap, limite atual)
        d2 = await base.load_scope("user", uid)
    return {"limite": lim, "niveis": niveis, "nivel": r["level"], "pago_sryo": pago_sryo, "pago_stoken": pago_stoken,
            "saldo_sryo": sr - pago_sryo, "saldo_stoken": stk - pago_stoken, "estado": _estado(d2)}


async def resetar(bot, uid):
    """Zera os limit breaks (e os cargos Upgrade). Também limpa as chaves antigas com maiúsculas, se existirem."""
    uid = str(uid)
    rows = [("user", uid, "limiteatual", "0")]
    for k in (1, 2, 3):
        rows += [("user", uid, f"quebroulimite{k}", "false"), ("user", uid, f"niveisretrocedidos{k}", "0"),
                 ("user", uid, f"NiveisRetrocedidos{k}", "0"), ("user", uid, f"cargo_{LIMITES[k][4]}", "0")]
    async with bot.locks.setdefault(int(uid), asyncio.Lock()):
        await L._gravar(bot.base, rows)
        await levels.invalidar(bot.base, uid)


# ------------------------------------------------------------------ visual
def embed_resultado(nome, r):
    t, _, cor, img, _, txt = LIMITES[r["limite"]]
    e = discord.Embed(title=f"🔥 {t} Quebrado", colour=cor,
                      description=f"`{nome}` " + txt.format(n=r["niveis"]))
    pag = " + ".join(x for x in (f"{L.emo('sryo')} {L._n(r['pago_sryo'])} S-Ryo" if r["pago_sryo"] else "",
                                 f"{L.emo('stoken')} {L._n(r['pago_stoken'])} S-Token" if r["pago_stoken"] else "") if x)
    e.add_field(name="Pago", value=pag or "—", inline=True)
    e.add_field(name="Novo nível", value=str(r["nivel"]), inline=True)
    e.add_field(name="Buffs", value=BUFFS[r["limite"]] + "\nUse `!rs` para aplicar os buffs.", inline=False)
    e.set_image(url=img)
    e.set_footer(text="📜 Estado Atual:\n" + r["estado"])
    return e


def embed_pedido(nome, lim, niveis, nivel, patente, total, sr, stk, extra=""):
    t, ids, cor, img, _, _ = LIMITES[lim]
    exigidos = ", ".join(ids.values())
    cond = f"✅ {patente}" if patente else f"❌ sem patente ({exigidos}) — custo {acrescimo(lim)}"
    e = discord.Embed(title=f"🔥 Quebrar {t}?", colour=cor, description=(
        f"`{nome}` vai retroceder **{niveis}** nível(is): {nivel} → **{nivel - niveis}**.\n"
        f"Ganha **+{niveis * 100}** ❤️ e 🌀. {extra}"))
    e.add_field(name="Condição", value=cond, inline=False)
    e.add_field(name="Custo", value=f"**{L._n(total)}** (S-Ryo e/ou S-Token)", inline=True)
    e.add_field(name="Saldo", value=f"{L.emo('sryo')} {L._n(sr)} · {L.emo('stoken')} {L._n(stk)}", inline=True)
    e.add_field(name="Buffs do limite", value=BUFFS[lim], inline=False)
    e.set_footer(text=f"Esta mensagem some em {EXPIRA // 60} minutos. Escolha como pagar para confirmar.")
    return e


# ------------------------------------------------------------------ menu de pagamento
class ViewPag(L._ViewDono):
    def __init__(self, bot, dono, alvo, niveis, total, sr, stk):
        super().__init__(dono, timeout=EXPIRA)
        self.bot, self.alvo, self.niveis, self.total, self.sr, self.stk = bot, alvo, niveis, total, sr, stk
        self.message = None
        B = discord.ButtonStyle
        self.add_item(L._botao("Pagar com S-Ryo", B.green, self.so_sryo, L.emo("sryo"), disabled=sr < total))
        self.add_item(L._botao("Pagar com S-Token", B.green, self.so_stoken, L.emo("stoken"), disabled=stk < total))
        self.add_item(L._botao("Dividir os dois", B.blurple, self.dividir, "💱", disabled=sr + stk < total))
        self.add_item(L._botao("Cancelar", B.red, self.cancelar, "❌"))

    async def so_sryo(self, i):
        await self._pagar(i, self.total, 0)

    async def so_stoken(self, i):
        await self._pagar(i, 0, self.total)

    async def dividir(self, i):
        await i.response.send_modal(ModalDividir(self))

    async def cancelar(self, i):
        self.stop()
        await i.response.edit_message(embed=L._embed("❌ Limit Break cancelado", "Nada foi cobrado."), view=None)

    async def _pagar(self, i, sryo, stoken):
        await i.response.defer()
        self.stop()
        nome = getattr(self.alvo, "display_name", str(self.alvo))
        try:
            r = await aplicar(self.bot, self.alvo.id, self.niveis, sryo, stoken)
        except L.ErroLoja as e:
            return await i.edit_original_response(embed=L._embed("❌ Limit Break não realizado", str(e)), view=None)
        await i.edit_original_response(embed=embed_resultado(nome, r), view=None)

    async def on_timeout(self):
        if self.message is not None:
            try:
                await self.message.delete()
            except Exception:
                pass


class ModalDividir(discord.ui.Modal):
    def __init__(self, pai):
        super().__init__(title="Dividir pagamento", timeout=EXPIRA)
        self.pai = pai
        self.lo, self.hi = max(0, pai.total - int(pai.stk)), min(int(pai.sr), pai.total)
        self.campo = discord.ui.TextInput(label="S-Ryo a pagar (resto: S-Token)", placeholder=f"entre {self.lo} e {self.hi}",
                                          default=str(self.hi), min_length=1, max_length=9)
        self.add_item(self.campo)

    async def on_submit(self, i):
        p, txt = self.pai, (self.campo.value or "").strip()
        if not txt.isdigit() or not self.lo <= int(txt) <= self.hi:
            return await i.response.send_message(
                f"Os S-Ryo precisam estar entre **{self.lo}** e **{self.hi}** (o resto sai do S-Token).", ephemeral=True)
        await p._pagar(i, int(txt), p.total - int(txt))


# ------------------------------------------------------------------ comando
async def handle(bot, message, cmd, args, level_of, staff_fn, target_fn, say=None):
    """target_fn(tokens) -> (id|None, restante). staff_fn(message, level_of) -> bool."""
    say = say or L._say
    uso = (f"Uso: `!limitebreak @usuario <níveis a retroceder ({MIN_NIVEIS}-{MAX_NIVEIS})>` — "
           f"{CUSTO_POR_NIVEL} S-Ryo por nível, só no nível {NIVEL_PARA_QUEBRAR}.")
    uid, resto = target_fn(args)
    if args and args[0].lower() in ("reset", "resetar") and uid:
        if not staff_fn(message, level_of):
            return await say(message, "Só a staff pode resetar limit breaks.")
        await resetar(bot, uid)
        return await say(message, f"⚔️ Limites de <@{uid}> restaurados. Use `!rs` para recalcular o status.")
    uid = uid or message.author.id
    if len(resto) != 1 or not resto[0].isdigit():
        return await say(message, uso)
    niveis = int(resto[0])
    if uid != message.author.id and not staff_fn(message, level_of):
        return await say(message, "Você só pode quebrar o limite do **seu** personagem.")
    member = message.guild.get_member(uid) if message.guild else None
    if member is None and message.guild:
        try:
            member = await message.guild.fetch_member(uid)
        except Exception:
            member = None
    if member is None:
        return await say(message, "Não encontrei esse jogador neste servidor.")
    d = await bot.base.load_scope("user", str(uid))
    u = await levels.get_user(bot.base, uid)
    lim, erro = validar(d, u["level"], niveis)
    if erro:
        return await say(message, f"❌ {erro}")
    patente = patente_do(member, lim)
    total = custo(niveis, bool(patente), lim)
    sr, stk = L._saldo(d, L.VAR_SRYO), L._saldo(d, L.VAR_STOKEN)
    if sr + stk < total:
        return await say(message, f"❌ Saldo insuficiente: custo **{L._n(total)}**, você tem {L.emo('sryo')} {L._n(sr)} + {L.emo('stoken')} {L._n(stk)}.")
    view = ViewPag(bot, message.author.id, member, niveis, total, sr, stk)
    view.message = await say(message, embed=embed_pedido(member.display_name, lim, niveis, u["level"], patente, total, sr, stk), view=view)