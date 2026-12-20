"""Operações de status (statusop.py): adicionar/subtrair/setar × HP/Chakra/Defesa, defesa e semdefesa, % atual/max,
delegação ao CC (minion e mecânicas especiais), registro por execução, botão Detalhes (autorização, sem recalcular),
personalização por modo e integração com ExecStore (último gasto, check de chakra). Sem rede: Discord e banco são falsos."""
import asyncio, json, sys, tempfile, time, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import natives
import statusop as S
from ccpy.locks import UserLocks
from ccpy.store import MemoryStore

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


def erro(op, st, d, *args):
    try:
        S.calcular(op, st, d, list(args))
    except S.ErroUso as ex:
        return str(ex)
    return None


BASE = {"hp": "3000", "hpmaximo": "5000", "chakra": "1000", "chmaximo": "4000", "defesa": "100", "hpextra": "0", "chakraextra": "0"}
calc = lambda op, st, *a, **d: S.calcular(op, st, {**BASE, **d}, list(a))

# ---------------- tabela de comandos
t("9 comandos + apelidos de defesa", {"!addhp", "!subhp", "!sethp", "!addchakra", "!subchakra", "!setchakra", "!adddef", "!subdef", "!setdef",
                                      "!adddefesa", "!subdefesa", "!setdefesa"} == set(S.COMANDOS), sorted(S.COMANDOS))
t("mapeia op e status", S.COMANDOS["!subchakra"] == ("sub", "chakra") and S.COMANDOS["!setdef"] == ("set", "defesa"))

# ---------------- adicionar
r = calc("add", "hp", "500")
t("addhp 500", (r["anterior"], r["aplicado"], r["final"]) == (3000, 500, 3500), r)
t("addhp 20% max = 1000", calc("add", "hp", "20%", "max")["final"] == 4000)
t("addhp 20% atual = 600 (palavra em qualquer posição)", calc("add", "hp", "atual", "20%")["final"] == 3600)
t("addchakra 25% max", calc("add", "chakra", "25%", "max")["final"] == 2000)
t("adddef 50", calc("add", "defesa", "50")["final"] == 150)
t("vírgula decimal", calc("add", "hp", "12,5")["final"] == 3012.5)
t("% sem referência recusa", "referência" in (erro("add", "hp", BASE, "20%") or ""))
t("defesa não aceita %", "só aceita valor fixo" in (erro("add", "defesa", BASE, "10%") or ""))
t("valor inválido", "inválido" in (erro("add", "hp", BASE, "abc") or ""))
t("valor zero/negativo recusa em add/sub", all("maior que 0" in (erro(o, "hp", BASE, v) or "") for o in ("add", "sub") for v in ("0", "-5")))
t("sem argumento mostra uso", "Uso" in (erro("add", "hp", BASE) or ""))
t("sem máximo: % recusa, fixo funciona", "Sem valor de referência" in (erro("add", "hp", {"hp": "100"}, "20%", "max") or "")
  and S.calcular("add", "hp", {"hp": "100"}, ["10"])["final"] == 110)
t("fallback hpmáximo", S.calcular("set", "hp", {"hpmáximo": "2000"}, ["50%"])["final"] == 1000)
t("variável ausente conta 0", S.calcular("add", "chakra", {}, ["10"])["final"] == 10)

# ---------------- setar
r = calc("set", "hp", "1234")
t("sethp 1234", (r["anterior"], r["pedido"], r["final"]) == (3000, 1234, 1234), r)
t("sethp 50% = metade do máximo (padrão)", calc("set", "hp", "50%")["final"] == 2500)
t("sethp 50% atual", calc("set", "hp", "50%", "atual")["final"] == 1500)
t("setdef 300", calc("set", "defesa", "300")["final"] == 300)
t("setchakra 0 vale", calc("set", "chakra", "0")["final"] == 0)
t("set negativo recusa", "negativo" in (erro("set", "hp", BASE, "-1") or ""))

# ---------------- valores gigantes / infinitos: recusa sem exceção
for op, st, args, d in (("add", "hp", ["1e999"], BASE), ("set", "hp", ["1e400%"], BASE), ("add", "hp", ["1e308"], {**BASE, "hp": "1e308"}),
                        ("sub", "hp", ["1e999", "semdefesa"], BASE), ("add", "hp", ["1e13"], BASE), ("add", "hp", ["nan"], BASE),
                        ("add", "hp", ["inf"], BASE), ("add", "hp", ["1e11"], {**BASE, "hp": "9.5e11"})):
    try:
        e = erro(op, st, d, *args)
    except Exception as ex:
        e = f"EXCEÇÃO {ex!r}"
    t(f"valor enorme recusado: {op} {st} {args}", e is not None and "EXCEÇÃO" not in e, e)
t("valor grande dentro do teto passa", calc("add", "hp", "1e11")["final"] == 1e11 + 3000)

# ---------------- subtrair chakra e defesa
r = calc("sub", "chakra", "15%", "max")
t("subchakra 15% max = 600", (r["aplicado"], r["final"]) == (600, 400), r)
t("chakra pode passar de 0 (como no CC)", calc("sub", "chakra", "1500")["final"] == -500)
r = calc("sub", "defesa", "500")
t("subdef não fica negativa e registra o limite", r["final"] == 0 and r["aplicado"] == 100 and r["pedido"] == 500 and r["modificadores"], r)

# ---------------- subtrair HP com defesa
r = calc("sub", "hp", "600")
t("subhp 600 com defesa 100", (r["final"], r["defesa"]["barrado"], r["defesa"]["real"]) == (2500, 100, 500), r)
t("subhp 10% max (=500) menos defesa", calc("sub", "hp", "10%", "max")["final"] == 2600)
r = calc("sub", "hp", "semdefesa", "100")
t("semdefesa 100 → 100% ignorado", (r["final"], r["defesa"]["ignorada_pct"], r["defesa"]["barrado"]) == (2900, 100, 0), r)
t("dano semdefesa (forma <dano> semdefesa)", calc("sub", "hp", "100", "semdefesa")["final"] == 2900)
t("semdefesa 50% (dano antes)", calc("sub", "hp", "600", "semdefesa", "50%")["final"] == 2450)       # defesa efetiva 50
t("semdefesa 50% 600 (% antes do dano)", calc("sub", "hp", "semdefesa", "50%", "600")["final"] == 2450)
t("20% max semdefesa = 1000", calc("sub", "hp", "20%", "max", "semdefesa")["final"] == 2000)
t("semdefesa 10% max (dano em %)", calc("sub", "hp", "semdefesa", "10%", "max")["final"] == 2500)
t("10% atual semdefesa 50%", calc("sub", "hp", "10%", "atual", "semdefesa", "50%")["final"] == 2700 + 50)
t("semdefesa com % inválida", "inválida" in (erro("sub", "hp", BASE, "100", "semdefesa", "150%") or ""))
t("semdefesa fora do !subhp recusa", "só existe no" in (erro("sub", "chakra", BASE, "100", "semdefesa") or ""))
r = calc("sub", "hp", "50")
t("dano menor que a defesa resiste, HP intacto", r["resistiu"] and r["final"] == 3000 and r["aplicado"] == 0 and S.escritas(r) == [], r)
r = calc("sub", "hp", "100")
t("dano igual à defesa também resiste", r["resistiu"])
r = calc("sub", "hp", "9999", defesa="3125")
t("exemplo do pedido: 9.999 − 3.125 = 6.874", (r["defesa"]["barrado"], r["defesa"]["real"], r["final"]) == (3125, 6874, 3000 - 6874), r)
t("HP pode ficar negativo (legado)", r["final"] < 0)
t("escritas do dano: HP e dor_armazenada (lida pelo !retirardor)", dict(S.escritas(calc("sub", "hp", "600"))) == {"hp": "2500", "dor_armazenada": "500"})
t("escritas do add: só a variável", S.escritas(calc("add", "hp", "5")) == [("hp", "3005")])

# ---------------- delegação ao CC
t("especial: Ultra Ego", S.mecanica_especial({"mododois": "Ultra Ego"}))
t("especial: Nikukyū e RAAAGGGEE!", S.mecanica_especial({"mododois": "Nikukyū"}) and S.mecanica_especial({"mododois": "RAAAGGGEE!"}))
t("especial: Sábio só com divino=1", S.mecanica_especial({"mododois": "Modo Sábio", "divino": "1"}) and not S.mecanica_especial({"mododois": "Modo Sábio", "divino": "0"}))
t("especial: Barreira do Ilimitado", S.mecanica_especial({"barreirailimitado": "2"}) and not S.mecanica_especial({"barreirailimitado": "0"}))
t("especial: Marca Incompleta! (exceto demonform)", S.mecanica_especial({"modoum": "Marca Incompleta!"}) and not S.mecanica_especial({"modoum": "Marca Incompleta!", "demonform": "1"}))
t("especial: medidor cheio", S.mecanica_especial({"medidormonstro": "100"}) and not S.mecanica_especial({"medidormonstro": "99"}))
t("jogador comum não é especial", not S.mecanica_especial({"mododois": "nenhum", "modoum": "nenhum", "hp": "10"}))

# ---------------- visual por modo
tmp = Path(tempfile.mkdtemp())
S.CONFIG = tmp / "cfg.json"
S._CFG.update(mtime=None, dados={"padrao": {}, "modos": {}})
t("sem arquivo: cor da operação, sem imagem", S.visual({"mododois": "Modo Sábio"}, "sub") == {"cor": S.COR_PADRAO["sub"], "imagem": "", "thumbnail": ""})
S.CONFIG.write_text(json.dumps({"padrao": {"cor": "#112233"}, "modos": {
    "Modo Sábio": {"cor": "#F5A623", "imagem": "https://x/img.png", "thumbnail": "javascript:alert(1)"},
    "Katori 1": {"cor": "não é cor"}}}))
v = S.visual({"mododois": "modo sabio"}, "add")
t("modo configurado (sem acento/maiúscula): cor, imagem; thumbnail inválido ignorado", v == {"cor": 0xF5A623, "imagem": "https://x/img.png", "thumbnail": ""}, v)
t("cor inválida cai no padrão da config", S.visual({"mododois": "Katori 1"}, "add")["cor"] == 0x112233)
t("modo sem entrada usa o padrão", S.visual({"mododois": "Outro"}, "sub")["cor"] == 0x112233)
t("modoum vale quando mododois não tem entrada", S.visual({"mododois": "Outro", "modoum": "Modo Sábio"}, "sub")["cor"] == 0xF5A623)
t("'nenhum' não conta", S.visual({"mododois": "nenhum", "modoum": "nenhum"}, "sub")["cor"] == 0x112233)
S.CONFIG.write_text("{quebrado")
S._CFG["mtime"] = None
t("config quebrada mantém a anterior (cálculo nunca falha)", S.visual({"mododois": "Modo Sábio"}, "add")["cor"] == 0xF5A623)

# ---------------- registros e embeds
S.ARQUIVO = tmp / "statusop.jsonl"
S._REGISTROS.clear()
reg = calc("sub", "hp", "9999", defesa="3125")
reg.update(jogador=111, nome="Kiba", ts=time.time(), visual=S.visual({}, "sub"))
S.registrar(reg)
reg2 = calc("add", "hp", "10")
reg2.update(jogador=111, nome="Kiba", ts=time.time(), visual=S.visual({}, "add"))
S.registrar(reg2)
t("cada execução tem id próprio", reg["id"] != reg2["id"] and len(S._REGISTROS) == 2)
txt = S.embed_principal(reg).description
t("principal: dano total, defesa barrou, anterior ➜ restante", "9.999" in txt and "barrou `3.125`" in txt and "`3.000` ➜" in txt and "-3.874" in txt, txt)
t("principal: ☠️ quando o HP zera", "zerado" in txt)
det = S.embed_detalhes(reg).description
t("detalhes: modelo do pedido (total/barrado/real/restante)", all(x in det for x in ("Dano recebido (total): `9.999`", "Barrado pela defesa: `3.125`", "Dano real: `6.874`", "restante")), det)
t("detalhes: cálculo e defesa do jogador", "Cálculo" in det and "Defesa do jogador: `3.125`" in det, det)
ign = calc("sub", "hp", "600", "semdefesa", "50%"); ign.update(jogador=1, nome="K", ts=time.time(), visual=S.visual({}, "sub"))
t("principal: defesa parcialmente ignorada mostra a %", "`50%` dela foi ignorada" in S.embed_principal(ign).description)
tot = calc("sub", "hp", "600", "semdefesa"); tot.update(jogador=1, nome="K", ts=time.time(), visual=S.visual({}, "sub"))
t("principal: defesa totalmente ignorada", "não considerada" in S.embed_principal(tot).description)
res_ = calc("sub", "hp", "50"); res_.update(jogador=1, nome="K", ts=time.time(), visual=S.visual({}, "sub"))
t("principal: dano resistido", S.embed_principal(res_).title == S.TITULO_RESISTIDO and "resistiu" in S.embed_principal(res_).description)
st = calc("set", "chakra", "700"); st.update(jogador=1, nome="K", ts=time.time(), visual=S.visual({}, "set"))
dt = S.embed_detalhes(st).description
t("detalhes do set: status, anterior, definido, final", all(x in dt for x in ("Chakra", "anterior: `1.000`", "Valor definido: `700`", "final: `700`")), dt)
ad = calc("add", "defesa", "50"); ad.update(jogador=1, nome="K", ts=time.time(), visual=S.visual({}, "add"))
t("detalhes do add: anterior, adicionada, final", all(x in S.embed_detalhes(ad).description for x in ("anterior: `100`", "adicionada: `50`", "final: `150`")))
cl = calc("sub", "defesa", "500"); cl.update(jogador=1, nome="K", ts=time.time(), visual=S.visual({}, "sub"))
t("detalhes mostram pedido x aplicado e o limite", all(x in S.embed_detalhes(cl).description for x in ("Pedido: `500`", "subtraída: `100`", "não fica abaixo de 0")))
ex = calc("add", "hp", "10", hpextra="40"); ex.update(jogador=1, nome="K", ts=time.time(), visual=S.visual({}, "add"))
t("HP extra entra nos totais e é avisado", "`3.050`" in S.embed_principal(ex).description and "extra (`40`)" in S.embed_detalhes(ex).description)
t("detalhes não usam imagem", S.embed_detalhes(reg).image.url is None and S.embed_detalhes(reg).thumbnail.url is None)
t("principal usa imagem/thumbnail da config", S.embed_principal({**reg, "visual": {"cor": 1, "imagem": "https://a/b.png", "thumbnail": "https://a/c.png"}}).image.url == "https://a/b.png")

# arquivo: restaura os válidos, descarta vencidos e linhas ruins
velho = {**reg2, "id": "velho000", "ts": time.time() - S.TTL_S - 10}
with S.ARQUIVO.open("a") as f:
    f.write(json.dumps(velho) + "\nlixo{\n")
S._REGISTROS.clear()
t("restaurar: 2 válidos, vencido e lixo ficam de fora", S.restaurar() == 2 and set(S._REGISTROS) == {reg["id"], reg2["id"]}, list(S._REGISTROS))
t("restaurar reescreve o arquivo sem os vencidos", "velho000" not in S.ARQUIVO.read_text())
t("registro restaurado é idêntico", S._REGISTROS[reg["id"]]["final"] == reg["final"] and S._REGISTROS[reg["id"]]["defesa"] == reg["defesa"])

# ---------------- integração: handle() com ExecStore, locks, avisos, XP e delegação
ME, OUTRO = 111, 222


class Canal:
    id, category_id = 10, None           # sem categoria: o XP por mensagem não dá nada (levels.canal_da_xp)

    def __init__(self):
        self.enviadas = []

    async def send(self, texto=None, **kw):
        self.enviadas.append((texto, kw))


class Msg:
    def __init__(self, texto, autor=ME):
        self.content, self.canal = texto, Canal()
        self.channel, self.author = self.canal, types.SimpleNamespace(id=autor, display_name=f"Jog{autor}")
        self.guild, self.respostas = types.SimpleNamespace(id=1), []

    async def reply(self, content=None, **kw):
        self.respostas.append(kw)


BOT = types.SimpleNamespace(base=MemoryStore(), locks=UserLocks())
level = lambda m: 0


async def go(texto, autor=ME):
    m = Msg(texto, autor)
    r = await natives.handle(BOT, m, level)
    return r, m


async def var(k, uid=ME):
    return (await BOT.base.load_scope("user", str(uid))).get(k)


async def main():
    await BOT.base.upsert_many([("user", str(ME), k, v) for k, v in BASE.items()])
    r, m = await go("!addhp 500")
    t("natives trata !addhp (True) e responde com embed + botão", r is True and len(m.respostas) == 1 and m.respostas[0]["embed"].title == "✨ Cura Aplicada!"
      and m.respostas[0]["view"].children[0].label == "Detalhes", m.respostas)
    t("HP gravado", await var("hp") == "3500")
    opid = m.respostas[0]["view"].children[0].custom_id[len(S.PREFIXO):]
    t("registro criado antes do botão e ligado ao jogador", S._REGISTROS[opid]["jogador"] == ME and S._REGISTROS[opid]["final"] == 3500)

    r, m = await go("!subhp 600")
    t("subhp com defesa 100 → 3000", await var("hp") == "3000" and await var("dor_armazenada") == "500")
    id_sub = m.respostas[0]["view"].children[0].custom_id[len(S.PREFIXO):]
    r, m = await go("!subhp 50")
    t("dano resistido não grava nada", await var("hp") == "3000" and m.respostas[0]["embed"].title == S.TITULO_RESISTIDO)
    r, m = await go("!sethp 50%")
    t("sethp 50% → 2500", await var("hp") == "2500")
    r, m = await go("!subchakra 200")
    t("subchakra grava e registra o último gasto (!anular)", await var("chakra") == "800" and await var("ultimogasto") == "200"
      and await var("ultimogasto_cmd") == "Subtrair Chakra", await var("ultimogasto_cmd"))
    # check automático de chakra (ExecStore.flush): modo 2 ativo + chakra abaixo de 1/2 do máximo → desativa e avisa no canal
    TERC = 333
    await BOT.base.upsert_many([("user", str(TERC), k, v) for k, v in {"chakra": "2500", "chmaximo": "4000", "modo2": "1", "mododois": "Teste"}.items()])
    r, m = await go("!subchakra 600", TERC)
    t("modo desativado por falta de chakra e aviso enviado", await var("mododois", TERC) == "nenhum" and any("METADE DO CHAKRA" in (tx or "") for tx, _ in m.canal.enviadas), m.canal.enviadas)
    await BOT.base.upsert_many([("user", str(TERC), "chakra", "2500"), ("user", str(TERC), "modo2", "1"), ("user", str(TERC), "mododois", "Modo Sábio")])
    r, m = await go("!subchakra 600", TERC)
    t("o embed mantém o visual do modo que estava ativo ao digitar o comando", S._REGISTROS[m.respostas[0]["view"].children[0].custom_id[len(S.PREFIXO):]]["visual"]["cor"] == 0xF5A623)
    r, m = await go("!adddef 40")
    t("adddef 40 → 140 (embed de Defesa)", await var("defesa") == "140" and m.respostas[0]["embed"].title == "🛡️ Defesa Aumentada!")
    r, m = await go("!setdef 10%")
    t("setdef % recusa com embed de erro e não muda", await var("defesa") == "140" and m.respostas[0]["embed"].title == "❌ Não foi possível")
    r, m = await go("!setchakra 0")
    t("setchakra 0 → zera e desmaio avisado uma vez", await var("chakra") == "0" and await var("desmaiochakra") == "1")

    # delegação: devolve False sem responder nem gravar, e sem segurar o lock do jogador (o CC pega o mesmo lock em seguida)
    hp0 = await var("hp")
    for texto in ("!addhp minion 1 20% max", "!subhp m 1 100", "!subhp <@222> minion 1 10", "!setchakra minion 2 5"):
        r, m = await go(texto)
        t(f"delega ao CC: {texto}", r is False and not m.respostas and await var("hp") == hp0)
    t("lock liberado após delegar", not BOT.locks[ME].locked())
    await BOT.base.upsert_many([("user", str(ME), "mododois", "Ultra Ego")])
    r, m = await go("!subhp 100")
    t("!subhp em Ultra Ego segue no CC", r is False and not m.respostas and await var("hp") == hp0)
    r, m = await go("!subhp chakra 1000")
    t("!subhp com texto em Ultra Ego: erro nativo, não delega (o CC gravaria NaN)", r is True and m.respostas[0]["embed"].title == "❌ Não foi possível" and await var("hp") == hp0)
    r, m = await go("!addhp 10")
    t("!addhp em Ultra Ego é nativo (o CC não tem nada especial nele)", r is True and await var("hp") == "2510")
    await BOT.base.upsert_many([("user", str(ME), "mododois", "nenhum")])

    # outros jogadores não se misturam
    await BOT.base.upsert_many([("user", str(OUTRO), "hp", "100")])
    r, m = await go("!addhp 5", OUTRO)
    t("jogador 2 independente", await var("hp", OUTRO) == "105" and await var("hp") == "2510")

    # botão Detalhes: autorização, leitura do registro, sem recalcular
    class Resp:
        def __init__(self): self.enviado = None
        async def send_message(self, texto=None, **kw): self.enviado = (texto, kw)

    def clique(uid, cid):
        return types.SimpleNamespace(user=types.SimpleNamespace(id=uid), data={"custom_id": S.PREFIXO + cid}, response=Resp())

    c = clique(ME, id_sub)
    await S.on_component(BOT, c, level)
    emb = c.response.enviado[1]["embed"]
    t("autor abre os detalhes (efêmero)", c.response.enviado[1]["ephemeral"] and "Dano recebido (total): `600`" in emb.description, emb.description)
    t("detalhes não mudam depois que o HP mudou", "Dano real: `500`" in emb.description and "restante: `3.000`" in emb.description)
    c = clique(OUTRO, id_sub)
    await S.on_component(BOT, c, level)
    t("outro jogador é barrado", "Só quem usou" in c.response.enviado[0] and "embed" not in c.response.enviado[1])
    c = clique(OUTRO, id_sub)
    await S.on_component(BOT, c, lambda u: 4)
    t("staff (admin) abre", "embed" in c.response.enviado[1])
    c = clique(ME, "inexistente")
    await S.on_component(BOT, c, level)
    t("registro desconhecido avisa", "não estão mais disponíveis" in c.response.enviado[0])
    S._REGISTROS[id_sub]["ts"] -= S.TTL_S + 5
    c = clique(ME, id_sub)
    await S.on_component(BOT, c, level)
    t("registro vencido avisa", "não estão mais disponíveis" in c.response.enviado[0])

    # operações simultâneas do mesmo jogador: o lock serializa e nenhuma sobrescreve a outra
    await BOT.base.upsert_many([("user", str(ME), "hp", "1000"), ("user", str(ME), "defesa", "0")])
    ms = [Msg("!addhp 10") for _ in range(20)]
    await asyncio.gather(*(natives.handle(BOT, m, level) for m in ms))
    ids = {m.respostas[0]["view"].children[0].custom_id for m in ms}
    t("20 add simultâneos: soma certa e 20 registros distintos", await var("hp") == "1200" and len(ids) == 20, (await var("hp"), len(ids)))

    # roteamento no bot.py e ajuda
    src = (ROOT / "bot.py").read_text()
    t("bot.py roteia o botão e restaura os registros", "statusop.on_component(self, interaction, member_level)" in src and "statusop.restaurar()" in src)
    t("!ajuda combate cita o botão Detalhes", "Detalhes" in natives.AJUDA_SECOES["combate"][3][-2][1])


asyncio.run(main())
print(f"\n{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
