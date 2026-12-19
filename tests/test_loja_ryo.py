"""Loja de Ryo: itens do Supabase, moeda Ryo, estoque infinito (80-99), conversão S-Ryo -> Ryo, recarga e inventário por categoria."""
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
UID = "42"
res = []


def ok(c, label):
    print(("PASS " if c else "FAIL ") + label)
    res.append(bool(c))


class Base:
    def __init__(self):
        self.user = {"sryo": "10", "s-token": "0", "ryo": "0"}
        self.stock = {}
        self.logs = []
        self.falha_upsert = 0
        self._leth_sync = False

    async def stock_list(self): return {k: dict(v) for k, v in self.stock.items()}
    async def stock_upsert(self, rows):
        for r in rows: self.stock.setdefault(r["item_id"], {}).update(r)
    async def stock_update(self, iid, f): self.stock[iid].update(f)
    async def load_scope(self, e, uid): return dict(self.user) if e == "user" else {}

    async def upsert_many(self, rows):
        if self.falha_upsert > 0:
            self.falha_upsert -= 1
            raise RuntimeError("caiu")
        for _, _, n, v in rows: self.user[n] = v

    async def add_shop_log(self, row): self.logs.append(row)


class Bot:
    def __init__(self, base): self.base, self.locks = base, {}


def run(c): return asyncio.run(c)


b = Base()
bot = Bot(b)
run(L._stock_rows(b))      # 1ª leitura: copia o leth_stock.py para a tabela
ok("050" in b.stock and "093" in b.stock, "sync: itens do leth_stock.py copiados para a tabela")
n0 = len(L.ESTOQUE)

# item novo criado direto no Supabase (loja de S-Ryo, categoria existente) + item da Loja de Ryo
b.stock["101"] = {"item_id": "101", "nome": "Kunai", "quantidade": 5, "valor": 50, "ativo": True, "moeda": "ryo", "categoria": "🗡️ Armas"}
b.stock["102"] = {"item_id": "102", "nome": "Estilo Novo", "quantidade": 3, "valor": 300, "ativo": True, "moeda": "sryo", "categoria": "Taijutsu"}
b.stock["103"] = {"item_id": "103", "nome": "Sem categoria", "quantidade": 2, "valor": 10, "ativo": True, "moeda": "sryo", "categoria": None}
run(L._stock_rows(b))
ok("101" in L.ESTOQUE and L.moeda("101") == "ryo" and L.preco("101") == 50, "item novo no Supabase aparece sozinho (Loja de Ryo)")
txt_r = L._texto(L.PAGINAS["ryo"][0], {"101": "5"} and L._vars_de(b.stock))
ok("Kunai" in txt_r and "[ 🗡️ ] Armas" in txt_r and "`101`" in txt_r, "Loja de Ryo lista o item na categoria do Supabase")
txt_s = "\n".join(L._texto(p, L._vars_de(b.stock)) for p in L.PAGINAS["sryo"])
ok("Estilo Novo" in txt_s and "Sem categoria" in txt_s and "Kunai" not in txt_s, "item novo de S-Ryo entra na loja de S-Ryo; o de Ryo não")
i_tj = next(i for i, d in L.DIVISOES.items() if d[2] == "Taijutsu")
ok(L.DIVISOES["102"][2] == "Taijutsu", "categoria 'Taijutsu' casa com a divisão existente")

# apagar do Supabase remove do catálogo; moeda ryo em item do arquivo
del b.stock["103"]
run(L._stock_rows(b))
ok("103" not in L.ESTOQUE, "item apagado do Supabase some da loja")
b.stock["088"]["moeda"] = "ryo"; b.stock["088"]["categoria"] = "🆙 Upgrades"
run(L._stock_rows(b))
ok(L.moeda("088") == "ryo" and "088" not in "\n".join(L._texto(p, {}) for p in L.PAGINAS["sryo"]), "item do arquivo com moeda=ryo vai para a Loja de Ryo")
b.stock["088"]["moeda"] = "sryo"; run(L._stock_rows(b))
ok(L.moeda("088") == "sryo", "voltando a moeda para sryo ele volta")


# ---- categorias: coluna vazia é preenchida; a do Supabase (site) vale também para item do arquivo; colunas alternativas
cat_arq = {i: L._cat_label(n) for n, ids in L._ler_categorias() for i in ids if i in L._BASE}
b2 = Base()
b2.stock = {"050": {"item_id": "050", "nome": "Ryūsoken", "quantidade": 99, "valor": 450, "ativo": True, "categoria": "🧬 Genética"},     # site já definiu
            "021": {"item_id": "021", "nome": "Yomi no ken", "quantidade": 99, "valor": 500, "ativo": True, "categoria": None, "category": "🧬 Genética"}}
run(L._stock_rows(b2))
ok(b2.stock["050"]["categoria"] == "🧬 Genética", "sync não sobrescreve a categoria que o site já definiu")
ok(b2.stock["021"]["categoria"] is None, "sync não preenche se existe categoria em coluna alternativa")
vazios = [i for i in cat_arq if i not in ("050", "021") and not b2.stock[i].get("categoria")]
ok(b2.stock.get("101") is None, "item que não é do arquivo não ganha categoria do arquivo")
ok(not vazios, f"sync preenche a coluna categoria dos itens do arquivo ({len(cat_arq)} itens)")
ok(all(b2.stock[i]["categoria"] == cat_arq[i] for i in cat_arq if i not in ("050", "021")), "o valor gravado é emoji + nome da categoria do leth_stock.py")
ok(L.DIVISOES["050"][2] == "Genética" and L.DIVISOES["021"][2] == "Genética", "categoria do Supabase move item do arquivo para a divisão indicada (inclusive via coluna alternativa)")
txt_g = "\n".join(L._texto(p_, L._vars_de(b2.stock)) for p_ in L.PAGINAS["sryo"])
ok(txt_g.count("`050`") == 1 and txt_g.count("`021`") == 1, "item movido aparece uma vez só (não duplica)")
b2.stock["050"]["categoria"] = None; b2.stock["021"]["category"] = None; b2._leth_sync = False
run(L._stock_rows(b2))
ok(L.DIVISOES["050"][2] == "Taijutsu" and b2.stock["050"]["categoria"] == cat_arq["050"], "categoria apagada: volta (e é regravada) com a do arquivo")
run(L._stock_rows(b))      # restaura o catálogo para os testes seguintes

# modo errado
ok("Loja de Ryo" in (L.erro_item("101", {}, "sryo") or "") and L.erro_item("101", L._vars_de(b.stock), "ryo") is None, "ID da outra loja é recusado com aviso para Trocar")

# compra em Ryo
b.user["ryo"] = "120"
r = run(L.transacao(bot, UID, "101", 2, pago_ryo=100))
ok(b.user["ryo"] == "20" and b.user["leth_shop_101"] == "2" and b.stock["101"]["quantidade"] == 3 and b.user["sryo"] == "10"
   and r["pago_ryo"] == 100 and r["saldo_ryo"] == 20, "compra na Loja de Ryo: cobra só Ryo, entrega, baixa estoque")
ok(any(x.get("obs", "").startswith("moeda=ryo") for x in b.logs), "histórico marca a compra em Ryo")


def erro(**kw):
    try:
        run(L.transacao(bot, UID, kw.pop("iid"), kw.pop("qtd", 1), **kw)); return None
    except L.ErroLoja as e:
        return str(e)


ok("só é vendido em **Ryo**" in (erro(iid="101", pago_sryo=50) or ""), "item de Ryo não aceita S-Ryo")
ok("não é vendido em Ryo" in (erro(iid="005", pago_ryo=200) or ""), "item de S-Ryo não aceita Ryo")
ok("Ryo insuficiente" in (erro(iid="101", qtd=3, pago_ryo=150) or ""), "Ryo insuficiente é recusado")

# infinito 80-99
b.stock["005"]["quantidade"] = 99
b.user["sryo"] = "1000"
p = L.preco("005")
r = run(L.transacao(bot, UID, "005", 3, pago_sryo=p * 3))
ok(b.stock["005"]["quantidade"] == 99 and not r["esgotou"], "estoque 99 (infinito) não baixa ao comprar")
ok("∞" in "\n".join(L.cartao("005", L._vars_de(b.stock))) and L._inf(80) and L._inf(99) and not L._inf(79) and not L._inf(100), "texto ∞ e limites 80..99")
b.stock["005"]["quantidade"] = 10
r = run(L.transacao(bot, UID, "005", 1, pago_sryo=p))
ok(b.stock["005"]["quantidade"] == 9, "estoque comum continua baixando")
b.stock["005"]["quantidade"] = 85; b.user["sryo"] = "100000"
ok(run(L.transacao(bot, UID, "005", 50, pago_sryo=p * 50)) and b.stock["005"]["quantidade"] == 85, "compra maior que 80 em item infinito é permitida")

# conversão
b.user.update({"sryo": "10", "ryo": "5"})
g, ganho, sr, ry = run(L.converter(bot, UID, 3))
ok(b.user["sryo"] == "7" and b.user["ryo"] == "305" and ganho == 300, "converter 3 S-Ryo -> +300 Ryo")
run(L.converter(bot, UID, None))
ok(b.user["sryo"] == "0" and b.user["ryo"] == "1005", "converter tudo")
for qtd in (1, 0, -2):
    try:
        run(L.converter(bot, UID, qtd)); e = None
    except L.ErroLoja as x:
        e = str(x)
    ok(e and b.user["ryo"] == "1005", f"conversão inválida/sem saldo ({qtd}) não altera nada")
b.user["sryo"] = "4"; b.falha_upsert = 3
try:
    run(L.converter(bot, UID, 2)); e = None
except L.ErroLoja as x:
    e = str(x)
ok(e and "Nada foi alterado" in e and b.user["sryo"] == "4" and b.user["ryo"] == "1005", "falha na gravação: nada alterado")
ok(L._valor("2,5") == 2.5 and L._valor("abc") is None and L._valor("-1") is None, "parse do valor")

# inventário por categoria
b.user = {"leth_shop_050": "1", "leth_shop_006": "2", "leth_shop_101": "4", "leth_shop_005": "0", "sryo": "9"}
emb = L.embeds_inventario(UID, b.user)
desc = " ".join(str(getattr(e, "description", "")) for e in emb)
lin = L.linhas_inventario(b.user)
nomes = [(e, n) for _, e, n, _ in lin]
ok(("🥋", "Taijutsu") in nomes and ("🥋", "Espada") in nomes and ("🗡️", "Armas") in nomes, f"inventário agrupa por divisão da loja: {nomes}")
tj = next(ls for _, e, n, ls in lin if n == "Taijutsu")
ok(tj == ["- 1x Ryūsoken [ 050 ]"], f"formato da linha: {tj}")
ok(not any("005" in ln for _, _, _, ls in lin for ln in ls), "item com 0 não aparece")
ok(L.embeds_inventario(UID, {}) and True, "inventário vazio não quebra")
p50, p6 = L.preco("050"), L.preco("006")
us2 = {"leth_shop_050": "1", "leth_shop_006": "2", "leth_shop_005": "0", "sryo": "99999"}
sr, ry = L.valor_inventario(us2)
ok(sr == p50 + 2 * p6 and ry == 0, f"valor do inventário = soma preço x qtd ({sr} = {p50} + 2x{p6}); saldo da carteira não entra")
us3 = dict(us2, leth_shop_101="3")
sr3, ry3 = L.valor_inventario(us3)
ok(sr3 == sr and ry3 == 3 * L.preco("101"), "item da Loja de Ryo soma à parte, em Ryo")
ok("Valor do inventário" in L.bloco_valor(us2) and "Ryo (itens" not in L.bloco_valor(us2) and "Ryo (itens" in L.bloco_valor(us3), "bloco só mostra linha de Ryo quando há item de Ryo")
ok(L.valor_inventario({}) == (0, 0) and len(L.embeds_inventario(UID, us3)) >= 1 and len(L.embeds_inventario(UID, {})) >= 1, "vazio e embeds não quebram")

# filtro por loja e carteira
so_r = "\n".join(e.description for e in L.embeds_inventario(UID, us3, "ryo"))
so_s = "\n".join(e.description for e in L.embeds_inventario(UID, us3, "sryo"))
ok("[ 101 ]" in so_r and "[ 050 ]" not in so_r and "[ 050 ]" in so_s and "[ 101 ]" not in so_s, "filtro mostra só os itens da loja escolhida")
ok(L.valor_inventario(us3, "ryo") == (0, ry3) and L.valor_inventario(us3, "sryo") == (sr3, 0), "valor segue o filtro")
cart = L.bloco_valor(dict(us3, **{"s-token": "7", "ryo": "1500"}))
ok("Carteira" in cart and "**99.999** S-Ryo" in cart and "**7** S-Token" in cart and "**1.500** Ryo" in cart, "carteira mostra S-Ryo, S-Token e Ryo")

# emoji de Ryo por jogador (cache, sem leitura extra)
ok(L.lembrar_pref("777", {}) == L.EMOJI_RYO["ryoj"] and L.lembrar_pref("778", {"emoji_ryo": "ryo"}) == L.EMOJI_RYO["ryo"]
   and L.emo_ryo("778") == L.EMOJI_RYO["ryo"] and L.emo_ryo("sem-cache") == L.EMOJI_RYO["ryoj"], "emoji de Ryo segue a escolha do jogador")
ok(L.EMOJI_RYO["ryo"] in L._texto(L.PAGINAS["ryo"][0], {}, L.emo_ryo("778")), "a loja usa o emoji do jogador")
ok(all(len(L._texto(p_, {})) < 4096 for k in L.PAGINAS for p_ in L.PAGINAS[k]), "toda página da loja cabe no embed")

print(f"\n{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
