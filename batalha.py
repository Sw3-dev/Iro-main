"""Timer de Batalha: relógio de xadrez para PvP entre dois jogadores num canal (!timer, !passar/!passarturno/!pt, !aplicarefeito).

Fluxo:
  - `!timer iniciar @adversário` (jogador) ou `!timer iniciar @p1 @p2` (Admin+): botão "Configurar luta" -> formulário
    (tempo de cada um, Ação Rápida). Jogador: o adversário precisa clicar em Aceitar. Admin: começa direto.
  - cada um tem o seu relógio; só o da vez desce. `!passar` desconta o tempo usado, conta o turno (geral e do jogador),
    dá o bônus de Ação Rápida, roda os efeitos, lê o HP dos dois e re-envia o embed. HP + HPextra <= 0 encerra a luta.
  - relógio zerado, desistência, `!timer encerrar` (2/2 ou admin) ou HP 0 -> fim com XP (calcular_xp) e log em CANAL_LOG.
  - `!timer anular` (admin) encerra sem XP e sem contar no limite diário (LUTAS_POR_DIA a cada 24 h, desde a 1ª luta).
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

from ccpy import levels
from ccpy.util import fmt, is_number, num

log = logging.getLogger("ccpy.batalha")

PASSAR = {"!passar", "!passarturno", "!pt"}
COMANDOS = {"!timer", "!aplicarefeito"} | PASSAR
PREFIXO = "batalha:"
CANAL_LOG = 1583983293169143828
ARQUIVO = Path(__file__).resolve().parent / ".cache" / "batalhas.json"
ADMIN = 4                              # member_level do bot.py: 4 = Administrador, 5 = Command Creator

TEMPO_PADRAO = 20                      # minutos de cada jogador, se a staff não mudou (!timer padrao)
TEMPO_MAX = 240                        # minutos: teto até para admin
ESCOPO_CFG = ("server", "pvp")         # variável `tempo_padrao`
ACEITE_S = 120                         # tempo para aceitar o desafio / clicar no botão de configurar
VOTO_S = 120                           # pausar/retomar/encerrar entre jogadores: os 2 votos dentro deste prazo

LUTAS_POR_DIA, JANELA_S = 3, 24 * 3600
VAR_JANELA, VAR_LUTAS = "pvp_janela", "pvp_lutas"

# ---------------- XP: % da barra do nível de cada jogador (levels.add_xp_pct) ----------------
XP_BASE, XP_PISO, XP_TETO, XP_VENCEDOR = 1.0, 0.5, 20.0, 1.5
XP_DURACAO = (15, 120, 4.0)            # minutos ativos: 0 pontos até 15, +4 em 120 (cap)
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
COR_FIM, COR_ANULADA = 0xF1C40F, 0x95A5A6
CAUSAS = {"tempo": "⌛ O relógio de {quem} zerou", "hp": "💀 O HP de {quem} chegou a 0", "desistencia": "🏳️ {quem} desistiu",
          "encerrada": "🛑 Luta encerrada", "anulada": "🚫 Luta anulada"}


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
    SALVAR = ("canal", "guild", "ids", "tempo", "vez", "inicio_turno", "geral", "turnos", "rapida", "efeitos", "usados",
              "ini", "niveis", "historico", "inicio", "pausado_total", "pausada", "pausa_desde", "msg_id")

    def __init__(self, canal, guild, ids, segundos, rapida, ini, niveis, agora):
        self.canal, self.guild, self.ids = canal, guild, list(ids)
        self.tempo = [float(segundos), float(segundos)]
        self.vez, self.inicio_turno, self.geral, self.turnos = 0, agora, 0, [0, 0]
        self.rapida = list(rapida) if rapida else None
        self.efeitos, self.usados = [], []        # ativos ({nome, alvo, dur, modo, status, valor}) e nomes de todos
        self.ini, self.niveis = ini, list(niveis)
        self.historico = []                       # [índice de quem passou, segundos do turno]
        self.inicio, self.pausado_total, self.pausada, self.pausa_desde = agora, 0.0, False, None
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

    def pausar(self, agora):
        if self.pausada:
            return False
        self.tempo[self.vez] = max(0.0, self.restante(self.vez, agora))
        self.pausada, self.pausa_desde, self.inicio_turno = True, agora, None
        self.votos.clear()
        return True

    def retomar(self, agora):
        if not self.pausada:
            return False
        self.pausado_total += agora - self.pausa_desde
        self.pausada, self.pausa_desde, self.inicio_turno = False, None, agora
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
            setattr(lu, k, d[k])
        lu.pausar(salvo_em)
        return lu


_LUTAS = {}                # canal -> Luta
_PENDENTES = {}            # id -> desafio ainda sem relógio (configurar / aceitar)
_IDS = itertools.count(1)
_PADRAO = {}               # cache do tempo padrão (minutos), lido uma vez do banco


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


def _status_txt(r):
    return f"❤️ {levels.n(r['hp'])} · 🌀 {levels.n(r['chakra'])} · 🪵 {levels.n(r['subs'])}"


def embed_turno(lu, agora=None):
    agora = agora or time.time()
    a, b = lu.ids
    vez = lu.ids[lu.vez]
    if lu.pausada:
        topo = "## ⏸️ Luta PAUSADA\n> `!timer retomar` (os dois, ou um admin) para continuar."
    else:
        fim = int(agora + lu.restante(lu.vez, agora))
        topo = f"## 🎯 Vez de {_m(vez)}\n> O relógio zera <t:{fim}:R>. Terminou? `!passar` (ou `!pt`)."
    linhas = [topo, "",
              f"⏳ {_m(a)} `{mmss(lu.restante(0, agora))}` · {_m(b)} `{mmss(lu.restante(1, agora))}`",
              f"🔁 Turno geral **{lu.geral + 1}** · turnos jogados: {_m(a)} **{lu.turnos[0]}** · {_m(b)} **{lu.turnos[1]}**"]
    if lu.ultimo_status:
        linhas += [f"{_m(u)} {_status_txt(r)}" for u, r in zip(lu.ids, lu.ultimo_status)]
    if lu.efeitos:
        linhas.append("✨ **Efeitos:** " + " · ".join(_efeito_txt(lu, e) for e in lu.efeitos))
    if lu.rapida:
        linhas.append(f"⚡ Ação Rápida: passe em menos de **{lu.rapida[0]}s** e ganhe **+{lu.rapida[1]}s**.")
    e = discord.Embed(title="⏱️ Timer de Batalha", description="\n".join(linhas)[:4000], colour=discord.Colour(CORES[lu.vez]))
    e.set_footer(text="!timer ver · !aplicarefeito · !timer desistir · !timer pausar · !ajuda batalha")
    return e


def _efeito_txt(lu, e):
    muda = ""
    if e["status"]:
        muda = f" {STATUS_EFEITO[e['status']][0]} {e['valor']:+g}"
    conta = "geral" if e["modo"] == "geral" else "turnos do alvo"
    return f"**{e['nome']}** em {_m(lu.ids[e['alvo']])}{muda} · {e['dur']} turno(s) ({conta})"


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
    vez = lu.ids[lu.vez]
    msg = await ch.send(content=_m(vez) if ping and not lu.pausada else None, embed=embed_turno(lu),
                        allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
    lu.msg_id = msg.id
    salvar()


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
    quem: ids citados na causa (de quem o relógio zerou, quem caiu, quem desistiu); por: admin que encerrou/anulou."""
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
    linhas_xp, xp = [], None
    if causa != "anulada":
        try:
            ds = ds or await ler_e_aplicar(bot, lu)
        except Exception:                         # sem os status não dá para calcular: anuncia mesmo assim, sem XP
            log.exception("batalha: não consegui ler os status no fim (canal %s)", lu.canal)
            linhas_xp = ["❌ Não consegui ler os status no banco: ninguém recebeu XP (veja o log)."]
            return await _anunciar(bot, lu, (causa, quem, por), vencedor, lu.ultimo_status, None, linhas_xp, ativo, agora)
        fim = [recursos(d) for d in ds]
        if vencedor is None:
            vencedor = vencedor_por_status(lu.ini, fim, lu.tempo)
        xp = calcular_xp(ativo / 60, lu.validos(), lu.ini, fim, lu.niveis, vencedor)
        for i, uid in enumerate(lu.ids):
            linhas_xp.append(await _recompensar(bot, uid, ds[i], xp, i, agora, lu.inicio))
    else:
        fim = lu.ultimo_status
    await _anunciar(bot, lu, (causa, quem, por), vencedor, fim, xp, linhas_xp, ativo, agora)


async def _recompensar(bot, uid, d, xp, i, agora, inicio):
    if not xp["valida"]:
        return f"{_m(uid)} — sem XP: a luta precisa de {VALIDA_MIN} min ativos e {VALIDA_TURNOS} turnos de {TURNO_VALIDO_S}s+."
    usadas, janela = limite(d, agora)
    if usadas >= LUTAS_POR_DIA:
        return f"{_m(uid)} — sem XP: já fez {LUTAS_POR_DIA} lutas com recompensa nas últimas 24 h (libera <t:{int(janela + JANELA_S)}:R>)."
    pct = xp["pct"][i]
    try:
        async with bot.locks.setdefault(uid, asyncio.Lock()):
            res = await levels.add_xp_pct(bot.base, uid, pct)
            await bot.base.upsert_many([("user", str(uid), VAR_JANELA, fmt(int(janela or inicio))),
                                        ("user", str(uid), VAR_LUTAS, str(usadas + 1))])
    except Exception:
        log.exception("batalha: falha ao dar XP a %s", uid)
        return f"{_m(uid)} — ❌ não consegui dar o XP (veja o log)."
    sobe = f" · subiu para o **nível {res['level']}**!" if res["level"] > res["old_level"] else ""
    return f"{_m(uid)} — **+{str(pct).replace('.', ',')}%** da barra{sobe} · lutas hoje: {usadas + 1}/{LUTAS_POR_DIA}"


def _conta_txt(xp):
    return " · ".join(f"{nome} {p:+.2f}".replace(".", ",") for nome, p in xp["partes"])


def embed_resultado(lu, motivo, vencedor, fim, xp, linhas_xp, ativo, agora, detalhado=False):
    causa, quem, por = motivo
    anulada = causa == "anulada"
    perd = None if vencedor is None else lu.ids[1 - vencedor]
    cab = CAUSAS[causa].format(quem=" e ".join(_m(u) for u in quem))
    if por:
        cab += f" por {_m(por)}"
    linhas = [f"## 🏁 {cab}"]
    if not anulada and vencedor is not None:
        linhas.append(f"🏆 **Vencedor:** {_m(lu.ids[vencedor])} · 💀 {_m(perd)}")
        if causa in ("tempo", "encerrada"):
            linhas.append("-# Vencedor decidido pelos status restantes (HP, Chakra e Subs) em relação ao início.")
    real = agora - lu.inicio
    linhas += ["", f"⏱️ **Duração:** {mmss(real)} (ativa {mmss(ativo)}) · <t:{int(lu.inicio)}:t> → <t:{int(agora)}:t>",
               f"🔁 **Turnos gerais:** {lu.geral} ({lu.validos()} válidos) · {_m(lu.ids[0])} {lu.turnos[0]} · {_m(lu.ids[1])} {lu.turnos[1]}"]
    if fim:
        for i, uid in enumerate(lu.ids):
            linhas.append(f"{_m(uid)} início {_status_txt(lu.ini[i])}\n→ fim {_status_txt(fim[i])}")
    if detalhado:
        for i, uid in enumerate(lu.ids):
            ts = [s for j, s in lu.historico if j == i]
            media = f"{mmss(sum(ts) / len(ts))}" if ts else "—"
            linhas.append(f"⌛ {_m(uid)}: relógio final `{mmss(lu.tempo[i])}` · média por turno `{media}` · nível {lu.niveis[i]}")
        if lu.usados:
            linhas.append("✨ Efeitos usados: " + ", ".join(lu.usados)[:900])
    if xp is not None:
        linhas += ["", "**✨ XP**"] + linhas_xp
        if xp["valida"]:
            linhas.append(f"-# Conta: {_conta_txt(xp)} (vencedor ×{XP_VENCEDOR:g}, teto {XP_TETO:g}%)".replace(".", ","))
    elif anulada:
        linhas.append("\nNinguém recebe XP e a luta não conta no limite diário.")
    else:
        linhas += [""] + linhas_xp
    cor = COR_ANULADA if anulada else CORES[vencedor] if vencedor is not None else COR_FIM
    return discord.Embed(title="⏱️ Batalha encerrada" + (" — log" if detalhado else ""),
                         description="\n".join(linhas)[:4000], colour=discord.Colour(cor))


async def _anunciar(bot, lu, motivo, vencedor, fim, xp, linhas_xp, ativo, agora):
    args = (lu, motivo, vencedor, fim, xp, linhas_xp, ativo, agora)
    try:
        ch = await _canal(bot, lu.canal)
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
        e.set_footer(text=f"Canal #{getattr(await _canal(bot, lu.canal), 'name', lu.canal)} · {lu.canal}")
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
    await enviar_turno(bot, lu)
    avisos = []
    if bonus:
        avisos.append(f"⚡ {_m(lu.ids[i])} passou em {usado:.0f}s: **+{bonus}s** no relógio.")
    if acabaram:
        avisos.append("✨ Acabou: " + ", ".join(f"**{n}**" for n in acabaram))
    if forcado_por:
        avisos.append(f"🛠️ Turno passado por {_m(forcado_por)}.")
    if avisos:
        ch = await _canal(bot, lu.canal)
        await ch.send("\n".join(avisos), allowed_mentions=discord.AllowedMentions.none())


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
                return await say(message, "⏸️ A luta está pausada. Use `!timer retomar` (os dois, ou um admin).")
            if message.author.id != lu.ids[lu.vez]:
                return await say(message, f"⏳ Não é a sua vez: é de {_m(lu.ids[lu.vez])}.")
            return await passar(bot, lu)
    if cmd == "!aplicarefeito":
        return await _cmd_efeito(message, lu, adm, args, say)
    sub = args[0].lower() if args else ""
    resto = args[1:]
    if sub in ("iniciar", "start", "comecar", "começar"):
        return await _cmd_iniciar(bot, message, adm, say)
    if sub in ("limite", "lutas"):
        uid = _alvo(message, resto) or message.author.id
        usadas, janela = limite(await bot.base.load_scope("user", str(uid)), time.time())
        libera = f" · renova <t:{int(janela + JANELA_S)}:R>" if janela else ""
        return await say(message, f"⚔️ {_m(uid)}: **{max(0, LUTAS_POR_DIA - usadas)}/{LUTAS_POR_DIA}** lutas com recompensa disponíveis{libera}.")
    if sub in ("resetlimite", "zerarlimite"):
        if not adm:
            return await say(message, "🚫 Só admin.")
        uid = _alvo(message, resto)
        if uid is None:
            return await say(message, "Uso: `!timer resetlimite @jogador`")
        async with bot.locks.setdefault(uid, asyncio.Lock()):
            await bot.base.upsert_many([("user", str(uid), VAR_JANELA, "0"), ("user", str(uid), VAR_LUTAS, "0")])
        return await say(message, f"♻️ Limite diário de lutas de {_m(uid)} zerado.")
    if sub in ("padrao", "padrão"):
        if not resto:
            return await say(message, f"⏱️ Tempo padrão de cada jogador: **{await tempo_padrao(bot)} min**.")
        if not adm:
            return await say(message, "🚫 Só admin muda o tempo padrão.")
        if not resto[0].isdigit() or not 1 <= int(resto[0]) <= TEMPO_MAX:
            return await say(message, f"Uso: `!timer padrao <minutos>` (1 a {TEMPO_MAX}).")
        await bot.base.upsert_many([(*ESCOPO_CFG, "tempo_padrao", resto[0])])
        _PADRAO["min"] = int(resto[0])
        return await say(message, f"✅ Tempo padrão de cada jogador: **{resto[0]} min**.")
    if lu is None:
        return await say(message, "Não há batalha com timer neste canal. Comece com `!timer iniciar @adversário` (veja `!ajuda batalha`).")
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
        salvar()
        return await say(message, f"🗑️ Efeito **{e['nome']}** removido.")
    if sub in ("pausar", "retomar", "encerrar"):
        # admin age direto; admin que está lutando só encerra direto apontando o vencedor (sem isso, vota como jogador)
        direto = adm and (eu is None or sub != "encerrar" or bool(resto))
        if not direto and not lu.votar(sub, eu, agora):
            return await say(message, f"🗳️ {_m(message.author.id)} pediu para **{sub}** a luta. "
                                      f"{_m(lu.ids[1 - eu])}, confirme com `!timer {sub}` em até {VOTO_S // 60} min.")
        if sub == "encerrar":
            venc = lu.idx(_alvo(message, resto)) if direto else None
            return await finalizar(bot, lu, "encerrada", venc, por=message.author.id if direto else None)
        mudou = lu.pausar(agora) if sub == "pausar" else lu.retomar(agora)
        if not mudou:
            return await say(message, "A luta já está " + ("pausada." if sub == "pausar" else "rodando."))
        armar(bot, lu)
        return await enviar_turno(bot, lu, ping=sub == "retomar")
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
        return await enviar_turno(bot, lu, ping=False)
    return await say(message, "Subcomando desconhecido. Veja `!ajuda batalha`.")


async def _cmd_iniciar(bot, message, adm, say):
    marcados = list(dict.fromkeys(m for m in message.mentions if not m.bot))
    outros = [m for m in marcados if m.id != message.author.id]
    if any(m.bot for m in message.mentions):
        return await say(message, "❌ Bots não lutam.")
    if adm and len(outros) >= 2:
        p1, p2, forcado = outros[0], outros[1], True
    elif len(outros) == 1:
        p1, p2, forcado = message.author, outros[0], False
    else:
        return await say(message, "Uso: `!timer iniciar @adversário` · admin: `!timer iniciar @p1 @p2`.")
    erro = _livre(message.channel.id, (p1.id, p2.id))
    if erro:
        return await say(message, erro)
    await tempo_padrao(bot)                      # deixa em cache: o botão precisa abrir o formulário em até 3 s
    while len(_PENDENTES) >= 50:                 # desafios abandonados não acumulam
        _PENDENTES.pop(next(iter(_PENDENTES)))
    pid = next(_IDS)
    _PENDENTES[pid] = {"ids": (p1.id, p2.id), "forcado": forcado, "autor": message.author.id, "admin": adm,
                       "canal": message.channel.id, "guild": message.guild.id, "ts": time.time()}
    e = discord.Embed(title="⏱️ Timer de Batalha", colour=discord.Colour(CORES[0]),
                      description=f"> ⚔️ {p1.mention} vs {p2.mention}\n> {message.author.mention}, clique em **Configurar luta** "
                                  f"para escolher o tempo e a Ação Rápida." + ("" if forcado else
                                  f"\n> Depois, {p2.mention} precisa **aceitar**."))
    await message.reply(embed=e, view=_view([("Configurar luta", "⚙️", f"config:{pid}", discord.ButtonStyle.primary)]),
                        mention_author=False)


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


async def _cmd_efeito(message, lu, adm, args, say):
    if lu is None:
        return await say(message, "Não há batalha com timer neste canal.")
    if lu.idx(message.author.id) is None and not adm:
        return await say(message, "🚫 Só os dois combatentes ou um admin aplicam efeitos.")
    alvo = _alvo(message, args) or message.author.id
    if lu.idx(alvo) is None:
        return await say(message, "❌ O alvo precisa ser um dos dois combatentes: `!aplicarefeito @alvo`.")
    await message.reply(f"✨ Efeito em {_m(alvo)}: clique para preencher.", mention_author=False,
                        allowed_mentions=discord.AllowedMentions.none(),
                        view=_view([("Preencher efeito", "✨", f"efeito:{message.author.id}:{alvo}", discord.ButtonStyle.primary)]))


# ------------------------------------------------------------------ formulários
class FormInicio(discord.ui.Modal):
    def __init__(self, pid, padrao, admin):
        super().__init__(title="Timer de Batalha", timeout=600, custom_id=f"{PREFIXO}form:{pid}")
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
        return await _privado(interaction, "⚠️ Desafio expirado. Use `!timer iniciar` de novo.")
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
        await interaction.response.edit_message(content="✅ Desafio aceito!", embed=None, view=None)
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
    a, b = p["ids"]
    resumo = f"> ⏳ **{mmss(segundos)}** para cada um" + (f" · ⚡ passe em < {rapida[0]}s = +{rapida[1]}s" if rapida else "")
    if p["forcado"]:
        _PENDENTES.pop(pid, None)
        await interaction.response.edit_message(embed=discord.Embed(title="⏱️ Timer de Batalha", colour=discord.Colour(CORES[0]),
                                                description=f"> ⚔️ {_m(a)} vs {_m(b)} (iniciada por admin)\n{resumo}"), view=None)
        return await _comecar(bot, interaction, p)
    e = discord.Embed(title="⏱️ Desafio de Batalha", colour=discord.Colour(CORES[1]),
                      description=f"> ⚔️ {_m(a)} desafiou {_m(b)}!\n{resumo}\n> {_m(b)}, aceita? Expira <t:{int(time.time() + ACEITE_S)}:R>.")
    await interaction.response.edit_message(embed=e, view=_view([("Aceitar", "✅", f"aceitar:{pid}", discord.ButtonStyle.success),
                                                                 ("Recusar", "✖️", f"recusar:{pid}", discord.ButtonStyle.danger)]))
    try:
        await interaction.followup.send(_m(b), allowed_mentions=discord.AllowedMentions(users=True))
    except discord.HTTPException:
        pass


async def _comecar(bot, interaction, p):
    """Cria a luta: lê os 2 jogadores (status inicial e limite diário) e liga o relógio."""
    erro = _livre(p["canal"], p["ids"])
    if erro:
        return await _privado(interaction, erro)
    ds = [await bot.base.load_scope("user", str(u)) for u in p["ids"]]
    niveis = [(await levels.get_user(bot.base, u))["level"] for u in p["ids"]]
    agora = time.time()
    lu = Luta(p["canal"], p["guild"], p["ids"], p["segundos"], p["rapida"], [recursos(d) for d in ds], niveis, agora)
    lu.ultimo_status = list(lu.ini)
    _LUTAS[lu.canal] = lu
    armar(bot, lu)
    await enviar_turno(bot, lu)
    sem = [u for u, d in zip(p["ids"], ds) if limite(d, agora)[0] >= LUTAS_POR_DIA]
    if sem:
        ch = await _canal(bot, lu.canal)
        await ch.send("ℹ️ " + ", ".join(_m(u) for u in sem) + f" já fez {LUTAS_POR_DIA} lutas com recompensa nas últimas 24 h: "
                      "pode lutar, mas sem XP.", allowed_mentions=discord.AllowedMentions.none())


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
        salvar()
    await interaction.response.edit_message(content=f"✨ {_m(autor)} aplicou {_efeito_txt(lu, ef)}.", view=None,
                                            allowed_mentions=discord.AllowedMentions.none())
