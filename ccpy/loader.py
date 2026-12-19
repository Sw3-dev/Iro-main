"""Carrega os JSONs exportados do CC (ZIP ou pasta) e indexa triggers."""
import json
import asyncio
import sys
import tempfile
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .parser import parse

# Decisões do projeto: sem Gemini, sem comandos de teste, sem comandos em branco
EXCLUDE_TRIGGERS = {"!teste", "!idteste", "teste", "teste2", "aigemini"}
EXCLUDE_CODE_CONTAINS = ("$geminiprompt",)
# Troca global de emoji: aplicada ao `code` de TODOS os comandos (zip e arsenal) ao carregar.
# Para trocar outro emoji, é só uma linha nova aqui. Colchetes ao redor ([:heart:]) são preservados;
# o U+FE0F invisível que o Discord às vezes coloca depois do emoji é descartado.
TROCAS = {
    "heart": "<:health:1567891366300753960>",
    "cyclone": "<:Chakra:1567818753142685716>",
    "wood": "<:substituicao:1567890117870489620>",
    "blue_circle": "<a:modo1:1567889842581274634>",
    "orange_circle": "<a:modo2:1567889836839542825>",
}
# o mesmo emoji escrito como caractere unicode (ex.: [🌀]), além do nome com dois-pontos (:cyclone:)
_UNICODE = {"heart": "\u2764", "cyclone": "\U0001f300", "wood": "\U0001fab5",
            "blue_circle": "\U0001f535", "orange_circle": "\U0001f7e0"}
_TROCA_RX = {k: re.compile(r"(\[?)(?::" + k + r":|" + re.escape(_UNICODE[k]) + r")\ufe0f?(\]?)\ufe0f?") for k in TROCAS}


def trocar_emojis(code):
    for k, rx in _TROCA_RX.items():
        code = rx.sub(lambda m, e=TROCAS[k]: m.group(1) + e + m.group(2), code)
    return code

# Token do !status. O bloco "mantimento de modo por chakra" dele foi trocado pelo check automático (ccpy/chakra_check.py,
# roda em todo gasto de chakra): o do CC usava o chakra base, ignorava modo definitivo e só rodava quando alguém usava !status.
TOKEN_STATUS = "GCEzD"
_MARCA_MODO = "// mantimento de modo por chakra"


def sem_manutencao_de_modo(code):
    """Tira do !status o trecho entre as duas marcas `// mantimento de modo por chakra` (sem as marcas, não mexe em nada)."""
    a = code.find(_MARCA_MODO)
    b = code.find(_MARCA_MODO, a + 1) if a >= 0 else -1
    return code if b < 0 else code[:a] + code[b + len(_MARCA_MODO):]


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


def _prefer_arsenal(cmds):
    """Mesmo gatilho no zip e no arsenal: roda só o do arsenal (o do zip é a versão antiga, mesmo com token diferente)."""
    ars = [c for c in cmds if c.source == "arsenal"]
    return ars or cmds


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
                cmds = _prefer_arsenal([c for t, c in self.words if t == trig])
                return cmds, content[len(trig):].strip()
        return [], ""

    def match_button(self, custom_id):
        return _prefer_arsenal([c for m, c in self.buttons if m(custom_id)])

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
        if isinstance(code, str):
            code = trocar_emojis(code)
            if item.get("token") == TOKEN_STATUS and name != "arsenal":
                code = sem_manutencao_de_modo(code)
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
