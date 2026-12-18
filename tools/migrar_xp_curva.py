"""Converte o XP de todos os jogadores da curva antiga (5L²+50L+100) para a nova ((L+1)*1000; 10*L*L a partir do 100).

Mantém o NÍVEL de cada jogador e a % da barra dentro dele. Por padrão é só um ensaio (dry-run): nada é gravado.
Rode o ensaio, confira o resumo e só então use --aplicar. Antes de gravar, salva um backup JSON em backups/.

  python3 tools/migrar_xp_curva.py             # ensaio: mostra o que mudaria
  python3 tools/migrar_xp_curva.py --aplicar   # grava (faz backup antes)

Rode UMA vez, junto com o deploy do código novo (código novo + XP antigo = todo mundo cai de nível).
NÃO é idempotente: rodar duas vezes converteria o XP novo como se fosse antigo. Por isso, se já existir um backup
`xp_antes_migracao_*.json` em backups/, o --aplicar recusa (use --forcar só se tiver certeza).
"""
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy import levels as L


def antigo_to_next(lvl):
    return 5 * lvl * lvl + 50 * lvl + 100


def antigo_total(lvl):
    return sum(antigo_to_next(i) for i in range(lvl))


def antigo_level(xp):
    lvl = 0
    while lvl < 100 and xp >= antigo_total(lvl + 1):
        lvl += 1
    return lvl


def converter(xp_antigo):
    """(nível, xp novo). Nível 100 (cap antigo) fica no início do nível 100 do novo sistema."""
    lvl = antigo_level(xp_antigo)
    if lvl >= 100:
        return 100, L.total_xp(100)
    frac = (xp_antigo - antigo_total(lvl)) / antigo_to_next(lvl)
    return lvl, L.total_xp(lvl) + min(int(frac * L.xp_to_next(lvl)), L.xp_to_next(lvl) - 1)


async def main(aplicar):
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=True)
    from ccpy.splitstore import SplitStore
    from ccpy.store import SupabaseStore
    url, key = os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"]
    base = (SplitStore if os.environ.get("STORE", "").lower() == "split" else SupabaseStore)(url, key)
    await base.connect()
    rows = await base.list_values("user", "xp")
    jogadores = []
    for uid, v in rows:
        try:
            xp = int(float(v))
        except (TypeError, ValueError):
            continue
        if xp <= 0:
            continue
        lvl, novo = converter(xp)
        jogadores.append((uid, xp, lvl, novo))
    print(f"{len(rows)} jogadores com variável xp; {len(jogadores)} com XP > 0.")
    mudam = [j for j in jogadores if j[1] != j[3]]
    print(f"{len(mudam)} terão o XP alterado (o nível de ninguém muda).")
    for uid, xp, lvl, novo in sorted(mudam, key=lambda j: -j[2])[:15]:
        print(f"  {uid}: nível {lvl}  XP {xp:,} -> {novo:,}".replace(",", "."))
    if not aplicar:
        print("\nEnsaio: nada foi gravado. Use --aplicar para gravar.")
        return
    pasta = ROOT / "backups"
    pasta.mkdir(exist_ok=True)
    if list(pasta.glob("xp_antes_migracao_*.json")) and "--forcar" not in sys.argv:
        sys.exit("Já existe um backup de migração: a conversão provavelmente já foi feita. Use --forcar só se tiver certeza.")
    f = pasta / f"xp_antes_migracao_{datetime.now():%Y%m%d_%H%M%S}.json"
    f.write_text(json.dumps({uid: xp for uid, xp, _, _ in jogadores}, indent=0), "utf-8")
    print(f"Backup: {f}")
    await base.upsert_many([("user", uid, k, str(val)) for uid, _, lvl, novo in mudam for k, val in (("xp", novo), ("nivel", lvl))])
    print(f"{len(mudam)} jogadores atualizados. Reinicie o bot para limpar o cache em memória.")


if __name__ == "__main__":
    asyncio.run(main("--aplicar" in sys.argv))
