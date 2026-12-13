"""Validação da configuração (.env) do bot. Funções puras: não importam discord nem leem o ambiente sozinhas."""
import re
from pathlib import Path


class ConfigError(Exception):
    """Configuração inválida ou ausente. O bot.py converte em sys.exit com a mensagem."""


def resolve_store(env):
    """Devolve 'split' ou 'memory'. STORE é obrigatório; memory só com ALLOW_MEMORY=1 (testes locais)."""
    store = (env.get("STORE") or "").strip().lower()
    if not store:
        raise ConfigError("STORE não definido no .env. Produção: STORE=split. "
                          "(Testes locais: STORE=memory e ALLOW_MEMORY=1.)")
    if store == "supabase":      # nome antigo
        store = "split"
    if store == "split":
        faltam = [k for k in ("SUPABASE_URL", "SUPABASE_KEY") if not (env.get(k) or "").strip()]
        if faltam:
            raise ConfigError("STORE=split exige " + " e ".join(faltam) + " no .env.")
        if "/rest/v1" in env["SUPABASE_URL"]:
            raise ConfigError("SUPABASE_URL não deve conter /rest/v1 (use só https://<id>.supabase.co).")
        return "split"
    if store == "memory":
        if (env.get("ALLOW_MEMORY") or "").strip() != "1":
            raise ConfigError("STORE=memory grava só em arquivo local e nada vai para o Supabase. "
                              "Para usar de propósito (testes), defina também ALLOW_MEMORY=1.")
        return "memory"
    raise ConfigError(f"STORE='{store}' desconhecido (use split ou memory).")


def resolve_path(raw, base):
    """Caminho relativo é resolvido a partir de `base` (a pasta do bot.py), não do diretório de execução."""
    p = Path(str(raw).strip()).expanduser()
    return p if p.is_absolute() else Path(base) / p


def parse_id(raw, nome="ID"):
    """'' -> None (desligado); só dígitos -> int; qualquer outra coisa -> ConfigError."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{15,22}", raw):
        raise ConfigError(f"{nome} inválido ({raw[:30]!r}): precisa ser o ID numérico do canal.")
    return int(raw)


RAID_PAINEL_PADRAO = 1581690177028493412


def resolve_raid_panel(env):
    """RAID_PANEL_CHANNEL_ID do .env: vazio/ausente -> canal padrão; só dígitos -> int; outra coisa -> ConfigError."""
    raw = (env.get("RAID_PANEL_CHANNEL_ID") or "").strip()
    return parse_id(raw, "RAID_PANEL_CHANNEL_ID") if raw else RAID_PAINEL_PADRAO
