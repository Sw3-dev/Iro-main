"""Embed customizado do botão "Vazio" (custom_id "custom").

Quem clica no botão abre um painel privado (só ele vê) onde edita o título, a imagem e a descrição do embed, salva até 25
versões, carrega/apaga as salvas e envia o embed no canal. A staff valida uma versão salva com `!validarembed`; enquanto ela
estiver igual à validada, o embed enviado mostra ✔️ no rodapé (editou o conteúdo → o ✔️ some até validarem de novo).

A staff também define, por jogador, o HP, a defesa e o gasto de chakra do Vazio (`!vaziohp`, `!vaziodefesa`, `!vaziochakra`,
`!vaziostatus`). Esses valores aparecem no embed enviado e, a cada envio, o gasto de chakra é descontado da variável `chakra`.

O visual fixo (miniatura, rodapé, cor e o prefixo do título) é o do comando original do Ciclo do Vazio:
    $thumbnail[...] · $footer[Arte Ninja - Ninjutsu] · $color[preto] · $title[⚫ Ciclo do Vazio - <título>]

Onde ficam os dados: tabelas vazio_rascunho / vazio_embeds / vazio_status (schema_vazio.sql; no modo arquivo, vars.json.vazio.json).
Se as tabelas não existem no Supabase, usa o modo provisório nas variáveis de usuário (embedc_rascunho, embedc_slots,
vazio_hp, vazio_defesa, vazio_chakra_gasto) e a staff é avisada nos comandos; ao criar as tabelas, o bot copia os embeds sozinho.
"""
import asyncio
import contextvars
import json
import logging
import re
from datetime import datetime, timezone

import discord

log = logging.getLogger("ccpy.custom_embed")

BOTAO_ID = "custom"
PREFIXO = "custom:"
CMD_STATUS = {"!vaziohp": "hp", "!vaziodefesa": "defesa", "!vaziochakra": "chakra_gasto"}
COMANDOS = {"!validarembed", "!vaziostatus", *CMD_STATUS}
MAX_SLOTS = 25
VAR_RASCUNHO, VAR_SLOTS = "embedc_rascunho", "embedc_slots"      # modo provisório (sem tabelas)

# ---- estrutura fixa (igual ao comando original) ----
THUMB = "https://i.ibb.co/zTPDL2YC/196-Sem-T-tulo-20261117215846.png"
RODAPE = "Arte Ninja - Ninjutsu"
COR = 0x000001                      # preto (0x000000 o Discord mostra como "sem cor"; mesmo valor do "black" do bot.py)
PREFIXO_TITULO = "⚫ Ciclo do Vazio"
CHECK = "✔️"
SEPARADOR = "### ¤ = ~~ ~ _ _ _ _ _ _ _ _ _ _ _ _ _ _ ◉ _ _ _ _ _ _ _ _ _ _ _ _ _ _~ ~~ = ¤\n_ _\n_ _"   # abaixo dos status

LIM_TITULO, LIM_DESC, LIM_NOME = 200, 3700, 40     # 3700 deixa espaço p/ status + separador (limite do Discord: 4096)
LIM_VALOR = 10 ** 12
_URL = re.compile(r"https?://\S{4,1900}$")
_OFF = {"off", "nenhum", "nenhuma", "remover", "limpar", "-", "0", "não", "nao"}
RASCUNHO_VAZIO = {"titulo": "", "imagem": "", "descricao": "", "slot": ""}
CAMPOS = ("titulo", "imagem", "descricao")
SLOT_CAMPOS = ("nome", "titulo", "imagem", "descricao", "validado", "validado_por", "validado_em", "criado_em")
# campo -> (emoji, rótulo no embed, rótulo no comando)
STATUS = {"hp": ("♥️", "Hp Atual", "HP"), "defesa": ("🛡️", "Defesa", "Defesa"), "chakra_gasto": ("🌀", "Chakra Gasto", "Gasto de chakra")}

# Erros do Supabase ocorridos durante UM comando (cada comando roda na sua própria tarefa, então não se misturam).
_erros = contextvars.ContextVar("vazio_erros", default=None)


def _falhou(onde, ex):
    log.warning("embed do Vazio: %s falhou no Supabase (%s: %s)", onde, type(ex).__name__, ex)
    lista = _erros.get()
    if lista is not None:
        lista.append(f"{onde}: {type(ex).__name__}: {str(ex)[:240]}")


def _aviso():
    lista = _erros.get() or []
    if not lista:
        return ""
    return ("\n⚠️ **Não consegui usar as tabelas do Vazio no Supabase** — salvei no modo provisório (variáveis). "
            f"Rode o `schema_vazio.sql` no SQL Editor do Supabase.\n`{lista[0]}`")


def n(v):
    """1234567 -> '1.234.567'"""
    return f"{int(v):,}".replace(",", ".")


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        try:
            return int(float(str(v).strip()))
        except (TypeError, ValueError):
            return None


# ------------------------------------------------------------------ dados
def _j(v, padrao):
    if isinstance(v, type(padrao)):
        return v
    try:
        r = json.loads(v) if v else padrao
    except (TypeError, ValueError):
        return padrao
    return r if isinstance(r, type(padrao)) else padrao


def chave(nome):
    return re.sub(r"\s+", " ", str(nome).strip().strip('"“”\'')).lower()[:LIM_NOME]


def limpar_nome(nome):
    return re.sub(r"\s+", " ", str(nome).strip().strip('"“”\''))[:LIM_NOME]


def _rascunho_de(row):
    return dict(RASCUNHO_VAZIO, **{k: str(v) for k, v in (row or {}).items() if k in RASCUNHO_VAZIO and v is not None})


def _slot_de_row(r):
    """Linha da tabela (ou do modo provisório) -> dict do embed salvo."""
    s = {k: r[k] for k in SLOT_CAMPOS if r.get(k) is not None}
    for c in CAMPOS:
        s[c] = str(s.get(c, ""))
    s["validado"] = bool(s.get("validado"))
    if "validado_por" in s:
        s["validado_por"] = str(s["validado_por"])
    s.setdefault("nome", r.get("chave") or "")
    return s


def _row_de_slot(s):
    row = {"nome": s.get("nome") or "", **{c: s.get(c) or "" for c in CAMPOS}, "validado": bool(s.get("validado")),
           "validado_por": s.get("validado_por") or None, "validado_em": s.get("validado_em") or None}
    if s.get("criado_em"):
        row["criado_em"] = s["criado_em"]
    return row


async def _ler_legado(base, uid):
    d = await base.load_scope("user", str(uid))
    slots = {k: _slot_de_row(dict(v, chave=k)) for k, v in _j(d.get(VAR_SLOTS), {}).items() if isinstance(v, dict)}
    return _rascunho_de(_j(d.get(VAR_RASCUNHO), {})), slots


async def ler(base, uid):
    """(rascunho, slots) do jogador. Tabelas do Supabase (ou arquivo local); sem tabelas, cai nas variáveis (modo provisório).
    Se as tabelas existem mas estão vazias e há dados provisórios, copia tudo para elas (uma vez)."""
    try:
        row = await base.vazio_rascunho_get(uid)
        linhas = await base.vazio_embeds(uid)
    except Exception as ex:
        _falhou("leitura das tabelas vazio_rascunho/vazio_embeds", ex)
        return await _ler_legado(base, uid)
    if row is None and not linhas:
        rascunho, slots = await _ler_legado(base, uid)
        if rascunho != RASCUNHO_VAZIO or slots:
            try:
                await base.vazio_rascunho_save(uid, {c: rascunho[c] for c in RASCUNHO_VAZIO})
                for k, s in slots.items():
                    await base.vazio_embed_save(uid, k, _row_de_slot(s))
            except Exception as ex:
                _falhou("cópia das variáveis para as tabelas do Vazio", ex)
        return rascunho, slots
    return _rascunho_de(row), {k: _slot_de_row(dict(r, chave=k)) for k, r in linhas.items()}


async def gravar(base, uid, rascunho=None, salvar=None, apagar=()):
    """Grava o rascunho, os embeds em `salvar` ({chave: embed}) e apaga os de `apagar` (lista de chaves)."""
    salvar = salvar or {}
    try:
        if rascunho is not None:
            await base.vazio_rascunho_save(uid, {c: rascunho.get(c, "") for c in RASCUNHO_VAZIO})
        for k, s in salvar.items():
            await base.vazio_embed_save(uid, k, _row_de_slot(s))
        for k in apagar:
            await base.vazio_embed_del(uid, k)
    except Exception as ex:
        _falhou("gravação nas tabelas do Vazio", ex)
        rows = []
        if rascunho is not None:
            rows.append(("user", str(uid), VAR_RASCUNHO, json.dumps(rascunho, ensure_ascii=False)))
        if salvar or apagar:
            slots = _j((await base.load_scope("user", str(uid))).get(VAR_SLOTS), {})
            slots.update(salvar)
            for k in apagar:
                slots.pop(k, None)
            rows.append(("user", str(uid), VAR_SLOTS, json.dumps(slots, ensure_ascii=False)))
        if rows:
            await base.upsert_many(rows)


async def status_ler(base, uid):
    """{'hp': int|None, 'defesa': int|None, 'chakra_gasto': int|None} definidos pela staff."""
    try:
        row = await base.vazio_status_get(uid) or {}
    except Exception as ex:
        _falhou("leitura da tabela vazio_status", ex)
        d = await base.load_scope("user", str(uid))
        row = {c: d.get(f"vazio_{c}") for c in STATUS}
    return {c: _int(row.get(c)) for c in STATUS}


async def status_gravar(base, uid, campo, valor, por):
    try:
        await base.vazio_status_save(uid, {campo: int(valor), "atualizado_por": str(por)})
    except Exception as ex:
        _falhou("gravação na tabela vazio_status", ex)
        await base.upsert_many([("user", str(uid), f"vazio_{campo}", str(int(valor)))])


async def _descontar_chakra(base, uid, gasto):
    """Subtrai o gasto da variável `chakra` do jogador (sem checar saldo, como o $setuservar do comando original)."""
    atual = _int((await base.load_scope("user", str(uid))).get("chakra"))
    if atual is None:
        return "\n🌀 O jogador não tem `chakra` registrado: nada foi descontado."
    novo = atual - gasto
    await base.upsert_many([("user", str(uid), "chakra", str(novo))])
    return f"\n🌀 Chakra: `{n(atual)}` → `{n(novo)}` (−{n(gasto)})"


def _mesmo(a, b):
    return all((a.get(k) or "") == (b.get(k) or "") for k in CAMPOS)


def situacao(rascunho, slots):
    """'novo' (não salvo) | 'validado' | 'pendente' (salvo, sem ✔️) | 'editado' (mudou desde o salvamento)."""
    s = slots.get(chave(rascunho["slot"])) if rascunho.get("slot") else None
    if not s:
        return "novo"
    if not _mesmo(s, rascunho):
        return "editado"
    return "validado" if s.get("validado") else "pendente"


def _bloco_status(status):
    return "\n".join(f"> **[{e}] {rot}: `{n(status[c])}`**" for c, (e, rot, _) in STATUS.items() if status.get(c) is not None)


def montar(rascunho, validado=False, status=None):
    """O embed no formato do comando original. `validado` acrescenta o ✔️ no rodapé; `status` (HP/defesa/chakra) vira um campo."""
    titulo = PREFIXO_TITULO + (f" - {rascunho['titulo']}" if rascunho.get("titulo") else "")
    desc = rascunho.get("descricao") or ""
    bloco = _bloco_status(status or {})
    if bloco:      # status (HP/defesa/chakra) logo abaixo da descrição, seguido do separador
        desc = f"{desc}\n\n- **__Ativação do Vazio__**\n{bloco}\n\n{SEPARADOR}".strip()
    e = discord.Embed(title=titulo[:256], description=desc[:4096] or None, colour=discord.Colour(COR))
    e.set_thumbnail(url=THUMB)
    if rascunho.get("imagem"):
        e.set_image(url=rascunho["imagem"])
    e.set_footer(text=RODAPE + (f" {CHECK}" if validado else ""))
    return e


def embed_do_slot(s, validado=None, status=None):
    return montar(s, s.get("validado") if validado is None else validado, status)


# ------------------------------------------------------------------ painel
_TXT_SITUACAO = {
    "novo": "💾 não salvo",
    "validado": f"{CHECK} salvo e **validado** pela staff",
    "pendente": "⏳ salvo, **aguardando validação** da staff",
    "editado": "✏️ editado desde o último salvamento (salve de novo; o ✔️ só volta quando a staff validar)",
}


async def _noop(interaction):      # o clique é tratado em on_interaction (bot.py), como nos botões do CC
    return


def _item(item):
    item.callback = _noop
    return item


def _painel(rascunho, slots, aviso="", status=None):
    sit = situacao(rascunho, slots)
    nome = slots.get(chave(rascunho["slot"]), {}).get("nome") if rascunho.get("slot") else None
    linhas = [aviso] if aviso else []
    linhas.append(f"🖌️ **Editor do embed** — {len(slots)}/{MAX_SLOTS} salvos" + (f" · carregado: **{nome}**" if nome else ""))
    linhas.append(_TXT_SITUACAO[sit])
    if (status or {}).get("chakra_gasto"):
        linhas.append(f"🌀 Cada envio desconta **{n(status['chakra_gasto'])}** do seu chakra.")
    emb = montar(rascunho, sit == "validado", status)
    view = discord.ui.View(timeout=900)

    def botao(rotulo, cid, emoji, row, estilo=discord.ButtonStyle.secondary):
        view.add_item(_item(discord.ui.Button(label=rotulo, custom_id=cid, emoji=emoji, style=estilo, row=row)))
    botao("Título", PREFIXO + "titulo", "✏️", 0)
    botao("Imagem", PREFIXO + "imagem", "🖼️", 0)
    botao("Descrição", PREFIXO + "desc", "📝", 0)
    botao("Salvar", PREFIXO + "salvar", "💾", 1, discord.ButtonStyle.success)
    botao("Enviar", PREFIXO + "enviar", "📤", 1, discord.ButtonStyle.primary)
    botao("Limpar", PREFIXO + "limpar", "🧹", 1)
    if slots:
        ordem = sorted(slots.items(), key=lambda kv: kv[1].get("nome", kv[0]).lower())
        opcoes = [discord.SelectOption(label=(v.get("nome") or k)[:90] + (f" {CHECK}" if v.get("validado") else ""), value=k,
                                       description=(v.get("titulo") or "(sem título)")[:100]) for k, v in ordem]
        view.add_item(_item(discord.ui.Select(custom_id=PREFIXO + "carregar", placeholder="📂 Carregar um embed salvo…", options=opcoes, row=2)))
        view.add_item(_item(discord.ui.Select(custom_id=PREFIXO + "apagar", placeholder="🗑️ Apagar um embed salvo…", options=opcoes, row=3)))
    return "\n".join(linhas)[:1900], emb, view


def _painel_apagar(slots, k):
    s = slots[k]
    view = discord.ui.View(timeout=900)
    view.add_item(_item(discord.ui.Button(label="Apagar", custom_id=f"{PREFIXO}apagar_ok:{k}", emoji="🗑️", style=discord.ButtonStyle.danger)))
    view.add_item(_item(discord.ui.Button(label="Cancelar", custom_id=PREFIXO + "apagar_nao", style=discord.ButtonStyle.secondary)))
    return f"⚠️ Apagar **{s.get('nome') or k}** de vez? Não dá para desfazer.", embed_do_slot(s), view


def eh_custom(cid):
    return cid == BOTAO_ID or cid.startswith(PREFIXO)


def _lock(bot, uid):
    return bot.locks.setdefault(uid, asyncio.Lock())


async def _mostrar(interaction, rascunho, slots, aviso="", novo=False):
    status = await status_ler(interaction.client.base, interaction.user.id)
    content, emb, view = _painel(rascunho, slots, aviso, status)
    if novo:
        await interaction.response.send_message(content, embed=emb, view=view, ephemeral=True)
    else:
        await interaction.response.edit_message(content=content, embed=emb, view=view)


async def _erro(interaction, texto):
    try:
        if interaction.response.is_done():
            await interaction.followup.send(texto, ephemeral=True)
        else:
            await interaction.response.send_message(texto, ephemeral=True)
    except Exception:
        log.exception("não consegui avisar o erro ao usuário")


# ------------------------------------------------------------------ modais
class _Modal(discord.ui.Modal):
    def __init__(self, bot, campo, titulo, label, valor, longo, max_len, obrigatorio, dica=""):
        super().__init__(title=titulo, timeout=600, custom_id=f"{PREFIXO}m:{campo}")
        self.bot, self.campo = bot, campo
        self.entrada = discord.ui.TextInput(label=label, default=(valor or None), required=obrigatorio, max_length=max_len,
                                            style=discord.TextStyle.paragraph if longo else discord.TextStyle.short,
                                            placeholder=dica or None)
        self.add_item(self.entrada)

    async def on_submit(self, interaction):
        try:
            async with _lock(self.bot, interaction.user.id):
                await aplicar_modal(self.bot, interaction, self.campo, str(self.entrada.value or ""))
        except Exception:
            log.exception("erro no modal %s", self.campo)
            await _erro(interaction, "❌ Algo deu errado ao gravar. Tente de novo.")

    async def on_error(self, interaction, error):
        log.error("erro no modal %s: %r", self.campo, error)
        await _erro(interaction, "❌ Algo deu errado. Tente de novo.")


async def aplicar_modal(bot, interaction, campo, valor):
    """Grava o que veio do modal e redesenha o painel."""
    rascunho, slots = await ler(bot.base, interaction.user.id)
    valor = valor.strip()
    if campo == "titulo":
        rascunho["titulo"] = re.sub(r"\s+", " ", valor)[:LIM_TITULO]
        aviso = "✅ Título atualizado."
    elif campo == "imagem":
        if not valor or valor.lower() in _OFF:
            rascunho["imagem"], aviso = "", "✅ Imagem removida."
        elif _URL.match(valor):
            rascunho["imagem"], aviso = valor, "✅ Imagem atualizada."
        else:
            return await _mostrar(interaction, rascunho, slots, "❌ A imagem precisa ser um link `http(s)://…` (png, jpg ou gif).")
    elif campo == "desc":
        rascunho["descricao"], aviso = valor.replace("\r\n", "\n")[:LIM_DESC], "✅ Descrição atualizada."
    elif campo == "salvar":
        return await _salvar(bot, interaction, rascunho, slots, valor)
    else:
        return await _erro(interaction, "❌ Campo desconhecido.")
    await gravar(bot.base, interaction.user.id, rascunho=rascunho)
    await _mostrar(interaction, rascunho, slots, aviso)


async def _salvar(bot, interaction, rascunho, slots, nome):
    nome = limpar_nome(nome)
    k = chave(nome)
    if not k:
        return await _mostrar(interaction, rascunho, slots, "❌ Dê um nome para salvar.")
    if not rascunho["titulo"]:
        return await _mostrar(interaction, rascunho, slots, "❌ Defina o título antes de salvar.")
    if k not in slots and len(slots) >= MAX_SLOTS:
        return await _mostrar(interaction, rascunho, slots, f"❌ Limite de {MAX_SLOTS} embeds salvos. Apague algum para salvar outro.")
    antigo = slots.get(k)
    novo = {"nome": nome, **{c: rascunho[c] for c in CAMPOS}, "validado": False,
            "criado_em": (antigo or {}).get("criado_em") or datetime.now(timezone.utc).isoformat()}
    if antigo and antigo.get("validado") and _mesmo(antigo, novo):      # salvou igual ao que já estava validado: mantém o ✔️
        novo.update({c: antigo[c] for c in ("validado", "validado_por", "validado_em") if c in antigo})
    slots[k] = novo
    rascunho["slot"] = k
    await gravar(bot.base, interaction.user.id, rascunho=rascunho, salvar={k: novo})
    extra = "" if novo["validado"] else " Peça à staff para validar com `!validarembed`."
    await _mostrar(interaction, rascunho, slots, f"💾 Salvo como **{nome}**." + extra)


# ------------------------------------------------------------------ cliques (chamado pelo bot.py dentro do lock do usuário)
async def on_component(bot, interaction):
    cid = interaction.data.get("custom_id", "")
    try:
        await _on_component(bot, interaction, cid)
    except Exception:
        log.exception("erro no botão %s", cid)
        await _erro(interaction, "❌ Algo deu errado. Tente de novo (se repetir, avise a staff).")


async def _on_component(bot, interaction, cid):
    base, uid = bot.base, interaction.user.id
    rascunho, slots = await ler(base, uid)
    if cid == BOTAO_ID:
        return await _mostrar(interaction, rascunho, slots, novo=True)
    acao = cid[len(PREFIXO):]
    if acao == "titulo":
        return await interaction.response.send_modal(_Modal(
            bot, "titulo", "Título do embed", f"Título (depois de “{PREFIXO_TITULO} - ”)", rascunho["titulo"], False, LIM_TITULO, True,
            "Ex.: Yōko"))
    if acao == "imagem":
        return await interaction.response.send_modal(_Modal(
            bot, "imagem", "Imagem do embed", "Link da imagem (vazio = remover)", rascunho["imagem"], False, 1900, False,
            "https://…/imagem.png"))
    if acao == "desc":
        return await interaction.response.send_modal(_Modal(
            bot, "desc", "Descrição do embed", "Descrição", rascunho["descricao"], True, LIM_DESC, False,
            "Aceita **negrito**, > citação, - listas…"))
    if acao == "salvar":
        if not rascunho["titulo"]:
            return await _mostrar(interaction, rascunho, slots, "❌ Defina o título antes de salvar.")
        padrao = slots.get(chave(rascunho["slot"]), {}).get("nome") if rascunho.get("slot") else None
        return await interaction.response.send_modal(_Modal(
            bot, "salvar", "Salvar embed", "Nome (mesmo nome = substitui o salvo)", padrao or limpar_nome(rascunho["titulo"]), False,
            LIM_NOME, True))
    if acao == "enviar":
        if not rascunho["titulo"]:
            return await _mostrar(interaction, rascunho, slots, "❌ Defina o título antes de enviar.")
        status = await status_ler(base, uid)
        ok = situacao(rascunho, slots) == "validado"
        try:
            await interaction.channel.send(embed=montar(rascunho, ok, status))
        except Exception:
            log.warning("custom_embed: não consegui enviar no canal %s", getattr(interaction.channel, "id", "?"), exc_info=True)
            return await _mostrar(interaction, rascunho, slots, "❌ Não consegui enviar neste canal (falta permissão do bot).")
        aviso = "📤 Enviado!" + ("" if ok else " (sem ✔️: ainda não foi validado pela staff)")
        gasto = status.get("chakra_gasto") or 0
        if gasto > 0:
            try:
                aviso += await _descontar_chakra(base, uid, gasto)
            except Exception:
                log.exception("custom_embed: não consegui descontar o chakra de %s", uid)
                aviso += "\n⚠️ O embed foi enviado, mas **não consegui descontar o chakra**. Avise a staff."
        return await _mostrar(interaction, rascunho, slots, aviso)
    if acao == "limpar":
        rascunho = dict(RASCUNHO_VAZIO)
        await gravar(base, uid, rascunho=rascunho)
        return await _mostrar(interaction, rascunho, slots, "🧹 Rascunho limpo (seus embeds salvos continuam).")
    if acao == "carregar":
        k = (interaction.data.get("values") or [""])[0]
        if k not in slots:
            return await _mostrar(interaction, rascunho, slots, "❌ Esse embed não existe mais.")
        rascunho = dict(RASCUNHO_VAZIO, slot=k, **{c: slots[k].get(c, "") for c in CAMPOS})
        await gravar(base, uid, rascunho=rascunho)
        return await _mostrar(interaction, rascunho, slots, f"📂 Carregado **{slots[k].get('nome') or k}**.")
    if acao == "apagar":
        k = (interaction.data.get("values") or [""])[0]
        if k not in slots:
            return await _mostrar(interaction, rascunho, slots, "❌ Esse embed não existe mais.")
        content, emb, view = _painel_apagar(slots, k)
        return await interaction.response.edit_message(content=content, embed=emb, view=view)
    if acao == "apagar_nao":
        return await _mostrar(interaction, rascunho, slots, "Nada foi apagado.")
    if acao.startswith("apagar_ok:"):
        k = acao.split(":", 1)[1]
        if k not in slots:
            return await _mostrar(interaction, rascunho, slots, "❌ Esse embed já tinha sido apagado.")
        nome = slots.pop(k).get("nome") or k
        if rascunho.get("slot") == k:
            rascunho["slot"] = ""
        await gravar(base, uid, rascunho=rascunho, apagar=[k])
        return await _mostrar(interaction, rascunho, slots, f"🗑️ **{nome}** apagado.")
    await _erro(interaction, "❌ Botão desconhecido.")


# ------------------------------------------------------------------ comandos da staff
AJUDA = [
    ("!validarembed @jogador", "Lista os embeds salvos do jogador (✔️ validado · ⏳ aguardando)."),
    ("!validarembed @jogador <nome>", "Mostra o embed salvo e **valida**: a partir daí ele sai com ✔️ no rodapé."),
    ("!validarembed @jogador remover <nome>", "Tira a validação."),
    ("!vaziohp @jogador [valor]", "Define o HP do Vazio (`8000`, `8k`; com sinal soma/subtrai: `-500`, `+1000`). Sem valor, mostra."),
    ("!vaziodefesa @jogador [valor]", "Define a defesa do Vazio (mesmas regras do HP)."),
    ("!vaziochakra @jogador [valor]", "Define o gasto de chakra por envio; é descontado do `chakra` do jogador a cada envio. `0` desliga."),
    ("!vaziostatus @jogador", "Mostra HP, defesa e gasto de chakra do Vazio do jogador."),
]
_VAL = re.compile(r"^([+-])?\s*(\d[\d.,]*)\s*(k|mil)?$", re.I)


def parse_valor(txt):
    """'8000' / '8.000' / '1,5k' -> (False, n) · '+500' / '-500' -> (True, ±n) (relativo ao valor atual). Inválido -> None."""
    m = _VAL.match(str(txt).strip().lower())
    if not m:
        return None
    sinal, num, k = m.groups()
    try:
        v = int(round(float(num.replace(",", ".")) * 1000)) if k else int(re.sub(r"[.,]", "", num))
    except ValueError:
        return None
    if v > LIM_VALOR:
        return None
    return sinal is not None, (-v if sinal == "-" else v)


def _alvo(rest):
    m = re.search(r"<@!?(\d+)>|\b(\d{15,21})\b", rest)
    if not m:
        return None, rest.strip()
    return int(m.group(1) or m.group(2)), (rest[:m.start()] + " " + rest[m.end():]).strip()


async def handle(bot, message, cmd, rest, level_of, staff, say):
    """Comandos de staff do Vazio. say(message, text=None, embed=None)."""
    _erros.set([])
    if not staff(message, level_of):
        return await say(message, "Você não tem permissão para isso. Só a staff usa os comandos do Vazio.")
    if not message.guild:
        return await say(message, "Use dentro de um servidor.")
    uid, resto = _alvo(rest)
    if uid is None:
        uso = ("`!validarembed @jogador [nome do embed]` (`remover` antes do nome tira a validação)" if cmd == "!validarembed"
               else "`!vaziostatus @jogador`" if cmd == "!vaziostatus" else f"`{cmd} @jogador [valor]`")
        return await say(message, f"Marque o jogador: {uso}")
    if cmd == "!validarembed":
        return await _validar(bot, message, uid, resto, say)
    return await _status_cmd(bot, message, cmd, uid, resto, say)


async def _status_cmd(bot, message, cmd, uid, resto, say):
    alvo = f"<@{uid}>"
    async with _lock(bot, uid):
        atual = await status_ler(bot.base, uid)
        if cmd == "!vaziostatus":
            chakra = _int((await bot.base.load_scope("user", str(uid))).get("chakra"))
            linhas = [f"{e} **{rot}:** `{n(atual[c])}`" if atual[c] is not None else f"{e} **{rot}:** não definido"
                      for c, (e, _, rot) in STATUS.items()]
            linhas.append(f"🌀 **Chakra atual do jogador:** " + (f"`{n(chakra)}`" if chakra is not None else "sem `chakra` registrado"))
            e = discord.Embed(title="⚫ Status do Vazio", description=f"De {alvo}\n\n" + "\n".join(linhas), colour=discord.Colour(COR))
            return await say(message, _aviso().strip() or None, embed=e)
        campo = CMD_STATUS[cmd]
        emoji, _, rot = STATUS[campo]
        if not resto:
            v = atual[campo]
            return await say(message, f"{emoji} **{rot}** de {alvo}: " + (f"`{n(v)}`" if v is not None else "não definido") + _aviso())
        pv = parse_valor(resto)
        if pv is None:
            return await say(message, f"❌ Valor inválido: `{resto[:40]}`. Use `8000`, `8k`, `+500` ou `-500`.")
        relativo, v = pv
        novo = max(0, (atual[campo] or 0) + v) if relativo else v
        await status_gravar(bot.base, uid, campo, novo, message.author.id)
        antes = f"`{n(atual[campo])}`" if atual[campo] is not None else "não definido"
        extra = "\n↳ A cada envio do embed, esse valor é descontado do `chakra` do jogador." if campo == "chakra_gasto" and novo > 0 else ""
        return await say(message, f"{emoji} **{rot}** de {alvo}: {antes} → `{n(novo)}`{extra}{_aviso()}")


async def _validar(bot, message, uid, resto, say):
    """`!validarembed @jogador [remover] [nome]`."""
    remover = False
    if resto.lower().split(" ", 1)[0] in ("remover", "remove", "tirar"):
        remover, resto = True, (resto.split(" ", 1) + [""])[1].strip()
    async with _lock(bot, uid):
        _, slots = await ler(bot.base, uid)
        alvo = f"<@{uid}>"
        if not resto:
            if not slots:
                return await say(message, f"{alvo} não tem embeds salvos." + _aviso())
            linhas = [f"{CHECK if v.get('validado') else '⏳'} **{v.get('nome') or k}** — {(v.get('titulo') or '(sem título)')[:60]}"
                      for k, v in sorted(slots.items(), key=lambda kv: kv[1].get("nome", kv[0]).lower())]
            e = discord.Embed(title=f"🗂️ Embeds salvos ({len(slots)}/{MAX_SLOTS})", description=f"De {alvo}\n\n" + "\n".join(linhas)[:3800],
                              colour=discord.Colour(0x5865F2))
            return await say(message, _aviso().strip() or None, embed=e)
        k = chave(resto)
        s = slots.get(k)
        if not s:
            lista = ", ".join(f"`{v.get('nome') or x}`" for x, v in slots.items()) or "nenhum salvo"
            return await say(message, f"❌ Não achei esse embed de {alvo}. Salvos: {lista}")
        nome = s.get("nome") or k
        if remover:
            if not s.get("validado"):
                return await say(message, f"**{nome}** de {alvo} já não estava validado.")
            for c in ("validado_por", "validado_em"):
                s.pop(c, None)
            s["validado"] = False
            await gravar(bot.base, uid, salvar={k: s})
            return await say(message, f"↩️ Validação de **{nome}** ({alvo}) removida.{_aviso()}", embed=embed_do_slot(s, False))
        if s.get("validado"):
            return await say(message, f"**{nome}** de {alvo} já está validado {CHECK}.", embed=embed_do_slot(s, True))
        s.update(validado=True, validado_por=str(message.author.id), validado_em=datetime.now(timezone.utc).isoformat())
        await gravar(bot.base, uid, salvar={k: s})
        return await say(message, f"{CHECK} **{nome}** de {alvo} validado.{_aviso()}", embed=embed_do_slot(s, True))