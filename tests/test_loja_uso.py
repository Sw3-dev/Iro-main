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

    f1 = A.FormAvancado1(b, 1, ultimo="999999")
    f2 = A.FormAvancado2(b, 1, ultimo="999999")
    f3 = A.FormAvancado1(b, 1, "950", {**A.dados_basicos("950"), **A.dados_avancados("950")}, ultimo="999999")

    def rotulos(f):
        for c in f.to_dict()["components"]:
            yield c["label"] if c["type"] == 18 else c["components"][0]["label"], c.get("description") or ""
    ok(all(len(f.to_dict()["components"]) == 5 for f in (f1, f2, f3))
       and all(len(r) <= 45 and len(dsc) <= 100 for f in (f1, f2, f3) for r, dsc in rotulos(f)),
       "formulários dentro dos limites do Discord")
    props = ["ID do item", "Quantidade de usos", "Requisitos", "Disponibilidade na loja", "Imagem / thumbnail (URL)"]
    ok([r for r, _ in rotulos(f1)] == props and [r for r, _ in rotulos(f3)] == props,
       "avançado mostra só as propriedades avançadas (sem nome, descrição, valor, categoria)")
    ok("Nome" in dict(rotulos(f2)) and "Estoque inicial" in dict(rotulos(f2)), "2ª etapa da criação pede os dados do item")
    ajudas = dict(rotulos(f1))
    ok("999999" in ajudas["ID do item"] and "Infinito" in ajudas["Quantidade de usos"]
       and "identifica" in ajudas["Requisitos"] and "Infinito" in ajudas["Disponibilidade na loja"]
       and ajudas["Imagem / thumbnail (URL)"] and "manter" in dict(rotulos(f3))["Disponibilidade na loja"],
       "cada propriedade explicada no formulário avançado")

    class Resp:
        async def defer(self, **kw): pass
    seguidas = []
    inter = NS(guild=None, response=Resp(), followup=NS(send=lambda *a, **kw: seguidas.append(a) or asyncio.sleep(0)))
    antes = (L.nome_item("950"), L.preco("950"), L.categoria_atual("950"))
    f3.dados.update(usos="7", requisitos="nada", prazo="manter", id="950")
    await A._salvar_avancado(f3, inter)
    ok(L.usos_de("950") == 7 and not L.ESTOQUE["950"].get("requisitos")
       and (L.nome_item("950"), L.preco("950"), L.categoria_atual("950")) == antes and "✅" in str(seguidas),
       "edição avançada muda só as propriedades e mantém nome/valor/categoria")
    ok(A.ler_requisitos("nada") == "" and A.ler_requisitos("Nenhum") == ""
       and A.ler_requisitos("123456789012345678") == "cargo:123456789012345678"
       and A.ler_usos("Infinito") == 0 and A.ler_prazo("Infinito") is None, "nada / Infinito aceitos")
    guild = NS(get_role=lambda r: NS(id=r) if r == 111111111111111111 else None)
    ok(A.cargos_inexistentes(guild, "level:5,cargo:111111111111111111,cargo:222222222222222222") == ["222222222222222222"]
       and A.cargos_inexistentes(None, "cargo:222222222222222222") == [], "cargo inexistente detectado")
    ok(A.descrever_requisitos("level:5,cargo:111111111111111111") == "Level 5 + cargo <@&111111111111111111>"
       and "**Usos:** 7" in A.resumo_avancado("950") and "até <t:946684800:f>" in A.resumo_avancado("950"),
       "resumo do que o bot entendeu")


asyncio.run(main())
print(f"\n{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
