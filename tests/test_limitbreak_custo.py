"""Custo do Limit Break: Limite 1 e 2 sem patente = +50%; Unlimited (3) sem Anbu ou mais alto = +100% (20 por nível)."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import limitbreak as LB

res = []


def t(n, c):
    print(("PASS " if c else "FAIL ") + n)
    res.append(bool(c))


t("com patente: 10 por nível em qualquer limite", all(LB.custo(33, True, k) == 330 for k in (1, 2, 3)))
t("Limite 1 sem patente: +50%", LB.custo(10, False, 1) == 150 and LB.acrescimo(1) == "+50%")
t("Limite 2 sem patente: +50%", LB.custo(10, False, 2) == 150 and LB.acrescimo(2) == "+50%")
t("Unlimited sem patente: 20 por nível", LB.custo(10, False, 3) == 200 and LB.custo(33, False, 3) == 660 and LB.acrescimo(3) == "+100%")
Membro = type("M", (), {})


def membro(*ids):
    m = Membro()
    m.roles = [type("R", (), {"id": i})() for i in ids]
    return m


ANBU, CAPITAO = 1134285249862443048, 1134285250516750388
t("Anbu cumpre o Unlimited", LB.patente_do(membro(ANBU), 3) == "Anbu")
t("patente mais alta (Capitão Anbu) também cumpre", LB.patente_do(membro(CAPITAO), 3) == "Capitão Anbu")
t("Jounnin (limite 2) não cumpre o Unlimited", LB.patente_do(membro(1134285247027085454), 3) is None)
print(f"{sum(res)}/{len(res)} passaram")
sys.exit(0 if all(res) else 1)
