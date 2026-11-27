"""Testes de raças: limite dos multiplicadores, arredondamento e integração com o Reset Status (!rs, token KbCPn)."""
import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_levels import Bot, Env, U, ok          # reaproveita o stub de discord e o ambiente do test_levels
from ccpy import levels as LV
from ccpy import racas
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore


def unit():
    r = []
    r.append(ok(racas.limitar(11) == racas.MULT_MAX and racas.limitar(0) == racas.MULT_MIN and racas.limitar(-3) == racas.MULT_MIN, "limitar: 11→máx, 0 e negativo→mín"))
    r.append(ok(racas.limitar(float("nan")) == 1.0 and racas.limitar(1.10) == 1.10, "limitar: NaN→1, valor normal passa"))
    r.append(ok(racas.multiplicar(3055, 1.10) == 3361 and isinstance(racas.multiplicar(3055, 1.10), int | float) and racas.multiplicar(3055, 1.10) == int(racas.multiplicar(3055, 1.10)), "multiplicar arredonda para inteiro"))
    r.append(ok(racas.multiplicar(2000, 11) == 3000 and racas.multiplicar(2000, 0) == 1800, "multiplicar: 11 vira 1.5x, 0 vira 0.9x"))
    r.append(ok((racas.MULT_MIN, racas.MULT_MAX) == (0.90, 1.50), "limites = menor/maior valor da tabela (0.90 / 1.50)"))
    r.append(ok(racas.mult_da_raca(["x", "mecha"], "chakra") == 1.35 and racas.mult_da_raca([], "hp") == 1.0, "mult_da_raca"))
    return r


async def integracao():
    r = []
    zp = ROOT / "comandos.zip"
    if not zp.exists():
        print("SKIP integração (comandos.zip ausente)")
        return r
    reg = load_commands(str(zp))
    rs = next(c for c in reg.commands if c.token == "KbCPn")

    async def rodar(raca, level, token=True):
        b = Bot()
        await LV.set_level(b.base, U, level)
        if raca:
            await b.base.upsert_many([("user", str(U), f"cargo_{raca}", "1")])
        run = Run(Env(b, U), ExecStore(b.base), reg.libs, cmd_key=rs.filename, cmd_token=rs.token if token else "")
        await run.execute(rs.nodes)
        v = await b.base.load_scope("user", str(U))
        return v.get("hp"), v.get("chakra")

    for raca in racas.RACAS:
        for lvl in (0, 3, 17, 40, 77, 100):
            hp, ch = await rodar(raca, lvl)
            inteiro = all(x is not None and float(x) == int(float(x)) and "." not in str(x) for x in (hp, ch))
            r.append(ok(inteiro, f"!rs {raca} nível {lvl}: HP {hp} / Chakra {ch} são inteiros"))
    # tabela x Reset Status: cada bloco de raça do comando precisa ter EXATAMENTE os valores da tabela
    code = rs.code if hasattr(rs, "code") else None
    if code is None:
        import json, zipfile
        z = zipfile.ZipFile(zp)
        code = next(json.loads(z.read(n))["code"] for n in z.namelist() if "KbCPn" in n)
    sec = code[code.index("// raças"):code.rindex("// raças")]
    for k, t in racas.TABELA.items():
        m = re.search(r"\$if\[\$hasRole\[\$authorID;%d\]\].*?\$endIf" % t["role"], sec, re.S)
        if not m:
            r.append(ok(False, f"tabela {k}: bloco não encontrado no Reset Status")); continue
        blk = m.group(0)
        def mult(v):
            x = re.search(r"\$setuservar\[%s;\$multi\[\$getuservar\[%s\];([\d.]+)\]\]" % (v, v), blk, re.I)
            return float(x.group(1)) if x else None
        def inc(v):
            x = re.search(r"\$increaseUserVar\[%s;\+([\d.]+);" % v, blk, re.I)
            return float(x.group(1)) if x else 0.0
        obt = (mult("defesa"), mult("HP"), mult("Chakra"), inc("defesa"), inc("Chakra"), inc("danoextra"))
        esp = (t["def"], t["hp"], t["chakra"], float(t.get("def_inata", 0)), float(t.get("chakra_inato", 0)), float(t.get("dano_inato", 0)))
        r.append(ok(obt == esp, f"Reset Status x tabela ({k}): def/hp/chakra/def_inata/chakra_inato/dano {obt}" + ("" if obt == esp else f" ESPERADO {esp}")))
    hp, ch = await rodar("otsutsuki", 40)
    r.append(ok((hp, ch) == ("13200", "9000"), f"!rs otsutsuki nível 40 = 13200 / 9000 (obtido {hp} / {ch})"))
    return r


def main():
    res = unit() + asyncio.run(integracao())
    print(f"\n{sum(res)}/{len(res)} passaram")
    return all(res)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
