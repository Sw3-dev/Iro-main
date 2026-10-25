"""Testes do arsenal permanente: validação, gravação, recarga a quente e o comando !importar."""
import asyncio
import json
import sys
import types
from pathlib import Path

try:
    import discord  # noqa: F401
except ImportError:  # ambiente de teste sem discord.py: um stub mínimo basta para os comandos nativos
    d = types.ModuleType("discord")
    d.Embed = type("Embed", (), {"__init__": lambda s, **k: None, "add_field": lambda s, **k: None})
    d.Colour = lambda v: v
    d.File = lambda fp, name: types.SimpleNamespace(fp=fp, name=name)
    sys.modules["discord"] = d

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import natives
from ccpy import arsenal
from ccpy.loader import load_commands
from ccpy.store import MemoryStore

SAMPLES = ROOT / "tests" / "samples"


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


def cmd(**kw):
    base = {"code": "$title[Golpe]$description[ola]", "ttype": "word", "tword": "!golpe", "filename": "Golpe",
            "token": "abc12", "minperms": 0, "status": True}
    base.update(kw)
    return json.dumps(base).encode()


class FakeAtt:
    def __init__(self, name, data):
        self.filename, self.size, self._d = name, len(data), data

    async def read(self):
        return self._d


class FakeMsg:
    def __init__(self, content, author_id=1, owner_id=1, atts=()):
        self.content, self.attachments, self.raw_mentions, self.sent = content, list(atts), [], []
        self.author = types.SimpleNamespace(id=author_id)
        self.guild = types.SimpleNamespace(owner_id=owner_id)

    async def reply(self, text=None, embed=None, file=None, mention_author=False):
        self.sent.append(text if file is None else file)


class FakeBot:
    def __init__(self):
        self.base = MemoryStore()
        self.registry = load_commands(SAMPLES)

    async def reload_registry(self):
        rows = await self.base.list_arsenal()
        self.registry = load_commands(SAMPLES, extra=[r["payload"] for r in rows])


async def main():
    r = []
    reg = load_commands(SAMPLES)
    n0 = len(reg.commands)

    # ---- validação ----
    rep = arsenal.inspect(cmd(), reg)
    r += [ok(len(rep.accepted) == 1 and not rep.rejected, "comando válido é aceito"),
          ok(rep.accepted[0]["token"] == "abc12" and rep.accepted[0]["minperms"] == 0, "token e permissão preservados")]
    r.append(ok(arsenal.inspect(b"{ isso nao e json", reg).rejected[0][1].startswith("JSON inválido"), "JSON quebrado é rejeitado"))
    r.append(ok("sem código" in arsenal.inspect(cmd(code="  "), reg).rejected[0][1], "sem código é rejeitado"))
    r.append(ok("sem gatilho" in arsenal.inspect(cmd(tword=""), reg).rejected[0][1], "sem gatilho é rejeitado"))
    r.append(ok("tipo" in arsenal.inspect(cmd(ttype="slash"), reg).rejected[0][1], "tipo desconhecido é rejeitado"))
    r.append(ok("reservado" in arsenal.inspect(cmd(tword="!importar"), reg).rejected[0][1], "gatilho !importar é reservado"))
    r.append(ok("reservado" in arsenal.inspect(cmd(tword="!golpe|!IMPORTAR"), reg).rejected[0][1], "gatilho reservado (qualquer caixa) é rejeitado"))
    r.append(ok("Gemini" in arsenal.inspect(cmd(code="$geminiPrompt[oi]"), reg).rejected[0][1], "Gemini fora das regras do projeto"))
    r.append(ok("desativado" in arsenal.inspect(cmd(status=False), reg).rejected[0][1], "comando desativado é rejeitado"))
    r.append(ok("token inválido" in arsenal.inspect(cmd(token="a b!"), reg).rejected[0][1], "token com caracteres inválidos é rejeitado"))
    big = arsenal.inspect(b" " * (arsenal.MAX_BYTES + 1), reg)
    r.append(ok("maior que" in big.rejected[0][1], "arquivo grande demais é rejeitado"))
    r.append(ok(arsenal.inspect(cmd(token=""), reg).accepted[0]["token"] != "", "sem token: gera um automaticamente"))
    r.append(ok(arsenal.inspect(cmd(minperms=99), reg).accepted[0]["minperms"] == 5, "minperms limitado a 0..5"))
    deep = arsenal.inspect(cmd(code="$a[" * 5000), reg)
    r.append(ok(bool(deep.accepted) or bool(deep.rejected), "código muito aninhado não derruba o bot"))
    w = arsenal.inspect(cmd(code="$foobar[x]$title[ok]$includeLibrary[naoexiste]"), reg)
    txt = " ".join(x for _, x in w.warnings)
    r.append(ok(w.accepted and "$foobar" in txt and "naoexiste" in txt, "avisa função não implementada e library inexistente"))
    c = arsenal.inspect(cmd(tword="!status"), reg)
    r.append(ok(c.accepted and any("!status" in x and "Status" in x for _, x in c.warnings), "avisa conflito de gatilho com comando existente"))
    lst = json.dumps([json.loads(cmd(token="t1", tword="!a")), json.loads(cmd(token="t2", tword="!b", code="")), 5]).encode()
    rep = arsenal.inspect(lst, reg)
    r.append(ok(len(rep.accepted) == 1 and len(rep.rejected) == 2, "arquivo com lista: aceita os bons e rejeita os ruins"))
    real = arsenal.inspect((SAMPLES / "Gravidade-fbMZl.json").read_bytes(), reg)
    r.append(ok(len(real.accepted) == 1 and "Gravidade [fbMZl]" in real.replaced[0], "JSON real do CC (Gravidade) é aceito e marcado como atualização"))

    # ---- gravação + recarga a quente ----
    bot = FakeBot()
    await bot.base.save_arsenal(arsenal.inspect(cmd(), bot.registry).accepted, 42)
    await bot.reload_registry()
    cmds, _ = bot.registry.match_word("!golpe")
    r += [ok(len(bot.registry.commands) == n0 + 1 and cmds and cmds[0].filename == "Golpe", "comando importado fica ativo após recarregar"),
          ok([x["token"] for x in await bot.base.list_arsenal()] == ["abc12"], "aparece na listagem do arsenal")]
    await bot.base.save_arsenal(arsenal.inspect(cmd(code="$title[Novo]"), bot.registry).accepted, 42)
    await bot.reload_registry()
    cmds, _ = bot.registry.match_word("!golpe")
    r.append(ok(len(bot.registry.commands) == n0 + 1 and len(cmds) == 1, "importar o mesmo token de novo atualiza (não duplica)"))
    await bot.base.save_arsenal(arsenal.inspect(cmd(token="fbMZl", filename="Gravidade 2", tword="!zushi|!gravidade", code="$title[V2]"),
                                                bot.registry).accepted, 42)
    await bot.reload_registry()
    cmds, _ = bot.registry.match_word("!zushi")
    r.append(ok(len(cmds) == 1 and cmds[0].filename == "Gravidade 2", "token igual ao do zip: o arsenal substitui o comando do zip"))
    r.append(ok(await bot.base.delete_arsenal("abc12") and not await bot.base.delete_arsenal("abc12"), "remover do arsenal"))
    await bot.reload_registry()
    r.append(ok(not bot.registry.match_word("!golpe")[0], "removido deixa de existir após recarregar"))

    # ---- persistência em disco (MemoryStore com arquivo) ----
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "vars.json"
        s1 = MemoryStore(f)
        await s1.save_arsenal(arsenal.inspect(cmd(), reg).accepted, 1)
        s2 = MemoryStore(f)
        r.append(ok([x["token"] for x in await s2.list_arsenal()] == ["abc12"], "arsenal sobrevive a reiniciar (arquivo)"))

    # ---- comando !importar (fluxo do dono) ----
    bot = FakeBot()
    owner = lambda m: 0  # noqa: E731  (nível Discord irrelevante: dono é decidido por owner_id)
    m = FakeMsg("!importar comando", author_id=7, owner_id=99, atts=[FakeAtt("golpe.json", cmd())])
    await natives.handle(bot, m, owner)
    r.append(ok("Só o dono" in m.sent[0] and not await bot.base.list_arsenal(), "quem não é dono é barrado e nada é salvo"))
    m = FakeMsg("!importar comando", author_id=7, owner_id=99, atts=[FakeAtt("golpe.json", cmd())])
    await natives.handle(bot, m, lambda x: 5)
    r.append(ok("guardado" in m.sent[0] and bot.registry.match_word("!golpe")[0], "Command Creator (nível 5) também pode importar"))
    bot = FakeBot()
    m = FakeMsg("!importar validar", atts=[FakeAtt("golpe.json", cmd())])
    await natives.handle(bot, m, owner)
    r.append(ok("nada foi salvo" in m.sent[0] and not await bot.base.list_arsenal(), "!importar validar não grava"))
    m = FakeMsg("!importar comando", atts=[FakeAtt("golpe.json", cmd())])
    await natives.handle(bot, m, owner)
    r.append(ok("✅" in m.sent[0] and "!golpe" in m.sent[0] and bot.registry.match_word("!golpe")[0], "dono importa: salva e ativa na hora"))
    m = FakeMsg("!importar comando", atts=[FakeAtt("a.txt", b"x"), FakeAtt("b.json", cmd(tword="!importar", token="zz"))])
    await natives.handle(bot, m, owner)
    r.append(ok("só aceito arquivos" in m.sent[0] and "reservado" in m.sent[0], "rejeita .txt e gatilho reservado no mesmo envio"))
    m = FakeMsg("!importar comando")
    await natives.handle(bot, m, owner)
    r.append(ok("Anexe" in m.sent[0], "sem anexo: explica como usar"))
    m = FakeMsg("!importar listar")
    await natives.handle(bot, m, owner)
    r.append(ok("abc12" in m.sent[0], "!importar listar"))
    m = FakeMsg("!importar exportar")
    await natives.handle(bot, m, owner)
    import zipfile
    z = zipfile.ZipFile(m.sent[0].fp)
    r.append(ok(len(z.namelist()) == 1 and json.loads(z.read(z.namelist()[0]))["token"] == "abc12", "!importar exportar gera zip com o arsenal"))
    m = FakeMsg("!importar remover abc12")
    await natives.handle(bot, m, owner)
    r.append(ok("removido" in m.sent[0] and not bot.registry.match_word("!golpe")[0], "!importar remover"))
    r.append(ok("!importar" in natives.PRIORITY, "!importar tem prioridade sobre comandos do CC"))

    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
