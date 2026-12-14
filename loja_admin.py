"""Cadastro da loja pelo Discord: !additem, !edititem e !excluiritem (só staff).

O Discord só abre formulário (modal) a partir de um clique, então o comando responde com um botão.
IDs: Loja de Ryo começa em 900; loja de S-Ryo/S-Token continua a numeração atual. ID nunca é reaproveitado.
Excluir é uma marca no banco (coluna `excluido`): o item sai da loja, mas continua no inventário de quem comprou.
Precisa das colunas de schema_loja_admin.sql e schema_loja_v2.sql.

Básico: nome, descrição, valor, moeda, categoria. Avançado (só Ryo): só ID, usos, requisitos, disponibilidade
e imagem. Na edição salva direto; na criação, a 2ª etapa pede nome, descrição, valor, categoria e estoque.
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


_INFINITO = ("infinito", "∞", "inf", "ilimitado")
_NADA = ("", "nenhum", "nenhuma", "nada", "sem", "-", "não", "nao")


def ler_usos(txt):
    t = str(txt or "").strip().lower()
    if t in _INFINITO:
        return 0
    if not t.isdigit() or not 1 <= int(t) <= 1_000_000:
        raise L.ErroLoja("Usos: um número de 1 em diante, ou `infinito`.")
    return int(t)


def ler_requisitos(txt):
    """'level 10, 123456789012345678' -> 'level:10,cargo:123456789012345678'. Identifica o tipo sozinho."""
    t = str(txt or "").strip().lower()
    if t in _NADA:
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
        raise L.ErroLoja("Requisitos: use `level 10` e/ou IDs de cargo, separados por vírgula (ou `nada`).")
    return ",".join(dict.fromkeys(achados))


def descrever_requisitos(codigo):
    """'level:10,cargo:123' -> 'Level 10 + cargo <@&123>' (o que o bot identificou)."""
    partes = [f"Level {v}" if t == "level" else f"cargo <@&{v}>" for t, v in L.ler_requisitos(codigo)]
    return " + ".join(partes) or "nenhum"


def cargos_inexistentes(guild, codigo):
    """IDs de cargo que não existem neste servidor (sem servidor, não dá para conferir)."""
    if guild is None:
        return []
    return [str(v) for t, v in L.ler_requisitos(codigo) if t == "cargo" and guild.get_role(v) is None]


def ler_prazo(txt):
    """'manter' -> False (não mexe) · 'infinito'/vazio -> None · '30m', '12h', '7d' -> data final."""
    t = str(txt or "").strip().lower()
    if t == "manter":
        return False
    if t in ("",) + _INFINITO:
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
        view = None
        if L.moeda(iid) == "ryo":                # propriedades avançadas ficam a um clique
            ultimo = ultimo_id(await L._stock_rows(self.bot.base))
            props = dados_avancados(iid)
            view = EscolhaForm(self.bot, self.dono, None, lambda: FormAvancado1(self.bot, self.dono, iid, props, ultimo))
        await interaction.followup.send(
            f"✅ `{iid}` **{L.nome_item(iid)}** {'atualizado' if self.iid else 'criado'} · "
            f"{L._n(L.preco(iid))} {_MOEDAS[L.moeda(iid)]}", view=view or discord.utils.MISSING, ephemeral=True)


class BotaoForm(L._ViewDono):
    def __init__(self, bot, dono, rotulo, iid=None, dados=None, moeda=None, quantidade=ESTOQUE_PADRAO):
        super().__init__(dono, timeout=600)
        self.args = (bot, dono, iid, dados, moeda, quantidade)
        self.add_item(L._botao(rotulo, discord.ButtonStyle.green, self.abrir, "📝"))

    async def abrir(self, interaction):
        await interaction.response.send_modal(FormItem(*self.args))


def _campo(modal, label, chave, dados, maximo, ajuda=None, **kw):
    """Campo do formulário. Com `ajuda`, a explicação aparece logo abaixo do título (até 100 caracteres)."""
    default = str(dados.get(chave) or "")[:maximo] or None
    if ajuda is None:
        campo = discord.ui.TextInput(label=label, default=default, max_length=maximo, **kw)
        modal.add_item(campo)
    else:
        campo = discord.ui.TextInput(default=default, max_length=maximo, **kw)
        modal.add_item(discord.ui.Label(text=label, description=ajuda[:100], component=campo))
    return chave, campo


AJUDA = {
    "imagem": "Link http(s) da thumbnail (miniatura no canto da ficha do !iteminfo). Vazio = sem imagem.",
    "id": "Vazio = automático. Se o ID já estiver em uso, o bot avisa. Último criado: {ultimo}.",
    "id_edicao": "Troque para mudar o ID. Se já estiver em uso, o bot avisa. Último criado: {ultimo}.",
    "usos": "Quantas vezes cada unidade pode ser usada: um número (ex.: 3) ou Infinito.",
    "requisitos": "Level (ex.: level 10), IDs de cargo, os dois ou nada. O bot identifica o tipo sozinho.",
    "prazo": "Tempo à venda na loja: 30m, 12h, 7d ou Infinito.",
    "prazo_edicao": "Tempo à venda: 30m, 12h, 7d, Infinito, ou manter (não mexe no prazo atual).",
    "estoque": "Unidades à venda. Vazio = infinito (80 a 99 também contam como infinito).",
}


class FormAvancado1(discord.ui.Modal):
    """Só as propriedades avançadas: ID, usos, requisitos, disponibilidade e imagem.

    Editando, salva direto (nome, valor e categoria ficam como estão). Criando, é a etapa 1 de 2."""

    def __init__(self, bot, dono, iid=None, dados=None, ultimo=None):
        super().__init__(title=f"Avançado · item {iid}" if iid else "Avançado 1/2 · propriedades", timeout=600)
        self.bot, self.dono, self.iid, self.ultimo = bot, dono, iid, ultimo
        self.dados = d = dict(dados or {})
        ult = ultimo or "nenhum"
        self.campos = [
            _campo(self, "ID do item", "id", d, 6, AJUDA["id_edicao" if iid else "id"].format(ultimo=ult),
                   required=False, placeholder=f"Último criado: {ult}"),
            _campo(self, "Quantidade de usos", "usos", d, 9, AJUDA["usos"], placeholder="3 ou Infinito"),
            _campo(self, "Requisitos", "requisitos", d, 200, AJUDA["requisitos"], required=False,
                   placeholder="level 10, 123456789012345678 (ou nada)"),
            _campo(self, "Disponibilidade na loja", "prazo", d, 10, AJUDA["prazo_edicao" if iid else "prazo"],
                   required=False, placeholder="7d ou Infinito"),
            _campo(self, "Imagem / thumbnail (URL)", "imagem", d, 500, AJUDA["imagem"], required=False,
                   placeholder="https://...")]

    async def on_submit(self, interaction):
        self.dados.update({k: c.value for k, c in self.campos})
        if self.iid:
            return await _salvar_avancado(self, interaction)
        try:                                   # confere já, para não descobrir o erro só na etapa 2
            validar_avancado(self.dados)
            ler_id(self.dados.get("id"))
            _checar_cargos(interaction.guild, self.dados)
        except L.ErroLoja as ex:
            view = BotaoEtapa2(self.bot, self.dono, None, self.dados, self.ultimo, so_etapa1=True)
            return await interaction.response.send_message(f"❌ {ex}", view=view, ephemeral=True)
        view = BotaoEtapa2(self.bot, self.dono, None, self.dados, self.ultimo)
        await interaction.response.send_message(
            "Propriedades conferidas. Falta a 2ª etapa (nome, valor, categoria e estoque). Nada foi salvo ainda.",
            view=view, ephemeral=True)


class FormAvancado2(discord.ui.Modal):
    """Etapa 2 da criação: os dados que todo item precisa."""

    def __init__(self, bot, dono, iid=None, dados=None, ultimo=None):
        super().__init__(title="Avançado 2/2 · dados do item", timeout=600)
        self.bot, self.dono, self.iid, self.ultimo = bot, dono, None, ultimo
        self.dados = d = dict(dados or {})
        self.campos = [
            _campo(self, "Nome", "nome", d, 60),
            _campo(self, "Descrição", "descricao", d, 500, style=discord.TextStyle.paragraph, required=False),
            _campo(self, "Valor (Ryo)", "valor", d, 11, placeholder="500"),
            _campo(self, "Categoria do Item", "categoria", d, 50, placeholder="Ex.: Taijutsu, Upgrades, Armas Ninjas"),
            _campo(self, "Estoque inicial", "estoque", d, 6, AJUDA["estoque"], required=False)]

    async def on_submit(self, interaction):
        self.dados.update({k: c.value for k, c in self.campos})
        await _salvar_avancado(self, interaction)


def _checar_cargos(guild, dados):
    faltando = cargos_inexistentes(guild, ler_requisitos(dados.get("requisitos")))
    if faltando:
        raise L.ErroLoja("Requisitos: não achei neste servidor o(s) cargo(s) "
                         + ", ".join(f"`{c}`" for c in faltando) + ".")


def dados_basicos(iid):
    item = L.ESTOQUE[iid]
    return {"nome": L.nome_item(iid), "descricao": item.get("descricao") or "", "valor": str(L.preco(iid)),
            "categoria": L.categoria_atual(iid)}


def dados_avancados(iid):
    """Valores atuais das propriedades avançadas, no formato do formulário."""
    item = L.ESTOQUE[iid]
    reqs = ", ".join(f"level {v}" if t == "level" else str(v) for t, v in L.ler_requisitos(item.get("requisitos")))
    return {"id": iid, "imagem": item.get("imagem") or "", "requisitos": reqs,
            "usos": L.usos_de(iid) or "Infinito", "prazo": "manter" if item.get("disponivel_ate") else "Infinito"}


async def _salvar_avancado(form, interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        _checar_cargos(interaction.guild, form.dados)
        if form.iid:
            if form.iid not in ativos():
                raise L.ErroLoja("Esse item não existe mais.")
            dados = {**form.dados, **dados_basicos(form.iid)}     # o básico fica como está agora
            iid = await editar(form.bot, form.iid, dados, form.dono, avancado=True)
        else:
            iid = await criar(form.bot, form.dados, "ryo", form.dono, avancado=True)
    except Exception as ex:
        if not isinstance(ex, L.ErroLoja):
            log.exception("loja_admin: falha no formulário avançado")
        motivo = f"❌ {ex}" if isinstance(ex, L.ErroLoja) else _ERRO_BANCO
        view = BotaoEtapa2(form.bot, form.dono, form.iid, form.dados, form.ultimo,
                           corrigir=True, so_etapa1=bool(form.iid))
        return await interaction.followup.send(motivo, view=view, ephemeral=True)
    aviso = (f"\n⚠️ O ID mudou de `{form.iid}`: atualize os comandos com `$gastaritem[{form.iid}]`."
             if form.iid and iid != form.iid else "")
    await interaction.followup.send(f"✅ `{iid}` **{L.nome_item(iid)}** salvo.\n{resumo_avancado(iid)}\n"
                                    f"Veja com `!iteminfo {iid}`.{aviso}",
                                    ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def resumo_avancado(iid):
    """O que ficou gravado nas propriedades avançadas, como o bot entendeu."""
    item = L.ESTOQUE.get(iid, {})
    usos = L.usos_de(iid)
    ate = item.get("disponivel_ate")
    prazo = "Infinito"
    if ate:
        try:
            prazo = f"até <t:{int(datetime.fromisoformat(str(ate)).timestamp())}:f>"
        except ValueError:
            prazo = str(ate)
    return (f"> **Usos:** {usos or 'Infinito'} · **Requisitos:** {descrever_requisitos(item.get('requisitos'))}\n"
            f"> **Disponível:** {prazo} · **Thumbnail:** {'sim' if item.get('imagem') else 'não'}")


class BotaoEtapa2(L._ViewDono):
    def __init__(self, bot, dono, iid, dados, ultimo, corrigir=False, so_etapa1=False):
        super().__init__(dono, timeout=600)
        self.args = (bot, dono, iid, dados, ultimo)
        if so_etapa1:
            self.add_item(L._botao("Corrigir", discord.ButtonStyle.green, self.etapa1, "📝"))
            return
        self.add_item(L._botao("Corrigir dados (2/2)" if corrigir else "Continuar (2/2)",
                               discord.ButtonStyle.green, self.etapa2, "➡️"))
        if corrigir:
            self.add_item(L._botao("Voltar às propriedades (1/2)", discord.ButtonStyle.grey, self.etapa1))

    async def etapa2(self, interaction):
        await interaction.response.send_modal(FormAvancado2(*self.args))

    async def etapa1(self, interaction):
        await interaction.response.send_modal(FormAvancado1(*self.args))


class EscolhaForm(L._ViewDono):
    """Botões Básico / Avançado."""

    def __init__(self, bot, dono, basico, avancado=None):
        super().__init__(dono, timeout=600)
        self.basico, self.avancado = basico, avancado
        if basico:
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
                           lambda: FormAvancado1(bot, dono, dados={"usos": "1", "prazo": "Infinito"}, ultimo=ultimo))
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
    dados = dados_basicos(iid)
    avancado = None
    if L.moeda(iid) == "ryo":
        ultimo = ultimo_id(await L._stock_rows(bot.base))
        props = dados_avancados(iid)
        avancado = lambda: FormAvancado1(bot, dono, iid, props, ultimo)
    await L._say(message, f"Editar `{iid}` **{L.nome_item(iid)}**",
                 view=EscolhaForm(bot, dono, lambda: FormItem(bot, dono, iid, dados), avancado))
