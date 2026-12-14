"""Cadastro da loja: IDs, criação, edição, exclusão, permissões de compra e formulário."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import leth_shop as L
import loja_admin as A
from ccpy.store import MemoryStore

res = []


def ok(c, label):
    print(("PASS " if c else "FAIL ") + label)
    res.append(bool(c))


class Bot:
    def __init__(self):
        self.base, self.locks = MemoryStore(), {}


async def falha(coro):
    try:
        await coro
    except L.ErroLoja as e:
        return str(e)


def paginas(modo):
    return "\n".join(L.embed_loja(i, {}, modo).description for i in range(len(L.PAGINAS[modo])))


async def main():
    b = Bot()
    d = {"nome": "Kunai", "descricao": "afiada", "valor": "1.500", "categoria": "Armas Ninjas"}
    a = await A.criar(b, d, "ryo", 1)
    c = await A.criar(b, dict(d, nome="Shuriken"), "ryo", 1)
    s = await A.criar(b, dict(d, nome="Senbon"), "sryo", 1)
    ok((a, c, s) == ("900", "901", "094"), f"IDs {a} {c} {s}")
    ok(L.moeda(a) == "ryo" and L.preco(a) == 1500 and "Kunai" in paginas("ryo") and "Kunai" not in paginas("sryo"), "Ryo vai para a loja de Ryo")
    ok("Senbon" in paginas("sryo") and "Senbon" not in paginas("ryo"), "S-Ryo vai para a outra loja")
    ok(await falha(A.criar(b, d, "ryo", 1)), "nome repetido recusado")
    ok(await falha(A.criar(b, dict(d, nome="X", valor="-5"), "ryo", 1)), "valor negativo recusado")
    ok(await falha(A.criar(b, dict(d, nome="X"), None, 1)), "sem moeda recusado")
    ok(A.procurar("kunai") == ["900"] and A.procurar("900") == ["900"], "busca por nome ou ID")

    await A.editar(b, "005", dict(d, nome="Tubo Novo", valor="321", categoria="Genética"), 1)
    b.base._leth_sync = False
    await L._stock_rows(b.base)
    ok(L.nome_item("005") == "Tubo Novo" and L.preco("005") == 321, "edição de item do arquivo sobrevive à sincronização")

    b.base.data.setdefault("user", {})
    await A.excluir(b, a, 1)
    ok("Kunai" not in paginas("ryo") and A.procurar("900") == [] and L.erro_item(a, {}), "excluído some da loja")
    ok(await falha(L.transacao(b, 42, a, 1, cobrar=False)), "excluído não pode ser entregue")
    ok(L.linhas_inventario({"leth_shop_900": "1"})[0][3] == ["- 1x Kunai [ 900 ]"], "continua no inventário")
    ok(await A.criar(b, dict(d, nome="Outro"), "ryo", 1) == "902", "ID não é reaproveitado")
    await A.excluir(b, "001", 1)
    b.base._leth_sync = False
    await L._stock_rows(b.base)
    ok(L.excluido("001") and "Células Otsutsuki" not in paginas("sryo"), "excluir item do arquivo")

    novo, edicao = A.FormItem(b, 1), A.FormItem(b, 1, "005", {"nome": "Tubo", "valor": 1})
    ok(len(novo.to_dict()["components"]) == 5 and len(edicao.to_dict()["components"]) == 4, "formulário dentro do limite do Discord")


asyncio.run(main())
print(f"\n{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
