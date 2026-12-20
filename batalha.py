"""Timer de Batalha: relógio de xadrez para PvP entre dois jogadores num canal (!timer, !passar/!passarturno/!pt, !aplicarefeito).

Dois modos:
  - DAILY (`!timer daily @adversário`): formato oficial, sem formulário (DAILY_TEMPO por jogador, Ação Rápida DAILY_RAPIDA).
    É o ÚNICO que dá XP e conta no limite de LUTAS_POR_DIA a cada 24 h.
  - LUTA CASUAL (`!timer iniciar @adversário`): botão "Configurar luta" -> formulário (tempo, Ação Rápida). Sem XP e fora do limite.
Reset de status (o mesmo do !rst): na Daily é OBRIGATÓRIO e automático para os dois; na casual cada jogador escolhe por botão
(RESET_S; sem resposta = mantém). Só depois disso o status inicial da luta é lido.
Jogador: o adversário precisa clicar em Aceitar. Admin marcando dois jogadores: começa direto.
Fluxo:
  - cada um tem o seu relógio; só o da vez desce. `!passar` desconta o tempo usado, conta o turno (geral e do jogador),
    dá o bônus de Ação Rápida, roda os efeitos, lê o HP dos dois e re-envia o embed. HP + HPextra <= 0 encerra a luta.
  - relógio zerado, desistência, `!timer encerrar` (2/2 ou admin) ou HP 0 -> fim (Daily: XP por calcular_xp) e log em CANAL_LOG.
  - `!timer anular` (admin) encerra sem XP e sem contar no limite diário.
  - pausas: voto 2/2 ou admin; `!aplicarefeito` pausa por até PAUSA_EFEITO_S (volta ao aplicar o efeito);
    `!timer pausar forçar` (emergência) volta quando quem pausou mandar mensagem ou reagir em qualquer canal (atividade()).
Estado: memória + espelho em .cache/batalhas.json (nada no Supabase). Depois de reiniciar, a luta volta PAUSADA.
Supabase por luta: 2 leituras no início, 2 por `!passar` (HP dos dois), 2 no fim; escrita só de efeitos, XP e limite diário.
Os cliques/formulários chegam pelo bot.py (custom_id `batalha:<ação>:...`).
"""
import asyncio
import itertools
import json
import logging
import re
import time
from pathlib import Path

import discord

import reset_status
from ccpy import levels
from ccpy.util import fmt, is_number, num

log = logging.getLogger("ccpy.batalha")

PASSAR = {"!passar", "!passarturno", "!pt"}
TIMER = {"!timer", "!batalha", "!batalhar"}     # !batalha e !batalhar = atalhos do !timer
COMANDOS = TIMER | {"!aplicarefeito"} | PASSAR
PREFIXO = "batalha:"
CANAL_LOG = 1583983293169143828
ARQUIVO = Path(__file__).resolve().parent / ".cache" / "batalhas.json"
ADMIN = 4                              # member_level do bot.py: 4 = Administrador, 5 = Command Creator

TEMPO_PADRAO = 20                      # minutos de cada jogador, se a staff não mudou (!timer padrao)
TEMPO_MAX = 240                        # minutos: teto até para admin
ESCOPO_CFG = ("server", "pvp")         # variável `tempo_padrao`
DAILY_TEMPO = 25 * 60                  # Daily: segundos de cada jogador
DAILY_RAPIDA = (100, 30)               # Daily: passar em menos de 100 s devolve 30 s
PAUSA_EFEITO_S = 60                    # !aplicarefeito pausa o relógio por até isso (ou até o efeito ser aplicado)
ACEITE_S = 120                         # tempo para aceitar o desafio / clicar no botão de configurar
RESET_S = 60                           # prazo para os jogadores responderem se querem resetar o status (casual)
VOTO_S = 120                           # pausar/retomar/encerrar entre jogadores: os 2 votos dentro deste prazo

LUTAS_POR_DIA, JANELA_S = 3, 24 * 3600
VAR_JANELA, VAR_LUTAS = "pvp_janela", "pvp_lutas"

# ---------------- XP: % da barra do nível de cada jogador (levels.add_xp_pct) ----------------
XP_BASE, XP_PISO, XP_TETO, XP_VENCEDOR = 1.0, 0.5, 20.0, 1.5
XP_DURACAO = (15, 50, 4.0)             # minutos ativos: 0 pontos até 15, +4 em 50 (cap; a Daily tem 25 min por jogador)
XP_TURNOS = (10, 40, 3.0)              # turnos gerais válidos: 0 até 10, +3 em 40
TURNO_VALIDO_S = 30                    # turno mais curto que isso não conta para o XP
XP_ACIRRADA = (0.30, 0.90, 4.0)        # gasto médio dos dois: 0 até 30%, +4 em 90%
XP_JUSTA = (0.10, 0.60, 4 / 3, -2.0)   # diferença de status final: até 10% = +1,33; 60% ou mais = -2
XP_LEVEL = -0.3                        # por nível de diferença
VALIDA_MIN, VALIDA_TURNOS = 5, 4       # abaixo disso a luta não dá XP nem gasta o limite diário

# efeito: chave do formulário -> (nome, variável, variável do máximo)
STATUS_EFEITO = {"hp": ("HP", "hp", "hpmaximo"), "chakra": ("Chakra", "chakra", "chmaximo"),
                 "defesa": ("Defesa", "defesa", None), "dano": ("Dano", "danoextra", None), "subs": ("Subs", "subs", None)}
CORES = (0x000A6F, 0xD20000)           # p1 azul, p2 vermelho (como no Jokenpô)
BOLINHAS = ("🔵", "🔴")
COR_FIM, COR_ANULADA, COR_PAUSA = 0xF1C40F, 0x95A5A6, 0x95A5A6
EMO_HP, EMO_CHAKRA, EMO_SUBS = ("<:health:1567891366300753960>", "<:Chakra:1567818753142685716>",
                                "<:substituicao:1567890117870489620>")
NOME_MODO = {"daily": "Daily", "casual": "Luta casual"}
CAUSAS = {"tempo": "⌛ O relógio de {quem} zerou", "hp": "💀 O HP de {quem} chegou a 0", "desistencia": "🏳️ {quem} desistiu",
          "encerrada": "🛑 Encerrada", "anulada": "🚫 Anulada"}


# ------------------------------------------------------------------ regras (puras)
def _n(d, k):
    v = d.get(k)
    return num(v) if v is not None and is_number(str(v)) else 0.0


def recursos(d):
    """HP total, Chakra total e Subs de um jogador (variáveis do CC)."""
    return {"hp": _n(d, "hp") + _n(d, "hpextra"), "chakra": _n(d, "chakra") + _n(d, "chakraextra"), "subs": _n(d, "subs")}


def caiu(d):
    return _n(d, "hp") + _n(d, "hpextra") <= 0


def nota(ini, fim):
    """Quanto sobrou (0 a 1), média de HP/Chakra/Subs em relação ao início. Recurso que começou em 0 não conta."""
    partes = [min(1.0, max(0.0, fim[k] / ini[k])) for k in ini if ini[k] > 0]
    return sum(partes) / len(partes) if partes else 1.0


def _linear(x, de, ate, pontos):
    return 0.0 if x <= de else pontos if x >= ate else pontos * (x - de) / (ate - de)


def calcular_xp(minutos, turnos_validos, ini, fim, niveis, vencedor):
    """{"valida", "pct": [p0, p1], "partes": [(nome, pontos)]}. ini/fim/niveis: um por jogador; vencedor: 0 ou 1."""
    if minutos < VALIDA_MIN or turnos_validos < VALIDA_TURNOS:
        return {"valida": False, "pct": [0.0, 0.0], "partes": []}
    notas = [nota(ini[i], fim[i]) for i in (0, 1)]
    gasto = 1 - sum(notas) / 2
    diff = abs(notas[0] - notas[1])
    de, ate, maximo, minimo = XP_JUSTA
    justa = maximo if diff <= de else minimo if diff >= ate else maximo + (minimo - maximo) * (diff - de) / (ate - de)
    partes = [("Base", XP_BASE), ("Duração", _linear(min(minutos, XP_DURACAO[1]), *XP_DURACAO)),
              ("Turnos", _linear(turnos_validos, *XP_TURNOS)), ("Acirrada", _linear(gasto, *XP_ACIRRADA)),
              ("Justa", justa), ("Level", XP_LEVEL * abs(niveis[0] - niveis[1]) + 0.0)]
    soma = max(XP_PISO, sum(p for _, p in partes))
    pct = [round(min(XP_TETO, soma * (XP_VENCEDOR if i == vencedor else 1)), 2) for i in (0, 1)]
    return {"valida": True, "pct": pct, "partes": partes}


def vencedor_por_status(ini, fim, tempos):
    """Quem tem mais status sobrando; empate -> quem tem mais tempo no relógio; empate total -> p1."""
    a, b = nota(ini[0], fim[0]), nota(ini[1], fim[1])
    if abs(a - b) > 1e-9:
        return 0 if a > b else 1
    return 1 if tempos[1] > tempos[0] else 0


def limite(d, agora):
    """(lutas com recompensa já usadas na janela, início da janela ou None se não há janela aberta)."""
    janela = _n(d, VAR_JANELA)
    if not janela or agora - janela >= JANELA_S:
        return 0, None
    return int(_n(d, VAR_LUTAS)), janela


def aplicar_mudancas(d, mudancas):
    """Aplica [(variável, valor, variável do máximo)] em `d` (atualiza) e devolve [(variável, texto)] para gravar.
    Valor positivo de HP/Chakra não passa do máximo (nem tira quem já estava acima)."""
    out = {}
    for var, valor, vmax in mudancas:
        atual = _n(d, var)
        novo = atual + valor
        teto = _n(d, vmax) if vmax else 0
        if valor > 0 and teto > 0:
            novo = min(novo, max(atual, teto))
        d[var] = out[var] = fmt(round(novo, 4))
    return list(out.items())


def parse_tempo(txt, padrao, admin):
    """Minutos do formulário -> (segundos, erro)."""
    t = (txt or "").strip().replace(",", ".")
    if not t:
        return padrao * 60, None
    if not is_number(t) or float(t) <= 0:
        return None, "O tempo precisa ser um número de minutos maior que 0."
    m = float(t)
    if not admin and m > padrao:
        return None, f"Jogadores podem usar no máximo {padrao} minutos (o padrão da staff). Só admin aumenta."
    if m > TEMPO_MAX:
        return None, f"O máximo é {TEMPO_MAX} minutos."
    return int(m * 60), None


def parse_rapida(sim, x, y):
    """Ação Rápida -> ((X segundos, Y segundos) | None, erro)."""
    if sim != "sim":
        return None, None
    x, y = (x or "").strip(), (y or "").strip()
    if not (x.isdigit() and y.isdigit() and 0 < int(x) <= 600 and 0 < int(y) <= 600):
        return None, "Com Ação Rápida, preencha X e Y em segundos (1 a 600)."
    return (int(x), int(y)), None


def parse_efeito(v):
    """Valores do formulário de efeito -> (efeito, erro)."""
    nome = (v.get("nome") or "").strip()[:60]
    dur = (v.get("duracao") or "").strip()
    status = v.get("status") or "nenhum"
    qtd = (v.get("valor") or "").strip().replace(",", ".")
    if not nome:
        return None, "Dê um nome ao efeito."
    if not dur.isdigit() or not 1 <= int(dur) <= 99:
        return None, "A duração precisa ser de 1 a 99 turnos."
    if status == "nenhum" and qtd:
        return None, "Escolha qual status muda (ou deixe a quantidade em branco para ser só uma contagem)."
    if status != "nenhum" and not is_number(qtd):
        return None, "Informe quanto o status muda a cada tique (ex.: -100, +50, 0.1)."
    return {"nome": nome, "dur": int(dur), "modo": "geral" if v.get("modo") == "geral" else "alvo",
            "status": None if status == "nenhum" else status, "valor": float(qtd) if status != "nenhum" else None}, None


def mmss(seg):
    seg = max(0, int(seg))
    h, r = divmod(seg, 3600)
    return f"{h}:{r // 60:02d}:{r % 60:02d}" if h else f"{r // 60:02d}:{r % 60:02d}"


# ------------------------------------------------------------------ estado
class Luta:
    SALVAR = ("canal", "guild", "ids", "modo", "tempo", "vez", "inicio_turno", "geral", "turnos", "rapida", "efeitos", "usados",
              "ini", "niveis", "historico", "inicio", "pausado_total", "pausada", "pausa_desde", "msg_id")

    def __init__(self, canal, guild, ids, segundos, rapida, ini, niveis, agora, modo="casual"):
        self.canal, self.guild, self.ids, self.modo = canal, guild, list(ids), modo
        self.tempo = [float(segundos), float(segundos)]
        self.vez, self.inicio_turno, self.geral, self.turnos = 0, agora, 0, [0, 0]
        self.rapida = list(rapida) if rapida else None
        self.efeitos, self.usados = [], []        # ativos ({nome, alvo, dur, modo, status, valor}) e nomes de todos
        self.ini, self.niveis = ini, list(niveis)
        self.historico = []                       # [índice de quem passou, segundos do turno]
        self.inicio, self.pausado_total, self.pausada, self.pausa_desde = agora, 0.0, False, None
        self.motivo, self.pausou, self.pausa_id = None, None, 0   # motivo: normal | efeito | forcada
        self.msg_id = None
        self.passo, self.timer, self.votos, self.ultimo_status = 0, None, {}, None
        self.lock = asyncio.Lock()
        self.fim = False

    def idx(self, uid):
        return self.ids.index(uid) if uid in self.ids else None

    def restante(self, i, agora):
        if i == self.vez and not self.pausada:
            return self.tempo[i] - (agora - self.inicio_turno)
        return self.tempo[i]

    def passar(self, agora):
        """Fecha o turno da vez. Devolve (índice de quem passou, segundos usados, bônus da Ação Rápida)."""
        i, usado = self.vez, agora - self.inicio_turno
        bonus = self.rapida[1] if self.rapida and usado < self.rapida[0] else 0
        self.tempo[i] = max(0.0, self.tempo[i] - usado) + bonus
        self.turnos[i] += 1
        self.geral += 1
        self.historico.append([i, round(usado, 1)])
        self.vez, self.inicio_turno = 1 - i, agora
        self.votos.clear()
        return i, usado, bonus

    def tique(self, quem_passou):
        """Desce os efeitos ('geral' em todo passe, 'alvo' no fim do turno do alvo).
        Devolve ({índice: [(variável, valor, máximo)]}, nomes que acabaram)."""
        mudancas, acabaram = {0: [], 1: []}, []
        for e in self.efeitos:
            if e["modo"] == "geral" or e["alvo"] == quem_passou:
                e["dur"] -= 1
                if e["status"]:
                    _, var, vmax = STATUS_EFEITO[e["status"]]
                    mudancas[e["alvo"]].append((var, e["valor"], vmax))
        acabaram = [e["nome"] for e in self.efeitos if e["dur"] <= 0]
        self.efeitos = [e for e in self.efeitos if e["dur"] > 0]
        return mudancas, acabaram

    def pausar(self, agora, motivo="normal", por=None):
        """Pausa (ou troca o motivo de uma pausa já em curso). Devolve True se o relógio estava rodando."""
        rodando = not self.pausada
        if rodando:
            self.tempo[self.vez] = max(0.0, self.restante(self.vez, agora))
            self.pausada, self.pausa_desde, self.inicio_turno = True, agora, None
        self.motivo, self.pausou = motivo, por
        self.pausa_id += 1
        self.votos.clear()
        return rodando

    def retomar(self, agora):
        if not self.pausada:
            return False
        self.pausado_total += agora - self.pausa_desde
        self.pausada, self.pausa_desde, self.inicio_turno = False, None, agora
        self.motivo, self.pausou = None, None
        self.votos.clear()
        return True

    def ativo(self, agora):
        """Segundos de luta sem contar pausas."""
        return (agora - self.inicio) - self.pausado_total - ((agora - self.pausa_desde) if self.pausada else 0)

    def validos(self):
        return sum(1 for _, s in self.historico if s >= TURNO_VALIDO_S)

    def votar(self, acao, i, agora):
        """Voto de um combatente. True quando os dois votaram a mesma ação dentro de VOTO_S."""
        v = {k: ts for k, ts in self.votos.get(acao, {}).items() if agora - ts < VOTO_S}
        v[i] = agora
        self.votos[acao] = v
        return len(v) == 2

    def ajustar(self, i, delta, agora):
        if i == self.vez and not self.pausada:
            self.tempo[i], self.inicio_turno = self.restante(i, agora), agora
        self.tempo[i] = max(0.0, self.tempo[i] + delta)

    def to_dict(self):
        return {k: getattr(self, k) for k in self.SALVAR}

    @classmethod
    def from_dict(cls, d, salvo_em):
        """Restaura do arquivo sempre PAUSADA: o tempo em que o bot ficou desligado não conta para ninguém."""
        lu = cls(d["canal"], d["guild"], d["ids"], 0, None, d["ini"], d["niveis"], d["inicio"])
        for k in cls.SALVAR:
            setattr(lu, k, d.get(k, getattr(lu, k)))
        lu.pausar(salvo_em)
        return lu


_LUTAS = {}                # canal -> Luta
_PENDENTES = {}            # id -> desafio ainda sem relógio (configurar / aceitar)
_IDS = itertools.count(1)
_PADRAO = {}               # cache do tempo padrão (minutos), lido uma vez do banco
_FORCADAS = {}             # uid de quem fez a pausa de emergência -> canal da luta


def luta_de(uid):
    return next((lu for lu in _LUTAS.values() if uid in lu.ids), None)


def salvar():
    """Espelha as lutas em andamento no arquivo local (troca atômica)."""
    try:
        ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
        tmp = ARQUIVO.with_suffix(".tmp")
        tmp.write_text(json.dumps({"salvo_em": time.time(), "lutas": [lu.to_dict() for lu in _LUTAS.values()]}), "utf-8")
        tmp.replace(ARQUIVO)
    except OSError:
        log.exception("não consegui salvar %s", ARQUIVO)


def restaurar(bot=None):
    """Chamado na partida do bot: traz as lutas do arquivo, pausadas."""
    try:
        dados = json.loads(ARQUIVO.read_text("utf-8"))
    except FileNotFoundError:
        return 0
    except (OSError, ValueError):
        log.exception("arquivo de batalhas ilegível: %s", ARQUIVO)
        return 0
    for d in dados.get("lutas", []):
        try:
            lu = Luta.from_dict(d, dados.get("salvo_em") or time.time())
            _LUTAS[lu.canal] = lu
        except (KeyError, TypeError, ValueError):
            log.warning("batalha ignorada (arquivo antigo ou corrompido): %r", d)
    if _LUTAS:
        log.info("%d batalha(s) restaurada(s), pausadas", len(_LUTAS))
    return len(_LUTAS)


async def tempo_padrao(bot):
    if "min" not in _PADRAO:
        d = await bot.base.load_scope(*ESCOPO_CFG)
        v = _n(d, "tempo_padrao")
        _PADRAO["min"] = int(v) if v > 0 else TEMPO_PADRAO
    return _PADRAO["min"]


# ------------------------------------------------------------------ Discord: embeds e envio
def _m(uid):
    return f"<@{uid}>"


def _num(v):
    return levels.n(v) if v >= 0 else "-" + levels.n(-v)


def _status_linhas(r, fim=None):
    """HP / Chakra / Subs um por linha; com `fim`, mostra início → fim."""
    out = []
    for emo, k in ((EMO_HP, "hp"), (EMO_CHAKRA, "chakra"), (EMO_SUBS, "subs")):
        out.append(f"{emo} {_num(r[k])}" + (f" → **{_num(fim[k])}**" if fim else ""))
    return "\n".join(out)


def _motivo_pausa(lu):
    if lu.motivo == "efeito":
        return f"✨ Aplicando um efeito: volta ao aplicar ou <t:{int(lu.pausa_desde + PAUSA_EFEITO_S)}:R>."
    if lu.motivo == "forcada":
        return f"🚨 Pausa de emergência de {_m(lu.pausou)}: volta quando quem pausou mandar uma mensagem ou reagir."
    return "Use `!timer retomar` (os dois, ou um admin) para continuar."


def embed_turno(lu, agora=None):
    agora = agora or time.time()
    if lu.pausada:
        desc = f"## ⏸️ Pausada\n{_motivo_pausa(lu)}"
        cor = COR_PAUSA
    else:
        fim = int(agora + lu.restante(lu.vez, agora))
        desc = f"## 🎯 Vez de {_m(lu.ids[lu.vez])}\nO relógio zera <t:{fim}:R> · terminou? `!pt`"
        cor = CORES[lu.vez]
    e = discord.Embed(title=f"⏱️ {NOME_MODO[lu.modo]} · Turno {lu.geral + 1}", description=desc, colour=discord.Colour(cor))
    for i, uid in enumerate(lu.ids):
        seta = "▶️ " if i == lu.vez and not lu.pausada else ""
        valor = f"{_m(uid)}\n⏳ `{mmss(lu.restante(i, agora))}`"
        if lu.ultimo_status:
            valor += "\n" + _status_linhas(lu.ultimo_status[i])
        e.add_field(name=f"{seta}{BOLINHAS[i]} {lu.turnos[i]} turno(s)", value=valor, inline=True)
    if lu.efeitos:
        e.add_field(name="✨ Efeitos", value="\n".join(f"• {_efeito_txt(lu, ef)}" for ef in lu.efeitos)[:1024], inline=False)
    rodape = [f"Ação Rápida: passe em < {lu.rapida[0]}s = +{lu.rapida[1]}s"] if lu.rapida else []
    e.set_footer(text=" · ".join(rodape + ["!aplicarefeito", "!timer pausar", "!ajuda batalha"]))
    return e


def _efeito_txt(lu, e):
    muda = f" · {STATUS_EFEITO[e['status']][0]} {e['valor']:+g}" if e["status"] else ""
    conta = "a cada turno" if e["modo"] == "geral" else "turnos do alvo"
    return f"**{e['nome']}** → {_m(lu.ids[e['alvo']])}{muda} · {e['dur']} turno(s) ({conta})"


async def _canal(bot, cid):
    return bot.get_channel(cid) or await bot.fetch_channel(cid)


async def enviar_turno(bot, lu, ping=True):
    """Apaga o embed anterior e envia o novo (marca o jogador da vez)."""
    try:
        ch = await _canal(bot, lu.canal)
    except discord.HTTPException:
        log.warning("batalha: canal %s sumiu", lu.canal)
        return
    if lu.msg_id:
        try:
            await ch.get_partial_message(lu.msg_id).delete()
        except discord.HTTPException:
            pass
    msg = await ch.send(content=_m(lu.ids[lu.vez]) if ping and not lu.pausada else None, embed=embed_turno(lu),
                        allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
    lu.msg_id = msg.id
    salvar()


async def atualizar_turno(bot, lu):
    """Edita o embed atual (pausa, efeito, ajuste de tempo): não polui o canal. Se ele sumiu, envia outro."""
    salvar()
    try:
        ch = await _canal(bot, lu.canal)
        if lu.msg_id:
            await ch.get_partial_message(lu.msg_id).edit(embed=embed_turno(lu))
            return
    except discord.HTTPException:
        pass
    await enviar_turno(bot, lu, ping=False)


# ------------------------------------------------------------------ relógio
def armar(bot, lu):
    """(Re)cria a tarefa que encerra a luta quando o relógio da vez zera. Chamar com lu.lock (ou antes de publicar)."""
    lu.passo += 1
    if lu.timer and not lu.timer.done() and lu.timer is not asyncio.current_task():
        lu.timer.cancel()
    lu.timer = None
    if lu.pausada or lu.fim:
        return
    lu.timer = asyncio.get_running_loop().create_task(_estourar(bot, lu, lu.passo, lu.restante(lu.vez, time.time())))


async def _estourar(bot, lu, passo, espera):
    await asyncio.sleep(max(0.0, espera))
    async with lu.lock:
        if lu.fim or lu.pausada or lu.passo != passo:
            return
        try:
            await finalizar(bot, lu, "tempo", quem=[lu.ids[lu.vez]])
        except Exception:
            log.exception("batalha: falha ao encerrar por tempo no canal %s", lu.canal)


async def _fim_pausa_efeito(bot, lu, pausa_id):
    """Ninguém aplicou o efeito em PAUSA_EFEITO_S: o relógio volta sozinho."""
    await asyncio.sleep(PAUSA_EFEITO_S)
    async with lu.lock:
        if lu.fim or not lu.pausada or lu.motivo != "efeito" or lu.pausa_id != pausa_id:
            return
        lu.retomar(time.time())
        armar(bot, lu)
        await atualizar_turno(bot, lu)


async def atividade(bot, uid):
    """Chamado pelo bot.py a cada mensagem/reação: desfaz a pausa de emergência de quem a fez."""
    canal = _FORCADAS.pop(uid, None)
    if canal is None:
        return
    lu = _LUTAS.get(canal)
    if lu is None:
        return
    async with lu.lock:
        if lu.fim or lu.motivo != "forcada" or lu.pausou != uid:
            return
        lu.retomar(time.time())
        armar(bot, lu)
        await enviar_turno(bot, lu)


# ------------------------------------------------------------------ leitura / escrita do status
async def ler_e_aplicar(bot, lu, mudancas=None):
    """Lê os 2 jogadores (2 leituras). Quem tem mudança de efeito é lido e gravado sob o lock do jogador."""
    out = []
    for i, uid in enumerate(lu.ids):
        ms = (mudancas or {}).get(i)
        if not ms:
            out.append(await bot.base.load_scope("user", str(uid)))
            continue
        async with bot.locks.setdefault(uid, asyncio.Lock()):
            d = await bot.base.load_scope("user", str(uid))
            rows = aplicar_mudancas(d, ms)
            await bot.base.upsert_many([("user", str(uid), k, v) for k, v in rows])
        out.append(d)
    lu.ultimo_status = [recursos(d) for d in out]
    return out


# ------------------------------------------------------------------ fim
async def finalizar(bot, lu, causa, vencedor=None, ds=None, por=None, quem=()):
    """Único caminho de saída. Chamar com lu.lock. causa: tempo | hp | desistencia | encerrada | anulada.
    quem: ids citados na causa (de quem o relógio zerou, quem caiu, quem desistiu); por: admin que encerrou/anulou.
    Só a Daily dá XP e conta no limite diário."""
    agora = time.time()
    if lu.fim:
        return
    lu.fim = True
    if not lu.pausada:
        lu.tempo[lu.vez] = max(0.0, lu.restante(lu.vez, agora))
    ativo = lu.ativo(agora)
    _LUTAS.pop(lu.canal, None)
    armar(bot, lu)                                # fim=True: só cancela a tarefa
    salvar()
    xp, linhas_xp, fim = None, [], lu.ultimo_status
    if causa != "anulada":
        try:
            ds = ds or await ler_e_aplicar(bot, lu)
        except Exception:                         # sem os status não dá para calcular: anuncia mesmo assim, sem XP
            log.exception("batalha: não consegui ler os status no fim (canal %s)", lu.canal)
            linhas_xp = ["❌ Não consegui ler os status no banco: ninguém recebeu XP (veja o log)."]
            ds = None
        if ds is not None:
            fim = [recursos(d) for d in ds]
            if vencedor is None:
                vencedor = vencedor_por_status(lu.ini, fim, lu.tempo)
            if lu.modo == "daily":
                xp = calcular_xp(ativo / 60, lu.validos(), lu.ini, fim, lu.niveis, vencedor)
                for i, uid in enumerate(lu.ids):
                    linhas_xp.append(await _recompensar(bot, uid, ds[i], xp, i, agora, lu.inicio))
    await _anunciar(bot, lu, (causa, quem, por), vencedor, fim, xp, linhas_xp, ativo, agora)


async def _recompensar(bot, uid, d, xp, i, agora, inicio):
    if not xp["valida"]:
        return f"{_m(uid)} · sem XP (luta curta demais)"
    usadas, janela = limite(d, agora)
    if usadas >= LUTAS_POR_DIA:
        return f"{_m(uid)} · sem XP: {LUTAS_POR_DIA}/{LUTAS_POR_DIA} Dailies (libera <t:{int(janela + JANELA_S)}:R>)"
    pct = xp["pct"][i]
    try:
        async with bot.locks.setdefault(uid, asyncio.Lock()):
            res = await levels.add_xp_pct(bot.base, uid, pct)
            await bot.base.upsert_many([("user", str(uid), VAR_JANELA, fmt(int(janela or inicio))),
                                        ("user", str(uid), VAR_LUTAS, str(usadas + 1))])
    except Exception:
        log.exception("batalha: falha ao dar XP a %s", uid)
        return f"{_m(uid)} · ❌ não consegui dar o XP (veja o log)"
    sobe = f" · ⬆️ nível **{res['level']}**" if res["level"] > res["old_level"] else ""
    return f"{_m(uid)} · **+{str(pct).replace('.', ',')}%** da barra{sobe} · Daily {usadas + 1}/{LUTAS_POR_DIA}"


def _conta_txt(xp):
    return " · ".join(f"{nome} {p:+.2f}".replace(".", ",") for nome, p in xp["partes"])


def embed_resultado(lu, motivo, vencedor, fim, xp, linhas_xp, ativo, agora, detalhado=False):
    causa, quem, por = motivo
    anulada = causa == "anulada"
    cab = CAUSAS[causa].format(quem=" e ".join(_m(u) for u in quem))
    cab += f" por {_m(por)}" if por else " em comum acordo" if causa == "encerrada" else ""
    desc = f"### 🏁 {cab}"
    if not anulada and vencedor is not None:
        desc += f"\n🏆 {_m(lu.ids[vencedor])} venceu"
        if causa in ("tempo", "encerrada"):
            desc += "\n-# Decidido pelo HP, Chakra e Subs que sobraram em relação ao início."
    cor = COR_ANULADA if anulada else CORES[vencedor] if vencedor is not None else COR_FIM
    e = discord.Embed(title=f"⏱️ {NOME_MODO[lu.modo]} encerrada" + (" · log" if detalhado else ""), description=desc,
                      colour=discord.Colour(cor))
    for i, uid in enumerate(lu.ids):
        if anulada or vencedor is None:
            nome = f"{BOLINHAS[i]} Jogador {i + 1}"
        else:
            nome = "🏆 Vencedor" if i == vencedor else "💀 Perdedor"
        valor = f"{_m(uid)} · {lu.turnos[i]} turno(s)"
        if fim:
            valor += "\n" + _status_linhas(lu.ini[i], fim[i])
        if detalhado:
            ts = [s for j, s in lu.historico if j == i]
            valor += (f"\n⏳ relógio `{mmss(lu.tempo[i])}`\n📈 média/turno `{mmss(sum(ts) / len(ts)) if ts else '—'}`"
                      f"\n🎚️ nível {lu.niveis[i]}")
        e.add_field(name=nome, value=valor, inline=True)
    e.add_field(name="📋 Partida", inline=False,
                value=f"⏱️ `{mmss(agora - lu.inicio)}` (ativa `{mmss(ativo)}`) · <t:{int(lu.inicio)}:t> → <t:{int(agora)}:t>\n"
                      f"🔁 {lu.geral} turnos gerais ({lu.validos()} válidos)")
    if detalhado and lu.usados:
        e.add_field(name="✨ Efeitos usados", value=", ".join(lu.usados)[:1024], inline=False)
    if anulada:
        e.add_field(name="✨ XP", value="Anulada: ninguém recebe XP e não conta no limite diário.", inline=False)
    elif lu.modo != "daily":
        e.add_field(name="✨ XP", value="Luta casual: não dá XP nem conta no limite diário. Para XP, use `!timer daily`.", inline=False)
    elif linhas_xp:
        e.add_field(name="✨ XP", value="\n".join(linhas_xp)[:1024], inline=False)
    if xp is not None and xp["valida"]:
        e.set_footer(text=f"Conta: {_conta_txt(xp)} · vencedor ×{XP_VENCEDOR:g} · teto {XP_TETO:g}%".replace(".", ","))
    return e


async def _anunciar(bot, lu, motivo, vencedor, fim, xp, linhas_xp, ativo, agora):
    args = (lu, motivo, vencedor, fim, xp, linhas_xp, ativo, agora)
    nome_canal = lu.canal
    try:
        ch = await _canal(bot, lu.canal)
        nome_canal = getattr(ch, "name", lu.canal)
        if lu.msg_id:
            try:
                await ch.get_partial_message(lu.msg_id).delete()
            except discord.HTTPException:
                pass
        await ch.send(embed=embed_resultado(*args), allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning("batalha: não consegui mandar o resultado no canal %s", lu.canal)
    try:
        logch = await _canal(bot, CANAL_LOG)
        e = embed_resultado(*args, detalhado=True)
        conta = f"{e.footer.text} · " if e.footer and e.footer.text else ""
        e.set_footer(text=f"{conta}#{nome_canal} · {lu.canal}")
        await logch.send(embed=e, allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        log.warning("batalha: não consegui mandar o log no canal %s", CANAL_LOG)


# ------------------------------------------------------------------ passar o turno
async def passar(bot, lu, forcado_por=None):
    """Chamar com lu.lock."""
    i, usado, bonus = lu.passar(time.time())
    mudancas, acabaram = lu.tique(i)
    ds = await ler_e_aplicar(bot, lu, mudancas)
    caidos = [j for j in (0, 1) if caiu(ds[j])]
    if caidos:
        venc = 1 - caidos[0] if len(caidos) == 1 else None
        return await finalizar(bot, lu, "hp", venc, ds, quem=[lu.ids[j] for j in caidos])
    armar(bot, lu)
    avisos = []
    if bonus:
        avisos.append(f"⚡ Ação Rápida: {_m(lu.ids[i])} passou em {usado:.0f}s e ganhou **+{bonus}s**")
    if acabaram:
        avisos.append("✨ Acabou: " + ", ".join(f"**{n}**" for n in acabaram))
    if forcado_por:
        avisos.append(f"🛠️ Turno passado por {_m(forcado_por)}")
    if avisos:                                    # vai junto do embed (uma mensagem só)
        ch = await _canal(bot, lu.canal)
        await ch.send("\n".join(f"-# {a}" for a in avisos), allowed_mentions=discord.AllowedMentions.none())
    await enviar_turno(bot, lu)


# ------------------------------------------------------------------ comandos
def _admin(member, level_of):
    return level_of(member) >= ADMIN


def _alvo(message, args):
    if message.mentions:
        return message.mentions[0].id
    for a in args:
        if re.fullmatch(r"\d{15,21}", a):
            return int(a)
    return None


async def handle(bot, message, cmd, args, level_of, say):
    adm = _admin(message.author, level_of)
    lu = _LUTAS.get(message.channel.id)
    if cmd in PASSAR:
        if lu is None:
            return await say(message, "Não há batalha com timer neste canal.")
        async with lu.lock:
            if lu.fim:
                return
            if lu.pausada:
                return await say(message, f"⏸️ A luta está pausada. {_motivo_pausa(lu)}")
            if message.author.id != lu.ids[lu.vez]:
                return await say(message, f"⏳ Não é a sua vez: é de {_m(lu.ids[lu.vez])}.")
            return await passar(bot, lu)
    if cmd == "!aplicarefeito":
        return await _cmd_efeito(bot, message, lu, adm, args, say)
    sub = args[0].lower() if args else ""
    resto = args[1:]
    if sub in ("iniciar", "start", "comecar", "começar", "casual"):
        return await _cmd_iniciar(bot, message, adm, say, "casual")
    if sub in ("daily", "diario", "diário"):
        return await _cmd_iniciar(bot, message, adm, say, "daily")
    if sub in ("limite", "lutas"):
        uid = _alvo(message, resto) or message.author.id
        usadas, janela = limite(await bot.base.load_scope("user", str(uid)), time.time())
        libera = f" · renova <t:{int(janela + JANELA_S)}:R>" if janela else ""
        return await say(message, f"⚔️ {_m(uid)}: **{max(0, LUTAS_POR_DIA - usadas)}/{LUTAS_POR_DIA}** Dailies com XP disponíveis{libera}.")
    if sub in ("resetlimite", "zerarlimite"):
        if not adm:
            return await say(message, "🚫 Só admin.")
        uid = _alvo(message, resto)
        if uid is None:
            return await say(message, "Uso: `!timer resetlimite @jogador`")
        async with bot.locks.setdefault(uid, asyncio.Lock()):
            await bot.base.upsert_many([("user", str(uid), VAR_JANELA, "0"), ("user", str(uid), VAR_LUTAS, "0")])
        return await say(message, f"♻️ Limite de Dailies de {_m(uid)} zerado.")
    if sub in ("padrao", "padrão"):
        if not resto:
            return await say(message, f"⏱️ Tempo padrão das lutas casuais: **{await tempo_padrao(bot)} min** por jogador.")
        if not adm:
            return await say(message, "🚫 Só admin muda o tempo padrão.")
        if not resto[0].isdigit() or not 1 <= int(resto[0]) <= TEMPO_MAX:
            return await say(message, f"Uso: `!timer padrao <minutos>` (1 a {TEMPO_MAX}).")
        await bot.base.upsert_many([(*ESCOPO_CFG, "tempo_padrao", resto[0])])
        _PADRAO["min"] = int(resto[0])
        return await say(message, f"✅ Tempo padrão das lutas casuais: **{resto[0]} min** por jogador.")
    if lu is None:
        return await say(message, "Não há batalha com timer neste canal. Comece com `!timer daily @adversário` (veja `!ajuda batalha`).")
    async with lu.lock:
        if lu.fim:
            return
        return await _cmd_luta(bot, message, lu, sub, resto, adm, say)


async def _cmd_luta(bot, message, lu, sub, resto, adm, say):
    """Subcomandos de uma luta em andamento (com lu.lock)."""
    agora, eu = time.time(), lu.idx(message.author.id)
    if sub in ("ver", "status", ""):
        return await enviar_turno(bot, lu, ping=False)
    if sub in ("efeitos",):
        if not lu.efeitos:
            return await say(message, "Nenhum efeito ativo.")
        return await say(message, "\n".join(f"`{n}.` {_efeito_txt(lu, e)}" for n, e in enumerate(lu.efeitos, 1)))
    if eu is None and not adm:
        return await say(message, "🚫 Só os dois combatentes ou um admin.")
    if sub in ("desistir", "render"):
        if eu is None:
            return await say(message, "Só quem está lutando pode desistir.")
        return await finalizar(bot, lu, "desistencia", 1 - eu, quem=[message.author.id])
    if sub in ("removerefeito", "tirarefeito"):
        n = int(resto[0]) if resto and resto[0].isdigit() else 0
        if not 1 <= n <= len(lu.efeitos):
            return await say(message, "Uso: `!timer removerefeito <nº>` (veja `!timer efeitos`).")
        e = lu.efeitos.pop(n - 1)
        await atualizar_turno(bot, lu)
        return await say(message, f"🗑️ Efeito **{e['nome']}** removido.")
    if sub == "pausar" and resto and resto[0].lower() in ("forcar", "forçar", "forcado", "forçado", "emergencia", "emergência"):
        if lu.pausada and lu.motivo == "forcada":
            return await say(message, "A luta já está em pausa de emergência.")
        lu.pausar(agora, "forcada", message.author.id)
        _FORCADAS[message.author.id] = lu.canal
        armar(bot, lu)
        return await atualizar_turno(bot, lu)
    if sub in ("pausar", "retomar", "encerrar"):
        # admin age direto; admin que está lutando só encerra direto apontando o vencedor (sem isso, vota como jogador)
        direto = adm and (eu is None or sub != "encerrar" or bool(resto))
        if sub == "pausar" and lu.pausada and lu.motivo != "efeito":
            return await say(message, "A luta já está pausada.")
        if sub == "retomar" and not lu.pausada:
            return await say(message, "A luta já está rodando.")
        if not direto and not lu.votar(sub, eu, agora):
            return await say(message, f"🗳️ {_m(message.author.id)} pediu para **{sub}** a luta. "
                                      f"{_m(lu.ids[1 - eu])}, confirme com `!timer {sub}` em até {VOTO_S // 60} min.")
        if sub == "encerrar":
            venc = lu.idx(_alvo(message, resto)) if direto else None
            return await finalizar(bot, lu, "encerrada", venc, por=message.author.id if direto else None)
        if sub == "pausar":
            lu.pausar(agora)
            armar(bot, lu)
            return await atualizar_turno(bot, lu)
        lu.retomar(agora)
        armar(bot, lu)
        return await enviar_turno(bot, lu)
    if not adm:
        return await say(message, "🚫 Só admin. Veja `!ajuda batalha`.")
    if sub in ("anular", "cancelar"):
        return await finalizar(bot, lu, "anulada", por=message.author.id)
    if sub in ("turno", "forcarturno", "forçarturno"):
        if lu.pausada:
            return await say(message, "A luta está pausada; retome antes.")
        return await passar(bot, lu, forcado_por=message.author.id)
    if sub == "tempo":
        i = lu.idx(_alvo(message, resto))
        val = next((t for t in resto if re.fullmatch(r"[+-]?\d{1,4}(?:[.,]\d+)?", t)), None)
        if i is None or val is None:
            return await say(message, "Uso: `!timer tempo @jogador +5` (soma minutos), `-5` (tira) ou `10` (define).")
        m = float(val.replace(",", ".")) * 60
        lu.ajustar(i, m if val[0] in "+-" else m - lu.restante(i, agora), agora)
        armar(bot, lu)
        return await atualizar_turno(bot, lu)
    return await say(message, "Subcomando desconhecido. Veja `!ajuda batalha`.")


async def _cmd_iniciar(bot, message, adm, say, modo):
    outros = list({m.id: m for m in message.mentions if m.id != message.author.id}.values())
    if any(m.bot for m in outros):
        return await say(message, "❌ Bots não lutam.")
    cmd = "daily" if modo == "daily" else "iniciar"
    if adm and len(outros) >= 2:
        p1, p2, forcado = outros[0], outros[1], True
    elif len(outros) == 1:
        p1, p2, forcado = message.author, outros[0], False
    else:
        return await say(message, f"Uso: `!timer {cmd} @adversário` · admin: `!timer {cmd} @p1 @p2`.")
    erro = _livre(message.channel.id, (p1.id, p2.id))
    if erro:
        return await say(message, erro)
    while len(_PENDENTES) >= 50:                 # desafios abandonados não acumulam
        _PENDENTES.pop(next(iter(_PENDENTES)))
    pid = next(_IDS)
    p = _PENDENTES[pid] = {"ids": (p1.id, p2.id), "forcado": forcado, "autor": message.author.id, "admin": adm, "modo": modo,
                           "canal": message.channel.id, "guild": message.guild.id, "ts": time.time()}
    if modo == "daily":                          # formato oficial: sem formulário
        p.update(segundos=DAILY_TEMPO, rapida=DAILY_RAPIDA)
        if forcado:
            _PENDENTES.pop(pid, None)
            await message.reply(embed=_embed_desafio(p), mention_author=False)
            return await _comecar(bot, None, p)
        return await message.reply(content=_m(p2.id), embed=_embed_desafio(p), view=_view_aceite(pid), mention_author=False,
                                   allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
    await tempo_padrao(bot)                      # deixa em cache: o botão precisa abrir o formulário em até 3 s
    e = discord.Embed(title="⏱️ Luta casual", colour=discord.Colour(CORES[0]),
                      description=f"⚔️ {p1.mention} vs {p2.mention}\n\n{message.author.mention}, clique em **Configurar luta** "
                                  "para escolher o tempo e a Ação Rápida." + ("" if forcado else f"\nDepois, {p2.mention} precisa **aceitar**."))
    e.set_footer(text="Luta casual: não dá XP nem conta no limite diário. Para XP, use !timer daily.")
    await message.reply(embed=e, view=_view([("Configurar luta", "⚙️", f"config:{pid}", discord.ButtonStyle.primary)]),
                        mention_author=False)


def _embed_desafio(p):
    a, b = p["ids"]
    r = p["rapida"]
    regras = f"⏳ `{mmss(p['segundos'])}` para cada um" + (f"\n⚡ Passe em menos de {r[0]}s: **+{r[1]}s**" if r else "")
    if p["forcado"]:
        desc = f"⚔️ {_m(a)} vs {_m(b)}\n-# Iniciada por um admin."
    else:
        desc = f"⚔️ {_m(a)} desafiou {_m(b)}!\n{_m(b)}, aceita? Expira <t:{int(p['ts'] + ACEITE_S)}:R>."
    e = discord.Embed(title=f"⏱️ {NOME_MODO[p['modo']]}", description=desc, colour=discord.Colour(CORES[1]))
    e.add_field(name="📜 Regras", value=regras, inline=False)
    e.set_footer(text=f"Daily: dá XP e conta no limite de {LUTAS_POR_DIA} por 24 h" if p["modo"] == "daily"
                 else "Luta casual: não dá XP nem conta no limite diário")
    return e


def _view_aceite(pid):
    return _view([("Aceitar", "✅", f"aceitar:{pid}", discord.ButtonStyle.success),
                  ("Recusar", "✖️", f"recusar:{pid}", discord.ButtonStyle.danger)])


def _livre(canal, ids):
    if canal in _LUTAS:
        return "❌ Já existe uma batalha neste canal. Duas não podem ocorrer no mesmo chat."
    for uid in ids:
        if luta_de(uid):
            return f"❌ {_m(uid)} já está em uma batalha (<#{luta_de(uid).canal}>)."
    return None


def _view(botoes):
    v = discord.ui.View(timeout=None)
    for label, emoji, cid, estilo in botoes:
        b = discord.ui.Button(label=label, emoji=emoji, style=estilo, custom_id=PREFIXO + cid)
        b.callback = _noop                       # o clique é roteado pelo bot.py (on_interaction)
        v.add_item(b)
    return v


async def _noop(*_a, **_k):
    return None


async def _cmd_efeito(bot, message, lu, adm, args, say):
    """Abre o botão do formulário e pausa o relógio por até PAUSA_EFEITO_S (volta ao aplicar o efeito)."""
    if lu is None:
        return await say(message, "Não há batalha com timer neste canal.")
    if lu.idx(message.author.id) is None and not adm:
        return await say(message, "🚫 Só os dois combatentes ou um admin aplicam efeitos.")
    alvo = _alvo(message, args) or message.author.id
    if lu.idx(alvo) is None:
        return await say(message, "❌ O alvo precisa ser um dos dois combatentes: `!aplicarefeito @alvo`.")
    async with lu.lock:
        if lu.fim:
            return
        if not lu.pausada or lu.motivo == "efeito":     # outra pausa (voto, emergência) continua valendo
            lu.pausar(time.time(), "efeito")
            armar(bot, lu)
            asyncio.get_running_loop().create_task(_fim_pausa_efeito(bot, lu, lu.pausa_id))
            await atualizar_turno(bot, lu)
    await message.reply(f"✨ Efeito em {_m(alvo)}: clique para preencher (relógio pausado por até {PAUSA_EFEITO_S}s).",
                        mention_author=False, allowed_mentions=discord.AllowedMentions.none(),
                        view=_view([("Preencher efeito", "✨", f"efeito:{message.author.id}:{alvo}", discord.ButtonStyle.primary)]))


# ------------------------------------------------------------------ formulários
class FormInicio(discord.ui.Modal):
    def __init__(self, pid, padrao, admin):
        super().__init__(title="Luta casual", timeout=600, custom_id=f"{PREFIXO}form:{pid}")
        teto = f"até {TEMPO_MAX}" if admin else f"no máximo {padrao} (padrão da staff)"
        self.add_item(discord.ui.Label(text="Tempo de cada jogador (minutos)", description=teto,
                      component=discord.ui.TextInput(custom_id="tempo", default=str(padrao), required=True, max_length=5)))
        self.add_item(discord.ui.Label(text="Recompensa por Ação Rápida?",
                      description="Passar o turno rápido devolve tempo ao relógio",
                      component=discord.ui.Select(custom_id="rapida", required=True, options=[
                          discord.SelectOption(label="Não", value="nao", default=True),
                          discord.SelectOption(label="Sim", value="sim")])))
        self.add_item(discord.ui.Label(text="Passar em menos de X segundos", description="Só com Ação Rápida",
                      component=discord.ui.TextInput(custom_id="x", placeholder="Ex.: 60", required=False, max_length=3)))
        self.add_item(discord.ui.Label(text="Ganha Y segundos no relógio", description="Só com Ação Rápida",
                      component=discord.ui.TextInput(custom_id="y", placeholder="Ex.: 15", required=False, max_length=3)))


class FormEfeito(discord.ui.Modal):
    def __init__(self, autor, alvo):
        super().__init__(title="Aplicar efeito", timeout=600, custom_id=f"{PREFIXO}formefeito:{autor}:{alvo}")
        self.add_item(discord.ui.Label(text="Nome do efeito",
                      component=discord.ui.TextInput(custom_id="nome", placeholder="Ex.: Veneno", required=True, max_length=60)))
        self.add_item(discord.ui.Label(text="Duração em turnos", description="1 a 99",
                      component=discord.ui.TextInput(custom_id="duracao", placeholder="Ex.: 3", required=True, max_length=2)))
        self.add_item(discord.ui.Label(text="Quando a contagem desce?",
                      component=discord.ui.Select(custom_id="modo", required=True, options=[
                          discord.SelectOption(label="Só no fim dos turnos do alvo", value="alvo", default=True),
                          discord.SelectOption(label="Geral: a cada turno passado", value="geral")])))
        self.add_item(discord.ui.Label(text="Status que muda a cada tique", description="Nenhum = só contagem regressiva",
                      component=discord.ui.Select(custom_id="status", required=True, options=[
                          discord.SelectOption(label="Nenhum", value="nenhum", default=True)] + [
                          discord.SelectOption(label=nome, value=k) for k, (nome, _, _) in STATUS_EFEITO.items()])))
        self.add_item(discord.ui.Label(text="Quanto muda por tique", description="Ex.: -100, +50, 0.1 (vazio = só contagem)",
                      component=discord.ui.TextInput(custom_id="valor", placeholder="Ex.: -100", required=False, max_length=12)))


def valores_modal(interaction):
    import quicktime
    return quicktime.valores_modal(interaction)


async def _privado(interaction, texto):
    if interaction is None:
        return
    try:
        if interaction.response.is_done():
            await interaction.followup.send(texto, ephemeral=True)
        else:
            await interaction.response.send_message(texto, ephemeral=True)
    except discord.HTTPException:
        pass


async def on_component(bot, interaction):
    partes = interaction.data.get("custom_id", "")[len(PREFIXO):].split(":")
    acao, uid = partes[0], interaction.user.id
    if acao == "efeito" and len(partes) == 3 and all(p.isdigit() for p in partes[1:]):
        if uid != int(partes[1]):
            return await _privado(interaction, "🚫 Só quem usou o `!aplicarefeito` preenche este formulário.")
        return await interaction.response.send_modal(FormEfeito(int(partes[1]), int(partes[2])))
    pid = int(partes[1]) if len(partes) == 2 and partes[1].isdigit() else None
    p = _PENDENTES.get(pid)
    if p is None or time.time() - p["ts"] > ACEITE_S + 600:
        _PENDENTES.pop(pid, None)
        return await _privado(interaction, "⚠️ Desafio expirado. Comece de novo.")
    if acao in ("resetar", "manter"):
        return await _responder_reset(bot, interaction, pid, p, acao == "resetar")
    if acao == "config":
        if uid != p["autor"]:
            return await _privado(interaction, "🚫 Só quem usou o `!timer iniciar` configura a luta.")
        return await interaction.response.send_modal(FormInicio(pid, await tempo_padrao(bot), p["admin"]))
    if acao in ("aceitar", "recusar"):
        if uid != p["ids"][1]:
            return await _privado(interaction, f"🚫 Só {_m(p['ids'][1])} responde a este desafio.")
        if time.time() - p["ts"] > ACEITE_S:
            _PENDENTES.pop(pid, None)
            return await interaction.response.edit_message(content="⌛ O desafio expirou.", embed=None, view=None)
        _PENDENTES.pop(pid, None)
        if acao == "recusar":
            return await interaction.response.edit_message(content=f"❌ {_m(uid)} recusou o desafio.", embed=None, view=None,
                                                           allowed_mentions=discord.AllowedMentions.none())
        await interaction.response.edit_message(content="✅ Desafio aceito!", view=None)
        return await _comecar(bot, interaction, p)


async def on_modal(bot, interaction):
    partes = interaction.data.get("custom_id", "")[len(PREFIXO):].split(":")
    v = valores_modal(interaction)
    if partes[0] == "formefeito" and len(partes) == 3:
        return await _modal_efeito(bot, interaction, int(partes[1]), int(partes[2]), v)
    pid = int(partes[1]) if len(partes) == 2 and partes[1].isdigit() else None
    p = _PENDENTES.get(pid)
    if p is None or interaction.user.id != p["autor"]:
        return await _privado(interaction, "⚠️ Desafio expirado. Use `!timer iniciar` de novo.")
    segundos, erro = parse_tempo(v.get("tempo"), await tempo_padrao(bot), p["admin"])
    rapida, erro2 = parse_rapida(v.get("rapida"), v.get("x"), v.get("y"))
    if erro or erro2:
        return await _privado(interaction, f"❌ {erro or erro2} Clique em Configurar de novo.")
    p.update(segundos=segundos, rapida=rapida, ts=time.time())
    if p["forcado"]:
        _PENDENTES.pop(pid, None)
        await interaction.response.edit_message(embed=_embed_desafio(p), view=None)
        return await _comecar(bot, interaction, p)
    await interaction.response.edit_message(embed=_embed_desafio(p), view=_view_aceite(pid))
    try:
        await interaction.followup.send(_m(p["ids"][1]), allowed_mentions=discord.AllowedMentions(users=True))
    except discord.HTTPException:
        pass


async def _resetar(bot, uid):
    """Mesmo protocolo do !rst (reset_status.resetar), com o lock do jogador."""
    async with bot.locks.setdefault(uid, asyncio.Lock()):
        await reset_status.resetar(bot, uid)


async def _comecar(bot, interaction, p):
    """Daily: reseta o status dos dois (obrigatório) e larga. Casual: pergunta a cada jogador antes."""
    erro = _livre(p["canal"], p["ids"])
    if erro:
        return await _privado(interaction, erro)
    if p["modo"] == "daily":
        return await _largar(bot, p, p["ids"])
    while len(_PENDENTES) >= 50:
        _PENDENTES.pop(next(iter(_PENDENTES)))
    pid = next(_IDS)
    p.update(ts=time.time(), reset={}, aberta=True)
    _PENDENTES[pid] = p
    ch = await _canal(bot, p["canal"])
    p["msg"] = await ch.send(embed=_embed_reset(p), view=_view_reset(pid),
                             allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
    p["prazo"] = asyncio.get_running_loop().create_task(_prazo_reset(bot, pid))


def _embed_reset(p, fim=False):
    linhas = []
    for u in p["ids"]:
        r = p["reset"].get(u)
        linhas.append(f"{_m(u)}: " + ("♻️ vai resetar" if r else "➡️ mantém" if r is False else
                                     ("➡️ manteve (sem resposta)" if fim else "⏳ aguardando")))
    e = discord.Embed(title="♻️ Resetar status antes da luta?", colour=discord.Colour(CORES[0]),
                      description="\n".join(linhas) + (f"\n\nCada um escolhe os botões abaixo. Sem resposta <t:{int(p['ts'] + RESET_S)}:R> = mantém."
                                                       if not fim else ""))
    e.set_footer(text="O reset é o mesmo do !rst: HP, Chakra, defesa, dano, subs e buffs voltam ao normal do seu nível.")
    return e


def _view_reset(pid):
    return _view([("Resetar status", "♻️", f"resetar:{pid}", discord.ButtonStyle.success),
                  ("Manter", "➡️", f"manter:{pid}", discord.ButtonStyle.secondary)])


async def _responder_reset(bot, interaction, pid, p, quer):
    uid = interaction.user.id
    if uid not in p["ids"]:
        return await _privado(interaction, "🚫 Só os dois combatentes respondem.")
    if not p.get("aberta") or uid in p["reset"]:
        return await _privado(interaction, "⚠️ Você já respondeu.")
    p["reset"][uid] = quer
    if len(p["reset"]) < 2:
        return await interaction.response.edit_message(embed=_embed_reset(p), view=_view_reset(pid),
                                                       allowed_mentions=discord.AllowedMentions.none())
    p["aberta"] = False
    _PENDENTES.pop(pid, None)
    p["prazo"].cancel()
    await interaction.response.edit_message(embed=_embed_reset(p, True), view=None, allowed_mentions=discord.AllowedMentions.none())
    await _largar(bot, p, [u for u in p["ids"] if p["reset"][u]])


async def _prazo_reset(bot, pid):
    await asyncio.sleep(RESET_S)
    p = _PENDENTES.pop(pid, None)
    if p is None or not p.get("aberta"):
        return
    p["aberta"] = False
    try:
        await p["msg"].edit(embed=_embed_reset(p, True), view=None, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        pass
    await _largar(bot, p, [u for u in p["ids"] if p["reset"].get(u)])


async def _largar(bot, p, resetar):
    """Reseta quem deve (`resetar`), lê os 2 jogadores (status inicial e, na Daily, o limite) e liga o relógio."""
    erro = _livre(p["canal"], p["ids"])
    if erro:
        return await (await _canal(bot, p["canal"])).send(erro, allowed_mentions=discord.AllowedMentions.none())
    try:
        for u in resetar:
            await _resetar(bot, u)
    except Exception:
        log.exception("reset antes da luta falhou (%s)", p["ids"])
        return await (await _canal(bot, p["canal"])).send("❌ Não consegui resetar o status agora. A luta não começou, tente de novo.")
    if resetar:
        await (await _canal(bot, p["canal"])).send("-# ♻️ Status resetado: " + ", ".join(_m(u) for u in resetar),
                                                   allowed_mentions=discord.AllowedMentions.none())
    ds = [await bot.base.load_scope("user", str(u)) for u in p["ids"]]
    niveis = [(await levels.get_user(bot.base, u))["level"] for u in p["ids"]]
    agora = time.time()
    lu = Luta(p["canal"], p["guild"], p["ids"], p["segundos"], p["rapida"], [recursos(d) for d in ds], niveis, agora, p["modo"])
    lu.ultimo_status = list(lu.ini)
    _LUTAS[lu.canal] = lu
    armar(bot, lu)
    sem = [u for u, d in zip(p["ids"], ds) if limite(d, agora)[0] >= LUTAS_POR_DIA] if lu.modo == "daily" else []
    if sem:
        ch = await _canal(bot, lu.canal)
        await ch.send("-# ℹ️ " + ", ".join(_m(u) for u in sem) + f" já fez {LUTAS_POR_DIA} Dailies nas últimas 24 h: "
                      "pode lutar, mas sem XP.", allowed_mentions=discord.AllowedMentions.none())
    await enviar_turno(bot, lu)


async def _modal_efeito(bot, interaction, autor, alvo, v):
    if interaction.user.id != autor:
        return await _privado(interaction, "🚫 Formulário de outra pessoa.")
    lu = _LUTAS.get(interaction.channel.id)
    if lu is None or lu.idx(alvo) is None:
        return await _privado(interaction, "⚠️ Essa batalha já acabou.")
    ef, erro = parse_efeito(v)
    if erro:
        return await _privado(interaction, f"❌ {erro}")
    async with lu.lock:
        if lu.fim:
            return await _privado(interaction, "⚠️ Essa batalha já acabou.")
        ef["alvo"] = lu.idx(alvo)
        lu.efeitos.append(ef)
        lu.usados.append(ef["nome"])
        if lu.pausada and lu.motivo == "efeito":     # efeito aplicado: o relógio volta na hora
            lu.retomar(time.time())
            armar(bot, lu)
        await interaction.response.edit_message(content=f"✨ {_m(autor)} aplicou {_efeito_txt(lu, ef)}.", view=None,
                                                allowed_mentions=discord.AllowedMentions.none())
        await atualizar_turno(bot, lu)
