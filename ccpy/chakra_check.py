"""Check automático de chakra: desativa modos por falta de chakra e avisa o desmaio.

Roda dentro de `ExecStore.flush()`, em memória, sobre as variáveis do jogador que a execução JÁ carregou. Por isso não
faz nenhuma leitura nova no Supabase, e as correções entram no MESMO `upsert_many` do comando (nenhuma requisição extra).
Só olha quem teve `chakra` ou `chakraextra` alterado na execução, e só gera linhas quando algo muda de fato.

Regras (o limite é sempre o MÁXIMO VERDADEIRO, `CHmaximo`: nível + Limit Break + raça, e não o `chakramáximo` base):
  - chakra + chakraextra <= 1/2 do máximo -> desativa o modo secundário (modo 2) e devolve os buffs (contra-variáveis);
  - chakra + chakraextra <= 1/4 do máximo -> desativa o modo primário (modo 1);
  - modo DEFINITIVO (modo3/modoG ativo): ignora o 1/2 e só desativa em 1/4, tudo junto (1, 2, 3 e gigante);
  - Sábio Divino (`sabiodivino` = 1) nunca desativa por chakra;
  - chakra + chakraextra <= 0 -> desmaiou (avisa UMA vez; a flag `desmaiochakra` só é zerada pelo !resetstatus, em reset_status.py).
"""
import logging

from .util import fmt, is_number, num

log = logging.getLogger("ccpy.chakra_check")

BUFFS = (("hpextra", "chpextra"), ("chakraextra", "cchextra"), ("danoextra", "cdanextra"), ("defesa", "defextra"))
FLAG_DESMAIO = "desmaiochakra"


def _n(d, k):
    v = d.get(k)
    return num(v) if v is not None and is_number(str(v)) else 0.0


def _on(d, k):
    return str(d.get(k, "")).strip().lower() in ("1", "true")


def _devolver(d, out, sufixo):
    """Soma as contra-variáveis (…1, …2 ou …g) nos status e zera as contra-variáveis. Devolve True se havia algo."""
    mexeu = False
    for var, contra in BUFFS:
        c = f"{contra}{sufixo}"
        v = _n(d, c)
        if v:
            mexeu = True
            out[var] = fmt(round(_n(out if var in out else d, var) + v, 10))
        out[c] = "-0"
    return mexeu


def _ativo(d, n):
    flag = "modog" if n == "g" else f"modo{n}"
    return _on(d, flag) or any(_n(d, f"{c}{n}") for _, c in BUFFS)


def avaliar(d):
    """`d`: variáveis do jogador (nomes em minúsculas). Devolve (mudanças {nome: valor}, avisos [texto])."""
    out, avisos = {}, []
    total = _n(d, "chakra") + _n(d, "chakraextra")
    desmaiado = _on(d, FLAG_DESMAIO)
    cmax = _n(d, "chmaximo")
    modos = cmax > 0 and not _on(d, "sabiodivino") and total <= cmax / 2
    if modos:
        definitivo = _on(d, "modo3") or _on(d, "modog")
        if not definitivo and _ativo(d, 2):
            _devolver(d, out, "2")
            out.update(modo2="0", mododois="nenhum", rolloffeadd="0", rolldefadd="0",
                       medidorsennin="0", medidorinane="0", sabiodivino="0", secundogradu="0")
            avisos.append("METADE DO CHAKRA MÁXIMO ALCANÇADO, MODO 2 DESATIVADO!")
            d = {**d, **out}
            total = _n(d, "chakra") + _n(d, "chakraextra")
        if total <= cmax / 4:
            if definitivo:
                for n in ("1", "2", "g"):
                    _devolver({**d, **out}, out, n)
                out.update(modo1="0", modo2="0", modo3="0", modog="0", modoum="nenhum", mododois="nenhum",
                           modotres="nenhum", modogigante="nenhum", rolloffeadd="0", rolldefadd="0",
                           medidorsennin="0", medidorinane="0", sabiodivino="0", secundogradu="0")
                avisos.append("UM QUARTO DO CHAKRA MÁXIMO ALCANÇADO, MODO DEFINITIVO DESATIVADO!")
            elif _ativo(d, 1):
                _devolver(d, out, "1")
                out.update(modo1="0", modoum="nenhum", rolloffeadd="0", rolldefadd="0")
                avisos.append("UM QUARTO DO CHAKRA MÁXIMO ALCANÇADO, MODO 1 DESATIVADO!")
            d = {**d, **out}
            total = _n(d, "chakra") + _n(d, "chakraextra")
    if total <= 0 and not desmaiado:
        out[FLAG_DESMAIO] = "1"
        avisos.append("CHAKRA ZERADO, DESMAIOU POR FALTA DE CHAKRA!")
    return out, avisos


async def enviar_avisos(canal, avisos):
    """Avisos do check (modo desativado, desmaio): uma mensagem curta no canal, sem marcar ninguém. `avisos` = [(user_id, texto)]."""
    import discord                  # só aqui: o resto do módulo não depende do discord
    for uid, texto in avisos:
        try:
            await canal.send(f"-# <@{uid}> {texto}", allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            log.warning("não consegui enviar o aviso de chakra de %s", uid, exc_info=True)
