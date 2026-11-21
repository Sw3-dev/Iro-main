"""Embed automático de level-up: canal, personalização completa, slots (salvar/trocar). Só staff configura.
Guardado em cc_vars (scope 'server'): lvlup_canal, lvlup_cfg, lvlup_slots, lvlup_slot_ativo (JSON em texto)."""
import contextvars
import json
import logging
import re

import discord

log = logging.getLogger("ccpy.levelup")

# Erros do Supabase ocorridos durante UM comando (cada comando roda na sua própria tarefa, então não se misturam).
_erros = contextvars.ContextVar("levelup_erros", default=None)


def _falhou(onde, ex):
    log.warning("embed de level-up: %s falhou no Supabase (%s: %s)", onde, type(ex).__name__, ex)
    lista = _erros.get()
    if lista is not None:
        lista.append(f"{onde}: {type(ex).__name__}: {str(ex)[:240]}")

PADRAO = dict(
    titulo="🎉 Level Up!", descricao="{user} subiu para o **nível {nivel}**!", cor=0xF1C40F,
    imagem="", thumb="avatar", rodape="", autor="", mencao=True, faixa=True,
)
CAMPOS_TXT = {"titulo": 256, "descricao": 4000, "rodape": 2048, "autor": 256}
VARIAVEIS = {"{user}": "menção do jogador", "{nome}": "nome", "{nivel}": "nível novo", "{nivel_antigo}": "nível anterior",
             "{xp}": "XP total", "{faixa}": "faixa nova (HP/Chakra)", "{servidor}": "nome do servidor"}
CORES = {"vermelho": 0xE74C3C, "azul": 0x3498DB, "verde": 0x2ECC71, "amarelo": 0xF1C40F, "laranja": 0xE67E22,
         "roxo": 0x9B59B6, "rosa": 0xFF69B4, "preto": 0x23272A, "branco": 0xFFFFFF, "dourado": 0xF1C40F, "ciano": 0x1ABC9C}
MAX_SLOTS = 25
ALIAS = {"!lvlcanal": "canal", "!lvltitulo": "titulo", "!lvldesc": "descricao", "!lvlcor": "cor", "!lvlimagem": "imagem",
         "!lvlthumb": "thumb", "!lvlrodape": "rodape", "!lvlautor": "autor", "!lvlmencao": "mencao", "!lvlfaixa": "faixa",
         "!lvlver": "ver", "!lvltestar": "testar", "!lvlreset": "reset", "!salvar": "salvar", "!trocar": "trocar",
         "!slots": "slots", "!apagarslot": "apagar", "!lvlajuda": "ajuda"}
COMANDOS = set(ALIAS)
_URL = re.compile(r"https?://\S{4,1900}$")
_OFF = {"off", "nenhum", "nenhuma", "remover", "limpar", "-", "0", "não", "nao"}
_ON = {"on", "sim", "ligar", "1", "s"}


def _j(v, padrao):
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v) if v else padrao
    except (TypeError, ValueError):
        return padrao


CAMPOS_CFG = ("titulo", "descricao", "cor", "imagem", "thumb", "rodape", "autor", "mencao", "faixa")


def _row_cfg(row):
    return dict(PADRAO, **{k: row[k] for k in CAMPOS_CFG if row.get(k) is not None})


async def _ler(base, gid):
    """Lê do Supabase (tabelas levelup_config / levelup_slots). Se as tabelas não existem, usa o cc_vars (modo antigo).
    Se as tabelas existem mas estão vazias e há dados antigos no cc_vars, copia tudo para as tabelas (uma vez)."""
    try:
        row = await base.levelup_get(gid)
        slots = await base.levelup_slots(gid)
    except Exception as ex:
        _falhou("leitura das tabelas levelup_config/levelup_slots", ex)
        return await _ler_legado(base, gid)
    if row is None or not slots:
        antigo = await _ler_legado(base, gid)
        try:
            if row is None and (antigo["canal"] or antigo["ativo"] or antigo["cfg"] != PADRAO):
                novo = {k: antigo["cfg"][k] for k in CAMPOS_CFG}
                novo.update(canal_id=antigo["canal"] or None, slot_ativo=antigo["ativo"] or None, atualizado_por="migracao")
                await base.levelup_save(gid, novo)
                row = novo
            if not slots and antigo["slots"]:
                for nome, c in antigo["slots"].items():
                    await base.levelup_slot_save(gid, nome, dict({k: _row_cfg(c)[k] for k in CAMPOS_CFG}, atualizado_por="migracao"))
                slots = antigo["slots"]
        except Exception as ex:
            _falhou("migração do cc_vars para as tabelas", ex)
            return antigo
    row = row or {}
    return dict(canal=str(row.get("canal_id") or ""), cfg=_row_cfg(row), ativo=str(row.get("slot_ativo") or ""),
                slots={k: _row_cfg(v) for k, v in slots.items()})


async def _ler_legado(base, gid):
    d = await base.load_scope("server", str(gid))
    return dict(canal=str(d.get("lvlup_canal") or ""), cfg=dict(PADRAO, **_j(d.get("lvlup_cfg"), {})),
                slots=_j(d.get("lvlup_slots"), {}), ativo=str(d.get("lvlup_slot_ativo") or ""))


async def _gravar(base, gid, por=None, canal=None, cfg=None, slot_ativo=None):
    """Grava canal / configuração ativa / slot ativo (só o que for passado)."""
    row = {}
    if canal is not None:
        row["canal_id"] = canal or None
    if cfg is not None:
        row.update({k: v for k, v in dict(PADRAO, **cfg).items() if k in CAMPOS_CFG})
    if slot_ativo is not None:
        row["slot_ativo"] = slot_ativo or None
    row["atualizado_por"] = str(por) if por else None
    try:
        await base.levelup_save(gid, row)
    except Exception as ex:
        _falhou("gravação em levelup_config", ex)
        kv = {}
        if canal is not None: kv["canal"] = canal
        if cfg is not None: kv["cfg"] = dict(cfg)
        if slot_ativo is not None: kv["slot_ativo"] = slot_ativo
        await base.upsert_many([("server", str(gid), f"lvlup_{k}", v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in kv.items()])


async def _gravar_slots(base, gid, slots, por=None):
    try:
        for nome, cfg in slots.items():
            await base.levelup_slot_save(gid, nome, dict({k: v for k, v in dict(PADRAO, **cfg).items() if k in CAMPOS_CFG}, atualizado_por=str(por) if por else None))
    except Exception as ex:
        _falhou("gravação em levelup_slots", ex)
        atual = (await _ler_legado(base, gid))["slots"]
        atual.update(slots)
        await base.upsert_many([("server", str(gid), "lvlup_slots", json.dumps(atual, ensure_ascii=False))])


async def _apagar_slot(base, gid, nome):
    try:
        await base.levelup_slot_del(gid, nome)
    except Exception as ex:
        _falhou("remoção em levelup_slots", ex)
        atual = (await _ler_legado(base, gid))["slots"]
        atual.pop(nome, None)
        await base.upsert_many([("server", str(gid), "lvlup_slots", json.dumps(atual, ensure_ascii=False))])


def parse_cor(t):
    t = t.strip().lower().lstrip("#")
    if t in CORES:
        return CORES[t]
    if re.fullmatch(r"[0-9a-f]{6}", t):
        return int(t, 16)
    return None


def _sub(txt, ctx):
    for k, v in ctx.items():
        txt = txt.replace(k, str(v))
    return txt


def montar(cfg, member, level, old_level=0, xp=0, tier=None, old_tier=None, guild=None, n=str):
    """Monta o embed a partir da configuração. `tier` = (idx, hp, chakra)."""
    ctx = {"{user}": member.mention, "{nome}": getattr(member, "display_name", None) or getattr(member, "name", "?"),
           "{nivel}": level, "{nivel_antigo}": old_level, "{xp}": n(xp),
           "{faixa}": f"{n(tier[1])} HP / {n(tier[2])} Chakra" if tier else "—",
           "{servidor}": getattr(guild, "name", "")}
    e = discord.Embed(title=_sub(cfg["titulo"], ctx)[:256] or None, description=_sub(cfg["descricao"], ctx)[:4096] or None,
                      colour=discord.Colour(int(cfg["cor"])))
    if cfg["thumb"] == "avatar":
        av = getattr(member, "display_avatar", None)
        if av is not None:
            e.set_thumbnail(url=str(av.url))
    elif cfg["thumb"]:
        e.set_thumbnail(url=cfg["thumb"])
    if cfg["imagem"]:
        e.set_image(url=cfg["imagem"])
    if cfg["rodape"]:
        e.set_footer(text=_sub(cfg["rodape"], ctx)[:2048])
    if cfg["autor"]:
        e.set_author(name=_sub(cfg["autor"], ctx)[:256])
    if cfg["faixa"] and tier and old_tier and tier[1:] != old_tier[1:]:
        e.add_field(name="⚔️ Nova faixa", value=f"**{n(tier[1])} HP / {n(tier[2])} Chakra**", inline=False)
    return e


async def anunciar(bot, message, res, n=str):
    """Chamado ao subir de nível. Devolve True se o embed foi enviado (senão o bot usa o aviso de texto antigo)."""
    if not message.guild:
        return False
    s = await _ler(bot.base, message.guild.id)
    if not s["canal"]:
        return False
    canal = message.guild.get_channel(int(s["canal"])) if s["canal"].isdigit() else None
    if canal is None:
        return False
    e = montar(s["cfg"], message.author, res["level"], res["old_level"], res["xp"], res["tier"], res["old_tier"], message.guild, n)
    try:
        await canal.send(message.author.mention if s["cfg"]["mencao"] else None, embed=e)
    except Exception:       # sem permissão / canal apagado: cai no aviso de texto
        return False
    return True


def _emb(titulo, desc="", cor=0x5865F2):
    return discord.Embed(title=titulo, description=desc, colour=discord.Colour(cor))


def _slot_nome(t):
    return re.sub(r"\s+", " ", t.strip().strip('"“”\'')).lower()


def _nomes(texto):
    """`"mensagem de level,natal"` → ['mensagem de level', 'natal'] (vírgula separa vários slots)."""
    out = []
    for p in texto.split(","):
        p = _slot_nome(p)
        if p and p not in out:
            out.append(p)
    return out


AJUDA = [
    ("Canal", [("!lvlcanal #canal", "Define onde o aviso é enviado. `!lvlcanal` mostra o atual · `!lvlcanal off` desliga (volta ao aviso de texto simples)."),
               ]),
    ("Personalizar", [("!lvltitulo <texto>", "Título do embed."), ("!lvldesc <texto>", "Descrição (aceita variáveis e quebra de linha com `\\n`)."),
                      ("!lvlcor <#hex | nome>", "Cor da barrinha lateral. Ex.: `#ff8800`, `roxo`."),
                      ("!lvlimagem <url | off>", "Imagem ou GIF grande."), ("!lvlthumb <url | avatar | off>", "Miniatura: link, o avatar do jogador ou nada."),
                      ("!lvlrodape <texto | off>", "Rodapé."), ("!lvlautor <texto | off>", "Linha de autor acima do título."),
                      ("!lvlmencao <on|off>", "Marca o jogador fora do embed (notificação)."), ("!lvlfaixa <on|off>", "Mostra o campo “Nova faixa” de HP/Chakra."),
                      ("!lvlver · !lvltestar [@jogador] [nível]", "Pré-visualiza aqui (`!lvltestar` envia ao canal configurado)."), ("!lvlreset", "Volta ao padrão.")]),
    ("Slots (trocar rápido)", [('!salvar "nome1,nome2"', "Guarda o embed atual em um ou vários slots."), ('!trocar "nome"', "Ativa o embed salvo naquele slot."),
                               ("!slots", "Lista os slots (o ativo vem marcado)."), ('!apagarslot "nome"', "Apaga um slot.")]),
]


def embed_ajuda():
    e = _emb("🎉 Embed de level-up — comandos", "Tudo **só para a staff**. O embed é enviado no canal definido em `!lvlcanal` sempre que alguém sobe de nível por mensagem.", 0xF1C40F)
    for nome, itens in AJUDA:
        e.add_field(name=nome, value="\n".join(f"`{c}` — {d}" for c, d in itens)[:1024], inline=False)
    e.add_field(name="Variáveis", value=" · ".join(f"`{k}` {v}" for k, v in VARIAVEIS.items())[:1024], inline=False)
    return e


async def handle(bot, message, cmd, rest, level_of, staff, say):
    """rest = texto depois do comando (sem tokenizar). say(message, text=None, embed=None)."""
    _erros.set([])
    _say = say

    async def say(msg, text=None, embed=None):
        falhas = _erros.get()
        if falhas:
            aviso = ("\n⚠️ **Não consegui gravar no Supabase** — salvei só no modo provisório (cc_vars). "
                     "Rode o `schema_levelup.sql` no SQL Editor. Erro: `" + falhas[0][:300] + "`")
            text = ((text or "") + aviso)[:1900]
        return await _say(msg, text, embed=embed)

    if not staff(message, level_of):
        return await say(message, "Você não tem permissão para isso. Só a staff configura o embed de level.")
    if not message.guild:
        return await say(message, "Use dentro de um servidor.")
    gid, base, acao, rest = message.guild.id, bot.base, ALIAS[cmd], rest.strip()
    s = await _ler(base, gid)
    cfg = s["cfg"]
    if acao == "ajuda":
        return await say(message, embed=embed_ajuda())
    if acao == "canal":
        if not rest:
            c = f"<#{s['canal']}>" if s["canal"] else "nenhum (usa o aviso de texto simples)"
            return await say(message, f"Canal de level-up: {c}")
        if rest.lower() in _OFF:
            await _gravar(base, gid, por=message.author.id, canal="")
            return await say(message, "✅ Embed desligado — voltou o aviso de texto simples.")
        m = re.search(r"<#(\d+)>|(\d{15,})", rest)
        cid = (m.group(1) or m.group(2)) if m else None
        if not cid or message.guild.get_channel(int(cid)) is None:
            return await say(message, "Não achei esse canal. Use `!lvlcanal #canal`.")
        await _gravar(base, gid, por=message.author.id, canal=cid)
        return await say(message, f"✅ Level-ups serão anunciados em <#{cid}>.")
    if acao in ("ver", "testar"):
        alvo, nivel = message.author, 10
        if acao == "testar":
            ids = re.findall(r"<@!?(\d+)>", rest)
            if ids and message.guild.get_member(int(ids[0])):
                alvo = message.guild.get_member(int(ids[0]))
            nums = [int(t) for t in re.sub(r"<@!?\d+>", "", rest).split() if t.isdigit()]
            nivel = max(1, min(100, nums[0])) if nums else 10
        from ccpy import levels
        e = montar(cfg, alvo, nivel, nivel - 1, levels.total_xp(nivel), levels.tier_for(nivel), levels.tier_for(nivel - 1), message.guild, levels.n)
        if acao == "testar" and s["canal"] and message.guild.get_channel(int(s["canal"])):
            await message.guild.get_channel(int(s["canal"])).send(alvo.mention if cfg["mencao"] else None, embed=e)
            return await say(message, f"✅ Teste enviado em <#{s['canal']}>.")
        return await say(message, "👀 Pré-visualização" + ("" if s["canal"] else " (defina o canal com `!lvlcanal`)") + ":", embed=e)
    if acao == "reset":
        await _gravar(base, gid, por=message.author.id, cfg=dict(PADRAO), slot_ativo="")
        return await say(message, "✅ Embed voltou ao padrão (slots salvos continuam intactos).")
    if acao == "salvar":
        nomes = _nomes(rest)
        if not nomes:
            return await say(message, '❌ Dê um nome: `!salvar "mensagem de level"` (use vírgula para vários slots).')
        novos = [x for x in nomes if x not in s["slots"]]
        if len(s["slots"]) + len(novos) > MAX_SLOTS:
            return await say(message, f"❌ Limite de {MAX_SLOTS} slots. Apague algum com `!apagarslot`.")
        await _gravar_slots(base, gid, {x: dict(cfg) for x in nomes}, message.author.id)
        await _gravar(base, gid, por=message.author.id, slot_ativo=nomes[-1])
        return await say(message, "💾 Embed salvo em: " + ", ".join(f"**{x}**" for x in nomes) + ".")
    if acao == "trocar":
        nome = _slot_nome(rest)
        if nome not in s["slots"]:
            lista = ", ".join(f"`{x}`" for x in s["slots"]) or "nenhum salvo"
            return await say(message, f"❌ Slot não encontrado. Disponíveis: {lista}")
        await _gravar(base, gid, por=message.author.id, cfg=dict(PADRAO, **s["slots"][nome]), slot_ativo=nome)
        return await say(message, f"🔁 Embed trocado para **{nome}**. Veja com `!lvlver`.")
    if acao == "slots":
        if not s["slots"]:
            return await say(message, 'Nenhum slot ainda. Salve o embed atual com `!salvar "nome"`.')
        linhas = [f"{'▶️' if k == s['ativo'] else '▫️'} **{k}** — {_t(v['titulo'])}" for k, v in sorted(s["slots"].items())]
        return await say(message, embed=_emb("🗂️ Slots de embed de level-up", "\n".join(linhas)[:4000], 0xF1C40F))
    if acao == "apagar":
        nome = _slot_nome(rest)
        if nome not in s["slots"]:
            return await say(message, "❌ Slot não encontrado (veja `!slots`).")
        await _apagar_slot(base, gid, nome)
        if s["ativo"] == nome:
            await _gravar(base, gid, por=message.author.id, slot_ativo="")
        return await say(message, f"🗑️ Slot **{nome}** apagado.")
    # ---- personalização ----
    if not rest:
        return await say(message, f"Uso: veja `!lvlajuda`. Valor atual: `{cfg.get(acao) if cfg.get(acao) != '' else '(vazio)'}`")
    if acao in ("mencao", "faixa"):
        v = rest.lower()
        if v not in _ON and v not in _OFF:
            return await say(message, "Use `on` ou `off`.")
        cfg[acao] = v in _ON
    elif acao == "cor":
        c = parse_cor(rest)
        if c is None:
            return await say(message, "❌ Cor inválida. Use hex (`#ff8800`) ou um nome: " + ", ".join(CORES) + ".")
        cfg["cor"] = c
    elif acao in ("imagem", "thumb"):
        if rest.lower() in _OFF:
            cfg[acao] = ""
        elif acao == "thumb" and rest.lower() == "avatar":
            cfg[acao] = "avatar"
        elif _URL.match(rest):
            cfg[acao] = rest
        else:
            return await say(message, "❌ Mande um link `http(s)://…` (png/jpg/gif)" + (", `avatar`" if acao == "thumb" else "") + " ou `off`.")
    else:       # titulo, descricao, rodape, autor
        cfg[acao] = "" if (rest.lower() in _OFF and acao in ("rodape", "autor")) else rest.replace("\\n", "\n")[:CAMPOS_TXT[acao]]
    await _gravar(base, gid, por=message.author.id, cfg=cfg, slot_ativo="")      # editou → deixou de ser exatamente um slot
    await say(message, f"✅ **{acao}** atualizado. Veja com `!lvlver`, guarde com `!salvar \"nome\"`.")


def _t(s):
    return (s or "(sem título)")[:60]