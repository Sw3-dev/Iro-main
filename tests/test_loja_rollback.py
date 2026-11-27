"""Testes do rollback da loja (leth_shop.transacao): falhas de gravação nunca podem fazer o jogador perder S-Ryo/S-Token.
Usa um banco falso em memória que falha sob demanda. `discord` é substituído por um stub (não precisa estar instalado)."""
import asyncio
import logging
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if "discord" not in sys.modules:
    try:
        import discord  # noqa: F401
    except ImportError:
        class _M(type):
            def __getattr__(cls, n):
                if n.startswith("__"):
                    raise AttributeError(n)
                return _M(n, (_Magic,), {})

        class _Magic(metaclass=_M):
            def __init__(self, *a, **k): pass
            def __call__(self, *a, **k): return a[0] if len(a) == 1 and callable(a[0]) and not k else self

        _m = types.ModuleType("discord")
        _m.__getattr__ = lambda n: _M(n, (_Magic,), {})
        sys.modules["discord"] = _m

import leth_shop as L

logging.disable(logging.CRITICAL)
IID, UID = "005", "42"


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


class FakeBase:
    """falha_*: quantas chamadas seguidas devem falhar. user: vars do jogador."""
    def __init__(self, sryo=1000, stoken=0, falha_estoque=0, falha_item=0, falha_cobranca=0, cobranca_chega=False, leitura_falha=False):
        self.user = {"sryo": str(sryo), "s-token": str(stoken)}
        self.stock = {IID: {"item_id": IID, "nome": L.nome_item(IID), "quantidade": 10, "valor": L.preco(IID),
                            "ativo": True, "vendidos": 0, "entregues": 0}}
        self.f = {"estoque": falha_estoque, "item": falha_item, "cobranca": falha_cobranca}
        self.cobranca_chega, self.leitura_falha = cobranca_chega, leitura_falha
        self._leth_sync = True
        self.logs = []

    async def stock_list(self): return {k: dict(v) for k, v in self.stock.items()}
    async def stock_upsert(self, rows): pass

    async def stock_update(self, iid, campos):
        if self.f["estoque"] > 0:
            self.f["estoque"] -= 1
            raise RuntimeError("estoque caiu")
        self.stock[iid].update(campos)

    async def load_scope(self, escopo, uid):
        self.leituras = getattr(self, "leituras", 0) + 1
        if self.leitura_falha and self.leituras > 1:        # a 1ª leitura (início da compra) funciona; a conferência pós-falha não
            raise RuntimeError("leitura caiu")
        return dict(self.user)

    async def upsert_many(self, rows):
        nomes = {r[2] for r in rows}
        if f"leth_shop_{IID}" in nomes and self.f["item"] > 0:
            self.f["item"] -= 1
            raise RuntimeError("item caiu")
        if nomes & {"sryo", "s-token"} and self.f["cobranca"] > 0:
            self.f["cobranca"] -= 1
            if self.cobranca_chega:                      # a gravação chegou ao banco, mas a resposta se perdeu
                for _, _, n, v in rows:
                    self.user[n] = v
            raise RuntimeError("cobrança caiu")
        for _, _, n, v in rows:
            self.user[n] = v

    async def add_shop_log(self, row): self.logs.append(row)


class FakeBot:
    def __init__(self, base): self.base, self.locks = base, {}


def comprar(base, qtd=1):
    total = L.preco(IID) * qtd
    return asyncio.run(L.transacao(FakeBot(base), UID, IID, qtd, pago_sryo=total))


def erra(base, qtd=1):
    try:
        comprar(base, qtd)
    except L.ErroLoja as e:
        return str(e)
    return None


def main():
    res = []
    p = L.preco(IID)

    b = FakeBase()
    r = comprar(b)
    res += [ok(r["codigo"] and b.user["sryo"] == str(1000 - p) and b.user.get(f"leth_shop_{IID}") == "1"
               and b.stock[IID]["quantidade"] == 9 and b.stock[IID]["vendidos"] == 1, "compra normal: cobra, entrega, estoque -1"),
            ok(b.user.get("leth_shop_compras") == "1" and len(b.logs) == 1, "compra normal: contadores e histórico")]

    b = FakeBase(falha_estoque=1)
    m = erra(b)
    res.append(ok(m and "Nada foi cobrado" in m and b.user["sryo"] == "1000" and b.stock[IID]["quantidade"] == 10
                  and f"leth_shop_{IID}" not in b.user, "falha no estoque: nada cobrado, nada entregue"))

    b = FakeBase(falha_item=3)
    m = erra(b)
    res.append(ok(m and "Nada foi cobrado" in m and b.user["sryo"] == "1000" and b.stock[IID]["quantidade"] == 10
                  and b.stock[IID]["vendidos"] == 0, "falha ao entregar item: estoque devolvido, nada cobrado"))

    b = FakeBase(falha_item=1)
    r = comprar(b)
    res.append(ok(r and b.user.get(f"leth_shop_{IID}") == "1" and b.user["sryo"] == str(1000 - p), "falha única na entrega: retry resolve"))

    b = FakeBase(falha_cobranca=3)
    m = erra(b)
    res.append(ok(m and "Nada foi cobrado" in m and b.user["sryo"] == "1000" and b.user.get(f"leth_shop_{IID}") in (None, "0")
                  and b.stock[IID]["quantidade"] == 10 and b.stock[IID]["vendidos"] == 0,
                  "cobrança falha de vez (saldo intacto): desfaz item e estoque"))

    b = FakeBase(falha_cobranca=1)
    r = comprar(b)
    res.append(ok(r and b.user["sryo"] == str(1000 - p), "falha única na cobrança: retry resolve, cobra 1x"))

    b = FakeBase(falha_cobranca=1, cobranca_chega=True)
    r = comprar(b)
    res.append(ok(r and b.user["sryo"] == str(1000 - p) and b.user.get(f"leth_shop_{IID}") == "1",
                  "resposta perdida mas gravou: não cobra em dobro"))

    b = FakeBase(falha_cobranca=3, leitura_falha=True)
    r = comprar(b)
    res.append(ok(r and b.user.get(f"leth_shop_{IID}") == "1" and b.user["sryo"] == "1000" and b.stock[IID]["quantidade"] == 9,
                  "cobrança incerta: jogador fica com o item (nunca perde dinheiro) e estoque coerente"))

    b = FakeBase(sryo=p - 1)
    m = erra(b)
    res.append(ok(m and "insuficiente" in m and b.stock[IID]["quantidade"] == 10, "saldo insuficiente: recusa sem tocar em nada"))

    b = FakeBase(sryo=10 * p)
    r = comprar(b, 3)
    res.append(ok(r and b.user["sryo"] == str(10 * p - 3 * p) and b.user.get(f"leth_shop_{IID}") == "3" and b.stock[IID]["quantidade"] == 7,
                  "compra de 3 unidades"))

    ok_all = all(res)
    print("\n" + ("TUDO OK" if ok_all else "HÁ FALHAS"), f"({sum(res)}/{len(res)})")
    return ok_all


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
