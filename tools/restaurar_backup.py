"""Restaura um backup (pasta criada por tools/backup.py) num projeto Supabase VAZIO e confere as contagens.

O projeto de destino precisa ter o schema criado antes (schema_v3.sql + as tabelas levelup_*, vazio_*, leth_* e schema_raids.sql).
Usa SUPABASE_URL / SUPABASE_KEY do ambiente ou de um .env passado em --env (use o de um projeto de TESTE).
Uso:  python3 tools/restaurar_backup.py backups/20261123-120000 --env .env.teste [--sim]
Sem --sim ele só mostra o que faria.
"""
import argparse
import gzip
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import TABELAS, baixar   # noqa: E402  (reaproveita a lista de tabelas e o download)

# ordem de inserção (player_status antes de player_vars, por causa da chave estrangeira)
CONFLITO = {t: (o or "") for t, o in TABELAS.items()}
LOTE = 500
SEQUENCIAS = {"raid_bosses": "schema_raids.sql"}     # tabelas com id automático (bigserial)


def ler_env(caminho):
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        k, sep, v = linha.partition("=")
        k = k.strip()
        if sep and k and not k.startswith("#"):
            os.environ[k] = v.split(" #")[0].strip().strip('"').strip("'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta")
    ap.add_argument("--env", help=".env do projeto de destino")
    ap.add_argument("--sim", action="store_true", help="executa de verdade")
    a = ap.parse_args()
    pasta = Path(a.pasta)
    if (pasta / "INCOMPLETO").exists():
        sys.exit("Este backup está marcado como INCOMPLETO. Escolha outro.")
    if a.env:
        ler_env(a.env)
    url, key = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_KEY"]
    print("Destino:", url)
    esperado = json.loads((pasta / "counts.json").read_text(encoding="utf-8"))["counts"]
    ruins = []
    for tabela in TABELAS:
        arq = pasta / f"{tabela}.json.gz"
        if not arq.exists():
            continue
        with gzip.open(arq, "rt", encoding="utf-8") as f:
            linhas = json.load(f)
        print(f"{tabela}: {len(linhas)} linhas")
        if not a.sim:
            continue
        for i in range(0, len(linhas), LOTE):
            q = f"?on_conflict={CONFLITO[tabela]}" if CONFLITO[tabela] else ""
            req = urllib.request.Request(f"{url}/rest/v1/{tabela}{q}", method="POST",
                data=json.dumps(linhas[i:i + LOTE]).encode("utf-8"),
                headers={"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json",
                         "Prefer": "resolution=merge-duplicates,return=minimal"})
            try:
                urllib.request.urlopen(req, timeout=60)
            except urllib.error.HTTPError as e:
                sys.exit(f"{tabela}: HTTP {e.code} {e.read().decode('utf-8', 'replace')[:300]}")
        if tabela in SEQUENCIAS:
            print(f"  ⚠️ {tabela}: depois da restauração rode o setval do fim do {SEQUENCIAS[tabela]} no SQL Editor (a sequência não avança sozinha).")
        agora = len(baixar(url, key, tabela, TABELAS[tabela]))
        if agora != esperado.get(tabela):
            ruins.append(f"{tabela}: esperado {esperado.get(tabela)}, destino {agora}")
    if not a.sim:
        print("\n(simulação: nada foi gravado; use --sim para restaurar)")
    elif ruins:
        sys.exit("CONTAGENS DIFERENTES:\n" + "\n".join(ruins))
    else:
        print("\nRestauração OK: todas as contagens batem.")


if __name__ == "__main__":
    main()
