"""Comandos nativos do ccpy (não vêm do CC): !importar (arsenal permanente de comandos) e !cargo (cargos próprios do bot)."""
import io
import json
import re
import unicodedata
import zipfile

import discord

from ccpy import arsenal, levels

PRIORITY = {"!importar", "!cargo"}   # os comandos de nível (LEVEL_CMDS, mais abaixo) também são tratados antes dos do CC   # tratado ANTES dos comandos do CC (nenhum golpe importado pode sequestrar o gatilho)


async def _say(message, text):
    await message.reply(text, mention_author=False)


def _is_owner(message, level_of):
    """Dono do servidor ou Command Creator (COMMAND_CREATOR_IDS)."""
    return message.author.id == message.guild.owner_id or level_of(message.author) >= 5


def _clip(lines, limit=1800):
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"


def _summary(rep, saved):
    lines = []
    for it in rep.accepted:
        trig = ", ".join(f"`{t.strip()}`" for t in str(it.get("tword", "")).split("|") if t.strip())
        tag = " (atualizado)" if any(f"[{it['token']}]" in r for r in rep.replaced) else ""
        lines.append(f"{'✅' if saved else '🔎'} **{it['filename']}** [{it['token']}] · {it['ttype']} · {trig} · permissão {it['minperms']}{tag}")
    lines += [f"❌ **{label}** — {why}" for label, why in rep.rejected]
    lines += [f"⚠️ **{label}** — {why}" for label, why in rep.warnings]
    return lines


async def _importar(bot, message, args, level_of):
    if not _is_owner(message, level_of):
        return await _say(message, "Só o dono do servidor pode importar comandos.")
    sub, rest = (args[0].lower() if args else ""), args[1:]
    if sub in ("comando", "comandos", "validar", "testar"):
        save = sub in ("comando", "comandos")
        files = [a for a in message.attachments]
        if not files:
            return await _say(message, "Anexe o arquivo `.json` do comando na mesma mensagem: `!importar comando` + arquivo.")
        lines, saved_n = [], 0
        for att in files:
            if not att.filename.lower().endswith(".json"):
                lines.append(f"❌ **{att.filename}** — só aceito arquivos `.json`")
                continue
            if att.size > arsenal.MAX_BYTES:
                lines.append(f"❌ **{att.filename}** — maior que {arsenal.MAX_BYTES // 1024} KB")
                continue
            rep = arsenal.inspect(await att.read(), bot.registry)
            if save and rep.accepted:
                await bot.base.save_arsenal(rep.accepted, message.author.id)
                saved_n += len(rep.accepted)
            lines += _summary(rep, save)
        if save and saved_n:
            await bot.reload_registry()
            lines.append(f"\n📦 {saved_n} comando(s) guardado(s) no arsenal e já ativos. Total: {len(bot.registry.commands)} comandos.")
        elif not save:
            lines.append("\n(Só validei; nada foi salvo. Use `!importar comando` para guardar.)")
        return await _say(message, _clip(lines))
    if sub in ("listar", "lista"):
        rows = await bot.base.list_arsenal()
        lines = [f"`{r['token']}` **{r['filename']}** — {', '.join(t.strip() for t in str(r['payload'].get('tword', '')).split('|'))}"
                 for r in rows]
        return await _say(message, _clip(["📦 **Arsenal** (" + str(len(rows)) + "):"] + lines) if rows else "O arsenal está vazio.")
    if sub in ("remover", "apagar") and rest:
        ok = await bot.base.delete_arsenal(rest[0])
        if ok:
            await bot.reload_registry()
        return await _say(message, f"`{rest[0]}` {'removido do arsenal.' if ok else 'não está no arsenal (comandos do zip original não são removidos por aqui).'}")
    if sub == "exportar":
        rows = await bot.base.list_arsenal()
        if not rows:
            return await _say(message, "O arsenal está vazio.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for r in rows:
                name = re.sub(r"[^\w-]+", "_", r["filename"] or "comando")[:40]
                z.writestr(f"{name}-{r['token']}.json", json.dumps(r["payload"], ensure_ascii=False, indent=2))
        buf.seek(0)
        return await message.reply("Backup do arsenal (mesmo formato do CC):", file=discord.File(buf, "comandos-arsenal.zip"),
                                   mention_author=False)
    await _say(message, "Uso: `!importar comando` (+ .json anexado) · `!importar validar` (+ .json, não salva) · "
                        "`!importar listar` · `!importar remover <token>` · `!importar exportar`")


# ---------------- !cargo: cargos PRÓPRIOS do bot (substituem os cargos do Discord) ----------------
# O cargo fica guardado no banco do bot (variável de usuário `cargo_<nome>` = 1), não no Discord.
# Os comandos do CC continuam usando `$hasRole[$authorID;<ID do cargo do Discord>]`: o bot traduz esse ID para o cargo
# próprio correspondente (tabela ROLES abaixo). Para incluir outro cargo, basta uma linha nova em ROLES.
ACEITAR_CARGO_DO_DISCORD = True   # True = quem ainda tem o cargo do Discord também passa (transição). False = só vale o cargo do bot.

# nome do comando -> (ID do cargo ANTIGO no Discord, nome de exibição, apelidos, categoria)
ESP, BIJ, RACA = "esp", "bij", "raca"
CATEGORIAS = [(ESP, "[🥋] Especialidades:"), (BIJ, "[🦊] Bijuus:"), (RACA, "[🧬] Raças:")]
ROLES = {
    "taijutsu": (1134285258888589323, "Taijutsu", (), ESP),
    "genjutsu": (1134285261069635605, "Genjutsu", (), ESP),
    "ninjutsu": (1134285260486615050, "Ninjutsu", (), ESP),
    "kenjutsu": (1137782250818261053, "Kenjutsu", (), ESP),
    "tsusagi":  (1134285293374148698, "Tsusagi ( 0 Caudas )", ("0caudas", "coelho"), BIJ),
    "shukaku":  (1134285295978815568, "Shukaku ( 1 Cauda )", ("1cauda",), BIJ),
    "matatabi": (1134285297622974525, "Matatabi ( 2 Caudas )", ("2caudas",), BIJ),
    "isobu":    (1134285299002916925, "Isobu ( 3 Caudas )", ("3caudas",), BIJ),
    "songoku":  (1134285299854360647, "Songoku ( 4 Caudas )", ("4caudas", "goku"), BIJ),
    "kokuo":    (1134285300621901886, "Kokuo ( 5 Caudas )", ("5caudas",), BIJ),
    "saiken":   (1134285302257696778, "Saiken ( 6 Caudas )", ("6caudas",), BIJ),
    "chomei":   (1134285303583080589, "Chomei ( 7 Caudas )", ("7caudas",), BIJ),
    "gyuuki":   (1134285304627470336, "Gyuuki ( 8 Caudas )", ("gyuki", "8caudas"), BIJ),
    "kurama":   (1134285305571184640, "Kurama ( 9 Caudas )", ("9caudas",), BIJ),
    # raças: só uma por pessoa (o Reset Status multiplica HP/Chakra/Defesa por cada raça que a pessoa tiver)
    "humano":      (1476212093781938217, "Humano/Shinobi", ("humanoshinobi", "shinobi"), RACA),
    "homemcobra":  (1476212301257244772, "Homem Cobra", ("cobra", "humanocobra"), RACA),
    "homempeixe":  (1476213325850349618, "Homem Peixe", ("peixe", "humanopeixe"), RACA),
    "marionete":   (1476213982183428106, "Marionete", (), RACA),
    "mecha":       (1476213125484380180, "Mecha", (), RACA),
    "otsutsuki":   (1476213406888366212, "Otsutsuki", (), RACA),
    "wendigo":     (1476213585267920980, "Wendigo", (), RACA),
}
GROUPS = {"especialismos": ("taijutsu", "genjutsu", "ninjutsu", "kenjutsu"),
          "especialidades": ("taijutsu", "genjutsu", "ninjutsu", "kenjutsu")}
# Quem pode usar o !cargo: quem tiver QUALQUER um destes cargos do Discord (em qualquer servidor onde o bot esteja).
CARGO_AUTORIZADOS = {
    1529861458475880508: "Command Makers",
    1507026116723081236: "Testers",
    1529861401831805089: "Donos (servidor de Command Makers)",
    1134285162738372731: "Donos (servidor principal)",
}
_ALIAS, _BY_ID = {}, {}
for _k, (_id, _nome, _al, _cat) in ROLES.items():
    _ALIAS[_k] = _k
    _ALIAS.update({a: _k for a in _al})
    _BY_ID[_id] = _k


def _var(key):
    return f"cargo_{key}"


async def user_roles(base, uid):
    """Conjunto de cargos próprios (chaves de ROLES) que o usuário tem."""
    data = await base.load_scope("user", str(uid))
    return {k for k in ROLES if str(data.get(_var(k), "")).strip() == "1"}


async def internal_has_role(base, uid, rid, cache=None):
    """Usada por $hasRole. Devolve True/False se `rid` é um cargo que o bot gerencia; None = não é, consulte o Discord.
    Cargo próprio concedido -> True. Sem o cargo próprio: False (ou None se ACEITAR_CARGO_DO_DISCORD, p/ checar o Discord)."""
    try:
        key = _BY_ID.get(int(str(rid).strip()))
    except ValueError:
        return None
    if key is None:
        return None
    try:
        if cache is not None and uid in cache:
            have = cache[uid]
        else:
            have = await user_roles(base, uid)
            if cache is not None:
                cache[uid] = have
    except Exception:    # banco indisponível: não derruba o comando, cai no cargo do Discord
        return None
    if key in have:
        return True
    return None if ACEITAR_CARGO_DO_DISCORD else False


def _norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def _cargo_target(tokens):
    """Primeiro token que for menção (<@id>) ou ID numérico. Devolve (id, tokens_restantes)."""
    for i, t in enumerate(tokens):
        m = re.fullmatch(r"<@!?(\d+)>|(\d{15,21})", t)
        if m:
            return int(m.group(1) or m.group(2)), tokens[:i] + tokens[i + 1:]
    return None, tokens


def _lista_cargos(have=None):
    """Cargos agrupados por categoria. `have` (conjunto de chaves): mostra só os que a pessoa tem; vazio -> '(nenhum)'."""
    out = []
    for cat, titulo in CATEGORIAS:
        out.append(f"**{titulo}**")
        itens = [f"- {v[1]}" for k, v in ROLES.items() if v[3] == cat and (have is None or k in have)]
        out += itens or ["- (nenhum)"]
        out.append("")
    return "\n".join(out).rstrip()


def _cargo_help():
    return ("## Uso:\n"
            "- !cargo dar `@usuario` <cargo> [cargo...]\n"
            "- !cargo tirar `@usuario` <cargo> [cargo...]\n"
            "- !cargo ver `@usuario`\n"
            "- !cargo listar\n"
            "\n"
            "## Cargos:\n"
            + _lista_cargos() + "\n"
            "-# `especialidades` concede as 4 de uma vez · Raça: só uma por pessoa (a nova substitui a anterior) · use `!rs` depois para aplicar")


def _staff(message, level_of):
    """Autorizado: cargo da lista CARGO_AUTORIZADOS ou Command Creator (IDs em COMMAND_CREATOR_IDS no .env)."""
    tem_cargo = any(r.id in CARGO_AUTORIZADOS for r in getattr(message.author, "roles", ()))
    return tem_cargo or level_of(message.author) >= 5


async def role_override(base, uid, rid, cache=None):
    """$hasRole: cargos próprios (!cargo) e cargos de nível (faixas do XP) substituem os cargos do Discord."""
    r = await internal_has_role(base, uid, rid, cache)
    return r if r is not None else await levels.tier_has_role(base, uid, rid, cache)


def _resolve(names):
    """Tokens -> (chaves de cargo, desconhecidos). Junta palavras vizinhas ('homem cobra' -> homemcobra)."""
    keys, unknown, i = [], [], 0
    toks = [_norm(t) for t in names]
    toks = [t for t in toks if t]
    while i < len(toks):
        for span in (2, 1):
            cand = "".join(toks[i:i + span])
            if len(toks[i:i + span]) < span:
                continue
            if cand in GROUPS:
                keys += [k for k in GROUPS[cand] if k not in keys]
            elif cand in _ALIAS:
                if _ALIAS[cand] not in keys:
                    keys.append(_ALIAS[cand])
            else:
                continue
            i += span
            break
        else:
            unknown.append(toks[i])
            i += 1
    return keys, unknown


async def _cargo(bot, message, args, level_of):
    if not _staff(message, level_of):
        return await _say(message, "Você não tem permissão para conceder ou retirar cargos. "
                                   "Só Command Makers, Testers e Donos podem usar `!cargo`.")
    sub, rest = (args[0].lower() if args else ""), args[1:]
    if sub in ("listar", "lista"):
        return await _say(message, "## Cargos:\n" + _lista_cargos())
    if sub in ("ver", "mostrar"):
        uid, _ = _cargo_target(rest)
        if uid is None:
            return await _say(message, "Marque o usuário (ou use o ID dele).\n" + _cargo_help())
        have = await user_roles(bot.base, uid)
        member = message.guild.get_member(uid)
        nome = member.display_name if member is not None else str(uid)
        return await _say(message, f"## Cargos de {nome}:\n" + _lista_cargos(have))
    if sub not in ("dar", "dá", "da", "add", "tirar", "remover", "rm"):
        return await _say(message, _cargo_help())
    give = sub in ("dar", "dá", "da", "add")
    uid, names = _cargo_target(rest)
    if uid is None:
        return await _say(message, "Marque o usuário (ou use o ID dele).\n" + _cargo_help())
    keys, unknown = _resolve(names)
    if unknown or not keys:
        return await _say(message, f"Cargo desconhecido: {', '.join('`' + u + '`' for u in unknown) or '(nenhum informado)'}\n" + _cargo_help())
    racas = [k for k in keys if ROLES[k][3] == RACA]
    if give and len(racas) > 1:
        return await _say(message, "Uma pessoa só pode ter **uma raça**. Escolha apenas uma: " + ", ".join(f"**{ROLES[k][1]}**" for k in racas))
    have = await user_roles(bot.base, uid)
    trocadas = [k for k in have if give and racas and ROLES[k][3] == RACA and k not in racas]   # raça nova substitui a antiga
    changed = [k for k in keys if (k in have) != give]
    same = [k for k in keys if k not in changed]
    rows = [("user", str(uid), _var(k), "1" if give else "0") for k in changed] + [("user", str(uid), _var(k), "0") for k in trocadas]
    if rows:
        await bot.base.upsert_many(rows)
    lines = []
    if changed:
        lines.append(f"{'✅ Concedido a' if give else '🗑️ Retirado de'} <@{uid}>: " + ", ".join(f"**{ROLES[k][1]}**" for k in changed))
    if trocadas:
        lines.append("🔁 Raça anterior removida: " + ", ".join(f"**{ROLES[k][1]}**" for k in trocadas))
    if same:
        lines.append("↪️ Sem mudança: " + ", ".join(f"**{ROLES[k][1]}** ({'já tinha' if give else 'não tinha'})" for k in same))
    if racas and changed:
        lines.append("ℹ️ A pessoa precisa usar `!rs` para aplicar os bônus da raça.")
    await _say(message, _clip(lines))


# ---------------- níveis / XP (ver ccpy/levels.py) ----------------
LEVEL_CMDS = {"!level", "!nivel", "!nível", "!rank", "!top", "!leaderboard", "!setlevel", "!addlevel", "!sublevel",
              "!setxp", "!addxp", "!subxp", "!resetxp", "!xpboost"}
_STAFF_ONLY = LEVEL_CMDS - {"!level", "!nivel", "!nível", "!rank", "!top", "!leaderboard"}


def _num_arg(tokens):
    for t in tokens:
        if re.fullmatch(r"\d[\d.,]*", t):
            return int(re.sub(r"[.,]", "", t)), [x for x in tokens if x is not t]
    return None, tokens


def _resumo(res):
    txt = f"**nível {res['level']}** · {levels.n(res['xp'])} XP"
    if res["old_level"] != res["level"]:
        txt += f" (antes: nível {res['old_level']})"
    if res["tier"][1:] != res["old_tier"][1:]:
        txt += f"\n⚔️ Nova faixa: **{levels.n(res['tier'][1])} HP / {levels.n(res['tier'][2])} Chakra** base"
        if res["applied"]:
            txt += " — HP/Chakra atuais ajustados pela diferença."
        else:
            txt += " — use `!rs` para aplicar." if not levels.APLICAR_HP_AO_MUDAR_DE_FAIXA else " — (nenhuma variável de HP/Chakra existente para ajustar; use `!rs`)."
    return txt


async def levelup_message(message, res):
    """Aviso de nível no canal (só quando subiu de nível)."""
    if not (levels.ANUNCIAR_LEVELUP and res and res["level"] > res["old_level"]):
        return
    txt = f"🎉 {message.author.mention} subiu para o **nível {res['level']}**!"
    if res["tier"][1:] != res["old_tier"][1:]:
        txt += f"\n⚔️ Nova faixa: **{levels.n(res['tier'][1])} HP / {levels.n(res['tier'][2])} Chakra**" + (
            " (HP/Chakra atuais ajustados)" if res["applied"] else " — use `!rs` para aplicar")
    await message.channel.send(txt)


async def award_xp(bot, message):
    """Chamado pelo bot em toda mensagem comum (sem '!'): dá XP e avisa se subiu de nível."""
    res = await levels.award_message_xp(bot.base, message.author.id, message.guild.id)
    await levelup_message(message, res)


async def _level_card(bot, message, uid):
    u = await levels.get_user(bot.base, uid)
    sb = await levels.get_server_boost(bot.base, message.guild.id)
    lvl, cur, need = levels.progress(u["xp"])
    _, hp, ch = levels.tier_for(lvl)
    nxt = levels.next_tier(lvl)
    desc = (f"**Nível {lvl}** / {levels.LEVEL_MAX}\n"
            + (f"`{levels.bar(u['xp'])}`  {levels.n(cur)} / {levels.n(need)} XP\n" if need else "`" + levels.bar(u["xp"]) + "`  **NÍVEL MÁXIMO**\n")
            + f"XP total: `{levels.n(u['xp'])}`\n\n"
            f"❤️ HP base: `{levels.n(hp)}` · 🌀 Chakra base: `{levels.n(ch)}`\n"
            + (f"⬆️ Próxima faixa: nível **{nxt[0]}** → `{levels.n(nxt[1])}` HP / `{levels.n(nxt[2])}` Chakra\n" if nxt else "")
            + (f"🚀 Boost de XP: **+{u['boost'] + sb}%**" if u["boost"] + sb else ""))
    emb = discord.Embed(title="📊 Nível", description=desc, colour=discord.Colour(0x9B59B6))
    member = message.guild.get_member(uid)
    if member is not None:
        emb.set_author(name=member.display_name, icon_url=member.display_avatar.url)
    await message.reply(embed=emb, mention_author=False)


async def _top(bot, message):
    rows = await bot.base.list_values("user", "xp")
    rank = sorted(((int(float(v)), sid) for sid, v in rows if levels.is_number(str(v)) and float(v) > 0), reverse=True)[:10]
    if not rank:
        return await _say(message, "Ninguém tem XP ainda.")
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"{medals[i] if i < 3 else f'`{i + 1}.`'} <@{sid}> — nível **{levels.level_from_xp(xp)}** · {levels.n(xp)} XP"
             for i, (xp, sid) in enumerate(rank)]
    await message.reply(embed=discord.Embed(title="🏆 Ranking de XP", description="\n".join(lines),
                                            colour=discord.Colour(0xF1C40F)), mention_author=False)


async def _levelcmd(bot, message, cmd, args, level_of):
    if cmd in ("!level", "!nivel", "!nível", "!rank"):
        uid, _ = _cargo_target(args)
        return await _level_card(bot, message, uid or message.author.id)
    if cmd in ("!top", "!leaderboard"):
        return await _top(bot, message)
    if not _staff(message, level_of):
        return await _say(message, "Você não tem permissão para isso. Só Command Makers, Testers e Donos podem alterar XP/nível.")
    if cmd == "!xpboost":
        return await _xpboost(bot, message, args)
    uid, rest = _cargo_target(args)
    if uid is None:
        return await _say(message, f"Marque o usuário (ou use o ID). Ex.: `{cmd} @usuario 100`" if cmd != "!resetxp" else "Uso: `!resetxp @usuario`")
    if cmd == "!resetxp":
        res = await levels.set_xp(bot.base, uid, 0)
        return await _say(message, f"♻️ XP de <@{uid}> zerado → {_resumo(res)}")
    value, _ = _num_arg(rest)
    if value is None:
        return await _say(message, f"Informe um número. Ex.: `{cmd} @usuario 100`")
    if cmd == "!setlevel":
        if not 0 <= value <= levels.LEVEL_MAX:
            return await _say(message, f"O nível vai de 0 a {levels.LEVEL_MAX}.")
        res = await levels.set_level(bot.base, uid, value)
    elif cmd == "!addlevel":
        res = await levels.add_level(bot.base, uid, value)
    elif cmd == "!sublevel":
        res = await levels.add_level(bot.base, uid, -value)
    elif cmd == "!setxp":
        res = await levels.set_xp(bot.base, uid, value)
    elif cmd == "!addxp":
        res = await levels.add_xp(bot.base, uid, value)
    else:  # !subxp
        res = await levels.add_xp(bot.base, uid, -value)
    await _say(message, f"✅ <@{uid}> agora está no {_resumo(res)}")


async def _xpboost(bot, message, args):
    """!xpboost @usuario 1-100 · !xpboost @everyone 1-100 · !xpboost @usuario 0 (remove) · !xpboost ver [@usuario]"""
    uso = ("Uso: `!xpboost @usuario 50` (1 a 100%) · `!xpboost @everyone 25` (todos) · `!xpboost @usuario 0` remove · "
           "`!xpboost ver [@usuario]`")
    if args and args[0].lower() in ("ver", "mostrar"):
        uid, _ = _cargo_target(args[1:])
        sb = await levels.get_server_boost(bot.base, message.guild.id)
        if uid is None:
            return await _say(message, f"🚀 Boost para todos: **+{sb}%**")
        u = await levels.get_user(bot.base, uid)
        return await _say(message, f"🚀 <@{uid}>: boost próprio **+{u['boost']}%** · para todos **+{sb}%** · total **+{u['boost'] + sb}%**")
    everyone = any(t.lower() in ("@everyone", "everyone", "@here", "todos", "all") for t in args)
    uid, rest = _cargo_target(args)
    pct, _ = _num_arg(rest)
    if pct is None and any(t.lower() in ("remover", "tirar", "off") for t in rest):
        pct = 0
    if pct is None or not 0 <= pct <= 100 or (uid is None and not everyone):
        return await _say(message, uso)
    if everyone and uid is None:
        await levels.set_server_boost(bot.base, message.guild.id, pct)
        return await _say(message, f"🚀 Boost de XP para **todos**: **+{pct}%**" if pct else "🚀 Boost de XP para todos **removido**.")
    await levels.set_user_boost(bot.base, uid, pct)
    await _say(message, f"🚀 Boost de XP de <@{uid}>: **+{pct}%**" if pct else f"🚀 Boost de XP de <@{uid}> **removido**.")


_LETH_SHOP_CMDS = {"!shop", "!daritem", "!esgotados", "!setestoque", "!addestoque", "!inventario", "!inventário",
                    "!setcomprovante", "!criarcanal",
                    "!removeritem", "!historico", "!histórico", "!ajudaloja", "!lojaajuda"}


async def handle(bot, message, level_of):
    """Roda um comando nativo se a mensagem for um. Devolve True se tratou."""
    parts = message.content.split()
    if not parts:
        return False
    cmd = parts[0].lower()
    if cmd == "!importar":
        await _importar(bot, message, parts[1:], level_of)
        return True
    if cmd == "!cargo":
        await _cargo(bot, message, parts[1:], level_of)
        return True
    if cmd in LEVEL_CMDS:
        await _levelcmd(bot, message, cmd, parts[1:], level_of)
        return True
    if cmd in _LETH_SHOP_CMDS:       # loja (leth_shop.py): !shop, !daritem, !esgotados, !setestoque, !addestoque, !inventario
        import leth_shop
        await leth_shop.handle(bot, message, cmd, parts[1:], level_of, _staff)
        return True
    return False