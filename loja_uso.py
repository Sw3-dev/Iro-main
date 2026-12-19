"""Uso dos itens da loja: $gastaritem nos comandos, !iteminfo e !devolveritem.

No comando (CC):  $gastaritem[900]     o jogador escolhe quanto gastar
                  $gastaritem[900;5]   no máximo 5 por vez
                  $qtdgasta            a quantidade escolhida (para calcular chakra, dano etc.)
Cada quantidade é 1 USO. A unidade sai do inventário quando os usos dela acabam (usos 0 = infinito).
Os usos já gastos da unidade atual ficam em leth_uses_<id>.
"""
import asyncio
import logging
import re
from datetime import datetime
from types import SimpleNamespace

import discord

import leth_shop as L
from ccpy.parser import Call, Text, walk
from ccpy.util import fmt

log = logging.getLogger("ccpy.loja_uso")

ESPERA = 60
MAX_POR_VEZ = 9999
CARGOS_ADM = {1529861401831805089, 1134285162738372731, 1134285163463983177}   # donos e ADM


def exigencia(cmd):
    """(id, máximo|None) do $gastaritem do comando, ou None. ValueError se estiver mal escrito."""
    achados = set()
    for n in walk(cmd.nodes):
        if not (isinstance(n, Call) and n.name == "gastaritem"):
            continue
        if not n.args or any(not isinstance(x, Text) for a in n.args for x in a):
            raise ValueError("$gastaritem precisa do ID escrito direto, ex.: $gastaritem[900]")
        args = ["".join(x.s for x in a).strip() for a in n.args]
        if not args[0].isdigit() or (len(args) > 1 and args[1] and not args[1].isdigit()):
            raise ValueError("$gastaritem[id] ou $gastaritem[id;máximo], só com números")
        achados.add((L.norm_id(args[0]), int(args[1]) if len(args) > 1 and args[1] else None))
    if len(achados) > 1:
        raise ValueError("só um item por comando no $gastaritem")
    return achados.pop() if achados else None


def estado(us, iid):
    """(unidades, usos já gastos da atual, usos disponíveis | None = infinito)."""
    unidades = int(L._saldo(us, f"leth_shop_{iid}"))
    usos = L.usos_de(iid)
    if usos == 0:
        return unidades, 0, None if unidades > 0 else 0
    parcial = min(int(L._saldo(us, f"leth_uses_{iid}")), usos - 1) if unidades > 0 else 0
    return unidades, parcial, unidades * usos - parcial


async def consumir(bot, uid, iid, qtd):
    """Gasta `qtd` usos. Chamar com a trava do jogador. Devolve as linhas que desfazem o gasto."""
    uid = str(uid)
    async with L._LOCK:
        await L._stock_rows(bot.base)
        if iid not in L.ESTOQUE:
            raise L.ErroLoja("Esse item não existe mais.")
        unidades, parcial, disponivel = estado(await bot.base.load_scope("user", uid), iid)
        if disponivel is not None and qtd > disponivel:
            raise L.ErroLoja(f"Você só tem **{disponivel}** uso(s) de {L.nome_item(iid)}.")
        if disponivel is None:
            return []
        usos = L.usos_de(iid)
        gastas, resto = divmod(parcial + qtd, usos)
        await L._gravar(bot.base, [("user", uid, f"leth_shop_{iid}", fmt(unidades - gastas)),
                                   ("user", uid, f"leth_uses_{iid}", fmt(resto))])
    return [("user", uid, f"leth_shop_{iid}", fmt(unidades)), ("user", uid, f"leth_uses_{iid}", fmt(parcial))]


# ------------------------------------------------------------------ confirmação do gasto
async def pedir_confirmacao(bot, cmd, env):
    """Chamado pelo bot.run_command antes de um comando com $gastaritem. Não gasta nada ainda."""
    try:
        iid, maximo = exigencia(cmd)
    except ValueError as e:
        return await env.channel.send(f"❌ Comando com erro: {e}")
    await L._stock_vars(bot.base)
    if iid not in L.ESTOQUE:
        return await env.channel.send(f"❌ O item `{iid}` usado neste comando não existe.")
    _, _, disponivel = estado(await bot.base.load_scope("user", env.author_id), iid)
    if disponivel == 0:
        return await env.channel.send(f"<@{env.author_id}> ❌ Você não tem **{L.nome_item(iid)}** (`{iid}`).",
                                      allowed_mentions=discord.AllowedMentions(users=False))
    view = ConfirmaGasto(bot, cmd, env, iid, maximo)
    tem = "usos infinitos" if disponivel is None else f"**{disponivel}** uso(s) disponível(is)"
    view.message = await env.channel.send(
        embed=L._embed("⚠️ Confirmar gasto", f"<@{env.author_id}>, este comando gasta **{L.nome_item(iid)}** (`{iid}`).\n"
                       f"Você tem {tem}.", rodape=f"Nada é gasto sem confirmar · expira em {ESPERA}s"), view=view)


class ConfirmaGasto(L._ViewDono):
    def __init__(self, bot, cmd, env, iid, maximo):
        super().__init__(int(env.author_id), timeout=ESPERA)
        self.bot, self.cmd, self.env, self.iid, self.maximo = bot, cmd, env, iid, maximo
        self.message, self.usado = None, False
        self.add_item(L._botao("Confirmar gasto", discord.ButtonStyle.green, self.confirmar, "✅"))
        self.add_item(L._botao("Cancelar", discord.ButtonStyle.grey, self.cancelar))

    async def confirmar(self, interaction):
        if self.usado:
            return await interaction.response.send_message("Esse gasto já foi resolvido.", ephemeral=True)
        await interaction.response.send_modal(ModalGasto(self))

    async def cancelar(self, interaction):
        if self.usado:
            return await interaction.response.defer()
        self.usado = True
        self.stop()
        await interaction.response.edit_message(embed=L._embed("Uso cancelado", "Nada foi gasto."), view=None)

    async def on_timeout(self):
        if not self.usado and self.message is not None:
            self.usado = True
            try:
                await self.message.edit(embed=L._embed("Tempo esgotado", "Nada foi gasto."), view=None)
            except discord.HTTPException:
                pass

    async def executar(self, qtd):
        """Gasta, roda o comando e edita a mensagem de confirmação. Se o comando parar, devolve."""
        bot, env, uid = self.bot, self.env, self.env.author_id
        async with bot.locks.setdefault(int(uid), asyncio.Lock()):
            desfazer = await consumir(bot, uid, self.iid, qtd)
            env.gasto, env.alvo = SimpleNamespace(iid=self.iid, qtd=qtd), self.message
            ok = await bot.run_command(self.cmd, env)
            if not ok and desfazer:
                try:
                    await L._gravar(bot.base, desfazer)
                except Exception:
                    log.error("uso: NÃO consegui devolver %s de <@%s>. Use !devolveritem.", self.iid, uid)
        nome = L.nome_item(self.iid)
        if env.alvo is not None:          # o comando não respondeu nada na própria mensagem
            env.alvo = None
            texto = f"{qtd}× {nome} gasto(s)." if ok else "O comando não foi executado. Nada foi gasto."
            await self.message.edit(embed=L._embed("✅ Gasto confirmado" if ok else "❌ Uso não realizado", texto), view=None)
        elif not ok:
            await env.channel.send(f"<@{uid}> o comando parou, então **nada foi gasto**.")
        if ok:
            await L._log(bot, codigo=L._codigo(), tipo="consumo", user_id=str(uid), staff_id=None, item_id=self.iid,
                         item_nome=nome, quantidade=qtd, valor_total=0, pago_sryo=0, pago_stoken=0,
                         estoque_antes=None, estoque_depois=None, obs=self.cmd.filename)


class ModalGasto(discord.ui.Modal):
    def __init__(self, pai):
        super().__init__(title="Quantos deseja consumir?", timeout=ESPERA)
        self.pai = pai
        limite = f" (máx. {pai.maximo})" if pai.maximo else ""
        self.campo = discord.ui.TextInput(label=f"Quantidade{limite}", default="1", min_length=1, max_length=4)
        self.add_item(self.campo)

    async def on_submit(self, interaction):
        p, txt = self.pai, (self.campo.value or "").strip()
        limite = p.maximo or MAX_POR_VEZ
        if not txt.isdigit() or not 1 <= int(txt) <= limite:
            return await interaction.response.send_message(
                f"❌ Informe um número de 1 a {limite}. Nada foi gasto.", ephemeral=True)
        if p.usado:
            return await interaction.response.send_message("Esse gasto já foi resolvido.", ephemeral=True)
        p.usado = True          # antes de qualquer await: clique repetido não gasta duas vezes
        await interaction.response.defer()
        try:
            await p.executar(int(txt))
        except L.ErroLoja as e:
            p.usado = False     # pode tentar outra quantidade
            return await interaction.followup.send(f"❌ {e} Nada foi gasto.", ephemeral=True)
        except Exception:
            log.exception("uso: falha ao consumir %s", p.iid)
            await interaction.followup.send("❌ Algo falhou. Confira seu `!inventario` e avise a staff se faltar item.", ephemeral=True)
        p.stop()


# ------------------------------------------------------------------ !iteminfo (só Loja de Ryo)
def embed_info(iid, autor=None):
    d = L.ESTOQUE[iid]
    q = int(d.get("quantidade", 0))
    usos = L.usos_de(iid)
    fim = d.get("disponivel_ate")
    if not fim:
        prazo = "Sem limite"
    elif L.expirado(iid):
        prazo = "Encerrado"
    else:
        prazo = f"<t:{int(datetime.fromisoformat(str(fim).replace('Z', '+00:00')).timestamp())}:R>"
    reqs = "\n".join(f"Level {v}+" if t == "level" else f"<@&{v}>" for t, v in L.ler_requisitos(d.get("requisitos")))
    listado = not L.oculto(iid) and L.preco(iid) > 0
    campos = [("Nome", L.nome_item(iid), True), ("Preço", f"{L.emo_ryo(getattr(autor, "id", None))} {L._n(L.preco(iid))} Ryo", True),
              ("Descrição", (d.get("descricao") or "Sem descrição.")[:1024], False),
              ("ID", f"`{iid}`", True), ("Usos por unidade", "Infinito" if usos == 0 else str(usos), True),
              ("Estoque restante", L._qtd_txt(q), True),
              ("Requisitos", reqs or "Nenhum", True), ("Disponibilidade", prazo, True),
              ("Na loja", "✅" if listado else "❌", True),
              ("Categoria", d.get("categoria") or "Outros", True)]
    e = L._embed(None, campos=campos)
    if d.get("imagem"):
        e.set_thumbnail(url=d["imagem"])
    if autor is not None:
        icone = getattr(getattr(autor, "display_avatar", None), "url", None)
        e.set_author(name=autor.display_name, icon_url=icone)
    return e


async def iteminfo(bot, message, args):
    if not args or not args[0].isdigit():
        return await L._say(message, "Uso: `!iteminfo 900`")
    await L._stock_vars(bot.base)
    iid = L.norm_id(args[0])
    if iid not in L.ESTOQUE or L.excluido(iid) or L.moeda(iid) != "ryo":
        return await L._say(message, f"❌ Não há item `{iid}` na Loja de Ryo.")
    await L._say(message, embed=embed_info(iid, message.author))


# ------------------------------------------------------------------ !devolveritem (só ADM)
def eh_adm(message, level_of):
    return level_of(message.author) >= 4 or any(r.id in CARGOS_ADM for r in getattr(message.author, "roles", ()))


async def devolveritem(bot, message, args, level_of):
    if not eh_adm(message, level_of):
        return await L._say(message, "Só ADM pode devolver itens.")
    uid, rest = L._alvo(args)
    nums = [a for a in rest if a.isdigit()]
    qtd = int(nums[1]) if len(nums) > 1 else 1
    if uid is None or not nums or qtd < 1:
        return await L._say(message, "Uso: `!devolveritem @jogador 900 [quantidade]` (não mexe no estoque da loja)")
    iid = L.norm_id(nums[0])
    async with bot.locks.setdefault(int(uid), asyncio.Lock()):
        async with L._LOCK:
            await L._stock_rows(bot.base)
            if iid not in L.ESTOQUE:
                return await L._say(message, f"❌ O item `{iid}` não existe.")
            us = await bot.base.load_scope("user", str(uid))
            total = int(L._saldo(us, f"leth_shop_{iid}")) + qtd
            await L._gravar(bot.base, [("user", str(uid), f"leth_shop_{iid}", fmt(total))])
    await L._log(bot, codigo=L._codigo(), tipo="devolucao", user_id=str(uid), staff_id=str(message.author.id), item_id=iid,
                 item_nome=L.nome_item(iid), quantidade=qtd, valor_total=0, pago_sryo=0, pago_stoken=0,
                 estoque_antes=None, estoque_depois=None, obs="devolvido por ADM")
    await L._say(message, f"✅ **{qtd}× {L.nome_item(iid)}** devolvido(s) a <@{uid}> (agora tem {total}).")
