"""Sistema de níveis/XP: XP por mensagem, nível 0-100 (sem teto para quem quebrou o Unlimited), HP/Chakra base por nível e boost de XP.

Lógica pura (sem discord): os comandos e o embed ficam em natives.py; o gancho de mensagens e de $hasRole, em bot.py.
Variáveis de usuário (mesmo banco dos comandos do CC): `xp` (XP total), `nivel`, `xpboost` (1-100, %), `xpboost_ate` (fim do boost, epoch s; 0 = sem prazo).
Variáveis de servidor: `xpboost` e `xpboost_ate` (valem para todos), `xp_travado`.

Curva: sair do nível L custa (L+1)*1000 XP até o nível 100; do nível 100 em diante (o "Ponto Ilimitado") custa 10*L*L.
O cap de 100 só some para quem quebrou o 3º limit break (Unlimited: variável `quebroulimite3` = true).
Acima de 100, a cada 10 níveis (110, 120, ...) o HP e o Chakra BASE ganham +1000 (entram no Reset Status como base).

Consumo do Supabase: o estado do jogador fica em cache na memória (1 leitura na primeira mensagem); o XP de mensagem só é
gravado em lote (flush a cada FLUSH_S segundos) ou na hora quando o jogador sobe de nível/muda de faixa. Ver `_Cache`.
"""
import asyncio
import bisect
import logging
import os
import random
import re
import time

from . import racas
from .util import fmt, is_number, num

# ---------------- configuração (igual ao painel do Arcane) ----------------
LEVEL_MAX = 100                  # cap padrão (e nível do Ponto Ilimitado)
PONTO_ILIMITADO = 100            # a partir daqui o custo do nível passa a ser 10*L*L
LEVEL_ABS_MAX = 10000            # trava de segurança (nem o Unlimited passa disso)
BONUS_BASE_A_CADA = 10           # níveis acima de 100: +BONUS_BASE_VALOR de HP e Chakra base a cada 10 níveis (110, 120, ...)
BONUS_BASE_VALOR = 1000
XP_MIN, XP_MAX = 50, 250         # XP base por mensagem: sorteio entre 50 e X, com X = nº de caracteres (mínimo 50, máximo 250)
# Cargos do Discord que dão boost de XP (%), somado aos outros boosts. id do cargo -> %
BOOST_CARGOS = {1134285403021643836: 80}
COOLDOWN_S = 60                  # tempo de recarga entre mensagens que dão XP
FLUSH_S = 60                     # de quanto em quanto tempo o XP acumulado na memória vai para o banco
CACHE_USER_S = 1800              # jogador sem mensagens por tanto tempo sai do cache (se já estiver gravado)
CACHE_SERVER_S = 60              # validade da leitura de xp_travado/xpboost do servidor

# Canais SEM XP por mensagem (não são de RP). Canal fora de qualquer categoria também não dá XP.
CATEGORIAS_SEM_XP = {1134285413478055956, 1138984918467227819, 1134285420692258816, 1134285416812515378, 1134285419635294208}
CANAIS_SEM_XP = {1134285531849703435, 1134285536455036959}
APLICAR_HP_AO_MUDAR_DE_FAIXA = True   # True: ao cruzar uma faixa de nível, soma/subtrai a diferença no HP/Chakra atual
ANUNCIAR_LEVELUP = True
CHARS_POR_BLOCO = 500            # a cada 500 caracteres (espaços e símbolos contam) ...
BOOST_POR_BLOCO = 10             # ... +10% de XP naquela mensagem
CHARS_LIMITE_MAX = 1900          # acima disso (mais de 1900) ...
BOOST_MAX_CHARS = 40             # ... o bônus é de 40%

# (nível inicial, HP, Chakra, ID do cargo do Discord que essa faixa substitui no $hasRole — None = mesma faixa do cargo anterior)
TIERS = [
    (1, 2000, 1000, 1134501072505929778),
    (10, 3200, 1600, 1134636706398740540),
    (20, 4000, 2000, 1134636800854458539),
    (25, 7200, 3600, 1134636876234510447),
    (30, 8000, 4000, 1134830504043090053),
    (35, 11200, 5600, 1134830590034718730),
    (40, 12000, 6000, 1134830704199471255),
    (45, 12000, 6000, None),
    (50, 12000, 6000, None),
    (55, 19200, 9600, 1134830850731679875),
    (60, 20000, 10000, 1134830882566443028),
    (65, 23200, 11600, 1134831068088914000),
    (70, 24000, 12000, 1134831143271809045),
    (75, 27200, 13600, 1134831170627059723),
    (80, 28000, 14000, 1134831240051179602),
    (85, 31200, 15600, 1134831298775625778),
    (90, 32000, 16000, 1134831342559965235),
]
# IDs extras que o Reset Status usa para a faixa de nível 90 (o do zip é o ID do cargo Command Makers: engano provável).
EXTRA_ROLE_IDS = {1529861458475880508: 1134831342559965235}


def xp_to_next(level):
    """XP necessário para sair de `level` e ir para `level+1`: (L+1)*1000 até o 99; do 100 em diante, 10*L*L (100→101 = 100.000)."""
    if level < PONTO_ILIMITADO:
        return (level + 1) * 1000
    return 10 * level * level


_CUM = [0]                       # _CUM[L] = XP total que marca o início do nível L (0..100)
for _l in range(PONTO_ILIMITADO):
    _CUM.append(_CUM[-1] + xp_to_next(_l))


def _soma_quadrados(n):
    return n * (n + 1) * (2 * n + 1) // 6


def total_xp(level):
    """XP total que marca o início de `level` (fórmula fechada acima do nível 100)."""
    level = max(0, min(LEVEL_ABS_MAX, int(level)))
    if level <= PONTO_ILIMITADO:
        return _CUM[level]
    return _CUM[PONTO_ILIMITADO] + 10 * (_soma_quadrados(level - 1) - _soma_quadrados(PONTO_ILIMITADO - 1))


def cap_level(unlimited=False):
    return LEVEL_ABS_MAX if unlimited else LEVEL_MAX


def max_xp(unlimited=False):
    return total_xp(cap_level(unlimited))


def level_from_xp(xp, unlimited=False):
    """Nível do XP. Sem `unlimited`, nunca passa de 100."""
    xp = max(0, int(xp))
    if xp < _CUM[PONTO_ILIMITADO]:
        return bisect.bisect_right(_CUM, xp) - 1
    if not unlimited:
        return LEVEL_MAX
    lo, hi = PONTO_ILIMITADO, LEVEL_ABS_MAX
    while lo < hi:                       # maior nível cujo início é <= xp
        mid = (lo + hi + 1) // 2
        if total_xp(mid) <= xp:
            lo = mid
        else:
            hi = mid - 1
    return lo


def clamp_level(level, unlimited=False):
    return max(0, min(cap_level(unlimited), int(level)))


def bonus_base(level):
    """HP/Chakra base extra do Ponto Ilimitado: +1000 a cada 10 níveis a partir do 110 (110=+1000, 120=+2000...)."""
    return max(0, (int(level) - PONTO_ILIMITADO) // BONUS_BASE_A_CADA) * BONUS_BASE_VALOR


def tier_for(level):
    """(nível inicial da faixa, HP, Chakra) do nível. Nível 0 usa a primeira faixa. Acima de 100 soma o bônus base."""
    cur = TIERS[0]
    for t in TIERS:
        if level >= t[0]:
            cur = t
    b = bonus_base(level)
    return cur[0], cur[1] + b, cur[2] + b


def next_tier(level):
    """Próxima mudança de HP/Chakra base (faixa ou marco de 10 níveis acima de 100): (nível, HP, Chakra) ou None."""
    for t in TIERS:
        if t[0] > level and (t[1], t[2]) != tier_for(level)[1:]:
            return t[0], t[1], t[2]
    n = PONTO_ILIMITADO + BONUS_BASE_A_CADA if level < PONTO_ILIMITADO + BONUS_BASE_A_CADA else (
        PONTO_ILIMITADO + ((level - PONTO_ILIMITADO) // BONUS_BASE_A_CADA + 1) * BONUS_BASE_A_CADA)
    return (n,) + tier_for(n)[1:]


def _role_ranges():
    """ID do cargo -> (nível mínimo, nível máximo) da faixa. Faixas sem cargo próprio estendem a anterior."""
    starts = [(t[0], t[3]) for t in TIERS if t[3] is not None]
    out = {}
    for i, (s, rid) in enumerate(starts):
        lo = 0 if i == 0 else s
        hi = (starts[i + 1][0] - 1) if i + 1 < len(starts) else LEVEL_ABS_MAX
        out[rid] = (lo, hi)
    for extra, base in EXTRA_ROLE_IDS.items():
        out[extra] = out[base]
    return out


ROLE_RANGES = _role_ranges()


async def tier_has_role(base, uid, rid, cache=None):
    """$hasRole para os cargos de nível do Discord: True/False pela faixa do nível; None se `rid` não é cargo de nível."""
    try:
        rng = ROLE_RANGES.get(int(str(rid).strip()))
    except ValueError:
        return None
    if rng is None:
        return None
    key = ("nivel", str(uid))
    if cache is not None and key in cache:
        lvl = cache[key]
    else:
        try:
            lvl = (await get_user(base, uid, fresco=True))["level"]     # !rs logo depois de um prêmio do site
        except Exception:      # banco indisponível: não derruba o comando
            return None
        if cache is not None:
            cache[key] = lvl
    return rng[0] <= lvl <= rng[1]


# ---------------- cache em memória (o que mais poupa o Supabase) ----------------
log = logging.getLogger("ccpy.levels")


class _Cache:
    """Guardado no próprio `base` (atributo `_lv_cache`): testes com bancos diferentes não se misturam.

    users:  uid -> {xp, db, tentou, boost, unlimited, limite, lb, t}   (lido UMA vez do banco; as escritas passam por aqui)
            db = último XP que sabemos estar no banco; tentou = XP de uma gravação sem confirmação. Ver `_sincronizar`.
    dirty:  uid -> xp ainda não gravado (subiu XP dentro do mesmo nível: grava no próximo flush)
    server: gid -> {t, travado, boost}                      (validade CACHE_SERVER_S)
    """
    __slots__ = ("users", "dirty", "server", "lock")

    def __init__(self):
        self.users, self.dirty, self.server = {}, {}, {}
        self.lock = asyncio.Lock()               # uma leitura+gravação de XP por vez (flush x subida de nível x comando)


def _c(base):
    c = getattr(base, "_lv_cache", None)
    if c is None:
        c = base._lv_cache = _Cache()
    return c


def _int(v, default=0):
    return int(num(v)) if is_number(str(v)) else default


def _clamp_boost(v):
    return max(0, min(100, int(v)))


def boost_ativo(pct, ate, agora=None):
    """Boost em vigor: `pct`, ou 0 se tem prazo (`ate`, epoch em segundos) e ele já passou. ate = 0: sem prazo."""
    return pct if not ate or (time.time() if agora is None else agora) < ate else 0


def parse_duracao(txt):
    """'30m', '2h', '7d', '1d12h' -> segundos (máx. 365 dias). None se inválido."""
    t = str(txt or "").strip().lower().replace(" ", "")
    if not re.fullmatch(r"(\d+[mhd])+", t):
        return None
    total = sum(int(n) * {"m": 60, "h": 3600, "d": 86400}[u] for n, u in re.findall(r"(\d+)([mhd])", t))
    return total if 0 < total <= 365 * 86400 else None


def fmt_duracao(seg):
    """Segundos -> '1d2h', '3h10m', '5m' (para mostrar/pré-preencher)."""
    seg = max(60, int(seg))
    d, r = divmod(seg, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    return "".join(f"{v}{u}" for v, u in ((d, "d"), (h, "h"), (m, "m")) if v) or "1m"


def _entrada(d):
    """Campos do jogador que o sistema de nível usa, a partir das variáveis do jogador."""
    quebrou = lambda k: str(d.get(f"quebroulimite{k}", "")).strip().lower() == "true"
    xp = max(0, _int(d.get("xp"), 0))
    return dict(xp=xp, db=xp, tentou=None, boost=_clamp_boost(_int(d.get("xpboost"), 0)), ate=_int(d.get("xpboost_ate"), 0),
                unlimited=quebrou(3), limite=_int(d.get("limiteatual"), 0),
                lb={k: (_int(d.get(f"niveisretrocedidos{k}"), 0) if quebrou(k) else None) for k in (1, 2, 3)},
                t=time.monotonic())


async def _entrada_do(base, uid):
    c, uid = _c(base), str(uid)
    e = c.users.get(uid)
    if e is not None and (time.monotonic() - e["t"] < CACHE_USER_S or uid in c.dirty):
        e["t"] = time.monotonic()
        return e
    e = _entrada(await base.load_scope("user", uid))
    c.users[uid] = e
    return e


async def _xp_no_banco(base, uids):
    """{uid: xp gravado}. Uma consulta só no Supabase; nos bancos de teste, uma leitura por jogador."""
    if hasattr(base, "values_of"):
        vals = await base.values_of("user", "xp", uids)
    else:
        vals = {u: (await base.load_scope("user", u)).get("xp") for u in uids}
    return {u: max(0, _int(vals.get(u), 0)) for u in uids}


async def _sincronizar(base, uids):
    """Soma ao cache o XP que OUTRO programa (o site) gravou desde a nossa última leitura. Chamar com `lock` preso.

    O site grava direto no banco (cupom, lootbox, missão, ajuste da staff). Sem isto, o flush regravava o total antigo
    da memória por cima e o prêmio sumia."""
    c = _c(base)
    uids = [u for u in uids if u in c.users]
    if not uids:
        return
    for u, gravado in (await _xp_no_banco(base, uids)).items():
        e = c.users.get(u)
        if e is None:
            continue
        # gravação que deu erro mas chegou ao banco: é o nosso próprio XP, não soma de novo
        base_db = e["tentou"] if e["tentou"] is not None and gravado == e["tentou"] else e["db"]
        if gravado != base_db:
            log.info("XP de %s mudou fora do bot: %+d", u, gravado - base_db)
            e["xp"] = max(0, e["xp"] + gravado - base_db)
            if u in c.dirty:
                c.dirty[u] = e["xp"]
        e["db"], e["tentou"] = gravado, None


async def _gravar_xp(base, valores):
    """Grava {uid: xp} (xp + nivel, um upsert). Chamar com `lock` preso e depois de `_sincronizar`."""
    c, rows = _c(base), []
    for u, x in valores.items():
        e = c.users.get(u)
        rows += [("user", u, "xp", str(x)), ("user", u, "nivel", str(level_from_xp(x, bool(e and e["unlimited"]))))]
        if e is not None:
            e["tentou"] = x
    await base.upsert_many(rows)
    for u, x in valores.items():
        e = c.users.get(u)
        if e is not None:
            e["db"], e["tentou"] = x, None
        if c.dirty.get(u) == x:
            del c.dirty[u]


async def get_user(base, uid, fresco=False):
    """Estado do jogador. `fresco=True` (comandos) confere no banco o XP dado pelo site; mensagens usam só a memória."""
    e = await _entrada_do(base, uid)
    if fresco:
        async with _c(base).lock:
            await _sincronizar(base, [str(uid)])
        e = await _entrada_do(base, uid)
    boost = boost_ativo(e["boost"], e["ate"])
    return dict(xp=e["xp"], level=level_from_xp(e["xp"], e["unlimited"]), boost=boost, ate=e["ate"] if boost else 0, unlimited=e["unlimited"],
                limite=e["limite"], lb=dict(e["lb"]))


async def invalidar(base, uid):
    """Esquece o jogador (depois de gravar o que estava pendente). Use quando OUTRO código mexer em quebroulimite*/xp/xpboost."""
    c, uid = _c(base), str(uid)
    if uid in c.dirty:
        await flush(base, [uid])
    c.users.pop(uid, None)


async def flush(base, uids=None):
    """Grava no banco o XP acumulado na memória (um único upsert em lote). Devolve quantos jogadores gravou."""
    c = _c(base)
    async with c.lock:
        uids = [u for u in c.dirty if uids is None or u in uids]
        if not uids:
            return 0
        await _sincronizar(base, uids)
        snap = {u: c.dirty[u] for u in uids if u in c.dirty}
        if snap:
            await _gravar_xp(base, snap)
    return len(snap)


def _limpar(base):
    c, agora = _c(base), time.monotonic()
    for u in [u for u, e in c.users.items() if u not in c.dirty and agora - e["t"] > CACHE_USER_S]:
        del c.users[u]
    for g in [g for g, e in c.server.items() if agora - e["t"] > CACHE_SERVER_S * 10]:
        del c.server[g]
    if len(_LAST) > 5000:
        for u in [u for u, t in _LAST.items() if agora - t > COOLDOWN_S]:
            del _LAST[u]


async def _flush_loop(base):
    while True:
        await asyncio.sleep(FLUSH_S)
        try:
            n = await flush(base)
            if n:
                log.info("XP: %d jogador(es) gravados em lote", n)
            _limpar(base)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("XP: falha ao gravar em lote (tento de novo no próximo ciclo)")


def iniciar_flush(base):
    """Cria a tarefa de gravação em lote (chamar no setup_hook). Cancele e chame `flush(base)` ao encerrar."""
    return asyncio.get_running_loop().create_task(_flush_loop(base))


async def xp_travado(base, guild_id):
    """True se a staff travou o ganho de XP no servidor (variável de servidor `xp_travado` = true; ver !travarxp). Leitura direta."""
    d = await base.load_scope("server", str(guild_id))
    return str(d.get("xp_travado", "")).strip().lower() in ("true", "on", "sim", "1")


async def get_server_boost(base, guild_id, com_prazo=False):
    """Boost do servidor em vigor (0 se vencido). Com `com_prazo=True` devolve (boost, fim epoch ou 0)."""
    d = await base.load_scope("server", str(guild_id))
    pct, ate = _clamp_boost(_int(d.get("xpboost"), 0)), _int(d.get("xpboost_ate"), 0)
    pct = boost_ativo(pct, ate)
    return (pct, ate if pct else 0) if com_prazo else pct


async def _server_cfg(base, guild_id, now):
    """xp_travado + xpboost do servidor, com validade de CACHE_SERVER_S (1 leitura por minuto, no máximo)."""
    c, gid = _c(base), str(guild_id)
    e = c.server.get(gid)
    if e is None or not 0 <= now - e["t"] < CACHE_SERVER_S:
        d = await base.load_scope("server", gid)
        e = c.server[gid] = dict(t=now, boost=_clamp_boost(_int(d.get("xpboost"), 0)), ate=_int(d.get("xpboost_ate"), 0),
                                 travado=str(d.get("xp_travado", "")).strip().lower() in ("true", "on", "sim", "1"))
    return e


def progress(xp, unlimited=False):
    """(nível, xp dentro do nível, xp necessário no nível). No nível máximo (sem Unlimited): barra cheia."""
    lvl = level_from_xp(xp, unlimited)
    if not unlimited and lvl >= LEVEL_MAX:
        return lvl, 0, 0
    return lvl, int(xp) - total_xp(lvl), xp_to_next(lvl)


def bar(xp, size=12, unlimited=False):
    lvl, cur, need = progress(xp, unlimited)
    filled = size if need == 0 else int(size * cur / need)
    return "█" * filled + "░" * (size - filled)


# Barra de nível com emojis personalizados do servidor. 10 peças cabem numa linha do embed no PC e no celular.
BAR_SIZE = 10
BAR_EMOJIS = ("barraesqcheia", "barrameiocheia", "barradircheia", "barraesqvazia", "barrameiovazia", "barradirvazia")


# Barra dourada de quem quebrou o Unlimited (emojis fixos; mesmas 6 chaves de BAR_EMOJIS)
BAR_EMOJIS_UNLIMITED = {
    "barraesqvazia": "<:BarraesqvaziaUNL:1583860725934456928>", "barrameiovazia": "<:BarrameiovaziaUNL:1583860802731909322>",
    "barradirvazia": "<:BarradirvaziaUNL:1583860871304843448>", "barraesqcheia": "<:BarraesqcheiaUNL:1583860940661592194>",
    "barrameiocheia": "<:BarrameiocheiaUNL:1583860997809119373>", "barradircheia": "<:BarradircheiaUNL:1583861051395538984>",
}
COR_UNLIMITED = 0xD4AF37


def bar_emoji(xp, emojis, size=BAR_SIZE, unlimited=False):
    """`emojis`: {nome em minúsculas: texto do emoji}, ex. {"barraesqcheia": "<:Barraesqcheia:123>", ...}.
    Primeira peça = esq, última = dir, as do meio = meio; cada uma cheia ou vazia conforme o progresso do nível.
    Devolve None se faltar algum dos 6 emojis (o chamador usa a barra de texto)."""
    if any(k not in emojis for k in BAR_EMOJIS):
        return None
    lvl, cur, need = progress(xp, unlimited)
    filled = size if need == 0 else int(size * cur / need)
    out = []
    for i in range(size):
        pos = "esq" if i == 0 else "dir" if i == size - 1 else "meio"
        out.append(emojis[f"barra{pos}{'cheia' if i < filled else 'vazia'}"])
    return "".join(out)


async def _apply_tier_delta(base, uid, old_level, new_level):
    """Soma/subtrai a diferença entre as faixas no HP/Chakra atuais e nos máximos (preserva dano já tomado)."""
    _, ohp, och = tier_for(old_level)
    _, nhp, nch = tier_for(new_level)
    dhp, dch = nhp - ohp, nch - och
    if not (dhp or dch):
        return []
    d = await base.load_scope("user", str(uid))
    # a diferença entre faixas também passa pelo multiplicador da raça do jogador (como no Reset Status) e fica inteira
    racas_do_jogador = {k[len("cargo_"):] for k, v in d.items() if k.startswith("cargo_") and str(v).strip() == "1"}
    dhp = racas.arredondar(dhp * racas.mult_da_raca(racas_do_jogador, "hp"))
    dch = racas.arredondar(dch * racas.mult_da_raca(racas_do_jogador, "chakra"))
    rows, changed = [], []
    for name, delta in (("hp", dhp), ("hpmaximo", dhp), ("hpmáximo", dhp),
                        ("chakra", dch), ("chakramáximo", dch), ("chmaximo", dch)):
        if name in d and is_number(d[name]) and delta:
            new = max(0.0, racas.arredondar(num(d[name]) + delta))
            rows.append(("user", str(uid), name, fmt(new)))
            d[name] = fmt(new)
            changed.append(name)
    cmax = d.get("chmaximo", d.get("chakramáximo"))
    if cmax is not None and is_number(cmax):
        for name, div in (("metadechakramax", 2), ("umquartochakramax", 4)):
            if name in d:
                rows.append(("user", str(uid), name, fmt(num(cmax) / div)))
    if rows:
        await base.upsert_many(rows)
    return changed


async def set_xp(base, uid, new_xp, adiar=False):
    """Define o XP total (0..XP do cap do jogador), atualiza `nivel` e ajusta HP/Chakra se a faixa mudou.

    `adiar=True` (XP de mensagem): se o nível e a faixa NÃO mudaram, só atualiza a memória e deixa para o próximo flush.
    Qualquer outra mudança (e todo comando manual) grava na hora."""
    c, uid = _c(base), str(uid)
    cur = await get_user(base, uid)
    unl = cur["unlimited"]

    def calcular(alvo):
        novo = max(0, min(max_xp(unl), int(alvo)))
        nivel = level_from_xp(novo, unl)
        return novo, nivel, tier_for(cur["level"])[1:] != tier_for(nivel)[1:]

    new_xp, new_level, mudou_faixa = calcular(new_xp)
    gravar = not (adiar and new_level == cur["level"] and not mudou_faixa)
    if gravar:
        async with c.lock:
            if adiar:                          # ganho de mensagem: vale sobre o XP atual do banco, não sobre o da memória
                ganho = new_xp - cur["xp"]
                await _sincronizar(base, [uid])
                cur = await get_user(base, uid)
                new_xp, new_level, mudou_faixa = calcular(cur["xp"] + ganho)
            c.users[uid]["xp"] = c.dirty[uid] = new_xp      # se a gravação falhar, o flush tenta de novo
            await _gravar_xp(base, {uid: new_xp})
    else:
        c.users[uid]["xp"] = c.dirty[uid] = new_xp
    res = dict(old_xp=cur["xp"], xp=new_xp, old_level=cur["level"], level=new_level,
               old_tier=tier_for(cur["level"]), tier=tier_for(new_level), applied=[])
    if not gravar:
        return res
    if APLICAR_HP_AO_MUDAR_DE_FAIXA and mudou_faixa:
        res["applied"] = await _apply_tier_delta(base, uid, cur["level"], new_level)
    return res


async def add_xp(base, uid, amount):
    cur = await get_user(base, uid, fresco=True)
    return await set_xp(base, uid, cur["xp"] + int(amount))


def bar_base(xp, unlimited=False):
    """(nível, XP do início do nível, XP necessário no nível) usado pelas porcentagens. No nível máximo vale o nível anterior."""
    lvl = level_from_xp(xp, unlimited)
    if not unlimited:
        lvl = min(lvl, LEVEL_MAX - 1)
    return lvl, total_xp(lvl), xp_to_next(lvl)


async def set_xp_pct(base, uid, pct):
    """Deixa o jogador com `pct`% da barra do nível atual (0-100). 100% = 1 XP antes de subir (não passa de nível sozinho)."""
    cur = await get_user(base, uid, fresco=True)
    _, start, need = bar_base(cur["xp"], cur["unlimited"])
    return await set_xp(base, uid, start + min(int(need * pct / 100 + 0.5), need - 1))


async def add_xp_pct(base, uid, pct):
    """Soma (pct > 0) ou remove (pct < 0) `pct`% da barra do nível atual. Pode subir/descer de nível, como o valor fixo."""
    cur = await get_user(base, uid, fresco=True)
    _, _, need = bar_base(cur["xp"], cur["unlimited"])
    delta = int(need * abs(pct) / 100 + 0.5)
    return await set_xp(base, uid, cur["xp"] + (delta if pct >= 0 else -delta))


async def set_level(base, uid, level):
    cur = await get_user(base, uid, fresco=True)
    return await set_xp(base, uid, total_xp(clamp_level(level, cur["unlimited"])))


async def add_level(base, uid, delta):
    cur = await get_user(base, uid, fresco=True)
    return await set_xp(base, uid, total_xp(clamp_level(cur["level"] + int(delta), cur["unlimited"])))


# ---------------- boost ----------------
async def set_user_boost(base, uid, pct, ate=0):
    """Define o boost do jogador. `ate` = fim (epoch em segundos); 0 = sem prazo. pct 0 remove."""
    await get_user(base, uid)                                  # garante a entrada no cache
    pct = _clamp_boost(pct)
    ate = int(ate) if pct else 0
    await base.upsert_many([("user", str(uid), "xpboost", str(pct)), ("user", str(uid), "xpboost_ate", str(ate))])
    e = _c(base).users[str(uid)]
    e["boost"], e["ate"] = pct, ate


async def set_server_boost(base, guild_id, pct, ate=0):
    pct = _clamp_boost(pct)
    await base.upsert_many([("server", str(guild_id), "xpboost", str(pct)), ("server", str(guild_id), "xpboost_ate", str(int(ate) if pct else 0))])
    _c(base).server.pop(str(guild_id), None)


async def listar_boosts(base):
    """Boosts de jogador em vigor: [(uid, pct, fim epoch ou 0)], do maior para o menor. Leitura pesada: só para o !xpboost lista."""
    pcts = await base.list_values("user", "xpboost")
    ates = dict(await base.list_values("user", "xpboost_ate"))
    out = []
    for uid, v in pcts:
        pct = _clamp_boost(_int(v, 0))
        ate = _int(ates.get(uid), 0)
        if boost_ativo(pct, ate):
            out.append((uid, pct, ate))
    return sorted(out, key=lambda x: (-x[1], x[0]))


def limpar_servidor(base, guild_id):
    """Esquece o xp_travado/xpboost em cache do servidor (use depois de gravar a variável por outro caminho)."""
    _c(base).server.pop(str(guild_id), None)


# ---------------- XP por mensagem ----------------
_LAST = {}   # uid -> instante da última mensagem que deu XP (cooldown na memória: não gasta banco)


def guild_allowed(guild_id):
    ids = {x.strip() for x in os.environ.get("XP_GUILD_IDS", "").split(",") if x.strip()}
    return not ids or str(guild_id) in ids


def canal_da_xp(channel):
    """False para canal sem categoria, categoria/canal da lista de bloqueio (thread herda do canal-pai)."""
    if channel is None:
        return False
    pai = getattr(channel, "parent", None)
    alvo = pai if pai is not None else channel
    if getattr(channel, "id", None) in CANAIS_SEM_XP or getattr(alvo, "id", None) in CANAIS_SEM_XP:
        return False
    cat = getattr(alvo, "category_id", None)
    return cat is not None and cat not in CATEGORIAS_SEM_XP


def sortear_xp(chars, rng=random):
    """XP base: sorteio entre XP_MIN (50) e X, sendo X = caracteres da mensagem limitado a 50..250 (mensagem curta = sempre 50)."""
    x = max(XP_MIN, min(XP_MAX, int(chars or 0)))
    return rng.randint(XP_MIN, x)


def boost_de_cargos(member):
    """Soma o boost (%) dos cargos de BOOST_CARGOS que o membro tem. Sem acesso ao banco (os cargos vêm na mensagem)."""
    ids = {getattr(r, "id", None) for r in (getattr(member, "roles", None) or ())}
    return sum(v for k, v in BOOST_CARGOS.items() if k in ids)


def char_boost(chars):
    """Bônus (%) por tamanho da mensagem: 10% a cada 500 caracteres (500→10, 1000→20, 1500→30); mais de 1900 → 40%."""
    chars = max(0, int(chars or 0))
    if chars > CHARS_LIMITE_MAX:
        return BOOST_MAX_CHARS
    return (chars // CHARS_POR_BLOCO) * BOOST_POR_BLOCO


async def award_message_xp(base, uid, guild_id, now=None, rng=random, chars=0, extra_boost=0):
    """Dá XP por mensagem (se fora do cooldown). Devolve o resultado de set_xp (+ `gain`, `boost`) ou None.

    Ordem pensada para não tocar no banco à toa: servidor permitido → cooldown (memória) → config do servidor (cache de 60 s)
    → jogador (cache; 1 leitura só na primeira vez). O XP só vai ao banco no flush ou quando sobe de nível."""
    if not guild_allowed(guild_id):
        return None
    now = time.monotonic() if now is None else now
    if now - _LAST.get(str(uid), -1e9) < COOLDOWN_S:
        return None
    cfg = await _server_cfg(base, guild_id, now)
    if cfg["travado"]:                                   # !travarxp: ninguém ganha XP por mensagem
        return None
    cur = await get_user(base, uid)
    if not cur["unlimited"] and cur["level"] >= LEVEL_MAX:
        return None
    _LAST[str(uid)] = now
    cb = char_boost(chars)
    boost = cur["boost"] + boost_ativo(cfg["boost"], cfg["ate"]) + cb + int(extra_boost)   # os bônus se somam (jogador + servidor + tamanho + cargo)
    gain = max(1, round(sortear_xp(chars, rng) * (1 + boost / 100)))
    res = await set_xp(base, uid, cur["xp"] + gain, adiar=True)
    res.update(gain=gain, boost=boost, char_boost=cb, cargo_boost=int(extra_boost))
    return res


def n(v):
    """1234567 -> '1.234.567'"""
    return f"{int(v):,}".replace(",", ".")
