"""Testes do loader: dedupe de triggers case-insensitive e FileNotFoundError."""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy.loader import load_commands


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

    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
