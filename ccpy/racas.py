"""Raças: limites dos multiplicadores e arredondamento dos status depois do buff de raça.

O bônus de raça é aplicado pelo comando Reset Status do CC (`$multi[$getuservar[HP];1.10]`). Para o JSON do CC ficar
intocado, o interpretador chama as funções daqui quando roda um comando listado em COMANDOS_COM_RACA:
  - o multiplicador é limitado ao menor/maior valor da TABELA (nada fora disso passa);
  - o resultado é arredondado para inteiro (nada de HP 3360.5).
A TABELA é a fonte da verdade dos valores (tests/test_racas.py confere o Reset Status contra ela) e serve ao ajuste de HP/Chakra quando o nível muda de faixa.
"""
from .util import js_round

COMANDOS_COM_RACA = {"KbCPn"}      # token do Reset Status (!rs)

# FONTE DA VERDADE das raças (chave do cargo próprio em natives.ROLES). Multiplicadores e extras EXATOS, conforme a staff definiu.
#   def/hp/chakra = multiplicador;  def_inata/chakra_inato = soma fixa (aplicada ANTES do multiplicador, como no Reset Status);
#   dano_inato = soma no danoextra (força inata).
TABELA = {
    "humano":     {"role": 1476212093781938217, "def": 1.10, "hp": 1.10, "chakra": 1.10, "def_inata": 500},
    "homemcobra": {"role": 1476212301257244772, "def": 1.25, "hp": 1.05, "chakra": 1.05, "def_inata": 1000},
    "homempeixe": {"role": 1476213325850349618, "def": 1.05, "hp": 1.05, "chakra": 1.25, "def_inata": 500, "chakra_inato": 5000},
    "mecha":      {"role": 1476213125484380180, "def": 1.05, "hp": 0.90, "chakra": 1.35, "def_inata": 500},
    "marionete":  {"role": 1476213982183428106, "def": 1.05, "hp": 1.35, "chakra": 0.90, "def_inata": 500},
    "wendigo":    {"role": 1476213585267920980, "def": 1.10, "hp": 1.10, "chakra": 1.10, "def_inata": 500, "dano_inato": 0.15},
    "otsutsuki":  {"role": 1476213406888366212, "def": 1.10, "hp": 1.10, "chakra": 1.50, "def_inata": 500},
}
RACAS = {k: {"hp": v["hp"], "chakra": v["chakra"]} for k, v in TABELA.items()}

# Limite de um multiplicador de raça = menor e maior valor da tabela (0,90 a 1,50). Nada fora disso passa.
_TODOS = [v[c] for v in TABELA.values() for c in ("def", "hp", "chakra")]
MULT_MIN, MULT_MAX = min(_TODOS), max(_TODOS)


def limitar(mult):
    """Multiplicador dentro de MULT_MIN..MULT_MAX (NaN vira 1)."""
    if mult != mult:
        return 1.0
    return max(MULT_MIN, min(MULT_MAX, mult))


def arredondar(valor):
    """Inteiro, meio para cima (igual ao Math.round do CC)."""
    if valor != valor or valor in (float("inf"), float("-inf")):
        return valor
    return js_round(valor)


def multiplicar(base, mult):
    """base × multiplicador limitado, arredondado para inteiro."""
    return arredondar(base * limitar(mult))


def mult_da_raca(chaves, stat):
    """Multiplicador de `stat` ('hp' ou 'chakra') da raça entre as chaves de cargo do jogador; 1.0 se não tiver raça."""
    for k in chaves:
        if k in RACAS:
            return RACAS[k][stat]
    return 1.0
