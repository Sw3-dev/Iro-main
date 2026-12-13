"""Raids: painel de boss com botões e formulários (substitui !raidstart, !raiddmg, !raidheal, !raidrename, !raidset e os clones "2").

Fluxo
    !raid (administrador)  ->  botão "Iniciar raid"  ->  formulário (nome, HP, escudos, imagem)
    cria o boss na tabela raid_bosses, publica o PAINEL em RAID_PANEL_CHANNEL_ID, anuncia "RAID START!" no canal da raid
    e liga a variável de canal `raidacontecendo` (o storm bar continua lendo ela).
Painel (um por boss, vários por canal):  Dano · Cura · Editar · Quebrar escudo · +Escudo · Encerrar raid
    Dano e Cura abrem um formulário de 1 campo. "Editar" abre UM formulário com as características (nome, HP, HP máximo,
    escudos, imagem) já preenchidas com os valores atuais; campos que você não mexe não mudam.
Regras: com escudo, o golpe NÃO causa dano (gasta 1 escudo e o valor é ignorado) · HP e escudos nunca ficam negativos ·
    cura não passa do HP máximo · HP definido acima do máximo sobe o máximo · encerrar pede confirmação.
Todo ajuste feito no painel gera uma mensagem de log no canal da raid. Só administrador (member_level >= 4) configura:
a permissão é conferida no clique e no envio do formulário. `!raidstatus` é liberado para todos.

Os botões são roteados pelo bot.py (on_interaction) pelo custom_id `raid:<acao>:<boss_id>`, então continuam funcionando depois
de reiniciar o bot. Dados: tabela raid_bosses (schema_raids.sql); no modo arquivo, vars.json.raids.json.
"""
import asyncio
import logging
import os
import re

import discord

import custom_embed
from ccpy import levels
from ccpy.config import resolve_raid_panel

log = logging.getLogger("ccpy.raids")

PREFIXO = "raid:"
COMANDOS = {"!raid", "!raidstatus"}
ANTIGOS = {"!raidstart", "!raidstart2", "!raiddmg", "!raiddmg2", "!raidheal", "!raidheal2", "!raidrename", "!raidrename2",
           "!raidset", "!raidset2", "!raidstatus2"}
MSG_ANTIGO = "Esse comando foi substituído pelo painel de raid. Use `!raid`."
NIVEL_ADMIN = 4                      # member_level: 4 = Administrador do Discord, 5 = Command Creator
IMAGEM_PADRAO = "https://placehold.co/800x300/1f1f2e/ffffff/png?text=RAID"      # usada quando o boss não tem imagem ("" desliga)
VAR_CANAL = "raidacontecendo"        # variável de CANAL lida pelos comandos de storm bar
LIM_NOME, LIM_ESCUDOS, LIM_HP = 60, 999, 10 ** 12
BARRA = 20
_SEM = object()                       # "campo não informado" (diferente de None = limpar)


_ID_USER = re.compile(r"<@!?(\d{15,22})>|(\d{15,22})")
_ID_CANAL = re.compile(r"<#(\d{15,22})>|(\d{15,22})")


def _achar_id(rx, txt):
    m = rx.fullmatch((txt or "").strip())
    return (m.group(1) or m.group(2)) if m else None


class RaidErro(Exception):
    """Erro de regra/entrada: a mensagem é mostrada ao usuário (ephemeral)."""


def fmt(v):
    return levels.n(v)


def parse_autor(txt):
    """Campo 'Autor do dano': vazio -> None; @menção ou ID numérico -> id (str); outra coisa -> RaidErro."""
    if not (txt or "").strip():
        return None
    uid = _achar_id(_ID_USER, txt)
    if uid is None:
        raise RaidErro("**Autor** inválido: marque o jogador (`@jogador`) ou informe o ID numérico dele.")
    return uid


def parse_canal(txt):
    """'#canal' (<#id>) ou ID numérico -> id (str); vazio -> None; outra coisa -> RaidErro."""
    if not (txt or "").strip():
        return None
    cid = _achar_id(_ID_CANAL, txt)
    if cid is None:
        raise RaidErro("Canal inválido: use `!raid #canal` ou `!raid <id do canal>`.")
    return cid


# ------------------------------------------------------------------ valores
def parse_num(txt, minimo=0, maximo=LIM_HP):
    """'8000' / '8.000' / '8k' -> int. Vazio, inválido, relativo (+/-) ou fora de [minimo, maximo] -> None."""
    p = custom_embed.parse_valor(txt or "")
    if p is None:
        return None
    relativo, v = p
    if relativo or v < minimo or v > maximo:
        return None
    return v


def url_ok(txt):
    return bool(custom_embed._URL.match(txt.strip()))


def canal_painel(env=None):
    return resolve_raid_panel(os.environ if env is None else env)


# ------------------------------------------------------------------ regras de negócio (puras: recebem o boss e devolvem (campos, texto))
def regra_dano(b, valor, quem, autor_id=None):
    """`quem` = quem clicou; `autor_id` = jogador a quem o dano é creditado no ranking (None = não registra)."""
    nome = b["nome"]
    ator = f"<@{autor_id}>" if autor_id else quem
    por = f" (lançado por {quem})" if autor_id and ator != quem else ""
    if b["escudos"] > 0:        # com escudo o golpe não causa dano: gasta 1 escudo e ignora o valor (não conta no ranking)
        novo = b["escudos"] - 1
        return {"escudos": novo}, (f"🛡️ O escudo de **{nome}** absorveu o golpe de {ator}{por} (o dano de {fmt(valor)} foi ignorado): "
                                   f"escudos {b['escudos']} → {novo}")
    if b["hp"] <= 0:
        raise RaidErro(f"**{nome}** já está derrotado.")
    novo = max(0, b["hp"] - valor)
    real = b["hp"] - novo
    campos = {"hp": novo}
    if autor_id:
        dano = dict(b.get("dano") or {})
        dano[str(autor_id)] = int(dano.get(str(autor_id), 0)) + real
        campos["dano"] = dano
    txt = f"🗡️ {ator}{por} causou {fmt(real)} de dano em **{nome}**: HP {fmt(b['hp'])} → {fmt(novo)}"
    if novo == 0:
        txt += f"\n☠️ **{nome}** foi derrotado!"
    return campos, txt


def regra_cura(b, valor, quem):
    novo = min(b["hp_max"], b["hp"] + valor)
    if novo == b["hp"]:
        raise RaidErro(f"**{b['nome']}** já está com o HP máximo ({fmt(b['hp_max'])}).")
    return {"hp": novo}, f"💚 {quem} curou {fmt(novo - b['hp'])} de **{b['nome']}**: HP {fmt(b['hp'])} → {fmt(novo)}"


def regra_quebrar_escudo(b, quem):
    if b["escudos"] <= 0:
        raise RaidErro(f"**{b['nome']}** não tem escudos.")
    novo = b["escudos"] - 1
    return {"escudos": novo}, f"💥 {quem} quebrou um escudo de **{b['nome']}**: escudos {b['escudos']} → {novo}"


def regra_add_escudo(b, quem):
    novo = b["escudos"] + 1
    if novo > LIM_ESCUDOS:
        raise RaidErro(f"O limite é {LIM_ESCUDOS} escudos.")
    return ({"escudos": novo, "escudos_max": max(b["escudos_max"], novo)},
            f"🛡️ {quem} adicionou um escudo a **{b['nome']}**: escudos {b['escudos']} → {novo}")


def regra_editar(b, quem, nome=_SEM, hp=_SEM, hp_max=_SEM, escudos=_SEM, imagem=_SEM):
    """Formulário "Editar": só muda o que veio diferente do valor atual. `imagem=None` volta para a imagem padrão."""
    campos, linhas = {}, []
    if nome is not _SEM and nome and nome != b["nome"]:
        campos["nome"] = nome
        linhas.append(f"✏️ **Nome:** {b['nome']} → {nome}")
    hp_mudou = hp is not _SEM and hp != b["hp"]
    max_mudou = hp_max is not _SEM and hp_max != b["hp_max"]
    novo_hp = hp if hp_mudou else b["hp"]
    novo_max = hp_max if max_mudou else b["hp_max"]
    if novo_hp > novo_max:
        if max_mudou and not hp_mudou:     # baixou só o máximo: o HP acompanha
            novo_hp = novo_max
        else:                              # HP acima do máximo sobe o máximo
            novo_max = novo_hp
    if novo_hp != b["hp"]:
        campos["hp"] = novo_hp
        linhas.append(f"❤️ **HP:** {fmt(b['hp'])} → {fmt(novo_hp)}")
    if novo_max != b["hp_max"]:
        campos["hp_max"] = novo_max
        linhas.append(f"❤️‍🔥 **HP máximo:** {fmt(b['hp_max'])} → {fmt(novo_max)}")
    if escudos is not _SEM and escudos != b["escudos"]:
        campos["escudos"] = escudos
        campos["escudos_max"] = max(b["escudos_max"], escudos)
        linhas.append(f"🛡️ **Escudos:** {b['escudos']} → {escudos}")
    if imagem is not _SEM and (imagem or None) != (b.get("imagem") or None):
        campos["imagem"] = imagem or None
        linhas.append("🖼️ **Imagem:** trocada" if imagem else "🖼️ **Imagem:** removida (volta para a padrão)")
    if not campos:
        raise RaidErro("Nada mudou: os valores do formulário são iguais aos atuais.")
    return campos, f"🛠️ {quem} editou **{b['nome']}**:\n" + "\n".join(linhas)


def interpretar_formulario(b, nome, hp, hp_max, escudos, imagem):
    """Converte os textos do formulário "Editar" em valores. Campo vazio = não mexe (exceto imagem: vazio = imagem padrão).
    Devolve kwargs para regra_editar; levanta RaidErro com a mensagem de erro do campo."""
    kw = {}
    nome = (nome or "").strip()
    if nome:
        if len(nome) > LIM_NOME:
            raise RaidErro(f"O nome pode ter até {LIM_NOME} caracteres.")
        kw["nome"] = nome
    for chave, txt, rotulo, minimo, maximo in (("hp", hp, "HP", 0, LIM_HP), ("hp_max", hp_max, "HP máximo", 1, LIM_HP),
                                                 ("escudos", escudos, "Escudos", 0, LIM_ESCUDOS)):
        if (txt or "").strip():
            v = parse_num(txt, minimo, maximo)
            if v is None:
                raise RaidErro(f"**{rotulo}** inválido: use um número de {fmt(minimo)} a {fmt(maximo)} (ex.: `8000`, `8.000` ou `8k`).")
            kw[chave] = v
    imagem = (imagem or "").strip()
    if imagem and not url_ok(imagem):
        raise RaidErro("A **imagem** precisa ser um link `https://...`.")
    kw["imagem"] = imagem or None
    return kw


# ------------------------------------------------------------------ visual
def barra_hp(hp, hp_max):
    if hp_max <= 0:
        return "░" * BARRA, 0
    pct = max(0.0, min(1.0, hp / hp_max))
    cheios = round(pct * BARRA)
    if hp > 0 and cheios == 0:
        cheios = 1
    return "█" * cheios + "░" * (BARRA - cheios), int(pct * 100)


def ranking(b, n=5):
    """Linhas do leaderboard de dano (maior primeiro). Vazio se ninguém causou dano."""
    d = {k: int(v) for k, v in (b.get("dano") or {}).items() if int(v) > 0}
    total = sum(d.values())
    medalhas = ("🥇", "🥈", "🥉")
    return [f"> [{medalhas[i] if i < 3 else f'{i + 1}º'}] <@{k}> — **{fmt(v)}** ({round(v * 100 / total)}%)"
            for i, (k, v) in enumerate(sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))[:n])]


def _descricao(b, n_rank=5):
    barra, pct = barra_hp(b["hp"], b["hp_max"])
    linhas = ["> **__Status__**", f"`{barra}` **{pct}%**", f"> [❤️] **HP:** {fmt(b['hp'])} / {fmt(b['hp_max'])}",
              f"> [🛡️] **Escudos:** {b['escudos']} / {b['escudos_max']}", f"> [📍] **Canal da raid:** <#{b['channel_id']}>"]
    rk = ranking(b, n_rank)
    if rk:
        linhas += ["", "> **__Ranking de dano__**"] + rk
    return "\n".join(linhas)


_EMOJI_LINHA = re.compile(r"^([^\w\s`*<>#@\[\]>|\-]+)\s+(.+)$", re.S)


def _linhas(texto):
    """Padrão de linha dos comandos: `> [emoji] texto`. Linhas que já começam com `>` ou sem emoji no início ficam como estão."""
    out = []
    for ln in texto.split("\n"):
        if not ln.strip() or ln.startswith(">"):
            out.append(ln)
        elif ln.startswith("["):
            out.append("> " + ln)
        else:
            m = _EMOJI_LINHA.match(ln)
            out.append(f"> [{m.group(1)}] {m.group(2)}" if m else ln)
    return "\n".join(out)


def _emb(titulo, corpo, cor=0xED4245):
    """Embed padrão dos comandos: título em texto puro (campo title) + descrição com linhas `> [emoji] texto` (seções em `> **__Seção__**`)."""
    return discord.Embed(title=titulo, description=_linhas(corpo), colour=discord.Colour(cor))


def montar_embed(b):
    if not b.get("ativo", True):
        titulo, cor = f"🏁 {b['nome']} — RAID ENCERRADA", 0x747F8D
    elif b["hp"] <= 0:
        titulo, cor = f"☠️ {b['nome']} — DERROTADO", 0x2B2D31
    else:
        titulo, cor = f"⚔️ {b['nome']}", 0xED4245
    emb = discord.Embed(title=titulo, description=_descricao(b), colour=discord.Colour(cor))
    img = b.get("imagem") or IMAGEM_PADRAO
    if img:
        emb.set_image(url=img)
    emb.set_footer(text=f"Raid #{b['id']}")
    return emb


def embed_anuncio(b):
    emb = discord.Embed(title="⚔️ RAID START!", description=f"> **__{b['nome']} apareceu!__**\n\n" + _descricao(b), colour=discord.Colour(0xED4245))
    img = b.get("imagem") or IMAGEM_PADRAO
    if img:
        emb.set_image(url=img)
    return emb


def _noop(*_a, **_k):
    return None


def _botao(label, estilo, cid, emoji, row):
    b = discord.ui.Button(label=label, style=estilo, custom_id=cid, emoji=emoji, row=row)
    b.callback = _noop           # o clique é roteado pelo bot.py (on_interaction), não pelo callback
    return b


def view_painel(boss_id):
    """Botões do painel. Sem timeout; os cliques chegam ao on_interaction pelo custom_id (valem após reiniciar o bot)."""
    v = discord.ui.View(timeout=None)
    S = discord.ButtonStyle
    for label, estilo, acao, emoji, row in (("Dano", S.danger, "dano", "🗡️", 0), ("Cura", S.success, "cura", "💚", 0),
                                            ("Editar", S.secondary, "editar", "🛠️", 0),
                                            ("Quebrar escudo", S.primary, "quebrar", "💥", 1),
                                            ("Adicionar escudo", S.primary, "addesc", "🛡️", 1),
                                            ("Encerrar raid", S.danger, "encerrar", "🏁", 1)):
        v.add_item(_botao(label, estilo, f"{PREFIXO}{acao}:{boss_id}", emoji, row))
    return v


def _view_confirmar(boss_id):
    v = discord.ui.View(timeout=300)
    v.add_item(_botao("Encerrar", discord.ButtonStyle.danger, f"{PREFIXO}encerrar_ok:{boss_id}", "🏁", 0))
    v.add_item(_botao("Cancelar", discord.ButtonStyle.secondary, f"{PREFIXO}encerrar_nao:{boss_id}", "✖️", 0))
    return v


# ------------------------------------------------------------------ infraestrutura
_LOCKS = {}


def _lock_boss(boss_id):
    return _LOCKS.setdefault(int(boss_id), asyncio.Lock())


def _lock_user(bot, uid):
    return bot.locks.setdefault(uid, asyncio.Lock())


def eh_raid(cid):
    return cid.startswith(PREFIXO)


_TITULOS = {"❌": ("Erro", 0xED4245), "🚫": ("Sem permissão", 0xED4245), "⚠️": ("Atenção", 0xFEE75C), "✅": ("Pronto", 0x57F287)}


def _embed_msg(texto):
    for ic, (tit, cor) in _TITULOS.items():
        if texto.startswith(ic):
            return _emb(tit, texto, cor)
    return _emb("Raid", texto)


async def _responder(interaction, texto, **kw):
    """Resposta ephemeral (em embed), mesmo que a interação já tenha sido reconhecida (defer)."""
    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=_embed_msg(texto), ephemeral=True, **kw)
        else:
            await interaction.response.send_message(embed=_embed_msg(texto), ephemeral=True, **kw)
    except Exception:
        log.exception("raids: não consegui responder ao usuário")


async def _canal(bot, cid):
    cid = int(cid)
    return bot.get_channel(cid) or await bot.fetch_channel(cid)


async def _log_canal(bot, boss, texto):
    """Mensagem de log no canal da raid. Falhar aqui NUNCA desfaz a alteração (só aviso no log)."""
    try:
        ch = await _canal(bot, boss["channel_id"])
        await ch.send(embed=_emb("Log da raid", texto, 0x5865F2), allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        log.warning("raids: não consegui enviar o log da raid #%s no canal %s", boss.get("id"), boss.get("channel_id"), exc_info=True)


async def atualizar_painel(bot, boss):
    """Edita a mensagem do painel com o estado atual do boss (encerrada = sem botões). Falha vira aviso."""
    try:
        ch = await _canal(bot, boss["painel_channel_id"])
        msg = await ch.fetch_message(int(boss["painel_message_id"]))
        await msg.edit(embed=montar_embed(boss), view=view_painel(boss["id"]) if boss.get("ativo", True) else None)
    except Exception:
        log.warning("raids: não consegui atualizar o painel da raid #%s", boss.get("id"), exc_info=True)


async def _set_raidacontecendo(bot, canal_id, valor):
    await bot.base.upsert_many([("channel", str(canal_id), VAR_CANAL, "true" if valor else "false")])


def _quem(interaction):
    return interaction.user.mention


def _admin(interaction, level_of):
    return level_of(interaction.user) >= NIVEL_ADMIN


NEGADO_TXT = "Só administradores podem mexer nas raids."
NEGADO = "🚫 " + NEGADO_TXT


# ------------------------------------------------------------------ comandos de texto
async def handle(bot, message, cmd, rest, level_of, say):
    """!raidstatus é o ÚNICO comando liberado para todos; o resto (inclusive os avisos dos comandos antigos) é só administrador."""
    if cmd == "!raidstatus":
        return await _status(bot, message, say)
    if level_of(message.author) < NIVEL_ADMIN:
        return await say(message, embed=_emb("Sem permissão", "🚫 " + NEGADO_TXT, 0xED4245))
    if cmd in ANTIGOS:
        return await say(message, embed=_emb("Comando substituído", MSG_ANTIGO))
    if cmd == "!raid":
        try:
            alvo = parse_canal((rest or "").split()[0]) if (rest or "").strip() else None
        except RaidErro as e:
            return await say(message, embed=_emb("Erro", f"❌ {e}"))
        alvo = alvo or str(message.channel.id)
        if alvo != str(message.channel.id):
            try:                                   # confere já aqui: canal existe, é deste servidor e o bot escreve nele
                ch = await _canal(bot, alvo)
                if getattr(ch.guild, "id", None) != message.guild.id or not ch.permissions_for(ch.guild.me).send_messages:
                    raise PermissionError
            except Exception:
                return await say(message, embed=_emb("Erro", f"❌ Não achei o canal `{alvo}` neste servidor, ou não tenho permissão de enviar mensagens nele."))
        v = discord.ui.View(timeout=None)
        v.add_item(_botao("Iniciar raid", discord.ButtonStyle.danger, f"{PREFIXO}novo:{alvo}", "⚔️", 0))
        await message.reply(embed=_emb("Raids", f"⚔️ Aperte o botão para preencher o formulário de uma nova raid em <#{alvo}>.\n"
                                                 "💡 Para outro canal: `!raid #canal` ou `!raid <id do canal>`."), view=v, mention_author=False)


async def _status(bot, message, say):
    bosses = await bot.base.raid_list(message.guild.id, message.channel.id, ativos=True)
    if not bosses:
        return await say(message, embed=_emb("Status da raid", "Nenhuma raid ativa neste canal."))
    blocos = []
    for b in bosses:
        barra, pct = barra_hp(b["hp"], b["hp_max"])
        estado = " ☠️ **DERROTADO**" if b["hp"] <= 0 else ""
        rk = ranking(b, 5)
        blocos.append(f"> **__{b['nome']}__**{estado}\n`{barra}` {pct}%\n> [❤️] **HP:** {fmt(b['hp'])} / {fmt(b['hp_max'])}\n> [🛡️] **Escudos:** {b['escudos']} / {b['escudos_max']}"
                      + ("\n> **__Ranking de dano__**\n" + "\n".join(rk) if rk else ""))
    await say(message, embed=discord.Embed(description="\n\n".join(blocos), colour=discord.Colour(0xED4245),
                                           title="⚔️ Status da raid" if len(bosses) == 1 else "⚔️ Status das raids"))


# ------------------------------------------------------------------ formulários (modais)
class _Form(discord.ui.Modal):
    """Formulário genérico: `campos` = [(chave, rótulo, valor_inicial, obrigatório, longo, max_len, dica)]; ao enviar chama `depois`."""

    def __init__(self, titulo, cid, campos, depois):
        super().__init__(title=titulo, timeout=600, custom_id=cid)
        self.depois, self.chaves, self.entradas = depois, [], {}
        for chave, rotulo, valor, obrig, longo, max_len, dica in campos:
            ti = discord.ui.TextInput(label=rotulo, default=(str(valor) if valor not in (None, "") else None), required=obrig,
                                      max_length=max_len, placeholder=dica or None,
                                      style=discord.TextStyle.paragraph if longo else discord.TextStyle.short)
            self.entradas[chave] = ti
            self.add_item(ti)

    async def on_submit(self, interaction):
        try:
            await self.depois(interaction, {k: str(t.value or "") for k, t in self.entradas.items()})
        except Exception:
            log.exception("raids: erro no formulário %s", self.custom_id)
            await _responder(interaction, "❌ Algo deu errado. Tente de novo (se repetir, avise a staff).")


def _form_criar(bot, level_of, canal_id=None):
    async def depois(interaction, v):
        async with _lock_user(bot, interaction.user.id):
            await _criar(bot, interaction, level_of, v, canal_id)
    return _Form("Nova raid", f"{PREFIXO}m:criar:{canal_id or ''}", [
        ("nome", "Nome do boss", "", True, False, LIM_NOME, "Ex.: Kyuubi"),
        ("hp", "HP", "", True, False, 20, "Ex.: 100000, 100.000 ou 100k"),
        ("escudos", "Escudos (opcional, padrão 0)", "", False, False, 4, "0"),
        ("imagem", "Imagem — link (opcional)", "", False, False, 1900, "https://…/boss.png"),
    ], depois)


def _form_valor(bot, level_of, acao, boss, titulo, rotulo, dica):
    async def depois(interaction, v):
        async with _lock_user(bot, interaction.user.id):
            await _aplicar_valor(bot, interaction, level_of, acao, boss["id"], v["valor"], v.get("autor", ""))
    campos = [("valor", rotulo, "", True, False, 20, dica)]
    if acao == "dano":       # quem causou o dano (entra no ranking); vazio = quem clicou
        campos.append(("autor", "Autor do dano — @jogador ou ID (opcional)", "", False, False, 40, "Vazio = você"))
    return _Form(titulo, f"{PREFIXO}m:{acao}:{boss['id']}", campos, depois)


def _form_editar(bot, level_of, boss):
    async def depois(interaction, v):
        async with _lock_user(bot, interaction.user.id):
            await _aplicar_edicao(bot, interaction, level_of, boss["id"], v)
    return _Form(f"Editar — {boss['nome']}"[:45], f"{PREFIXO}m:editar:{boss['id']}", [
        ("nome", "Nome", boss["nome"], False, False, LIM_NOME, None),
        ("hp", "HP atual", boss["hp"], False, False, 20, "Ex.: 80000, 80.000 ou 80k"),
        ("hp_max", "HP máximo", boss["hp_max"], False, False, 20, "Subir o HP acima do máximo sobe o máximo"),
        ("escudos", "Escudos", boss["escudos"], False, False, 4, "0"),
        ("imagem", "Imagem — link (vazio = imagem padrão)", boss.get("imagem") or "", False, False, 1900, "https://…/boss.png"),
    ], depois)


# ------------------------------------------------------------------ cliques (chamado pelo bot.py dentro do lock do usuário)
async def on_component(bot, interaction, level_of):
    cid = interaction.data.get("custom_id", "")
    try:
        await _on_component(bot, interaction, cid, level_of)
    except Exception:
        log.exception("raids: erro no botão %s", cid)
        await _responder(interaction, "❌ Algo deu errado. Tente de novo (se repetir, avise a staff).")


async def _boss_ativo(bot, interaction, boss_id):
    """O boss se ainda está ativo; senão avisa (ephemeral) que a raid acabou e devolve None."""
    boss = await bot.base.raid_get(boss_id)
    if boss is None or not boss.get("ativo"):
        await _responder(interaction, "⚔️ Essa raid já acabou.")
        return None
    return boss


async def _on_component(bot, interaction, cid, level_of):
    _, _, resto = cid.partition(PREFIXO)
    acao, _, bid = resto.partition(":")
    if not _admin(interaction, level_of):             # checa no clique, não só ao abrir
        return await _responder(interaction, NEGADO)
    if acao == "novo":                                # raid:novo:<id do canal> (sem id = canal do clique)
        return await interaction.response.send_modal(_form_criar(bot, level_of, bid if bid.isdigit() else None))
    if not bid.isdigit():
        return await _responder(interaction, "⚔️ Essa raid já acabou.")
    boss_id = int(bid)
    if acao == "encerrar_nao":
        return await interaction.response.edit_message(embed=_emb("Raid", "Nada foi encerrado."), view=None)
    if acao == "encerrar_ok":
        return await _encerrar(bot, interaction, boss_id)
    boss = await _boss_ativo(bot, interaction, boss_id)
    if boss is None:
        return
    if acao in ("dano", "cura"):
        titulo, rotulo = ("Dano", "Valor do dano") if acao == "dano" else ("Cura", "Valor da cura")
        return await interaction.response.send_modal(_form_valor(bot, level_of, acao, boss, f"{titulo} — {boss['nome']}"[:45], rotulo,
                                                                 "Ex.: 5000, 5.000 ou 5k"))
    if acao == "editar":
        return await interaction.response.send_modal(_form_editar(bot, level_of, boss))
    if acao in ("quebrar", "addesc"):
        await interaction.response.defer()
        return await _aplicar(bot, interaction, boss_id, lambda b: (regra_quebrar_escudo if acao == "quebrar" else regra_add_escudo)(b, _quem(interaction)))
    if acao == "encerrar":
        return await interaction.response.send_message(
            embed=_emb("Encerrar raid", f"⚠️ Encerrar a raid **{boss['nome']}**? O painel fica como ENCERRADA, sem botões.", 0xFEE75C),
            view=_view_confirmar(boss_id), ephemeral=True)
    await _responder(interaction, "Ação desconhecida.")


# ------------------------------------------------------------------ aplicar alterações (relê o boss do banco, com lock por boss)
async def _aplicar(bot, interaction, boss_id, regra):
    """regra(boss) -> (campos, texto_do_log). Relê o boss, grava, atualiza o painel e posta o log. Erros viram aviso ephemeral."""
    async with _lock_boss(boss_id):
        boss = await bot.base.raid_get(boss_id)
        if boss is None or not boss.get("ativo"):
            return await _responder(interaction, "⚔️ Essa raid já acabou.")
        try:
            campos, texto = regra(boss)
        except RaidErro as e:
            return await _responder(interaction, f"❌ {e}")
        novo = await bot.base.raid_update(boss_id, campos) or dict(boss, **campos)
    await atualizar_painel(bot, novo)
    await _log_canal(bot, novo, texto)


async def _aplicar_valor(bot, interaction, level_of, acao, boss_id, txt, autor_txt=""):
    if not _admin(interaction, level_of):
        return await _responder(interaction, NEGADO)
    v = parse_num(txt, 1)
    if v is None:
        return await _responder(interaction, "❌ Valor inválido: use um número maior que zero (ex.: `5000`, `5.000` ou `5k`).")
    if acao == "dano":
        try:
            autor = parse_autor(autor_txt) or str(interaction.user.id)       # vazio = quem clicou
        except RaidErro as e:
            return await _responder(interaction, f"❌ {e}")
    await interaction.response.defer()
    if acao == "dano":
        return await _aplicar(bot, interaction, boss_id, lambda b: regra_dano(b, v, _quem(interaction), autor))
    await _aplicar(bot, interaction, boss_id, lambda b: regra_cura(b, v, _quem(interaction)))


async def _aplicar_edicao(bot, interaction, level_of, boss_id, v):
    if not _admin(interaction, level_of):
        return await _responder(interaction, NEGADO)
    await interaction.response.defer()
    try:
        async with _lock_boss(boss_id):
            boss = await bot.base.raid_get(boss_id)
            if boss is None or not boss.get("ativo"):
                return await _responder(interaction, "⚔️ Essa raid já acabou.")
            kw = interpretar_formulario(boss, v.get("nome"), v.get("hp"), v.get("hp_max"), v.get("escudos"), v.get("imagem"))
            campos, texto = regra_editar(boss, _quem(interaction), **kw)
            novo = await bot.base.raid_update(boss_id, campos) or dict(boss, **campos)
    except RaidErro as e:
        return await _responder(interaction, f"❌ {e}")
    await atualizar_painel(bot, novo)
    await _log_canal(bot, novo, texto)


async def _encerrar(bot, interaction, boss_id):
    async with _lock_boss(boss_id):
        boss = await bot.base.raid_get(boss_id)
        if boss is None or not boss.get("ativo"):
            return await interaction.response.edit_message(embed=_emb("Raid", "⚔️ Essa raid já acabou."), view=None)
        novo = await bot.base.raid_update(boss_id, {"ativo": False}) or dict(boss, ativo=False)
        outros = [b for b in await bot.base.raid_list(boss["guild_id"], boss["channel_id"], ativos=True) if b["id"] != boss_id]
        if not outros:                      # só desliga o storm bar se não sobrou outro boss ativo no canal
            try:
                await _set_raidacontecendo(bot, boss["channel_id"], False)
            except Exception:
                log.warning("raids: não consegui zerar %s no canal %s", VAR_CANAL, boss["channel_id"], exc_info=True)
    await interaction.response.edit_message(embed=_emb("Raid", f"🏁 Raid **{boss['nome']}** encerrada.", 0x57F287), view=None)
    await atualizar_painel(bot, novo)
    rk = ranking(novo, 10)
    await _log_canal(bot, novo, f"🏁 {_quem(interaction)} encerrou a raid de **{boss['nome']}** "
                                f"(HP final {fmt(boss['hp'])} / {fmt(boss['hp_max'])})."
                                + ("\n\n> **__Ranking final de dano__**\n" + "\n".join(rk) if rk else ""))


# ------------------------------------------------------------------ criação
async def _criar(bot, interaction, level_of, v, canal_id=None):
    if not _admin(interaction, level_of):
        return await _responder(interaction, NEGADO)
    nome = v["nome"].strip()
    hp = parse_num(v["hp"], 1)
    escudos = parse_num(v["escudos"], 0, LIM_ESCUDOS) if v["escudos"].strip() else 0
    imagem = v["imagem"].strip()
    if not nome or len(nome) > LIM_NOME:
        return await _responder(interaction, f"❌ Informe o nome do boss (até {LIM_NOME} caracteres).")
    if hp is None:
        return await _responder(interaction, "❌ **HP** inválido: use um número maior que zero (ex.: `100000`, `100.000` ou `100k`).")
    if escudos is None:
        return await _responder(interaction, f"❌ **Escudos** inválido: use um número de 0 a {LIM_ESCUDOS}.")
    if imagem and not url_ok(imagem):
        return await _responder(interaction, "❌ A **imagem** precisa ser um link `https://...` (ou deixe vazio).")
    await interaction.response.defer(ephemeral=True)
    alvo = interaction.channel                     # canal onde a raid acontece (padrão: onde o formulário foi aberto)
    if canal_id:
        try:
            alvo = await _canal(bot, canal_id)
            if getattr(alvo.guild, "id", None) != interaction.guild.id or not alvo.permissions_for(alvo.guild.me).send_messages:
                raise PermissionError
        except Exception:
            log.warning("raids: canal da raid %s indisponível", canal_id, exc_info=True)
            return await _responder(interaction, f"❌ Não achei o canal `{canal_id}` neste servidor, ou não tenho permissão de enviar mensagens nele. Nada foi criado.")
    painel_id = canal_painel()
    try:                                     # antes de gravar: o canal do painel existe e o bot pode escrever nele?
        ch = await _canal(bot, painel_id)
        if not ch.permissions_for(ch.guild.me).send_messages:
            raise PermissionError
    except Exception:
        log.warning("raids: canal do painel %s indisponível", painel_id, exc_info=True)
        return await _responder(interaction, f"❌ Não consegui usar o canal do painel (<#{painel_id}>): ele não existe ou eu não tenho "
                                             "permissão de ver/enviar mensagens nele. Nada foi criado. Confira `RAID_PANEL_CHANNEL_ID`.")
    boss = await bot.base.raid_create({
        "guild_id": str(interaction.guild.id), "channel_id": str(alvo.id), "nome": nome, "hp": hp, "hp_max": hp,
        "escudos": escudos, "escudos_max": escudos, "imagem": imagem or None, "painel_channel_id": str(painel_id),
        "painel_message_id": None, "ativo": True, "dano": {}, "criado_por": str(interaction.user.id)})
    try:
        msg = await ch.send(embed=montar_embed(boss), view=view_painel(boss["id"]))
    except Exception:                        # sem boss fantasma: desfaz o registro
        log.warning("raids: falha ao publicar o painel; removendo o boss #%s", boss["id"], exc_info=True)
        try:
            await bot.base.raid_delete(boss["id"])
        except Exception:
            log.exception("raids: não consegui apagar o boss #%s depois da falha", boss["id"])
        return await _responder(interaction, f"❌ Não consegui publicar o painel em <#{painel_id}>. A raid **não** foi criada.")
    try:
        boss = await bot.base.raid_update(boss["id"], {"painel_message_id": str(msg.id)}) or dict(boss, painel_message_id=str(msg.id))
    except Exception:
        log.exception("raids: não consegui gravar o id do painel; removendo o boss #%s", boss["id"])
        try:
            await bot.base.raid_delete(boss["id"])
            await msg.delete()
        except Exception:
            log.exception("raids: limpeza do boss #%s falhou", boss["id"])
        return await _responder(interaction, "❌ Não consegui salvar a raid no banco. Nada foi criado.")
    aviso = ""
    try:
        await _set_raidacontecendo(bot, alvo.id, True)
    except Exception:
        log.warning("raids: não consegui ligar %s no canal %s", VAR_CANAL, alvo.id, exc_info=True)
        aviso = f"\n⚠️ A raid foi criada, mas não consegui ligar a variável `{VAR_CANAL}` (storm bar). Avise a staff."
    try:
        await alvo.send(embed=embed_anuncio(boss))
    except Exception:
        log.warning("raids: não consegui anunciar a raid #%s no canal %s", boss["id"], alvo.id, exc_info=True)
        aviso += f"\n⚠️ Não consegui anunciar a raid em <#{alvo.id}> (falta permissão?)."
    await _responder(interaction, f"✅ Raid **{nome}** criada! Painel em <#{painel_id}>." + aviso)
