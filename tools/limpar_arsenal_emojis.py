"""Remove do arsenal as cópias geradas pelos scripts de troca de emoji (a troca agora é global, em ccpy/loader.py).
Critério: o `code` do arsenal é igual ao `code` do zip (mesmo token) com a troca de emoji, em qualquer versão antiga ou atual.
Qualquer outro comando do arsenal (golpe novo, editado à mão) é mantido.
Ver (não apaga):  venv/bin/python tools/limpar_arsenal_emojis.py
Apagar:           venv/bin/python tools/limpar_arsenal_emojis.py --apagar
"""
import asyncio
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

load_dotenv(ROOT / ".env", override=True)
from ccpy.loader import TROCAS, _entries, trocar_emojis
from ccpy.store import SupabaseStore

V1 = {k: re.compile(r"\[?:" + k + r":\]?\ufe0f?") for k in TROCAS}                    # 1ª versão: apagava os colchetes
V2 = {k: re.compile(r"(\[?):" + k + r":\ufe0f?(\]?)\ufe0f?") for k in TROCAS}         # 2ª versão: preservava


def v1(code):
    for k, rx in V1.items():
        code = rx.sub(lambda m, e=TROCAS[k]: e, code)
    return code


def v2(code):
    for k, rx in V2.items():
        code = rx.sub(lambda m, e=TROCAS[k]: m.group(1) + e + m.group(2), code)
    return code


async def main(apagar):
    p = Path(os.environ.get("COMMANDS_PATH", "comandos.zip"))
    p = p if p.is_absolute() else ROOT / p
    zip_code = {it["token"]: str(it.get("code", "")) for _, it in _entries(str(p))
                if isinstance(it, dict) and it.get("token")}
    base = SupabaseStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
    await base.connect()
    rows = await base.list_arsenal()
    alvo, so_arsenal, diferentes = [], [], []
    for r in rows:
        t, code = r["token"], str((r.get("payload") or {}).get("code", ""))
        orig = zip_code.get(t)
        if orig is None:
            so_arsenal.append((t, r.get("filename", "")))
        elif code in {v1(orig), v2(orig), trocar_emojis(orig), orig}:
            alvo.append((t, r.get("filename", "")))
        else:
            diferentes.append((t, r.get("filename", "")))
    print(f"arsenal: {len(rows)} comando(s)")
    print(f"  a remover (cópia do zip só com a troca de emoji): {len(alvo)}")
    print(f"  mantidos, só existem no arsenal:                  {len(so_arsenal)}")
    print(f"  mantidos, token no zip mas código diferente:      {len(diferentes)}")
    for t, f in diferentes:
        print(f"     {f} [{t}]")
    if not apagar:
        print("\n(Só listei. Use --apagar para remover.)")
        return
    Path("backup_arsenal.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str), "utf-8")
    print("\nbackup completo do arsenal em backup_arsenal.json")
    for t, _ in alvo:
        await base.delete_arsenal(t)
    print(f"{len(alvo)} removido(s). Reinicie o bot.")


asyncio.run(main("--apagar" in sys.argv))