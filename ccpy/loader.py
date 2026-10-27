"""Carrega os JSONs exportados do CC (ZIP ou pasta) e indexa triggers."""
import json
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .parser import parse

# Decisões do projeto: sem Gemini, sem comandos de teste, sem comandos em branco
EXCLUDE_TRIGGERS = {"!teste", "!idteste", "teste", "teste2", "aigemini"}
EXCLUDE_CODE_CONTAINS = ("$geminiprompt",)


@dataclass
class Command:
    filename: str
    ttype: str
    triggers: list
    nodes: list
    minperms: int = 0
    folder: str = ""
    token: str = ""
    source: str = ""


@dataclass
class Registry:
    words: list = field(default_factory=list)        # [(trigger_lower, Command)] maior trigger primeiro
    buttons: list = field(default_factory=list)      # [(matcher, Command)]
    libs: dict = field(default_factory=dict)         # nome_lower -> nodes
    lib_tokens: dict = field(default_factory=dict)   # nome_lower -> token da library
    skipped: list = field(default_factory=list)      # [(arquivo, motivo)]
    commands: list = field(default_factory=list)

    def match_word(self, content):
        """Retorna (lista de comandos, texto dos argumentos) para a primeira trigger que casar."""
        low = content.lower()
        for trig, _ in self.words:
            if low.startswith(trig) and (len(low) == len(trig) or low[len(trig)].isspace()):
                cmds = [c for t, c in self.words if t == trig]
                return cmds, content[len(trig):].strip()
        return [], ""

    def match_button(self, custom_id):
        return [c for m, c in self.buttons if m(custom_id)]

    def duplicates(self):
        seen = defaultdict(list)
        for t, c in self.words:
            seen[("word", t)].append(c.filename)
        for c in self.commands:
            if c.ttype == "button":
                for t in c.triggers:
                    seen[("button", t.lower())].append(c.filename)
        return {k: v for k, v in seen.items() if len(v) > 1}


def _button_matcher(trig):
    t = trig.strip()
    if len(t) > 2 and t.startswith("/") and t.endswith("/"):
        rx = re.compile(t[1:-1])
        return lambda cid: bool(rx.search(cid))
    return lambda cid: cid == t


def _iter_json(source):
    p = Path(source)
    if not p.exists():
        return
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if n.lower().endswith(".json"):
                    yield n, z.read(n)
    else:
        files = [p] if p.is_file() else sorted(p.rglob("*.json"))
        for f in files:
            yield str(f), f.read_bytes()


def _entries(source):
    for name, raw in _iter_json(source):
        d = json.loads(raw.decode("utf-8-sig"))
        for item in d if isinstance(d, list) else [d]:
            yield name, item


def load_commands(source=None, extra=()):
    """`source`: ZIP/pasta/arquivo exportado do CC. `extra`: itens (dicts) do arsenal permanente.

    Um item do arsenal com o mesmo `token` de um comando do zip SUBSTITUI o do zip (é assim que se atualiza um golpe).
    """
    if source and not Path(source).exists():
        raise FileNotFoundError(f"COMMANDS_PATH não encontrado: {source}")
    entries = list(_entries(source)) if source else []
    arsenal = [("arsenal", it) for it in extra]
    arsenal_tokens = {it.get("token") for _, it in arsenal if isinstance(it, dict) and it.get("token")}
    reg = Registry()
    for n, (name, item) in enumerate(entries + arsenal):
        if not isinstance(item, dict):
            reg.skipped.append((f"{name}#{n}", "item inválido"))
            continue
        if name != "arsenal" and item.get("token") in arsenal_tokens:
            reg.skipped.append((f"{item.get('filename', '?')} [{item.get('token')}]", "substituído pelo arsenal"))
            continue
        code, ttype = item.get("code", ""), item.get("ttype", "")
        label = f"{item.get('filename', '?')} [{item.get('token', '')}]"
        triggers = [t.strip() for t in str(item.get("tword", "")).split("|") if t.strip()]
        if not str(code).strip():
            reg.skipped.append((label, "vazio"))
        elif item.get("status") is False:
            reg.skipped.append((label, "desativado"))
        elif any(t.lower() in EXCLUDE_TRIGGERS for t in triggers):
            reg.skipped.append((label, "teste/gemini (decisão do projeto)"))
        elif any(x in code.lower() for x in EXCLUDE_CODE_CONTAINS):
            reg.skipped.append((label, "usa Gemini (decisão do projeto)"))
        elif ttype == "library" and triggers:
            reg.libs[triggers[0].lower()] = parse(code)
            reg.lib_tokens[triggers[0].lower()] = item.get("token", "")
        elif ttype in ("word", "button") and triggers:
            cmd = Command(item.get("filename", ""), ttype, triggers, parse(code), int(item.get("minperms", 0) or 0),
                          item.get("folder", ""), item.get("token", ""), name)
            reg.commands.append(cmd)
            if ttype == "word":
                reg.words += [(t, cmd) for t in dict.fromkeys(x.lower() for x in triggers)]
            else:
                reg.buttons += [(_button_matcher(t), cmd) for t in dict.fromkeys(triggers)]
        else:
            reg.skipped.append((label, f"ttype '{ttype}' não suportado ou sem gatilho"))
    reg.words.sort(key=lambda x: -len(x[0]))
    return reg
