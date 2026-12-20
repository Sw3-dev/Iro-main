"""Timer de Batalha: relógio, turnos, Ação Rápida, efeitos, fim por HP, vencedor por status, XP, limite diário,
arquivo local (volta pausada), votos e conflitos. Sem rede: canal, mensagens e banco são falsos (MemoryStore)."""
import asyncio, sys, tempfile, time, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import batalha as B
from ccpy import levels
from ccpy.locks import UserLocks
from ccpy.store import MemoryStore

res = []


def t(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else f"   <<< {extra}")); res.append(bool(c))


def perto(a, b, tol=0.02):
    return abs(a - b) <= tol


R = lambda hp, ch, subs: {"hp": hp, "chakra": ch, "subs": subs}

# ---------------- XP: os exemplos do plano
# (a) farm: 20 min, 12 turnos, gasto 20%, um atropela o outro (50% de diferença)
ini = [R(1000, 1000, 1), R(1000, 1000, 1)]
x = B.calcular_xp(20, 12, ini, [R(1050, 1050, 1.05), R(550, 550, 0.55)], [10, 10], 0)
t("XP (a) farm (20 min): ≈ 1,16% vencedor / 0,77% perdedor", x["valida"] and x["pct"] == [1.16, 0.77], x)
# (b) luta séria: 60 min, 25 turnos, gasto 70%, diferença 20%, 3 níveis
x = B.calcular_xp(60, 25, ini, [R(400, 400, .4), R(200, 200, .2)], [10, 13], 1)
t("XP (b) séria: perdedor ≈ 8,93% / vencedor ≈ 13,4%", perto(x["pct"][0], 8.93) and perto(x["pct"][1], 13.4), x)
# (c) máxima: Daily de 50 min ativos, 40 turnos válidos, os dois esgotados e parelhos, mesmo nível
x = B.calcular_xp(50, 40, ini, [R(50, 50, 0), R(50, 50, 0)], [50, 50], 0)
t("XP (c) máxima: vencedor 20% (teto) / perdedor 13,33%", x["pct"] == [20.0, 13.33], x)
t("XP: conta mostra os 6 itens", [n for n, _ in x["partes"]] == ["Base", "Duração", "Turnos", "Acirrada", "Justa", "Level"])
t("XP: < 5 min não vale", not B.calcular_xp(4.9, 40, ini, ini, [1, 1], 0)["valida"])
t("XP: < 4 turnos válidos não vale", not B.calcular_xp(60, 3, ini, ini, [1, 1], 0)["valida"])
t("XP: diferença de level enorme cai no piso", B.calcular_xp(30, 10, ini, ini, [1, 90], 0)["pct"] == [0.75, 0.5])
t("XP: nunca passa do teto", all(p <= B.XP_TETO for p in B.calcular_xp(999, 999, ini, [R(0, 0, 0)] * 2, [0, 0], 1)["pct"]))

# ---------------- status
t("nota ignora recurso que começou em 0", B.nota(R(100, 0, 0), R(50, 0, 0)) == 0.5)
t("nota limita a 1 (curou acima do início)", B.nota(R(100, 100, 1), R(300, 100, 1)) == 1.0)
t("vencedor por status", B.vencedor_por_status(ini, [R(100, 100, 0), R(900, 900, 1)], [0, 0]) == 1)
t("empate de status: quem tem mais tempo", B.vencedor_por_status(ini, ini, [10, 300]) == 1)
t("caiu: HP + HPextra <= 0", B.caiu({"hp": "-100", "hpextra": "100"}) and not B.caiu({"hp": "-100", "hpextra": "101"}))
t("recursos somam os extras", B.recursos({"hp": "10", "hpextra": "5", "chakra": "3", "chakraextra": "2", "subs": "3"}) == R(15, 5, 3))

# ---------------- formulários
t("tempo vazio = padrão", B.parse_tempo("", 20, False) == (1200, None))
t("jogador não passa do padrão", B.parse_tempo("25", 20, False)[1] is not None)
t("jogador pode diminuir", B.parse_tempo("12,5", 20, False) == (750, None))
t("admin aumenta até o teto", B.parse_tempo("60", 20, True) == (3600, None) and B.parse_tempo("999", 20, True)[1])
t("ação rápida: não", B.parse_rapida("nao", "", "") == (None, None))
t("ação rápida: sim exige X e Y", B.parse_rapida("sim", "60", "")[1] is not None and B.parse_rapida("sim", "60", "15") == ((60, 15), None))
ef, err = B.parse_efeito({"nome": "Veneno", "duracao": "3", "modo": "alvo", "status": "hp", "valor": "-100"})
t("efeito válido", err is None and ef == {"nome": "Veneno", "dur": 3, "modo": "alvo", "status": "hp", "valor": -100.0}, ef)
t("efeito countdown (sem status/valor)", B.parse_efeito({"nome": "Selo", "duracao": "2"})[0]["status"] is None)
t("efeito: valor sem status recusado", B.parse_efeito({"nome": "X", "duracao": "2", "valor": "5"})[1] is not None)
t("efeito: status sem valor recusado", B.parse_efeito({"nome": "X", "duracao": "2", "status": "hp"})[1] is not None)
t("efeito: duração 0 recusada", B.parse_efeito({"nome": "X", "duracao": "0"})[1] is not None)

# ---------------- mudanças de status (teto do HP/Chakra)
d = {"hp": "900", "hpmaximo": "1000", "chakra": "50", "defesa": "10"}
rows = B.aplicar_mudancas(d, [("hp", 500, "hpmaximo"), ("chakra", -80, "chmaximo"), ("defesa", 5, None)])
t("cura não passa do máximo; dano pode negativar", dict(rows) == {"hp": "1000", "chakra": "-30", "defesa": "15"}, rows)
t("quem já está acima do máximo não perde com cura", B.aplicar_mudancas({"hp": "1200", "hpmaximo": "1000"}, [("hp", 50, "hpmaximo")]) == [("hp", "1200")])

# ---------------- relógio, turnos, Ação Rápida, pausa, efeitos (Luta pura)
lu = B.Luta(10, 1, (1, 2), 600, (30, 20), ini, [5, 5], 1000.0)
i, usado, bonus = lu.passar(1010.0)            # p1 em 10 s -> +20 s
t("passe rápido ganha bônus", (i, bonus) == (0, 20) and lu.tempo[0] == 610, lu.tempo)
i, usado, bonus = lu.passar(1110.0)            # p2 em 100 s -> sem bônus
t("passe lento sem bônus", (i, bonus) == (1, 0) and lu.tempo[1] == 500)
t("turno geral × por jogador", lu.geral == 2 and lu.turnos == [1, 1] and lu.vez == 0)
t("turnos válidos (>= 30 s)", lu.validos() == 1)
t("restante só desce para a vez", lu.restante(0, 1170.0) == 550 and lu.restante(1, 1170.0) == 500)
lu.pausar(1170.0); t("pausa congela", lu.restante(0, 5000.0) == 550 and lu.pausada)
lu.retomar(1270.0); t("retomar conta a pausa fora da duração ativa", lu.ativo(1270.0) == 170 and lu.restante(0, 1280.0) == 540)
lu.efeitos = [{"nome": "Veneno", "alvo": 1, "dur": 2, "modo": "alvo", "status": "hp", "valor": -100.0},
              {"nome": "Selo", "alvo": 0, "dur": 1, "modo": "geral", "status": None, "valor": None}]
m, acabou = lu.tique(0)                        # p1 passou: só o geral desce
t("tique: 'alvo' só desce no turno do alvo, 'geral' sempre", m == {0: [], 1: []} and acabou == ["Selo"] and lu.efeitos[0]["dur"] == 2)
m, acabou = lu.tique(1)
t("tique do alvo aplica a mudança", m[1] == [("hp", -100.0, "hpmaximo")] and lu.efeitos[0]["dur"] == 1 and not acabou)
lu.ajustar(1, -60, 1280.0); t("admin tira tempo", lu.tempo[1] == 440)
t("voto: 1/2 não basta", not lu.votar("pausar", 0, 100.0))
t("voto: 2/2 dentro do prazo", lu.votar("pausar", 1, 150.0))
t("voto: expira", not lu.votar("encerrar", 0, 0.0) and not lu.votar("encerrar", 1, B.VOTO_S + 1.0))

# ---------------- limite diário
agora = 100_000.0
t("limite: sem janela", B.limite({}, agora) == (0, None))
t("limite: dentro da janela", B.limite({"pvp_janela": str(agora - 100), "pvp_lutas": "2"}, agora) == (2, agora - 100))
t("limite: janela vencida renova", B.limite({"pvp_janela": str(agora - B.JANELA_S), "pvp_lutas": "3"}, agora) == (0, None))


# ---------------- fluxo com Discord falso
class Msg:
    _ids = iter(range(1, 10 ** 6))

    def __init__(self, kw): self.kw, self.id, self.apagada = kw, next(Msg._ids), False

    async def edit(self, **kw): self.kw.update(kw)


class Canal:
    def __init__(self, cid): self.id, self.sent, self.apagadas, self.editadas, self.name = cid, [], [], [], "arena"
    async def send(self, content=None, **kw):
        kw["content"] = content; m = Msg(kw); self.sent.append(m); return m
    def get_partial_message(self, mid):
        canal = self
        class P:
            async def delete(self): canal.apagadas.append(mid)
            async def edit(self, **kw): canal.editadas.append(kw)
        return P()


ARENA, LOG = Canal(10), Canal(B.CANAL_LOG)
BOT = types.SimpleNamespace(base=MemoryStore(), locks=UserLocks(), get_channel={10: ARENA, B.CANAL_LOG: LOG}.get)
B.ARQUIVO = Path(tempfile.mkdtemp()) / "batalhas.json"
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)
run = loop.run_until_complete


def status(uid, hp, ch=1000, subs=3):
    run(BOT.base.upsert_many([("user", str(uid), "hp", str(hp)), ("user", str(uid), "hpextra", "0"), ("user", str(uid), "hpmaximo", "1000"),
                              ("user", str(uid), "chakra", str(ch)), ("user", str(uid), "chmaximo", "1000"), ("user", str(uid), "subs", str(subs))]))


def var(uid, k):
    return run(BOT.base.load_scope("user", str(uid))).get(k)


def txt(m):
    """Todo o texto de uma mensagem: conteúdo, título, descrição, campos e rodapé do embed."""
    e = m.kw.get("embed")
    partes = [m.kw.get("content") or ""]
    if e is not None:
        partes += [e.title or "", e.description or ""] + [f"{f.name}\n{f.value}" for f in e.fields] + [e.footer.text or ""]
    return "\n".join(partes)


ditos = []


async def say(message, texto=None, embed=None): ditos.append(texto)


def msg(autor, texto, mencoes=()):
    async def reply(content=None, **kw): return await ARENA.send(content, **kw)
    return types.SimpleNamespace(author=types.SimpleNamespace(id=autor, mention=f"<@{autor}>"), channel=ARENA, reply=reply,
                                 mentions=[types.SimpleNamespace(id=m, bot=False, mention=f"<@{m}>") for m in mencoes],
                                 content=texto, guild=types.SimpleNamespace(id=1))


NIVEL = {1: 0, 2: 0, 3: 4}
def cmd(autor, texto, mencoes=()):
    partes = texto.split()
    run(B.handle(BOT, msg(autor, texto, mencoes), partes[0], partes[1:], lambda m: NIVEL.get(m.id, 0), say))


def comecar(segundos=600, rapida=None, modo="daily"):
    p = {"ids": (1, 2), "canal": 10, "guild": 1, "segundos": segundos, "rapida": rapida, "modo": modo}
    run(B._largar(BOT, p, []))
    return B._LUTAS[10]


class Resp:
    def __init__(self): self.editado, self.privado, self.modal = None, [], None
    def is_done(self): return self.editado is not None
    async def edit_message(self, **k): self.editado = k
    async def send_message(self, texto=None, ephemeral=False): self.privado.append(texto)
    async def send_modal(self, m): self.modal = m


def interacao(uid, custom_id, valores=None):
    comps = [{"custom_id": k, "value": v} for k, v in (valores or {}).items()]
    return types.SimpleNamespace(user=types.SimpleNamespace(id=uid), response=Resp(), channel=ARENA,
                                 data={"custom_id": custom_id, "components": comps})


status(1, 1000); status(2, 1000)

# ---------------- reset de status antes da luta (o reset real é o do !rst; aqui só registramos quem foi resetado)
resetados = []
_resetar_real = B._resetar
async def _resetar_falso(bot, uid): resetados.append(uid)
B._resetar = _resetar_falso

# casual: pergunta, cada um escolhe; só quem aceitou é resetado
B.RESET_S = 60
p = {"ids": (1, 2), "canal": 10, "guild": 1, "segundos": 600, "rapida": None, "modo": "casual"}
run(B._comecar(BOT, None, p))
perg = ARENA.sent[-1]
pid = next(iter(B._PENDENTES))
t("casual: pergunta com Resetar/Manter e ainda sem luta", [b.label for b in perg.kw["view"].children] == ["Resetar status", "Manter"] and 10 not in B._LUTAS)
it = interacao(3, f"batalha:resetar:{pid}"); run(B.on_component(BOT, it))
t("casual: quem não luta não responde", it.response.privado and 10 not in B._LUTAS)
run(B.on_component(BOT, interacao(1, f"batalha:resetar:{pid}")))
it = interacao(1, f"batalha:manter:{pid}"); run(B.on_component(BOT, it))
t("casual: não responde duas vezes", it.response.privado and 10 not in B._LUTAS)
run(B.on_component(BOT, interacao(2, f"batalha:manter:{pid}")))
t("casual: com os 2 respostas a luta começa e só o 1 foi resetado", 10 in B._LUTAS and resetados == [1], resetados)
B._LUTAS.pop(10).timer.cancel(); resetados.clear()

# casual: sem resposta no prazo = mantém
B.RESET_S = 0.05
run(B._comecar(BOT, None, dict(p)))
pid = next(iter(B._PENDENTES))
run(B.on_component(BOT, interacao(2, f"batalha:resetar:{pid}")))
run(asyncio.sleep(0.2))
t("casual: prazo esgotado começa a luta; quem respondeu foi resetado, quem não, mantém", 10 in B._LUTAS and resetados == [2], resetados)
B._LUTAS.pop(10).timer.cancel(); resetados.clear(); B.RESET_S = 60

# daily: reset obrigatório dos dois, sem pergunta
run(B._comecar(BOT, None, {**p, "modo": "daily"}))
t("daily: reseta os dois sem perguntar", 10 in B._LUTAS and resetados == [1, 2] and not B._PENDENTES, resetados)
B._LUTAS.pop(10).timer.cancel(); resetados.clear()

# reset real = o do !rst: HP/Chakra voltam ao da faixa do nível
status(1, 5)
run(_resetar_real(BOT, 1))
t("reset real: HP volta ao máximo do nível", var(1, "hp") == var(1, "hpmaximo") and var(1, "hp") != "5", var(1, "hp"))
status(1, 1000); status(2, 1000)

# ---------------- !timer daily: formato oficial, sem formulário, com aceite
ditos.clear(); cmd(1, "!timer daily <@2>", [2])
desafio = ARENA.sent[-1]
t("daily: desafio sem formulário, com Aceitar/Recusar", "25:00" in txt(desafio) and "100s" in txt(desafio)
  and [b.label for b in desafio.kw["view"].children] == ["Aceitar", "Recusar"], txt(desafio))
pid = next(k for k, v in B._PENDENTES.items() if v["modo"] == "daily")
it = interacao(1, f"batalha:aceitar:{pid}"); run(B.on_component(BOT, it))
t("só o desafiado aceita", 10 not in B._LUTAS and it.response.privado)
run(B.on_component(BOT, interacao(2, f"batalha:aceitar:{pid}")))
lu = B._LUTAS.get(10)
t("daily começa com 25 min e Ação Rápida 100s/+30s", lu and lu.modo == "daily" and lu.tempo == [1500.0, 1500.0] and lu.rapida == [100, 30])
turno = ARENA.sent[-1]
t("embed do turno: campos por jogador, emojis do bot e ping da vez", turno.kw["content"] == "<@1>" and len(turno.kw["embed"].fields) == 2
  and B.EMO_HP in txt(turno) and B.EMO_CHAKRA in txt(turno) and B.EMO_SUBS in txt(turno) and "❤️" not in txt(turno))
t("arquivo local escrito (com o modo)", '"modo": "daily"' in B.ARQUIVO.read_text())
t("2 lutas no mesmo canal: recusado", "Já existe" in B._livre(10, (5, 6)))
t("jogador em 2 lutas: recusado", "já está em uma batalha" in B._livre(99, (2, 7)))

ditos.clear(); cmd(2, "!pt")
t("!passar fora da vez recusado", ditos and "Não é a sua vez" in ditos[-1])
lu.efeitos.append({"nome": "Veneno", "alvo": 1, "dur": 2, "modo": "geral", "status": "hp", "valor": -300.0})
cmd(1, "!passar")
t("passar: vez muda, embed antigo apagado, novo é o último", lu.vez == 1 and ARENA.apagadas and ARENA.sent[-1].kw["content"] == "<@2>")
t("aviso da Ação Rápida vem antes do embed, discreto", ARENA.sent[-2].kw["content"].startswith("-# ⚡"), ARENA.sent[-2].kw)
t("efeito geral gravou no banco", var(2, "hp") == "700", var(2, "hp"))

# ---------------- efeito: pausa de até 60 s
cmd(2, "!aplicarefeito")
t("!aplicarefeito pausa o relógio", lu.pausada and lu.motivo == "efeito")
t("pausa edita o embed (não envia outro)", ARENA.editadas and "Aplicando um efeito" in ARENA.editadas[-1]["embed"].description)
ditos.clear(); cmd(2, "!passar"); t("passar durante o efeito recusado", "pausada" in ditos[-1])
it = interacao(2, "batalha:formefeito:2:1", {"nome": "Selo", "duracao": "2", "modo": "alvo", "status": "nenhum"})
run(B.on_modal(BOT, it))
t("efeito aplicado: relógio volta na hora", not lu.pausada and lu.efeitos[-1]["nome"] == "Selo" and it.response.editado)
B.PAUSA_EFEITO_S = 0.2
cmd(1, "!aplicarefeito")
t("nova pausa de efeito", lu.pausada and lu.motivo == "efeito")
run(asyncio.sleep(0.4))
t("ninguém aplicou: volta sozinho depois do prazo", not lu.pausada)
lu.efeitos.pop()

# ---------------- pausa de emergência
cmd(2, "!timer pausar forçar")
t("pausar forçar: pausa sem voto", lu.pausada and lu.motivo == "forcada" and lu.pausou == 2)
run(B.atividade(BOT, 1)); t("atividade de outra pessoa não retoma", lu.pausada)
cmd(1, "!aplicarefeito")
t("efeito não desfaz a pausa de emergência", lu.motivo == "forcada")
run(B.atividade(BOT, 2)); t("quem pausou mandou mensagem/reagiu: retoma", not lu.pausada and lu.motivo is None)

# ---------------- votos de pausa
ditos.clear(); cmd(1, "!timer pausar")
t("pausar 1/2 só pede confirmação", not lu.pausada and "confirme" in ditos[-1])
cmd(2, "!timer pausar"); t("pausar 2/2", lu.pausada and lu.motivo == "normal")
ditos.clear(); cmd(2, "!passar"); t("passar pausado recusado", "pausada" in ditos[-1])
cmd(3, "!timer retomar"); t("admin retoma sem voto", not lu.pausada)

# ---------------- reinício: arquivo -> luta pausada
B._LUTAS.clear()
t("restaurar traz a luta (pausada, com o modo)", B.restaurar() == 1 and B._LUTAS[10].pausada and B._LUTAS[10].modo == "daily"
  and B._LUTAS[10].turnos == [1, 0])
lu = B._LUTAS[10]
cmd(3, "!timer retomar")

# ---------------- fim por HP (Daily: dá XP)
lu.historico = [[0, 60.0]] * 20 + [[1, 60.0]] * 20      # luta longa para valer XP
lu.inicio -= 3600
lu.efeitos = [{"nome": "Veneno", "alvo": 1, "dur": 2, "modo": "geral", "status": "hp", "valor": -300.0}]
status(1, 400, 300, 1); status(2, 200, 300, 1)
cmd(2, "!passar")
t("HP + HPextra <= 0 encerra; p1 vence", 10 not in B._LUTAS and lu.fim)
fim = txt(ARENA.sent[-1])
t("resultado: causa, vencedor/perdedor em campos, início → fim", "HP de <@2>" in fim and "🏆 Vencedor\n<@1>" in fim
  and "💀 Perdedor\n<@2>" in fim and "→ **" in fim, fim[:400])
t("log no canal de logs com análise", LOG.sent and "log" in LOG.sent[-1].kw["embed"].title and "média/turno" in txt(LOG.sent[-1]))
t("Daily: XP dado aos dois e limite contado", var(1, "pvp_lutas") == "1" and var(2, "pvp_lutas") == "1" and var(1, "xp") not in (None, "0"))
t("arquivo sem a luta", '"lutas": []' in B.ARQUIVO.read_text())

# ---------------- luta casual: sem XP e fora do limite
status(1, 1000); status(2, 1000)
xp_antes = var(1, "xp")
lu = comecar(modo="casual")
lu.historico = [[0, 60.0]] * 20; lu.inicio -= 3600
cmd(2, "!timer desistir")
fim = txt(ARENA.sent[-1])
t("casual: desistência, o outro vence", "<@2> desistiu" in fim and "🏆 Vencedor\n<@1>" in fim)
t("casual: sem XP e fora do limite", "Luta casual: não dá XP" in fim and var(1, "pvp_lutas") == "1" and var(1, "xp") == xp_antes)
cmd(1, "!timer iniciar <@2>", [2])
t("!timer iniciar = luta casual com formulário", "Configurar luta" in [b.label for b in ARENA.sent[-1].kw["view"].children]
  and "Luta casual" in txt(ARENA.sent[-1]))

# ---------------- limite diário cheio: daily sem XP; anulada não conta
run(BOT.base.upsert_many([("user", "1", "pvp_lutas", "3")]))
lu = comecar()
t("aviso de sem recompensa (antes do embed)", "sem XP" in (ARENA.sent[-2].kw["content"] or ""))
cmd(1, "!timer anular")
t("anular é só admin", 10 in B._LUTAS)
cmd(3, "!timer anular")
t("admin anula: sem XP e sem contar", 10 not in B._LUTAS and var(2, "pvp_lutas") == "1" and "Anulada" in txt(ARENA.sent[-1]))

# ---------------- tempo esgotado
lu = comecar(segundos=1)
run(asyncio.sleep(1.3))
t("relógio zerado encerra sozinho", 10 not in B._LUTAS and "relógio de <@1> zerou" in txt(ARENA.sent[-1]))
t("luta curta: sem XP", "sem XP" in txt(ARENA.sent[-1]))

# ---------------- admin ajusta o relógio; banco fora do ar no fim: anuncia sem XP e não trava
lu = comecar()
cmd(3, "!timer tempo <@2> +5", [2]); t("!timer tempo soma minutos (edita o embed)", lu.tempo[1] == 900, lu.tempo)
_orig = BOT.base.load_scope
async def _quebrado(*a): raise RuntimeError("supabase fora")
BOT.base.load_scope = _quebrado
cmd(1, "!timer desistir")
BOT.base.load_scope = _orig
t("falha ao ler no fim: luta sai e o resultado avisa", 10 not in B._LUTAS and "ninguém recebeu XP" in txt(ARENA.sent[-1]))

# ---------------- atalhos !batalha / !batalhar
t("!batalha e !batalhar são comandos", {"!batalha", "!batalhar"} <= B.COMANDOS)
cmd(1, "!batalhar daily <@2>", [2])
t("!batalhar daily abre o desafio da Daily", "Aceitar" in [b.label for b in ARENA.sent[-1].kw["view"].children] and "Daily" in txt(ARENA.sent[-1]))

# ---------------- tempo padrão (lutas casuais)
cmd(1, "!timer padrao 30"); t("jogador não muda o padrão", run(B.tempo_padrao(BOT)) == 20)
cmd(3, "!timer padrao 30"); t("admin muda o padrão (gravado)", run(B.tempo_padrao(BOT)) == 30 and
                              run(BOT.base.load_scope("server", "pvp")).get("tempo_padrao") == "30")

print(f"\n{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
