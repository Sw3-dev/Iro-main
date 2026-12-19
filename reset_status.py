"""!resetstatus / !rst / !rs — Reset Status NATIVO do Iro (substitui o comando "Reset Status" do CC, token KbCPn).

Faz o mesmo que o comando do CC, na mesma ordem:
  1) HP/Chakra base pela faixa do nível (ccpy/levels.py: TIERS);
  2) zera os atributos gerais (subs, defesa, danoextra, modos, rolls, medidores...);
  3) buffs do Limit Break (quebroulimite1..3, niveisretrocedidos1..3, limiteatual — gravados pelo !limitebreak);
  4) raça (cargo próprio `cargo_<raça>`; valores da tabela de ccpy/racas.py), com limite e arredondamento;
  5) resets de estilos/kekkei genkai e HPmaximo/CHmaximo finais;
  6) contadores de sistemas nativos (SISTEMAS_ZERADOS: a Adaptação).
Como é nativo, nunca devolve NaN: nível retrocedido ausente conta como 0. tests/test_resetstatus.py compara com o comando do CC.
"""
import asyncio
import logging
import time

import discord

from ccpy import levels, racas
from ccpy.util import fmt, is_number, num

log = logging.getLogger("ccpy.reset_status")

COMANDOS = {"!resetstatus", "!rst", "!rs"}

# raça (chave de cargo) -> (nome, descrição, defesa inata somada ANTES do multiplicador, chakra inato somado antes, dano extra somado)
# (o +500 de defesa do Homem-Peixe também consta na TABELA, igual ao comando Reset Status do CC)
RACA_INFO = {
    "humano":     ("Humano/Shinobi", "Extremamente Versátil. Mestre em nada. __**(+10% Defesa, HP e Chakra)**__", 500, 0, 0),
    "homemcobra": ("Humano-Cobra", "Duro na Queda. __**(+25% de defesa e +1000 de defesa inata. +5% HP e Chakra. )**__", 1000, 0, 0),
    "homempeixe": ("Humano-Peixe", "Reservas Profundas como o oceano. __**(+25% de Chakra e +5000 Chakra inato. 5% Defesa e HP.)**__", 500, 5000, 0),
    "mecha":      ("Mecha", "Muita Energia, mas com um preço. __**(+35% de Chakra. -10% HP. +5% de Defesa.)**__", 500, 0, 0),
    "marionete":  ("Marionete", "Muita Vitalidade, mas com um preço. __**(+35% HP. -10% Chakra. +5% de Defesa.)**__", 500, 0, 0),
    "wendigo":    ("Wendigo", "Tal como Humanos, mas Muito mais Brutos. __**(+10% HP, Defesa e Chakra. +15% Dano Extra.)**__", 500, 0, 0.15),
    "otsutsuki":  ("Otsutsuki", "Tal como Humanos, mas Muito mais Sábios. __**(+10% HP e Defesa. +50% Chakra.)**__", 500, 0, 0),
}

# defesa/danoextra/subs fixos por limite (o CC define, não soma): limite -> (defesa, danoextra, subs ou None)
LIMITE_BUFFS = {1: (500, 1.1, None), 2: (1500, 1.2, 4), 3: (2500, 1.35, 5)}

ZERADOS = ("hpextra", "defesa", "chakraextra", "modo1", "modo2", "modo3", "modog", "defesamax", "bushido",
           "medidorsennin", "medidorinane", "medidormonstro", "sabiodivino", "secundogradu",
           "desmaiochakra", "klaus", "toxic", "demonform", "calor", "rolldefadd", "rollofeadd")
NENHUM = ("modoum", "mododois", "modotres", "modogigante", "modulo")
VERDADEIRO = ("toyareset", "nikoreset", "candycanereset", "marshmallowreset", "zushitonreset", "dobrapedrareset",
              "egoreset", "ranbureset", "bolhasreset", "schmuelreset")
CONTRA = [f"{p}{n}" for n in (1, 2) for p in ("chpextra", "cdanextra", "cchextra", "defextra")]
# Contadores de sistemas nativos que o reset também zera (não existem no Reset Status do CC):
SISTEMAS_ZERADOS = ("adaptacao", "adaptacao_ativos")   # Sistema de Adaptação (adaptacao.py): pontos e efeitos ativos


def _niv(d, k):
    v = d.get(f"niveisretrocedidos{k}")
    return num(v) if v is not None and is_number(str(v)) else 0.0


def calcular(d, level):
    """Variáveis do jogador após o reset. `d` = variáveis atuais (só lê cargo_*, limite e níveis retrocedidos). Devolve {nome: valor}."""
    out = {"chakraeremitaativo": "false"}
    _, hp, ch = levels.tier_for(level)
    hp, ch = max(0, hp), max(0, ch)
    out.update({"subs": "3", "danoextra": "1", "rolldef": "10", "rollofe": "10", "postura": "3"})
    for k in ZERADOS:
        out[k] = "0"
    for k in NENHUM:
        out[k] = "nenhum"
    out["hpmáximo"], out["chakramáximo"] = fmt(hp), fmt(ch)
    for k in CONTRA:
        out[k] = "-0"
    defesa, dano = 0.0, 1.0
    # limit break
    lim = str(d.get("limiteatual", "")).strip()
    quebrou = lambda k: str(d.get(f"quebroulimite{k}", "")).strip().lower() == "true"
    if lim in ("1", "2", "3") and quebrou(lim):
        n = int(lim)
        defesa, dano, subs = LIMITE_BUFFS[n]
        if subs:
            out["subs"] = str(subs)
        bonus = sum(_niv(d, k) for k in range(1, n + 1)) * 100
        hp, ch = hp + bonus, ch + bonus
    # raça (cargos próprios; ordem da tabela, igual ao CC)
    cargos = {k[len("cargo_"):] for k, v in d.items() if k.startswith("cargo_") and str(v).strip() == "1"}
    for chave in racas.TABELA:
        if chave not in cargos or chave not in RACA_INFO:
            continue
        t = racas.TABELA[chave]
        nome, desc, def_in, ch_in, dano_in = RACA_INFO[chave]
        out["raca"], out["racadesc"] = nome, desc
        defesa = racas.multiplicar(defesa + def_in, t["def"])
        ch = ch + ch_in
        hp = racas.multiplicar(hp, t["hp"])
        ch = racas.multiplicar(ch, t["chakra"])
        dano += dano_in
    out.update({"defesa": fmt(defesa), "danoextra": fmt(round(dano, 10)), "hp": fmt(hp), "chakra": fmt(ch),
                "hpmaximo": fmt(hp), "chmaximo": fmt(ch), "shinobistyle": "1"})
    # limites de modo por chakra a partir do máximo VERDADEIRO (depois de Limit Break e raça), como o check automático usa
    out["metadechakramax"], out["umquartochakramax"] = fmt(ch / 2), fmt(ch / 4)
    for k in VERDADEIRO:
        out[k] = "true"
    for k in SISTEMAS_ZERADOS:
        out[k] = "0"
    return out


def _emb(desc, cor, rodape=None):
    e = discord.Embed(description=desc, colour=cor)
    if rodape:
        e.set_footer(text=rodape)
    return e


async def resetar(bot, uid):
    """Calcula e grava o reset. Devolve as variáveis gravadas."""
    uid = str(uid)
    d = await bot.base.load_scope("user", uid)
    u = await levels.get_user(bot.base, uid)
    out = calcular(d, u["level"])
    await bot.base.upsert_many([("user", uid, k, v) for k, v in out.items()])
    return out


async def handle(bot, message):
    t0 = time.monotonic()
    msg = await message.channel.send(embed=_emb("[⏰] **Resetando Status...**", 0xFFD32C, "Isso pode demorar um pouco..."))
    async with bot.locks.setdefault(message.author.id, asyncio.Lock()):
        try:
            await resetar(bot, message.author.id)
        except Exception:
            log.exception("reset status falhou para %s", message.author.id)
            return await msg.edit(embed=_emb("❌ Não consegui resetar agora. Nada foi alterado, tente de novo.", 0xE74C3C))
    seg = round(time.monotonic() - t0, 2)
    await msg.edit(embed=_emb("[✅] Status **totalmente resetados!**", 0x50C878, f"Terminado em {seg} Segundos"))