"""Trava de instância única: a segunda cópia do bot com o MESMO token (mesmo em outra pasta) se recusa a abrir."""
import ast, subprocess, sys, tempfile, textwrap, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / "bot.py").read_text("utf-8")
func = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_trava_instancia")
corpo = ast.get_source_segment(src, func)

ok = bad = 0
def t(n, c):
    global ok, bad
    print(("PASS " if c else "FAIL ") + n); ok += bool(c); bad += (not c)

def programa(pasta):
    pasta.mkdir(parents=True); p = pasta / "bot.py"
    p.write_text("import os, sys, time\nfrom pathlib import Path\n" + corpo + textwrap.dedent('''
        _t = _trava_instancia(sys.argv[2])
        print("ABRIU", os.getpid(), flush=True)
        time.sleep(float(sys.argv[1]))
    '''))
    return p

with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    pa, pb = programa(d / "O mais forte" / "Iro-main"), programa(d / "Iro-main-master")   # duas pastas diferentes
    tok = f"token-de-teste-{time.time()}"
    a = subprocess.Popen([sys.executable, str(pa), "5", tok], stdout=subprocess.PIPE, text=True)
    primeira = a.stdout.readline().strip()
    t("a primeira cópia abre", primeira.startswith("ABRIU"))
    b = subprocess.run([sys.executable, str(pb), "0", tok], capture_output=True, text=True, timeout=20)
    t("a segunda cópia, em OUTRA pasta e com o mesmo token, se recusa a abrir", b.returncode != 0 and "ABRIU" not in b.stdout)
    t("a mensagem cita o PID e a pasta da primeira", primeira.split()[1] in b.stderr and "Iro-main" in b.stderr and "em dobro" in b.stderr)
    c = subprocess.run([sys.executable, str(pb), "0", tok + "-outro-bot"], capture_output=True, text=True, timeout=20)
    t("outro token (outro bot) não é bloqueado", "ABRIU" in c.stdout)
    a.terminate(); a.wait(); time.sleep(0.2)
    e = subprocess.run([sys.executable, str(pb), "0", tok], capture_output=True, text=True, timeout=20)
    t("depois que a primeira fecha, dá para abrir de novo", "ABRIU" in e.stdout)

print(f"\n{ok}/{ok + bad} passaram"); sys.exit(1 if bad else 0)
