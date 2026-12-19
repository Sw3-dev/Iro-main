"""Check automático de chakra (ccpy/chakra_check.py + ExecStore.flush): modos por 1/2 e 1/4 do máximo VERDADEIRO,
modo definitivo só em 1/4, Sábio Divino imune, aviso de desmaio sem repetir e custo zero no Supabase."""
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ccpy.chakra_check import avaliar
from ccpy.loader import sem_manutencao_de_modo
from ccpy.store import ExecStore, MemoryStore

ME, OUTRO = "111", "222"
ok_n = bad = 0
def t(n, c):
    global ok_n, bad
    print(("PASS " if c else "FAIL ") + n); ok_n += bool(c); bad += (not c)

def jogador(chakra, extra=0, **kw):
    d = {"chakra": str(chakra), "chakraextra": str(extra), "chmaximo": "1000", "hpextra": "0", "danoextra": "1", "defesa": "0",
         "modo1": "0", "modo2": "0", "modo3": "0", "modog": "0", "modoum": "nenhum", "mododois": "nenhum"}
    for n in (1, 2):
        d.update({f"chpextra{n}": "-0", f"cchextra{n}": "-0", f"cdanextra{n}": "-0", f"defextra{n}": "-0"})
    d.update({k: str(v) for k, v in kw.items()})
    return d

class Contador(MemoryStore):
    """MemoryStore que conta as idas ao 'banco'."""
    def __init__(self): super().__init__(); self.leituras = self.escritas = 0
    async def load_scope(self, s, i): self.leituras += 1; return await super().load_scope(s, i)
    async def upsert_many(self, rows): self.escritas += 1; self.ultimas = list(rows); return await super().upsert_many(rows)

def com_modos(chakra, **kw):
    base = dict(modo1="1", modoum="Primário", chpextra1="-100", cchextra1="-0", cdanextra1="-0.1", defextra1="-10",
                modo2="1", mododois="Secundário", chpextra2="-300", cchextra2="-0", cdanextra2="-0.2", defextra2="-20",
                hpextra="400", chakraextra="0", danoextra="1.3", defesa="30")
    base.update(kw)
    return jogador(chakra, **base)

async def main():
    # --- regras puras ---
    m, a = avaliar(com_modos(900, chakraextra="0"))
    t("acima da metade: nada acontece", m == {} and a == [])
    m, a = avaliar(com_modos(500, chakraextra="0"))
    t("== metade do MÁXIMO VERDADEIRO: modo 2 desativa, modo 1 continua", m.get("modo2") == "0" and m.get("mododois") == "nenhum" and "modo1" not in m)
    t("...buffs do modo 2 devolvidos (contra-variáveis somadas e zeradas)", m["hpextra"] == "100" and m["danoextra"] == "1.1" and m["defesa"] == "10" and m["chpextra2"] == "-0")
    t("...e o aviso fala em modo 2", a == ["METADE DO CHAKRA MÁXIMO ALCANÇADO, MODO 2 DESATIVADO!"])
    # o limite NÃO é o chakramáximo base (antes da raça/limite)
    d = com_modos(400, chakraextra="0", chakramáximo="400", metadechakramax="200", umquartochakramax="100")
    m, _ = avaliar(d)
    t("usa CHmaximo (1000), não os limites base gravados (400/200/100)", m.get("modo2") == "0")
    m, a = avaliar(com_modos(200, chakraextra="0"))
    t("em 1/4: modo 2 e modo 1 caem juntos, 2 avisos", m["modo1"] == "0" and m["modo2"] == "0" and len(a) == 2)
    t("...devolve os dois buffs: hp 400-300-100=0, dano 1.3-.2-.1=1", m["hpextra"] == "0" and m["danoextra"] == "1" and m["defesa"] == "0")
    m, a = avaliar(com_modos(200, chakraextra="300", cchextra1="-50", cchextra2="-250"))
    t("tirar o buff de chakra do modo 2 pode empurrar o total para 1/4 e derrubar o modo 1 na mesma passada", m.get("modo1") == "0" and m.get("modo2") == "0")
    m, a = avaliar(jogador(100, modo1="1", cchextra1="-30", chakraextra="30", modoum="X"))
    t("só modo 1 ativo em 1/4 desativa o modo 1", m.get("modo1") == "0" and m["chakraextra"] == "0" and len(a) == 1)
    m, a = avaliar(jogador(100, chmaximo="0", modo1="1", cchextra1="-30"))
    t("sem CHmaximo gravado: não mexe em modo", "modo1" not in m)

    # --- modo definitivo ---
    d = com_modos(400, chakraextra="0", modo3="1", modotres="Definitivo")
    m, a = avaliar(d)
    t("definitivo: em 1/2 NADA desativa", m == {} and a == [])
    m, a = avaliar(com_modos(260, chakraextra="0", modo3="1", modotres="Definitivo"))
    t("definitivo: acima de 1/4 (260 > 250) continua ativo", "modo3" not in m)
    m, a = avaliar(com_modos(250, chakraextra="0", modo3="1", modotres="Definitivo", chmaximo="1100"))
    t("definitivo: 250 <= 1100/4 (275) desativa TUDO", all(m.get(k) == "0" for k in ("modo1", "modo2", "modo3", "modog")) and m["modotres"] == "nenhum")
    t("...com um único aviso de modo definitivo", a == ["UM QUARTO DO CHAKRA MÁXIMO ALCANÇADO, MODO DEFINITIVO DESATIVADO!"])
    m, a = avaliar(jogador(100, chmaximo="30000", modo1="1", modo2="1", modog="1", modogigante="Gigante", chpextrag="-5000", chakraextra="5500", cchextrag="-5500", hpextra="5000"))
    t("modo gigante (modoG): devolve os buffs da contra-variável G", m["modog"] == "0" and m["hpextra"] == "0" and m["chakraextra"] == "0")
    m, _ = avaliar(com_modos(10, chakraextra="0", sabiodivino="1", modo3="1"))
    t("Sábio Divino nunca desativa por chakra", "modo3" not in m and "modo1" not in m)

    # --- desmaio ---
    m, a = avaliar(jogador(0))
    t("chakra 0: desmaia uma vez", m.get(("desmaiochakra")) == "1" and len(a) == 1 and "DESMAIOU" in a[0])
    m, a = avaliar(jogador(0, desmaiochakra="1"))
    t("já desmaiado: não repete o aviso", m == {} and a == [])
    m, a = avaliar(jogador(-50, chakraextra="30"))
    t("chakra + extra <= 0 (negativo) também desmaia", m.get("desmaiochakra") == "1")
    m, a = avaliar(jogador(300, desmaiochakra="1"))
    t("recuperou chakra: a flag continua (só o !resetstatus rearma o aviso)", m == {} and a == [])
    import reset_status
    t("!resetstatus zera a flag e rearma o aviso", reset_status.calcular({}, 1)["desmaiochakra"] == "0")

    # --- no ExecStore: custo no Supabase ---
    base = Contador()
    await base.upsert_many([("user", ME, k, v) for k, v in com_modos(900, chakraextra="0").items()])
    base.leituras = base.escritas = 0
    st = ExecStore(base, uid=ME, label="!gasto")
    await st.set("user", ME, "chakra", "450")
    await st.flush()
    leituras, escritas = base.leituras, base.escritas
    d = await base.load_scope("user", ME)
    t("flush: gasto que cruza a metade desativa o modo 2 e avisa", d["modo2"] == "0" and d["modo1"] == "1" and st.avisos == [(ME, "METADE DO CHAKRA MÁXIMO ALCANÇADO, MODO 2 DESATIVADO!")])
    t("flush: 1 leitura e 1 escrita (a mesma do comando; nada extra)", leituras == 1 and escritas == 1)
    t("flush: o registro do !anular continua junto", any(r[2] == "ultimogasto" for r in base.ultimas))
    base.escritas = 0
    st = ExecStore(base, uid=ME, label="!gasto")
    await st.set("user", ME, "chakra", "440")
    await st.flush()
    t("gasto seguinte sem cruzar limite: só chakra + registro (sem linhas de modo)", st.avisos == [] and not any(r[2] in ("modo2", "modo1", "danoextra") for r in base.ultimas) and base.escritas == 1)
    base.escritas = 0
    st = ExecStore(base, uid=ME, label="!outro")
    await st.set("user", ME, "xp", "5")
    await st.flush()
    t("comando que não mexe em chakra: o check nem roda", st.avisos == [] and len(base.ultimas) == 1)
    # outro jogador (alvo) carregado na execução também é checado, sem ler mais nada
    await base.upsert_many([("user", OUTRO, k, v) for k, v in jogador(900).items()])
    st = ExecStore(base, uid=ME, label="!golpe")
    await st.set("user", OUTRO, "chakra", "0")
    await st.flush()
    t("alvo que zera o chakra desmaia (aviso no id dele)", st.avisos and st.avisos[0][0] == OUTRO and (await base.load_scope("user", OUTRO))["desmaiochakra"] == "1")

    # --- !status do CC perde só o bloco de modo ---
    code = "A\n// mantimento de modo por chakra\nBLOCO\n// mantimento de modo por chakra\nB"
    t("loader: tira só o trecho entre as marcas", sem_manutencao_de_modo(code) == "A\n\nB")
    t("loader: sem as duas marcas não mexe", sem_manutencao_de_modo("A\n// mantimento de modo por chakra\nB") == "A\n// mantimento de modo por chakra\nB")

    print(f"\n{ok_n}/{ok_n + bad} passaram")
    return bad == 0

if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
