"""Funções $ do CC implementadas (Fase 1 + as poucas da Fase 2 usadas pelos comandos de teste).

Cada função recebe (run, args) com os argumentos já avaliados (strings) e devolve string.
"""
import math
import random
import re

from .curl import parse_curl, text_to_spec
from .util import (Stop, eval_expr, fmt, is_number, js_round, num, number_separator, safe_math)
from . import racas

FUNCS = {}
# $nome sem colchetes que são funções (ex.: $authorID, $username)
ZERO = {"authorid", "userid", "channelid", "messageid", "msgid", "servername", "nickname", "username",
        "useravatar", "message", "mentioned", "timestamp", "hour", "minute", "void", "executiontime", "resetrandom", "buttonid", "btnid", "qtdgasta"}


def fn(*names):
    def deco(f):
        for n in names:
            FUNCS[n] = f
        return f
    return deco


def _arg(a, i, default=""):
    return a[i] if len(a) > i else default


def _key(v):
    return v.strip().lower()


def _uid(run, v):
    """ID de usuário de um argumento. Vazio ou "undefined" (o que uma variável não definida devolve) = quem executou."""
    v = v.strip()
    return run.env.author_id if v in ("", "undefined") else v


# ---------------- variáveis permanentes ----------------
def _sid(run, scope, custom=""):
    custom = custom.strip()
    if scope == "user":
        return run.env.author_id if custom in ("", "undefined") else custom
    if scope == "channel":
        return custom or run.env.channel_id
    if scope == "server":
        return run.env.guild_id
    return custom or run.env.message_id  # message


# Valor inicial de variáveis que ainda não foram gravadas (o CC original tem um "padrão" por variável).
# Sem isso, `$sum[$getUserVar[sryo];5]` vira NaN no 1º uso. Nome em minúsculo -> valor.
VAR_DEFAULTS = {"sryo": "0"}


async def _get(run, scope, a, idx):
    name = _key(a[0])
    v = await run.store.get(scope, _sid(run, scope, _arg(a, idx)), name)
    return VAR_DEFAULTS.get(name, "undefined") if v is None else v


async def _set(run, scope, a, idx):
    await run.store.set(scope, _sid(run, scope, _arg(a, idx)), _key(a[0]), _arg(a, 1))
    return ""


for _scope, _idx in (("user", 1), ("channel", 1), ("server", 99), ("message", 1)):
    FUNCS[f"get{_scope}var"] = (lambda s, i: (lambda run, a: _get(run, s, a, i)))(_scope, _idx)
    FUNCS[f"set{_scope}var"] = (lambda s, i: (lambda run, a: _set(run, s, a, i + 1)))(_scope, _idx)


@fn("increaseuservar")
async def _increase(run, a):
    sid, name = _uid(run, _arg(a, 2)), _key(a[0])
    cur = await run.store.get("user", sid, name)
    base = num(cur) if cur is not None and is_number(cur) else num(_arg(a, 3, "0"))
    amount = _arg(a, 1).strip()
    delta = num(amount) if is_number(amount) else safe_math(amount)
    await run.store.set("user", sid, name, fmt(round(base + delta, 10)))     # round: tira o ruído de float (1.2+0.15 = 1.3499999999999999)
    return ""


@fn("initvar")
async def _initvar(run, a):
    scope, name = _key(a[0]), _key(_arg(a, 1))
    sid = _sid(run, scope, _arg(a, 3))
    if await run.store.get(scope, sid, name) is None:
        await run.store.set(scope, sid, name, _arg(a, 2))
    return ""


# ---------------- variáveis temporárias ----------------
@fn("let")
async def _let(run, a):
    rest = a[1:]
    if len(rest) >= 2 and rest[-1].strip().lower() in ("yes", "no"):
        rest = rest[:-1]
    run.temp[_key(a[0]).lstrip("$")] = ";".join(rest)
    return ""


@fn("get")
async def _gettemp(run, a):
    v = run.temp.get(_key(a[0]).lstrip("$"))
    return v if v is not None else (_arg(a, 1) if len(a) > 1 else "undefined")


# ---------------- embed ----------------
def _setter(field, url_field=None):
    async def f(run, a):
        val = ";".join(a).strip() if not url_field else _arg(a, 0).strip()
        if url_field and len(a) > 1:
            run.embed[url_field] = a[1].strip()
        run.embed[field] = val
        return ""
    return f


for _n, _f, _u in (("title", "title", "title_url"), ("description", "description", None), ("color", "color", None),
                   ("image", "image", None), ("thumbnail", "thumbnail", None)):
    FUNCS[_n] = _setter(_f, _u)


@fn("footer")
async def _footer(run, a):
    run.embed["footer"] = _arg(a, 0).strip()
    run.embed["footer_icon"] = _arg(a, 1).strip()
    return ""


@fn("button")
async def _button(run, a):
    run.buttons.append({"label": _arg(a, 0), "style": _arg(a, 1).strip() or "grey", "id": _arg(a, 2).strip(),
                        "emoji": _arg(a, 3).strip(), "disabled": _arg(a, 4).strip().lower() == "yes",
                        "newline": _arg(a, 5).strip().lower() == "yes"})
    return ""


# ---------------- mensagem / contexto ----------------
@fn("message")
async def _message(run, a):
    text, idx = run.env.message_text.strip(), _arg(a, 0).strip()
    if not idx:
        return text
    m = re.fullmatch(r"(\d+)(\+?)", idx)
    if not m:
        return ""
    k = int(m.group(1))
    words = list(re.finditer(r"\S+", text))
    if not (0 < k <= len(words)):
        return ""
    return text[words[k - 1].start():] if m.group(2) else words[k - 1].group(0)


@fn("authorid", "userid")
async def _authorid(run, a):
    return run.env.author_id


@fn("channelid")
async def _channelid(run, a):
    return run.env.channel_id


@fn("messageid", "msgid")
async def _messageid(run, a):
    return run.env.message_id


@fn("buttonid", "btnid")
async def _buttonid(run, a):
    return run.env.button_id


@fn("servername")
async def _servername(run, a):
    return run.env.server_name()


@fn("username")
async def _username(run, a):
    return await run.env.username(_uid(run, _arg(a, 0)))


@fn("nickname")
async def _nickname(run, a):
    return await run.env.nickname(_uid(run, _arg(a, 0)))


@fn("useravatar")
async def _useravatar(run, a):
    return await run.env.avatar(_uid(run, _arg(a, 0)))


@fn("mentioned")
async def _mentioned(run, a):
    ids, idx = run.env.mention_ids, _arg(a, 0).strip()
    if idx.lower() == "all":
        return ",".join(ids)
    k = int(idx) if idx.isdigit() else (1 if not idx else 0)   # `$mentioned` solto = 1º marcado
    if 0 < k <= len(ids):
        return ids[k - 1]
    return run.env.author_id if _arg(a, 1).strip().lower() == "yes" else ""


@fn("ismentioned")
async def _ismentioned(run, a):
    return fmt(_arg(a, 0).strip() in run.env.mention_ids)


@fn("isusermention")
async def _isusermention(run, a):
    return fmt(bool(re.fullmatch(r"<@!?\d+>", _arg(a, 0).strip())))


@fn("hasrole")
async def _hasrole(run, a):
    return fmt(await run.env.has_role(_uid(run, _arg(a, 0)), _arg(a, 1).strip()))


@fn("hasanyrole")
async def _hasanyrole(run, a):
    uid = _uid(run, _arg(a, 0))
    for r in a[1:]:
        if await run.env.has_role(uid, r.strip()):
            return "true"
    return "false"


# Emoji do aplicativo (Developer Portal): o bot não os acha em guild.emojis, então o nome usado nos comandos do CC é mapeado aqui.
# Chave = nome em minúsculas (a caixa em $customemoji[...] não importa). Nomes que não estão aqui seguem a busca antiga.
APP_EMOJIS = {
    "ryo": "<:ryo:1568019841984630845>",
    "sryo": "<:sryo:1567299037789683985>",
    "stoken": "<:Stoken:1565687551354994759>",
}
# Emojis do aplicativo carregados do Discord na partida (bot.refresh_app_emojis). Têm prioridade sobre APP_EMOJIS.
APP_EMOJIS_DYN = {}

# Emoji de Ryo que cada jogador escolhe com `!inventario mudarmoeda` (variável de usuário emoji_ryo). A 1ª chave é o padrão.
EMOJI_RYO = {"ryoj": "<:RyoJ:1579961619482681504>", "ryo": "<:RYO:1583956966068322625>"}
VAR_EMOJI_RYO = "emoji_ryo"


@fn("customemoji")
async def _customemoji(run, a):
    key = _arg(a, 0).strip()
    k = key.lower()
    if k == "ryoj":       # $customemoji[RyoJ] segue a escolha de quem usou o comando (lê o escopo já em cache na execução)
        escolha = str(await run.store.get("user", str(run.env.author_id), VAR_EMOJI_RYO) or "").lower()
        return EMOJI_RYO.get(escolha, EMOJI_RYO["ryoj"])
    return APP_EMOJIS_DYN.get(k) or APP_EMOJIS.get(k) or run.env.custom_emoji(key)


@fn("executiontime")
async def _executiontime(run, a):
    return str(run.elapsed_ms())


@fn("void", "resetrandom")
async def _void(run, a):
    return ""


# ---------------- controle ----------------
@fn("stop")
async def _stop(run, a):
    raise Stop(";".join(a))


@fn("onlyif")
async def _onlyif(run, a):
    if not eval_expr(_arg(a, 0)):
        raise Stop(";".join(a[1:]))
    return ""


@fn("includelibrary")
async def _includelibrary(run, a):
    nodes = run.libs.get(_key(_arg(a, 0)))
    if nodes is None:
        run.missing_libs.add(_key(_arg(a, 0)))
        return ""
    await run.eval(nodes)
    return ""


@fn("sendmessage")
async def _sendmessage(run, a):
    spec = text_to_spec(_arg(a, 0))
    spec["files"] = list(run.files)
    msg_id = await run.env.send_message(spec)
    if msg_id:
        run.last_sent = msg_id
        run.sent.append(msg_id)
    return msg_id if _arg(a, 1).strip().lower() == "yes" else ""


@fn("editembed")
async def _editembed(run, a):
    n = int(a[3]) if len(a) > 3 and a[3].strip().isdigit() else 1
    await run.env.edit_embed(_arg(a, 0).strip() or run.env.channel_id, _arg(a, 1).strip(), parse_curl(_arg(a, 2)), n)
    return ""


# ---------------- matemática ----------------
def _nums(a):
    return [num(x) for x in a]


@fn("sum")
async def _sum(run, a):
    return fmt(math.fsum(_nums(a)) if all(x == x and abs(x) != math.inf for x in _nums(a)) else sum(_nums(a)))


@fn("sub")
async def _sub(run, a):
    n = _nums(a)
    r = n[0] if n else 0.0
    for x in n[1:]:
        r -= x
    return fmt(r)


@fn("multi")
async def _multi(run, a):
    n = _nums(a)
    if len(n) == 2 and run.cmd_token in racas.COMANDOS_COM_RACA:     # buff de raça no Reset Status: limita e arredonda
        return fmt(racas.multiplicar(n[0], n[1]))
    r = 1.0
    for x in n:
        r *= x
    return fmt(r)


@fn("divide")
async def _divide(run, a):
    n = _nums(a)
    r = n[0] if n else 0.0
    for x in n[1:]:
        r = (math.nan if r == 0 or r != r else math.copysign(math.inf, r)) if x == 0 else r / x
    return fmt(r)


@fn("math")
async def _math(run, a):
    names = {}
    for p in a[1:]:
        k, _, v = p.partition("=")
        names[k.strip()] = v.strip()
    return fmt(safe_math(_arg(a, 0), names))


@fn("round")
async def _round(run, a):
    return fmt(js_round(num(_arg(a, 0))))


@fn("roundtenth")
async def _roundtenth(run, a):
    x, d = num(_arg(a, 0)), int(num(_arg(a, 1, "0")))
    return fmt(x) if x != x or abs(x) == math.inf else f"{x:.{d}f}"


@fn("floor")
async def _floor(run, a):
    x = num(_arg(a, 0))
    return fmt(math.floor(x) if x == x and abs(x) != math.inf else x)


@fn("truncate")
async def _truncate(run, a):
    x = num(_arg(a, 0))
    return fmt(math.trunc(x) if x == x and abs(x) != math.inf else x)


@fn("mathmin")
async def _mathmin(run, a):
    return fmt(min(_nums(a)))


@fn("mathmax")
async def _mathmax(run, a):
    return fmt(max(_nums(a)))


@fn("numberseparator")
async def _numsep(run, a):
    return number_separator(_arg(a, 0), _arg(a, 1, ",") if len(a) > 1 and a[1] != "" else ",")


@fn("random")
async def _random(run, a):
    lo, hi = num(_arg(a, 0)), num(_arg(a, 1))
    if _arg(a, 2).strip().lower() == "yes":
        return fmt(random.uniform(lo, hi))
    return str(random.randint(int(lo), int(hi)))


# ---------------- texto ----------------
@fn("isnumber")
async def _isnumber(run, a):
    return fmt(is_number(_arg(a, 0)))


@fn("tolowercase")
async def _lower(run, a):
    return _arg(a, 0).lower()


@fn("touppercase")
async def _upper(run, a):
    return _arg(a, 0).upper()


@fn("replacetext")
async def _replace(run, a):
    cnt = int(a[3]) if len(a) > 3 and a[3].strip().isdigit() else -1
    return _arg(a, 0).replace(_arg(a, 1), _arg(a, 2), cnt)


@fn("checkcontains")
async def _checkcontains(run, a):
    return fmt(any(t in _arg(a, 0) for t in a[1:]))


@fn("randomtext")
async def _randomtext(run, a):
    return random.choice(a) if a else ""


@fn("randomtextbiased")
async def _randomtextbiased(run, a):
    items = []
    for p in a:
        t, _, w = p.rpartition(",")
        items.append((t, num(w)) if t != "" or w == "" else (p, 1.0))
    return random.choices([t for t, _ in items], weights=[w for _, w in items])[0] if items else ""


@fn("senddm")
async def _senddm(run, a):
    """$sendDM[id_do_usuário;texto] — manda DM (falha silenciosa se a DM estiver fechada)."""
    uid, text = _arg(a, 0).strip(), _arg(a, 1).strip()
    if uid.isdigit() and text:
        await run.env.send_dm(uid, text)
    return ""


from . import funcs_extra  # noqa: E402,F401  (registra todas as funções extras)


# ---------------- loja: itens consumíveis (a confirmação e o gasto ficam em loja_uso.py) ----------------
@fn("gastaritem")
async def _gastaritem(run, a):
    gasto, iid = getattr(run.env, "gasto", None), _arg(a, 0).strip()
    if gasto is None or not iid.isdigit() or int(iid) != int(gasto.iid):   # nunca roda de graça
        raise Stop("❌ Este comando precisa da confirmação de gasto do item.")
    return ""


@fn("qtdgasta")
async def _qtdgasta(run, a):
    gasto = getattr(run.env, "gasto", None)
    return str(gasto.qtd if gasto else 1)
