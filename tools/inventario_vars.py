"""Inventário das variáveis permanentes usadas nos comandos do ZIP (e libraries).

Uso: venv/bin/python tools/inventario_vars.py comandos.zip
Gera inventario_vars.txt e inventario_vars.csv na raiz do projeto.
"""
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy.loader import load_commands
from ccpy.parser import Text, walk

RW = re.compile(r"^(get|set|increase)(user|channel|server|message)var$")
DYN = "<dinâmico>"


def literal(arg):
    """Texto fixo do argumento (minúsculo) ou None se tiver $função/variável dentro."""
    if arg and all(isinstance(x, Text) for x in arg):
        return "".join(x.s for x in arg).strip().lower()
    return None if arg else ""


def main(src):
    reg = load_commands(src)
    info = defaultdict(lambda: {"cmds": set(), "reads": 0, "writes": 0, "init": set()})
    targets = [(c.filename, c.nodes) for c in reg.commands] + [(f"[lib] {k}", v) for k, v in reg.libs.items()]
    for label, nodes in targets:
        for n in walk(nodes):
            if not hasattr(n, "args") or not n.args:
                continue
            m = RW.match(n.name)
            if m:
                scope, name = m.group(2), literal(n.args[0]) or DYN
                d = info[(scope, name)]
                d["cmds"].add(label)
                d["reads" if m.group(1) == "get" else "writes"] += 1
            elif n.name == "initvar" and len(n.args) >= 2:
                scope, name = literal(n.args[0]) or DYN, literal(n.args[1]) or DYN
                d = info[(scope, name)]
                d["cmds"].add(label)
                d["writes"] += 1
                d["init"].add(literal(n.args[2]) if len(n.args) > 2 else "")
    rows = sorted(info.items(), key=lambda kv: (kv[0][0], -len(kv[1]["cmds"]), kv[0][1]))

    with open(ROOT / "inventario_vars.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["escopo", "variavel", "n_comandos", "leituras", "escritas", "padrao_initvar", "exemplos"])
        for (scope, name), d in rows:
            w.writerow([scope, name, len(d["cmds"]), d["reads"], d["writes"],
                        " | ".join(sorted(str(x) for x in d["init"] if x is not None)), "; ".join(sorted(d["cmds"])[:3])])

    out = []
    for scope in ("user", "channel", "server", "message"):
        sel = [(k[1], v) for k, v in rows if k[0] == scope]
        out.append(f"\n== {scope}: {len(sel)} variáveis ==")
        for name, d in sel:
            ini = f" padrão={sorted(map(str, d['init']))}" if d["init"] else ""
            out.append(f"{name:28} cmds={len(d['cmds']):3} R={d['reads']:3} W={d['writes']:3}{ini}")
    (ROOT / "inventario_vars.txt").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out[:1]), f"\n{len(rows)} variáveis no total -> inventario_vars.txt / .csv")


if __name__ == "__main__":
    main(sys.argv[1])