"""Sistema de Adaptação (contador único, cap 50): adicionar normal, passar do 50, valor inválido (texto/0/negativo/decimal),
botão Reset, só o dono aperta, tabela de preços, !rst zerando a Adaptação junto com o resto, integração com o !jokenpo.
Sem rede; com discord.py real (venv) ou stub."""
import asyncio, sys, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class _Obj:
    def __init__(self, *a, **k): self.__dict__.update(k); self.children = []; self.args = a
    def add_item(self, i): self.children.append(i)
    def set_image(self, **k): self.image = k.get("url")
    def set_thumbnail(self, **k): self.thumbnail = k.get("url")
    def set_footer(self, **k): self.footer = k.get("text")


class _HTTPException(Exception):
    pass


try:
    import discord  # noqa
except ImportError:
    class _Modal(_Obj):
        def __init__(self, *a, **k): super().__init__(*a, **k); self.custom_id = k.get("custom_id")
    sys.modules["discord"] = types.SimpleNamespace(
        ui=types.SimpleNamespace(View=_Obj, Button=_Obj, Modal=_Modal,
                                 TextInput=lambda **k: types.SimpleNamespace(value="", **k)),
        Embed=_Obj, Colour=int, HTTPException=_HTTPException,
        File=lambda p, filename=None: types.SimpleNamespace(fp=p, filename=filename),
        AllowedMentions=lambda **k: k, ButtonStyle=types.SimpleNamespace(primary=1, secondary=2),
        TextStyle=types.SimpleNamespace(short=1, paragraph=2))
import adaptacao as A
import jokenpo as J
import reset_status as RS
from ccpy.store import MemoryStore

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


def col(e):
    c = e.colour
    return None if c is None else int(getattr(c, "value", c))


def th(e):
    return getattr(e.thumbnail, "url", e.thumbnail)


def im(e):
    return getattr(e.image, "url", e.image)


def rod(e):
    return getattr(e.footer, "text", e.footer)


loop = asyncio.new_event_loop(); asyncio.set_event_loop(loop)
run = loop.run_until_complete
cfg = A.carregar_config()


class M:
    def __init__(self, i, nick=None, bot=False):
        self.id, self.mention, self.roles, self.bot = i, f"<@{i}>", [], bot
        self.display_name = nick or f"jogador{i}"


class Msg:
    def __init__(self, autor, conteudo, mencoes=()):
        self.author, self.content, self.mentions, self.guild, self.replies = autor, conteudo, list(mencoes), None, []
        self.channel = types.SimpleNamespace(send=self._send); self.sent = []
    async def reply(self, texto=None, **k): self.replies.append((texto, k))
    async def _send(self, **k):
        m = types.SimpleNamespace(kw=k, edits=[])
        async def edit(**kk): m.edits.append(kk)
        m.edit = edit; self.sent.append(m); return m


class Resp:
    def __init__(self): self.privado, self.editado, self.modal = [], None, None
    async def send_message(self, texto=None, embed=None, ephemeral=False): self.privado.append((texto, ephemeral))
    async def edit_message(self, **k): self.editado = k
    async def send_modal(self, modal): self.modal = modal


BOT = types.SimpleNamespace(base=MemoryStore(), locks={})
TOYA, OUTRO = M(1, nick="Toya"), M(2)


def contador(uid=1):
    return A._int(run(BOT.base.load_scope("user", str(uid))).get("adaptacao", 0))


def clique(user, cid):
    it = types.SimpleNamespace(user=user, response=Resp(), data={"custom_id": cid})
    run(A.on_component(BOT, it)); return it


def enviar_modal(user, cid, campo, texto):
    """Envio de formulário como o Discord manda (custom_id + components), roteado pelo on_modal."""
    sub = types.SimpleNamespace(user=user, response=Resp(), data={"custom_id": cid, "components": [
        {"type": 1, "components": [{"type": 4, "custom_id": campo, "value": texto}]}]})
    run(A.on_modal(BOT, sub)); return sub


def adicionar(user, texto, uid=1):
    """Botão Adicionar -> formulário -> envia `texto` (pelo custom_id: vale depois de reiniciar o bot)."""
    it = clique(user, f"adapt:add:{uid}")
    assert it.response.modal is not None and it.response.modal.custom_id == f"adapt:form:{uid}"
    return enviar_modal(user, f"adapt:form:{uid}", "qtd", texto)


# --- regras puras
t("config: um contador, cap 50, preços 5..25", cfg["limite"] == 50 and cfg["precos"] == [5, 10, 15, 20, 25] and cfg["variavel"] == "adaptacao")
t("config: 4 especialidades × 5 + Modos/Passivas × 2 no fim",
  list(cfg["especialidades"]) == ["Taijutsu", "Kenjutsu", "Ninjutsu", "Genjutsu", "Modos/Passivas"]
  and all(cfg["especialidades"][v] == [f"Efeito {i}" for i in range(1, 6)] for v in ["Taijutsu", "Kenjutsu", "Ninjutsu", "Genjutsu"])
  and cfg["especialidades"]["Modos/Passivas"] == ["Efeito 1", "Efeito 2"])
t("níveis por estilo: 5 e Modos/Passivas 2", A.niveis(cfg, "Taijutsu") == 5 and A.niveis(cfg, "Modos/Passivas") == 2)
t("gasto conta Modos/Passivas e ignora nível inexistente",
  A.gasto(cfg, {"Modos/Passivas:1", "Modos/Passivas:2", "Taijutsu:5"}) == 40 and A.gasto(cfg, {"Modos/Passivas:3"}) == 0)
t("somar normal", A.somar(10, 3, 50) == (13, 0))
t("somar trava no 50", A.somar(47, 5, 50) == (50, 2))
t("quantidade: inteiros > 0", A.ler_quantidade("3") == 3 and A.ler_quantidade(" 12 ") == 12)
t("quantidade: texto/0/negativo/decimal/vazio recusados",
  all(A.ler_quantidade(x) is None for x in ("abc", "0", "-3", "2.5", "", "3a", None)))
t("sorteio de 1 a 5", {A.sortear_pontos(cfg) for _ in range(300)} == {1, 2, 3, 4, 5})

# --- !adaptação
m = Msg(TOYA, "!adaptação"); run(A.handle(BOT, m, []))
kw = m.replies[-1][1]; e = kw["embed"]
t("embed: Adaptação: 0/50", "**`Adaptação:`** `0/50`" in e.description)
bloco_mp = e.description.split("**__Modos/Passivas__**")[1].split("\n\n")[0]
t("embed: Modos/Passivas no fim, só Nível 1 e 2", e.description.index("**__Genjutsu__**") < e.description.index("**__Modos/Passivas__**")
  and "Nível 1 · `Bloqueado` · `5 pts`" in bloco_mp and "Nível 2 · `Bloqueado` · `10 pts`" in bloco_mp and "Nível 3" not in bloco_mp)
t("embed: tabela 4×5 + 2 com preços, tudo `Bloqueado`", all(f"**__{esp}__**" in e.description for esp in cfg["especialidades"])
  and e.description.count("· `Bloqueado` ·") == 22 and e.description.count("Nível 5 · `Bloqueado` · `25 pts`") == 4
  and "Efeito 1" not in e.description)
t("rodapé: regras + nickname", "Toya" in rod(e) and "comprado separado" in rod(e) and "25+25" in rod(e) and "Máximo de 50" in rod(e))
t("visual: branco, thumb roda, imagem", col(e) == 0xFFFFFF and th(e) == "attachment://adapt_thumb.gif" and im(e) == "attachment://adapt_imagem.png")
t("frase no fim", e.description.rstrip().endswith("por cima de __Você__!\"*"))
bts = kw["view"].children
def _emojis(view):
    return [str(getattr(b, "emoji", None) or "") for b in view.children]


t("nenhum botão usa ⎈ como emoji (o Discord recusa a mensagem)", "⎈" not in "".join(_emojis(kw["view"]))
  and "⎈" not in "".join(_emojis(A.view_menu(cfg, 1, 0, set()))))
t("botões Adicionar, Ativar e Reset (cinza)", [b.label for b in bts] == ["Adicionar", "Ativar", "Reset"]
  and all(b.style == A.discord.ButtonStyle.secondary for b in bts) and bts[0].custom_id == "adapt:add:1")
t("contadores antigos removidos", not any(k in e.description for k in ("Taijutsu:** `", "adapt_taijutsu", "loja")))

# --- Adicionar
r = adicionar(TOYA, "3")
t("adicionar normal: 3/50 e embed atualizado", contador() == 3 and "Adaptação `+3` (3/50)" in r.response.editado["embed"].description
  and "**`Adaptação:`** `3/50`" in r.response.editado["embed"].description and r.response.editado["view"] is not None)
run(BOT.base.upsert_many([("user", "1", "adaptacao", "47")]))
r = adicionar(TOYA, "5")
t("passar do 50: trava no 50 e avisa", contador() == 50 and "Limite de 50 atingido" in r.response.editado["embed"].description
  and "`2` ponto(s) cortado(s)" in r.response.editado["embed"].description)
r = adicionar(TOYA, "4"); t("já no 50: continua 50", contador() == 50 and "Limite de 50 atingido" in r.response.editado["embed"].description)
for x in ("abc", "0", "-3", "2.5"):
    r = adicionar(TOYA, x)
    t(f"valor inválido '{x}': recusado sem mudar", contador() == 50 and r.response.editado is None
      and r.response.privado == [("❌ Valor inválido: digite um número inteiro maior que 0.", True)])

# --- só o dono aperta
it = clique(OUTRO, "adapt:add:1"); t("outro jogador não abre o Adicionar", it.response.modal is None and "Só quem usou" in it.response.privado[0][0])
it = clique(OUTRO, "adapt:reset:1"); t("outro jogador não reseta", contador() == 50 and "Só quem usou" in it.response.privado[0][0])
it = clique(TOYA, "adapt:compra:1:taijutsu:0"); t("painel antigo (loja) responde", "antigo" in it.response.privado[0][0])

# --- Reset
it = clique(TOYA, "adapt:reset:1")
t("botão Reset zera e atualiza", contador() == 0 and "Adaptação zerada" in it.response.editado["embed"].description
  and "`0/50`" in it.response.editado["embed"].description)

# --- !rst zera a Adaptação junto com o resto
run(BOT.base.upsert_many([("user", "1", "adaptacao", "30"), ("user", "1", "defesa", "999"), ("user", "1", "modo1", "1"),
                          ("user", "1", "subs", "0"), ("user", "1", "jogo", "pedra")]))
out = run(RS.resetar(BOT, 1))
d = run(BOT.base.load_scope("user", "1"))
t("!rst zera a Adaptação", out.get("adaptacao") == "0" and d["adaptacao"] == "0")
t("!rst continua fazendo o resto (defesa, modo1, subs)", d["defesa"] == "0" and d["modo1"] == "0" and d["subs"] == "3")
t("!rst não mexe na postura", d["jogo"] == "pedra")
calc = RS.calcular({}, 1)
t("calcular: só acrescenta a Adaptação", "adaptacao" in calc and RS.SISTEMAS_ZERADOS == ("adaptacao", "adaptacao_ativos"))

# --- menu (botão Ativar): páginas, pesquisa, ativar
run(BOT.base.upsert_many([("user", "1", "adaptacao", "40"), ("user", "1", "adaptacao_ativos", "[]")]))
it = clique(TOYA, "adapt:menu:1:0"); ed = it.response.editado
t("Ativar abre o menu na página 1 (Taijutsu)", "Menu de Adaptação — Taijutsu" in ed["embed"].description and "1/5" in ed["embed"].title
  and "Efeito 1 · `5 pts` · 🔒 Bloqueado" in ed["embed"].description)
labels = [b.label for b in ed["view"].children]
t("menu: imagem da loja (anexo trocado)", im(ed["embed"]) == "attachment://adapt_imagem_menu.png"
  and {x.filename for x in ed["attachments"]} == {"adapt_thumb.gif", "adapt_imagem_menu.png"}
  and A._ANEXOS["adapt_imagem_menu.png"].name == "imagem loja.png")
t("menu: Nível 1–5 + ◀ 🔍 ▶ Voltar", labels[:5] == [f"Nível {i} · {p}" for i, p in enumerate([5, 10, 15, 20, 25], 1)]
  and labels[5:] == [None, "Pesquisar", None, "Voltar"])
it = clique(TOYA, "adapt:pg:1:1"); t("▶ vai para Kenjutsu", "— Kenjutsu" in it.response.editado["embed"].description)
it = clique(TOYA, "adapt:pg:1:3"); t("▶ de Ninjutsu vai para Genjutsu", "— Genjutsu" in it.response.editado["embed"].description)
it = clique(TOYA, "adapt:pg:1:-1"); ed = it.response.editado
t("◀ na primeira volta para a última (Modos/Passivas, 5/5)", "— Modos/Passivas" in ed["embed"].description and "5/5" in ed["embed"].title)
t("Modos/Passivas: só 2 níveis no menu e nos botões", "Nível 2** · Efeito 2" in ed["embed"].description
  and "Nível 3" not in ed["embed"].description
  and [b.label for b in ed["view"].children] == ["Nível 1 · 5", "Nível 2 · 10", None, "Pesquisar", None, "Voltar"])
it = clique(TOYA, "adapt:pg:1:5"); t("▶ na última volta para a primeira", "— Taijutsu" in it.response.editado["embed"].description)
it = clique(TOYA, "adapt:busca:1:0"); t("🔍 abre o formulário", it.response.modal is not None)
for txt, esp in (("taijutsu", "Taijutsu"), ("Taijutsu", "Taijutsu"), ("KENJUTSU", "Kenjutsu"), ("nin", "Ninjutsu"),
                 (" genjutsu ", "Genjutsu"), ("Ninjutsu", "Ninjutsu"), ("Nínjútsu", "Ninjutsu"), ("nin-jutsu", "Ninjutsu"),
                 ("NIN JUTSU", "Ninjutsu"), ("nijutsu", "Ninjutsu"), ("ninjustu", "Ninjutsu"), ("taijutso", "Taijutsu"),
                 ("kenjtsu", "Kenjutsu"), ("GENJUTSU.", "Genjutsu"), ("Tai", "Taijutsu"),
                 ("modos", "Modos/Passivas"), ("Modo", "Modos/Passivas"), ("PASSIVAS", "Modos/Passivas"),
                 ("passiva", "Modos/Passivas"), ("Modos/Passivas", "Modos/Passivas"), ("modos e passivas", "Modos/Passivas"),
                 ("modos passivas", "Modos/Passivas"), ("pasivas", "Modos/Passivas"), ("mods", "Modos/Passivas")):
    sub = enviar_modal(TOYA, "adapt:formbusca:1", "estilo", txt)
    t(f"pesquisa '{txt}' -> {esp}", sub.response.editado and f"— {esp}" in sub.response.editado["embed"].description)
sub = enviar_modal(OUTRO, "adapt:formbusca:1", "estilo", "ninjutsu")
t("formulário de outro jogador recusado", "Só quem usou" in sub.response.privado[0][0] and sub.response.editado is None)
sub = enviar_modal(TOYA, "adapt:formbusca:1", "estilo", "xyz")
t("pesquisa sem resultado avisa", "não encontrado" in sub.response.privado[0][0] and sub.response.editado is None)
it = clique(OUTRO, "adapt:ativar:1:0:1"); t("outro jogador não ativa", "Só quem usou" in it.response.privado[0][0])

it = clique(TOYA, "adapt:ativar:1:0:2")
ed = it.response.editado
t("ativar Taijutsu nível 2: desconta 10", contador() == 30 and "**Efeito 2** ativado" in ed["embed"].description
  and "Efeito 2 · `10 pts` · ✅ Ativo" in ed["embed"].description and ed["view"].children[1].disabled)
it = clique(TOYA, "adapt:ativar:1:0:2"); t("não ativa duas vezes", "já está ativo" in it.response.privado[0][0] and contador() == 30)
it = clique(TOYA, "adapt:ativar:1:1:5"); t("ativar Kenjutsu nível 5 (25)", contador() == 5)
it = clique(TOYA, "adapt:ativar:1:2:2"); t("pontos insuficientes", "Pontos insuficientes" in it.response.privado[0][0] and contador() == 5)
run(BOT.base.upsert_many([("user", "1", "adaptacao", "50")]))
it = clique(TOYA, "adapt:ativar:1:2:4"); t("máximo de 50 gastos por batalha (35 + 20)", "Máximo de `50` gastos" in it.response.privado[0][0]
  and contador() == 50)
it = clique(TOYA, "adapt:ativar:1:2:3"); t("15 ainda cabe (35 + 15 = 50)", contador() == 35)
it = clique(TOYA, "adapt:voltar:1"); d = it.response.editado["embed"].description
t("Voltar: painel volta com a imagem do !adaptação", im(it.response.editado["embed"]) == "attachment://adapt_imagem.png"
  and {x.filename for x in it.response.editado["attachments"]} == {"adapt_thumb.gif", "adapt_imagem.png"})
t("painel: ativado mostra o nome, resto `Bloqueado`", "Nível 2 · **Efeito 2** ✅ · `10 pts`" in d and "Nível 5 · **Efeito 5** ✅ · `25 pts`" in d
  and d.count("· `Bloqueado` ·") == 19 and [b.label for b in it.response.editado["view"].children] == ["Adicionar", "Ativar", "Reset"])
it = clique(TOYA, "adapt:reset:1"); d = it.response.editado["embed"].description
t("Reset bloqueia de novo", contador() == 0 and d.count("· `Bloqueado` ·") == 22)
run(BOT.base.upsert_many([("user", "1", "adaptacao", "50")]))
it = clique(TOYA, "adapt:ativar:1:4:3"); t("Modos/Passivas: nível 3 não existe", "não existe" in it.response.privado[0][0] and contador() == 50)
it = clique(TOYA, "adapt:ativar:1:4:2"); ed = it.response.editado
t("Modos/Passivas: ativa nível 2 (-10) e conta no gasto", contador() == 40 and "Modos/Passivas, nível 2" in ed["embed"].description
  and "**`Gasto:`** `10/50`" in ed["embed"].description and ed["view"].children[1].disabled)
it = clique(TOYA, "adapt:ativar:1:0:5"); it = clique(TOYA, "adapt:ativar:1:1:3")
t("Modos/Passivas entra no máximo de 50 por batalha (10 + 25 + 15)", contador() == 0)
it = clique(TOYA, "adapt:voltar:1"); d = it.response.editado["embed"].description
t("painel: Modos/Passivas ativado mostra o nome", "Nível 2 · **Efeito 2** ✅ · `10 pts`" in d.split("**__Modos/Passivas__**")[1])
run(A.zerar(BOT, cfg, 1))
run(BOT.base.upsert_many([("user", "1", "adaptacao", "10")])); clique(TOYA, "adapt:ativar:1:0:1")
run(RS.resetar(BOT, 1)); pts_, atv = run(A.estado(BOT, cfg, 1))
t("!rst zera e bloqueia os efeitos", pts_ == 0 and atv == set())

# --- !jokenpo: vitória mostra só a postura, sem Adaptação
ditos = []
async def say(message, texto=None, embed=None): ditos.append(texto)

m = Msg(TOYA, "!jokenpo <@2>", [OUTRO]); run(J.handle(BOT, m, say))
p = next(iter(J._PARTIDAS.values()))


class FupJ:
    async def send(self, **k):
        r = types.SimpleNamespace(kw=k, edits=[])
        async def edit(**kk): r.edits.append(kk)
        r.edit = edit; return r


def jclique(user, op, rodada=None):
    it = types.SimpleNamespace(user=user, response=Resp(), followup=FupJ(),
                               data={"custom_id": f"jokenpo:{p.id}:{rodada or p.rodada}:{op}"})
    run(J.on_component(BOT, it)); return it


antes = contador()
jclique(TOYA, "pedra"); r = jclique(OUTRO, "tesoura")
t("jokenpo: vitória sorteia 1–5", 1 <= p.pontos <= 5)
t("jokenpo: resultado sem Adaptação", "Adaptação" not in r.response.editado["embed"].description)
t("jokenpo: pontos somados sozinhos no contador", contador() == antes + p.pontos)
pm = p.msg_postura.kw
t("jokenpo: só a escolha de postura (1 embed, 3 botões)", len(pm["embeds"]) == 1 and len(pm["view"].children) == 3)
it = jclique(TOYA, "papel", rodada="postura")
t("jokenpo: postura fecha a mensagem", it.response.editado["view"] is None and p.etapa == "fim")

# cap: perto do 50 a vitória só completa até 50
run(BOT.base.upsert_many([("user", "1", "adaptacao", "49")]))
m = Msg(TOYA, "!jokenpo <@2>", [OUTRO]); run(J.handle(BOT, m, say)); p = next(iter(J._PARTIDAS.values()))
jclique(TOYA, "pedra"); jclique(OUTRO, "tesoura")
t("jokenpo: soma respeita o cap de 50", contador() == 50)
async def _fim(): J._encerrar(p)
run(_fim())
# derrota do desafiante: nada soma (nem para o adversário)
run(BOT.base.upsert_many([("user", "1", "adaptacao", "7"), ("user", "2", "adaptacao", "0")]))
m = Msg(TOYA, "!jokenpo <@2>", [OUTRO]); run(J.handle(BOT, m, say)); p = next(iter(J._PARTIDAS.values()))
jclique(TOYA, "tesoura"); jclique(OUTRO, "pedra")
t("jokenpo: derrota do desafiante não soma nada", contador() == 7
  and A._int(run(BOT.base.load_scope("user", "2")).get("adaptacao", 0)) == 0)
run(BOT.base.upsert_many([("user", "1", "jogo", "papel")]))

m = Msg(TOYA, "!jokenpo <@2> taijutsu", [OUTRO]); run(J.handle(BOT, m, say))
t("jokenpo: palavra extra não quebra o desafio", len(m.sent) == 1)
q = next(iter(J._PARTIDAS.values()))
async def _fim(): J._encerrar(q)
run(_fim())

m = Msg(TOYA, "!jokenpo status"); run(J.handle(BOT, m, say))
es = m.replies[-1][1]["embeds"]
t("!jokenpo status: postura + Adaptação X/50", "**Papel**" in es[0].description and f"`{contador()}/50`" in es[1].description)

print(f"\n{sum(res)}/{len(res)} ok")
sys.exit(0 if all(res) else 1)
