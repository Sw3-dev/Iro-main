"""Cadastro da loja pelo Discord: !additem, !edititem e !excluiritem (só staff).

O Discord só abre formulário (modal) a partir de um clique, então o comando responde com um botão.
IDs: Loja de Ryo começa em 900; loja de S-Ryo/S-Token continua a numeração atual. ID nunca é reaproveitado.
Excluir é uma marca no banco (coluna `excluido`): o item sai da loja, mas continua no inventário de quem comprou.
Precisa das colunas de schema_loja_admin.sql e schema_loja_v2.sql.

Básico: nome, descrição, valor, moeda, categoria. Avançado (só Ryo, 2 etapas): + imagem, ID, usos, requisitos,
disponibilidade e estoque inicial.
"""
import logging
import re
from datetime import datetime, timedelta, timezone

import discord

import leth_shop as L

log = logging.getLogger("ccpy.loja_admin")

COMANDOS = {"!additem", "!adicionaritem", "!edititem", "!editaritem", "!excluiritem", "!delitem"}
RYO_INICIO = 900
ESTOQUE_PADRAO = 99          # 80 a 99 = infinito (∞)
_ERRO_BANCO = "❌ Não consegui gravar. **Nada mudou.** Confira se o `schema_loja_admin.sql` e o `schema_loja_v2.sql` foram rodados no Supabase."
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


def ler_usos(txt):
    t = str(txt or "").strip().lower()
    if t in ("infinito", "∞", "inf"):
        return 0
    if not t.isdigit() or not 1 <= int(t) <= 1_000_000:
        raise L.ErroLoja("Usos: um número de 1 em diante, ou `infinito`.")
    return int(t)


def ler_requisitos(txt):
    """'level 10, 123456789012345678' -> 'level:10,cargo:123456789012345678'. Identifica o tipo sozinho."""
    t = str(txt or "").strip().lower()
    if t in ("", "nenhum", "-"):
        return ""
    achados = []

    def pega(m):
        if m.group("lv") or m.group("n"):
            achados.append(f"level:{int(m.group('lv') or m.group('n'))}")
        else:
            achados.append(f"cargo:{m.group('c')}")
        return " "
    resto = re.sub(r"(?:level|lvl|n[ií]vel)\s*:?\s*(?P<lv>\d{1,3})\b|<@&(?P<c>\d{15,21})>|\b(?P<n>\d{1,3})\b", pega, t)
    resto = re.sub(r"\b\d{15,21}\b", lambda m: achados.append(f"cargo:{m.group(0)}") or " ", resto)
    if re.sub(r"\b(e|cargo)\b|[\s,;+:]", "", resto):
        raise L.ErroLoja("Requisitos: use `level 10` e/ou IDs de cargo, separados por vírgula.")
    return ",".join(dict.fromkeys(achados))


def ler_prazo(txt):
    """'manter' -> False (não mexe) · 'infinito'/vazio -> None · '30m', '12h', '7d' -> data final."""
    t = str(txt or "").strip().lower()
    if t == "manter":
        return False
    if t in ("", "infinito", "∞", "inf"):
        return None
    m = re.fullmatch(r"(\d{1,4})\s*([mhd])", t)
    if not m or int(m.group(1)) < 1:
        raise L.ErroLoja("Disponibilidade: `30m`, `12h`, `7d` ou `infinito`.")
    unidade = {"m": "minutes", "h": "hours", "d": "days"}[m.group(2)]
    return (datetime.now(timezone.utc) + timedelta(**{unidade: int(m.group(1))})).isoformat()


def validar_avancado(d):
    """Campos extras do formulário avançado, já no formato das colunas."""
    img = str(d.get("imagem") or "").strip()
    if img and not re.fullmatch(r"https?://[^\s<>]+\.[^\s<>]+", img):
        raise L.ErroLoja("Imagem: use um link começando com http:// ou https:// (ou deixe vazio).")
    out = {"imagem": img or None, "usos": ler_usos(d.get("usos")),
           "requisitos": ler_requisitos(d.get("requisitos")) or None}
    prazo = ler_prazo(d.get("prazo"))
    if prazo is not False:
        out["disponivel_ate"] = prazo
    return out


def ler_id(txt):
    t = str(txt or "").strip()
    if not t:
        return None
    if not t.isdigit() or not RYO_INICIO <= int(t) <= 999_999:
        raise L.ErroLoja(f"ID da Loja de Ryo: número de {RYO_INICIO} a 999999.")
    return str(int(t))


def ultimo_id(rows):
    """Último ID criado na Loja de Ryo (pela data de criação; sem data, o maior)."""
    ids = [i for i, r in rows.items() if L._moeda_row(r) == "ryo" and i.isdigit()]
    return max(ids, key=lambda i: (str(rows[i].get("created_at") or ""), int(i)), default=None)


async def criar(bot, dados, moeda, staff, quantidade=ESTOQUE_PADRAO, avancado=False):
    d = validar(dados)
    novo_id = None
    if avancado:
        moeda = "ryo"
        d.update(validar_avancado(dados))
        novo_id = ler_id(dados.get("id"))
        estoque = str(dados.get("estoque") or "").strip()
        if estoque and not estoque.isdigit():
            raise L.ErroLoja("Estoque: um número, ou vazio para infinito.")
        quantidade = int(estoque) if estoque else ESTOQUE_PADRAO
    if moeda not in _MOEDAS:
        raise L.ErroLoja("Escolha o tipo de moeda.")
    async with L._LOCK:
        rows = await L._stock_rows(bot.base)
        outro = _repetido(d["nome"])
        if outro:
            raise L.ErroLoja(f"Já existe um item com esse nome (`{outro}`).")
        if novo_id and (novo_id in rows or novo_id in L.ESTOQUE):
            raise L.ErroLoja(f"O ID `{novo_id}` já está em uso. Último criado: `{ultimo_id(rows)}`.")
        iid = novo_id or proximo_id(set(rows) | set(L.ESTOQUE), moeda)
        await bot.base.stock_upsert([{
            "item_id": iid, **d, "moeda": moeda, "quantidade": quantidade, "ativo": d["valor"] > 0,
            "vendidos": 0, "entregues": 0, "editado": True, "excluido": False,
            "atualizado_em": L._agora(), "atualizado_por": str(staff)}])
        await L._stock_rows(bot.base)
    await _historico(bot, iid, d["nome"], "criado", staff)
    return iid


async def editar(bot, iid, dados, staff, avancado=False):
    """Não toca em estoque, vendas nem usos gastos. Devolve o ID final."""
    d = validar(dados)
    novo_id = None
    if avancado:
        d.update(validar_avancado(dados))
        novo_id = ler_id(dados.get("id"))
    async with L._LOCK:
        rows = await L._stock_rows(bot.base)
        if iid not in ativos():
            raise L.ErroLoja("Esse item não existe mais.")
        outro = _repetido(d["nome"], ignorar=iid)
        if outro:
            raise L.ErroLoja(f"Já existe um item com esse nome (`{outro}`).")
        if avancado and L.moeda(iid) != "ryo":
            raise L.ErroLoja("O formulário avançado é só da Loja de Ryo.")
        if novo_id == iid:
            novo_id = None
        if novo_id and (novo_id in rows or novo_id in L.ESTOQUE):
            raise L.ErroLoja(f"O ID `{novo_id}` já está em uso. Último criado: `{ultimo_id(rows)}`.")
        await bot.base.stock_update(iid, {**d, "ativo": d["valor"] > 0, "editado": True,
                                          "atualizado_em": L._agora(), "atualizado_por": str(staff)})
        if novo_id:
            try:
                await bot.base.trocar_id_item(iid, novo_id)
            except Exception:
                log.exception("loja_admin: falha ao trocar o ID %s -> %s", iid, novo_id)
                raise L.ErroLoja(f"Os campos foram salvos, mas o ID continua `{iid}` (rodou o `schema_loja_v2.sql`?).")
        await L._stock_rows(bot.base)
    antigo, iid = iid, novo_id or iid
    await _historico(bot, iid, d["nome"], f"editado (ID era {antigo})" if novo_id else "editado", staff)
    return iid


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


def _campo(modal, label, chave, dados, maximo, **kw):
    campo = discord.ui.TextInput(label=label, default=str(dados.get(chave) or "")[:maximo] or None,
                                 max_length=maximo, **kw)
    modal.add_item(campo)
    return chave, campo


class FormAvancado1(discord.ui.Modal):
    def __init__(self, bot, dono, iid=None, dados=None, ultimo=None):
        super().__init__(title="Avançado 1/2" + (f" · item {iid}" if iid else " · novo"), timeout=600)
        self.bot, self.dono, self.iid, self.ultimo = bot, dono, iid, ultimo
        self.dados = d = dict(dados or {})
        self.campos = [
            _campo(self, "Nome", "nome", d, 60),
            _campo(self, "Descrição", "descricao", d, 500, style=discord.TextStyle.paragraph, required=False),
            _campo(self, "Valor (Ryo)", "valor", d, 11),
            _campo(self, "Categoria do Item", "categoria", d, 50),
            _campo(self, "URL da imagem (vazio = sem imagem)", "imagem", d, 500, required=False)]

    async def on_submit(self, interaction):
        self.dados.update({k: c.value for k, c in self.campos})
        view = BotaoEtapa2(self.bot, self.dono, self.iid, self.dados, self.ultimo)
        await interaction.response.send_message("Falta a 2ª etapa. Nada foi salvo ainda.", view=view, ephemeral=True)


class FormAvancado2(discord.ui.Modal):
    def __init__(self, bot, dono, iid=None, dados=None, ultimo=None):
        super().__init__(title="Avançado 2/2", timeout=600)
        self.bot, self.dono, self.iid, self.ultimo = bot, dono, iid, ultimo
        self.dados = d = dict(dados or {})
        self.campos = [
            _campo(self, "ID do item" if iid else "ID (vazio = automático)", "id", d, 6, required=False,
                   placeholder=f"Último criado: {ultimo or 'nenhum'}"),
            _campo(self, "Quantidade de usos (ou infinito)", "usos", d, 8, placeholder="1"),
            _campo(self, "Requisitos (level e/ou IDs de cargo)", "requisitos", d, 200, required=False,
                   placeholder="level 10, 123456789012345678"),
            _campo(self, "Disponível por (30m, 12h, 7d, infinito)", "prazo", d, 10, required=False)]
        if not iid:
            self.campos.append(_campo(self, "Estoque (vazio = ∞; 80 a 99 também)", "estoque", d, 6, required=False))

    async def on_submit(self, interaction):
        self.dados.update({k: c.value for k, c in self.campos})
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if self.iid:
                iid = await editar(self.bot, self.iid, self.dados, self.dono, avancado=True)
            else:
                iid = await criar(self.bot, self.dados, "ryo", self.dono, avancado=True)
        except Exception as ex:
            if not isinstance(ex, L.ErroLoja):
                log.exception("loja_admin: falha no formulário avançado")
            motivo = f"❌ {ex}" if isinstance(ex, L.ErroLoja) else _ERRO_BANCO
            view = BotaoEtapa2(self.bot, self.dono, self.iid, self.dados, self.ultimo, corrigir=True)
            return await interaction.followup.send(motivo, view=view, ephemeral=True)
        aviso = (f"\n⚠️ O ID mudou de `{self.iid}`: atualize os comandos com `$gastaritem[{self.iid}]`."
                 if self.iid and iid != self.iid else "")
        await interaction.followup.send(f"✅ `{iid}` **{L.nome_item(iid)}** salvo. Veja com `!iteminfo {iid}`.{aviso}",
                                        ephemeral=True)


class BotaoEtapa2(L._ViewDono):
    def __init__(self, bot, dono, iid, dados, ultimo, corrigir=False):
        super().__init__(dono, timeout=600)
        self.args = (bot, dono, iid, dados, ultimo)
        self.add_item(L._botao("Continuar (2/2)", discord.ButtonStyle.green, self.etapa2, "➡️"))
        if corrigir:
            self.add_item(L._botao("Voltar à etapa 1", discord.ButtonStyle.grey, self.etapa1))

    async def etapa2(self, interaction):
        await interaction.response.send_modal(FormAvancado2(*self.args))

    async def etapa1(self, interaction):
        await interaction.response.send_modal(FormAvancado1(*self.args))


class EscolhaForm(L._ViewDono):
    """Botões Básico / Avançado."""

    def __init__(self, bot, dono, basico, avancado=None):
        super().__init__(dono, timeout=600)
        self.basico, self.avancado = basico, avancado
        self.add_item(L._botao("Básico", discord.ButtonStyle.green, self.abrir_basico, "📝"))
        if avancado:
            self.add_item(L._botao("Avançado (Ryo)", discord.ButtonStyle.blurple, self.abrir_avancado, "⚙️"))

    async def abrir_basico(self, interaction):
        await interaction.response.send_modal(self.basico())

    async def abrir_avancado(self, interaction):
        await interaction.response.send_modal(self.avancado())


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
        ultimo = ultimo_id(await L._stock_rows(bot.base))
        view = EscolhaForm(bot, dono, lambda: FormItem(bot, dono, quantidade=qtd),
                           lambda: FormAvancado1(bot, dono, dados={"usos": "1", "prazo": "infinito"}, ultimo=ultimo))
        return await L._say(message, f"Novo item · último ID da Loja de Ryo: `{ultimo or 'nenhum'}`", view=view)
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
    avancado = None
    if L.moeda(iid) == "ryo":
        ultimo = ultimo_id(await L._stock_rows(bot.base))
        reqs = ", ".join(f"level {v}" if t == "level" else str(v) for t, v in L.ler_requisitos(item.get("requisitos")))
        cheio = dict(dados, id=iid, imagem=item.get("imagem") or "", requisitos=reqs,
                     usos=L.usos_de(iid) or "infinito",
                     prazo="manter" if item.get("disponivel_ate") else "infinito")
        avancado = lambda: FormAvancado1(bot, dono, iid, cheio, ultimo)
    await L._say(message, f"Editar `{iid}` **{L.nome_item(iid)}**",
                 view=EscolhaForm(bot, dono, lambda: FormItem(bot, dono, iid, dados), avancado))
