"""!xpboost lista — boosts de XP em vigor, com botões para editar/remover (só quem abriu a lista, staff).

Mostra o boost do servidor, o boost por cargo (fixo no código: levels.BOOST_CARGOS) e os boosts dos jogadores, paginados.
Selecione um jogador no menu e use Editar (% e duração) ou Remover; o botão Servidor edita o boost de todos.
"""
import logging
import time

import discord

from ccpy import levels

log = logging.getLogger("ccpy.xpboost_lista")
POR_PAGINA = 8


def _prazo(ate):
    return f"⏳ <t:{int(ate)}:R>" if ate else "♾️ sem prazo"


class FormBoost(discord.ui.Modal):
    """Edita o boost de um jogador (uid) ou do servidor (uid=None). % 0 remove; duração vazia = sem prazo."""

    def __init__(self, view, uid, pct=0, ate=0):
        super().__init__(title="Boost do servidor" if uid is None else "Editar boost de XP", timeout=300)
        self.view, self.uid = view, uid
        restante = fmt_restante(ate)
        self.pct = discord.ui.TextInput(label="Boost em % (1 a 100; 0 remove)", default=str(pct), max_length=3, required=True)
        self.dur = discord.ui.TextInput(label="Duração (ex.: 30m, 2h, 7d) — vazio = sem prazo", default=restante or None,
                                        max_length=12, required=False)
        self.add_item(self.pct)
        self.add_item(self.dur)

    async def on_submit(self, interaction):
        txt = str(self.pct.value).strip()
        if not txt.isdigit() or not 0 <= int(txt) <= 100:
            return await interaction.response.send_message("❌ O boost vai de **0 a 100**.", ephemeral=True)
        ate = 0
        if str(self.dur.value or "").strip():
            seg = levels.parse_duracao(self.dur.value)
            if seg is None:
                return await interaction.response.send_message("❌ Duração inválida. Use `30m`, `2h`, `7d` ou `1d12h` (até 365 dias).", ephemeral=True)
            ate = int(time.time()) + seg
        pct, base = int(txt), self.view.bot.base
        if self.uid is None:
            await levels.set_server_boost(base, self.view.guild_id, pct, ate)
        else:
            await levels.set_user_boost(base, self.uid, pct, ate)
        await self.view.recarregar()
        await interaction.response.edit_message(embed=self.view.embed(), view=self.view)


def fmt_restante(ate):
    """Tempo que falta até `ate` no formato do campo de duração ('' se sem prazo/vencido)."""
    return levels.fmt_duracao(ate - time.time()) if ate and ate > time.time() else ""


class ListaBoosts(discord.ui.View):
    def __init__(self, bot, autor_id, guild):
        super().__init__(timeout=600)
        self.bot, self.autor_id, self.guild, self.guild_id = bot, autor_id, guild, guild.id
        self.itens, self.srv, self.pag, self.sel, self.msg = [], (0, 0), 0, None, None

    async def recarregar(self):
        self.itens = await levels.listar_boosts(self.bot.base)
        self.srv = await levels.get_server_boost(self.bot.base, self.guild_id, com_prazo=True)
        self.pag = min(self.pag, self._n() - 1)
        if self.sel not in {u for u, _, _ in self.itens}:
            self.sel = None
        self._montar()

    def _n(self):
        return max(1, -(-len(self.itens) // POR_PAGINA))

    def _fatia(self):
        return self.itens[self.pag * POR_PAGINA:(self.pag + 1) * POR_PAGINA]

    def _nome(self, uid):
        m = self.guild.get_member(int(uid))
        return (m.display_name if m else f"ID {uid}")[:80]

    def embed(self):
        spct, sate = self.srv
        cab = [f"🌐 **Servidor:** " + (f"+{spct}% · {_prazo(sate)}" if spct else "nenhum"),
               "🏅 **Cargos:** " + (", ".join(f"<@&{r}> +{v}%" for r, v in levels.BOOST_CARGOS.items()) or "nenhum")
               + " (fixo; soma com os outros)"]
        linhas = [f"<@{u}> — **+{p}%** · {_prazo(a)}" + (" 👈" if u == self.sel else "") for u, p, a in self._fatia()]
        desc = "\n".join(cab) + "\n\n" + ("\n".join(linhas) if linhas else "Nenhum jogador com boost próprio.")
        e = discord.Embed(title="🚀 Boosts de XP", description=desc, colour=discord.Colour(0xE67E22))
        e.set_footer(text=f"Página {self.pag + 1}/{self._n()} · {len(self.itens)} jogador(es) · escolha um jogador para editar ou remover")
        return e

    def _montar(self):
        self.clear_items()
        fatia = self._fatia()
        if fatia:
            sel = discord.ui.Select(placeholder="Escolha um jogador…", options=[
                discord.SelectOption(label=self._nome(u), value=str(u), description=f"+{p}% · " + (f"até {time.strftime('%d/%m %H:%M', time.localtime(a))}" if a else "sem prazo"),
                                     default=str(u) == str(self.sel)) for u, p, a in fatia])
            sel.callback = self._escolher
            self.add_item(sel)
        B = discord.ButtonStyle
        for rot, est, cb, dis in (("◀", B.secondary, self._ant, self.pag <= 0), ("▶", B.secondary, self._prox, self.pag >= self._n() - 1),
                                  ("✏️ Editar", B.primary, self._editar, self.sel is None), ("🗑️ Remover", B.danger, self._remover, self.sel is None),
                                  ("🌐 Servidor", B.success, self._servidor, False)):
            b = discord.ui.Button(label=rot, style=est, disabled=dis)
            b.callback = cb
            self.add_item(b)

    async def interaction_check(self, interaction):
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Só quem abriu esta lista pode mexer nela. Use `!xpboost lista`.", ephemeral=True)
            return False
        return True

    async def _atualizar(self, i):
        self._montar()
        await i.response.edit_message(embed=self.embed(), view=self)

    async def _escolher(self, i):
        self.sel = i.data["values"][0]
        await self._atualizar(i)

    async def _ant(self, i):
        self.pag, self.sel = max(0, self.pag - 1), None
        await self._atualizar(i)

    async def _prox(self, i):
        self.pag, self.sel = min(self._n() - 1, self.pag + 1), None
        await self._atualizar(i)

    async def _editar(self, i):
        d = next((x for x in self.itens if str(x[0]) == str(self.sel)), None)
        if d is None:
            return await i.response.send_message("Esse jogador não tem mais boost. Atualizando…", ephemeral=True)
        await i.response.send_modal(FormBoost(self, d[0], d[1], d[2]))

    async def _remover(self, i):
        await levels.set_user_boost(self.bot.base, self.sel, 0)
        self.sel = None
        await self.recarregar()
        await i.response.edit_message(embed=self.embed(), view=self)

    async def _servidor(self, i):
        await i.response.send_modal(FormBoost(self, None, *self.srv))

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.msg:
            try:
                await self.msg.edit(view=self)
            except Exception:
                pass


async def abrir(bot, message):
    v = ListaBoosts(bot, message.author.id, message.guild)
    await v.recarregar()
    v.msg = await message.reply(embed=v.embed(), view=v, mention_author=False)
