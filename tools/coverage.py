"""Cobertura estática: quantos comandos do ZIP o interpretador já executa por completo.

Uso: python tools/coverage.py comandos.zip
"""
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ccpy.funcs import FUNCS, ZERO
from ccpy.loader import load_commands
from ccpy.parser import Bare, Call, walk


def main(src):
    reg = load_commands(src)
    print(f"{len(reg.commands)} comandos ativos | {len(reg.libs)} libraries | ignorados: {len(reg.skipped)}")
    for motivo, c in Counter(m for _, m in reg.skipped).most_common():
        print(f"  ignorados ({motivo}): {c}")
    falta, cmds_falta = Counter(), defaultdict(set)
    ok = 0
    for c in reg.commands:
        lets = {x.args[0][0].s.strip().lower().lstrip("$") for x in walk(c.nodes)
                if isinstance(x, Call) and x.name == "let" and x.args and x.args[0] and hasattr(x.args[0][0], "s")}
        miss = set()
        for n in walk(c.nodes):
            if isinstance(n, Call) and n.name not in FUNCS and n.name not in ("if", "elseif"):
                miss.add(n.name)
            elif isinstance(n, Bare) and n.name not in FUNCS and n.name not in lets and n.name not in ZERO \
                    and n.name not in ("else", "endif", "endelseif"):
                miss.add("?$" + n.name)
        if not miss:
            ok += 1
        for m in miss:
            falta[m] += 1
            cmds_falta[m].add(c.filename)
    total = len(reg.commands)
    print(f"\nCOMPLETOS (todas as funções implementadas): {ok}/{total} = {100 * ok // total}%")
    print("\nFunções que ainda faltam (nº de comandos afetados):")
    for f, k in falta.most_common():
        print(f"  ${f}: {k}   ex.: {sorted(cmds_falta[f])[:2]}")
    dup = reg.duplicates()
    print(f"\nTriggers duplicados após exclusões: {len(dup)}")
    for k, v in list(dup.items())[:20]:
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main(sys.argv[1])
