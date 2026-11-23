"""Testes de ccpy/config.py (STORE obrigatório, caminhos relativos ao bot.py, IDs do .env)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ccpy.config import ConfigError, parse_id, resolve_path, resolve_store


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


def erro(fn, *a):
    try:
        fn(*a)
    except ConfigError as e:
        return str(e)
    return None


def main():
    r = []
    sb = {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_KEY": "k"}
    r.append(ok(erro(resolve_store, {}) and "STORE não definido" in erro(resolve_store, {}), "sem STORE: recusa (mesmo com SUPABASE_URL)"))
    r.append(ok(erro(resolve_store, dict(sb)) is not None, "sem STORE e com Supabase: continua recusando (explícito)"))
    r.append(ok(resolve_store(dict(sb, STORE="split")) == "split", "STORE=split com URL e chave: ok"))
    r.append(ok(resolve_store(dict(sb, STORE=" Supabase ")) == "split", "STORE=supabase vale como split"))
    r.append(ok("SUPABASE_KEY" in erro(resolve_store, {"STORE": "split", "SUPABASE_URL": "https://x.supabase.co"}), "split sem chave: recusa"))
    r.append(ok("/rest/v1" in erro(resolve_store, {"STORE": "split", "SUPABASE_KEY": "k", "SUPABASE_URL": "https://x.supabase.co/rest/v1"}), "URL com /rest/v1: recusa"))
    r.append(ok("ALLOW_MEMORY" in erro(resolve_store, {"STORE": "memory"}), "memory sem ALLOW_MEMORY=1: recusa"))
    r.append(ok(resolve_store({"STORE": "memory", "ALLOW_MEMORY": "1"}) == "memory", "memory com ALLOW_MEMORY=1: ok"))
    r.append(ok(erro(resolve_store, {"STORE": "xyz"}) is not None, "STORE desconhecido: recusa"))
    base = Path("/srv/iro")
    r.append(ok(resolve_path("comandos.zip", base) == base / "comandos.zip", "caminho relativo vira relativo à pasta do bot.py"))
    r.append(ok(resolve_path("/dados/c.zip", base) == Path("/dados/c.zip"), "caminho absoluto fica como está"))
    r.append(ok(parse_id("", "X") is None and parse_id(None, "X") is None, "ID vazio = desligado"))
    r.append(ok(parse_id(" 1567671261134332085 ", "X") == 1567671261134332085, "ID válido"))
    r.append(ok(erro(parse_id, "abc", "X") is not None, "ID inválido: recusa"))
    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
