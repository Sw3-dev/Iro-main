"""Funções $ extras do CC (tempo, cooldowns, arrays, regex, mensagens/botões/cargos, awaitMessage, ranking).

Semântica conforme a documentação oficial (doc.ccommandbot.com). Importado no fim de funcs.py.
Funções que mexem no Discord chamam métodos opcionais do `env` (ver DiscordEnv em bot.py).
"""
import asyncio
import math
import random
import re
import time
from datetime import datetime, timedelta, timezone

from .curl import text_to_spec
from .funcs import FUNCS, ZERO, _arg, _uid, fn
from .util import Stop, fmt, is_number, num

# funções usadas sem colchetes (`$hour`, `$disableButton`...)
ZERO.update({"disablebutton", "deletecommand", "sentmessageid", "arraylength", "arrayjoin", "arrayshuffle"})

MAX_WAIT = 120          # teto de $wait (s): o comando segura o lock do usuário enquanto espera
AWAIT_DEFAULT = 60      # $awaitMessage sem timeout
AWAIT_MAX = 600
TEXTS_PT = True         # mensagens de cooldown (%time%) em português; False = inglês do doc


# ---------------- duração ----------------
def parse_duration(s):
    """'10s', '1m', '2h', '1d', '1h30m', '500ms' -> segundos (float) ou None."""
    s = (s or "").strip().lower()
    if not s:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*(ms|d|h|m|s)", s)
    if not parts or "".join(f"{v}{u}" for v, u in parts) != re.sub(r"\s+", "", s):
        return None
    mult = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}
    return sum(float(v) * mult[u] for v, u in parts)


# ---------------- tempo ----------------
def _tz(run):
    return getattr(run, "tz", None) or timezone.utc


def _parse_tz(name):
    name = name.strip()
    m = re.fullmatch(r"(?:UTC|GMT)\s*([+-])(\d{1,2})(?::?(\d{2}))?", name, re.I)
    if m:
        d = timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
        return timezone(d if m.group(1) == "+" else -d)
    if name.upper() in ("UTC", "GMT", "Z", ""):
        return timezone.utc
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return None


@fn("timezone")
async def _timezone(run, a):
    tz = _parse_tz(_arg(a, 0))
    if tz is not None:
        run.tz = tz
    return ""


def _now(run):
    return datetime.now(_tz(run))


@fn("hour")
async def _hour(run, a):
    return str(_now(run).hour)


@fn("minute")
async def _minute(run, a):
    return str(_now(run).minute)


@fn("timestamp", "datestamp")
async def _timestamp(run, a):
    ms = int(time.time() * 1000)
    return str(ms // 1000) if _arg(a, 0).strip().lower() in ("yes", "true", "sim") else str(ms)


_MACROS = re.compile(r"%(0hr/12|hr/12|0hr|hr|0d|dn|d|y|0ms|ms|0min|min|0m|mn|m|0s|s|ampm|tz)%", re.I)


def _macro(dt, k):
    k = k.lower()
    h12 = dt.hour % 12 or 12
    return {"d": str(dt.day), "0d": f"{dt.day:02d}", "dn": dt.strftime("%A"), "y": str(dt.year),
            "hr": str(dt.hour), "0hr": f"{dt.hour:02d}", "hr/12": str(h12), "0hr/12": f"{h12:02d}",
            "ms": str(dt.microsecond // 1000), "0ms": f"{dt.microsecond // 1000:03d}",
            "min": str(dt.minute), "0min": f"{dt.minute:02d}", "m": str(dt.month), "0m": f"{dt.month:02d}",
            "mn": dt.strftime("%B"), "s": str(dt.second), "0s": f"{dt.second:02d}",
            "ampm": "PM" if dt.hour >= 12 else "AM", "tz": dt.tzname() or "UTC"}[k]


@fn("timetodate")
async def _timetodate(run, a):
    if not is_number(_arg(a, 0).strip()):
        return "Invalid Date"
    ts = num(_arg(a, 0).strip()) / 1000.0
    dt = datetime.fromtimestamp(ts, _tz(run))
    pat = _arg(a, 1) or "%y%-%0m%-%0d% %0hr%:%0min%:%0s%"
    return _MACROS.sub(lambda m: _macro(dt, m.group(1)), pat)


# ---------------- esperas / apagar / editar ----------------
@fn("wait")
async def _wait(run, a):
    d = parse_duration(_arg(a, 0))
    if d:
        await asyncio.sleep(min(d, MAX_WAIT))
    return ""


@fn("deletein")
async def _deletein(run, a):
    d = parse_duration(_arg(a, 0))
    if d is not None:
        run.delete_in = d
    return ""


@fn("editin")
async def _editin(run, a):
    d = parse_duration(_arg(a, 0))
    if d is not None:
        run.edits.append((d, ";".join(a[1:])))
    return ""


@fn("deletecommand")
async def _deletecommand(run, a):
    d = parse_duration(_arg(a, 0)) or 0
    await run.env.delete_command(d)
    return ""


@fn("deletemessage")
async def _deletemessage(run, a):
    # doc: [canal;mensagem]; os comandos usam também `$deleteMessage[$messageID]` (1 arg)
    ch, mid = (run.env.channel_id, _arg(a, 0).strip()) if len(a) < 2 else (_arg(a, 0).strip() or run.env.channel_id, _arg(a, 1).strip())
    if mid.isdigit():
        await run.env.delete_message(ch, mid)
    return ""


@fn("sentmessageid")
async def _sentmessageid(run, a):
    return run.last_sent


@fn("channelsendmessage")
async def _channelsendmessage(run, a):
    ch = _arg(a, 0).strip() or run.env.channel_id
    mid = await run.env.send_to_channel(ch, text_to_spec(_arg(a, 1)))
    if mid:
        run.last_sent = mid
        run.sent.append(mid)
    return mid if _arg(a, 2).strip().lower() == "yes" and mid else ""


@fn("editmessage")
async def _editmessage(run, a):
    mid, text = _arg(a, 0).strip(), _arg(a, 1)
    if mid.isdigit():
        await run.env.edit_message(_arg(a, 2).strip() or run.env.channel_id, mid, text_to_spec(text))
    return ""


@fn("latestmessage")
async def _latestmessage(run, a):
    ch = _arg(a, 0).strip() or run.env.channel_id
    uid = _arg(a, 1).strip()
    uid = "" if uid.lower() in ("everyone", "all") else uid
    got = await run.env.latest_message(ch, uid, _arg(a, 2).strip().lower() == "yes")
    return got if got is not None else "undefined"


@fn("removebuttons")
async def _removebuttons(run, a):
    mid = _arg(a, 0).strip()
    if mid.isdigit():
        await run.env.edit_buttons(run.env.channel_id, mid, "remove", [x.strip() for x in a[1:] if x.strip()])
    return ""


@fn("disablebutton")
async def _disablebutton(run, a):
    mid = _arg(a, 0).strip() or run.env.message_id
    key = _arg(a, 1).strip() or run.env.button_id      # sem chave: o botão clicado (ou, sem clique, o último)
    if mid.isdigit():
        await run.env.edit_buttons(_arg(a, 2).strip() or run.env.channel_id, mid, "disable", [key] if key else [])
    return ""


@fn("interactionreply")
async def _interactionreply(run, a):
    text = _arg(a, 0)
    if not text.strip():            # corpo vazio: o embed montado com $title/$description sai na resposta final
        return ""
    spec = text_to_spec(text)
    if _arg(a, 1).strip().lower() == "yes":
        spec["flags"] = set(spec["flags"]) | {"ephemeral"}
    mid = await run.env.interaction_reply(spec)
    if mid:
        run.last_sent = mid
    return mid if _arg(a, 2).strip().lower() == "yes" and mid else ""


# ---------------- cargos ----------------
@fn("hasroles")
async def _hasroles(run, a):
    uid = _uid(run, _arg(a, 0))
    for r in a[1:]:
        if r.strip() and not await run.env.has_role(uid, r.strip()):
            return "false"
    return "true"


@fn("giveroles")
async def _giveroles(run, a):
    roles = [r.strip() for r in a[1:] if r.strip().isdigit()]
    if _arg(a, 0).strip().isdigit() and roles:
        await run.env.give_roles(_arg(a, 0).strip(), roles)
    return ""


# ---------------- cooldowns ----------------
def _fmt_remaining(sec):
    sec = max(int(math.ceil(sec)), 0)
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    names = (("dia", "dias"), ("hora", "horas"), ("minuto", "minutos"), ("segundo", "segundos")) if TEXTS_PT else \
        (("day", "days"), ("hour", "hours"), ("minute", "minutes"), ("second", "seconds"))
    parts = [f"{v} {n[0] if v == 1 else n[1]}" for v, n in zip((d, h, m, s), names) if v] or [f"0 {names[3][1]}"]
    e = " e " if TEXTS_PT else " and "
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + e + parts[-1]


def _placeholders(msg, remaining, until):
    sec = max(int(math.ceil(remaining)), 0)
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    rep = {"%time%": _fmt_remaining(remaining), "%days%": d, "%hrs%": h, "%mins%": m, "%secs%": s,
           "%timestamp%": int(until), "%relative%": f"<t:{int(until)}:R>"}
    for k, v in rep.items():
        msg = msg.replace(k, str(v))
    return msg


async def _cooldown(run, kind, ident, a):
    secs = parse_duration(_arg(a, 0)) if _arg(a, 0).strip() else 5.0
    if secs is None:
        secs = 5.0
    name = f"cd:{kind}:{run.cmd_key}:{ident}"
    now = time.time()
    cur = await run.store.get("server", "cc_cooldown", name)
    if cur is not None and is_number(cur) and num(cur) > now:
        raise Stop(_placeholders(_arg(a, 1), num(cur) - now, num(cur)))
    await run.store.set("server", "cc_cooldown", name, str(now + secs))
    return ""


@fn("cooldown")
async def _cooldown_user(run, a):
    return await _cooldown(run, "user", _arg(a, 2).strip() or run.env.author_id, a)


@fn("channelcooldown")
async def _cooldown_channel(run, a):
    return await _cooldown(run, "channel", run.env.channel_id, a)


@fn("servercooldown")
async def _cooldown_server(run, a):
    return await _cooldown(run, "server", run.env.guild_id, a)


# ---------------- texto ----------------
@fn("regexmatch")
async def _regexmatch(run, a):
    text, pat, flags = _arg(a, 0), _arg(a, 1), _arg(a, 2).lower()
    group, sep = _arg(a, 3).strip().lower() or "0", _arg(a, 4)
    f = (re.I if "i" in flags else 0) | (re.M if "m" in flags else 0) | (re.S if "s" in flags else 0)
    try:
        rx = re.compile(pat, f)
    except re.error:
        return ""
    if "g" in flags:
        out = []
        for m in rx.finditer(text):
            if group == "all":
                out.append(m.group(0))
            elif group.isdigit() and int(group) <= (rx.groups):
                out.append(m.group(int(group)) or "")
        return sep.join(out)
    m = rx.search(text)
    if not m:
        return ""
    if group == "all":
        return (sep or ",").join([m.group(0)] + [g or "" for g in m.groups()])
    return (m.group(int(group)) or "") if group.isdigit() and int(group) <= rx.groups else ""


@fn("repeatmessage")
async def _repeatmessage(run, a):
    n = int(num(_arg(a, 0))) if is_number(_arg(a, 0).strip()) else 0
    return ";".join(a[1:]) * max(min(n, 2000), 0)


@fn("argscheck")
async def _argscheck(run, a):
    m = re.fullmatch(r"\s*([<>]?)\s*(\d+)\s*", _arg(a, 0))
    if not m:
        return ""
    n, want = len(run.env.message_text.split()), int(m.group(2))
    ok = n < want if m.group(1) == "<" else n > want if m.group(1) == ">" else n == want
    if not ok:
        raise Stop(";".join(a[1:]))
    return ""


# ---------------- arrays ----------------
def _arr(run, name, create=False):
    k = name.strip()
    if create:
        run.arrays[k] = []
    return run.arrays.setdefault(k, [])


def _idx(v):
    v = v.strip()
    return int(v) if re.fullmatch(r"-?\d+", v) else None


@fn("arraycreate")
async def _arraycreate(run, a):
    sep = _arg(a, 1) if len(a) > 1 else ","
    txt = _arg(a, 0)
    run.arrays[_arg(a, 2).strip()] = txt.split(sep) if sep != "" else list(txt)
    return ""


@fn("textsplit")
async def _textsplit(run, a):
    sep = _arg(a, 1) if _arg(a, 1) != "" else ","
    run.arrays[""] = _arg(a, 0).split(sep)
    return ""


@fn("splittext")
async def _splittext(run, a):
    i = _idx(_arg(a, 0))
    arr = _arr(run, "")
    return arr[i - 1] if i and 0 < i <= len(arr) else "undefined"


@fn("arrayget")
async def _arrayget(run, a):
    i, arr = _idx(_arg(a, 0)), _arr(run, _arg(a, 1))
    return arr[i - 1] if i and 0 < i <= len(arr) else "undefined"


@fn("arraylength")
async def _arraylength(run, a):
    return str(len(_arr(run, _arg(a, 0))))


@fn("arrayset")
async def _arrayset(run, a):
    i, arr = _idx(_arg(a, 0)), _arr(run, _arg(a, 2))
    if i and 0 < i <= len(arr):
        arr[i - 1] = _arg(a, 1)
    return ""


@fn("arraypush")
async def _arraypush(run, a):
    _arr(run, _arg(a, 1)).append(_arg(a, 0))
    return ""


@fn("arrayshuffle")
async def _arrayshuffle(run, a):
    random.shuffle(_arr(run, _arg(a, 0)))
    return ""


@fn("arrayslice")
async def _arrayslice(run, a):
    arr = _arr(run, _arg(a, 2))
    lo = _idx(_arg(a, 0)) or 1
    hi = _idx(_arg(a, 1)) if _arg(a, 1).strip() else len(arr)
    arr[:] = arr[max(lo, 1) - 1:max(hi or 0, 0)]       # inclusivo nos dois lados (doc: slice[2;3] -> 2º e 3º)
    return ""


@fn("arrayjoin")
async def _arrayjoin(run, a):
    return (_arg(a, 0) if a else ",").join(_arr(run, _arg(a, 1)))


# ---------------- ranking ----------------
@fn("userleaderboard")
async def _userleaderboard(run, a):
    var = _arg(a, 0).strip().lower()
    order = (_arg(a, 1).strip().lower() or "highest-first")
    fmt_s = _arg(a, 2) or "{top}.- {username} - {value}"
    lim = min(max(int(num(_arg(a, 3))) if is_number(_arg(a, 3).strip()) else 10, 1), 40)
    page = max(int(num(_arg(a, 4))) if is_number(_arg(a, 4).strip()) else 1, 1)
    rows = await run.env.list_values("user", var)
    asc = order in ("lowest-first", "desc")        # `desc`/`asc` são aliases invertidos (doc): asc = maior primeiro
    rows = [(i, v) for i, v in rows if is_number(str(v).strip())]
    rows.sort(key=lambda r: num(r[1]), reverse=not asc)
    out = []
    for pos, (uid, raw) in enumerate(rows[(page - 1) * lim: page * lim], start=(page - 1) * lim + 1):
        uname = await run.env.username(uid) or uid
        nick = await run.env.nickname(uid) or uname
        rep = {"{top}": pos, "{rank}": pos, "{value}": fmt(num(raw)), "{raw_value}": raw, "{id}": uid,
               "{mention}": f"<@{uid}>", "{username}": uname, "{nickname}": nick, "{tag}": uname, "{discriminator}": "0"}
        line = fmt_s
        for k, v in rep.items():
            line = line.replace(k, str(v))
        out.append(line)
    return "\n".join(out)


# ---------------- $awaitMessage ----------------
@fn("awaitmessage")
async def _awaitmessage(run, a):
    prompt, who = _arg(a, 0), _arg(a, 1).strip()
    who = "" if who.lower() in ("everyone", "all") else who
    t = parse_duration(_arg(a, 2)) if _arg(a, 2).strip() else AWAIT_DEFAULT
    t = min(t if t is not None else AWAIT_DEFAULT, AWAIT_MAX)
    if prompt.strip():
        mid = await run.env.send_message(text_to_spec(prompt))
        if mid:
            run.last_sent = mid
    got = await run.env.await_message(who, t)
    if got is None:
        return "undefined"
    content, mid = got
    return mid if _arg(a, 3).strip().lower() == "yes" else content