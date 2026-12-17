"""!quicktime — Quick-Time Event por reações (substitui o comando do CC "Quicktime Event").

Fluxo (só a staff: natives._staff):
  1. `!quicktime` responde com o botão "Preencher Quicktime" (só quem usou o comando clica);
  2. o botão abre um formulário: quantidade de emojis (1–10), tempo (5–120 s), se a ORDEM importa,
     FAKEOUT (não / nível 1–3) e modo (Coletivo / Solo);
  3. ao enviar, a mensagem vira o embed do QTE (cor #b51728; fakeout = a mesma cor mais clara, 3 níveis) com
     os emojis sorteados do servidor GUILD_EMOJIS_ID e a contagem regressiva (<t:fim:R>, o Discord atualiza sozinho);
  4. o bot acompanha as reações (bot.py -> on_reaction) e, no fim do tempo, edita o embed com o resultado
     (verde = deu certo; vermelho com ❌ = falhou), agrupando quem reagiu igual numa linha só.

Sequência (botão 🔁 opcional): N QTEs seguidos com as mesmas propriedades e emojis novos; o tempo muda `var` segundos a
cada QTE (-1 diminui, +1 aumenta, 0 = igual). O próximo começa PAUSA_SEQUENCIA s depois do anterior ser concluído; o
primeiro que falhar encerra a sequência. QTEs FALSOS no meio: campo opcional da sequência (posições fixas ou sorteadas,
nunca o 1º); passam se ninguém reagir e, se alguém reagir, falham NA HORA e encerram a sequência. O título mostra o contador (2/5…) e, no fim, "SEQUÊNCIA CONCLUÍDA!".

Regras de avaliação (só vale o estado final das reações; reação removida não conta):
  - emoji fora da sequência = falha; faltar emoji = falha; com "ordem importa", a ordem em que a pessoa reagiu
    tem de ser a exibida (certo mas em outra ordem = falha);
  - SOLO: cada jogador é avaliado sozinho; o QTE é verde se ao menos 1 acertou;
  - COLETIVO: as reações de todos são somadas (sem extras; a ordem é a da primeira reação de cada emoji);
  - FAKEOUT: ninguém deve reagir. Verde se ninguém reagiu; quem reagiu "caiu no fakeout".
O corte é o `fim` mostrado no countdown: reações depois dele são ignoradas e o resultado sai nesse instante.
As sessões vivem só na memória: se o bot reiniciar durante um QTE, a mensagem fica sem resultado.
Os cliques/formulários chegam pelo bot.py (custom_id `quicktime:<ação>:<uid>`).
"""
import asyncio
import itertools
import logging
import random
import time

import discord

log = logging.getLogger("ccpy.quicktime")

COMANDOS = {"!quicktime"}   # subcomando: !quicktime anular
PREFIXO = "quicktime:"
GUILD_EMOJIS_ID = 1134257954040860692     # servidor de onde saem os emojis sorteados

QTD_MIN, QTD_MAX = 1, 10
TEMPO_MIN, TEMPO_MAX = 5, 120             # segundos

COR_QTE = 0xB51728                        # QTE rodando
COR_OK = 0x57F287                         # verde: funcionou
COR_FALHA = 0xED4245                      # vermelho: falhou (título com ❌)
FAKE_BRANCO = {1: 0.25, 2: 0.50, 3: 0.75}  # fakeout: quanto da cor se mistura com branco (1 = mais nítido, 3 = menos)
# thumbnail do embed (placeholder: o link original do CC é assinado e pode ter expirado; troque por um link fixo)
THUMBNAIL = ("https://media.discordapp.net/attachments/1134285443047886888/1479533264795599040/"
             "2_Sem_Titulo_20260306143644.png?ex=69ac623a&is=69ab10ba&hm=ffb67c629555204e79fbd98e3ce68b3175fd1b7cc601d58ab8bae5fa704b3b40"
             "&=&format=webp&quality=lossless&width=990&height=990")
COR_ANULADO = 0x95A5A6
SEQ_MIN, SEQ_MAX = 1, 20                  # quantidade de QTEs de uma sequência (1 = sem sequência)
VAR_MAX = 60                              # variação de tempo por QTE, em segundos (±)
PAUSA_SEQUENCIA = 3                       # segundos entre um QTE concluído e o próximo da sequência
SEPARADOR = "## ⚬──────✧──────⚬"
LIMITE_DESC = 3900                        # o Discord aceita 4096 na descrição do embed

_SEQUENCIAS = set()                      # sequências em andamento
_PENDENTES = {}                          # id da mensagem de configuração -> {n, var} da sequência escolhida
_SESSOES = {}                             # id da mensagem do QTE -> Sessao
_ids = itertools.count(1)


def cor_fakeout(nivel):
    """Mistura #b51728 com branco: nível 1 (mais nítido) a 3 (menos nítido). Nível 0/inválido = cor normal."""
    f = FAKE_BRANCO.get(nivel)
    if f is None:
        return COR_QTE
    r, g, b = (COR_QTE >> 16) & 255, (COR_QTE >> 8) & 255, COR_QTE & 255
    mix = lambda c: round(c + (255 - c) * f)
    return (mix(r) << 16) | (mix(g) << 8) | mix(b)


class Sequencia:
    """Série de QTEs com as mesmas propriedades; o tempo muda `var` segundos a cada QTE. Para no primeiro que falhar."""

    def __init__(self, bot, canal, autor_id, cfg, n, var, fakes=None):
        self.bot, self.canal, self.autor_id = bot, canal, autor_id
        self.fakes = dict(fakes or {})      # posição -> nível do fakeout (QTEs falsos no meio da sequência)
        self.cfg, self.n, self.var = cfg, n, var       # cfg = formulário base (qtd, tempo, ordem, fake, modo)
        self.atual = 0
        self.ultimo_id = 0                  # id da sessão mais recente (para o !quicktime anular)
        self.canal_id = getattr(canal, "id", None)
        self.pausada = False                # entre um QTE concluído e o próximo
        self.cancelada = False
        self.tarefa = None

    def tempo_de(self, num):
        return self.cfg["tempo"] + self.var * (num - 1)


class Sessao:
    def __init__(self, autor_id, emojis, tempo, ordem, fake, modo, seq=None, num=1):
        self.seq_info, self.num = seq, num      # sequência a que pertence e posição (1..n)
        self.id = next(_ids)
        self.autor_id = autor_id
        self.emojis = list(emojis)            # str(emoji) na ordem exibida
        self.tempo, self.ordem, self.fake, self.modo = tempo, ordem, fake, modo
        self.fim = int(time.time()) + tempo
        self.reacoes = {}                     # uid -> [(seq, emoji)] na ordem em que reagiu
        self.seq = itertools.count(1)
        self.msg = None
        self.canal_id = None
        self.tarefa = None
        self.encerrada = False


# ------------------------------------------------------------------ formulário
def parse_form(v):
    """(config, erro). `v` = {custom_id do campo: texto/valor}."""
    try:
        qtd = int(str(v.get("qtd", "")).strip())
    except ValueError:
        return None, f"A quantidade de emojis deve ser um número inteiro de {QTD_MIN} a {QTD_MAX}."
    if not QTD_MIN <= qtd <= QTD_MAX:
        return None, f"A quantidade de emojis deve ser de {QTD_MIN} a {QTD_MAX}."
    bruto = str(v.get("tempo", "")).strip().lower().rstrip("s").strip()
    try:
        tempo = int(bruto)
    except ValueError:
        return None, f"O tempo deve ser em segundos, de {TEMPO_MIN} a {TEMPO_MAX} (ex.: 15)."
    if not TEMPO_MIN <= tempo <= TEMPO_MAX:
        return None, f"O tempo deve ser de {TEMPO_MIN} a {TEMPO_MAX} segundos."
    ordem = str(v.get("ordem", "nao")).lower() == "sim"
    try:
        fake = int(v.get("fake", 0) or 0)
    except ValueError:
        fake = 0
    if fake not in (0, 1, 2, 3):
        fake = 0
    modo = "solo" if str(v.get("modo", "coletivo")).lower() == "solo" else "coletivo"
    return dict(qtd=qtd, tempo=tempo, ordem=ordem, fake=fake, modo=modo), None


def parse_seq(v):
    """(config, erro) do formulário da sequência: quantidade de QTEs e variação do tempo (ex.: -1, +2, 0)."""
    try:
        n = int(str(v.get("n", "")).strip())
    except ValueError:
        return None, f"A quantidade de QTEs deve ser um inteiro de {SEQ_MIN} a {SEQ_MAX} (1 = sem sequência)."
    if not SEQ_MIN <= n <= SEQ_MAX:
        return None, f"A quantidade de QTEs deve ser de {SEQ_MIN} a {SEQ_MAX} (1 = sem sequência)."
    bruto = str(v.get("var", "")).strip().lower().replace("s", "").replace(" ", "") or "0"
    try:
        var = int(bruto)
    except ValueError:
        return None, "A variação deve ser um número inteiro de segundos (ex.: -1, +2 ou 0)."
    if abs(var) > VAR_MAX:
        return None, f"A variação deve ficar entre -{VAR_MAX} e +{VAR_MAX} segundos."
    falsos, sorteio, erro = _parse_falsos(v.get("falsos", ""), n)
    if erro:
        return None, erro
    try:
        nivel = int(v.get("nivel", 1) or 1)
    except ValueError:
        nivel = 1
    return dict(n=n, var=var, falsos=falsos, sorteio=sorteio, nivel=nivel if nivel in (1, 2, 3) else 1), None


def _parse_falsos(texto, n):
    """QTEs falsos da sequência: posições fixas (`3, 7`) ou sorteio (`?2`). A posição 1 nunca é falsa.
    Devolve (posições fixas, quantidade a sortear, erro)."""
    t = str(texto or "").strip()
    if not t:
        return [], 0, None
    if t.startswith("?"):
        try:
            k = int(t[1:].strip())
        except ValueError:
            return [], 0, "Para sortear os falsos use `?` e um número (ex.: `?2`)."
        if not 1 <= k <= n - 1:
            return [], 0, f"Dá para sortear de 1 a {n - 1} falso(s) (o 1º QTE nunca é falso)."
        return [], k, None
    try:
        pos = sorted({int(x) for x in t.replace(";", ",").replace(" ", ",").split(",") if x})
    except ValueError:
        return [], 0, "Os falsos devem ser posições separadas por vírgula (ex.: `3, 7`) ou `?2` para sortear."
    if any(not 2 <= x <= n for x in pos):
        return [], 0, f"As posições dos falsos vão de 2 a {n} (o 1º QTE nunca é falso)."
    return pos, 0, None


def definir_falsos(cfg_seq, rng=random):
    """{posição: nível} dos QTEs falsos (sorteia os `?k` agora, quando a sequência começa)."""
    pos = list(cfg_seq.get("falsos") or [])
    if cfg_seq.get("sorteio"):
        pos = rng.sample(range(2, cfg_seq["n"] + 1), cfg_seq["sorteio"])
    return {x: cfg_seq.get("nivel", 1) for x in pos}


def checar_tempos(cfg, seq):
    """Erro (str) se algum QTE da sequência sair do intervalo de tempo permitido; None se estiver tudo certo."""
    if not seq:
        return None
    ultimo = cfg["tempo"] + seq["var"] * (seq["n"] - 1)
    if not TEMPO_MIN <= ultimo <= TEMPO_MAX:
        return (f"Com variação de {seq['var']:+d}s, o QTE {seq['n']}/{seq['n']} teria {ultimo}s, "
                f"fora do limite de {TEMPO_MIN} a {TEMPO_MAX}s.")
    return None


def valores_modal(interaction):
    """{custom_id: valor} de um formulário enviado; aceita campos soltos, em linha de ação e dentro de Label
    (texto -> `value`, seleção -> primeiro de `values`)."""
    out = {}

    def andar(no):
        if isinstance(no, list):
            for x in no:
                andar(x)
        elif isinstance(no, dict):
            if no.get("custom_id") is not None and ("value" in no or "values" in no):
                vals = no.get("values")
                out[no["custom_id"]] = (vals[0] if vals else "") if vals is not None else no.get("value", "")
            for k in ("components", "component"):
                if k in no:
                    andar(no[k])

    andar(interaction.data.get("components", []) or [])
    return out


class FormSequencia(discord.ui.Modal):
    """Formulário opcional da sequência (botão 🔁 Sequência). O envio chega pelo bot.py (on_modal)."""

    def __init__(self, uid, canal=0):
        super().__init__(title="Sequência de Quick-Times", timeout=600, custom_id=f"{PREFIXO}formseq:{uid}:{canal}")
        self.add_item(discord.ui.Label(
            text="Quantos QTEs na sequência?", description=f"{SEQ_MIN} a {SEQ_MAX} (1 = sem sequência)",
            component=discord.ui.TextInput(custom_id="n", placeholder="Ex.: 5", required=True, max_length=2)))
        self.add_item(discord.ui.Label(
            text="Variação do tempo a cada QTE (segundos)", description="-1 diminui 1s por QTE · +1 aumenta · 0 = idêntico",
            component=discord.ui.TextInput(custom_id="var", placeholder="Ex.: -1", required=False, max_length=4)))
        self.add_item(discord.ui.Label(
            text="QTEs falsos (opcional)", description="Posições: 3, 7 · ou ?2 para sortear 2 · o 1º nunca é falso",
            component=discord.ui.TextInput(custom_id="falsos", placeholder="Ex.: 3, 7  ou  ?2", required=False, max_length=30)))
        self.add_item(discord.ui.Label(
            text="Nitidez dos falsos", description="Nível 1 = cor quase igual · 3 = bem clara",
            component=discord.ui.Select(custom_id="nivel", required=True, options=[
                discord.SelectOption(label="Nível 1", value="1", default=True),
                discord.SelectOption(label="Nível 2", value="2"),
                discord.SelectOption(label="Nível 3", value="3")])))


class FormQuicktime(discord.ui.Modal):
    """O envio chega pelo bot.py (on_modal); por isso o custom_id leva o id de quem abriu."""

    def __init__(self, uid, canal=0):
        super().__init__(title="Quick-Time Event", timeout=600, custom_id=f"{PREFIXO}form:{uid}:{canal}")
        self.add_item(discord.ui.Label(
            text="Quantidade de emojis", description=f"{QTD_MIN} a {QTD_MAX}",
            component=discord.ui.TextInput(custom_id="qtd", placeholder="Ex.: 4", required=True, max_length=2)))
        self.add_item(discord.ui.Label(
            text="Tempo (segundos)", description=f"{TEMPO_MIN} a {TEMPO_MAX}",
            component=discord.ui.TextInput(custom_id="tempo", placeholder="Ex.: 15", required=True, max_length=4)))
        self.add_item(discord.ui.Label(
            text="A ordem dos emojis importa?",
            component=discord.ui.Select(custom_id="ordem", required=True, options=[
                discord.SelectOption(label="Não", value="nao", default=True),
                discord.SelectOption(label="Sim — reagir na ordem exibida", value="sim")])))
        self.add_item(discord.ui.Label(
            text="Fakeout (QTE falso: ninguém deve reagir)",
            component=discord.ui.Select(custom_id="fake", required=True, options=[
                discord.SelectOption(label="Não é fakeout", value="0", default=True),
                discord.SelectOption(label="Nível 1 — cor quase igual", value="1"),
                discord.SelectOption(label="Nível 2 — cor mais clara", value="2"),
                discord.SelectOption(label="Nível 3 — cor bem clara", value="3")])))
        self.add_item(discord.ui.Label(
            text="Modo",
            component=discord.ui.Select(custom_id="modo", required=True, options=[
                discord.SelectOption(label="Coletivo — as reações de todos somam", value="coletivo", default=True),
                discord.SelectOption(label="Solo — cada um por si", value="solo")])))


# ------------------------------------------------------------------ emojis
def emojis_do_servidor(bot):
    """Emojis estáticos do servidor GUILD_EMOJIS_ID (animados exigem Nitro; emojis restritos a cargos também ficam de fora). None = bot fora do servidor."""
    g = bot.get_guild(GUILD_EMOJIS_ID)
    if g is None:
        return None
    return [e for e in g.emojis if not e.animated and getattr(e, "available", True) and not getattr(e, "roles", None)]


def sortear(pool, qtd, rng=random):
    """`qtd` emojis diferentes (str) do pool, em ordem aleatória."""
    return [str(e) for e in rng.sample(list(pool), qtd)]


# ------------------------------------------------------------------ avaliação
def _lista(s, uid):
    return [e for _, e in sorted(s.reacoes.get(uid, ()))]


def _checar(s, lista):
    """(ok, faltou, extra, ordem_errada) de uma lista de emojis reagidos."""
    faltou = [e for e in s.emojis if e not in lista]
    extra = [e for e in lista if e not in s.emojis]
    ordem_errada = bool(s.ordem and not faltou and not extra and lista != s.emojis)
    return (not faltou and not extra and not ordem_errada), faltou, extra, ordem_errada


def avaliar(s):
    """Resultado final: {'ok': bool, 'jogadores': {uid: lista}, 'coletivo': (ok, faltou, extra, ordem) | None}."""
    jogadores = {uid: _lista(s, uid) for uid in s.reacoes if s.reacoes[uid]}
    if s.fake:
        return dict(ok=not jogadores, jogadores=jogadores, coletivo=None)
    if s.modo == "solo":
        return dict(ok=any(_checar(s, lst)[0] for lst in jogadores.values()), jogadores=jogadores, coletivo=None)
    primeira = {}                                   # emoji -> menor seq entre todos
    for uid in jogadores:
        for seq, e in s.reacoes[uid]:
            primeira[e] = min(seq, primeira.get(e, seq))
    uniao = sorted(primeira, key=primeira.get)
    col = _checar(s, uniao)
    return dict(ok=col[0], jogadores=jogadores, coletivo=col)


def agrupar(jogadores):
    """Junta quem reagiu com a mesma sequência: [(lista, [uid, ...])], maiores grupos primeiro."""
    grupos = {}
    for uid, lst in jogadores.items():
        grupos.setdefault(tuple(lst), []).append(uid)
    return sorted(((list(k), v) for k, v in grupos.items()), key=lambda g: (-len(g[1]), g[1][0]))


def _detalhe(faltou, extra, ordem_errada):
    partes = []
    if faltou:
        partes.append("faltou " + " ".join(faltou))
    if extra:
        partes.append("extra " + " ".join(extra))
    if ordem_errada:
        partes.append("ordem errada")
    return " · ".join(partes)


def _mencoes(uids):
    return " ".join(f"<@{u}>" for u in uids)


def linhas_resultado(s, res):
    """Linhas do resultado, um grupo por linha (quem reagiu igual fica junto)."""
    if not res["jogadores"]:
        return ["*Ninguém reagiu.*"]
    linhas = []
    for lst, uids in agrupar(res["jogadores"]):
        marcados = " ".join(lst)
        if s.fake:
            linhas.append(f"{_mencoes(uids)} — {marcados} ❌ caiu no fakeout")
        elif s.modo == "solo":
            ok, f, x, o = _checar(s, lst)
            linhas.append(f"{_mencoes(uids)} — {marcados} " + ("✅" if ok else "❌ " + _detalhe(f, x, o)))
        else:
            linhas.append(f"{_mencoes(uids)} — {marcados}")
    if res["coletivo"] is not None:
        ok, f, x, o = res["coletivo"]
        linhas.append("**Somados:** " + ("✅ sequência completa" if ok else "❌ " + _detalhe(f, x, o)))
    return linhas


def _cortar(linhas, limite=LIMITE_DESC):
    out, tam = [], 0
    for i, ln in enumerate(linhas):
        if tam + len(ln) + 1 > limite:
            out.append(f"*…e mais {len(linhas) - i} linha(s).*")
            break
        out.append(ln)
        tam += len(ln) + 1
    return out


# ------------------------------------------------------------------ embeds
def _tabela(emojis):
    return f"{SEPARADOR}\n# {' '.join(emojis)}\n{SEPARADOR}"


def _regras(s):
    ordem = "na ordem exibida" if s.ordem else "em qualquer ordem"
    modo = "todos juntos" if s.modo == "coletivo" else "cada um por si"
    txt = f"{'Coletivo' if s.modo == 'coletivo' else 'Solo'} ({modo}) · reaja {ordem}"
    if s.seq_info:
        txt += f" · 🔁 Sequência {s.num}/{s.seq_info.n} ({s.seq_info.var:+d}s por QTE)"
    return txt


def _contador(s):
    return f" ({s.num}/{s.seq_info.n})" if s.seq_info else ""


def embed_rodando(s):
    # o fakeout é igual ao QTE de verdade: só a cor é mais clara (não entrega nada no texto)
    e = discord.Embed(title="🔥 **QUICK-TIME EVENT!** 🔥" + _contador(s), colour=discord.Colour(cor_fakeout(s.fake)),
                      description=(f"Reajam com os emojis abaixo!\n{_tabela(s.emojis)}\n"
                                   f"⏳ Termina <t:{s.fim}:R> (<t:{s.fim}:T>)"))
    e.set_footer(text=_regras(s))
    e.set_thumbnail(url=THUMBNAIL)
    return e


def embed_resultado(s, res):
    if s.fake:
        titulo = "✅ FAKEOUT! Ninguém caiu" if res["ok"] else "❌ FAKEOUT! Caíram na pegadinha"
    else:
        titulo = "✅ QUICK-TIME CONCLUÍDO!" if res["ok"] else "❌ QUICK-TIME FALHOU!"
    titulo += _contador(s)
    sq = s.seq_info
    if sq and res["ok"] and s.num == sq.n:
        titulo = f"🏆 SEQUÊNCIA CONCLUÍDA! ({sq.n}/{sq.n})"
    cabeca = ("🎭 Era um **fakeout** (ninguém deveria reagir). Os emojis eram:" if s.fake
              else "⏱️ **Tempo acabado!** Os emojis eram:")
    corpo = "\n".join(_cortar(linhas_resultado(s, res)))
    if sq and not res["ok"]:
        corpo += "\n\n🛑 **Sequência encerrada.**"
    elif sq and s.num < sq.n:
        corpo += f"\n\n➡️ Próximo QTE ({s.num + 1}/{sq.n}) em {PAUSA_SEQUENCIA}s — {sq.tempo_de(s.num + 1)}s no relógio."
    e = discord.Embed(title=titulo, colour=discord.Colour(COR_OK if res["ok"] else COR_FALHA),
                      description=f"{cabeca}\n{_tabela(s.emojis)}\n{corpo}")
    e.set_footer(text=_regras(s))
    e.set_thumbnail(url=THUMBNAIL)
    return e


def embed_anulado(s, quem):
    e = discord.Embed(title="🚫 QUICK-TIME ANULADO" + _contador(s), colour=discord.Colour(COR_ANULADO),
                      description=f"Anulado por {quem.mention}. Nenhum resultado será contado."
                                  + (" A sequência foi cancelada." if s.seq_info else ""))
    e.set_thumbnail(url=THUMBNAIL)
    return e


def embed_configurar(autor, canal=0, seq=None):
    destino = f"\nO Quick-Time será enviado em <#{canal}> (essa mensagem some ao enviar)." if canal else ""
    sq = ""
    if seq:
        if seq.get("sorteio"):
            falsos = f"{seq['sorteio']} sorteado(s) (nível {seq['nivel']})"
        elif seq.get("falsos"):
            falsos = f"{', '.join(map(str, seq['falsos']))} (nível {seq['nivel']})"
        else:
            falsos = ""
        sq = (f"\n🔁 **Sequência:** {seq['n']} QTEs, variação de {seq['var']:+d}s por QTE "
              "(para no primeiro que falhar)." + (f"\n🎭 **QTEs falsos:** {falsos}. O fakeout do formulário é ignorado na sequência." if falsos else ""))
    return discord.Embed(
        title="⚡ Quick-Time Event", colour=discord.Colour(COR_QTE),
        description=f"{autor.mention}, clique em **Preencher Quicktime** para escolher a quantidade de emojis, "
                    f"o tempo, a ordem, o fakeout e o modo. Opcional: **🔁 Sequência**.{sq}{destino}")


def view_configurar(uid, canal=0):
    """`canal` = id do canal de destino (0 = o próprio canal do comando)."""
    v = discord.ui.View(timeout=None)
    b = discord.ui.Button(style=discord.ButtonStyle.danger, label="Preencher Quicktime", emoji="📝",
                          custom_id=f"{PREFIXO}abrir:{uid}:{canal}")

    async def _noop(interaction):          # o clique é tratado em on_interaction (bot.py)
        return
    b.callback = _noop
    v.add_item(b)
    b2 = discord.ui.Button(style=discord.ButtonStyle.secondary, label="Sequência", emoji="🔁",
                           custom_id=f"{PREFIXO}seq:{uid}:{canal}")
    b2.callback = _noop
    v.add_item(b2)
    return v


# ------------------------------------------------------------------ comando, formulário, reações
async def handle(bot, message, say, staff_ok):
    if not staff_ok:
        return await say(message, "🚫 Só a staff (Command Makers, Testers, Donos, ADM, Moderador…) pode usar o `!quicktime`.")
    partes = message.content.split()
    if len(partes) > 1 and partes[1].lower() in ("anular", "cancelar"):
        return await anular(bot, message, say, partes[2] if len(partes) > 2 else None)
    destino = 0
    if len(partes) > 1:                      # !quicktime <#canal | id>: envia o QTE em outro canal (efeito surpresa)
        destino = canal_de(partes[1])
        if not destino:
            return await say(message, "❌ Canal inválido. Use `!quicktime #canal` ou `!quicktime <id do canal>`.")
        erro = checar_canal(bot, message.guild, destino)
        if erro:
            return await say(message, erro)
    pool = emojis_do_servidor(bot)
    if pool is None:
        return await say(message, f"❌ O bot não está no servidor dos emojis (`{GUILD_EMOJIS_ID}`).")
    if not pool:
        return await say(message, "❌ O servidor dos emojis não tem emojis estáticos disponíveis.")
    await message.reply(embed=embed_configurar(message.author, destino), view=view_configurar(message.author.id, destino),
                        mention_author=False)


def canal_de(texto):
    """Id de canal a partir de `<#id>` ou do número puro; 0 se não for."""
    t = (texto or "").strip()
    if t.startswith("<#") and t.endswith(">"):
        t = t[2:-1]
    return int(t) if t.isdigit() and 15 <= len(t) <= 22 else 0


def checar_canal(bot, guild, canal_id):
    """Mensagem de erro (str) se o bot não puder mandar o QTE nesse canal; None se estiver tudo certo."""
    ch = bot.get_channel(canal_id)
    if ch is None or getattr(ch, "guild", None) is None or (guild is not None and ch.guild.id != guild.id):
        return "❌ Não encontrei esse canal neste servidor."
    if not hasattr(ch, "send"):
        return "❌ Esse canal não aceita mensagens."
    p = ch.permissions_for(ch.guild.me)
    if not (p.view_channel and p.send_messages and p.embed_links):
        return f"❌ Não tenho permissão de enviar embeds em <#{canal_id}>."
    return None


async def anular(bot, message, say, canal_arg=None):
    """!quicktime anular [canal]: anula o QTE mais recente em andamento (sem canal: o do canal atual; se não houver,
    o mais recente do bot, já que o QTE pode ter sido enviado de outro canal). Se ele fizer parte de uma sequência,
    a sequência inteira é cancelada (inclusive durante a pausa entre dois QTEs)."""
    cands = [(x.id, x.canal_id, x) for x in _SESSOES.values() if not x.encerrada]
    cands += [(q.ultimo_id, q.canal_id, q) for q in _SEQUENCIAS if q.pausada and not q.cancelada]
    if canal_arg:
        alvo = canal_de(canal_arg)
        cands = [c for c in cands if c[1] == alvo]
    else:
        aqui = [c for c in cands if c[1] == getattr(message.channel, "id", None)]
        cands = aqui or cands
    if not cands:
        return await say(message, "Não há nenhum Quick-Time em andamento" + (" nesse canal." if canal_arg else "."))
    _, canal_id, alvo = max(cands, key=lambda c: c[0])
    if isinstance(alvo, Sequencia):               # pausa entre dois QTEs: só cancela a sequência
        alvo.cancelada = True
        if alvo.tarefa:
            alvo.tarefa.cancel()
        _SEQUENCIAS.discard(alvo)
        return await say(message, f"🚫 Sequência anulada durante a pausa (<#{canal_id}>).")
    s = alvo
    s.encerrada = True
    _SESSOES.pop(s.msg.id, None)
    if s.tarefa:
        s.tarefa.cancel()
    if s.seq_info:
        s.seq_info.cancelada = True
        _SEQUENCIAS.discard(s.seq_info)
    try:
        await s.msg.edit(embed=embed_anulado(s, message.author), view=None)
    except discord.HTTPException:
        log.warning("não consegui editar o quicktime anulado (mensagem apagada?)")
    await say(message, f"🚫 Quick-Time mais recente anulado (<#{s.canal_id}>)." + (" Sequência cancelada." if s.seq_info else ""))


async def _privado(interaction, texto):
    try:
        await interaction.response.send_message(texto, ephemeral=True)
    except discord.HTTPException:
        pass


def _canal_destino(custom_id):
    """Canal de destino gravado no custom_id (`quicktime:<ação>:<uid>:<canal>`); 0 = mesmo canal."""
    try:
        return int(custom_id.split(":")[3])
    except (IndexError, ValueError):
        return 0


def _uid(custom_id):
    try:
        return int(custom_id.split(":")[2])
    except (IndexError, ValueError):
        return None


async def on_component(bot, interaction):
    """Botões da configuração: Preencher Quicktime (quicktime:abrir:<uid>:<canal>) e Sequência (quicktime:seq:...)."""
    cid = interaction.data.get("custom_id", "")
    uid = _uid(cid)
    acao = cid.split(":")[1] if cid.count(":") >= 1 else ""
    if uid is None or acao not in ("abrir", "seq"):
        return await _privado(interaction, "⚠️ Botão antigo. Use `!quicktime` de novo.")
    if interaction.user.id != uid:
        return await _privado(interaction, "🚫 Só quem usou o `!quicktime` pode preencher este formulário.")
    form = FormSequencia if acao == "seq" else FormQuicktime
    await interaction.response.send_modal(form(uid, _canal_destino(cid)))


async def _on_modal_seq(bot, interaction, uid, destino):
    """Formulário da sequência: guarda a escolha e redesenha a mensagem de configuração."""
    cfg, erro = parse_seq(valores_modal(interaction))
    if erro:
        return await _privado(interaction, f"❌ {erro}")
    mid = getattr(interaction.message, "id", None)
    if cfg["n"] == 1:
        _PENDENTES.pop(mid, None)
        cfg = None
    else:
        while len(_PENDENTES) >= 50:         # formulários abandonados não acumulam na memória
            _PENDENTES.pop(next(iter(_PENDENTES)))
        _PENDENTES[mid] = cfg
    await interaction.response.edit_message(embed=embed_configurar(interaction.user, destino, cfg),
                                            view=view_configurar(uid, destino))


async def on_modal(bot, interaction):
    """Envio do formulário (quicktime:form:<uid>:<canal>): valida, sorteia e inicia o QTE (ou a sequência)."""
    cid = interaction.data.get("custom_id", "")
    uid = _uid(cid)
    if uid is None:
        return await _privado(interaction, "⚠️ Formulário antigo. Use `!quicktime` de novo.")
    if interaction.user.id != uid:
        return await _privado(interaction, "🚫 Só quem usou o `!quicktime` pode usar este formulário.")
    destino = _canal_destino(cid)
    if cid.split(":")[1] == "formseq":
        return await _on_modal_seq(bot, interaction, uid, destino)
    cfg, erro = parse_form(valores_modal(interaction))
    if erro:
        return await _privado(interaction, f"❌ {erro} Clique no botão para preencher de novo.")
    mid = getattr(interaction.message, "id", None)
    cfg_seq = _PENDENTES.get(mid)
    erro = checar_tempos(cfg, cfg_seq)
    if erro:
        return await _privado(interaction, f"❌ {erro} Ajuste o tempo ou a sequência.")
    pool = emojis_do_servidor(bot)
    if pool is None:
        return await _privado(interaction, f"❌ O bot não está no servidor dos emojis (`{GUILD_EMOJIS_ID}`).")
    if len(pool) < cfg["qtd"]:
        return await _privado(interaction, f"❌ O servidor só tem {len(pool)} emoji(s) estático(s); peça no máximo {len(pool)}.")
    if destino:
        erro = checar_canal(bot, interaction.guild, destino)
        if erro:
            return await _privado(interaction, erro)
    _PENDENTES.pop(mid, None)
    seq = None
    if cfg_seq:
        seq = Sequencia(bot, None, uid, cfg, cfg_seq["n"], cfg_seq["var"], definir_falsos(cfg_seq))
        seq.atual = 1
    # na sequência o fakeout do formulário é ignorado: só vale o campo "QTEs falsos" (e o 1º nunca é falso)
    s = Sessao(uid, sortear(pool, cfg["qtd"]), cfg["tempo"], cfg["ordem"], seq.fakes.get(1, 0) if seq else cfg["fake"],
               cfg["modo"], seq, 1)
    if destino:                              # outro canal: manda lá e apaga o formulário (nada denuncia o QTE aqui)
        await _privado(interaction, f"✅ Quick-Time enviado em <#{destino}>. Para anular: `!quicktime anular`.")
        canal = bot.get_channel(destino)
        s.msg = await canal.send(embed=embed_rodando(s))
        s.canal_id = destino
        try:
            await interaction.message.delete()
        except discord.HTTPException:
            pass
    else:
        await interaction.response.edit_message(embed=embed_rodando(s), view=None)
        s.msg = interaction.message
        s.canal_id = getattr(interaction, "channel_id", None) or getattr(s.msg.channel, "id", None)
        canal = getattr(s.msg, "channel", None)
    if seq:
        seq.canal, seq.canal_id = canal, s.canal_id
        _SEQUENCIAS.add(seq)
    _ativar(s)


def _ativar(s):
    _SESSOES[s.msg.id] = s
    if s.seq_info:
        s.seq_info.ultimo_id = s.id
    s.tarefa = asyncio.create_task(_encerrar_depois(s))


async def _encerrar_depois(s):
    try:
        await asyncio.sleep(max(0.0, s.fim - time.time()))     # até o zero exato do countdown (<t:fim:R>)
        await finalizar(s)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("erro ao encerrar o quicktime")


async def finalizar(s):
    if s.encerrada:
        return
    s.encerrada = True
    _SESSOES.pop(s.msg.id, None)
    res = avaliar(s)
    try:
        await s.msg.edit(embed=embed_resultado(s, res), view=None)
    except discord.HTTPException:
        log.warning("não consegui editar o resultado do quicktime (mensagem apagada?)")
    sq = s.seq_info
    if sq is None:
        return
    if res["ok"] and s.num < sq.n and not sq.cancelada:
        sq.pausada = True
        sq.tarefa = asyncio.create_task(_proximo(sq, s.num + 1))
    else:                                    # falhou, terminou ou foi cancelada
        _SEQUENCIAS.discard(sq)


async def _proximo(sq, num):
    """Clona o QTE anterior (mesmas propriedades, emojis novos) com o tempo ajustado pela variação."""
    try:
        await asyncio.sleep(PAUSA_SEQUENCIA)
        if sq.cancelada:
            return
        pool = emojis_do_servidor(sq.bot)
        c = sq.cfg
        if not pool or len(pool) < c["qtd"]:
            await sq.canal.send("❌ Não consegui sortear emojis para o próximo QTE; a sequência foi encerrada.")
            _SEQUENCIAS.discard(sq)
            return
        s = Sessao(sq.autor_id, sortear(pool, c["qtd"]), sq.tempo_de(num), c["ordem"], sq.fakes.get(num, 0), c["modo"], sq, num)
        sq.atual, sq.pausada = num, False
        s.canal_id = sq.canal_id
        s.msg = await sq.canal.send(embed=embed_rodando(s))
        _ativar(s)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("erro ao iniciar o próximo QTE da sequência")
        _SEQUENCIAS.discard(sq)


async def on_reaction(bot, payload, adicionou):
    """Reação adicionada/removida (on_raw_reaction_add/remove do bot.py)."""
    s = _SESSOES.get(payload.message_id)
    if s is None or s.encerrada or payload.user_id == getattr(bot.user, "id", None):
        return
    if time.time() > s.fim:                  # passou do zero do countdown: não conta, mesmo antes de encerrar
        return
    if adicionou and getattr(getattr(payload, "member", None), "bot", False):
        return
    emoji = str(payload.emoji)
    lista = s.reacoes.setdefault(payload.user_id, [])
    if adicionou:
        if all(e != emoji for _, e in lista):
            lista.append((next(s.seq), emoji))
        if s.fake:                           # fakeout: reagiu = caiu; encerra na hora, sem esperar o tempo
            if s.tarefa:
                s.tarefa.cancel()
            await finalizar(s)
    else:
        s.reacoes[payload.user_id] = [(n, e) for n, e in lista if e != emoji]
