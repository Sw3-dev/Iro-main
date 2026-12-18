"""Backup do Supabase: baixa todas as tabelas do bot e guarda em backups/AAAAMMDD-HHMMSS/ (.json.gz).

Lê SUPABASE_URL e SUPABASE_KEY do .env (ou do ambiente). Só usa a biblioteca padrão do Python.
Variáveis opcionais:  BACKUP_DIR (padrão: backups)  BACKUP_KEEP (quantos manter, padrão 14)
                      BACKUP_COPY_DIR (copia a pasta do backup para lá: pendrive, pasta sincronizada etc.)
Uso:      python3 tools/backup.py
Agendar:  bash tools/instalar_backup.sh
Sai com código 1 se qualquer tabela falhar (o backup incompleto é marcado e não conta na rotação).
"""
import gzip
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
try:
    from dotenv import load_dotenv
    load_dotenv(ENV, override=False)
except ImportError:
    if ENV.is_file():
        for linha in ENV.read_text(encoding="utf-8").splitlines():
            k, sep, v = linha.partition("=")
            k = k.strip()
            if sep and k and not k.startswith("#"):
                os.environ.setdefault(k, v.split(" #")[0].strip().strip('"').strip("'"))

# tabela -> colunas da chave primária (para a ordem ficar estável entre as páginas). None = sem ordem fixa.
TABELAS = {
    "player_status": "user_id",
    "player_vars": "user_id",
    "channel_vars": "channel_id,name",
    "server_vars": "guild_id,name",
    "message_vars": "message_id,name",
    "cc_arsenal": "token",
    "leth_shop_stock": "item_id",
    "leth_shop_log": None,
    "levelup_config": "guild_id",
    "levelup_slots": "guild_id,nome",
    "vazio_rascunho": "user_id",
    "vazio_embeds": "user_id,chave",
    "vazio_status": "user_id",
    "raid_bosses": "id",
    "recompensas": "id",
    "recompensas_recebidas": "recompensa_id,user_id",
}
PAGINA = 1000


def baixar(url, key, tabela, ordem):
    """Todas as linhas da tabela, paginando. Confere o total informado pelo Supabase."""
    linhas, inicio, total = [], 0, None
    while True:
        qs = "select=*" + (f"&order={urllib.parse.quote(ordem)}" if ordem else "")
        req = urllib.request.Request(f"{url}/rest/v1/{tabela}?{qs}", headers={
            "apikey": key, "Authorization": "Bearer " + key,
            "Range-Unit": "items", "Range": f"{inicio}-{inicio + PAGINA - 1}", "Prefer": "count=exact"})
        with urllib.request.urlopen(req, timeout=60) as r:
            pagina = json.loads(r.read().decode("utf-8"))
            cr = r.headers.get("Content-Range", "")           # ex.: 0-999/2500
            if "/" in cr and cr.split("/")[1].isdigit():
                total = int(cr.split("/")[1])
        linhas += pagina
        inicio += PAGINA
        if len(pagina) < PAGINA:
            break
    if total is not None and total != len(linhas):
        raise RuntimeError(f"{tabela}: baixou {len(linhas)} de {total} linhas")
    return linhas


def main():
    try:
        url, key = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_KEY"]
    except KeyError as e:
        sys.exit(f"FALHOU: variável {e} não definida (.env ou ambiente)")
    base = Path(os.environ.get("BACKUP_DIR") or "backups")
    base = base if base.is_absolute() else ROOT / base
    manter = int(os.environ.get("BACKUP_KEEP") or 14)
    pasta = base / datetime.now().strftime("%Y%m%d-%H%M%S")
    pasta.mkdir(parents=True)

    contagens, erros = {}, {}
    for tabela, ordem in TABELAS.items():
        try:
            linhas = baixar(url, key, tabela, ordem)
            with gzip.open(pasta / f"{tabela}.json.gz", "wt", encoding="utf-8") as f:
                json.dump(linhas, f, ensure_ascii=False)
            contagens[tabela] = len(linhas)
            print(f"{tabela}: {len(linhas)}")
        except urllib.error.HTTPError as e:
            erros[tabela] = f"HTTP {e.code}"          # nunca imprime a chave
        except Exception as e:
            erros[tabela] = str(e)
    (pasta / "counts.json").write_text(json.dumps({"counts": contagens, "erros": erros}, indent=1), encoding="utf-8")

    if erros:
        (pasta / "INCOMPLETO").write_text(json.dumps(erros, indent=1), encoding="utf-8")
        for t, m in erros.items():
            print(f"ERRO {t}: {m}", file=sys.stderr)
        print(f"BACKUP INCOMPLETO em {pasta}", file=sys.stderr)
    else:
        print(f"OK: {sum(contagens.values())} linhas em {pasta}")

    copia = os.environ.get("BACKUP_COPY_DIR")
    if copia:
        try:
            shutil.copytree(pasta, Path(copia) / pasta.name)
            print(f"Copiado para {Path(copia) / pasta.name}")
        except OSError as e:
            erros["copia"] = str(e)
            print(f"ERRO ao copiar para {copia}: {e}", file=sys.stderr)

    # rotação: só apaga backups completos antigos, sempre preservando os `manter` mais recentes
    completos = sorted(p for p in base.iterdir() if p.is_dir() and not (p / "INCOMPLETO").exists())
    for velho in completos[:-manter]:
        shutil.rmtree(velho)
    incompletos = sorted(p for p in base.iterdir() if p.is_dir() and (p / "INCOMPLETO").exists())
    for velho in incompletos[:-3]:          # os incompletos não contam como backup: guarda só os 3 últimos
        shutil.rmtree(velho)
    sys.exit(1 if erros else 0)


if __name__ == "__main__":
    main()
