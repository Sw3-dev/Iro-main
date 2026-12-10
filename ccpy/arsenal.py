"""Arsenal permanente: valida os .json de comandos (formato do CC) enviados para o dono aprovar e importar."""
import hashlib
import json
import re
from dataclasses import dataclass, field

from .funcs import FUNCS
from .funcs_extra import BLOCKS
from .loader import EXCLUDE_CODE_CONTAINS, EXCLUDE_TRIGGERS
from .parser import Call, Text, parse, walk

MAX_BYTES = 512 * 1024
MAX_ITEMS = 25
TYPES = ("word", "button", "library")
TOKEN_RE = re.compile(r"[\w-]{1,40}")
# Um golpe importado nunca pode sequestrar o gatilho do próprio !importar.
RESERVED = {"!importar"}


@dataclass
class Report:
    accepted: list = field(default_factory=list)   # itens prontos para salvar (dicts no formato do CC)
    rejected: list = field(default_factory=list)   # [(rótulo, motivo)]
    warnings: list = field(default_factory=list)   # [(rótulo, aviso)]
    replaced: list = field(default_factory=list)   # rótulos de comandos que já existiam (mesmo token)


def _existing(registry):
    """{(tipo, gatilho): [(arquivo, token)]} e {tokens já existentes}."""
    triggers, tokens = {}, set(registry.lib_tokens.values())
    for c in registry.commands:
        tokens.add(c.token)
        for t in c.triggers:
            triggers.setdefault((c.ttype, t.lower()), []).append((c.filename, c.token))
    return triggers, tokens


def inspect(raw, registry):
    """Valida o conteúdo de um .json. Não grava nada; devolve um Report."""
    rep = Report()
    if len(raw) > MAX_BYTES:
        rep.rejected.append(("arquivo", f"maior que {MAX_BYTES // 1024} KB"))
        return rep
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        rep.rejected.append(("arquivo", f"JSON inválido ({e})"))
        return rep
    items = data if isinstance(data, list) else [data]
    if not items or len(items) > MAX_ITEMS:
        rep.rejected.append(("arquivo", f"precisa ter de 1 a {MAX_ITEMS} comandos"))
        return rep
    by_trigger, known_tokens = _existing(registry)
    parsed = {}
    for n, raw_item in enumerate(items, 1):
        if not isinstance(raw_item, dict):
            rep.rejected.append((f"item {n}", "não é um objeto de comando"))
            continue
        item = dict(raw_item)
        code, ttype = item.get("code"), item.get("ttype")
        filename = str(item.get("filename") or "Sem nome")
        triggers = [t.strip() for t in str(item.get("tword", "")).split("|") if t.strip()]
        token = str(item.get("token") or "") or hashlib.sha1(f"{filename}{code}".encode()).hexdigest()[:8]
        label = f"{filename} [{token}]"
        if not isinstance(code, str) or not code.strip():
            rep.rejected.append((label, "sem código"))
        elif ttype not in TYPES:
            rep.rejected.append((label, f"tipo '{ttype}' não suportado (aceito: {', '.join(TYPES)})"))
        elif not triggers:
            rep.rejected.append((label, "sem gatilho (`tword`)"))
        elif not TOKEN_RE.fullmatch(token):
            rep.rejected.append((label, "token inválido (use letras, números, _ ou -, até 40)"))
        elif item.get("status") is False:
            rep.rejected.append((label, "está desativado (`status: false`)"))
        elif ttype == "word" and any(t.lower() in RESERVED for t in triggers):
            rep.rejected.append((label, "usa gatilho reservado (" + ", ".join(
                t for t in triggers if t.lower() in RESERVED) + ")"))
        elif any(t.lower() in EXCLUDE_TRIGGERS for t in triggers) or any(x in code.lower() for x in EXCLUDE_CODE_CONTAINS):
            rep.rejected.append((label, "comando de teste/Gemini (fora das regras do projeto)"))
        else:
            try:
                nodes = parse(code)
                item["minperms"] = max(0, min(5, int(item.get("minperms", 0) or 0)))
            except (RecursionError, ValueError, TypeError) as e:
                rep.rejected.append((label, f"não consegui interpretar o código ({type(e).__name__})"))
                continue
            item["token"], item["filename"] = token, filename
            parsed[token] = (label, ttype, triggers, nodes)
            rep.accepted.append(item)
            if token in known_tokens:
                rep.replaced.append(label)
            if ttype in ("word", "button"):
                for t in triggers:
                    others = [f for f, tk in by_trigger.get((ttype, t.lower()), []) if tk != token]
                    if others:
                        rep.warnings.append((label, f"gatilho `{t}` também é usado por: {', '.join(others)} (os dois rodam)"))
            elif triggers[0].lower() in registry.libs and registry.lib_tokens.get(triggers[0].lower()) != token:
                rep.warnings.append((label, f"já existe uma library chamada `{triggers[0]}`; a nova vai prevalecer"))
    file_libs = {tr[0].lower() for _, ty, tr, _ in parsed.values() if ty == "library"}
    for label, _, _, nodes in parsed.values():
        missing = sorted(FUNCS_MISSING(nodes))
        if missing:
            rep.warnings.append((label, "usa funções ainda não implementadas (rodam vazias): " + ", ".join("$" + m for m in missing)))
        libs = sorted({n.args[0][0].s.strip().lower() for n in walk(nodes)
                       if isinstance(n, Call) and n.name == "includelibrary" and n.args and n.args[0]
                       and isinstance(n.args[0][0], Text)} - set(registry.libs) - file_libs)
        if libs:
            rep.warnings.append((label, "chama library que não existe: " + ", ".join(libs)))
    return rep


def FUNCS_MISSING(nodes):
    return {n.name for n in walk(nodes) if isinstance(n, Call) and n.name not in FUNCS and n.name not in BLOCKS}
