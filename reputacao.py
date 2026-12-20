"""!reputação (ADM): define a Reputação (o "Alinhamento" do Status Secundário) de um jogador por TÍTULO.

    !reputação                       lista os títulos e o uso
    !reputação @jogador              mostra o título atual do jogador
    !reputação @jogador <título>     define o título (ex.: `!reputação @fulano honrado`, `!reputação @fulano inimigo`)

Substitui o `!align` do CC (token DEKXS; os gatilhos `!align`, `!alignment` e `!ally` caem aqui), que guardava um NÚMERO e só
recalculava o título em alguns caminhos (nunca no `!align set` em outro jogador), deixando título e número divergentes.
Agora a fonte é o título: variável `alignmentTitulo` (coluna `alignmenttitulo` do player_status). O número `alignment` ainda é
gravado com o valor da faixa só para o Status Secundário antigo (que recalcula o título pelo número) continuar mostrando o mesmo.
ADM = permissão de Administrador no Discord (minperms 4) ou Command Creator. Por uso: 1 leitura e 1 escrita.
"""
import asyncio
import re
import unicodedata

import discord

COMANDOS = {"!reputação", "!reputacao", "!align", "!alignment", "!ally"}
VAR_TITULO, VAR_NUMERO = "alignmenttitulo", "alignment"
PADRAO = "Neutro"

# Do melhor para o pior: (título, emoji, texto, valor numérico da faixa — mesma tabela do antigo !align / Status Secundário)
TITULOS = [
    ("Perfeito", "🌟", "Visto como um verdadeiro aliado. Suas ações inspiram confiança, respeito e proteção.", 25),
    ("Honrado", "🕊️", "Age com princípios claros. A maioria confia em suas intenções.", 20),
    ("Aliado", "🤍", "Suas escolhas tendem ao bem. É bem-vindo em muitos lugares.", 15),
    ("Simpático", "🙂", "Demonstra boa vontade. Ainda está construindo sua reputação.", 10),
    ("Levemente Positivo", "😐", "Começa a ser notado, mas ainda não inspira total confiança.", 5),
    ("Neutro", "⚖️", "Age conforme a situação. Nem aliado, nem inimigo.", 0),
    ("Levemente Negativo", "😶", "Suas ações levantam dúvidas. Alguns começam a desconfiar.", -5),
    ("Suspeito", "⚠️", "É observado com cautela. Suas intenções não são claras.", -10),
    ("Hostil", "☣️", "Suas escolhas geram rejeição. Poucos confiam nele.", -15),
    ("Perigoso", "☠️", "Sua presença causa medo. As pessoas evitam contato.", -20),
    ("Inimigo Declarado", "💀", "Visto como uma ameaça. Sua reputação está no fundo do poço.", -21),
]
_MENCAO = re.compile(r"<@!?(\d+)>|(?<!\d)(\d{15,21})(?!\d)")


def _norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def resolver(texto):
    """Título pelo nome (sem acento/maiúscula/espaço) ou pelo começo dele, se for único. Devolve a linha de TITULOS ou None."""
    q = _norm(texto)
    if not q:
        return None
    exato = [t for t in TITULOS if _norm(t[0]) == q]
    if exato:
        return exato[0]
    inicio = [t for t in TITULOS if _norm(t[0]).startswith(q)]
    return inicio[0] if len(inicio) == 1 else None


def titulo_de(us):
    """Linha de TITULOS do título gravado no escopo do jogador (vazio/desconhecido = Neutro)."""
    return resolver(str(us.get(VAR_TITULO) or "")) or resolver(PADRAO)


def _embed(titulo, desc, cor=0x9B59B6):
    return discord.Embed(title=titulo, description=desc, colour=discord.Colour(cor))


def embed_lista():
    linhas = [f"{e} **{n}** — {d}" for n, e, d, _ in TITULOS]
    return _embed("🧭 Reputação — títulos",
                  "Uso (ADM): `!reputação @jogador <título>` define · `!reputação @jogador` mostra.\n"
                  "O título pode ser escrito sem acento ou só o começo (`inimigo`, `levemente neg`).\n\n" + "\n".join(linhas))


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
        antes = titulo_de(await bot.base.load_scope("user", uid))
        if not resto:
            return await say(message, embed=_embed(f"{antes[1]} Reputação: {antes[0]}", f"<@{uid}>\n-# {antes[2]}"))
        novo = resolver(resto)
        if novo is None:
            return await say(message, f"Título `{resto}` não encontrado (ou ambíguo). Títulos: "
                                      + " · ".join(t[0] for t in TITULOS))
        await bot.base.upsert_many([("user", uid, VAR_TITULO, novo[0]), ("user", uid, VAR_NUMERO, str(novo[3]))])
    subiu = TITULOS.index(novo) < TITULOS.index(antes)
    seta = "📈" if subiu else "📉" if novo != antes else "🧭"
    await say(message, embed=_embed(f"{seta} Reputação alterada",
                                    f"<@{uid}>: {antes[1]} {antes[0]} → {novo[1]} **{novo[0]}**\n-# {novo[2]}"))
