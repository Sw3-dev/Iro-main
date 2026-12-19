"""Testes do loader: dedupe de triggers case-insensitive e FileNotFoundError."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy.loader import load_commands, trocar_emojis


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


def main():
    r = []
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "word.json").write_text(json.dumps({
            "code": "$description[x]", "ttype": "word", "tword": "!x|!X|!y",
            "filename": "X", "token": "w1", "minperms": 0, "status": True,
        }), encoding="utf-8")
        (d / "btn.json").write_text(json.dumps({
            "code": "$description[ok]", "ttype": "button", "tword": "ok|ok",
            "filename": "Ok", "token": "b1", "minperms": 0, "status": True,
        }), encoding="utf-8")
        reg = load_commands(str(d))
        cmds, _ = reg.match_word("!x")
        r.append(ok(len(cmds) == 1, 'match_word("!x") devolve exatamente 1 comando'))
        r.append(ok(len(reg.match_button("ok")) == 1, 'match_button("ok") devolve 1'))

    raised = False
    try:
        load_commands("/caminho/que/nao/existe")
    except FileNotFoundError:
        raised = True
    r.append(ok(raised, "load_commands em caminho inexistente levanta FileNotFoundError"))

    r.append(ok(trocar_emojis("[:heart:] HP: [:cyclone:]\ufe0f Chakra: :wood: [:blue_circle:]")
                == "[<:health:1567891366300753960>] HP: [<:Chakra:1567818753142685716>] Chakra: "
                   "<:substituicao:1567890117870489620> [<a:modo1:1567889842581274634>]",
                "trocar_emojis: preserva colchetes e remove o U+FE0F"))
    ja = "[<:health:1567891366300753960>] HP:"
    r.append(ok(trocar_emojis(ja) == ja, "trocar_emojis é idempotente (comandos já trocados não mudam)"))

    r.append(ok(trocar_emojis("> [\U0001f300] **Chakra Gasto:** [\u2764\ufe0f] [\U0001fab5]")
                == "> [<:Chakra:1567818753142685716>] **Chakra Gasto:** [<:health:1567891366300753960>] [<:substituicao:1567890117870489620>]",
                "trocar_emojis: aceita o emoji unicode e mantém os colchetes"))

    from ccpy.funcs import FUNCS
    r.append(ok(asyncio.run(FUNCS["customemoji"](None, [" Ryo "])) == "<:ryo:1568019841984630845>",
                "$customemoji[Ryo] devolve o emoji do aplicativo (sem diferenciar caixa)"))
    
    from ccpy import funcs
    funcs.APP_EMOJIS_DYN["health"] = "<:health:123>"
    r.append(ok(asyncio.run(FUNCS["customemoji"](None, ["Health"])) == "<:health:123>",
                "$customemoji acha emoji carregado do aplicativo (caixa não importa)"))
    funcs.APP_EMOJIS_DYN.clear()

    # $customemoji[RyoJ] (Status Secundário do !status) segue o `!inventario mudarmoeda` de quem usou o comando
    from types import SimpleNamespace
    from ccpy.store import ExecStore, MemoryStore

    async def ryoj(uid, base):
        run = SimpleNamespace(env=SimpleNamespace(author_id=uid), store=ExecStore(base, uid=uid, label="t"))
        return await FUNCS["customemoji"](run, ["RyoJ"])
    base = MemoryStore()
    asyncio.run(base.upsert_many([("user", "1", "emoji_ryo", "ryo")]))
    r.append(ok(asyncio.run(ryoj("1", base)) == funcs.EMOJI_RYO["ryo"] and asyncio.run(ryoj("2", base)) == funcs.EMOJI_RYO["ryoj"],
                "$customemoji[RyoJ] usa o emoji de Ryo escolhido pelo jogador (padrão: RyoJ)"))

    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
