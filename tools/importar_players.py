"""Carga dos players: lê o CSV preenchido (uma conta por linha) e grava no Supabase pelo SplitStore.

Uso (na raiz do projeto):
  venv/bin/python tools/importar_players.py players.csv           # só confere: mostra o que mudaria, NÃO grava
  venv/bin/python tools/importar_players.py players.csv --gravar  # grava (pede confirmação e salva backup do que será sobrescrito)

Regras da planilha:
  - célula vazia = não grava (o bot usa o padrão da library); "0" explícito grava 0
  - cargo_raca: uma só (as outras raças que a conta tiver no banco são zeradas, como no !cargo)
    cargo_bijuu: uma · cargo_especialidades: nomes separados por espaço, ou `todas`
  - nivel: nível ATUAL (grava o XP do início do nível; o !rs calcula HP/Chakra a partir dele)
  - limiteatual 1-3 + niveisretrocedidos1..N (1 a 33 cada). O script grava quebroulimite1..N = true.
    limiteatual = 0 zera tudo (igual ao `!limitbreak reset`).
  - alignmenttitulo é derivado do alignment (tabela do Status Secundário)
Fora da planilha: raca/racadesc (o !rs define a partir do cargo), estado de combate, essencias, doces.
"""
import argparse
import asyncio
import csv
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=True)
except ImportError:
    pass

import natives
from ccpy import levels
from ccpy.splitstore import SplitStore

COLUNAS = ("user_id apelido cargo_raca cargo_bijuu cargo_especialidades nivel sryo s-token alignment titulo nome clan "
           "fotodorgshinobi corbarrastatus olho limiteatual niveisretrocedidos1 niveisretrocedidos2 niveisretrocedidos3").split()
# (reputação mínima, título): mesma tabela do comando Status Secundário
TITULOS = ((25, "Perfeito"), (20, "Honrado"), (15, "Aliado"), (10, "Simpático"), (5, "Levemente Positivo"), (0, "Neutro"),
           (-5, "Levemente Negativo"), (-10, "Suspeito"), (-15, "Hostil"), (-20, "Perigoso"))


def titulo_alignment(a):
    return next((nome for lim, nome in TITULOS if a >= lim), "Inimigo Declarado")


def _chave(texto, cat):
    """'homem cobra' / 'cobra' -> 'homemcobra' (só se for do tipo certo)."""
    k = natives._ALIAS.get(natives._norm(texto))
    return k if k and natives.ROLES[k][3] == cat else None


def validar(row):
    """Devolve (escritas, erros, raca). escritas = {variável: valor} (tudo texto, nomes como o bot usa)."""
    g = lambda c: (row.get(c) or "").strip()
    w, erros, raca = {}, [], None

    def inteiro(col, lo=None, hi=None):
        v = g(col)
        if not v:
            return None
        if not re.fullmatch(r"-?\d+", v):
            erros.append(f"{col}: '{v}' não é número inteiro (sem ponto de milhar nem vírgula)")
            return None
        n = int(v)
        if (lo is not None and n < lo) or (hi is not None and n > hi):
            erros.append(f"{col}: {n} fora do limite ({lo} a {hi})")
            return None
        return n

    uid = g("user_id")
    if not re.fullmatch(r"\d{15,21}", uid):
        erros.append("user_id inválido: só dígitos (se virou 1,23E+17, a coluna não estava formatada como texto)")

    # cargos próprios (!cargo)
    if g("cargo_raca"):
        raca = _chave(g("cargo_raca"), natives.RACA)
        if raca is None:
            erros.append(f"cargo_raca: '{g('cargo_raca')}' não é uma raça (veja `!cargo listar`)")
        else:
            w[f"cargo_{raca}"] = "1"
    if g("cargo_bijuu"):
        k = _chave(g("cargo_bijuu"), natives.BIJ)
        if k is None:
            erros.append(f"cargo_bijuu: '{g('cargo_bijuu')}' não é uma bijuu")
        else:
            w[f"cargo_{k}"] = "1"
    for t in re.split(r"[\s,;|]+", g("cargo_especialidades")):
        if not t:
            continue
        if natives._norm(t) in ("todas", "todos"):
            ks = list(natives.GROUPS["especialidades"])
        else:
            ks = [k for k in [_chave(t, natives.ESP)] if k]
            if not ks:
                erros.append(f"cargo_especialidades: '{t}' desconhecida (taijutsu, genjutsu, ninjutsu, kenjutsu ou todas)")
        for k in ks:
            w[f"cargo_{k}"] = "1"

    # nível (grava o XP do início do nível)
    n = inteiro("nivel", 0, levels.LEVEL_MAX)
    if n is not None:
        w["xp"], w["nivel"] = str(levels.total_xp(n)), str(n)

    # moedas e perfil
    for col in ("sryo", "s-token"):
        v = inteiro(col, 0)
        if v is not None:
            w[col] = str(v)
    a = inteiro("alignment")
    if a is not None:
        w["alignment"], w["alignmenttitulo"] = str(a), titulo_alignment(a)
    for col in ("titulo", "nome", "clan"):
        if g(col):
            w[col] = g(col)
    if g("fotodorgshinobi"):
        if re.match(r"https?://\S+$", g("fotodorgshinobi")):
            w["fotodorgshinobi"] = g("fotodorgshinobi")
        else:
            erros.append("fotodorgshinobi: precisa ser um link http(s)")
    if g("corbarrastatus"):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", g("corbarrastatus")):
            w["corbarrastatus"] = g("corbarrastatus")
        else:
            erros.append(f"corbarrastatus: '{g('corbarrastatus')}' não é hexadecimal (#RRGGBB)")
    o = inteiro("olho", 0)
    if o is not None:
        w["olho"] = str(o)

    # limit break
    L = inteiro("limiteatual", 0, 3)
    for k in (1, 2, 3):
        col = f"niveisretrocedidos{k}"
        v = inteiro(col, 1, 33)
        if L is None:
            if g(col):
                erros.append(f"{col} preenchido, mas limiteatual está vazio")
        elif k <= L and not g(col):
            erros.append(f"{col} obrigatório (limiteatual = {L}); sem ele o HP do !rs vira NaN")
        elif k > L and g(col):
            erros.append(f"{col} preenchido, mas limiteatual = {L}")
        elif v is not None and k <= L:
            w[col] = str(v)
    if L is not None:
        w["limiteatual"] = str(L)
        for k in (1, 2, 3):
            w[f"quebroulimite{k}"] = "true" if k <= L else "false"
            if L == 0:
                w[f"niveisretrocedidos{k}"] = "0"
    return w, erros, raca


def zerar_racas(w, raca, atual):
    """Raça nova substitui a antiga: zera as outras que o banco ainda tem como 1 (igual ao !cargo)."""
    if raca:
        for k, v in natives.ROLES.items():
            if v[3] == natives.RACA and k != raca and atual.get(f"cargo_{k}") == "1":
                w[f"cargo_{k}"] = "0"


def ler_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        leitor = csv.DictReader(f)
        if "user_id" not in (leitor.fieldnames or []):
            sys.exit("O cabeçalho precisa ter a coluna user_id (exporte como CSV UTF-8).")
        extras = [c for c in leitor.fieldnames if c not in COLUNAS]
        if extras:
            print("⚠ colunas ignoradas (não fazem parte do modelo):", ", ".join(extras))
        return [(leitor.line_num, row) for row in leitor]


def mostrar(w, atual):
    iguais = 0
    for k, v in w.items():
        cur = atual.get(k)
        if cur == v:
            iguais += 1
        elif cur is None:
            print(f"  + {k}: {v!r}")
        else:
            print(f"  ~ {k}: {cur!r} -> {v!r}")
    if iguais:
        print(f"  = {iguais} variável(is) já igual(is)")
    for k, v in sorted(atual.items()):
        if k.startswith("cargo_") and v == "1" and k not in w:
            print(f"  ! no banco: {k}=1 (a planilha não inclui; não será alterado)")
    if "limiteatual" not in w and atual.get("limiteatual") not in (None, "", "0"):
        print(f"  ! no banco: limiteatual={atual['limiteatual']!r} (planilha vazia: não será alterado; use 0 para zerar)")
    if not atual:
        print("  (conta ainda sem linha no banco: será criada)")


async def main(a):
    linhas = ler_csv(a.csv)
    base = SplitStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    await base.connect()
    prontos, ruins, vistos = [], 0, set()
    for n, row in linhas:
        w, erros, raca = validar(row)
        uid = (row.get("user_id") or "").strip()
        rotulo = (row.get("apelido") or row.get("nome") or "?").strip()
        if None in row:
            erros.append("linha com mais campos que o cabeçalho (vírgula sobrando ou sem aspas num texto com vírgula)")
        if uid in vistos:
            erros.append("user_id repetido na planilha")
        vistos.add(uid)
        print(f"\n== linha {n}: {rotulo} ({uid}) ==")
        if erros:
            ruins += 1
            for e in erros:
                print("  ✖", e)
            continue
        atual = await base.load_scope("user", uid)
        zerar_racas(w, raca, atual)
        mostrar(w, atual)
        prontos.append((uid, rotulo, w, atual))
    print(f"\n{len(prontos)} conta(s) prontas, {ruins} com erro.")
    if not a.gravar:
        print("Nada foi gravado. Confira acima e rode de novo com --gravar.")
        return 1 if ruins else 0
    if not prontos:
        return 1
    if input(f"\nGravar {len(prontos)} conta(s)? Digite GRAVAR para confirmar: ").strip() != "GRAVAR":
        print("Cancelado.")
        return 1
    arq = ROOT / f"backup_carga_{datetime.now():%Y%m%d_%H%M%S}.json"
    arq.write_text(json.dumps({uid: {k: atual.get(k) for k in w} for uid, _, w, atual in prontos},
                              ensure_ascii=False, indent=2), "utf-8")
    print(f"Backup do que será sobrescrito (null = não existia): {arq.name}")
    falhas = 0
    for uid, rotulo, w, _ in prontos:
        try:
            await base.upsert_many([("user", uid, k, v) for k, v in w.items()])
            depois = await base.load_scope("user", uid)
            dif = [k for k, v in w.items() if depois.get(k) != v]
        except Exception as ex:
            falhas += 1
            print(f"✖ {rotulo} ({uid}): erro ao gravar: {type(ex).__name__}: {ex}")
            continue
        if dif:
            falhas += 1
            print(f"⚠ {rotulo} ({uid}): gravou, mas a leitura de volta difere em: {', '.join(dif)}")
        else:
            print(f"✔ {rotulo} ({uid}): {len(w)} variável(is) gravadas e conferidas")
    print("\nPróximo passo: cada conta roda `!rs` e depois `!status` (as duas páginas) para conferir.")
    return 1 if falhas or ruins else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", help="planilha exportada como CSV UTF-8")
    ap.add_argument("--gravar", action="store_true", help="grava no Supabase (sem isso, só confere)")
    sys.exit(asyncio.run(main(ap.parse_args())))
