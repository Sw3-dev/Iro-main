"""Sistema de níveis/XP (inspirado no Arcane): XP por mensagem, nível 0-100, HP/Chakra base por nível e boost de XP.

Lógica pura (sem discord): os comandos e o embed ficam em natives.py; o gancho de mensagens e de $hasRole, em bot.py.
Variáveis de usuário (mesmo banco dos comandos do CC): `xp` (XP total), `nivel`, `xpboost` (1-100, %).
Variável de servidor: `xpboost` (1-100, %, vale para todos).
"""
import bisect
import os
import random
import time

from . import racas
from .util import fmt, is_number, num

# ---------------- configuração (igual ao painel do Arcane) ----------------
LEVEL_MAX = 100
XP_MIN, XP_MAX = 15, 40          # XP aleatório por mensagem
COOLDOWN_S = 30                  # tempo de recarga entre mensagens que dão XP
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
    """XP necessário para sair de `level` e ir para `level+1` (fórmula estilo MEE6)."""
    return 5 * level * level + 50 * level + 100


_CUM = [0]
for _l in range(LEVEL_MAX):
    _CUM.append(_CUM[-1] + xp_to_next(_l))


def total_xp(level):
    """XP total que marca o início de `level`."""
    return _CUM[max(0, min(LEVEL_MAX, level))]


def level_from_xp(xp):
    return min(LEVEL_MAX, max(0, bisect.bisect_right(_CUM, int(xp)) - 1))


def clamp_level(level):
    return max(0, min(LEVEL_MAX, int(level)))


def tier_for(level):
    """(nível inicial da faixa, HP, Chakra) do nível. Nível 0 usa a primeira faixa."""
    cur = TIERS[0]
    for t in TIERS:
        if level >= t[0]:
            cur = t
    return cur[0], cur[1], cur[2]


def next_tier(level):
    for t in TIERS:
        if t[0] > level and (t[1], t[2]) != tier_for(level)[1:]:
            return t[0], t[1], t[2]
    return None


def _role_ranges():
    """ID do cargo -> (nível mínimo, nível máximo) da faixa. Faixas sem cargo próprio estendem a anterior."""
    starts = [(t[0], t[3]) for t in TIERS if t[3] is not None]
    out = {}
    for i, (s, rid) in enumerate(starts):
        lo = 0 if i == 0 else s
        hi = (starts[i + 1][0] - 1) if i + 1 < len(starts) else LEVEL_MAX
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
            lvl = (await get_user(base, uid))["level"]
        except Exception:      # banco indisponível: não derruba o comando
            return None
        if cache is not None:
            cache[key] = lvl
    return rng[0] <= lvl <= rng[1]


# ---------------- leitura / escrita ----------------
def _int(v, default=0):
    return int(num(v)) if is_number(str(v)) else default


async def get_user(base, uid):
    d = await base.load_scope("user", str(uid))
    xp = max(0, _int(d.get("xp"), 0))
    return dict(xp=xp, level=level_from_xp(xp), boost=_clamp_boost(_int(d.get("xpboost"), 0)), raw=d)


def _clamp_boost(v):
    return max(0, min(100, int(v)))


async def xp_travado(base, guild_id):
    """True se a staff travou o ganho de XP no servidor (variável de servidor `xp_travado` = true; ver !travarxp)."""
    d = await base.load_scope("server", str(guild_id))
    return str(d.get("xp_travado", "")).strip().lower() in ("true", "on", "sim", "1")


async def get_server_boost(base, guild_id):
    d = await base.load_scope("server", str(guild_id))
    return _clamp_boost(_int(d.get("xpboost"), 0))


def progress(xp):
    """(nível, xp dentro do nível, xp necessário no nível). No nível máximo: barra cheia."""
    lvl = level_from_xp(xp)
    if lvl >= LEVEL_MAX:
        return lvl, 0, 0
    return lvl, xp - total_xp(lvl), xp_to_next(lvl)


def bar(xp, size=12):
    lvl, cur, need = progress(xp)
    filled = size if need == 0 else int(size * cur / need)
    return "█" * filled + "░" * (size - filled)


# Barra de nível com emojis personalizados do servidor. 10 peças cabem numa linha do embed no PC e no celular.
BAR_SIZE = 10
BAR_EMOJIS = ("barraesqcheia", "barrameiocheia", "barradircheia", "barraesqvazia", "barrameiovazia", "barradirvazia")


def bar_emoji(xp, emojis, size=BAR_SIZE):
    """`emojis`: {nome em minúsculas: texto do emoji}, ex. {"barraesqcheia": "<:Barraesqcheia:123>", ...}.
    Primeira peça = esq, última = dir, as do meio = meio; cada uma cheia ou vazia conforme o progresso do nível.
    Devolve None se faltar algum dos 6 emojis (o chamador usa a barra de texto)."""
    if any(k not in emojis for k in BAR_EMOJIS):
        return None
    lvl, cur, need = progress(xp)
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


async def set_xp(base, uid, new_xp):
    """Define o XP total (limitado a 0..XP do nível máximo), atualiza `nivel` e ajusta HP/Chakra se a faixa mudou."""
    cur = await get_user(base, uid)
    new_xp = max(0, min(total_xp(LEVEL_MAX), int(new_xp)))
    new_level = level_from_xp(new_xp)
    await base.upsert_many([("user", str(uid), "xp", str(new_xp)), ("user", str(uid), "nivel", str(new_level))])
    changed = []
    if APLICAR_HP_AO_MUDAR_DE_FAIXA and tier_for(cur["level"])[1:] != tier_for(new_level)[1:]:
        changed = await _apply_tier_delta(base, uid, cur["level"], new_level)
    return dict(old_xp=cur["xp"], xp=new_xp, old_level=cur["level"], level=new_level,
                old_tier=tier_for(cur["level"]), tier=tier_for(new_level), applied=changed)


async def add_xp(base, uid, amount):
    cur = await get_user(base, uid)
    return await set_xp(base, uid, cur["xp"] + int(amount))


def bar_base(xp):
    """(nível, XP do início do nível, XP necessário no nível) usado pelas porcentagens. No nível máximo vale o nível anterior."""
    lvl = min(level_from_xp(xp), LEVEL_MAX - 1)
    return lvl, total_xp(lvl), xp_to_next(lvl)


async def set_xp_pct(base, uid, pct):
    """Deixa o jogador com `pct`% da barra do nível atual (0-100). 100% = 1 XP antes de subir (não passa de nível sozinho)."""
    cur = await get_user(base, uid)
    _, start, need = bar_base(cur["xp"])
    return await set_xp(base, uid, start + min(int(need * pct / 100 + 0.5), need - 1))


async def add_xp_pct(base, uid, pct):
    """Soma (pct > 0) ou remove (pct < 0) `pct`% da barra do nível atual. Pode subir/descer de nível, como o valor fixo."""
    cur = await get_user(base, uid)
    _, _, need = bar_base(cur["xp"])
    delta = int(need * abs(pct) / 100 + 0.5)
    return await set_xp(base, uid, cur["xp"] + (delta if pct >= 0 else -delta))


async def set_level(base, uid, level):
    return await set_xp(base, uid, total_xp(clamp_level(level)))


async def add_level(base, uid, delta):
    cur = await get_user(base, uid)
    return await set_xp(base, uid, total_xp(clamp_level(cur["level"] + int(delta))))


# ---------------- boost ----------------
async def set_user_boost(base, uid, pct):
    await base.upsert_many([("user", str(uid), "xpboost", str(_clamp_boost(pct)))])


async def set_server_boost(base, guild_id, pct):
    await base.upsert_many([("server", str(guild_id), "xpboost", str(_clamp_boost(pct)))])


# ---------------- XP por mensagem ----------------
_LAST = {}   # uid -> instante da última mensagem que deu XP (cooldown na memória: não gasta banco)


def guild_allowed(guild_id):
    ids = {x.strip() for x in os.environ.get("XP_GUILD_IDS", "").split(",") if x.strip()}
    return not ids or str(guild_id) in ids


def char_boost(chars):
    """Bônus (%) por tamanho da mensagem: 10% a cada 500 caracteres (500→10, 1000→20, 1500→30); mais de 1900 → 40%."""
    chars = max(0, int(chars or 0))
    if chars > CHARS_LIMITE_MAX:
        return BOOST_MAX_CHARS
    return (chars // CHARS_POR_BLOCO) * BOOST_POR_BLOCO


async def award_message_xp(base, uid, guild_id, now=None, rng=random, chars=0):
    """Dá XP por mensagem (se fora do cooldown). Devolve o resultado de set_xp (+ `gain`, `boost`) ou None."""
    if not guild_allowed(guild_id):
        return None
    if await xp_travado(base, guild_id):                 # !travarxp: ninguém ganha XP por mensagem
        return None
    now = time.monotonic() if now is None else now
    if now - _LAST.get(str(uid), -1e9) < COOLDOWN_S:
        return None
    _LAST[str(uid)] = now
    cur = await get_user(base, uid)
    if cur["level"] >= LEVEL_MAX:
        return None
    cb = char_boost(chars)
    boost = cur["boost"] + await get_server_boost(base, guild_id) + cb     # os bônus se somam (jogador + servidor + tamanho)
    gain = max(1, round(rng.randint(XP_MIN, XP_MAX) * (1 + boost / 100)))
    res = await set_xp(base, uid, cur["xp"] + gain)
    res.update(gain=gain, boost=boost, char_boost=cb)
    return res


def n(v):
    """1234567 -> '1.234.567'"""
    return f"{int(v):,}".replace(",", ".")