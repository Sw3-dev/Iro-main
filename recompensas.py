"""Recompensas de evento: !recompensar (também !recompensa e !recompensas). Só staff.

    !recompensar imediato @p1 @p2 …   botão -> formulário (S-Token, S-Ryo, XP, Ryo; padrão 0) -> todos os marcados recebem na hora
    !recompensar programar            botão -> formulário (Nome do evento + os 4 valores) -> guarda com ID 001-999
    !recompensar lista                recompensas programadas (paginado)
    !recompensar 007 @p1 @p2 …        aplica a recompensa 007 (quem já recebeu a 007 é pulado e avisado)
    !recompensar ver|editar|remover 007

Um comando de mensagem não abre formulário, então o bot responde com um botão "Preencher formulário" (só o autor clica).
S-Token/S-Ryo/Ryo de cada jogador são gravados numa ÚNICA escrita (sem falha parcial entre moedas); o XP vai em seguida
(levels.add_xp ajusta nível e HP/Chakra). Dados: tabelas recompensas e recompensas_recebidas (schema_recompensas.sql);
no modo arquivo, vars.json.recompensas.json.
"""
import asyncio
import logging
import re

import discord

from ccpy import levels
from ccpy.util import fmt, is_number, num

log = logging.getLogger("ccpy.recompensas")

COMANDOS = {"!recompensar", "!recompensas", "!recompensa"}
MAX_JOGADORES = 50
VALOR_MAX = 10 ** 9
NOME_MAX = 60
# chave -> (rótulo, variável do jogador). O XP não é variável direta: passa por levels.add_xp.
MOEDAS = {"stoken": ("S-Token", "s-token"), "sryo": ("S-Ryo", "sryo"), "ryo": ("Ryo", "ryo")}
CAMPOS = ("stoken", "sryo", "xp", "ryo")
ROTULOS = {"stoken": "S-Tokens a dar", "sryo": "S-Ryo a dar", "xp": "XP a dar", "ryo": "Ryo a dar"}
_IDS = re.compile(r"<@!?(\d+)>|(?<!\d)(\d{15,21})(?!\d)")


class ErroForm(Exception):
    """Entrada inválida: a mensagem é mostrada ao usuário."""


def parse_valor(txt, rotulo="valor"):
    """'' -> 0 · '1500' / '1.500' / '1,500' / '2k' -> int. Negativo, decimal ou lixo -> ErroForm."""
    t = (txt or "").strip().lower().replace(" ", "")
    if not t:
        return 0
    mult = 1
    if t.endswith("k"):
        t, mult = t[:-1], 1000
    if not re.fullmatch(r"\d+(?:[.,]\d{3})*|\d+", t):
        raise ErroForm(f"**{rotulo}** inválido: use um número inteiro (ex.: `500`, `1.500`, `2k`) ou deixe `0`.")
    v = int(re.sub(r"[.,]", "", t)) * mult
    if v > VALOR_MAX:
        raise ErroForm(f"**{rotulo}** muito alto (máximo {levels.n(VALOR_MAX)}).")
    return v


def ler_valores(entradas):
    """{'stoken': '10', ...} -> {'stoken': 10, 'sryo': 0, ...}. Campo ausente/vazio = 0."""
    nomes = {"stoken": "S-Token", "sryo": "S-Ryo", "xp": "XP", "ryo": "Ryo"}
    return {k: parse_valor(entradas.get(k, ""), nomes[k]) for k in CAMPOS}


def parse_id(txt):
    """'7' / '007' -> 7 (1-999). Qualquer outra coisa -> None."""
    t = (txt or "").strip()
    if re.fullmatch(r"\d{1,3}", t) and 1 <= int(t) <= 999:
        return int(t)
    return None


def jogadores(texto):
    """IDs únicos (na ordem) das menções/IDs de um texto."""
    return list(dict.fromkeys(int(a or b) for a, b in _IDS.findall(texto or "")))


def cod(i):
    return f"{int(i):03d}"


def _emoji(nome):
    try:
        import leth_shop
        return leth_shop.emo(nome)
    except Exception:
        return {"sryo": "💴", "stoken": "🪙", "ryo": "🪙"}.get(nome, "")


def resumo(v):
    """Linha com o que a recompensa dá (só o que for > 0)."""
    partes = []
    if v.get("stoken"):
        partes.append(f"{_emoji('stoken')} **{levels.n(v['stoken'])}** S-Token")
    if v.get("sryo"):
        partes.append(f"{_emoji('sryo')} **{levels.n(v['sryo'])}** S-Ryo")
    if v.get("xp"):
        partes.append(f"✨ **{levels.n(v['xp'])}** XP")
    if v.get("ryo"):
        partes.append(f"{_emoji('ryo')} **{levels.n(v['ryo'])}** Ryo")
    return " · ".join(partes) or "_(vazia: tudo 0)_"


def _emb(titulo, desc="", cor=0x5865F2, rodape=None):
    e = discord.Embed(title=titulo, description=desc, colour=discord.Colour(cor))
    if rodape:
        e.set_footer(text=rodape)
    return e


def _saldo(d, nome):
    v = d.get(nome)
    return num(v) if v is not None and is_number(str(v)) else 0.0


# ---------------------------------------------------------------- aplicar
def _lock(bot, uid):
    locks = getattr(bot, "locks", None)
    if locks is None:
        from ccpy.locks import UserLocks
        locks = bot.locks = UserLocks()
    return locks.setdefault(uid, asyncio.Lock())


async def aplicar(bot, uid, v):
    """Dá a recompensa `v` a um jogador. Devolve {'estado': 'ok'|'parcial'|'falha', 'saldos': {...}, 'xp': res|None, 'erro': str}.
    Moedas: uma escrita só. XP: depois (se falhar com as moedas já pagas, estado 'parcial': o jogador NÃO deve ser pago de novo)."""
    out = dict(estado="falha", saldos={}, xp=None, erro="")
    async with _lock(bot, uid):
        rows = []
        try:
            us = await bot.base.load_scope("user", str(uid))
            for chave, (nome, var) in MOEDAS.items():
                if v.get(chave):
                    depois = _saldo(us, var) + int(v[chave])
                    rows.append(("user", str(uid), var, fmt(depois)))
                    out["saldos"][nome] = depois
            if rows:
                await bot.base.upsert_many(rows)
        except Exception as ex:
            log.warning("recompensa: moedas de %s falharam: %s", uid, ex)
            out["saldos"], out["erro"] = {}, str(ex)
            return out
        out["estado"] = "ok"
        if v.get("xp"):
            try:
                out["xp"] = await levels.add_xp(bot.base, uid, int(v["xp"]))
            except Exception as ex:
                log.error("recompensa: XP de %s falhou (moedas JÁ pagas): %s", uid, ex)
                out["estado"], out["erro"] = ("parcial" if rows else "falha"), str(ex)
    return out


def _linha(uid, r, v):
    if r["estado"] == "falha":
        return f"<@{uid}> — ❌ não consegui aplicar"
    partes = [f"{n} **{levels.n(s)}**" for n, s in r["saldos"].items()]
    if r["xp"]:
        partes.append(f"nível **{r['xp']['level']}** · {levels.n(r['xp']['xp'])} XP")
    txt = f"<@{uid}> — " + (" · ".join(partes) if partes else "✅")
    if r["estado"] == "parcial":
        txt += " ⚠️ moedas pagas, **XP falhou** (não repita: dê o XP à mão com `!addxp`)"
    return txt


async def _executar(bot, message, uids, v, titulo, marcar=None, auditoria_dm=None):
    """Aplica a todos, monta o embed de resultado e (se `marcar`) registra quem recebeu. Devolve o embed."""
    linhas, ok, falhas = [], 0, 0
    for uid in uids:
        r = await aplicar(bot, uid, v)
        linhas.append(_linha(uid, r, v))
        if r["estado"] == "falha":
            falhas += 1
            continue
        ok += 1
        if marcar:
            try:
                await marcar(uid)
            except Exception:
                log.error("recompensa: pago a %s mas NÃO consegui registrar o recebimento", uid, exc_info=True)
                linhas[-1] += " ⚠️ não registrei o recebimento (pode ser pago de novo)"
    corpo, tam, cortadas = [], 0, 0
    for l in linhas:
        if tam + len(l) > 3600:
            cortadas += 1
            continue
        corpo.append(l)
        tam += len(l) + 1
    if cortadas:
        corpo.append(f"… e mais {cortadas} jogador(es) (todos foram processados).")
    desc = f"{resumo(v)}\n\n" + "\n".join(corpo)
    emb = _emb(titulo, desc, 0x2ECC71 if not falhas else 0xE67E22, f"{ok} ok · {falhas} falha(s)")
    if auditoria_dm and (v.get("sryo") or v.get("stoken")) and ok:
        try:
            user = bot.get_user(auditoria_dm) or await bot.fetch_user(auditoria_dm)
            await user.send(f"RECOMPENSA COM S-RYO/S-TOKEN UTILIZADA!\nUsuário: <@{message.author.id}>\n"
                            f"Servidor: {message.guild.name}\nCanal: <#{message.channel.id}>\n{titulo}\n{resumo(v)}\n"
                            f"Jogadores ({ok}): " + " ".join(f"<@{u}>" for u in uids))[:1900]
        except Exception:
            pass
    return emb


# ---------------------------------------------------------------- formulários e botões
class Formulario(discord.ui.Modal):
    """Campos: [Nome do evento] + S-Token, S-Ryo, XP, Ryo (padrão 0). `depois(interaction, nome, valores)` roda ao enviar."""

    def __init__(self, titulo, depois, com_nome=False, atual=None):
        super().__init__(title=titulo, timeout=600)
        self.depois, self.nome_in, self.campos = depois, None, {}
        atual = atual or {}
        if com_nome:
            self.nome_in = discord.ui.TextInput(label="Nome do evento", default=atual.get("nome") or None, required=True,
                                                max_length=NOME_MAX, placeholder="Ex.: Torneio de Verão")
            self.add_item(self.nome_in)
        for k in CAMPOS:
            ti = discord.ui.TextInput(label=ROTULOS[k], default=str(atual.get(k, 0)), required=False, max_length=15, placeholder="0")
            self.campos[k] = ti
            self.add_item(ti)

    async def on_submit(self, interaction):
        try:
            v = ler_valores({k: str(t.value or "") for k, t in self.campos.items()})
            nome = (str(self.nome_in.value).strip() if self.nome_in else None)
            if self.nome_in and not nome:
                raise ErroForm("Informe o **nome do evento**.")
        except ErroForm as e:
            return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        try:
            await self.depois(interaction, nome, v)
        except Exception:
            log.exception("recompensas: erro no formulário")
            msg = "❌ Algo deu errado. Confira com `!recompensar lista` e tente de novo (se repetir, avise a staff)."
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)


class BotaoFormulario(discord.ui.View):
    """Botão "Preencher formulário" que abre o modal (só o autor do comando). O formulário só vale uma vez."""

    def __init__(self, autor_id, abrir):
        super().__init__(timeout=300)
        self.autor_id, self.abrir, self.msg, self.usado = autor_id, abrir, None, False

    async def interaction_check(self, interaction):
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Só quem usou o comando pode preencher este formulário.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="📝 Preencher formulário", style=discord.ButtonStyle.success)
    async def preencher(self, interaction, button):
        if self.usado:
            return await interaction.response.send_message("Este formulário já foi enviado. Use o comando de novo.", ephemeral=True)
        await interaction.response.send_modal(self.abrir(self))

    async def encerrar(self):
        self.usado = True
        for b in self.children:
            b.disabled = True
        if self.msg:
            try:
                await self.msg.edit(view=self)
            except Exception:
                pass
        self.stop()

    async def on_timeout(self):
        await self.encerrar()


class ListaView(discord.ui.View):
    POR_PAGINA = 10

    def __init__(self, autor_id, itens):
        super().__init__(timeout=300)
        self.autor_id, self.itens, self.pag, self.msg = autor_id, itens, 0, None
        self._sync()

    def _n(self):
        return max(1, -(-len(self.itens) // self.POR_PAGINA))

    def embed(self):
        self.pag = min(self.pag, self._n() - 1)
        fatia = self.itens[self.pag * self.POR_PAGINA:(self.pag + 1) * self.POR_PAGINA]
        desc = "\n".join(f"`{cod(r['id'])}` **{r['nome']}** — {resumo(r)}" for r in fatia) or "Nenhuma recompensa programada. Use `!recompensar programar`."
        return _emb("🎁 Recompensas programadas", desc, rodape=f"Página {self.pag + 1}/{self._n()} · {len(self.itens)} recompensa(s) · "
                                                               "`!recompensar <id> @jogadores` aplica")

    def _sync(self):
        self.anterior.disabled = self.pag <= 0
        self.proxima.disabled = self.pag >= self._n() - 1

    async def interaction_check(self, interaction):
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Só quem usou o comando pode mexer nesta lista.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def anterior(self, interaction, button):
        self.pag = max(0, self.pag - 1)
        self._sync()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def proxima(self, interaction, button):
        self.pag += 1
        self._sync()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.msg:
            try:
                await self.msg.edit(view=self)
            except Exception:
                pass


class ConfirmarRemocao(discord.ui.View):
    def __init__(self, bot, autor_id, rec):
        super().__init__(timeout=60)
        self.bot, self.autor_id, self.rec = bot, autor_id, rec

    async def interaction_check(self, interaction):
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Só quem usou o comando pode confirmar.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Apagar", style=discord.ButtonStyle.danger)
    async def apagar(self, interaction, button):
        await self.bot.base.recompensa_remover(self.rec["id"])
        self.stop()
        await interaction.response.edit_message(embed=_emb("🗑️ Recompensa apagada", f"`{cod(self.rec['id'])}` **{self.rec['nome']}** foi apagada "
                                                           "(o histórico de quem recebeu também).", 0x95A5A6), view=None)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancelar(self, interaction, button):
        self.stop()
        await interaction.response.edit_message(embed=_emb("Cancelado", "Nada foi apagado.", 0x95A5A6), view=None)


# ---------------------------------------------------------------- comandos
USO = ("`!recompensar imediato @p1 @p2 …` — abre o formulário e dá na hora\n"
       "`!recompensar programar` — formulário para deixar uma recompensa pronta (ganha um ID 001-999)\n"
       "`!recompensar lista` — recompensas programadas\n"
       "`!recompensar <id> @p1 @p2 …` — aplica a programada (quem já recebeu é pulado)\n"
       "`!recompensar ver <id>` · `editar <id>` · `remover <id>`\n"
       f"Até {MAX_JOGADORES} jogadores por vez. Também `!recompensa` e `!recompensas`.")


def _erro(txt):
    return _emb("Recompensar", f"❌ {txt}", 0xED4245)


async def _obter(bot, message, rid):
    r = await bot.base.recompensa_obter(rid)
    if r is None or str(r.get("guild_id")) != str(message.guild.id):
        return None
    return r


async def _enviar_botao(message, say, titulo, desc, abrir):
    view = BotaoFormulario(message.author.id, abrir)
    msg = await message.reply(embed=_emb(titulo, desc), view=view, mention_author=False)
    view.msg = msg
    return view


async def handle(bot, message, cmd, rest, level_of, say, eh_staff, auditoria_dm=None):
    if not eh_staff:
        return await say(message, embed=_emb("Sem permissão", "🚫 Só Command Makers, Testers e Donos podem usar o !recompensar.", 0xED4245))
    if message.guild is None:
        return await say(message, embed=_erro("Use este comando em um servidor."))
    toks = (rest or "").split()
    sub = toks[0].lower() if toks else ""
    resto = (rest or "").split(None, 1)[1] if len(toks) > 1 else ""

    if sub in ("imediato", "imediata", "agora"):
        uids = jogadores(resto)
        if not uids:
            return await say(message, embed=_erro("Marque os jogadores: `!recompensar imediato @p1 @p2 @p3`."))
        if len(uids) > MAX_JOGADORES:
            return await say(message, embed=_erro(f"No máximo {MAX_JOGADORES} jogadores por vez."))

        def abrir(view):
            async def depois(interaction, _nome, v):
                if view.usado:
                    return await interaction.response.send_message("Este formulário já foi enviado.", ephemeral=True)
                await view.encerrar()
                await interaction.response.defer()
                emb = await _executar(bot, message, uids, v, f"🎁 Recompensa para {len(uids)} jogador(es)", auditoria_dm=auditoria_dm)
                await interaction.followup.send(embed=emb)
            return Formulario("Recompensa imediata", depois)

        return await _enviar_botao(message, say, "🎁 Recompensa imediata",
                                   f"Jogadores ({len(uids)}): " + " ".join(f"<@{u}>" for u in uids)[:1500] +
                                   "\n\nClique para preencher S-Token, S-Ryo, XP e Ryo (padrão 0). Ao enviar, todos recebem na hora.", abrir)

    if sub in ("programar", "programa", "criar", "nova"):
        def abrir(view):
            async def depois(interaction, nome, v):
                if view.usado:
                    return await interaction.response.send_message("Este formulário já foi enviado.", ephemeral=True)
                row = await bot.base.recompensa_criar(dict(guild_id=str(message.guild.id), nome=nome, stoken=v["stoken"], sryo=v["sryo"],
                                                           xp=v["xp"], ryo=v["ryo"], criado_por=str(message.author.id)))
                if row is None:
                    return await interaction.response.send_message("❌ Os 999 IDs de recompensa estão em uso. Apague alguma com `!recompensar remover <id>`.", ephemeral=True)
                await view.encerrar()
                await interaction.response.send_message(embed=_emb(f"✅ Recompensa {cod(row['id'])} salva", f"**{row['nome']}**\n{resumo(row)}\n\n"
                                                                   f"Para aplicar: `!recompensar {cod(row['id'])} @p1 @p2 …`", 0x2ECC71))
            return Formulario("Programar recompensa", depois, com_nome=True)

        return await _enviar_botao(message, say, "🗓️ Programar recompensa",
                                   "Clique para preencher o **nome do evento** e os valores (S-Token, S-Ryo, XP, Ryo; padrão 0). "
                                   "Nada é pago agora: fica guardada com um ID.", abrir)

    if sub in ("lista", "listar", "list"):
        itens = await bot.base.recompensa_listar(message.guild.id)
        view = ListaView(message.author.id, itens)
        view.msg = await message.reply(embed=view.embed(), view=view, mention_author=False)
        return

    if sub in ("ver", "editar", "remover", "apagar", "excluir"):
        rid = parse_id(toks[1]) if len(toks) > 1 else None
        if rid is None:
            return await say(message, embed=_erro(f"Informe o ID (001-999): `!recompensar {sub} 007`."))
        rec = await _obter(bot, message, rid)
        if rec is None:
            return await say(message, embed=_erro(f"Não existe a recompensa `{cod(rid)}`. Veja `!recompensar lista`."))
        if sub == "ver":
            feitos = await bot.base.recompensa_recebidos(rid)
            return await say(message, embed=_emb(f"🎁 Recompensa {cod(rid)} — {rec['nome']}", f"{resumo(rec)}\n\nJá receberam: **{len(feitos)}** jogador(es).",
                                                  rodape=f"Criada por {rec.get('criado_por') or '?'}"))
        if sub == "editar":
            def abrir(view):
                async def depois(interaction, nome, v):
                    if view.usado:
                        return await interaction.response.send_message("Este formulário já foi enviado.", ephemeral=True)
                    novo = await bot.base.recompensa_editar(rid, dict(nome=nome, **v))
                    if novo is None:
                        return await interaction.response.send_message("❌ Essa recompensa não existe mais.", ephemeral=True)
                    await view.encerrar()
                    await interaction.response.send_message(embed=_emb(f"✅ Recompensa {cod(rid)} atualizada", f"**{novo['nome']}**\n{resumo(novo)}\n\n"
                                                                       "-# Quem já recebeu continua marcado como recebido.", 0x2ECC71))
                return Formulario(f"Editar recompensa {cod(rid)}", depois, com_nome=True, atual=rec)
            return await _enviar_botao(message, say, f"✏️ Editar recompensa {cod(rid)}", f"**{rec['nome']}**\n{resumo(rec)}\n\nClique para editar.", abrir)
        return await message.reply(embed=_emb(f"🗑️ Apagar recompensa {cod(rid)}?", f"**{rec['nome']}**\n{resumo(rec)}\n\nIsso também apaga o histórico de quem recebeu.", 0xE67E22),
                                   view=ConfirmarRemocao(bot, message.author.id, rec), mention_author=False)

    rid = parse_id(sub)
    if rid is not None:                                   # !recompensar 007 @p1 @p2
        rec = await _obter(bot, message, rid)
        if rec is None:
            return await say(message, embed=_erro(f"Não existe a recompensa `{cod(rid)}`. Veja `!recompensar lista`."))
        uids = jogadores(resto)
        if not uids:
            return await say(message, embed=_erro(f"Marque os jogadores: `!recompensar {cod(rid)} @p1 @p2`."))
        if len(uids) > MAX_JOGADORES:
            return await say(message, embed=_erro(f"No máximo {MAX_JOGADORES} jogadores por vez."))
        ja = await bot.base.recompensa_recebidos(rid)
        pulados = [u for u in uids if str(u) in ja]
        novos = [u for u in uids if str(u) not in ja]
        aviso = f"\n⏭️ Já tinham recebido (pulados): {' '.join(f'<@{u}>' for u in pulados)}" if pulados else ""
        if not novos:
            return await say(message, embed=_emb(f"Recompensa {cod(rid)} — {rec['nome']}", "Todos os marcados já receberam esta recompensa." + aviso, 0xE67E22))

        async def marcar(uid):
            await bot.base.recompensa_marcar(rid, [uid])
        emb = await _executar(bot, message, novos, rec, f"🎁 {cod(rid)} · {rec['nome']} — {len(novos)} jogador(es)", marcar=marcar, auditoria_dm=auditoria_dm)
        if aviso:
            emb.description = (emb.description or "") + "\n" + aviso
        return await say(message, embed=emb)

    await say(message, embed=_emb("🎁 !recompensar", USO))
