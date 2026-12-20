"""!reputação (ADM): pontos de Reputação (-25 a 25) de um jogador; o título do "Alinhamento" sai dos pontos.

    !reputação                         lista as faixas e o uso
    !reputação @jogador                mostra pontos e título
    !reputação @jogador [set] <pontos> define os pontos (-25 a 25); o título é recalculado. Sem modo = set
    !reputação @jogador add <pontos>   soma pontos · `sub` tira (o resultado fica limitado a -25..25)
    !reputação @jogador [set] <título> define pelo título: os pontos vão para o limiar da faixa (se já estiverem nela, ficam)

Substitui o `!align` do CC (token DEKXS; os gatilhos `!align`, `!alignment` e `!ally` caem aqui), que só recalculava o título
em alguns caminhos (nunca no `!align set` em outro jogador). Aqui pontos (`alignment`) e título (`alignmentTitulo`) são
sempre gravados juntos, na mesma escrita, e FAIXAS é a única tabela (o Status Secundário só lê o título gravado).
ADM = permissão de Administrador no Discord (minperms 4) ou Command Creator. Por uso: 1 leitura e 1 escrita.
"""
import asyncio
import re
import unicodedata

import discord

from ccpy.util import is_number, num

COMANDOS = {"!reputação", "!reputacao", "!align", "!alignment", "!ally"}
VAR_PONTOS, VAR_TITULO = "alignment", "alignmenttitulo"
MIN, MAX = -25, 25
MODOS = {"set": 0, "add": 1, "sub": -1}       # 0 = define; ±1 = soma/tira

# Do melhor para o pior: (título, emoji, texto, pontos mínimos, pontos máximos). Única fonte da tabela.
FAIXAS = [
    ("Perfeito", "🌟", "Você é visto como um verdadeiro aliado. Suas ações inspiram confiança, respeito e proteção.", 25, 25),
    ("Honrado", "🕊️", "Você age com princípios claros. A maioria confia em suas intenções.", 20, 24),
    ("Aliado", "🤍", "Suas escolhas tendem ao bem. Você é bem-vindo em muitos lugares.", 15, 19),
    ("Simpático", "🙂", "Você demonstra boa vontade. Ainda está construindo sua reputação.", 10, 14),
    ("Levemente Positivo", "😐", "Você começa a ser notado, mas ainda não inspira total confiança.", 5, 9),
    ("Neutro", "⚖️", "Você age conforme a situação. Nem aliado, nem inimigo.", 0, 4),
    ("Levemente Negativo", "😶", "Suas ações levantam dúvidas. Alguns começam a desconfiar.", -5, -1),
    ("Suspeito", "⚠️", "Você é observado com cautela. Suas intenções não são claras.", -10, -6),
    ("Hostil", "☣️", "Suas escolhas geram rejeição. Poucos confiam em você.", -15, -11),
    ("Perigoso", "☠️", "Sua presença causa medo. As pessoas evitam contato.", -20, -16),
    ("Inimigo Declarado", "💀", "Você é visto como uma ameaça. Sua reputação está no fundo do poço.", -24, -21),
    ("Irredimível", "🩸", "Não há caminho de volta. Seu nome é sinônimo de traição e ruína.", -25, -25),
]
_MENCAO = re.compile(r"<@!?(\d+)>|(?<!\d)(\d{15,21})(?!\d)")


def _norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def faixa_por_pontos(p):
    """Faixa dos pontos (limitados a -25..25)."""
    p = max(MIN, min(MAX, int(p)))
    return next(f for f in FAIXAS if f[3] <= p <= f[4])


def resolver(texto):
    """Faixa pelo título (sem acento/maiúscula/espaço) ou pelo começo dele, se for único. None se não achar."""
    q = _norm(texto)
    if not q:
        return None
    exato = [f for f in FAIXAS if _norm(f[0]) == q]
    if exato:
        return exato[0]
    inicio = [f for f in FAIXAS if _norm(f[0]).startswith(q)]
    return inicio[0] if len(inicio) == 1 else None


def limiar(f):
    """Pontos dados ao escolher a faixa pelo título: a borda mais próxima do Neutro (Honrado 20, Suspeito -6)."""
    return f[3] if f[3] >= 0 else f[4]


def pontos_de(us):
    """Pontos gravados no escopo do jogador (vazio/inválido = 0), limitados a -25..25."""
    v = str(us.get(VAR_PONTOS) or "")
    return max(MIN, min(MAX, int(num(v)))) if is_number(v) else 0


def _embed(titulo, desc, cor=0x9B59B6):
    return discord.Embed(title=titulo, description=desc, colour=discord.Colour(cor))


def _faixa_txt(f):
    return f"{f[3]}" if f[3] == f[4] else f"{f[3]} a {f[4]}"


def embed_lista():
    linhas = [f"{f[1]} **{f[0]}** ({_faixa_txt(f)}) — {f[2]}" for f in FAIXAS]
    return _embed("🧭 Reputação — faixas",
                  f"Uso (ADM): `!reputação @jogador [set|add|sub] <pontos>` ({MIN} a {MAX}; sem modo = set) · "
                  "`!reputação @jogador <título>` · `!reputação @jogador` mostra.\nO título pode ser escrito sem acento ou só o começo (`irredimivel`, `levemente neg`).\n\n"
                  + "\n".join(linhas))


async def handle(bot, message, args, level_of, say):
    if level_of(message.author) < 4:            # 4 = Administrador no Discord, 5 = Command Creator
        return await say(message, "Você não tem permissão para isso. Só administradores podem alterar a reputação.")
    texto = " ".join(args)
    m = _MENCAO.search(texto)
    if not m:
        return await say(message, embed=embed_lista())
    uid = m.group(1) or m.group(2)
    resto = _MENCAO.sub(" ", texto).strip()
    locks = getattr(bot, "locks", None)
    if locks is None:
        from ccpy.locks import UserLocks
        locks = bot.locks = UserLocks()
    async with locks.setdefault(int(uid), asyncio.Lock()):
        antes = pontos_de(await bot.base.load_scope("user", uid))
        fa = faixa_por_pontos(antes)
        if not resto:
            return await say(message, embed=_embed(f"{fa[1]} Alinhamento: {fa[0]}", f"<@{uid}> · Reputação: **{antes}**\n-# {fa[2]}"))
        modo, _, valor = resto.partition(" ")
        if modo.lower() in MODOS:
            modo, resto = MODOS[modo.lower()], valor.strip()
        else:
            modo = 0
        if re.fullmatch(r"[+-]?\d+", resto):
            depois = int(resto) if modo == 0 else max(MIN, min(MAX, antes + modo * int(resto)))
            if not MIN <= depois <= MAX:
                return await say(message, f"A reputação vai de {MIN} a {MAX}.")
        elif modo:
            return await say(message, "Use um número com `add`/`sub`. Ex.: `!reputação @jogador add 5`.")
        else:
            f = resolver(resto)
            if f is None:
                return await say(message, f"`{resto}` não é um número de {MIN} a {MAX} nem um título conhecido. Títulos: "
                                          + " · ".join(x[0] for x in FAIXAS))
            depois = antes if f[3] <= antes <= f[4] else limiar(f)
        fd = faixa_por_pontos(depois)
        await bot.base.upsert_many([("user", uid, VAR_PONTOS, str(depois)), ("user", uid, VAR_TITULO, fd[0])])
    seta = "📈" if depois > antes else "📉" if depois < antes else "🧭"
    await say(message, embed=_embed(f"{seta} {fd[1]} Alinhamento: {fd[0]}",
                                    f"<@{uid}> · Reputação: {antes} → **{depois}**"
                                    + (f" ({fa[0]} → {fd[0]})" if fa != fd else "") + f"\n-# {fd[2]}"))
