"""Cadastro da loja pelo Discord: !additem, !edititem e !excluiritem (só staff).

O Discord só abre formulário (modal) a partir de um clique, então o comando responde com um botão.
IDs: Loja de Ryo começa em 900; loja de S-Ryo/S-Token continua a numeração atual. ID nunca é reaproveitado.
Excluir é uma marca no banco (coluna `excluido`): o item sai da loja, mas continua no inventário de quem comprou.
Precisa das colunas de schema_loja_admin.sql.
"""
import logging
import re

import discord

import leth_shop as L

log = logging.getLogger("ccpy.loja_admin")

COMANDOS = {"!additem", "!adicionaritem", "!edititem", "!editaritem", "!excluiritem", "!delitem"}
RYO_INICIO = 900
ESTOQUE_PADRAO = 99          # 80 a 99 = infinito (∞)
_ERRO_BANCO = "❌ Não consegui gravar. **Nada mudou.** Confira se o `schema_loja_admin.sql` foi rodado no Supabase."
_MOEDAS = {"sryo": "S-Ryo / S-Token", "ryo": "Ryo"}


def proximo_id(ids, moeda):
    """Próximo ID livre. `ids` inclui os excluídos, para nenhum número voltar a ser usado."""
    nums = [int(i) for i in ids if str(i).isdigit()]
    if moeda == "ryo":
        return str(max([n for n in nums if n >= RYO_INICIO], default=RYO_INICIO - 1) + 1)
    n = max([n for n in nums if n < RYO_INICIO], default=0) + 1
    if n >= RYO_INICIO:
        raise L.ErroLoja("Acabaram os IDs da loja de S-Ryo (a faixa 900+ é da Loja de Ryo).")
    return str(n).zfill(3)


def ativos():
    return [i for i in L.ESTOQUE if not L.excluido(i)]


def procurar(txt):
    """IDs que batem com um ID ou nome (sem ligar para acento/maiúscula). Só itens não excluídos."""
    txt = (txt or "").strip()
    if txt.isdigit():
        iid = L.norm_id(txt)
        return [iid] if iid in ativos() else []
    alvo = L._sem_acento(txt)
    return sorted(i for i in ativos()
                  if alvo in (L._sem_acento(L.nome_item(i)), L._sem_acento(str(L.ESTOQUE[i]["nome"]))))


def validar(d):
    """Limpa os campos do formulário. Levanta ErroLoja com o motivo."""
    nome = " ".join(str(d.get("nome") or "").split())
    cat = " ".join(str(d.get("categoria") or "").split())
    desc = str(d.get("descricao") or "").strip()
    valor = str(d.get("valor") or "").strip()
    if not nome or "|" in nome or "`" in nome or "@" in nome:
        raise L.ErroLoja("Nome inválido (não use `|`, crase ou @).")
    if nome.isdigit():
        raise L.ErroLoja("O nome não pode ser só números (seria confundido com um ID).")
    if not re.fullmatch(r"\d{1,3}(\.\d{3})+|\d{1,9}", valor):
        raise L.ErroLoja("Valor precisa ser um número inteiro (ex.: `500` ou `1.500`). Use `0` para não vender.")
    if not cat:
        raise L.ErroLoja("Informe a categoria.")
    return {"nome": nome, "descricao": desc, "categoria": cat, "valor": int(valor.replace(".", ""))}


def _repetido(nome, ignorar=None):
    return next((i for i in procurar(nome) if i != ignorar), None)


async def criar(bot, dados, moeda, staff, quantidade=ESTOQUE_PADRAO):
    d = validar(dados)
    if moeda not in _MOEDAS:
        raise L.ErroLoja("Escolha o tipo de moeda.")
    async with L._LOCK:
        rows = await L._stock_rows(bot.base)
        outro = _repetido(d["nome"])
        if outro:
            raise L.ErroLoja(f"Já existe um item com esse nome (`{outro}`).")
        iid = proximo_id(set(rows) | set(L.ESTOQUE), moeda)
        await bot.base.stock_upsert([{
            "item_id": iid, **d, "moeda": moeda, "quantidade": quantidade, "ativo": d["valor"] > 0,
            "vendidos": 0, "entregues": 0, "editado": True, "excluido": False,
            "atualizado_em": L._agora(), "atualizado_por": str(staff)}])
        await L._stock_rows(bot.base)
    await _historico(bot, iid, d["nome"], "criado", staff)
    return iid


async def editar(bot, iid, dados, staff):
    d = validar(dados)
    async with L._LOCK:
        await L._stock_rows(bot.base)
        if iid not in ativos():
            raise L.ErroLoja("Esse item não existe mais.")
        outro = _repetido(d["nome"], ignorar=iid)
        if outro:
            raise L.ErroLoja(f"Já existe um item com esse nome (`{outro}`).")
        await bot.base.stock_update(iid, {**d, "ativo": d["valor"] > 0, "editado": True,
                                          "atualizado_em": L._agora(), "atualizado_por": str(staff)})
        await L._stock_rows(bot.base)
    await _historico(bot, iid, d["nome"], "editado", staff)


async def excluir(bot, iid, staff):
    async with L._LOCK:
        await L._stock_rows(bot.base)
        if iid not in ativos():
            raise L.ErroLoja("Esse item não existe mais.")
        nome = L.nome_item(iid)
        await bot.base.stock_update(iid, {"excluido": True, "ativo": False,
                                          "atualizado_em": L._agora(), "atualizado_por": str(staff)})
        await L._stock_rows(bot.base)
    await _historico(bot, iid, nome, "excluído", staff)
    return nome


async def _historico(bot, iid, nome, acao, staff):
    await L._log(bot, codigo=L._codigo(), tipo="catalogo", user_id=None, staff_id=str(staff), item_id=iid,
                 item_nome=nome, quantidade=0, valor_total=0, pago_sryo=0, pago_stoken=0,
                 estoque_antes=None, estoque_depois=None, obs=acao)


# ------------------------------------------------------------------ interface
class FormItem(discord.ui.Modal):
    """iid=None cria (com escolha da moeda); com iid edita (a moeda não muda, porque o ID depende dela)."""

    def __init__(self, bot, dono, iid=None, dados=None, moeda=None, quantidade=ESTOQUE_PADRAO):
        super().__init__(title=f"Editar item {iid}" if iid else "Novo item da loja", timeout=600)
        self.bot, self.dono, self.iid, self.quantidade = bot, dono, iid, quantidade
        d = dados or {}

        def texto(label, chave, maximo, **kw):
            campo = discord.ui.TextInput(label=label, default=str(d.get(chave) or "")[:maximo] or None,
                                         max_length=maximo, **kw)
            self.add_item(campo)
            return campo

        self.nome = texto("Nome", "nome", 60)
        self.descricao = texto("Descrição", "descricao", 500, style=discord.TextStyle.paragraph, required=False)
        self.valor = texto("Valor", "valor", 11, placeholder="500")
        self.moeda = None
        if not iid:
            self.moeda = discord.ui.Select(options=[
                discord.SelectOption(label=rotulo, value=v, default=v == moeda) for v, rotulo in _MOEDAS.items()])
            self.add_item(discord.ui.Label(text="Tipo de Moeda", component=self.moeda))
        self.categoria = texto("Categoria do Item", "categoria", 50, placeholder="Ex.: Taijutsu, Upgrades, Armas Ninjas")

    async def on_submit(self, interaction):
        dados = {"nome": self.nome.value, "descricao": self.descricao.value,
                 "valor": self.valor.value, "categoria": self.categoria.value}
        moeda = self.moeda.values[0] if self.moeda and self.moeda.values else None
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if self.iid:
                await editar(self.bot, self.iid, dados, self.dono)
                iid = self.iid
            else:
                iid = await criar(self.bot, dados, moeda, self.dono, self.quantidade)
        except Exception as ex:
            if not isinstance(ex, L.ErroLoja):
                log.exception("loja_admin: falha ao gravar item")
            motivo = f"❌ {ex}" if isinstance(ex, L.ErroLoja) else _ERRO_BANCO
            view = BotaoForm(self.bot, self.dono, "Corrigir", self.iid, dados, moeda, self.quantidade)
            return await interaction.followup.send(motivo, view=view, ephemeral=True)
        await interaction.followup.send(
            f"✅ `{iid}` **{L.nome_item(iid)}** {'atualizado' if self.iid else 'criado'} · "
            f"{L._n(L.preco(iid))} {_MOEDAS[L.moeda(iid)]}", ephemeral=True)


class BotaoForm(L._ViewDono):
    def __init__(self, bot, dono, rotulo, iid=None, dados=None, moeda=None, quantidade=ESTOQUE_PADRAO):
        super().__init__(dono, timeout=600)
        self.args = (bot, dono, iid, dados, moeda, quantidade)
        self.add_item(L._botao(rotulo, discord.ButtonStyle.green, self.abrir, "📝"))

    async def abrir(self, interaction):
        await interaction.response.send_modal(FormItem(*self.args))


class ConfirmaExclusao(L._ViewDono):
    def __init__(self, bot, dono, iid):
        super().__init__(dono, timeout=120)
        self.bot, self.iid = bot, iid
        self.add_item(L._botao("Excluir", discord.ButtonStyle.red, self.sim, "🗑️"))
        self.add_item(L._botao("Cancelar", discord.ButtonStyle.grey, self.nao))

    async def sim(self, interaction):
        await interaction.response.defer()
        self.stop()
        try:
            nome = await excluir(self.bot, self.iid, self.dono)
            texto = f"🗑️ `{self.iid}` **{nome}** saiu da loja."
        except L.ErroLoja as e:
            texto = f"❌ {e}"
        except Exception:
            log.exception("loja_admin: falha ao excluir")
            texto = _ERRO_BANCO
        await interaction.edit_original_response(content=texto, view=None)

    async def nao(self, interaction):
        self.stop()
        await interaction.response.edit_message(content="Exclusão cancelada.", view=None)


async def handle(bot, message, cmd, args):
    """Chamado por leth_shop.handle, que já conferiu se é staff."""
    dono = message.author.id
    if cmd in ("!additem", "!adicionaritem"):
        qtd = int(args[0]) if args and args[0].isdigit() else ESTOQUE_PADRAO
        return await L._say(message, f"Novo item · estoque inicial **{L._qtd_txt(qtd)}**",
                            view=BotaoForm(bot, dono, "Abrir formulário", quantidade=qtd))
    if not args:
        return await L._say(message, f"Uso: `{cmd} <ID ou nome do item>`")
    await L._stock_vars(bot.base)
    achados = procurar(" ".join(args))
    if not achados:
        return await L._say(message, "❌ Não achei esse item. Use o ID que aparece no `!shop` ou o nome completo.")
    if len(achados) > 1:
        lista = ", ".join(f"`{i}`" for i in achados)
        return await L._say(message, f"Há mais de um item com esse nome ({lista}). Repita o comando usando o ID.")
    iid = achados[0]
    if cmd in ("!excluiritem", "!delitem"):
        return await L._say(message, f"Excluir `{iid}` **{L.nome_item(iid)}** da loja?",
                            view=ConfirmaExclusao(bot, dono, iid))
    item = L.ESTOQUE[iid]
    dados = {"nome": L.nome_item(iid), "descricao": item.get("descricao") or "", "valor": L.preco(iid),
             "categoria": L.categoria_atual(iid)}
    await L._say(message, f"Editar `{iid}` **{L.nome_item(iid)}**",
                 view=BotaoForm(bot, dono, "Editar no formulário", iid, dados))
