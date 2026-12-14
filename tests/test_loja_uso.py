"""Formulário avançado, troca de ID, requisitos, prazo, vitrine, !iteminfo e $gastaritem."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import leth_shop as L
import loja_admin as A
import loja_uso as U
import bot as B
from ccpy.loader import load_commands
from ccpy.store import MemoryStore

res = []


def ok(c, label):
    print(("PASS " if c else "FAIL ") + label)
    res.append(bool(c))


async def falha(coro):
    try:
        await coro
    except L.ErroLoja as e:
        return str(e)


class Msg:
    def __init__(self):
        self.edits, self.id = [], 7

    async def edit(self, **kw):
        self.edits.append(kw)
        return self


class Canal:
    id = 5

    def __init__(self):
        self.enviadas = []

    async def send(self, content=None, **kw):
        self.enviadas.append((content, kw))
        return Msg()


class Bot:
    run_command = B.IroBot.run_command if hasattr(B, "IroBot") else None

    def __init__(self):
        self.base, self.locks = MemoryStore(), {}
        self.registry = NS(libs={})


async def main():
    classe = next(v for v in vars(B).values() if isinstance(v, type) and "run_command" in vars(v))
    Bot.run_command = classe.run_command
    b = Bot()
    d = {"nome": "Pílula", "descricao": "restaura", "valor": "100", "categoria": "Consumíveis",
         "usos": "3", "requisitos": "level 5, 123456789012345678", "prazo": "infinito",
         "imagem": "https://exemplo.com/a.png", "id": "", "estoque": "10"}
    i = await A.criar(b, d, "ryo", 1, avancado=True)
    ok(i == "900" and L.usos_de(i) == 3 and L.ESTOQUE[i]["quantidade"] == 10, "criação avançada")
    ok(A.ler_requisitos("level 5, <@&123456789012345678>") == "level:5,cargo:123456789012345678"
       and A.ler_requisitos("10") == "level:10", "requisitos identificados")
    ok(await falha(A.criar(b, dict(d, nome="X", id="900"), "ryo", 1, avancado=True)), "ID duplicado recusado")
    faltam = await L.faltam_requisitos(b, 42, i, NS(roles=[]))
    ok(len(faltam) == 2, f"requisitos cobrados {faltam}")
    b.base.data[("user", "42")] = {"ryo": "1000"}
    ok("Requisitos" in (await falha(L.transacao(b, 42, i, 1, pago_ryo=100)) or ""), "compra bloqueada")

    info = U.embed_info(i)
    ok(info.thumbnail.url == d["imagem"] and not info.image.url, "imagem só na thumbnail")
    vitrine = L.embed_loja(0, {}, "ryo").description
    ok("restaura" in vitrine and "Pílula" in vitrine, "vitrine com descrição")

    me = b.base.data[("user", "42")]
    me.update({"leth_shop_900": "2", "chakra": "1000"})
    codigo = ("$gastaritem[900]$onlyIf[$getuservar[chakra]>=$multi[150;$qtdgasta];sem chakra]"
              "$setuservar[chakra;$sub[$getuservar[chakra];$multi[150;$qtdgasta]]]Gastou $multi[150;$qtdgasta]")
    cmd = load_commands(None, extra=[{"token": "t1", "ttype": "word", "tword": "!pilula", "code": codigo}]).commands[0]
    ok(U.exigencia(cmd) == ("900", None), "comando reconhecido")
    canal = Canal()

    def env():
        autor = NS(id=42)
        return B.DiscordEnv(b, NS(id=1), canal, autor, "", 9, [])

    await b.run_command(cmd, env())
    ok(me["chakra"] == "1000" and me["leth_shop_900"] == "2" and len(canal.enviadas) == 1, "antes de confirmar nada muda")

    async def usar(q):
        view = U.ConfirmaGasto(b, cmd, env(), "900", None)
        view.message = Msg()
        await view.executar(q)
        return view.message

    msg = await usar(4)
    ok((me["leth_shop_900"], me["leth_uses_900"], me["chakra"]) == ("1", "1", "400"), f"gasta usos e recalcula {me}")
    ok("600" in str(msg.edits[-1]), "edita a mensagem com o resultado")
    ok(await falha(usar(3)), "mais que o disponível")
    me["chakra"] = "0"
    await usar(2)
    ok((me["leth_shop_900"], me["leth_uses_900"]) == ("1", "1"), "comando parado devolve o item")

    await A.editar(b, "900", dict(d, id="950", prazo="manter"), 1, avancado=True)
    ok("950" in L.ESTOQUE and "900" not in L.ESTOQUE and me.get("leth_shop_950") == "1"
       and me.get("leth_uses_950") == "1" and L.ESTOQUE["950"]["quantidade"] == 10, "troca de ID leva o inventário")
    b.base.stock["950"]["disponivel_ate"] = "2000-01-01T00:00:00+00:00"
    await L._stock_rows(b.base)
    ok("Pílula" not in L.embed_loja(0, {}, "ryo").description and L.erro_item("950", {})
       and L.linhas_inventario(me), "expirado sai da vitrine e fica no inventário")

    f1, f2 = A.FormAvancado1(b, 1), A.FormAvancado2(b, 1)
    ok(len(f1.to_dict()["components"]) == 5 and len(f2.to_dict()["components"]) == 5
       and all(len(c["components"][0]["label"]) <= 45 for f in (f1, f2) for c in f.to_dict()["components"]),
       "formulários dentro dos limites do Discord")


asyncio.run(main())
print(f"\n{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
