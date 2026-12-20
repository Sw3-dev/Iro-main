"""!ajuda paginado: índice, seções, busca por comando/descrição/seção e limite de tamanho do embed."""
import asyncio, sys, types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import natives as N

res = []
def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))

def tamanho(e):
    return len(e.description or "") + sum(len(f.value) for f in e.fields)

v = N.AjudaView(1)
t("índice paginado", len(v._paginas()) >= 2 and "📖" in v.embed().title)
ok = True
for k, (_, _, _, itens) in N.AJUDA_SECOES.items():
    v.abrir(k)
    for p in range(len(v._paginas() or [0])):
        v.pag = p
        ok = ok and tamanho(v.embed()) < 4096
t("todas as seções cabem no embed, página a página", ok)
v.abrir("timer")
t("termo que é apelido abre a seção", v.chave == "batalha" and not v.termo)
v.abrir("rst")
t("busca por comando acha o !rs", v.termo == "rst" and any("`!rs`" in l for l in v.buscar("rst")))
t("busca ignora acento/caixa e acha pela descrição", N.AjudaView.buscar("HÁBITO") == [] and any("Chakra" in l for l in N.AjudaView.buscar("CHAKRA")))
t("busca sem resultado é vazia", N.AjudaView.buscar("zzzzqq") == [] and N.AjudaView.buscar("!!") == [])
v.abrir()
t("abrir() sem termo volta ao índice", v.chave is None and not v.termo)

sent = []
async def reply(*a, **k): sent.append({**k, "texto": a[0] if a else None})
m = types.SimpleNamespace(author=types.SimpleNamespace(id=1), reply=reply)
asyncio.run(N._ajuda(m, ["zzzzqq"]))
t("termo sem resultado: só avisa, sem view", "view" not in sent[-1] and "Nada encontrado" in sent[-1]["texto"])
asyncio.run(N._ajuda(m, []))
t("!ajuda sem argumento manda o índice com view", sent[-1]["view"] is not None and sent[-1]["embed"].title == "📖 Ajuda do bot")
print(f"{sum(res)}/{len(res)} passaram")
