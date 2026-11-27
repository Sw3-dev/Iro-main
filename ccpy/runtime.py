"""Interpretador: executa os nós do parser com variáveis temporárias, store e adaptador de ambiente."""
import time
from dataclasses import dataclass, field

from .funcs import FUNCS, ZERO
from .funcs_extra import BLOCKS, call_user
from .parser import Bare, Call, If, Text
from .util import Stop, eval_expr, fmt
from .curl import text_to_spec


@dataclass
class RunResult:
    content: str = ""
    embed: dict = field(default_factory=dict)
    buttons: list = field(default_factory=list)
    stop: dict | None = None            # spec da mensagem de $stop/$onlyIf (descarta embed/botões)
    unsupported: set = field(default_factory=set)
    missing_libs: set = field(default_factory=set)
    delete_in: float | None = None      # $deleteIn: apagar a resposta do bot após N segundos
    edits: list = field(default_factory=list)   # $editIn: [(segundos, texto)]
    sent: list = field(default_factory=list)    # ids enviados por $sendMessage/$channelSendMessage
    files: list = field(default_factory=list)   # [(nome, bytes)] gerados por $imageOutput


class Run:
    def __init__(self, env, store, libs=None, cmd_key="", cmd_token=""):
        self.env, self.store, self.libs, self.cmd_key = env, store, libs or {}, cmd_key
        self.cmd_token = cmd_token         # token do comando (identifica o Reset Status para os limites de raça)
        self.tz, self.arrays, self.delete_in, self.edits, self.sent, self.last_sent = None, {}, None, [], [], ""
        self.canvas, self.files = None, []
        self.userfuncs, self.obj, self.depth = {}, {}, 0
        self.temp, self.embed, self.buttons = {}, {}, []
        self.unsupported, self.missing_libs = set(), set()
        self._t0 = time.perf_counter()

    def elapsed_ms(self):
        return int((time.perf_counter() - self._t0) * 1000)

    async def eval(self, nodes):
        out = []
        for n in nodes:
            if isinstance(n, Text):
                out.append(n.s)
            elif isinstance(n, Call):
                out.append(await self._call(n))
            elif isinstance(n, Bare):
                out.append(await self._bare(n))
            elif isinstance(n, If):
                out.append(await self._if(n))
        return "".join(out)

    async def _if(self, n):
        for cond, body in n.branches:
            if eval_expr(await self.eval(cond)):
                return await self.eval(body)
        return await self.eval(n.else_body) if n.else_body is not None else ""

    async def _call(self, n):
        if n.name in BLOCKS and (n.body is not None or n.name not in FUNCS):
            args = [await self.eval(a) for a in n.args]
            return fmt(await BLOCKS[n.name](self, args, n.body or []))
        f = FUNCS.get(n.name)
        if f is None and n.name in self.userfuncs:
            args = [await self.eval(a) for a in n.args]
            return await call_user(self, n.name, args)
        if f is None:
            self.unsupported.add(n.name)
            return ""
        args = [await self.eval(a) for a in n.args]
        r = await f(self, args)
        return "" if r is None else fmt(r)

    async def _bare(self, n):
        if n.name in self.temp:
            return self.temp[n.name]
        if n.name in ZERO:
            return fmt(await FUNCS[n.name](self, []))
        if n.name in self.userfuncs:
            return await call_user(self, n.name, [])
        if n.name in FUNCS:      # ex.: `$setuservar` solto, sem colchetes: ignora
            return ""
        return "$" + n.raw

    async def execute(self, nodes):
        stop, content = None, ""
        try:
            content = await self.eval(nodes)
        except Stop as s:
            stop = text_to_spec(s.message)
        finally:
            await self.store.flush()
        if stop is not None:
            return RunResult(stop=stop, unsupported=self.unsupported, missing_libs=self.missing_libs, sent=self.sent)
        embed = {k: v for k, v in self.embed.items() if v not in ("", None)}
        return RunResult(content.strip(), embed, self.buttons, None, self.unsupported, self.missing_libs,
                         self.delete_in, self.edits, self.sent, self.files)
