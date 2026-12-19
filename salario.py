"""!salario: salário semanal pela patente (cargo do Discord) do jogador.

    !salario                       recebe o salário (cooldown de 7 dias)
    !salario reset @jogador        ADM: zera o cooldown do jogador
    !salario reset todos           ADM: zera o cooldown de todo mundo (1 escrita: marca a hora do reset global)
    !salario forcar [@jogador]     ADM: paga mesmo em cooldown (renova o cooldown)

ADM = permissão de Administrador no Discord. Só conta a patente MAIS ALTA do jogador (cargos antigos são ignorados).
Dados: user `salario_em` (timestamp do último salário) e server/salario `salario_reset` (timestamp do último reset global).
Por salário: 2 leituras (jogador e reset global) e 1 escrita das moedas; o XP passa por levels.add_xp.
"""
import asyncio
import re
import time

import discord

from ccpy import levels
from ccpy.util import fmt, is_number, num

COMANDOS = {"!salario", "!salário", "!salary"}
COOLDOWN = 7 * 24 * 3600
VAR_EM, VAR_RESET = "salario_em", "salario_reset"
ESCOPO_RESET = ("server", "salario")

_GENIN, _VEST = "<:genin_band:1583959769318953000>", "<:jounnin_vest:1583959771881541662>"
_ANBU, _SHINOBI = "<:anbu_mask:1583959774364700895>", "<:shinobi_symbol:1583960124001615992>"

# Da patente MAIS ALTA para a mais baixa: ({id do cargo: nome}, ryo, stoken, xp, emoji, cor). Única fonte dos valores.
FAIXAS = [
    ({1134285250516750388: "Capitão Anbu", 1162522116797780098: "Akatsuki", 1134285256523001877: "Kamakuri"},
     10000, 75, 10000, _SHINOBI, 0xFFFFFF),
    ({1134285249862443048: "Anbu"}, 7500, 45, 7500, _ANBU, 0x808080),
    ({1134285247962423356: "Jounnin de Elite"}, 5000, 35, 5000, _VEST, 0x1E5631),
    ({1134285247027085454: "Jounnin", 1134285251846352906: "Nukenin Procurado"}, 3000, 25, 0, _VEST, 0x2E8B57),
    ({1134285245114499073: "Chunnin", 1134285252957847672: "Renegado"}, 1500, 20, 0, _VEST, 0x3CB371),
    ({1134285244346929233: "Genin"}, 500, 10, 0, _GENIN, 0x708090),
]
_MENCAO = re.compile(r"<@!?(\d+)>|(\d{15,21})")


def faixa_do(member):
    """(nome do cargo, faixa) da patente mais alta do membro, ou None. Os outros cargos de patente são ignorados."""
    tem = {r.id for r in getattr(member, "roles", ()) or ()}
    for faixa in FAIXAS:
        for rid, nome in faixa[0].items():
            if rid in tem:
                return nome, faixa
    return None


def _saldo(d, k):
    """Número da variável (vazia/inválida = 0). Saldos podem ter decimais."""
    v = d.get(k)
    return num(v) if v is not None and is_number(str(v)) else 0.0


def _ts(d, k):
    return int(_saldo(d, k))


def proximo(us, reset_global):
    """Timestamp em que o próximo salário libera (0 = já liberado)."""
    ultimo = _ts(us, VAR_EM)
    return ultimo + COOLDOWN if ultimo > reset_global else 0


def eh_admin(member):
    p = getattr(member, "guild_permissions", None)
    return bool(p and p.administrator)


def _emo(nome, uid=None, us=None):
    """Emoji da moeda; o de Ryo segue a escolha do jogador (`us` = escopo dele, já lido)."""
    try:
        import leth_shop
        return leth_shop.lembrar_pref(uid, us) if nome == "ryo" else leth_shop.emo(nome)
    except Exception:
        return {"stoken": "🪙", "ryo": "🪙"}.get(nome, "")


def _emb(titulo, desc, cor):
    return discord.Embed(title=titulo, description=desc, colour=discord.Colour(cor))


def _quando(t):
    return f"<t:{t}:R> (<t:{t}:f>)"


def _lock(bot, uid):
    if getattr(bot, "locks", None) is None:
        from ccpy.locks import UserLocks
        bot.locks = UserLocks()
    return bot.locks.setdefault(int(uid), asyncio.Lock())


async def _reset_global(base):
    return _ts(await base.load_scope(*ESCOPO_RESET), VAR_RESET)


async def pagar(bot, member, forcar=False, agora=None):
    """Paga o salário de `member`. Devolve o embed da resposta (recebido, em cooldown ou sem patente)."""
    agora = int(agora or time.time())
    achou = faixa_do(member)
    if achou is None:
        lista = "\n".join(f"- {f[4]} {' / '.join(f[0].values())}" for f in FAIXAS)
        return _emb("Sem salário", f"Você não tem uma patente com salário.\n\n{lista}", 0xED4245)
    cargo, (_, ryo, stoken, xp, emoji, cor) = achou
    uid = str(member.id)
    async with _lock(bot, uid):
        us = await bot.base.load_scope("user", uid)
        libera = proximo(us, await _reset_global(bot.base))
        if libera > agora and not forcar:
            return _emb(f"Salário ({cargo})", f"## ⏳ Salário já recebido!\nPróximo salário {_quando(libera)}", 0xED4245)
        await bot.base.upsert_many([("user", uid, "ryo", fmt(_saldo(us, "ryo") + ryo)), ("user", uid, "s-token", fmt(_saldo(us, "s-token") + stoken)),
                                    ("user", uid, VAR_EM, str(agora))])
        if xp:
            await levels.add_xp(bot.base, uid, xp)
    linhas = [f"# {emoji} Salário Recebido!", f"+ {_emo('ryo', uid, us)} **{levels.n(ryo)}** Ryo", f"+ {_emo('stoken')} **{levels.n(stoken)}** S-Token"]
    if xp:
        linhas.append(f"+ ✨ **{levels.n(xp)}** XP")
    linhas += ["", f"Próximo Salário em {_quando(agora + COOLDOWN)}"]
    return _emb(f"Salário ({cargo})", "\n".join(linhas), cor)


async def _membro(message, toks):
    """Membro marcado (menção ou ID) nos tokens, ou None."""
    for tk in toks:
        m = _MENCAO.fullmatch(tk)
        if m:
            uid = int(m.group(1) or m.group(2))
            try:
                return message.guild.get_member(uid) or await message.guild.fetch_member(uid)
            except Exception:
                return None
    return None


async def handle(bot, message, args, say):
    if message.guild is None:
        return await say(message, "Use este comando em um servidor.")
    sub = args[0].lower() if args else ""
    if sub not in ("reset", "resetar", "forcar", "forçar"):
        return await say(message, embed=await pagar(bot, message.author))
    if not eh_admin(message.author):
        return await say(message, embed=_emb("Sem permissão", "🚫 Só quem tem **Administrador** no servidor pode usar isso.", 0xED4245))
    if sub.startswith("for"):
        alvo = await _membro(message, args[1:]) if len(args) > 1 else message.author
        if alvo is None:
            return await say(message, "Não achei esse jogador no servidor. Uso: `!salario forcar [@jogador]`.")
        return await say(message, embed=await pagar(bot, alvo, forcar=True))
    if len(args) > 1 and args[1].lower() in ("todos", "geral", "global"):
        await bot.base.upsert_many([(*ESCOPO_RESET, VAR_RESET, str(int(time.time())))])
        return await say(message, "🔄 Cooldown do salário zerado para **todos**.")
    alvo = await _membro(message, args[1:])
    if alvo is None:
        return await say(message, "Uso: `!salario reset @jogador` ou `!salario reset todos`.")
    await bot.base.upsert_many([("user", str(alvo.id), VAR_EM, "0")])
    await say(message, f"🔄 Cooldown do salário de {alvo.mention} zerado.")
