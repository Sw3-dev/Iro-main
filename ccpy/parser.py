"""Parser do dialeto do CC bot: texto + $funcao[arg;arg] + blocos $if/$elseIf/$else/$endIf."""
import re
from dataclasses import dataclass

BLOCKS = {"function": "endfunction", "foreach": "endforeach", "arraymap": "endarraymap"}
IDENT = re.compile(r"[^\W\d]\w*", re.UNICODE)  # aceita acentos (hpmáximo, mençao)


@dataclass
class Text:
    s: str


@dataclass
class Call:
    name: str          # minúsculo
    args: list         # list[list[Node]]
    raw: str = ""
    body: list | None = None   # $function/$forEach/$arrayMap: corpo ({ ... } ou até $endFunction/$endForEach/$endArrayMap)


@dataclass
class Bare:
    name: str          # $nome sem colchetes (minúsculo)
    raw: str = ""


@dataclass
class If:
    branches: list     # [(cond_nodes, body_nodes), ...]
    else_body: list | None = None


def strip_comments(code):
    """// até o fim da linha (exceto '://' de URLs) e /* ... */ (inclusive dentro de funções)."""
    out, i, n = [], 0, len(code)
    while i < n:
        c = code[i]
        if c == "/" and i + 1 < n:
            if code[i + 1] == "*":
                j = code.find("*/", i + 2)
                i = n if j == -1 else j + 2
                continue
            if code[i + 1] == "/" and not (i > 0 and code[i - 1] == ":"):
                j = code.find("\n", i)
                i = n if j == -1 else j
                continue
        out.append(c)
        i += 1
    return "".join(out)


class _Parser:
    def __init__(self, s):
        self.s, self.i = s, 0

    def seq(self, in_args):
        s, n = self.s, len(self.s)
        nodes, buf, depth = [], [], 0

        def flush():
            if buf:
                nodes.append(Text("".join(buf)))
                buf.clear()

        while self.i < n:
            c = s[self.i]
            if c == "\\" and self.i + 1 < n and s[self.i + 1] in ";[]$\\{}":
                buf.append(s[self.i + 1])
                self.i += 2
                continue
            if c == "$":
                m = IDENT.match(s, self.i + 1)
                if m:
                    flush()
                    raw, j = m.group(0), m.end()
                    if j < n and s[j] == "[":
                        self.i = j + 1
                        call = Call(raw.lower(), self.args(), raw)
                        if call.name in BLOCKS:
                            self.brace_body(call)
                        nodes.append(call)
                    else:
                        self.i = j
                        nodes.append(Bare(raw.lower(), raw))
                    continue
                buf.append("$")
                self.i += 1
                continue
            if in_args:
                if c == "[":
                    depth += 1
                elif c == "]":
                    if depth == 0:
                        break
                    depth -= 1
                elif c == ";" and depth == 0:
                    break
            buf.append(c)
            self.i += 1
        flush()
        return nodes

    def brace_body(self, call):
        """`$function[...]{ corpo }`: corpo entre chaves (aceita \\{ \\} e chaves balanceadas; sem fecha = até o fim)."""
        s, n = self.s, len(self.s)
        j = self.i
        while j < n and s[j] in " \t\r\n":
            j += 1
        if j >= n or s[j] != "{":
            return
        k, depth = j + 1, 1
        while k < n and depth:
            ch = s[k]
            if ch == "\\":
                k += 2
                continue
            depth += (ch == "{") - (ch == "}")
            k += 1
        end = k - 1 if depth == 0 else n
        call.body = build_blocks(_Parser(s[j + 1:end]).seq(False))
        self.i = min(k, n)

    def args(self):
        args = []
        while True:
            args.append(self.seq(True))
            if self.i >= len(self.s):
                break
            c = self.s[self.i]
            self.i += 1
            if c == "]":
                break
        return args


def _kind(n):
    if isinstance(n, Call) and n.name in ("if", "elseif"):
        return n.name
    if isinstance(n, Bare) and n.name in ("else", "endif", "endelseif", "endfunction", "endforeach", "endarraymap"):
        return n.name
    return None


def _cond(call):
    return call.args[0] if len(call.args) == 1 else sum(
        ([Text(";")] + a if k else a for k, a in enumerate(call.args)), [])


def _build(nodes, i, stop):
    out = []
    while i < len(nodes):
        n = nodes[i]
        k = _kind(n)
        if k in stop:
            return out, i
        if k == "if":
            cond = _cond(n)
            i += 1
            body, i = _build(nodes, i, ("elseif", "else", "endif"))
            branches, else_body = [(build_blocks(cond), body)], None
            while i < len(nodes):
                j = i  # pula espaços entre $endelseif e $else/$elseIf/$endIf
                while j < len(nodes) and isinstance(nodes[j], Text) and not nodes[j].s.strip():
                    j += 1
                if j < len(nodes) and _kind(nodes[j]) in ("elseif", "else", "endif"):
                    i = j
                k2 = _kind(nodes[i])
                if k2 == "elseif":
                    c2 = _cond(nodes[i])
                    i += 1
                    b2, i = _build(nodes, i, ("endelseif", "elseif", "else", "endif"))
                    if i < len(nodes) and _kind(nodes[i]) == "endelseif":
                        i += 1
                    branches.append((build_blocks(c2), b2))
                elif k2 == "else":
                    i += 1
                    else_body, i = _build(nodes, i, ("endif",))
                elif k2 == "endif":
                    i += 1
                    break
                else:
                    break
            out.append(If(branches, else_body))
            continue
        if k:  # else/elseif/endif/endelseif soltos
            i += 1
            continue
        if isinstance(n, Call):
            n.args = [build_blocks(a) for a in n.args]
            if n.name in BLOCKS and n.body is None:     # forma `$function[..] ... $endFunction`
                n.body, i = _build(nodes, i + 1, (BLOCKS[n.name],))
                out.append(n)
                i += 1 if i < len(nodes) else 0
                continue
        out.append(n)
        i += 1
    return out, i


def build_blocks(nodes):
    return _build(nodes, 0, ())[0]


def parse(code):
    return build_blocks(_Parser(strip_comments(code)).seq(False))


def walk(nodes):
    """Itera todos os Call/Bare (inclusive dentro de args e blocos)."""
    for n in nodes:
        if isinstance(n, (Call, Bare)):
            yield n
            if isinstance(n, Call):
                for a in n.args:
                    yield from walk(a)
                if n.body:
                    yield from walk(n.body)
        elif isinstance(n, If):
            for c, b in n.branches:
                yield from walk(c)
                yield from walk(b)
            if n.else_body:
                yield from walk(n.else_body)
