"""!adaptação — Sistema de Adaptação (roda de adaptação): UM contador, `adaptacao`, de 0 a 50.

Mesmo modelo do Ouroboros (`peçonha`) e do Goroton (`Volts`): o contador é uma VARIÁVEL DE USUÁRIO (`adaptacao`),
que os comandos do CC também leem com $getUserVar[adaptacao]. Os efeitos ativados ficam em `adaptacao_ativos`
(lista JSON, ex.: ["Taijutsu:1"]).

Painel (!adaptação): contador, tabela (efeito não ativado aparece como `Bloqueado`; ativado mostra o nome da técnica)
e os botões Adicionar (formulário), Ativar (abre o menu) e Reset. Só quem usou o comando aperta.
Menu (Ativar): uma página por estilo, um botão por nível do estilo para ativar (desconta o preço), ◀ ▶ para trocar
de estilo, 🔍 para pesquisar o estilo (taijutsu, KENJUTSU, modos, passiva…) e Voltar.
Estilos: Taijutsu, Kenjutsu, Ninjutsu e Genjutsu (5 níveis cada) e, no fim, Modos/Passivas (só 2 níveis). Cada estilo
tem tantos níveis quantos efeitos na config (máximo 5); o preço do nível N é o N-ésimo de `precos`.

Ganho: cada vitória do desafiante no !jokenpo sorteia de 1 a 5 pontos e já soma no contador (sem mensagem).
O botão Adicionar continua para lançamentos manuais.
Cap: o contador para em `limite` (50); o que passar é cortado, com aviso. Também no máximo 50 gastos por batalha.
Reset (botão) e !rst (reset_status.py) zeram os pontos e bloqueiam de novo os efeitos.
Configuração (nomes dos efeitos, preços, limite, quem usa, visual): adaptacao_config.json — relido a cada uso.
"""
import asyncio
import difflib
import json
import logging
import random
import unicodedata
from pathlib import Path

import discord

log = logging.getLogger("ccpy.adaptacao")

COMANDOS = {"!adaptacao", "!adaptação", "!adapt"}
PREFIXO = "adapt:"
CONFIG = Path(__file__).resolve().parent / "adaptacao_config.json"
VAR = "adaptacao"                  # contador (o !rst zera: reset_status.SISTEMAS_ZERADOS)
VAR_ATIVOS = "adaptacao_ativos"    # efeitos ativados nesta batalha (o !rst zera também)
RODA = "⎈"
BLOQUEADO = "`Bloqueado`"
FRASE = "## *\"Então, você vai se adaptar ao meu __Jutsu__, ou eu passo com ele por cima de __Você__!\"*"
REGRAS = ("Cada efeito é comprado separado (não precisa ter o nível anterior). Máximo de {lim} gastos por batalha: "
          "duas passivas de nível 5 ({p5}+{p5}) usam tudo — escolha entre se adaptar a duas especialidades "
          "ou dividir os pontos entre várias.")


class ErroConfig(Exception):
    pass


# ------------------------------------------------------------------ configuração
def carregar_config(caminho=None):
    try:
        cfg = json.loads(Path(caminho or CONFIG).read_text("utf-8"))
    except (OSError, ValueError) as ex:
        raise ErroConfig(f"Não consegui ler `{Path(caminho or CONFIG).name}`: {ex}")
    cfg["variavel"] = VAR
    cfg.setdefault("limite", 50)
    cfg.setdefault("pontos_jokenpo", [1, 5])
    cfg.setdefault("precos", [5, 10, 15, 20, 25])
    cfg.setdefault("especialidades", {})
    cfg.setdefault("usuarios", [])
    cfg.setdefault("cargos", [])
    return cfg


def pode_usar(cfg, membro):
    """Exclusivo de quem está em `usuarios` (IDs) ou tem um dos `cargos`. Listas vazias = qualquer jogador."""
    usuarios = {int(i) for i in cfg["usuarios"]}
    cargos = {int(i) for i in cfg["cargos"]}
    if not usuarios and not cargos:
        return True
    if membro.id in usuarios:
        return True
    return any(r.id in cargos for r in getattr(membro, "roles", ()) or ())


def _int(v):
    try:
        return int(float(str(v)))
    except (TypeError, ValueError):
        return 0


def _norm(s):
    """Minúsculas, sem acento e só letras/números: 'Nin-Jutsu ' -> 'ninjutsu'."""
    t = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in t if unicodedata.category(c) != "Mn" and c.isalnum()).lower()


def somar(atual, qtd, limite):
    """(novo, cortado). Acumula até o limite; o que passar é cortado."""
    novo = min(limite, atual + qtd)
    return novo, max(0, atual + qtd - limite)


def ler_quantidade(texto):
    """Inteiro > 0 ou None (texto, 0, negativo, decimal)."""
    t = str(texto or "").strip()
    return int(t) if t.isdigit() and int(t) > 0 else None


def sortear_pontos(cfg):
    lo, hi = (list(cfg["pontos_jokenpo"]) + [1, 5])[:2]
    return random.randint(int(lo), int(hi))


def estilos(cfg):
    return list(cfg["especialidades"])


def niveis(cfg, esp):
    """Quantos níveis o estilo tem: um por efeito na config (máximo 5 e no máximo um por preço)."""
    return min(5, len(cfg["especialidades"].get(esp, ())), len(cfg["precos"]))


def _partes(nome):
    """'Modos/Passivas' -> ['modos', 'passivas'] (cada pedaço do nome também serve na pesquisa)."""
    import re
    return [n for n in (_norm(x) for x in re.split(r"[/|,&+]|\s+e\s+", str(nome))) if n]


def _singular(n):
    return n[:-1] if len(n) > 3 and n.endswith("s") else n


def buscar_estilo(cfg, texto):
    """Página do estilo pesquisado, aceitando qualquer forma de escrever: maiúsculas/minúsculas, acentos, espaços,
    pontuação, pedaço do nome (nin, gen, modo, passiva), singular/plural e erros de digitação (nijutsu, kenjtsu,
    taijutso, pasivas). Em nomes compostos (Modos/Passivas) cada parte também vale. None se nada parecer."""
    alvo = _norm(texto)
    if not alvo:
        return None
    lista = estilos(cfg)
    nomes = [_norm(e) for e in lista]
    # cada estilo: o nome inteiro + cada parte (Modos/Passivas -> modospassivas, modos, passivas), também no singular
    formas = [{n, _singular(n)} | {f(x) for x in _partes(e) for f in (str, _singular)} for e, n in zip(lista, nomes)]
    # do mais exato ao mais solto; cada etapa só vale se apontar para UM estilo
    for teste in (lambda n: n == alvo, lambda n: n.startswith(alvo), lambda n: alvo in n, lambda n: n in alvo):
        achados = [i for i, fs in enumerate(formas) if any(teste(n) for n in fs)]
        if len(achados) == 1:
            return achados[0]
    todas = {n: i for i, fs in enumerate(formas) for n in fs}
    parecido = difflib.get_close_matches(alvo, list(todas), n=1, cutoff=0.6)     # erro de digitação
    return todas[parecido[0]] if parecido else None


def chave(esp, nivel):
    return f"{esp}:{nivel}"


def preco(cfg, nivel):
    return int(cfg["precos"][nivel - 1])


def gasto(cfg, ativos):
    """Pontos já gastos nesta batalha (soma dos preços dos efeitos ativos)."""
    total = 0
    for k in ativos:
        try:
            esp, nivel = k.rsplit(":", 1)
            nivel = int(nivel)
            if esp in cfg["especialidades"] and not 1 <= nivel <= niveis(cfg, esp):
                continue                    # nível que não existe mais nesse estilo (config editada): não conta
            total += preco(cfg, nivel)
        except (ValueError, IndexError):
            pass
    return total


def _ler_ativos(d):
    try:
        v = json.loads(d.get(VAR_ATIVOS) or "[]")
    except ValueError:
        return set()
    return {str(x) for x in v} if isinstance(v, list) else set()     # "0" (zerado pelo !rst) => nenhum


# ------------------------------------------------------------------ dados (lock por jogador)
def _lock(bot, uid):
    locks = getattr(bot, "locks", None)
    if locks is None:
        locks = bot.locks = {}
    return locks.setdefault(uid, asyncio.Lock())


async def estado(bot, cfg, uid):
    """(pontos, efeitos ativos)."""
    d = await bot.base.load_scope("user", str(uid))
    return _int(d.get(VAR, 0)), _ler_ativos(d)


async def valor(bot, cfg, uid):
    return (await estado(bot, cfg, uid))[0]


async def adicionar(bot, cfg, uid, qtd):
    """Soma respeitando o cap. Devolve (novo, cortado)."""
    async with _lock(bot, uid):
        atual = await valor(bot, cfg, uid)
        novo, cortado = somar(atual, qtd, int(cfg["limite"]))
        await bot.base.upsert_many([("user", str(uid), VAR, str(novo))])
    return novo, cortado


async def zerar(bot, cfg, uid):
    """Reset: zera os pontos e bloqueia de novo todos os efeitos."""
    async with _lock(bot, uid):
        await bot.base.upsert_many([("user", str(uid), VAR, "0"), ("user", str(uid), VAR_ATIVOS, "[]")])


async def ativar(bot, cfg, uid, esp, nivel):
    """Ativa um efeito descontando o preço. Devolve (ok, mensagem)."""
    if esp not in cfg["especialidades"] or not 1 <= nivel <= niveis(cfg, esp):
        return False, "⚠️ Esse efeito não existe mais."
    custo = preco(cfg, nivel)
    nome = cfg["especialidades"][esp][nivel - 1]
    lim = int(cfg["limite"])
    async with _lock(bot, uid):
        pontos, ativos = await estado(bot, cfg, uid)
        if chave(esp, nivel) in ativos:
            return False, f"⚠️ **{nome}** ({esp}, nível {nivel}) já está ativo."
        if pontos < custo:
            return False, f"❌ Pontos insuficientes: **{nome}** custa `{custo}` e você tem `{pontos}`."
        if gasto(cfg, ativos) + custo > lim:
            return False, f"❌ Máximo de `{lim}` gastos por batalha: já foram `{gasto(cfg, ativos)}`."
        ativos.add(chave(esp, nivel))
        await bot.base.upsert_many([("user", str(uid), VAR, str(pontos - custo)),
                                    ("user", str(uid), VAR_ATIVOS, json.dumps(sorted(ativos), ensure_ascii=False))])
    return True, f"✅ **{nome}** ativado — {esp}, nível {nivel} (`-{custo}`, {pontos - custo}/{lim})."


# ------------------------------------------------------------------ imagens: link ou arquivo local (vira anexo)
BASE = Path(__file__).resolve().parent
_ANEXOS = {}                 # nome do anexo -> caminho local (o embed aponta para attachment://nome)


def midia(valor_, nome):
    """Link (http/https) é usado direto. Caminho local (relativo à pasta do bot, ex.: IMAGENS/x.png) vira o anexo
    `attachment://<nome><extensão>`; o arquivo é enviado junto pela função arquivos(). None se não houver imagem."""
    if not valor_:
        return None
    v = str(valor_).strip()
    if v.startswith(("http://", "https://")):
        return v
    p = (BASE / v).resolve()
    if not p.is_file():
        log.warning("imagem não encontrada: %s", v)
        return None
    nome_arq = f"{nome}{p.suffix.lower()}"
    _ANEXOS[nome_arq] = p
    return f"attachment://{nome_arq}"


def arquivos(*embeds):
    """discord.File de cada anexo local usado pelos embeds (thumbnail/imagem), sem repetir."""
    nomes = []
    for e in embeds:
        if e is None:
            continue
        for campo in ("thumbnail", "image"):
            url = getattr(getattr(e, campo, None), "url", getattr(e, campo, None))
            if isinstance(url, str) and url.startswith("attachment://") and url[13:] not in nomes:
                nomes.append(url[13:])
    return [discord.File(str(_ANEXOS[n]), filename=n) for n in nomes if n in _ANEXOS]


# ------------------------------------------------------------------ visual (mesmo estilo do !volts do Goroton)
def apelido(membro):
    """Nickname do servidor (ou nome) — no rodapé, sem marcar ninguém."""
    return getattr(membro, "display_name", None) or getattr(membro, "name", None) or str(membro.id)


def tabela(cfg, ativos=frozenset()):
    """Tabela do painel: efeito não ativado = `Bloqueado`; ativado = nome da técnica."""
    blocos = []
    for esp, efeitos in cfg["especialidades"].items():
        linhas = [f"> **__{esp}__**"]
        for i, (efeito, p) in enumerate(zip(efeitos[:niveis(cfg, esp)], cfg["precos"]), 1):
            nome = f"**{efeito}** ✅" if chave(esp, i) in ativos else BLOQUEADO
            linhas.append(f"> Nível {i} · {nome} · `{p} pts`")
        blocos.append("\n".join(linhas))
    return "\n\n".join(blocos) or "> *Nenhuma especialidade cadastrada.*"


def _base_embed(cfg, titulo, desc, membro, imagem="imagem"):
    lim = int(cfg["limite"])
    p5 = cfg["precos"][-1] if cfg["precos"] else 25
    rodape = f"{RODA} {apelido(membro)} · " + REGRAS.format(lim=lim, p5=p5)
    cor = cfg.get("cor")
    e = discord.Embed(title=titulo, description=desc,
                      colour=discord.Colour(int(str(cor).lstrip("#"), 16)) if cor else None)
    thumb = midia(cfg.get("thumbnail"), "adapt_thumb")
    if thumb:
        e.set_thumbnail(url=thumb)
    img = midia(cfg.get(imagem) or cfg.get("imagem"), f"adapt_{imagem}")
    if img:
        e.set_image(url=img)
    e.set_footer(text=rodape[:2048])
    return e


def embed_status(cfg, membro, pontos, extra=None, ativos=frozenset()):
    lim = int(cfg["limite"])
    desc = (f"## {RODA} **__Roda de Adaptação__**\n"
            "- Cada vitória no Jokenpô rende de 1 a 5 pontos, somados sozinhos aqui.\n\n"
            + (extra + "\n\n" if extra else "")
            + f"## `{RODA}` **`Adaptação:`** `{pontos}/{lim}`\n\n"
            + "**__Tabela de Adaptação__**\n" + tabela(cfg, ativos)
            + "\n\n" + FRASE)
    return _base_embed(cfg, f"{RODA} Status de Adaptação {RODA}", desc, membro)


def embed_menu(cfg, membro, pontos, ativos, pagina, extra=None):
    lista = estilos(cfg)
    esp = lista[pagina]
    lim = int(cfg["limite"])
    linhas = []
    for i, (efeito, p) in enumerate(zip(cfg["especialidades"][esp][:niveis(cfg, esp)], cfg["precos"]), 1):
        st = "✅ Ativo" if chave(esp, i) in ativos else "🔒 Bloqueado"
        linhas.append(f"> **Nível {i}** · {efeito} · `{p} pts` · {st}")
    desc = (f"## {RODA} **__Menu de Adaptação — {esp}__**\n"
            "- Aperte o **Nível** para ativar (desconta os pontos). ◀ ▶ trocam o estilo; 🔍 pesquisa.\n\n"
            + (extra + "\n\n" if extra else "")
            + "\n".join(linhas)
            + f"\n\n## `{RODA}` **`Adaptação:`** `{pontos}/{lim}` · **`Gasto:`** `{gasto(cfg, ativos)}/{lim}`")
    return _base_embed(cfg, f"{RODA} Menu de Adaptação · {pagina + 1}/{len(lista)} {RODA}", desc, membro, "imagem_menu")


def linha_add(qtd, novo, lim, cortado):
    txt = f"{RODA} **A roda girou** — Adaptação `+{qtd}` ({novo}/{lim})"
    if cortado:
        txt += f"\n⚠️ **Limite de {lim} atingido:** `{cortado}` ponto(s) cortado(s)."
    return txt


def _noop(*_a, **_k):
    return None


def _botao(label, cid, emoji=None, row=0, disabled=False):
    b = discord.ui.Button(label=label or None, emoji=emoji, style=discord.ButtonStyle.secondary, custom_id=cid,
                          row=row, disabled=disabled)
    b.callback = _noop             # o clique é roteado pelo bot.py (on_interaction); vale depois de reiniciar
    return b


def view_status(uid):
    v = discord.ui.View(timeout=None)
    v.add_item(_botao("Adicionar", f"{PREFIXO}add:{uid}", "➕"))
    v.add_item(_botao("Ativar", f"{PREFIXO}menu:{uid}:0", "🔓"))   # emoji de botão precisa ser emoji de verdade (⎈ é recusado)
    v.add_item(_botao("Reset", f"{PREFIXO}reset:{uid}", "🔄"))
    return v


def view_menu(cfg, uid, pagina, ativos):
    esp = estilos(cfg)[pagina]
    v = discord.ui.View(timeout=None)
    for i, p in enumerate(cfg["precos"][:niveis(cfg, esp)], 1):
        v.add_item(_botao(f"Nível {i} · {p}", f"{PREFIXO}ativar:{uid}:{pagina}:{i}", row=0,
                          disabled=chave(esp, i) in ativos))
    v.add_item(_botao("", f"{PREFIXO}pg:{uid}:{pagina - 1}", "◀️", row=1))
    v.add_item(_botao("Pesquisar", f"{PREFIXO}busca:{uid}:{pagina}", "🔍", row=1))
    v.add_item(_botao("", f"{PREFIXO}pg:{uid}:{pagina + 1}", "▶️", row=1))
    v.add_item(_botao("Voltar", f"{PREFIXO}voltar:{uid}", "↩️", row=1))
    return v


class FormAdicionar(discord.ui.Modal):
    """Formulário do botão Adicionar. O envio chega pelo bot.py (on_modal), então vale mesmo depois de reiniciar."""

    def __init__(self, bot, uid):
        super().__init__(title="Adicionar pontos de Adaptação", timeout=600, custom_id=f"{PREFIXO}form:{uid}")
        self.bot, self.uid = bot, uid
        self.qtd = discord.ui.TextInput(label="Quantos pontos?", placeholder="Ex.: 3 (vitória no Jokenpô: 1 a 5)",
                                        required=True, max_length=4, custom_id="qtd")
        self.add_item(self.qtd)


class FormBusca(discord.ui.Modal):
    """🔍 do menu: pesquisa o estilo (qualquer escrita). O envio chega pelo bot.py (on_modal)."""

    def __init__(self, bot, uid):
        super().__init__(title="Pesquisar estilo", timeout=600, custom_id=f"{PREFIXO}formbusca:{uid}")
        self.bot, self.uid = bot, uid
        self.texto = discord.ui.TextInput(label="Estilo", placeholder="Ex.: taijutsu, KENJUTSU, nin, modos, passiva…",
                                          required=True, max_length=40, custom_id="estilo")
        self.add_item(self.texto)


# ------------------------------------------------------------------ integração com o !jokenpo
def sortear_vitoria(membro):
    """Vitória do desafiante no jokenpô: 1–5 pontos sorteados (None se não tem acesso). Rápido, sem banco.
    Quem grava é o jokenpo.py (_somar_adaptacao), com adicionar()."""
    cfg = carregar_config()
    return sortear_pontos(cfg) if pode_usar(cfg, membro) else None


async def embed_ganho(bot, membro, qtd):
    """Status mostrado junto com as posturas, com os pontos sorteados na vitória."""
    cfg = carregar_config()
    extra = (f"{RODA} **A roda girou** — você ganhou `+{qtd}` ponto(s) de Adaptação!\n"
             "> Lance no `!adaptação` pelo botão **Adicionar**.")
    pontos, ativos = await estado(bot, cfg, membro.id)
    return embed_status(cfg, membro, pontos, extra, ativos)


async def status_de(bot, membro):
    cfg = carregar_config()
    pontos, ativos = await estado(bot, cfg, membro.id)
    return embed_status(cfg, membro, pontos, ativos=ativos)


# ------------------------------------------------------------------ comando e botões
async def handle(bot, message, args=None, level_of=None, staff=None):
    try:
        cfg = carregar_config()
    except ErroConfig as ex:
        return await message.reply(f"❌ {ex}", mention_author=False)
    if not pode_usar(cfg, message.author):
        return await message.reply("🚫 O Sistema de Adaptação é exclusivo de outro personagem.", mention_author=False)
    pontos, ativos = await estado(bot, cfg, message.author.id)
    e = embed_status(cfg, message.author, pontos, ativos=ativos)
    return await message.reply(embed=e, files=arquivos(e), view=view_status(message.author.id), mention_author=False)


def eh_adapt(cid):
    return cid.startswith(PREFIXO)


async def _privado(interaction, texto):
    try:
        await interaction.response.send_message(texto, ephemeral=True)
    except discord.HTTPException:
        pass


async def _painel(interaction, bot, cfg, uid, extra=None):
    pontos, ativos = await estado(bot, cfg, uid)
    e = embed_status(cfg, interaction.user, pontos, extra, ativos)
    # painel e menu usam imagens diferentes: reenvia os anexos que este embed usa (os outros saem da mensagem)
    await interaction.response.edit_message(embed=e, attachments=arquivos(e), view=view_status(uid))


async def _menu(interaction, bot, cfg, uid, pagina, extra=None):
    n = len(estilos(cfg))
    if not n:
        return await _privado(interaction, "⚠️ Nenhum estilo cadastrado em `adaptacao_config.json`.")
    pagina %= n                                          # ◀ na primeira volta para a última (e vice-versa)
    pontos, ativos = await estado(bot, cfg, uid)
    e = embed_menu(cfg, interaction.user, pontos, ativos, pagina, extra)
    await interaction.response.edit_message(embed=e, attachments=arquivos(e), view=view_menu(cfg, uid, pagina, ativos))


async def enviar_form(bot, interaction, uid, texto):
    """Formulário do Adicionar enviado: valida, soma com o cap e atualiza o embed."""
    qtd = ler_quantidade(texto)
    if qtd is None:
        return await _privado(interaction, "❌ Valor inválido: digite um número inteiro maior que 0.")
    try:
        cfg = carregar_config()
    except ErroConfig as ex:
        return await _privado(interaction, f"❌ {ex}")
    novo, cortado = await adicionar(bot, cfg, uid, qtd)
    await _painel(interaction, bot, cfg, uid, linha_add(qtd, novo, int(cfg["limite"]), cortado))


async def enviar_busca(bot, interaction, uid, texto):
    """🔍 enviado: vai para a página do estilo pesquisado."""
    try:
        cfg = carregar_config()
    except ErroConfig as ex:
        return await _privado(interaction, f"❌ {ex}")
    pagina = buscar_estilo(cfg, texto)
    if pagina is None:
        return await _privado(interaction, "🔍 Estilo não encontrado. Use: "
                              + ", ".join(f"`{e}`" for e in estilos(cfg)) + ".")
    await _menu(interaction, bot, cfg, uid, pagina)


async def on_component(bot, interaction):
    partes = interaction.data.get("custom_id", "").split(":")
    try:
        acao, uid = partes[1], int(partes[2])
        nums = [int(x) for x in partes[3:]]
    except (IndexError, ValueError):                     # botões do formato antigo (compra:…)
        return await _privado(interaction, "⚠️ Esse painel é antigo. Use `!adaptação` de novo.")
    if interaction.user.id != uid:
        return await _privado(interaction, "🚫 Só quem usou o `!adaptação` pode apertar estes botões.")
    try:
        cfg = carregar_config()
    except ErroConfig as ex:
        return await _privado(interaction, f"❌ {ex}")
    if acao == "add":
        return await interaction.response.send_modal(FormAdicionar(bot, uid))
    if acao == "reset":
        await zerar(bot, cfg, uid)
        return await _painel(interaction, bot, cfg, uid,
                             f"🔄 **Adaptação zerada** (0/{cfg['limite']}) — efeitos bloqueados de novo.")
    if acao == "voltar":
        return await _painel(interaction, bot, cfg, uid)
    if acao in ("menu", "pg") and len(nums) == 1:
        return await _menu(interaction, bot, cfg, uid, nums[0])
    if acao == "busca":
        return await interaction.response.send_modal(FormBusca(bot, uid))
    if acao == "ativar" and len(nums) == 2:
        pagina, nivel = nums
        lista = estilos(cfg)
        if not 0 <= pagina < len(lista):
            return await _privado(interaction, "⚠️ Esse menu é antigo. Abra de novo pelo botão Ativar.")
        ok, msg = await ativar(bot, cfg, uid, lista[pagina], nivel)
        if not ok:
            return await _privado(interaction, msg)
        return await _menu(interaction, bot, cfg, uid, pagina, msg)
    return await _privado(interaction, "⚠️ Esse painel é antigo. Use `!adaptação` de novo.")


def _valores(interaction):
    """{custom_id do campo: texto} de um formulário enviado."""
    out = {}
    for linha in interaction.data.get("components", []) or []:
        for c in linha.get("components", []) or []:
            out[c.get("custom_id")] = c.get("value", "")
    return out


async def on_modal(bot, interaction):
    """Envio dos formulários (adapt:form:<uid> e adapt:formbusca:<uid>), roteado pelo bot.py."""
    partes = interaction.data.get("custom_id", "").split(":")
    try:
        acao, uid = partes[1], int(partes[2])
    except (IndexError, ValueError):
        return await _privado(interaction, "⚠️ Formulário antigo. Abra de novo pelo botão.")
    if interaction.user.id != uid:
        return await _privado(interaction, "🚫 Só quem usou o `!adaptação` pode usar este formulário.")
    v = _valores(interaction)
    if acao == "form":
        return await enviar_form(bot, interaction, uid, v.get("qtd", ""))
    if acao == "formbusca":
        return await enviar_busca(bot, interaction, uid, v.get("estilo", ""))
    return await _privado(interaction, "⚠️ Formulário antigo. Abra de novo pelo botão.")
