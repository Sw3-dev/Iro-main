"""!jokenpo @adversário — disputa de Pedra, Papel e Tesoura com botões (GIFs Janken).

Fluxo:
  - quem desafia marca o adversário; só os dois clicam nos botões (terceiros recebem aviso privado);
  - o desafiante escolhe primeiro; depois o adversário (que não pode escolher antes, nem duas vezes);
  - empate => nova rodada no mesmo menu (os botões da rodada anterior deixam de valer);
  - cores: desafiante = azul, adversário = vermelho (menu na cor de quem está na vez);
  - vitória => o menu é encerrado e o resultado definitivo aparece num embed na cor de quem venceu;
  - se o DESAFIANTE vencer, uma mensagem privada (efêmera: só ele vê) com embed + botões pergunta qual postura ativar
    (Pedra/Papel/Tesoura), em até TEMPO_ESCOLHA segundos; a postura vai para a variável de usuário `jogo`
    (a mesma que o CC lê com $getUserVar[jogo], ex.: arte Toya) e a mensagem mostra a imagem daquela postura;
  - vitória do desafiante: o Sistema de Adaptação (adaptacao.py) sorteia de 1 a 5 pontos, mostrados no resultado e
    junto com as posturas; o jogador lança os pontos no `!adaptação` pelo botão Adicionar;
  - `!jokenpo status [@jogador]` mostra a postura atual e o status de adaptação.
  - quem demorar mais de TEMPO_ESCOLHA segundos perde a vez: a disputa acaba e o outro ganha um golpe
    garantido (só o dano, sem efeitos secundários). O tempo recomeça a cada etapa de escolha.
Os cliques chegam pelo bot.py (on_interaction -> on_component), pelo custom_id `jokenpo:<id>:<rodada>:<opção>`.
As disputas vivem só na memória: depois de reiniciar o bot, menus antigos respondem "disputa encerrada".
"""
import asyncio
import itertools
import logging
import time
from pathlib import Path

import discord

log = logging.getLogger("ccpy.jokenpo")

COMANDOS = {"!jokenpo"}
PREFIXO = "jokenpo:"
TEMPO_ESCOLHA = 60          # segundos para cada escolha (e para escolher a postura)
VAR_POSTURA = "jogo"        # variável de usuário (CC) da postura: "pedra" | "papel" | "tesoura"; padrão 0 fica na arte ninja Toya

# ------------------------------------------------------------------ visual
COR_DESAFIANTE = 0x000A6F   # azul: quem desafiou (menu na vez dele e resultado quando ele vence)
COR_ADVERSARIO = 0xD20000   # vermelha: o adversário (menu na vez dele e resultado quando ele vence)
COR_EMPATE = None           # amarela — PREENCHER com o código da cor (ex.: 0xRRGGBB); None = sem cor

# "Imagem: LINK" — PREENCHER com o link de cada estado (None = sem imagem)
IMAGEM_MENU = None
IMAGEM_EMPATE = None
IMAGEM_VITORIA = None
IMAGEM_DERROTA = None
IMAGEM_TEMPO = None

# Postura (só o desafiante, quando vence). Imagem de representação de cada postura:
# link (http…) ou arquivo na pasta do bot (vai como anexo, até 10 MB).
TITULO_POSTURA = "Postura"
IMAGEM_POSTURA_PERGUNTA = None
IMAGEM_POSTURA = {
    "pedra": "IMAGENS/POSTURA PEDRA.png",
    "papel": "IMAGENS/PAPEL.png",
    "tesoura": "IMAGENS/TESOURA.png",
}

_CDN = "https://cdn.jsdelivr.net/gh/Sw3-dev/Sw3-assets@main/Toya-assents/"
_JK = _CDN + "Janken-GIFs/"

THUMB_MENU = _JK + "AZUL/EMPATE/PEDRA%20X%20PEDRA%2C%20EMPATE.gif"                   # vez do desafiante (azul)
THUMB_MENU_ADVERSARIO = _JK + "BLACK%20FLASH/EMPATE/PEDRA%20X%20PEDRA%2C%20EMPATE.gif"  # vez do adversário (vermelho)
# tempo esgotado: não há combinação de escolhas; usa a thumbnail do menu na cor de quem ganhou o golpe

# GIF de cada opção (confirmação privada de quem escolheu)
GIF_OPCAO = {
    "pedra": _CDN + "pedra.gif",
    "papel": _CDN + "papel.gif",
    "tesoura": _CDN + "tesoura.gif",
}
# AZUL — empate: opção que os dois escolheram
THUMB_EMPATE = {
    "pedra": _JK + "AZUL/EMPATE/PEDRA%20X%20PEDRA%2C%20EMPATE.gif",
    "tesoura": _JK + "AZUL/EMPATE/TESOURA%20X%20TESOURA%2C%20EMPATE.gif",
    "papel": _JK + "AZUL/EMPATE/PAPEL%20X%20PAPEL%2C%20EMPATE.gif",
}
# AZUL — vitória: opção VENCEDORA
THUMB_VITORIA = {
    "pedra": _JK + "AZUL/VIT%C3%93RIA/PEDRA%20X%20TESOURA%2C%20PEDRA%20WIN.gif",
    "tesoura": _JK + "AZUL/VIT%C3%93RIA/TESOURA%20X%20PAPEL%2C%20TESOURA%20WIN.gif",
    "papel": _JK + "AZUL/VIT%C3%93RIA/PAPEL%20X%20PEDRA%2C%20PAPEL%20WIN.gif",
}
# BLACK FLASH — derrota: opção PERDEDORA
THUMB_DERROTA = {
    "pedra": _JK + "BLACK%20FLASH/DERROTA/PEDRA%20X%20PAPEL%2C%20PAPEL%20WIN.gif",
    "tesoura": _JK + "BLACK%20FLASH/DERROTA/TESOURA%20X%20PEDRA%2C%20PEDRA%20WIN.gif",
    "papel": _JK + "BLACK%20FLASH/DERROTA/PAPEL%20X%20TESOURA%2C%20TESOURA%20WIN.gif",
}

TITULO = "Jokenpô"
OPCOES = {"pedra": ("Pedra", "🪨"), "papel": ("Papel", "📄"), "tesoura": ("Tesoura", "✂️")}
VENCE = {"pedra": "tesoura", "tesoura": "papel", "papel": "pedra"}     # chave ganha do valor
REGRAS = "Pedra ganha de Tesoura · Tesoura ganha de Papel · Papel ganha de Pedra"


# ------------------------------------------------------------------ regras (puras)
def resultado(a, b):
    """0 = empate, 1 = `a` vence, 2 = `b` vence."""
    if a == b:
        return 0
    return 1 if VENCE[a] == b else 2


def _nome(op):
    nome, emoji = OPCOES[op]
    return f"{emoji} **{nome}**"


# ------------------------------------------------------------------ estado
_IDS = itertools.count(1)
_PARTIDAS = {}              # id -> Partida (só as em andamento)


class Partida:
    def __init__(self, p1, p2):
        self.id = next(_IDS)
        self.p1, self.p2 = p1, p2          # p1 = quem desafiou (escolhe primeiro)
        self.rodada = 1
        self.escolhas = {}                 # uid -> opção, só da rodada atual
        self.etapa = "p1"                  # "p1" | "p2" | "postura" | "fim"
        self.passo = 0                     # muda a cada etapa; o temporizador antigo confere e desiste
        self.prazo = 0
        self.msg = None
        self.timer = None
        self.lock = asyncio.Lock()
        self.canal = None
        self.clique_p1 = None              # último clique de escolha do desafiante: a pergunta de postura sai
                                           # como followup efêmero dele (só ele vê; o token vale 15 min)
        self.msg_postura = None            # mensagem que pergunta a postura (quando o desafiante vence)
        self.embed_adapt = None            # status de adaptação mostrado junto com as posturas
        self.pontos = None                 # pontos de adaptação sorteados (1–5) na vitória do desafiante
        self.op_postura = None             # postura escolhida

    def da_vez(self):
        return self.p1 if self.etapa == "p1" else self.p2

    def outro(self, membro):
        return self.p2 if membro.id == self.p1.id else self.p1

    def cor(self, membro):
        return COR_DESAFIANTE if membro.id == self.p1.id else COR_ADVERSARIO

    def thumb(self, membro):
        return THUMB_MENU if membro.id == self.p1.id else THUMB_MENU_ADVERSARIO


# ------------------------------------------------------------------ embeds e botões
def _embed(desc, cor, thumb, imagem, rodape):
    e = discord.Embed(title=TITULO, description=desc, colour=discord.Colour(cor) if cor is not None else None)
    if thumb:
        e.set_thumbnail(url=thumb)
    if imagem:
        e.set_image(url=imagem)
    e.set_footer(text=rodape)
    return e


def _rodape(p):
    return f"Rodada {p.rodada} · {TEMPO_ESCOLHA}s por escolha"


def _cabecalho(p):
    return f"> ⚔️ {p.p1.mention} desafiou {p.p2.mention}!\n> {REGRAS}\n\n"


def embed_menu(p):
    prazo = f"<t:{int(p.prazo)}:R>"
    if p.etapa == "p1":
        status = (f"> 🎯 **Vez de:** {p.p1.mention} (desafiante) — escolha abaixo. Tempo acaba {prazo}.\n"
                  f"> ⏳ {p.p2.mention} (adversário) escolhe em seguida.")
    else:
        status = (f"> ✅ {p.p1.mention} já escolheu (escolha oculta).\n"
                  f"> 🎯 **Vez de:** {p.p2.mention} — sua escolha está pendente. Tempo acaba {prazo}.")
    return _embed(_cabecalho(p) + status, p.cor(p.da_vez()), p.thumb(p.da_vez()), IMAGEM_MENU, _rodape(p))


def embed_empate(p, op):
    prazo = f"<t:{int(p.prazo)}:R>"
    desc = (_cabecalho(p)
            + f"> 🤝 Os dois escolheram a mesma opção!\n"
            + f"> {p.p1.mention}: {_nome(op)} · {p.p2.mention}: {_nome(op)}\n"
            + f"> **Empate!** Nova rodada: **vez de** {p.p1.mention}. Tempo acaba {prazo}.")
    return _embed(desc, COR_EMPATE, THUMB_EMPATE[op], IMAGEM_EMPATE, _rodape(p))


def embed_resultado(p, venc, perd, op_v, op_p):
    """Um embed só, na cor de quem venceu: desafiante = azul (GIF AZUL de vitória),
    adversário = vermelho (GIF BLACK FLASH da mesma jogada, ex.: 'PEDRA X PAPEL, PAPEL WIN')."""
    desc = (_cabecalho(p)
            + f"> 🏆 **Vencedor:** {venc.mention} — {_nome(op_v)}\n"
            + f"> 💀 **Perdedor:** {perd.mention} — {_nome(op_p)}\n"
            + f"> {_nome(op_v)} vence {_nome(op_p)}. Disputa encerrada.")
    if venc.id == p.p1.id:
        return _embed(desc, COR_DESAFIANTE, THUMB_VITORIA[op_v], IMAGEM_VITORIA, _rodape(p))
    return _embed(desc, COR_ADVERSARIO, THUMB_DERROTA[op_p], IMAGEM_DERROTA, _rodape(p))


def embed_tempo(p, atrasado, outro):
    desc = (_cabecalho(p)
            + f"> ⌛ {atrasado.mention} demorou mais de {TEMPO_ESCOLHA} segundos para escolher.\n"
            + f"> 🗡️ {outro.mention} recebe **um golpe garantido** — conta **apenas o dano**, sem efeitos adicionais "
              "(atordoamento, sangramento, redução de atributos ou outros efeitos secundários).\n"
            + "> Disputa encerrada.")
    return _embed(desc, p.cor(outro), p.thumb(outro), IMAGEM_TEMPO, _rodape(p))     # cor de quem ganhou o golpe


def _noop(*_a, **_k):
    return None


def view_escolhas(p):
    v = discord.ui.View(timeout=None)      # o tempo é controlado aqui (o timeout da View reinicia com cliques de terceiros)
    for op, (nome, emoji) in OPCOES.items():
        b = discord.ui.Button(label=nome, emoji=emoji, style=discord.ButtonStyle.secondary,
                              custom_id=f"{PREFIXO}{p.id}:{p.rodada}:{op}")
        b.callback = _noop                 # o clique é roteado pelo bot.py (on_interaction)
        v.add_item(b)
    return v


def view_posturas(p):
    """Botões das posturas (até escolher)."""
    v = discord.ui.View(timeout=None)
    if p.op_postura is None:
        for op, (nome, emoji) in OPCOES.items():
            b = discord.ui.Button(label=f"Postura: {nome}", emoji=emoji, style=discord.ButtonStyle.secondary,
                                  custom_id=f"{PREFIXO}{p.id}:postura:{op}", row=0)
            b.callback = _noop
            v.add_item(b)
    return v


def _embed_postura(desc, thumb, imagem):
    import adaptacao                       # midia(): link direto ou arquivo local como anexo
    e = discord.Embed(title=TITULO_POSTURA, description=desc, colour=discord.Colour(COR_DESAFIANTE))
    if thumb:
        e.set_thumbnail(url=thumb)
    nome = "postura_" + "".join(c if c.isalnum() else "_" for c in Path(str(imagem or "x")).stem.lower())
    img = adaptacao.midia(imagem, nome)    # um nome por arquivo: imagens de posturas diferentes nunca se trocam
    if img:
        e.set_image(url=img)
    e.set_footer(text=f"Variável: {VAR_POSTURA} · {TEMPO_ESCOLHA}s para escolher")
    return e


def embed_postura_pergunta(p):
    return _embed_postura(
        f"> 🏆 {p.p1.mention}, você venceu o Jokenpô!\n"
        f"> 🥋 **Qual postura deseja ativar?**\n"
        f"> {_nome('pedra')} · {_nome('papel')} · {_nome('tesoura')}\n"
        f"> Tempo acaba <t:{int(p.prazo)}:R>.",
        THUMB_MENU, IMAGEM_POSTURA_PERGUNTA)


def embed_postura_ativada(p, op):
    return _embed_postura(f"> 🥋 {p.p1.mention} ativou a postura {_nome(op)}.",
                          GIF_OPCAO[op], IMAGEM_POSTURA[op])


def embed_postura_tempo(p):
    return _embed_postura(f"> ⌛ {p.p1.mention} não escolheu uma postura a tempo. Nenhuma postura foi ativada.",
                          THUMB_MENU, None)


# ------------------------------------------------------------------ temporizador
def _armar_tempo(p):
    """Reinicia o prazo da etapa atual. Chamar sempre com p.lock adquirido (ou antes de publicar a partida)."""
    p.passo += 1
    p.prazo = time.time() + TEMPO_ESCOLHA
    if p.timer and not p.timer.done():
        p.timer.cancel()
    p.timer = asyncio.get_running_loop().create_task(_expirar(p, p.passo))


async def _expirar(p, passo):
    await asyncio.sleep(TEMPO_ESCOLHA)
    async with p.lock:
        if p.etapa == "fim" or p.passo != passo:   # alguém escolheu a tempo (a etapa mudou)
            return
        if p.etapa == "postura":                   # o que não foi escolhido a tempo não é gravado
            _encerrar(p)
            try:
                principal = embed_postura_ativada(p, p.op_postura) if p.op_postura else embed_postura_tempo(p)
                es = _embeds_postura(p, principal)
                await p.msg_postura.edit(embeds=es, attachments=_anexos(es), view=None)
            except discord.HTTPException:
                log.warning("jokenpo %s: não consegui fechar o menu de postura", p.id)
            return
        atrasado = p.da_vez()
        outro = p.outro(atrasado)
        _encerrar(p)
        try:
            await p.msg.edit(embed=embed_tempo(p, atrasado, outro), view=None)
        except discord.HTTPException:
            log.warning("jokenpo %s: não consegui editar o menu no fim do tempo", p.id)


def _encerrar(p):
    p.etapa = "fim"
    p.passo += 1
    _PARTIDAS.pop(p.id, None)
    if p.timer and not p.timer.done() and p.timer is not asyncio.current_task():
        p.timer.cancel()


# ------------------------------------------------------------------ comando
def _embeds_postura(p, principal):
    return [principal] + ([p.embed_adapt] if p.embed_adapt is not None else [])


def _anexos(embeds):
    import adaptacao
    return adaptacao.arquivos(*embeds)


def postura_atual(d):
    v = str(d.get(VAR_POSTURA, "") or "").strip().lower()
    return v if v in OPCOES else None


async def _status(bot, message, say):
    import adaptacao
    membro = message.mentions[0] if message.mentions else message.author
    d = await bot.base.load_scope("user", str(membro.id))
    op = postura_atual(d)
    e = _embed_postura(f"> 🥋 Postura de {membro.mention}: {_nome(op) if op else '**Nenhuma**'}",
                       GIF_OPCAO[op] if op else THUMB_MENU, IMAGEM_POSTURA[op] if op else None)
    embeds = [e]
    try:
        embeds.append(await adaptacao.status_de(bot, membro))
    except adaptacao.ErroConfig as ex:
        log.warning("jokenpo status: %s", ex)
    await message.reply(embeds=embeds, files=_anexos(embeds), mention_author=False)


async def handle(bot, message, say):
    partes = message.content.split()
    if len(partes) > 1 and partes[1].lower() == "status":
        return await _status(bot, message, say)
    alvo = next((m for m in message.mentions if m.id != message.author.id), None)
    if alvo is None:
        if any(m.id == message.author.id for m in message.mentions):
            return await say(message, "❌ Você não pode desafiar a si mesmo.")
        return await say(message, "❌ Marque quem você quer desafiar: `!jokenpo @adversário`.")
    if alvo.bot:
        return await say(message, "❌ Bots não jogam Jokenpô.")
    p = Partida(message.author, alvo)
    p.canal = message.channel
    _armar_tempo(p)
    _PARTIDAS[p.id] = p
    try:
        p.msg = await message.channel.send(content=f"{p.p1.mention} vs {p.p2.mention}", embed=embed_menu(p),
                                           view=view_escolhas(p),
                                           allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
    except Exception:
        _encerrar(p)
        raise


def eh_jokenpo(cid):
    return cid.startswith(PREFIXO)


async def _privado(interaction, texto, embed=None):
    try:
        await interaction.response.send_message(texto, embed=embed, ephemeral=True)
    except discord.HTTPException:
        pass


async def gravar_postura(bot, uid, op):
    """Grava a postura na variável de usuário que os comandos do CC leem ($getUserVar[jogo])."""
    async with bot.locks.setdefault(uid, asyncio.Lock()):
        await bot.base.upsert_many([("user", str(uid), VAR_POSTURA, op)])


async def _atualizar_postura(interaction, p):
    """Redesenha a mensagem privada; fecha quando a postura foi escolhida."""
    if p.op_postura is not None:
        _encerrar(p)
        view = None
    else:
        view = view_posturas(p)
    principal = embed_postura_ativada(p, p.op_postura) if p.op_postura else embed_postura_pergunta(p)
    es = _embeds_postura(p, principal)
    await interaction.response.edit_message(embeds=es, attachments=_anexos(es), view=view)


async def _postura(bot, interaction, p, op):
    u = interaction.user
    if u.id != p.p1.id:
        return await _privado(interaction, f"🚫 Só {p.p1.mention} (desafiante e vencedor) escolhe a postura.")
    async with p.lock:
        if p.etapa != "postura":
            return await _privado(interaction, "⚠️ Essa disputa já foi encerrada.")
        if p.op_postura is not None:
            return await _privado(interaction, "⚠️ Você já escolheu a postura.")
        try:
            await gravar_postura(bot, u.id, op)
        except Exception:
            log.exception("jokenpo %s: falha ao gravar a postura", p.id)
            return await _privado(interaction, "❌ Não consegui salvar a postura. Tente de novo.")
        p.op_postura = op
        await _atualizar_postura(interaction, p)


async def on_component(bot, interaction):
    try:
        _, pid, rodada, op = interaction.data.get("custom_id", "").split(":")
        pid = int(pid)
        rodada = rodada if rodada == "postura" else int(rodada)
    except ValueError:
        return await _privado(interaction, "⚠️ Essa disputa já foi encerrada.")
    p = _PARTIDAS.get(pid)
    if p is None or op not in OPCOES:
        return await _privado(interaction, "⚠️ Essa disputa já foi encerrada.")
    if rodada == "postura":
        return await _postura(bot, interaction, p, op)
    u = interaction.user
    if u.id not in (p.p1.id, p.p2.id):
        return await _privado(interaction, f"🚫 Só {p.p1.mention} e {p.p2.mention} podem jogar esta disputa.")
    async with p.lock:
        if p.etapa in ("fim", "postura"):
            return await _privado(interaction, "⚠️ Essa disputa já foi encerrada.")
        if rodada != p.rodada:
            return await _privado(interaction, "⚠️ Esse menu é de uma rodada antiga. Use o menu atual.")
        if u.id in p.escolhas:
            return await _privado(interaction, "⚠️ Você já escolheu nesta rodada.")
        if u.id != p.da_vez().id:
            return await _privado(interaction, f"⏳ Aguarde {p.p1.mention} escolher primeiro.")
        p.escolhas[u.id] = op

        if p.etapa == "p1":
            p.etapa = "p2"
            _armar_tempo(p)
            conf = _embed(f"> Você escolheu {_nome(op)}. Agora é a vez de {p.p2.mention}.",
                          p.cor(u), GIF_OPCAO[op], None, _rodape(p))
            await _privado(interaction, None, embed=conf)
            p.clique_p1 = interaction
            await p.msg.edit(embed=embed_menu(p), view=view_escolhas(p))
            return

        a, b = p.escolhas[p.p1.id], p.escolhas[p.p2.id]
        r = resultado(a, b)
        if r == 0:
            p.rodada += 1
            p.escolhas = {}
            p.etapa = "p1"
            _armar_tempo(p)
            await interaction.response.edit_message(embed=embed_empate(p, a), view=view_escolhas(p))
            return
        venc, perd, op_v, op_p = (p.p1, p.p2, a, b) if r == 1 else (p.p2, p.p1, b, a)
        final = embed_resultado(p, venc, perd, op_v, op_p)
        if venc.id != p.p1.id:
            _encerrar(p)
            await interaction.response.edit_message(embed=final, view=None)
            return
        p.etapa = "postura"                # o desafiante venceu: mensagem privada pergunta a postura (variável `jogo`)
        _armar_tempo(p)
        import adaptacao                   # Sistema de Adaptação: toda vitória do desafiante sorteia 1–5 pontos
        try:
            p.pontos = adaptacao.sortear_vitoria(p.p1)
        except adaptacao.ErroConfig as ex:
            log.warning("jokenpo %s: %s", p.id, ex)
        if p.pontos:
            final.description += (f"\n> ⎈ **A roda girou:** {p.p1.mention} ganhou `+{p.pontos}` de Adaptação "
                                  "— lance no `!adaptação` pelo botão **Adicionar**.")
        await interaction.response.edit_message(embed=final, view=None)
        if p.pontos:
            try:
                p.embed_adapt = await adaptacao.embed_ganho(bot, p.p1, p.pontos)
            except Exception:
                log.exception("jokenpo %s: falha ao montar o status de adaptação", p.id)
        try:
            es = _embeds_postura(p, embed_postura_pergunta(p))
            p.msg_postura = await p.clique_p1.followup.send(embeds=es, files=_anexos(es), view=view_posturas(p),
                                                            ephemeral=True, wait=True)
        except discord.HTTPException:
            log.warning("jokenpo %s: não consegui enviar a pergunta de postura", p.id)
            _encerrar(p)
