"""Funções $ extras do CC, em um arquivo só (importado no fim de funcs.py; runtime.py usa BLOCKS e call_user).

Seções: 1) tempo, cooldowns, mensagens/botões/cargos, arrays, regex, ranking, $awaitMessage
        2) imagens ($image*, Pillow)
        3) funções do usuário ($function/$return/$callFunction), laços ($forEach/$arrayMap) e objetos JSON ($object*)

Semântica conforme a documentação oficial (doc.ccommandbot.com). Funções que mexem no Discord chamam métodos
do `env` (ver DiscordEnv em bot.py).

Imagens: fontes em ./fonts (ao lado do bot.py) ou no sistema; sem a fonte pedida usa DejaVu Sans.
`$imageOutput` devolve `attachment://imagemN.png`; o bot anexa o arquivo se a mensagem referenciar esse nome.
"""
import asyncio
import io
import json
import logging
import math
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from .curl import text_to_spec
from .funcs import FUNCS, ZERO, _arg, _uid, fn
from .util import ReturnSignal, Stop, fmt, is_number, num

try:
    from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont
except ImportError:          # Pillow ausente: as funções de imagem viram no-op e $imageOutput devolve vazio
    Image = None
    
log = logging.getLogger("ccpy")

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
    return _arg(a, 0).join(_arr(run, _arg(a, 1)))      # sem separador: junta direto (usado p/ montar {button:..}{button:..})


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


# ======================================================================
# 2) IMAGENS
# ======================================================================
ZERO.add("imageoutput")
MAX_SIDE = 4000
FONT_DIRS = [Path(__file__).resolve().parent.parent / "fonts", Path("fonts"), Path("/usr/share/fonts"),
             Path("/usr/local/share/fonts"), Path.home() / ".fonts"]


class Canvas:
    def __init__(self, w, h):
        self.img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        self.loaded = {}
        self.font, self.size, self.align, self.weight = "DejaVu Sans", 30, "left", "regular"
        self.baseline, self.line_h, self.color, self.stroke_w = "bottom", 1.2, (0, 0, 0, 255), 2


def _cv(run):
    return getattr(run, "canvas", None)


# ---------------- cor ----------------
def parse_color(s, default=(0, 0, 0, 255), opacity=None):
    s = (s or "").strip()
    c = default
    m = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)", s, re.I)
    try:
        if m:
            a = float(m.group(4)) if m.group(4) is not None else 1.0
            c = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(round(a * 255)))
        elif s:
            c = ImageColor.getcolor(s, "RGBA")
    except ValueError:
        c = default
    if opacity is not None and is_number(str(opacity).strip()):
        c = c[:3] + (int(round(max(0.0, min(1.0, num(str(opacity).strip()))) * 255)),)
    return c


# ---------------- fontes ----------------
@lru_cache(maxsize=1)
def _font_files():
    out = []
    for d in FONT_DIRS:
        if d.is_dir():
            for root, _, files in os.walk(d):
                out += [os.path.join(root, f) for f in files if f.lower().endswith((".ttf", ".otf"))]
    return out


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


@lru_cache(maxsize=256)
def _load_font(name, bold, italic, size):
    want = _norm(name)
    for fam in (want, "dejavusans"):
        cands = [f for f in _font_files() if _norm(Path(f).stem).startswith(fam)]
        if not cands:
            continue

        def score(f):
            st = _norm(Path(f).stem)[len(fam):]
            b, i = "bold" in st, ("italic" in st or "oblique" in st)
            return (b != bold) * 2 + (i != italic) * 2 + (len(st) > 0 and not (b or i)) + len(st) * 0.001
        for f in sorted(cands, key=score):
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _font(cv):
    w = cv.weight.lower()
    return _load_font(cv.font, "bold" in w, "italic" in w, int(cv.size))


# ---------------- construção ----------------
@fn("imagecreate")
async def _imagecreate(run, a):
    if Image is None or not (is_number(_arg(a, 0).strip()) and is_number(_arg(a, 1).strip())):
        return ""
    w, h = int(num(_arg(a, 0).strip())), int(num(_arg(a, 1).strip()))
    if 0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE:
        run.canvas = Canvas(w, h)
    return ""


@fn("imageloadfromurl")
async def _imageloadfromurl(run, a):
    cv, name, url = _cv(run), _arg(a, 0).strip(), _arg(a, 1).strip()
    if cv is None or not name or not url.startswith("http"):
        return ""
    try:
        data = await run.env.fetch_bytes(url)
        im = Image.open(io.BytesIO(data))
        im.seek(0)                       # GIF: primeiro quadro
        cv.loaded[name] = im.convert("RGBA")
    except Exception as e:                # URL fora do ar / não é imagem: o desenho dela vira no-op, mas avisa no log
        log.warning("$imageLoadFromURL falhou (%s, %s): %s: %s", name, url[:80], type(e).__name__, e)
    return ""


def _n(a, i, default):
    v = _arg(a, i).strip()
    return int(round(num(v))) if is_number(v) else default


@fn("imagedraw")
async def _imagedraw(run, a):
    cv = _cv(run)
    src = cv.loaded.get(_arg(a, 0).strip()) if cv else None
    if src is None:
        return ""
    x, y = _n(a, 1, 0), _n(a, 2, 0)
    w, h = _n(a, 3, src.width), _n(a, 4, src.height)
    if w <= 0 or h <= 0 or w > MAX_SIDE or h > MAX_SIDE:
        return ""
    im = src.resize((w, h), Image.LANCZOS) if (w, h) != src.size else src
    if is_number(_arg(a, 5).strip()):
        alpha = im.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, num(_arg(a, 5).strip())))))
        im = im.copy()
        im.putalpha(alpha)
    cv.img.paste(im, (x, y), im)
    return ""


@fn("imagecrop")
async def _imagecrop(run, a):
    cv = _cv(run)
    src = cv.loaded.get(_arg(a, 0).strip()) if cv else None
    if src is not None:
        x, y, w, h = _n(a, 1, 0), _n(a, 2, 0), _n(a, 3, src.width), _n(a, 4, src.height)
        cv.loaded[_arg(a, 0).strip()] = src.crop((x, y, x + w, y + h))
    return ""


def _rect(cv, a):
    x, y = _n(a, 1, 0), _n(a, 2, 0)
    return x, y, x + _n(a, 3, cv.img.width), y + _n(a, 4, cv.img.height)


@fn("imagefill")
async def _imagefill(run, a):
    cv = _cv(run)
    if cv is not None:
        layer = Image.new("RGBA", cv.img.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).rectangle(_rect(cv, a), fill=parse_color(_arg(a, 0), (0, 0, 0, 255), _arg(a, 5) or None))
        cv.img.alpha_composite(layer)
    return ""


@fn("imagestroke")
async def _imagestroke(run, a):
    cv = _cv(run)
    if cv is not None:
        layer = Image.new("RGBA", cv.img.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).rectangle(_rect(cv, a), outline=parse_color(_arg(a, 0), (0, 0, 0, 255), _arg(a, 5) or None),
                                        width=max(int(cv.stroke_w), 1))
        cv.img.alpha_composite(layer)
    return ""


@fn("imagestrokewidth")
async def _imagestrokewidth(run, a):
    if _cv(run) is not None and is_number(_arg(a, 0).strip()):
        _cv(run).stroke_w = max(num(_arg(a, 0).strip()), 0)
    return ""


@fn("imagewidth")
async def _imagewidth(run, a):
    return str(_cv(run).img.width) if _cv(run) else "0"


@fn("imageheight")
async def _imageheight(run, a):
    return str(_cv(run).img.height) if _cv(run) else "0"


# ---------------- texto ----------------
def _setter(attr, cast=str, lower=False):
    async def f(run, a):
        cv, v = _cv(run), _arg(a, 0).strip()
        if cv is not None and v:
            setattr(cv, attr, cast(v.lower() if lower else v))
        return ""
    return f


fn("imageusefont")(_setter("font"))
fn("imagetextalign")(_setter("align", lower=True))
fn("imagetextweight")(_setter("weight", lower=True))
fn("imagetextbaseline")(_setter("baseline", lower=True))


@fn("imagetextsize")
async def _imagetextsize(run, a):
    if _cv(run) is not None and is_number(_arg(a, 0).strip()):
        _cv(run).size = max(1, min(int(num(_arg(a, 0).strip())), 1000))
    return ""


@fn("imagelineheight")
async def _imagelineheight(run, a):
    if _cv(run) is not None and is_number(_arg(a, 0).strip()):
        _cv(run).line_h = max(num(_arg(a, 0).strip()), 0.1)
    return ""


@fn("imagetextcolor")
async def _imagetextcolor(run, a):
    if _cv(run) is not None:
        _cv(run).color = parse_color(_arg(a, 0))
    return ""


def _draw_text(cv, text, x, y, fill, stroke_only=False):
    font, d = _font(cv), None
    lines = text.split("\n")
    anchor_h = {"left": "l", "center": "m", "right": "r"}.get(cv.align, "l")
    anchor_v = {"top": "a", "middle": "m", "bottom": "d"}.get(cv.baseline, "d")
    step = cv.size * cv.line_h
    layer = Image.new("RGBA", cv.img.size, (0, 0, 0, 0))
    for k, line in enumerate(lines):
        pos = (x, y + k * step)
        if not stroke_only:
            ImageDraw.Draw(layer).text(pos, line, font=font, fill=fill, anchor=anchor_h + anchor_v)
            continue
        w = max(int(round(cv.stroke_w)), 1)
        big, small = Image.new("L", cv.img.size, 0), Image.new("L", cv.img.size, 0)
        ImageDraw.Draw(big).text(pos, line, font=font, fill=255, anchor=anchor_h + anchor_v, stroke_width=w, stroke_fill=255)
        ImageDraw.Draw(small).text(pos, line, font=font, fill=255, anchor=anchor_h + anchor_v)
        ring = ImageChops.subtract(big, small)
        solid = Image.new("RGBA", cv.img.size, fill)
        layer.paste(solid, (0, 0), ImageChops.multiply(ring, Image.new("L", cv.img.size, fill[3])))
    cv.img.alpha_composite(layer)


@fn("imagetextfill")
async def _imagetextfill(run, a):
    cv = _cv(run)
    if cv is not None:
        _draw_text(cv, _arg(a, 0), _n(a, 1, 0), _n(a, 2, 0), parse_color(_arg(a, 3), cv.color))
    return ""


@fn("imagetextstroke")
async def _imagetextstroke(run, a):
    cv = _cv(run)
    if cv is not None:
        _draw_text(cv, _arg(a, 0), _n(a, 1, 0), _n(a, 2, 0), parse_color(_arg(a, 3), cv.color, _arg(a, 4) or None), stroke_only=True)
    return ""


# ---------------- saída ----------------
@fn("imageoutput")
async def _imageoutput(run, a):
    cv = _cv(run)
    if cv is None:
        return ""
    kind = "jpg" if _arg(a, 0).strip().lower() in ("jpg", "jpeg") else "png"
    buf = io.BytesIO()
    if kind == "jpg":
        bg = Image.new("RGB", cv.img.size, (255, 255, 255))
        bg.paste(cv.img, mask=cv.img.getchannel("A"))
        bg.save(buf, "JPEG", quality=92)
    else:
        cv.img.save(buf, "PNG")
    name = f"imagem{len(run.files) + 1}.{kind}"
    run.files.append((name, buf.getvalue()))
    return f"attachment://{name}"


# ======================================================================
# 3) FUNÇÕES DO USUÁRIO, LAÇOS E OBJETOS
# ======================================================================
MAX_LOOP = 100
MAX_DEPTH = 25
BLOCKS = {}
ZERO.update({"getobject"})


def block(name):
    def deco(f):
        BLOCKS[name] = f
        return f
    return deco


# ---------------- $function / $callFunction / $return ----------------
@block("function")
async def _function(run, a, body):
    name = _arg(a, 0).strip().lower()
    if not name:
        return ""
    params = []
    for p in a[1:]:
        pn, eq, default = p.partition("=")
        if pn.strip():
            params.append((pn.strip(), default if eq else None))
    run.userfuncs[name] = (params, body)
    return ""


async def call_user(run, name, args):
    params, body = run.userfuncs[name]
    if run.depth >= MAX_DEPTH:
        return ""
    local = dict(run.temp)                      # lê as temporárias de fora, mas não as altera
    for i, (pn, default) in enumerate(params):
        v = args[i] if i < len(args) else ""
        local[pn] = default if (v == "" and default is not None) else v
    saved = (run.temp, run.arrays, run.obj)
    run.temp, run.arrays, run.obj = local, {}, {}
    run.depth += 1
    try:
        out = await run.eval(body)
    except ReturnSignal as r:
        out = r.value
    finally:
        run.depth -= 1
        run.temp, run.arrays, run.obj = saved
    return out.strip()


@fn("callfunction")
async def _callfunction(run, a):
    name = _arg(a, 0).strip().lower()
    return await call_user(run, name, a[1:]) if name in run.userfuncs else ""


@fn("return")
async def _return(run, a):
    if run.depth > 0:
        raise ReturnSignal(";".join(a).strip())
    return ""


# ---------------- laços ----------------
@block("foreach")
async def _foreach(run, a, body):
    var, lst = _arg(a, 0).strip(), _arg(a, 1)
    sep = _arg(a, 2) if _arg(a, 2) != "" else " "
    out = []
    for item in [x for x in lst.split(sep) if x != ""][:MAX_LOOP]:
        run.temp[var] = item
        out.append(await run.eval(body))
    return "".join(out)


@block("arraymap")
async def _arraymap(run, a, body):
    el, idx, name = _arg(a, 0).strip(), _arg(a, 1).strip(), _arg(a, 2).strip()
    arr = _arr(run, name)
    res = []
    for i, v in enumerate(list(arr)[:MAX_LOOP], 1):
        run.temp[el] = v
        if idx:
            run.temp[idx] = str(i)
        res.append((await run.eval(body)).strip())
    arr[:] = res
    return ""


# ---------------- objetos JSON ----------------
def _val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    if v is None:
        return "null"
    if isinstance(v, (int, float)):
        return fmt(v)
    return str(v)


@fn("objectcreate", "createobject")
async def _objectcreate(run, a):
    try:
        v = json.loads(_arg(a, 0).strip() or "{}")
        run.obj = v if isinstance(v, dict) else {}
    except ValueError:
        run.obj = {}
    return ""


def _walk(obj, path):
    for k in path:
        k = k.strip()
        if isinstance(obj, dict) and k in obj:
            obj = obj[k]
        elif isinstance(obj, list) and k.isdigit() and 0 < int(k) <= len(obj):
            obj = obj[int(k) - 1]
        else:
            return None, False
    return obj, True


@fn("objectget", "getobjectproperty")
async def _objectget(run, a):
    v, found = _walk(run.obj, a)
    return _val(v) if found else "undefined"


@fn("objectkeyexists")
async def _objectkeyexists(run, a):
    return fmt(_walk(run.obj, a)[1])


@fn("objectkeys", "getobjectkeys")
async def _objectkeys(run, a):
    return ",".join(run.obj.keys())


def _parse_value(s):
    try:
        return json.loads(s)
    except ValueError:
        return s


@fn("objectset", "addobjectproperty")
async def _objectset(run, a):
    path, val = [x.strip() for x in a[:-1]] or [""], _parse_value(_arg(a, len(a) - 1)) if len(a) > 1 else ""
    if len(a) < 2 or not path[0]:
        return ""
    cur = run.obj
    for k in path[:-1]:
        cur = cur.setdefault(k, {}) if isinstance(cur, dict) else cur
    if isinstance(cur, dict):
        cur[path[-1]] = val
    return ""


@fn("objectremove")
async def _objectremove(run, a):
    run.obj.pop(_arg(a, 0).strip(), None)
    return ""


@fn("getobject")
async def _getobject(run, a):
    n = int(num(_arg(a, 0))) if is_number(_arg(a, 0).strip()) else 0
    return json.dumps(run.obj, ensure_ascii=False, indent=n or None, separators=(",", ":") if not n else None)
