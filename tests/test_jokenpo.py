"""Jokenpô: regras, turnos, terceiros, escolha dupla, empate/nova rodada, menu antigo, vitória/derrota e tempo esgotado.
Sem rede e sem discord.py (stub): interações e mensagens são falsas."""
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
    REAL = True
except ImportError:
    REAL = False
    sys.modules["discord"] = types.SimpleNamespace(
        ui=types.SimpleNamespace(View=_Obj, Button=_Obj, Modal=_Obj, TextInput=lambda **k: types.SimpleNamespace(value='', **k)), Embed=_Obj, Colour=int, HTTPException=_HTTPException, File=lambda p, filename=None: types.SimpleNamespace(fp=p, filename=filename),
        AllowedMentions=lambda **k: k, ButtonStyle=types.SimpleNamespace(primary=1, secondary=2))
import jokenpo as J
from ccpy.store import MemoryStore

res = []


def col(e):
    c = e.colour
    return None if c is None else int(getattr(c, "value", c))


def th(e):
    return getattr(e.thumbnail, "url", e.thumbnail)


def im(e):
    return getattr(e.image, "url", e.image)



def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


class M:
    def __init__(self, i, bot=False): self.id, self.bot, self.mention = i, bot, f"<@{i}>"


class Msg:
    def __init__(self): self.edits = []
    async def edit(self, **k): self.edits.append(k)


class Canal:
    def __init__(self): self.sent = []
    async def send(self, **k):
        m = Msg(); m.kw = k; self.sent.append(m); return m


class Resp:
    def __init__(self): self.privado, self.editado = [], None
    async def send_message(self, texto=None, embed=None, ephemeral=False): self.privado.append((texto, embed, ephemeral))
    async def edit_message(self, **k): self.editado = k


BOT = types.SimpleNamespace(base=MemoryStore(), locks={})


def jogo(uid):
    return asyncio.get_event_loop().run_until_complete(BOT.base.load_scope("user", str(uid))).get("jogo")


class Followup:
    async def send(self, **k):
        m = Msg(); m.kw = k; return m


def clique(user, p, op, rodada=None):
    it = types.SimpleNamespace(user=user, response=Resp(), followup=Followup(),
                               data={"custom_id": f"jokenpo:{p.id}:{rodada or p.rodada}:{op}"})
    asyncio.get_event_loop().run_until_complete(J.on_component(BOT, it))
    return it.response


ditos = []


async def say(message, texto=None, embed=None): ditos.append(texto)

A, B, C = M(1), M(2), M(3)


def iniciar(autor, mencoes):
    canal = Canal()
    msg = types.SimpleNamespace(author=autor, mentions=mencoes, channel=canal,
                                content="!jokenpo " + " ".join(m.mention for m in mencoes))
    asyncio.get_event_loop().run_until_complete(J.handle(None, msg, say))
    return canal


asyncio.set_event_loop(asyncio.new_event_loop())
loop = asyncio.get_event_loop()

# --- regras
t("pedra vence tesoura", J.resultado("pedra", "tesoura") == 1)
t("tesoura vence papel", J.resultado("tesoura", "papel") == 1)
t("papel vence pedra", J.resultado("papel", "pedra") == 1)
t("pedra perde p/ papel", J.resultado("pedra", "papel") == 2)
t("empate", J.resultado("papel", "papel") == 0)
t("thumbs completas", all(set(d) == set(J.OPCOES) for d in (J.THUMB_EMPATE, J.THUMB_VITORIA, J.THUMB_DERROTA, J.GIF_OPCAO)))
t("derrota usa BLACK FLASH", all("BLACK%20FLASH/DERROTA" in u for u in J.THUMB_DERROTA.values()))
t("vitória/empate usam AZUL", all("/AZUL/" in u for u in list(J.THUMB_VITORIA.values()) + list(J.THUMB_EMPATE.values())))

# --- acionamento
iniciar(A, []); t("sem menção avisa", ditos and "Marque" in ditos[-1])
iniciar(A, [A]); t("contra si mesmo", "si mesmo" in ditos[-1])
iniciar(A, [M(9, bot=True)]); t("contra bot", "Bots" in ditos[-1])
canal = iniciar(A, [B])
p = next(iter(J._PARTIDAS.values()))
t("menu enviado com 3 botões", len(canal.sent) == 1 and len(canal.sent[0].kw["view"].children) == 3)
e = canal.sent[0].kw["embed"]
t("menu: cor azul e thumb inicial", col(e) == 0x000A6F and th(e) == J.THUMB_MENU)
t("menu indica vez do desafiante", "Vez de:** <@1>" in e.description)

# --- regras de clique
r = clique(C, p, "pedra"); t("terceiro bloqueado", r.privado and "Só" in r.privado[0][0] and r.privado[0][2])
r = clique(B, p, "pedra"); t("adversário não escolhe antes", "Aguarde" in r.privado[0][0] and not p.escolhas)
passo_antes = p.passo
r = clique(A, p, "pedra"); t("desafiante escolhe (privado com GIF)", r.privado and th(r.privado[0][1]) == J.GIF_OPCAO["pedra"])
t("timer reiniciado na etapa 2", p.passo == passo_antes + 1 and p.etapa == "p2")
t("menu fica vermelho na vez do adversário", col(p.msg.edits[-1]["embed"]) == 0xD20000
  and th(p.msg.edits[-1]["embed"]) == J.THUMB_MENU_ADVERSARIO)
t("menu atualizado: escolha do adversário pendente", "pendente" in p.msg.edits[-1]["embed"].description)
t("escolha do desafiante oculta", "Pedra" not in p.msg.edits[-1]["embed"].description.split("\n\n", 1)[1])
r = clique(A, p, "papel"); t("não escolhe duas vezes", "já escolheu" in r.privado[0][0] and p.escolhas[1] == "pedra")

# --- empate reinicia
r = clique(B, p, "pedra")
t("empate: nova rodada", p.rodada == 2 and p.etapa == "p1" and p.escolhas == {})
t("empate: thumb pedra x pedra", th(r.editado["embed"]) == J.THUMB_EMPATE["pedra"])
t("empate: botões da nova rodada", r.editado["view"].children[0].custom_id.endswith(":2:pedra"))
r = clique(A, p, "pedra", rodada=1); t("menu antigo recusado", "rodada antiga" in r.privado[0][0] and not p.escolhas)

# --- vitória
clique(A, p, "tesoura")
r = clique(B, p, "papel")
t("resultado fecha o jokenpô (sem botões)", r.editado["view"] is None and p.etapa == "postura")
pm = p.msg_postura
bts = pm.kw["view"].children
t("postura: privada (só o desafiante vê) com 3 posturas", pm is not None and pm.kw.get("ephemeral") is True
  and pm not in canal.sent and len(canal.sent) == 1 and len(bts) == 3 and bts[0].custom_id.endswith(":postura:pedra"))
t("botões cinza", all(b.style == J.discord.ButtonStyle.secondary for b in bts))
t("vitória sorteia 1–5 pontos", 1 <= p.pontos <= 5 and f"`+{p.pontos}` de Adaptação" in r.editado["embed"].description)
t("postura: embed pergunta qual ativar", "Qual postura deseja ativar" in pm.kw["embeds"][0].description)
vit = r.editado["embed"]
t("desafiante vence: azul + AZUL tesoura win", col(vit) == 0x000A6F and th(vit) == J.THUMB_VITORIA["tesoura"])
t("vitória cita vencedor e perdedor", "Vencedor:** <@1>" in vit.description and "Perdedor:** <@2>" in vit.description)
r = clique(A, p, "pedra"); t("jokenpô travado durante a postura", "encerrada" in r.privado[0][0])
r = clique(B, p, "papel", rodada="postura"); t("perdedor não escolhe postura", "Só <@1>" in r.privado[0][0] and jogo(2) is None)
r = clique(C, p, "papel", rodada="postura"); t("terceiro não escolhe postura", r.privado and jogo(3) is None)
r = clique(A, p, "papel", rodada="postura")
t("postura gravada na variável jogo", jogo(1) == "papel")
t("postura encerra (sem botões) e mantém o status", r.editado["view"] is None and p.etapa == "fim" and p.id not in J._PARTIDAS
  and "ativou a postura 📄 **Papel**" in r.editado["embeds"][0].description and "A roda girou" in r.editado["embeds"][1].description)
J.IMAGEM_POSTURA["tesoura"] = "https://exemplo/tesoura.png"
t("imagem da postura vem do espaço reservado", im(J.embed_postura_ativada(p, "tesoura")) == "https://exemplo/tesoura.png"
  and th(J.embed_postura_ativada(p, "papel")) == J.GIF_OPCAO["papel"])
r = clique(A, p, "pedra", rodada="postura"); t("após o fim, cliques recusados", "encerrada" in r.privado[0][0] and jogo(1) == "papel")

iniciar(A, [B]); z = next(iter(J._PARTIDAS.values()))
clique(A, z, "pedra"); r = clique(B, z, "papel")
e = r.editado["embed"]
t("adversário vence: sem postura, encerra", e is not None and r.editado["view"] is None and z.etapa == "fim" and jogo(2) is None)
t("adversário vence: vermelho + BLACK FLASH pedra x papel", col(e) == 0xD20000 and th(e) == J.THUMB_DERROTA["pedra"]
  and "Vencedor:** <@2>" in e.description)

# --- tempo esgotado
J.TEMPO_ESCOLHA = 0.05
iniciar(A, [B]); q = next(iter(J._PARTIDAS.values()))
clique(A, q, "pedra")                                  # adversário não escolhe
loop.run_until_complete(asyncio.sleep(0.15))
t("tempo esgotado encerra", q.etapa == "fim" and q.id not in J._PARTIDAS)
ult = q.msg.edits[-1]
t("tempo: golpe garantido p/ desafiante, só dano", ult["view"] is None and "<@1>" in ult["embed"].description.split("golpe")[0]
  and "apenas o dano" in ult["embed"].description and col(ult["embed"]) == 0x000A6F)
r = clique(B, q, "papel"); t("atrasado não escolhe depois", "encerrada" in r.privado[0][0])

iniciar(A, [B]); w = next(iter(J._PARTIDAS.values()))
loop.run_until_complete(asyncio.sleep(0.03)); clique(A, w, "papel")      # escolhe antes do fim
loop.run_until_complete(asyncio.sleep(0.03))
t("timer reinicia por etapa (não expira cedo)", w.etapa == "p2")
loop.run_until_complete(asyncio.sleep(0.1))
t("depois expira para o adversário", w.etapa == "fim" and "<@2> demorou" in w.msg.edits[-1]["embed"].description)

iniciar(A, [B]); y = next(iter(J._PARTIDAS.values()))
clique(A, y, "pedra"); clique(B, y, "tesoura")
loop.run_until_complete(asyncio.sleep(0.15))
t("postura não escolhida a tempo: encerra sem gravar", y.etapa == "fim" and jogo(1) == "papel"
  and "não escolheu uma postura" in y.msg_postura.edits[-1]["embeds"][0].description and y.msg_postura.edits[-1]["view"] is None)

print(f"\n{sum(res)}/{len(res)} ok")
sys.exit(0 if all(res) else 1)
