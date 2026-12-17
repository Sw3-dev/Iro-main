"""Quicktime: formulário, avaliação (solo/coletivo/ordem/extra/fakeout), agrupamento, cores, permissão e fluxo do modal.
Sem rede: interações e mensagens são falsas."""
import asyncio, random, sys, time, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import quicktime as Q

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


def sessao(emojis=("A", "B", "C"), ordem=False, fake=0, modo="solo"):
    return Q.Sessao(1, emojis, 10, ordem, fake, modo)


def reagir(s, uid, *emojis):
    for e in emojis:
        s.reacoes.setdefault(uid, []).append((next(s.seq), e))


# --- formulário
cfg, err = Q.parse_form({"qtd": "4", "tempo": "15s", "ordem": "sim", "fake": "2", "modo": "solo"})
t("form válido", err is None and cfg == dict(qtd=4, tempo=15, ordem=True, fake=2, modo="solo"), cfg)
t("form: quantidade 11 recusada", Q.parse_form({"qtd": "11", "tempo": "10"})[1] is not None)
t("form: quantidade 0 recusada", Q.parse_form({"qtd": "0", "tempo": "10"})[1] is not None)
t("form: quantidade texto recusada", Q.parse_form({"qtd": "x", "tempo": "10"})[1] is not None)
t("form: tempo 4 recusado", Q.parse_form({"qtd": "3", "tempo": "4"})[1] is not None)
t("form: tempo 121 recusado", Q.parse_form({"qtd": "3", "tempo": "121"})[1] is not None)
t("form: padrões (coletivo, sem ordem, sem fake)", Q.parse_form({"qtd": "2", "tempo": "5"})[0] == dict(qtd=2, tempo=5, ordem=False, fake=0, modo="coletivo"))
it = types.SimpleNamespace(data={"components": [
    {"type": 18, "component": {"type": 4, "custom_id": "qtd", "value": "3"}},
    {"type": 18, "component": {"type": 3, "custom_id": "modo", "values": ["solo"]}},
    {"type": 1, "components": [{"type": 4, "custom_id": "tempo", "value": "20"}]}]})
t("valores do modal (Label, select e linha)", Q.valores_modal(it) == {"qtd": "3", "modo": "solo", "tempo": "20"}, Q.valores_modal(it))

# --- sorteio
class E:
    def __init__(self, i): self.i = i
    def __str__(self): return f"<:e{self.i}:{self.i}>"
pool = [E(i) for i in range(12)]
sel = Q.sortear(pool, 10, random.Random(1))
t("sorteio sem repetição", len(set(sel)) == 10)

# --- cores
t("cor do fakeout: níveis cada vez mais claros", Q.COR_QTE == 0xB51728 and
  sum(Q.cor_fakeout(1).to_bytes(3, "big")) < sum(Q.cor_fakeout(2).to_bytes(3, "big")) < sum(Q.cor_fakeout(3).to_bytes(3, "big"))
  and Q.cor_fakeout(0) == 0xB51728)

# --- solo
s = sessao(); reagir(s, 10, "A", "B", "C"); reagir(s, 11, "A", "B")
r = Q.avaliar(s)
t("solo: um acertou => verde", r["ok"] is True)
s = sessao(); reagir(s, 10, "A", "B"); reagir(s, 11, "C")
t("solo: ninguém completou => vermelho", Q.avaliar(s)["ok"] is False)
s = sessao(); reagir(s, 10, "A", "B", "C", "D")
t("solo: emoji extra falha", Q.avaliar(s)["ok"] is False)
s = sessao(ordem=True); reagir(s, 10, "B", "A", "C")
t("solo: fora de ordem falha com ordem", Q.avaliar(s)["ok"] is False and Q._checar(s, ["B", "A", "C"])[3])
s = sessao(ordem=False); reagir(s, 10, "B", "A", "C")
t("solo: fora de ordem ok sem ordem", Q.avaliar(s)["ok"] is True)
s = sessao(); t("solo: ninguém reagiu => vermelho", Q.avaliar(s)["ok"] is False and Q.linhas_resultado(s, Q.avaliar(s)) == ["*Ninguém reagiu.*"])

# --- coletivo
s = sessao(modo="coletivo"); reagir(s, 10, "A", "B"); reagir(s, 11, "C")
t("coletivo: soma completa => verde", Q.avaliar(s)["ok"] is True)
s = sessao(modo="coletivo"); reagir(s, 10, "A"); reagir(s, 11, "C")
r = Q.avaliar(s); t("coletivo: faltou B => vermelho", r["ok"] is False and r["coletivo"][1] == ["B"])
s = sessao(modo="coletivo"); reagir(s, 10, "A", "B", "C", "X")
t("coletivo: extra => vermelho", Q.avaliar(s)["ok"] is False)
s = sessao(modo="coletivo", ordem=True); reagir(s, 10, "A"); reagir(s, 11, "B"); reagir(s, 12, "C")
t("coletivo+ordem: ordem global correta", Q.avaliar(s)["ok"] is True)
s = sessao(modo="coletivo", ordem=True); reagir(s, 10, "B"); reagir(s, 11, "A"); reagir(s, 12, "C")
t("coletivo+ordem: ordem global errada", Q.avaliar(s)["ok"] is False and Q.avaliar(s)["coletivo"][3])

# --- fakeout
s = sessao(fake=2); t("fakeout: ninguém reagiu => verde", Q.avaliar(s)["ok"] is True)
s = sessao(fake=2); reagir(s, 10, "A", "B", "C")
t("fakeout: reagiu => vermelho e 'caiu'", Q.avaliar(s)["ok"] is False and "caiu no fakeout" in Q.linhas_resultado(s, Q.avaliar(s))[0])
t("fakeout: embed rodando usa cor clara", int(Q.embed_rodando(sessao(fake=3)).colour.value) == Q.cor_fakeout(3))

# --- agrupamento / textos
s = sessao()
for u in (1, 2, 3, 4, 5): reagir(s, u, "A", "B", "C")
reagir(s, 6, "A", "B")
r = Q.avaliar(s); ln = Q.linhas_resultado(s, r)
t("agrupa 5 iguais em uma linha", len(ln) == 2 and ln[0].startswith("<@1> <@2> <@3> <@4> <@5> — A B C ✅"), ln)
t("divergente mostra o que faltou", ln[1] == "<@6> — A B ❌ faltou C", ln)
e = Q.embed_resultado(s, r)
t("resultado: verde", int(e.colour.value) == Q.COR_OK and "✅" in e.title)
s2 = sessao(); reagir(s2, 1, "B", "A", "C", "D")
e2 = Q.embed_resultado(s2, Q.avaliar(s2))
t("resultado: vermelho com ❌", int(e2.colour.value) == Q.COR_FALHA and "❌" in e2.title and "extra D" in e2.description)
t("embed rodando mostra o fim relativo", f"<t:{s.fim}:R>" in Q.embed_rodando(s).description)

# --- permissão e fluxo
loop = asyncio.new_event_loop(); asyncio.set_event_loop(loop)
ditos = []
async def say(m, texto=None, embed=None): ditos.append(texto)
msg = types.SimpleNamespace(author=types.SimpleNamespace(id=1, mention="<@1>"))
loop.run_until_complete(Q.handle(None, msg, say, False)); t("sem staff é recusado", ditos and "Só a staff" in ditos[-1])



def fakebot(n, animados=0):
    em = [E(i) for i in range(n)]
    for e in em: e.animated, e.available = False, True
    for i in range(animados):
        a = E(100 + i); a.animated, a.available = True, True; em.append(a)
    return types.SimpleNamespace(get_guild=lambda gid: types.SimpleNamespace(emojis=em) if gid == Q.GUILD_EMOJIS_ID else None, user=types.SimpleNamespace(id=999))

t("animados ficam de fora", len(Q.emojis_do_servidor(fakebot(5, animados=3))) == 5)
t("bot fora do servidor => None", Q.emojis_do_servidor(types.SimpleNamespace(get_guild=lambda g: None)) is None)

class Msg:
    id = 777
    def __init__(self): self.edits = []
    async def edit(self, **k): self.edits.append(k)

class Resp:
    def __init__(self): self.privado, self.editado = [], None
    async def send_message(self, texto=None, ephemeral=False): self.privado.append(texto)
    async def edit_message(self, **k): self.editado = k

def modal(user_id, campos, bot):
    m = Msg()
    it = types.SimpleNamespace(user=types.SimpleNamespace(id=user_id), response=Resp(), message=m, channel_id=5,
                               data={"custom_id": "quicktime:form:1", "components": [{"type": 1, "components": [{"custom_id": k, "value": v} for k, v in campos.items()]}]})
    loop.run_until_complete(Q.on_modal(bot, it)); return it

it = modal(2, {"qtd": "3", "tempo": "5"}, fakebot(5)); t("terceiro não envia o formulário", "Só quem" in it.response.privado[0])
it = modal(1, {"qtd": "30", "tempo": "5"}, fakebot(5)); t("quantidade inválida avisa", "❌" in it.response.privado[0] and not Q._SESSOES)
it = modal(1, {"qtd": "8", "tempo": "5"}, fakebot(5)); t("emojis insuficientes avisa", "só tem 5" in it.response.privado[0])
it = modal(1, {"qtd": "3", "tempo": "5"}, fakebot(5))
s = Q._SESSOES.get(777)
t("modal válido inicia o QTE na mensagem", s is not None and len(s.emojis) == 3 and it.response.editado["view"] is None
  and int(it.response.editado["embed"].colour.value) == Q.COR_QTE)

# reações ao vivo
bot = fakebot(5)
def reac(uid, emoji, add=True, member_bot=False):
    p = types.SimpleNamespace(message_id=777, user_id=uid, emoji=emoji, member=types.SimpleNamespace(bot=member_bot))
    loop.run_until_complete(Q.on_reaction(bot, p, add))
reac(999, s.emojis[0]); reac(50, s.emojis[0], member_bot=True)
t("ignora o próprio bot e outros bots", not s.reacoes)
for e in s.emojis: reac(20, e)
reac(21, s.emojis[0]); reac(21, s.emojis[1]); reac(21, s.emojis[1], add=False)
t("reação removida deixa de contar", [e for _, e in s.reacoes[21]] == [s.emojis[0]])
reac(20, "naoexiste"); reac(20, "naoexiste", add=False)
loop.run_until_complete(Q.finalizar(s))
ed = it.message.edits[-1]
t("fim: embed verde e sessão removida", int(ed["embed"].colour.value) == Q.COR_OK and 777 not in Q._SESSOES and "<@20>" in ed["embed"].description)
t("tarefa de término pode ser cancelada sem erro", (s.tarefa.cancel() or True))
loop.run_until_complete(asyncio.sleep(0))

# --- anular
bot2x = None
it = modal(1, {"qtd": "2", "tempo": "5"}, fakebot(5)); a = Q._SESSOES[777]; a.canal_id = 5; a.msg = it.message
m2 = Msg(); m2.id = 778; b = Q.Sessao(1, ["X"], 5, False, 0, "solo"); b.msg, b.canal_id = m2, 5; Q._SESSOES[778] = b
outro = Msg(); outro.id = 779; c = Q.Sessao(1, ["X"], 5, False, 0, "solo"); c.msg, c.canal_id = outro, 6; Q._SESSOES[779] = c
cmd = types.SimpleNamespace(author=types.SimpleNamespace(id=1, mention="<@1>"), channel=types.SimpleNamespace(id=5), content="!quicktime anular")
loop.run_until_complete(Q.handle(bot2x, cmd, say, True))
t("anular pega o mais recente do canal", b.encerrada and 778 not in Q._SESSOES and 777 in Q._SESSOES and 779 in Q._SESSOES
  and "ANULADO" in m2.edits[-1]["embed"].title)
loop.run_until_complete(Q.handle(bot2x, cmd, say, True)); t("anular de novo pega o anterior", a.encerrada)
loop.run_until_complete(Q.handle(bot2x, cmd, say, True)); t("sem QTE no canal anula o mais recente do bot", c.encerrada)
loop.run_until_complete(Q.handle(bot2x, cmd, say, True)); t("sem nenhum QTE avisa", "Não há" in ditos[-1])
loop.run_until_complete(Q.handle(bot2x, cmd, say, False)); t("anular exige staff", "Só a staff" in ditos[-1])
t("thumbnail no embed", Q.embed_rodando(sessao()).thumbnail.url == Q.THUMBNAIL if hasattr(Q.embed_rodando(sessao()).thumbnail, "url") else False)

# --- enviar em outro canal
t("canal_de: menção, id e lixo", Q.canal_de("<#123456789012345678>") == 123456789012345678 and Q.canal_de("123456789012345678") == 123456789012345678
  and Q.canal_de("abc") == 0 and Q.canal_de("123") == 0)
class Perm: view_channel = send_messages = embed_links = True
class Destino:
    id = 123456789012345678
    def __init__(self, perm=Perm): self.enviados, self.perm = [], perm; self.guild = types.SimpleNamespace(id=1, me=None)
    def permissions_for(self, me): return self.perm
    async def send(self, **k): m = Msg(); m.id = 900; m.kw = k; self.enviados.append(m); return m
dest = Destino()
bot2 = fakebot(5); bot2.get_channel = lambda i: dest if i == dest.id else None
guilda = types.SimpleNamespace(id=1)
t("canal válido passa", Q.checar_canal(bot2, guilda, dest.id) is None)
t("canal inexistente", "Não encontrei" in Q.checar_canal(bot2, guilda, 1))
class SemPerm: view_channel = send_messages = True; embed_links = False
t("sem permissão de embed", "permissão" in Q.checar_canal(types.SimpleNamespace(get_channel=lambda i: Destino(SemPerm)), guilda, dest.id))
cmd2 = types.SimpleNamespace(author=types.SimpleNamespace(id=1, mention="<@1>"), channel=types.SimpleNamespace(id=5), guild=guilda,
                             content="!quicktime abc", reply=None)
loop.run_until_complete(Q.handle(bot2, cmd2, say, True)); t("canal inválido avisa", "Canal inválido" in ditos[-1])
enviados_reply = []
async def reply(**k): enviados_reply.append(k)
cmd2.content = f"!quicktime <#{dest.id}>"; cmd2.reply = reply
loop.run_until_complete(Q.handle(bot2, cmd2, say, True))
t("botão leva o canal de destino", enviados_reply and enviados_reply[0]["view"].children[0].custom_id == f"quicktime:abrir:1:{dest.id}"
  and f"<#{dest.id}>" in enviados_reply[0]["embed"].description)
apagada = []
it = modal(1, {"qtd": "2", "tempo": "5"}, bot2)   # sem destino no custom_id: fluxo normal
it = types.SimpleNamespace(user=types.SimpleNamespace(id=1), response=Resp(), guild=guilda, channel_id=5,
                           message=types.SimpleNamespace(delete=lambda: asyncio.sleep(0)),
                           data={"custom_id": f"quicktime:form:1:{dest.id}", "components": [{"type": 1, "components": [
                               {"custom_id": "qtd", "value": "2"}, {"custom_id": "tempo", "value": "5"}]}]})
loop.run_until_complete(Q.on_modal(bot2, it))
t("envia o QTE no canal de destino", len(dest.enviados) == 1 and Q._SESSOES[900].canal_id == dest.id
  and "enviado em" in it.response.privado[0] and it.response.editado is None)
cmd3 = types.SimpleNamespace(author=types.SimpleNamespace(id=1, mention="<@1>"), channel=types.SimpleNamespace(id=77), content="!quicktime anular")
loop.run_until_complete(Q.handle(bot2, cmd3, say, True))
t("anular de outro canal pega o mais recente do bot", Q._SESSOES.get(900) is None and f"<#{dest.id}>" in ditos[-1], ditos[-1])
for x in list(Q._SESSOES.values()):
    x.tarefa and x.tarefa.cancel()

# --- corte no zero do countdown
s = Q.Sessao(1, ["A"], 5, False, 0, "solo"); s.msg = Msg(); s.msg.id = 950; Q._SESSOES[950] = s
def reac2(uid, emoji):
    p = types.SimpleNamespace(message_id=950, user_id=uid, emoji=emoji, member=types.SimpleNamespace(bot=False))
    loop.run_until_complete(Q.on_reaction(bot, p, True))
reac2(1, "A"); s.fim = int(time.time()) - 1; reac2(2, "A")
t("reação depois do zero é ignorada", 1 in s.reacoes and 2 not in s.reacoes)
s.fim = time.time() + 0.2; t0 = time.time()
loop.run_until_complete(Q._encerrar_depois(s))
t("encerra no instante do fim (não em tempo+atraso)", s.encerrada and 0.15 < time.time() - t0 < 0.5, time.time() - t0)

# --- sequência
t("parse_seq válido", Q.parse_seq({"n": "5", "var": "-1"})[0] == dict(n=5, var=-1, falsos=[], sorteio=0, nivel=1) and Q.parse_seq({"n": "3", "var": "+2s"})[0]["var"] == 2
  and Q.parse_seq({"n": "3", "var": ""})[0]["var"] == 0)
t("parse_seq inválidos", all(Q.parse_seq(v)[1] for v in ({"n": "0"}, {"n": "21"}, {"n": "x"}, {"n": "3", "var": "a"}, {"n": "3", "var": "99"})))
t("checar_tempos: sequência que passa de 5s", Q.checar_tempos(dict(tempo=9), dict(n=5, var=-1)) is None
  and "fora do limite" in Q.checar_tempos(dict(tempo=8), dict(n=10, var=-1))
  and "fora do limite" in Q.checar_tempos(dict(tempo=100), dict(n=5, var=10)) and Q.checar_tempos(dict(tempo=8), None) is None)
Q.PAUSA_SEQUENCIA = 0.05
dest2 = Destino(); bot3 = fakebot(8); bot3.get_channel = lambda i: dest2 if i == dest2.id else None

def form_seq(n, var):
    it = types.SimpleNamespace(user=types.SimpleNamespace(id=1, mention="<@1>"), response=Resp(), guild=guilda, message=types.SimpleNamespace(id=4242),
                               data={"custom_id": f"quicktime:formseq:1:{dest2.id}", "components": [{"type": 1, "components": [
                                   {"custom_id": "n", "value": str(n)}, {"custom_id": "var", "value": str(var)}]}]})
    loop.run_until_complete(Q.on_modal(bot3, it)); return it

def form_qte(tempo):
    it = types.SimpleNamespace(user=types.SimpleNamespace(id=1), response=Resp(), guild=guilda, message=types.SimpleNamespace(id=4242, delete=lambda: asyncio.sleep(0)),
                               data={"custom_id": f"quicktime:form:1:{dest2.id}", "components": [{"type": 1, "components": [
                                   {"custom_id": "qtd", "value": "2"}, {"custom_id": "tempo", "value": str(tempo)}]}]})
    loop.run_until_complete(Q.on_modal(bot3, it)); return it

it = form_seq(3, -1)
t("formulário da sequência guarda a escolha e redesenha", Q._PENDENTES.get(4242) == dict(n=3, var=-1, falsos=[], sorteio=0, nivel=1) and "Sequência" in it.response.editado["embed"].description)
it = form_qte(5); t("tempo final inválido bloqueia (5s com -1)", "fora do limite" in it.response.privado[0] and 4242 in Q._PENDENTES and not dest2.enviados)
it = form_seq(3, 0); it = form_qte(5)
t("sequência inicia no canal e consome a escolha", len(dest2.enviados) == 1 and 4242 not in Q._PENDENTES)
atual = lambda: next(x for x in Q._SESSOES.values() if x.seq_info)
a1 = atual()
t("embed 1/3 no título e tempo base", "(1/3)" in dest2.enviados[0].kw["embed"].title and a1.tempo == 5 and a1.num == 1)
a1.tarefa.cancel()
for u in (7,): reagir(a1, u, *a1.emojis)
loop.run_until_complete(Q.finalizar(a1))
t("concluído: resultado com contador e aviso do próximo", "(1/3)" in a1.msg.edits[-1]["embed"].title and "Próximo QTE (2/3)" in a1.msg.edits[-1]["embed"].description)
t("sequência pausada", a1.seq_info.pausada and a1.seq_info in Q._SEQUENCIAS)
loop.run_until_complete(asyncio.sleep(0.2))
a2 = atual()
t("QTE 2/3 criado como clone (mesmas propriedades, emojis novos)", a2.num == 2 and "(2/3)" in dest2.enviados[1].kw["embed"].title
  and (a2.ordem, a2.fake, a2.modo, len(a2.emojis)) == (a1.ordem, a1.fake, a1.modo, len(a1.emojis)) and not a2.seq_info.pausada)
a2.tarefa.cancel(); reagir(a2, 7, *a2.emojis)
loop.run_until_complete(Q.finalizar(a2)); loop.run_until_complete(asyncio.sleep(0.2))
a3 = atual(); t("QTE 3/3", a3.num == 3 and "(3/3)" in dest2.enviados[2].kw["embed"].title)
a3.tarefa.cancel(); reagir(a3, 7, *a3.emojis)
loop.run_until_complete(Q.finalizar(a3))
e = a3.msg.edits[-1]["embed"]
t("fim: SEQUÊNCIA CONCLUÍDA 3/3, verde, sem próximo", "SEQUÊNCIA CONCLUÍDA" in e.title and "(3/3)" in e.title and int(e.colour.value) == Q.COR_OK
  and "Próximo" not in e.description and not Q._SEQUENCIAS)
loop.run_until_complete(asyncio.sleep(0.2)); t("nada novo depois do fim", len(dest2.enviados) == 3)

# variação de tempo
dest2.enviados.clear(); form_seq(3, 2); form_qte(10)
b1 = atual(); b1.tarefa.cancel(); reagir(b1, 7, *b1.emojis); loop.run_until_complete(Q.finalizar(b1)); loop.run_until_complete(asyncio.sleep(0.2))
b2 = atual(); b2.tarefa.cancel(); reagir(b2, 7, *b2.emojis); loop.run_until_complete(Q.finalizar(b2)); loop.run_until_complete(asyncio.sleep(0.2))
b3 = atual()
t("tempos 10, 12, 14 com +2", (b1.tempo, b2.tempo, b3.tempo) == (10, 12, 14), (b1.tempo, b2.tempo, b3.tempo))
# falha encerra
b3.tarefa.cancel(); loop.run_until_complete(Q.finalizar(b3))      # ninguém reagiu => falha
e = b3.msg.edits[-1]["embed"]
t("falha encerra a sequência", "FALHOU" in e.title and "(3/3)" in e.title and "Sequência encerrada" in e.description and not Q._SEQUENCIAS)
loop.run_until_complete(asyncio.sleep(0.2)); t("nenhum QTE novo após falha", len(dest2.enviados) == 3)

# falha no meio
dest2.enviados.clear(); form_seq(5, 0); form_qte(6)
c1 = atual(); c1.tarefa.cancel(); loop.run_until_complete(Q.finalizar(c1)); loop.run_until_complete(asyncio.sleep(0.2))
t("falha em 1/5 não cria o 2/5", len(dest2.enviados) == 1 and not Q._SEQUENCIAS and not any(x.seq_info for x in Q._SESSOES.values()))

# anular durante a pausa e durante o QTE
Q.PAUSA_SEQUENCIA = 0.3
dest2.enviados.clear(); form_seq(4, 0); form_qte(6)
d1 = atual(); d1.tarefa.cancel(); reagir(d1, 7, *d1.emojis); loop.run_until_complete(Q.finalizar(d1))
cmd4 = types.SimpleNamespace(author=types.SimpleNamespace(id=1, mention="<@1>"), channel=types.SimpleNamespace(id=1), content="!quicktime anular")
loop.run_until_complete(Q.handle(bot3, cmd4, say, True))
loop.run_until_complete(asyncio.sleep(0.5))
t("anular na pausa cancela a sequência", "durante a pausa" in ditos[-1] and len(dest2.enviados) == 1 and not Q._SEQUENCIAS)
form_seq(4, 0); form_qte(6)
d2 = atual(); loop.run_until_complete(Q.handle(bot3, cmd4, say, True))
t("anular um QTE da sequência cancela tudo", d2.encerrada and d2.seq_info.cancelada and "Sequência cancelada" in ditos[-1]
  and "ANULADO" in d2.msg.edits[-1]["embed"].title and "(1/4)" in d2.msg.edits[-1]["embed"].title and not Q._SEQUENCIAS)
t("botão de sequência existe", len(Q.view_configurar(1, 0).children) == 2)

# --- QTEs falsos na sequência
P = lambda f, n=6: Q.parse_seq({"n": str(n), "var": "0", "falsos": f, "nivel": "2"})
t("falsos fixos", P("3, 5")[0]["falsos"] == [3, 5] and P("3;5")[0]["falsos"] == [3, 5] and P("5 3")[0]["falsos"] == [3, 5] and P("3, 5")[0]["nivel"] == 2)
t("falsos sorteados", P("?2")[0]["sorteio"] == 2)
t("falsos: 1º nunca, fora do intervalo e lixo", all(P(x)[1] for x in ("1", "1, 3", "7", "?0", "?6", "?x", "a")))
fk = Q.definir_falsos(dict(n=6, falsos=[], sorteio=3, nivel=2), random.Random(5))
t("sorteio: 3 posições distintas entre 2 e 6, nível certo", len(fk) == 3 and all(2 <= k <= 6 for k in fk) and set(fk.values()) == {2})
t("fixos viram {posição: nível}", Q.definir_falsos(dict(n=6, falsos=[3], sorteio=0, nivel=3)) == {3: 3})
Q.PAUSA_SEQUENCIA = 0.05
dest2.enviados.clear()
form_seq_f = lambda n, f: loop.run_until_complete(Q.on_modal(bot3, types.SimpleNamespace(
    user=types.SimpleNamespace(id=1, mention="<@1>"), response=Resp(), guild=guilda, message=types.SimpleNamespace(id=4242),
    data={"custom_id": f"quicktime:formseq:1:{dest2.id}", "components": [{"type": 1, "components": [
        {"custom_id": "n", "value": str(n)}, {"custom_id": "var", "value": "0"}, {"custom_id": "falsos", "value": f}, {"custom_id": "nivel", "value": "3"}]}]})))
form_seq_f(4, "2"); form_qte(10)
e1 = atual()
t("QTE 1 normal (cor padrão) e sequência com falso na posição 2", e1.fake == 0 and e1.seq_info.fakes == {2: 3}
  and int(dest2.enviados[0].kw["embed"].colour.value) == Q.COR_QTE)
e1.tarefa.cancel(); reagir(e1, 7, *e1.emojis); loop.run_until_complete(Q.finalizar(e1)); loop.run_until_complete(asyncio.sleep(0.2))
e2 = atual()
t("QTE 2 é falso com a cor clara do nível 3 e contador normal", e2.fake == 3 and int(dest2.enviados[1].kw["embed"].colour.value) == Q.cor_fakeout(3)
  and "(2/4)" in dest2.enviados[1].kw["embed"].title and "FAKE" not in dest2.enviados[1].kw["embed"].title.upper())
# ninguém reage: passa e segue
e2.tarefa.cancel(); loop.run_until_complete(Q.finalizar(e2)); loop.run_until_complete(asyncio.sleep(0.2))
t("falso passa sem reação e a sequência segue", "Ninguém caiu" in e2.msg.edits[-1]["embed"].title and atual().num == 3 and atual().fake == 0)
atual().tarefa.cancel(); atual().seq_info.cancelada = True; Q._SEQUENCIAS.clear(); Q._SESSOES.clear()
# reagir no falso: encerra na hora
dest2.enviados.clear(); form_seq_f(4, "2"); form_qte(30)
g1 = atual(); g1.tarefa.cancel(); reagir(g1, 7, *g1.emojis); loop.run_until_complete(Q.finalizar(g1)); loop.run_until_complete(asyncio.sleep(0.2))
g2 = atual()
def reac3(uid, emoji):
    p = types.SimpleNamespace(message_id=g2.msg.id, user_id=uid, emoji=emoji, member=types.SimpleNamespace(bot=False))
    loop.run_until_complete(Q.on_reaction(bot3, p, True))
t0 = time.time(); reac3(8, "qualquer")
ed = g2.msg.edits[-1]["embed"]
t("reagir no falso falha na hora (sem esperar os 30s)", g2.encerrada and time.time() - t0 < 1 and "Caíram" in ed.title and "(2/4)" in ed.title
  and "Sequência encerrada" in ed.description and "<@8>" in ed.description and not Q._SEQUENCIAS)
loop.run_until_complete(asyncio.sleep(0.2)); t("nada depois do falso reprovado", len(dest2.enviados) == 2)
# fakeout avulso também encerra na hora
Q._SESSOES.clear()
av = Q.Sessao(1, ["A"], 60, False, 1, "solo"); av.msg = Msg(); av.msg.id = 960; Q._SESSOES[960] = av
av.tarefa = loop.create_task(asyncio.sleep(60))
p = types.SimpleNamespace(message_id=960, user_id=3, emoji="A", member=types.SimpleNamespace(bot=False))
loop.run_until_complete(Q.on_reaction(bot3, p, True)); loop.run_until_complete(asyncio.sleep(0))
t("fakeout avulso também falha na hora", av.encerrada and "Caíram" in av.msg.edits[-1]["embed"].title and av.tarefa.cancelled())
t("embed de configuração mostra os falsos", "QTEs falsos:** 2 (nível 3)" in Q.embed_configurar(types.SimpleNamespace(mention="<@1>"), 0, dict(n=4, var=0, falsos=[2], sorteio=0, nivel=3)).description
  and "sorteado" in Q.embed_configurar(types.SimpleNamespace(mention="<@1>"), 0, dict(n=4, var=0, falsos=[], sorteio=1, nivel=1)).description)

print(f"\n{sum(res)}/{len(res)} ok")
sys.exit(0 if all(res) else 1)
