"""Operações de status do jogador: Adicionar, Subtrair e Setar sobre HP, Chakra e Defesa.

Comandos (nativos, tratados antes dos comandos do CC): !addhp !subhp !sethp · !addchakra !subchakra !setchakra ·
!adddef !subdef !setdef (também `…defesa`). Um fluxo só para as 9 combinações:
  jogador + modo ativo -> status -> operação -> valor -> valor anterior -> cálculo (defesa/modificadores) -> REGISTRO
  -> gravação -> embed + botão Detalhes.

Valor: número (`500`) ou porcentagem (`20% atual` / `20% max`; em add/sub a referência é obrigatória, no set o padrão é o
máximo; Defesa só aceita valor fixo). `!subhp` desconta a defesa e aceita `semdefesa [%]` (veja !ajuda combate).

Delega ao comando do CC (a função devolve False e o bot segue o fluxo normal) quando:
  - a 1ª palavra é `minion`/`m` ou uma menção (ramo de minion, que continua nos comandos do CC);
  - o `!subhp` pega uma mecânica que só o CC conhece (Ultra Ego, Nikukyū, Barreira do Ilimitado, medidores de Sábio/Inane/
    Monstrificação/Getsuga e seus botões de transformação). Ver `mecanica_especial`.

Registro (obrigatório, evita recalcular): cada execução grava um registro próprio ANTES de enviar o embed; o botão
Detalhes só LÊ esse registro (nunca recalcula), então mudanças posteriores no status não alteram detalhes antigos.
Só o autor do comando (ou a staff) abre os detalhes. Ficam em memória (até MAX_REGISTROS, por TTL_S) e espelhados em
.cache/statusop.jsonl para sobreviver a reinício. Nada disso usa o Supabase.

Execução: ExecStore (1 leitura do jogador + 1 escrita em lote), então valem o check automático de chakra (modos/desmaio)
e o registro do último gasto do `!anular`. Um lock por jogador protege leitura+gravação.

Visual: statusop_config.json (cor, imagem e thumbnail por modo; `padrao` quando o modo não tem entrada). O modo ativo é
o nome em `mododois` e, se não houver entrada para ele, o de `modoum` (`nenhum` não conta). A config só afeta o embed,
é relida quando o arquivo muda e valores inválidos são ignorados — nunca interfere nos cálculos.
"""
import asyncio
import json
import logging
import math
import re
import secrets
import time
import unicodedata
from collections import OrderedDict, namedtuple
from pathlib import Path

import discord

from ccpy.chakra_check import enviar_avisos
from ccpy.store import ExecStore
from ccpy.util import fmt, is_number, num, number_separator

log = logging.getLogger("ccpy.statusop")

PREFIXO = "opstatus:"
CONFIG = Path(__file__).resolve().parent / "statusop_config.json"
ARQUIVO = Path(__file__).resolve().parent / ".cache" / "statusop.jsonl"
TTL_S = 7 * 24 * 3600                  # por quanto tempo o botão Detalhes consegue abrir uma operação
MAX_REGISTROS = 2000                   # teto em memória/arquivo (os mais antigos saem primeiro)
STAFF = 4                              # member_level do bot.py: 4 = Administrador (vê detalhes de qualquer jogador)
SEMDEFESA = "semdefesa"
LIMITE_VALOR = 1e12                    # teto de qualquer valor digitado ou resultante (evita Infinity/overflow)
REFS = {"atual": "atual", "max": "max", "maximo": "max", "máximo": "max"}

Status = namedtuple("Status", "nome var extra maximos emoji pct cmd")
STATUS = {
    "hp": Status("HP", "hp", "hpextra", ("hpmaximo", "hpmáximo"), "💖", True, "hp"),
    "chakra": Status("Chakra", "chakra", "chakraextra", ("chmaximo", "chakramáximo"), "🌀", True, "chakra"),
    "defesa": Status("Defesa", "defesa", None, (), "🛡️", False, "def"),
}
PREF_OP = {"add": "!add", "sub": "!sub", "set": "!set"}
COMANDOS = {PREF_OP[op] + nome: (op, ch) for op in PREF_OP for ch, st in STATUS.items()
            for nome in {st.cmd, st.nome.lower()}}                      # !addhp, !adddef, !adddefesa…
COR_PADRAO = {"add": 0x00FF99, "sub": 0xFF4D4D, "set": 0x5865F2}      # cor do embed sem personalização (a do !addhp antigo = verde)
COR_ERRO = 0xED4245
TITULOS = {("add", "hp"): "✨ Cura Aplicada!", ("add", "chakra"): "🌀 Chakra Recarregado!", ("add", "defesa"): "🛡️ Defesa Aumentada!",
           ("sub", "hp"): "💀 Dano Aplicado!", ("sub", "chakra"): "🌀 Chakra Gasto!", ("sub", "defesa"): "🛡️ Defesa Reduzida!",
           ("set", "hp"): "🎯 HP Definido!", ("set", "chakra"): "🎯 Chakra Definido!", ("set", "defesa"): "🎯 Defesa Definida!"}
TITULO_RESISTIDO = "🛡️ Dano Resistido!"
LABEL = {"add": "Adicionar", "sub": "Subtrair", "set": "Setar"}


class ErroUso(Exception):
    """Entrada inválida: a mensagem vai para o jogador e nada é gravado."""


def _limitado(x):
    """x se for finito e dentro do teto; senão ErroUso."""
    if not math.isfinite(x) or abs(x) > LIMITE_VALOR:
        raise ErroUso(f"Valor grande demais (o máximo é `{n(LIMITE_VALOR)}`).")
    return x


# ------------------------------------------------------------------ formatação
def n(x):
    """1234567.5 -> '1.234.567.5': ponto de milhar e ponto decimal, como o $numberSeparator[...;.] do CC."""
    return number_separator(fmt(round(x, 6)), ".")


def _arred(x):
    return math.floor(x + 0.5)         # Math.round do JS (o CC arredonda a metade para cima)


def _norm(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def _val(d, k):
    """Variável numérica do jogador; ausente ou inválida conta como 0."""
    v = d.get(k)
    return num(v) if v is not None and is_number(str(v)) else 0.0


def _maximo(d, st):
    for k in st.maximos:
        v = d.get(k)
        if v is not None and is_number(str(v)) and num(v) > 0:
            return num(v)
    return 0.0


# ------------------------------------------------------------------ regras (puras)
def mecanica_especial(d):
    """True se o `!subhp` deste jogador cai numa mecânica que só o comando do CC implementa (então o nativo não assume)."""
    modo2, modo1 = str(d.get("mododois") or "").strip(), str(d.get("modoum") or "").strip()
    if modo2 in ("Ultra Ego", "Nikukyū", "RAAAGGGEE!"):
        return True
    if (modo2 == "Modo Sábio" and _val(d, "divino") == 1) or (modo2 == "Ressurectio" and _val(d, "inane") == 1):
        return True
    if modo1 == "Marca Incompleta!" and _val(d, "demonform") != 1:
        return True
    if _val(d, "barreirailimitado") >= 1:
        return True
    return ((_val(d, "medidorsennin") >= 100 and _val(d, "sabiodivino") == 0)
            or (_val(d, "medidorinane") >= 100 and _val(d, "secundogradu") == 0)
            or _val(d, "medidormonstro") >= 100
            or (_val(d, "medidordemarca") >= 100 and _val(d, "demonform") != 1))


def _comando(op, chave):
    return PREF_OP[op] + STATUS[chave].cmd


def _separar_ref(args):
    """Tira a palavra atual/max de qualquer posição. Devolve (ref, restante)."""
    for i, a in enumerate(args):
        if a.lower() in REFS:
            return REFS[a.lower()], list(args[:i]) + list(args[i + 1:])
    return "", list(args)


def _separar_semdefesa(toks):
    """`<dano> semdefesa [%]` | `semdefesa <dano>` | `semdefesa <%> <dano>`. Devolve ([dano], pct_ignorado ou None)."""
    x = [t.lower() for t in toks]
    if len(toks) >= 2 and x[1] == SEMDEFESA:
        return [toks[0]], (toks[2] if len(toks) > 2 else "")
    if x and x[0] == SEMDEFESA:
        return ([toks[2]], toks[1]) if len(toks) >= 3 else (toks[1:2], "")
    return toks, None


def _pct_ignorado(txt):
    if txt is None:
        return 0.0
    if txt == "":
        return 100.0
    p = txt.replace("%", "").replace(",", ".")
    if not is_number(p) or not 0 <= num(p) <= 100:
        raise ErroUso("Porcentagem de defesa ignorada inválida (0 a 100). Ex.: `semdefesa 50%`.")
    return num(p)


def _quantia(op, chave, d, tok, ref):
    """Valor pedido já calculado (número). Devolve (quantia, texto do pedido quando era porcentagem)."""
    st, cmd = STATUS[chave], _comando(op, chave)
    limpo = tok.replace(",", ".").replace(" ", "")
    if "%" not in tok:
        if not is_number(limpo):
            raise ErroUso("Valor inválido. Use um número (`500`) ou porcentagem (`20% atual`, `20% max`).")
        q = _limitado(num(limpo))
        pedido = None
    else:
        if not st.pct:
            raise ErroUso(f"{st.nome} só aceita valor fixo (sem `%`).")
        p = limpo.replace("%", "")
        if not is_number(p):
            raise ErroUso("Porcentagem inválida. Ex.: `20% atual` ou `20% max`.")
        if not ref and op != "set":
            raise ErroUso(f"Diga a referência da porcentagem: `atual` (do valor atual) ou `max` (do máximo). "
                          f"Ex.: `{cmd} 10% atual`, `{cmd} 15% max`.")
        ref = ref or "max"
        base = _val(d, st.var) if ref == "atual" else _maximo(d, st)
        if base <= 0:
            raise ErroUso("Sem valor de referência para calcular a porcentagem. Use `!rs` ou informe um valor fixo.")
        q = _arred(_limitado(base * _limitado(num(p)) / 100))
        pedido = f"{fmt(num(p))}% do {st.nome} {'atual' if ref == 'atual' else 'máximo'} (`{n(base)}`)"
    if op != "set" and q <= 0:
        raise ErroUso("O valor precisa ser maior que 0.")
    if op == "set" and q < 0:
        raise ErroUso("O valor não pode ser negativo.")
    return q, pedido


def calcular(op, chave, d, args):
    """Valida e calcula a operação sobre as variáveis `d` do jogador, sem gravar nada.
    Devolve o registro parcial (valores, defesa, modificadores) ou levanta ErroUso."""
    st, cmd = STATUS[chave], _comando(op, chave)
    ref, toks = _separar_ref(args)
    ignorar = None
    if op == "sub" and chave == "hp":
        toks, ignorar = _separar_semdefesa(toks)
    elif any(t.lower() == SEMDEFESA for t in toks):
        raise ErroUso("`semdefesa` só existe no `!subhp`.")
    if not toks:
        extra = " (sem `%`)" if not st.pct else " ou `N% atual` / `N% max`"
        raise ErroUso(f"Uso: `{cmd} <valor>`{extra}." + (" No `!subhp`: `semdefesa [%]` ignora parte da defesa." if (op, chave) == ("sub", "hp") else ""))
    pct_ign = _pct_ignorado(ignorar)
    quantia, pedido_txt = _quantia(op, chave, d, toks[0], ref)
    anterior, extra = _val(d, st.var), (_val(d, st.extra) if st.extra else 0.0)
    reg = dict(status=chave, op=op, anterior=anterior, extra=extra, pedido=quantia, pedido_txt=pedido_txt,
               defesa=None, modificadores=[], resistiu=False)
    if op == "add":
        final = anterior + quantia
    elif op == "set":
        final = quantia
    elif chave == "hp":
        total = _val(d, "defesa")
        efetiva = _arred(total * (100 - pct_ign) / 100) if pct_ign else total
        barrado = min(quantia, efetiva) if efetiva > 0 else 0.0
        real = quantia - barrado
        reg["defesa"] = dict(total=total, efetiva=efetiva, ignorada_pct=pct_ign, barrado=barrado, real=real)
        reg["resistiu"] = real <= 0
        final = anterior if reg["resistiu"] else anterior - real
    else:
        final = anterior - quantia
    if chave == "defesa" and final < 0:                       # a Defesa nunca fica negativa (como nos minions)
        reg["modificadores"].append("A Defesa não fica abaixo de 0")
        final = 0.0
    reg["final"] = round(_limitado(final), 10)
    reg["aplicado"] = round(reg["final"] - anterior if op == "add" else reg["final"] if op == "set" else anterior - reg["final"], 10)
    return reg


def escritas(reg):
    """[(variável, valor)] a gravar para este registro. Dano resistido não muda nada."""
    if reg["resistiu"]:
        return []
    out = [(STATUS[reg["status"]].var, fmt(reg["final"]))]
    if reg["status"] == "hp" and reg["op"] == "sub":
        out.append(("dor_armazenada", fmt(round(reg["defesa"]["real"], 10))))   # lida pelo !retirardor (CC)
    return out


# ------------------------------------------------------------------ configuração visual
_CFG = {"mtime": None, "dados": {"padrao": {}, "modos": {}}}


def _cor(v):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(v or "").strip())
    return int(m[1], 16) if m else None


def _url(v):
    v = str(v or "").strip()
    return v if re.fullmatch(r"https?://\S+", v) else ""


def config():
    """{"padrao": {...}, "modos": {nome normalizado: {...}}}. Relê só quando o arquivo muda; erro = usa o último válido."""
    try:
        mt = CONFIG.stat().st_mtime
    except OSError:
        return _CFG["dados"]
    if mt != _CFG["mtime"]:
        _CFG["mtime"] = mt
        try:
            bruto = json.loads(CONFIG.read_text("utf-8"))
            _CFG["dados"] = {"padrao": bruto.get("padrao") or {},
                             "modos": {_norm(k): v for k, v in (bruto.get("modos") or {}).items() if isinstance(v, dict) and _norm(k)}}
        except (OSError, ValueError, AttributeError):
            log.warning("não consegui ler %s; mantendo a configuração anterior", CONFIG.name, exc_info=True)
    return _CFG["dados"]


def visual(d, op):
    """Cor, imagem e thumbnail do embed para o modo ativo de `d` (ou o padrão). Só aparência."""
    cfg = config()
    modo = next((k for k in (_norm(d.get("mododois")), _norm(d.get("modoum")))
                 if k and k not in ("nenhum", "undefined", "0") and k in cfg["modos"]), None)
    blocos = [cfg["modos"].get(modo, {}), cfg["padrao"]]
    pega = lambda campo, f: next((x for x in (f(b.get(campo)) for b in blocos) if x), None)
    return {"cor": pega("cor", _cor) or COR_PADRAO[op], "imagem": pega("imagem", _url) or "", "thumbnail": pega("thumbnail", _url) or ""}


# ------------------------------------------------------------------ registros
_REGISTROS = OrderedDict()
_novos = [0]


def _vivo(reg, agora=None):
    return (agora or time.time()) - reg["ts"] <= TTL_S


def _compactar():
    try:
        ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
        tmp = ARQUIVO.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in _REGISTROS.values()), "utf-8")
        tmp.replace(ARQUIVO)
        _novos[0] = 0
    except OSError:
        log.exception("não consegui compactar %s", ARQUIVO)


def restaurar():
    """Chamado na partida do bot: traz os registros ainda válidos do arquivo e o reescreve sem os vencidos."""
    _REGISTROS.clear()
    try:
        linhas = ARQUIVO.read_text("utf-8").splitlines()
    except FileNotFoundError:
        return 0
    except OSError:
        log.exception("arquivo de registros ilegível: %s", ARQUIVO)
        return 0
    agora = time.time()
    for ln in linhas[-MAX_REGISTROS:]:
        try:
            r = json.loads(ln)
            if _vivo(r, agora):
                _REGISTROS[r["id"]] = r
        except (ValueError, KeyError, TypeError):
            continue
    _compactar()
    return len(_REGISTROS)


def registrar(reg):
    """Guarda o registro (com id próprio) na memória e no arquivo. Chamado ANTES de enviar o embed."""
    while True:
        reg["id"] = secrets.token_hex(4)
        if reg["id"] not in _REGISTROS:
            break
    _REGISTROS[reg["id"]] = reg
    while len(_REGISTROS) > MAX_REGISTROS:
        _REGISTROS.popitem(last=False)
    try:
        ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
        with ARQUIVO.open("a", encoding="utf-8") as f:
            f.write(json.dumps(reg, ensure_ascii=False) + "\n")
        _novos[0] += 1
        if _novos[0] > MAX_REGISTROS:
            _compactar()
    except OSError:
        log.exception("não consegui gravar %s (o botão Detalhes vale só até reiniciar)", ARQUIVO)
    return reg


# ------------------------------------------------------------------ embeds
def _titulo(reg):
    return TITULO_RESISTIDO if reg["resistiu"] else TITULOS[(reg["op"], reg["status"])]


def _linha_defesa(reg):
    df = reg["defesa"]
    if df["ignorada_pct"] >= 100:
        return "> 🛡️ Defesa **não considerada** (ignorada por completo)"
    if df["ignorada_pct"] > 0:
        return f"> 🛡️ Defesa barrou `{n(df['barrado'])}` · `{fmt(df['ignorada_pct'])}%` dela foi ignorada"
    if df["total"] > 0:
        return f"> 🛡️ Defesa barrou `{n(df['barrado'])}`"
    return None


def _novo_embed(reg, titulo, linhas, com_imagens=True):
    v = reg["visual"]
    e = discord.Embed(title=titulo, description="\n".join(x for x in linhas if x is not None), colour=discord.Colour(v["cor"]))
    if com_imagens and v["thumbnail"]:
        e.set_thumbnail(url=v["thumbnail"])
    if com_imagens and v["imagem"]:
        e.set_image(url=v["imagem"])
    return e


def embed_principal(reg):
    st, op, nome = STATUS[reg["status"]], reg["op"], reg["nome"]
    ant, fin = reg["anterior"] + reg["extra"], reg["final"] + reg["extra"]
    if reg["resistiu"]:
        linhas = [f"> 🛡️ **{nome} resistiu ao ataque!**", f"> 🗡️ Dano recebido: `{n(reg['pedido'])}`", _linha_defesa(reg),
                  f"> {st.emoji} {st.nome}: __**`{n(fin)}`**__ (sem alteração)"]
    elif op == "add":
        linhas = [f"> ➕ **{nome} recebeu `{n(reg['aplicado'])}` de {st.nome}!**", f"> {st.emoji} {st.nome} atual: __**`{n(fin)}`**__"]
    elif op == "set":
        linhas = [f"> 🎯 **{nome} definiu {st.nome} em `{n(reg['pedido'])}`!**", f"> {st.emoji} {st.nome} atual: __**`{n(fin)}`**__"]
    elif reg["defesa"]:
        linhas = [f"> 🗡️ Dano recebido: `{n(reg['pedido'])}`", _linha_defesa(reg), f"> {st.emoji} {st.nome}: `{n(ant)}` ➜ __**`{n(fin)}`**__"]
    else:
        linhas = [f"> ➖ **{nome} perdeu `{n(reg['aplicado'])}` de {st.nome}!**", f"> {st.emoji} {st.nome}: `{n(ant)}` ➜ __**`{n(fin)}`**__"]
    linhas += [f"> ⚙️ {m}" for m in reg["modificadores"]]
    if op != "add" and reg["status"] != "defesa" and fin <= 0:
        linhas.append(f"> ☠️ **{st.nome} zerado!**")
    return _novo_embed(reg, _titulo(reg), linhas)


def embed_detalhes(reg):
    """Montado SÓ com o registro da execução (nada é recalculado nem relido do banco)."""
    st, op = STATUS[reg["status"]], reg["op"]
    ant, fin, ext = reg["anterior"] + reg["extra"], reg["final"] + reg["extra"], reg["extra"]
    pedido = [f"> 🧮 Pedido: {reg['pedido_txt']} = `{n(reg['pedido'])}`"] if reg["pedido_txt"] else []
    if reg["defesa"]:
        df = reg["defesa"]
        linhas = [f"> 🗡️ Dano recebido (total): `{n(reg['pedido'])}`", f"> 🛡️ Barrado pela defesa: `{n(df['barrado'])}`",
                  f"> 💥 Dano real: `{n(df['real'] if df['real'] > 0 else 0)}`", f"> {st.emoji} {st.nome} restante: `{n(fin)}`", "",
                  f"> {st.emoji} {st.nome} anterior: `{n(ant)}`", f"> 🛡️ Defesa do jogador: `{n(df['total'])}`"]
        if df["ignorada_pct"]:
            linhas.append(f"> 🚫 Defesa ignorada: `{fmt(df['ignorada_pct'])}%` (efetiva `{n(df['efetiva'])}`)")
        linhas += pedido
        calculo = f"{n(reg['pedido'])} − {n(df['barrado'])} = {n(max(df['real'], 0))} · {n(ant)} − {n(max(df['real'], 0))} = {n(fin)}"
    else:
        rotulo, sinal = {"add": ("➕ Quantidade adicionada", "+"), "sub": ("➖ Quantidade subtraída", "−"), "set": ("🎯 Valor definido", "→")}[op]
        linhas = [f"> {st.emoji} Status: **{st.nome}**", f"> 🔢 Valor anterior: `{n(ant)}`", f"> {rotulo}: `{n(reg['aplicado'] if op != 'set' else reg['pedido'])}`"] + pedido
        if op != "set" and reg["aplicado"] != reg["pedido"]:
            linhas.append(f"> 📥 Pedido: `{n(reg['pedido'])}`")
        linhas.append(f"> ✅ Valor final: `{n(fin)}`")
        calculo = f"{n(ant)} {sinal} {n(reg['aplicado'])} = {n(fin)}" if op != "set" else None
    linhas += [f"> ⚙️ {m}" for m in reg["modificadores"]]
    if calculo:
        linhas.append(f"-# Cálculo: {calculo}")
    if ext:
        linhas.append(f"-# {st.nome} extra (`{n(ext)}`) já incluso nos valores acima.")
    return _novo_embed(reg, f"📋 Detalhes — {_titulo(reg)}", linhas, com_imagens=False)


def embed_erro(texto):
    return discord.Embed(title="❌ Não foi possível", description=texto, colour=discord.Colour(COR_ERRO))


# ------------------------------------------------------------------ Discord
def _view(opid):
    b = discord.ui.Button(label="Detalhes", emoji="📋", style=discord.ButtonStyle.secondary, custom_id=PREFIXO + opid)
    b.callback = _noop                           # o clique é roteado pelo bot.py (on_interaction)
    v = discord.ui.View(timeout=None)
    v.add_item(b)
    return v


async def _noop(*_a, **_k):
    return None


async def handle(bot, message, cmd, args):
    """Executa !add/!sub/!set de hp, chakra ou def. Devolve False para o comando do CC assumir (minion/mecânica especial)."""
    op, chave = COMANDOS[cmd]
    if args and (args[0].lower() in ("minion", "m") or args[0].startswith("<@")):
        return False
    uid = str(message.author.id)
    async with bot.locks.setdefault(message.author.id, asyncio.Lock()):
        store = ExecStore(bot.base, uid=uid, label=f"{LABEL[op]} {STATUS[chave].nome}")
        d = await store.scope("user", uid)
        try:
            reg = calcular(op, chave, d, args)          # valida sempre: o comando do CC grava NaN se receber texto no lugar do valor
        except ErroUso as ex:
            await message.reply(embed=embed_erro(str(ex)), mention_author=False)
            return True
        if (op, chave) == ("sub", "hp") and mecanica_especial(d):
            return False
        reg.update(jogador=message.author.id, nome=message.author.display_name, ts=time.time(),
                   visual=visual(d, op))          # antes de gravar: o check de chakra pode desativar o modo neste mesmo comando
        for var, valor in escritas(reg):
            await store.set("user", uid, var, valor)
        await store.flush()
        registrar(reg)                           # antes do envio: o botão só existe depois do registro
    await message.reply(embed=embed_principal(reg), view=_view(reg["id"]), mention_author=False)
    await enviar_avisos(message.channel, store.avisos)
    return True


async def _privado(interaction, texto):
    try:
        await interaction.response.send_message(texto, ephemeral=True)
    except discord.HTTPException:
        pass


async def on_component(bot, interaction, level_of):
    """Botão Detalhes: abre o registro da execução (efêmero) para o autor ou a staff."""
    reg = _REGISTROS.get(interaction.data.get("custom_id", "")[len(PREFIXO):])
    if reg is None or not _vivo(reg):
        return await _privado(interaction, f"⌛ Os detalhes desta operação não estão mais disponíveis (ficam guardados por {TTL_S // 86400} dias).")
    if interaction.user.id != reg["jogador"] and level_of(interaction.user) < STAFF:
        return await _privado(interaction, "🚫 Só quem usou o comando (ou a staff) vê estes detalhes.")
    try:
        await interaction.response.send_message(embed=embed_detalhes(reg), ephemeral=True)
    except discord.HTTPException:
        log.exception("não consegui enviar os detalhes %s", reg["id"])
