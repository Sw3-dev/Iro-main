"""Loja do bot: !shop (botões Comprar / Avançar), estoque, pagamento em S-Ryo / S-Token, comprovantes e entrega por staff.

Arquivos:
  leth_stock.py → SEU catálogo (id, nome, quantidade, valor). Este módulo só LÊ; nunca altera esse arquivo.
                As categorias vêm dos comentários "# Categoria" que você já escreveu lá.
Onde ficam os dados (mesmo Supabase / vars.json das outras variáveis):
  estoque atual ........ tabela leth_shop_stock (item_id, nome, quantidade, valor, ativo, vendidos, entregues, ...).
                         Na 1ª vez o bot copia o leth_stock.py para a tabela (e aproveita o antigo leth_stock_<id>, se existir).
                         Depois a QUANTIDADE vive na tabela; nome e valor continuam vindo do leth_stock.py.
  histórico ............ tabela leth_shop_log (compras, entregas, remoções e ajustes de estoque)
  itens do jogador ..... escopo "user",   variável             leth_shop_<id>    (quantas unidades ele tem)
  saldos ............... escopo "user",   variáveis            sryo  e  s-token   (as mesmas dos comandos !addsryo / !addstoken)
.env:
  LETH_SHOP_RECEIPT_CHANNELS = IDs de canais (vírgula) que recebem o comprovante — podem ser de OUTRO servidor onde o bot esteja.
  LETH_STOCK_CHANNELS   = IDs de canais que recebem o aviso de "estoque esgotado" (se vazio, usa os do comprovante).
  LETH_SHOP_PLAYER_CATEGORY = ID de uma CATEGORIA: o bot cria ali o canal de comprovantes de cada jogador (precisa de "Gerenciar canais").
Comprovante: vai SÓ para o canal do jogador (definido com !setcomprovante ou criado na categoria acima).
  Se o jogador ainda não tem canal (ou o envio falhar), cai nos canais de LETH_SHOP_RECEIPT_CHANNELS e, por último, no canal onde foi usado.
Regras:
  valor = preço total; pode ser pago em S-Ryo, S-Token ou dividido entre os dois (1 S-Ryo = 1 S-Token).
  valor 0 → item não está à venda (staff ainda pode entregar com !daritem).
"""
import asyncio
import logging
import os
import re
import secrets
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import discord

import leth_stock as _estoque_mod
from ccpy.util import fmt, is_number, num

log = logging.getLogger("ccpy.leth_shop")

ESTOQUE = _estoque_mod.estoque          # {"001": {"nome":…, "quantidade":…, "valor":…}, …}
EXPIRA = 120                            # segundos até as mensagens de interação sumirem
VAR_SRYO, VAR_STOKEN = "sryo", "s-token"
ESCOPO, SID = "server", "leth_shop"          # onde fica o estoque (global: vale para qualquer servidor)
COR = 0xFFBA15
COMANDOS = {"!shop", "!daritem", "!esgotados", "!setestoque", "!addestoque", "!inventario", "!inventário",
            "!setcomprovante", "!criarcanal", "!removeritem", "!historico", "!histórico", "!ajudaloja", "!lojaajuda"}
VAR_CANAL = "leth_shop_canal"           # user: ID do canal de comprovantes daquele jogador

_LOCK = asyncio.Lock()                  # uma compra por vez mexe no estoque (evita vender a mesma última unidade 2x)


# ------------------------------------------------------------------ catálogo / categorias
def _sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().strip()


def _ler_categorias():
    """[(nome, [ids])] na ordem do arquivo. Categoria = último comentário '# …' antes do item. Vazias são ignoradas."""
    item_re = re.compile(r'^\s*"(\d+)"\s*:')
    cats, atual = {}, "Outros"
    for linha in Path(_estoque_mod.__file__).read_text("utf-8").splitlines():
        s = linha.strip()
        if s.startswith("#"):
            nome = s.lstrip("#").strip()
            if nome and '"' not in nome:
                atual = nome
            continue
        m = item_re.match(linha)
        if m and m.group(1) in ESTOQUE:
            cats.setdefault(atual, []).append(m.group(1))
    achados = {i for ids in cats.values() for i in ids}
    resto = [i for i in ESTOQUE if i not in achados]
    if resto:
        cats.setdefault("Outros", []).extend(resto)
    return [(n, ids) for n, ids in cats.items() if ids]



def norm_id(txt):
    d = re.sub(r"\D", "", txt or "")
    return d.zfill(3) if d else None


def nome_item(iid):
    if iid in NOMES:
        return NOMES[iid]
    s = str(ESTOQUE[iid]["nome"]).strip()
    return s[:1].upper() + s[1:]


def preco(iid):
    return int(num(str(ESTOQUE[iid].get("valor", 0))) or 0)


def _n(x):
    return f"{int(x):,}".replace(",", ".")


# ------------------------------------------------------------------ leitura do estado
def _qtd(vars_, iid):
    v = vars_.get(f"leth_stock_{iid}")
    return int(num(v)) if v is not None and is_number(str(v)) else int(ESTOQUE[iid].get("quantidade", 0))


def _saldo(vars_, nome):
    v = vars_.get(nome)
    return num(v) if v is not None and is_number(str(v)) else 0.0


def _agora():
    return datetime.now(timezone.utc).isoformat()


async def _sync(base):
    """1x por execução: garante uma linha na tabela leth_shop_stock para cada item do leth_stock.py e mantém nome/valor em dia."""
    if getattr(base, "_leth_sync", False):
        return
    rows = await base.stock_list()
    legado = await base.load_scope(ESCOPO, SID)               # estoque antigo (leth_stock_<id>), aproveitado uma única vez
    novos = []
    for iid, d in ESTOQUE.items():
        nome, valor = str(d["nome"]).strip(), preco(iid)
        row = rows.get(iid)
        if row is None:
            q = legado.get(f"leth_stock_{iid}")
            q = int(num(q)) if q is not None and is_number(str(q)) else int(num(str(d.get("quantidade", 0))) or 0)
            novos.append({"item_id": iid, "nome": nome, "quantidade": max(q, 0), "valor": valor, "ativo": valor > 0,
                          "vendidos": 0, "entregues": 0, "atualizado_em": _agora(), "atualizado_por": "sync"})
        elif row.get("nome") != nome or num(str(row.get("valor") or 0)) != valor:      # catálogo mudou no leth_stock.py
            await base.stock_update(iid, {"nome": nome, "valor": valor, "ativo": valor > 0,
                                          "atualizado_em": _agora(), "atualizado_por": "sync"})
    if novos:
        await base.stock_upsert(novos)
    base._leth_sync = True


async def _stock_rows(base):
    await _sync(base)
    return await base.stock_list()


def _vars_de(rows):
    return {f"leth_stock_{i}": str(r.get("quantidade", 0)) for i, r in rows.items()}


async def _stock_vars(base):
    """Estoque no formato {"leth_stock_005": "99", ...} (é o que _qtd() lê)."""
    return _vars_de(await _stock_rows(base))


def _ids(nome):
    return [int(x) for x in re.findall(r"\d{15,21}", os.environ.get(nome, ""))]


def canais_comprovante():
    return _ids("LETH_SHOP_RECEIPT_CHANNELS")


def canais_estoque():
    return _ids("LETH_STOCK_CHANNELS") or canais_comprovante()


def erro_item(iid, stock):
    """None se pode comprar; senão, o motivo."""
    if iid is None or iid not in ESTOQUE:
        return "Esse ID não existe na loja. Veja o número em `código` na listagem (ex.: `005`)."
    if preco(iid) <= 0:
        return f"**{nome_item(iid)}** não está à venda."
    if _qtd(stock, iid) <= 0:
        return f"**{nome_item(iid)}** está **esgotado**."
    return None


# ------------------------------------------------------------------ transação (compra e entrega)
class ErroLoja(Exception):
    pass


async def _gravar(base, rows, tentativas=3):
    """upsert_many com novas tentativas. Os valores são ABSOLUTOS (não somam), então repetir é seguro."""
    for i in range(tentativas):
        try:
            return await base.upsert_many(rows)
        except Exception as ex:
            if i == tentativas - 1:
                raise
            log.warning("loja: gravação falhou (tentativa %d/%d): %s", i + 1, tentativas, ex)
            await asyncio.sleep(0.4 * (i + 1))


async def _foi_cobrado(base, uid, sr, stk, pago_sryo, pago_stoken):
    """True/False conforme o saldo real no banco; None se não deu para ler."""
    try:
        us = await base.load_scope("user", uid)
    except Exception:
        return None
    return _saldo(us, VAR_SRYO) != sr or _saldo(us, VAR_STOKEN) != stk


async def _desfazer(bot, cod, iid, uid, item0, saldo0, antes, vend0, entr0):
    """Devolve item e estoque ao que eram. Se não conseguir devolver o item, o estoque NÃO é devolvido (ficaria vendido em dobro)
    e a staff é avisada pelo log de erro."""
    try:
        await _gravar(bot.base, [("user", uid, f"leth_shop_{iid}", fmt(item0))])
    except Exception:
        log.error("loja %s: NÃO consegui desfazer o item %s de <@%s>. O jogador ficou com o item sem ser cobrado; "
                  "estoque mantido em baixa. Ajuste com !removeritem.", cod, iid, uid)
        return
    try:
        await bot.base.stock_update(iid, {"quantidade": antes, "vendidos": vend0, "entregues": entr0})
    except Exception:
        log.error("loja %s: item %s desfeito, mas NÃO consegui devolver o estoque (deveria ser %s). Use !setestoque.",
                  cod, iid, antes)


async def transacao(bot, uid, iid, qtd, pago_sryo=0, pago_stoken=0, *, cobrar=True, forcar=False, staff=None):
    """Compra (cobrar=True) ou entrega de staff (cobrar=False). Tudo ou nada: valida, tira do estoque, entrega e só então cobra.
    Falha em qualquer etapa desfaz as anteriores (rollback); na dúvida sobre a cobrança o jogador fica com o item, nunca perde o dinheiro."""
    if iid not in ESTOQUE:
        raise ErroLoja("Esse item não existe.")
    qtd = int(qtd)
    if qtd < 1:
        raise ErroLoja("A quantidade precisa ser 1 ou mais.")
    uid = str(uid)
    total = preco(iid) * qtd
    async with bot.locks.setdefault(int(uid), asyncio.Lock()):      # mesma trava dos comandos do CC (saldo não corre em paralelo)
        async with _LOCK:
            linhas = await _stock_rows(bot.base)
            st = _vars_de(linhas)
            us = await bot.base.load_scope("user", uid)
            antes = _qtd(st, iid)
            sr, stk = _saldo(us, VAR_SRYO), _saldo(us, VAR_STOKEN)
            if cobrar:
                if preco(iid) <= 0:
                    raise ErroLoja(f"{nome_item(iid)} não está à venda.")
                if antes <= 0:
                    raise ErroLoja(f"{nome_item(iid)} está esgotado.")
                if qtd > antes:
                    raise ErroLoja(f"Só restam {antes} de {nome_item(iid)}.")
                if pago_sryo < 0 or pago_stoken < 0 or abs(pago_sryo + pago_stoken - total) > 1e-9:
                    raise ErroLoja("O pagamento não cobre o valor total.")
                if sr < pago_sryo:
                    raise ErroLoja(f"S-Ryo insuficiente (você tem {_n(sr)}).")
                if stk < pago_stoken:
                    raise ErroLoja(f"S-Token insuficiente (você tem {_n(stk)}).")
            elif antes < qtd and not forcar:
                raise ErroLoja(f"Estoque insuficiente: restam {antes} de {nome_item(iid)}. Use `forcar` para entregar mesmo assim.")
            depois = max(0, antes - qtd)
            lin = linhas.get(iid, {})
            vend0, entr0 = int(num(str(lin.get("vendidos") or 0))), int(num(str(lin.get("entregues") or 0)))
            item0 = _saldo(us, f"leth_shop_{iid}")
            cod = _codigo()
            try:
                # Ordem pensada para o jogador nunca pagar sem receber (o S-Ryo/S-Token ficam em tabela diferente do item):
                #   1) estoque  2) item entregue  3) cobrança  4) contadores.
                # Falha antes da cobrança: desfaz tudo e nada é cobrado. Cobrança incerta: confere o saldo real antes de decidir.
                await bot.base.stock_update(iid, {
                    "quantidade": depois, "atualizado_em": _agora(), "atualizado_por": str(staff or uid),
                    "vendidos": vend0 + (qtd if cobrar else 0), "entregues": entr0 + (0 if cobrar else qtd)})
            except Exception:
                log.exception("loja %s: falha ao tirar do estoque (nada foi cobrado)", cod)
                raise ErroLoja("Não consegui concluir a compra agora. **Nada foi cobrado.** Tente de novo em instantes.")
            try:
                await _gravar(bot.base, [("user", uid, f"leth_shop_{iid}", fmt(item0 + qtd))])        # ENTREGA do item
            except Exception:
                log.exception("loja %s: falha ao entregar o item (nada foi cobrado)", cod)
                await _desfazer(bot, cod, iid, uid, item0, None, antes, vend0, entr0)
                raise ErroLoja("Não consegui concluir a compra agora. **Nada foi cobrado.** Tente de novo em instantes.")
            if cobrar:
                dinheiro = []
                if pago_sryo:
                    dinheiro.append(("user", uid, VAR_SRYO, fmt(sr - pago_sryo)))
                if pago_stoken:
                    dinheiro.append(("user", uid, VAR_STOKEN, fmt(stk - pago_stoken)))
                try:
                    await _gravar(bot.base, dinheiro)                                                  # COBRANÇA
                except Exception:
                    log.exception("loja %s: falha na cobrança de %s", cod, uid)
                    cobrou = await _foi_cobrado(bot.base, uid, sr, stk, pago_sryo, pago_stoken)
                    if cobrou is False:        # saldo intacto: desfaz item e estoque
                        await _desfazer(bot, cod, iid, uid, item0, (sr, stk), antes, vend0, entr0)
                        raise ErroLoja("Não consegui concluir a compra agora. **Nada foi cobrado.** Tente de novo em instantes.")
                    if cobrou is None:         # não deu para conferir: o jogador fica com o item (nunca perde o dinheiro) e a staff é avisada
                        log.error("loja %s: COBRANÇA INCERTA de <@%s> (%s S-Ryo + %s S-Token por %sx %s). O item foi entregue; "
                                  "confira o saldo do jogador.", cod, uid, pago_sryo, pago_stoken, qtd, iid)
                    # cobrou is True: a gravação chegou ao banco apesar do erro → segue como compra normal
            extra = [("user", uid, "leth_shop_compras", fmt(_saldo(us, "leth_shop_compras") + 1)),
                     ("user", uid, "leth_shop_gasto_sryo", fmt(_saldo(us, "leth_shop_gasto_sryo") + pago_sryo)),
                     ("user", uid, "leth_shop_gasto_stoken", fmt(_saldo(us, "leth_shop_gasto_stoken") + pago_stoken))] if cobrar \
                else [("user", uid, "leth_shop_entregas", fmt(_saldo(us, "leth_shop_entregas") + 1))]
            try:
                await _gravar(bot.base, extra)                                                       # contadores (só estatística)
            except Exception:
                log.warning("loja %s: contadores do jogador %s não gravados (compra concluída)", cod, uid)
    r = {"codigo": cod, "tipo": "compra" if cobrar else "entrega", "uid": int(uid),
            "iid": iid, "nome": nome_item(iid), "qtd": qtd, "total": total if cobrar else 0,
            "pago_sryo": pago_sryo if cobrar else 0, "pago_stoken": pago_stoken if cobrar else 0,
            "antes": antes, "depois": depois, "esgotou": antes > 0 and depois == 0,
            "saldo_sryo": sr - (pago_sryo if cobrar else 0), "saldo_stoken": stk - (pago_stoken if cobrar else 0),
            "ts": datetime.now(timezone.utc)}
    await _registrar(bot, r, staff)
    return r


async def _log(bot, **row):
    """Grava no histórico (Supabase: leth_shop_log). Se falhar, o que já foi feito NÃO é desfeito: só avisa no log."""
    try:
        await bot.base.add_shop_log(row)
    except Exception as ex:
        log.warning("loja: histórico NÃO gravado (%s). Rodou o SQL da tabela leth_shop_log? %s", row.get("codigo"), ex)


def _codigo():
    return secrets.token_hex(3).upper()


async def _registrar(bot, r, staff=None):
    await _log(bot, codigo=r["codigo"], tipo=r["tipo"], user_id=str(r["uid"]), staff_id=str(staff) if staff else None,
               item_id=r["iid"], item_nome=r["nome"], quantidade=r["qtd"], valor_total=r["total"],
               pago_sryo=r["pago_sryo"], pago_stoken=r["pago_stoken"], estoque_antes=r["antes"], estoque_depois=r["depois"])


async def ajustar_estoque(bot, iid, valor, relativo, staff=None):
    """Staff: define (relativo=False) ou soma (relativo=True) o estoque. Devolve (antes, depois). Fica no histórico (tipo 'estoque')."""
    async with _LOCK:
        antes = _qtd(_vars_de(await _stock_rows(bot.base)), iid)
        depois = max(0, antes + valor if relativo else valor)
        await bot.base.stock_update(iid, {"quantidade": depois, "atualizado_em": _agora(), "atualizado_por": str(staff or "")})
    await _log(bot, codigo=_codigo(), tipo="estoque", user_id=None, staff_id=str(staff) if staff else None, item_id=iid,
               item_nome=nome_item(iid), quantidade=abs(depois - antes), valor_total=0, pago_sryo=0, pago_stoken=0,
               estoque_antes=antes, estoque_depois=depois, obs=f"soma {valor:+d}" if relativo else f"define {valor}")
    return antes, depois


async def remover_item(bot, uid, iid, qtd, *, devolver=False, staff=None):
    """Staff: tira `qtd` unidades do inventário do jogador (opcional: devolve ao estoque). Registra no histórico."""
    if iid not in ESTOQUE:
        raise ErroLoja("Esse item não existe.")
    qtd = int(qtd)
    if qtd < 1:
        raise ErroLoja("A quantidade precisa ser 1 ou mais.")
    uid = str(uid)
    async with bot.locks.setdefault(int(uid), asyncio.Lock()):
        async with _LOCK:
            us = await bot.base.load_scope("user", uid)
            tem = int(_saldo(us, f"leth_shop_{iid}"))
            if tem < qtd:
                raise ErroLoja(f"<@{uid}> só tem {tem} de {nome_item(iid)} no inventário.")
            linhas = await _stock_rows(bot.base)
            antes = _qtd(_vars_de(linhas), iid)
            depois = antes + qtd if devolver else antes
            if devolver:
                await bot.base.stock_update(iid, {"quantidade": depois, "atualizado_em": _agora(), "atualizado_por": str(staff or "")})
                try:
                    await bot.base.upsert_many([("user", uid, f"leth_shop_{iid}", fmt(tem - qtd))])
                except Exception:
                    await bot.base.stock_update(iid, {"quantidade": antes})
                    raise
            else:
                await bot.base.upsert_many([("user", uid, f"leth_shop_{iid}", fmt(tem - qtd))])
    r = {"codigo": _codigo(), "tipo": "remocao", "uid": int(uid), "iid": iid, "nome": nome_item(iid), "qtd": qtd,
         "restante": tem - qtd, "devolver": devolver, "antes": antes, "depois": depois}
    await _log(bot, codigo=r["codigo"], tipo="remocao", user_id=uid, staff_id=str(staff) if staff else None, item_id=iid,
               item_nome=r["nome"], quantidade=qtd, valor_total=0, pago_sryo=0, pago_stoken=0,
               estoque_antes=antes, estoque_depois=depois, obs="devolvido ao estoque" if devolver else "não devolvido ao estoque")
    return r


# ------------------------------------------------------------------ APARÊNCIA DA LOJA (pode editar à vontade)
# Nome mostrado de cada item. É só visual: o leth_stock.py não é alterado. Sem entrada aqui, usa o nome do estoque.
NOMES = {
    "001": "Células Otsutsuki", "002": "Clã a escolha", "003": "Experimento Jashin", "004": "Fanmade a escolha",
    "005": "Tubo de Células", "066": "Hiramekarei",
    "072": "Pergaminho de KKG Elemental", "073": "Pergaminho Elementar",
    "074": "Pergaminho Gamamaru", "075": "Pergaminho Katsuyu", "076": "Pergaminho Hakuja", "077": "Pergaminho Enma",
    "087": "Prodígio", "088": "Colírio", "089": "Pílula da Especialidade", "090": "Soro da Especialidade",
    "091": "Pílula de Troca Equivalente",
}
# O "( Emoji )" de cada item. Ex.: "005": "<:tubo:123456789012345678>" ou "🧪". Sem entrada = não mostra nada.
EMOJIS_ITEM = {}

_DIV = " ׅ𖥔────────────────────── ׅ𖥔"
# Cada loja tem título, abertura (só na 1ª página dela) e seções: (emoji, título, [(subtítulo, categoria do leth_stock.py)]).
# A "categoria do leth_stock.py" é o comentário "# …" do estoque, sem acento e em minúsculas.
# Seção sem itens aparece como "*???*". Categoria do estoque que não esteja aqui entra no fim da loja de itens (nada some).
LOJAS = [
    {"titulo": "# Lojinha da Lethfumi 🤖", "agrupar": False,
     "abertura": [_DIV, "",
                  "୧ ׅ𖥔 — Seja bem vindo a nossa humilde loja de artigos ninjas! Aqui é possível obter todos os tipos de itens de combate.", "",
                  "୧ ׅ𖥔 — Os ítens são organizados por Nome,Id, quantidade e valor", "", _DIV],
     "secoes": [("🧬", "Genética", [(None, "geneticos")]),
                ("🥋", "Arte Marcial", [("Espada", "estilos espada"), ("Taijutsu", "estilo taijutsu")]),
                ("🏹", "Armas Ninjas", [(None, "armas ninjas"), (None, "armas dos 6 caminhos")]),
                ("🌋", "Elementais", [(None, "pergaminho elementais")]),
                ("🏵️", "Arte Sabia", [(None, "arte sabia")]),
                ("⚫", "Arte Inane", [(None, "arte inane")]),
                ("🦊", "Bijuus", [(None, "bijuus")]),
                ("🆙", "Upgrades", [(None, "upgrades")])]},
    {"titulo": "# — [ 📜 ] Loja de Técnicas", "agrupar": True,
     "abertura": ["𖥔────────────────────── ׅ𖥔", "",
                  "୧ ׅ𖥔 — Seja bem vindo a nossa humilde loja de artigos ninjas! Aqui é possível obter todos os tipos de técnicas... Ao menos aquelas permitidas.", "",
                  "୧ ׅ𖥔 —Os ítens são organizados por Nome,Id, quantidade e valor.", "", _DIV],
     "secoes": [("", f"Rank {r}", [(None, f"rank {r.lower()}")]) for r in ("E", "D", "C", "B", "A", "S", "—")]},
]
LIMITE = 3400      # caracteres por página (o embed aceita 4096); página maior é dividida sozinha


def linha_item(iid, stock):
    """- Nome Emoji | ID | Quantidade | Valor"""
    p, q = preco(iid), _qtd(stock, iid)
    nome = f"{nome_item(iid)} {EMOJIS_ITEM.get(iid, '')}".strip()
    qtd, val = ("—", "Indisponível") if p <= 0 else ("Esgotado" if q <= 0 else str(q), _n(p))
    return f"- {nome} | `{iid}` | {qtd} | {val}"


def _linhas_secao(sec, stock):
    out, total = [f"## [ {sec['emoji']} ] {sec['titulo']}" if sec["emoji"] else f"## [  ] {sec['titulo']}"], 0
    for sub, ids in sec["subs"]:
        if sub and ids:
            out.append(f"### {sub}")
        out += [linha_item(i, stock) for i in ids]
        total += len(ids)
    return out + ([] if total else ["- *???*"])


def _texto(pg, stock):
    loja = LOJAS[pg["loja"]]
    linhas = [loja["titulo"], *(loja["abertura"] if pg["primeira"] else [_DIV])]
    for sec in pg["secoes"]:
        linhas += ["", *_linhas_secao(sec, stock)]
    return "\n".join(linhas)


def _cortar(sec, loja):
    """Seção grande demais para uma página → duas, com o mesmo cabeçalho (a 2ª ganha '(cont.)')."""
    if len(_texto({"loja": loja, "primeira": False, "secoes": [sec]}, {})) <= LIMITE:
        return [sec]
    pares = [(sub, i) for sub, ids in sec["subs"] for i in ids]
    if len(pares) < 2:
        return [sec]
    meio = len(pares) // 2

    def de(ps, titulo):
        subs = []
        for sub, i in ps:
            if subs and subs[-1][0] == sub:
                subs[-1][1].append(i)
            else:
                subs.append((sub, [i]))
        return {"emoji": sec["emoji"], "titulo": titulo, "subs": subs}
    return _cortar(de(pares[:meio], sec["titulo"]), loja) + _cortar(de(pares[meio:], sec["titulo"] + " (cont.)"), loja)


def _montar():
    """Páginas da loja: [{"loja": n, "primeira": bool, "secoes": […]}], a partir de LOJAS + comentários do leth_stock.py."""
    cats = {_sem_acento(n): (n, ids) for n, ids in _ler_categorias()}
    usadas, por_loja = set(), []
    for loja in LOJAS:
        secs = []
        for emoji, titulo, subs in loja["secoes"]:
            secs.append({"emoji": emoji, "titulo": titulo, "subs": [(sub, list(cats.get(ch, ("", []))[1])) for sub, ch in subs]})
            usadas.update(ch for _, ch in subs)
        por_loja.append(secs)
    for chave, (nome, ids) in cats.items():          # categorias do estoque que não estão no LOJAS
        if chave not in usadas:
            por_loja[1 if chave == "loja de tecnicas" else 0].append({"emoji": "🛒", "titulo": nome, "subs": [(None, list(ids))]})
    paginas = []
    for li, (loja, secs) in enumerate(zip(LOJAS, por_loja)):
        secs = [c for sec in secs for c in _cortar(sec, li)]
        grupos, atual = [], []
        for sec in secs:
            if not loja["agrupar"] or (atual and len(_texto({"loja": li, "primeira": False, "secoes": atual + [sec]}, {})) > LIMITE):
                if atual:
                    grupos.append(atual)
                atual = []
            atual.append(sec)
            if not loja["agrupar"]:
                grupos.append(atual)
                atual = []
        if atual:
            grupos.append(atual)
        paginas += [{"loja": li, "primeira": k == 0, "secoes": g} for k, g in enumerate(grupos)]
    return paginas


# ------------------------------------------------------------------ embeds
def _embed(titulo, desc="", campos=(), rodape=None, ts=False):
    e = discord.Embed(title=titulo, description=desc, colour=COR)
    for nome, valor, inline in campos:
        e.add_field(name=nome, value=valor, inline=inline)
    if rodape:
        e.set_footer(text=rodape)
    if ts:
        e.timestamp = datetime.now(timezone.utc)
    return e


def embed_loja(pagina, stock):
    return _embed(None, _texto(PAGINAS[pagina], stock),
                  rodape=f"Página {pagina + 1}/{len(PAGINAS)} · valor em S-Ryo e/ou S-Token · 🛒 Comprar e digite o ID do item")


def embed_comprovante(r, staff=None, canal=None):
    entrega = r["tipo"] == "entrega"
    pag = []
    if r["pago_sryo"]:
        pag.append(f"💴 {_n(r['pago_sryo'])} S-Ryo")
    if r["pago_stoken"]:
        pag.append(f"🪙 {_n(r['pago_stoken'])} S-Token")
    campos = [("Jogador", f"<@{r['uid']}> (`{r['uid']}`)", True),
              ("Item", f"`{r['iid']}` {r['nome']}", True),
              ("Quantidade", str(r["qtd"]), True)]
    if entrega:
        campos.append(("Entregue por", f"<@{staff}> (`{staff}`)" if staff else "—", True))
        campos.append(("Cobrança", "nenhuma (entrega da staff)", True))
    else:
        campos.append(("Valor total", f"{_n(r['total'])}", True))
        campos.append(("Pagamento", " + ".join(pag) or "—", True))
    campos.append(("Estoque", f"{r['antes']} → **{r['depois']}**", True))
    if canal:
        campos.append(("Canal", canal, True))
    return _embed("🎁 Comprovante de Entrega (Staff)" if entrega else "🧾 Comprovante de Compra", campos=campos,
                  rodape=f"Código {r['codigo']}", ts=True)


def embed_remocao(r, staff=None):
    campos = [("Jogador", f"<@{r['uid']}> (`{r['uid']}`)", True), ("Item", f"`{r['iid']}` {r['nome']}", True),
              ("Removido", str(r["qtd"]), True), ("Restam com o jogador", str(r["restante"]), True),
              ("Removido por", f"<@{staff}> (`{staff}`)" if staff else "—", True),
              ("Estoque", f"{r['antes']} → **{r['depois']}**" + (" (devolvido)" if r["devolver"] else " (não devolvido)"), True)]
    return _embed("↩️ Item removido (Staff)", campos=campos, rodape=f"Código {r['codigo']}", ts=True)


def embed_esgotado(r):
    return _embed("⚠️ Estoque esgotado", f"`{r['iid']}` **{r['nome']}** acabou.", ts=True)


async def _enviar(bot, canais, embed, fallback=None):
    """Manda o embed para cada canal (pode ser de outro servidor, desde que o bot esteja lá). Devolve quantos receberam."""
    ok = 0
    for cid in canais:
        try:
            ch = bot.get_channel(cid) or await bot.fetch_channel(cid)
            await ch.send(embed=embed)
            ok += 1
        except Exception as ex:   # sem acesso / canal apagado / bot fora do servidor
            log.warning("loja: não consegui enviar ao canal %s: %s", cid, ex)
    if not ok and fallback is not None:
        try:
            await fallback.send(embed=embed)
            ok = 1
        except Exception as ex:
            log.warning("loja: nem o canal de origem recebeu o aviso: %s", ex)
    return ok


_CRIAR = asyncio.Lock()


def _slug(txt):
    t = "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "jogador"


async def canal_do_jogador(bot, uid, criar=True):
    """ID do canal de comprovantes do jogador (definido por !setcomprovante ou já criado). Sem canal: cria, se houver categoria."""
    us = await bot.base.load_scope("user", str(uid))
    cid = us.get(VAR_CANAL)
    if cid and str(cid).isdigit():
        return int(cid)
    return await criar_canal(bot, uid) if criar else None


async def criar_canal(bot, uid):
    """Cria 'comprovantes-<nome>' na categoria LETH_SHOP_PLAYER_CATEGORY: só o jogador, a staff e o bot enxergam."""
    cats = _ids("LETH_SHOP_PLAYER_CATEGORY")
    if not cats:
        return None
    async with _CRIAR:
        us = await bot.base.load_scope("user", str(uid))      # relê: outra compra pode ter criado enquanto esperava
        if us.get(VAR_CANAL) and str(us[VAR_CANAL]).isdigit():
            return int(us[VAR_CANAL])
        try:
            cat = bot.get_channel(cats[0]) or await bot.fetch_channel(cats[0])
            guild = cat.guild
            membro = guild.get_member(int(uid)) or await guild.fetch_member(int(uid))
            P = discord.PermissionOverwrite
            ow = {guild.default_role: P(view_channel=False),
                  guild.me: P(view_channel=True, send_messages=True, embed_links=True, read_message_history=True),
                  membro: P(view_channel=True, read_message_history=True, send_messages=False)}
            from natives import CARGO_AUTORIZADOS       # mesma lista de quem é staff
            for rid in CARGO_AUTORIZADOS:
                role = guild.get_role(rid)
                if role is not None:
                    ow[role] = P(view_channel=True, read_message_history=True, send_messages=True)
            ch = await guild.create_text_channel(("comprovantes-" + _slug(membro.display_name))[:95], category=cat,
                                                 overwrites=ow, topic=f"Comprovantes de compra de {membro.display_name} ({uid})")
        except Exception as ex:   # sem permissão, categoria cheia (50), jogador fora do servidor…
            log.warning("loja: não consegui criar o canal de comprovantes de %s: %s", uid, ex)
            return None
        await bot.base.upsert_many([("user", str(uid), VAR_CANAL, str(ch.id))])
        return ch.id


async def publicar(bot, r, *, staff=None, canal=None, origem=None):
    """Comprovante no canal do jogador (senão: canais gerais → canal de origem) + aviso de esgotado. True se chegou a algum canal."""
    emb, ok = embed_comprovante(r, staff, canal), 0
    cid = await canal_do_jogador(bot, r["uid"])
    if cid:
        ok = await _enviar(bot, [cid], emb)
    if not ok:
        ok = await _enviar(bot, canais_comprovante(), emb, fallback=origem)
    if r["esgotou"]:
        await _enviar(bot, canais_estoque(), embed_esgotado(r), fallback=None)
    return bool(ok)


# ------------------------------------------------------------------ sessão (mensagem efêmera que some em 2 min)
class Sessao:
    """Uma compra em andamento. Cada passo reinicia o relógio; 2 min sem mexer → a mensagem é apagada."""

    def __init__(self):
        self.origin, self.view, self._t = None, None, None

    def renovar(self):
        if self._t:
            self._t.cancel()
        self._t = asyncio.get_running_loop().create_task(self._espera())

    async def _espera(self):
        try:
            await asyncio.sleep(EXPIRA)
        except asyncio.CancelledError:
            return
        await self.encerrar()

    def trocar(self, view):
        antigo, self.view = self.view, view
        if antigo is not None and antigo is not view:
            antigo.stop()
        self.renovar()

    async def encerrar(self):
        if self._t and self._t is not asyncio.current_task():
            self._t.cancel()
        if self.view is not None:
            self.view.stop()
        if self.origin is not None:
            try:
                await self.origin.delete_original_response()
            except Exception:
                pass


def _botao(label, estilo, cb, emoji=None, disabled=False):
    b = discord.ui.Button(label=label, style=estilo, emoji=emoji, disabled=disabled)
    b.callback = cb
    return b


class _ViewDono(discord.ui.View):
    """Só quem abriu o menu pode clicar."""

    def __init__(self, dono, timeout=None):
        super().__init__(timeout=timeout)
        self.dono = dono

    async def interaction_check(self, interaction):
        if interaction.user.id != self.dono:
            await interaction.response.send_message("Esse menu é de outra pessoa. Use `!shop` para abrir o seu.", ephemeral=True)
            return False
        return True


# ------------------------------------------------------------------ !shop
class ShopView(_ViewDono):
    def __init__(self, bot, dono, pagina=0):
        super().__init__(dono, timeout=EXPIRA)
        self.bot, self.pagina, self.message = bot, pagina, None
        self.add_item(_botao("Voltar", discord.ButtonStyle.grey, self.voltar, emoji="⬅️"))
        self.add_item(_botao("Comprar", discord.ButtonStyle.green, self.comprar, emoji="🛒"))
        self.add_item(_botao("Avançar", discord.ButtonStyle.blurple, self.avancar, emoji="➡️"))

    async def comprar(self, interaction):
        await interaction.response.send_modal(ModalId(self.bot, self.dono))

    async def voltar(self, interaction):
        self.pagina = (self.pagina - 1) % len(PAGINAS)
        await interaction.response.edit_message(embed=embed_loja(self.pagina, await _stock_vars(self.bot.base)), view=self)

    async def avancar(self, interaction):
        self.pagina = (self.pagina + 1) % len(PAGINAS)
        await interaction.response.edit_message(embed=embed_loja(self.pagina, await _stock_vars(self.bot.base)), view=self)

    async def on_timeout(self):
        if self.message is not None:
            try:
                await self.message.delete()
            except Exception:
                pass


async def _efemera(interaction, sessao, embed, view=None):
    kw = {"embed": embed, "ephemeral": True}
    if view is not None:
        kw["view"] = view
    await interaction.response.send_message(**kw)
    sessao.origin = interaction
    sessao.trocar(view)


_RODAPE = f"Esta mensagem some em {EXPIRA // 60} minutos."


class ModalId(discord.ui.Modal):
    """Passo 1: qual item?"""

    def __init__(self, bot, dono):
        super().__init__(title="Comprar — ID do item", timeout=EXPIRA)
        self.bot, self.dono = bot, dono
        self.campo = discord.ui.TextInput(label="ID do item (ex.: 005)", placeholder="005", min_length=1, max_length=6)
        self.add_item(self.campo)

    async def on_submit(self, interaction):
        iid = norm_id(self.campo.value)
        stock = await _stock_vars(self.bot.base)
        sessao = Sessao()
        motivo = erro_item(iid, stock)
        if motivo:
            return await _efemera(interaction, sessao, _embed("❌ Não foi possível", motivo, rodape=_RODAPE))
        view = ViewQtd(self.bot, self.dono, sessao, iid)
        await _efemera(interaction, sessao, _embed(
            f"🛒 {nome_item(iid)}", f"Código `{iid}` · valor **{_n(preco(iid))}** por unidade · estoque **{_qtd(stock, iid)}**\n\n"
            "Agora informe a **quantidade**.", rodape=_RODAPE), view)


class ViewQtd(_ViewDono):
    """Passo 2: quantidade."""

    def __init__(self, bot, dono, sessao, iid):
        super().__init__(dono)
        self.bot, self.sessao, self.iid = bot, sessao, iid
        self.add_item(_botao("Informar quantidade", discord.ButtonStyle.green, self.qtd, emoji="🔢"))
        self.add_item(_botao("Cancelar", discord.ButtonStyle.red, self.cancelar, emoji="❌"))

    async def qtd(self, interaction):
        await interaction.response.send_modal(ModalQtd(self))

    async def cancelar(self, interaction):
        await cancelar(interaction, self.sessao)


async def cancelar(interaction, sessao):
    await interaction.response.edit_message(embed=_embed("❌ Compra cancelada", "Nada foi cobrado.", rodape=_RODAPE), view=None)
    sessao.trocar(None)


class ModalQtd(discord.ui.Modal):
    def __init__(self, pai):
        super().__init__(title="Comprar — Quantidade", timeout=EXPIRA)
        self.pai = pai
        self.campo = discord.ui.TextInput(label="Quantidade", placeholder="1", default="1", min_length=1, max_length=4)
        self.add_item(self.campo)

    async def on_submit(self, interaction):
        p = self.pai
        bot, iid = p.bot, p.iid
        stock, us = await _stock_vars(bot.base), await bot.base.load_scope("user", str(interaction.user.id))
        txt = (self.campo.value or "").strip()
        motivo = erro_item(iid, stock)
        if not txt.isdigit() or int(txt) < 1:
            motivo = "Informe um número inteiro maior que 0."
        elif not motivo and int(txt) > _qtd(stock, iid):
            motivo = f"Só restam **{_qtd(stock, iid)}** em estoque."
        if motivo:
            await interaction.response.edit_message(embed=_embed("❌ Quantidade inválida", motivo + "\nTente de novo.", rodape=_RODAPE), view=p)
            return p.sessao.renovar()
        qtd, total = int(txt), preco(iid) * int(txt)
        view = ViewPagamento(bot, p.dono, p.sessao, iid, qtd, _saldo(us, VAR_SRYO), _saldo(us, VAR_STOKEN))
        await interaction.response.edit_message(embed=_embed(
            "❓ Tem certeza da compra?",
            f"**{qtd}× {nome_item(iid)}** (`{iid}`)\nValor total: **{_n(total)}**\n\n"
            f"Seu saldo: 💴 {_n(view.sr)} S-Ryo · 🪙 {_n(view.stk)} S-Token\n\n"
            "Escolha **como pagar** para confirmar — ou **Cancelar**.", rodape=_RODAPE), view=view)
        p.sessao.trocar(view)


class ViewPagamento(_ViewDono):
    """Passo 3: confirmação = escolher a forma de pagamento (ou cancelar)."""

    def __init__(self, bot, dono, sessao, iid, qtd, sr, stk):
        super().__init__(dono)
        self.bot, self.sessao, self.iid, self.qtd, self.sr, self.stk = bot, sessao, iid, qtd, sr, stk
        self.total = preco(iid) * qtd
        self.add_item(_botao("Pagar com S-Ryo", discord.ButtonStyle.green, self.so_sryo, "💴", disabled=sr < self.total))
        self.add_item(_botao("Pagar com S-Token", discord.ButtonStyle.green, self.so_stoken, "🪙", disabled=stk < self.total))
        self.add_item(_botao("Dividir os dois", discord.ButtonStyle.blurple, self.dividir, "💱", disabled=sr + stk < self.total))
        self.add_item(_botao("Cancelar", discord.ButtonStyle.red, self.cancelar, "❌"))

    async def so_sryo(self, interaction):
        await finalizar(self.bot, interaction, self.sessao, self.iid, self.qtd, self.total, 0)

    async def so_stoken(self, interaction):
        await finalizar(self.bot, interaction, self.sessao, self.iid, self.qtd, 0, self.total)

    async def dividir(self, interaction):
        await interaction.response.send_modal(ModalDividir(self))

    async def cancelar(self, interaction):
        await cancelar(interaction, self.sessao)


class ModalDividir(discord.ui.Modal):
    def __init__(self, pai):
        super().__init__(title="Dividir pagamento", timeout=EXPIRA)
        self.pai = pai
        self.lo, self.hi = max(0, pai.total - int(pai.stk)), min(int(pai.sr), pai.total)
        self.campo = discord.ui.TextInput(label="S-Ryo a pagar (resto: S-Token)", placeholder=f"entre {self.lo} e {self.hi}",
                                          default=str(self.hi), min_length=1, max_length=9)
        self.add_item(self.campo)

    async def on_submit(self, interaction):
        p, txt = self.pai, (self.campo.value or "").strip()
        if not txt.isdigit() or not self.lo <= int(txt) <= self.hi:
            await interaction.response.edit_message(embed=_embed(
                "❌ Valor inválido", f"Os S-Ryo precisam estar entre **{self.lo}** e **{self.hi}** "
                f"(o resto sai do S-Token). Valor total: {_n(p.total)}.", rodape=_RODAPE), view=p)
            return p.sessao.renovar()
        await finalizar(p.bot, interaction, p.sessao, p.iid, p.qtd, int(txt), p.total - int(txt))


async def finalizar(bot, interaction, sessao, iid, qtd, pago_sryo, pago_stoken):
    await interaction.response.defer()
    try:
        r = await transacao(bot, interaction.user.id, iid, qtd, pago_sryo, pago_stoken)
    except ErroLoja as e:
        await interaction.edit_original_response(embed=_embed("❌ Compra não realizada", str(e), rodape=_RODAPE), view=None)
        return sessao.trocar(None)
    canal = getattr(interaction.channel, "mention", None)
    chegou = await publicar(bot, r, canal=canal, origem=interaction.channel)   # sem canal no .env: cai no canal da compra
    pag = " + ".join(x for x in (f"💴 {_n(r['pago_sryo'])} S-Ryo" if r["pago_sryo"] else "",
                                 f"🪙 {_n(r['pago_stoken'])} S-Token" if r["pago_stoken"] else "") if x)
    await interaction.edit_original_response(embed=_embed(
        "✅ Compra realizada!", f"**{r['qtd']}× {r['nome']}** entregue(s).\nPago: {pag}\n"
        f"Saldo: 💴 {_n(r['saldo_sryo'])} S-Ryo · 🪙 {_n(r['saldo_stoken'])} S-Token\n"
        + ("🧾 Comprovante enviado." if chegou else "⚠️ Não consegui enviar o comprovante — avise a staff.")
        + f"\nCódigo: `{r['codigo']}`", rodape=_RODAPE), view=None)
    sessao.trocar(None)


# ------------------------------------------------------------------ comandos de texto
def _alvo(tokens):
    for i, t in enumerate(tokens):
        m = re.fullmatch(r"<@!?(\d+)>|(\d{15,21})", t)
        if m:
            return int(m.group(1) or m.group(2)), tokens[:i] + tokens[i + 1:]
    return None, tokens


async def _say(message, text=None, **kw):
    return await message.reply(text, mention_author=False, **kw)


async def handle(bot, message, cmd, args, level_of, is_staff):
    if cmd == "!shop":
        if not PAGINAS:
            return await _say(message, "A loja está vazia.")
        view = ShopView(bot, message.author.id)
        view.message = await _say(message, embed=embed_loja(0, await _stock_vars(bot.base)), view=view)
    elif cmd == "!esgotados":
        stock = await _stock_vars(bot.base)
        lista = [f"`{i}` {nome_item(i)}" for i in ESTOQUE if preco(i) > 0 and _qtd(stock, i) <= 0]
        await _say(message, embed=_embed("❌ Itens esgotados", "\n".join(lista) or "Nenhum item esgotado. 🎉"))
    elif cmd in ("!ajudaloja", "!lojaajuda"):
        await _say(message, embed=embed_ajuda())
    elif cmd in ("!historico", "!histórico"):
        await _historico(bot, message, args, is_staff(message, level_of))
    elif cmd in ("!inventario", "!inventário"):
        uid, _ = _alvo(args)
        uid = uid or message.author.id
        us = await bot.base.load_scope("user", str(uid))
        itens = [f"`{k[10:]}` {nome_item(k[10:])} ×{fmt(num(v))}" for k, v in sorted(us.items())
                 if k.startswith("leth_shop_") and k[10:] in ESTOQUE and is_number(str(v)) and num(v) > 0]
        await _say(message, embed=_embed("🎒 Inventário", f"<@{uid}>\n" + ("\n".join(itens) or "(vazio)")))
    else:
        if not is_staff(message, level_of):
            return await _say(message, "Você não tem permissão para isso. Só Command Makers, Testers e Donos.")
        if cmd == "!daritem":
            await _daritem(bot, message, args)
        elif cmd == "!removeritem":
            await _removercmd(bot, message, args)
        elif cmd in ("!setcomprovante", "!criarcanal"):
            await _canalcmd(bot, message, cmd, args)
        else:
            await _estoquecmd(bot, message, cmd, args)


async def _daritem(bot, message, args):
    uso = "Uso: `!daritem @usuario 005 [quantidade] [forcar]` — `forcar` entrega mesmo sem estoque."
    forcar = any(a.lower() in ("forcar", "forçar", "force") for a in args)
    args = [a for a in args if a.lower() not in ("forcar", "forçar", "force")]
    uid, rest = _alvo(args)
    nums = [a for a in rest if a.isdigit()]
    if uid is None or not nums:
        return await _say(message, uso)
    iid, qtd = norm_id(nums[0]), int(nums[1]) if len(nums) > 1 else 1
    if iid not in ESTOQUE:
        return await _say(message, f"O item `{nums[0]}` não existe. {uso}")
    try:
        r = await transacao(bot, uid, iid, qtd, cobrar=False, forcar=forcar, staff=message.author.id)
    except ErroLoja as e:
        return await _say(message, f"❌ {e}")
    chegou = await publicar(bot, r, staff=message.author.id, canal=getattr(message.channel, "mention", None), origem=message.channel)
    await _say(message, f"✅ **{r['qtd']}× {r['nome']}** entregue(s) a <@{uid}>. Estoque: {r['antes']} → **{r['depois']}**."
                        + (" 🧾 Comprovante enviado." if chegou else " ⚠️ Não consegui enviar o comprovante."))


async def _removercmd(bot, message, args):
    uso = "Uso: `!removeritem @usuario 005 [quantidade] [devolver]` — `devolver` põe as unidades de volta no estoque."
    devolver = any(a.lower() in ("devolver", "estoque") for a in args)
    args = [a for a in args if a.lower() not in ("devolver", "estoque")]
    uid, rest = _alvo(args)
    nums = [a for a in rest if a.isdigit()]
    if uid is None or not nums:
        return await _say(message, uso)
    iid, qtd = norm_id(nums[0]), int(nums[1]) if len(nums) > 1 else 1
    if iid not in ESTOQUE:
        return await _say(message, f"O item `{nums[0]}` não existe. {uso}")
    try:
        r = await remover_item(bot, uid, iid, qtd, devolver=devolver, staff=message.author.id)
    except ErroLoja as e:
        return await _say(message, f"❌ {e}")
    emb = embed_remocao(r, message.author.id)
    cid = await canal_do_jogador(bot, uid, criar=False)
    chegou = await _enviar(bot, [cid] if cid else canais_comprovante(), emb)
    await _say(message, f"✅ **{r['qtd']}× {r['nome']}** removido(s) de <@{uid}> (restam {r['restante']})."
                        + (f" Estoque: {r['antes']} → **{r['depois']}**." if devolver else " Não voltou ao estoque.")
                        + (" 🧾 Aviso enviado." if chegou else ""))


_ICONE = {"compra": "🛒", "entrega": "🎁", "remocao": "↩️", "estoque": "📦"}


def _quando(r):
    try:
        return f"<t:{int(datetime.fromisoformat(str(r['created_at']).replace('Z', '+00:00')).timestamp())}:d>"
    except (ValueError, KeyError, TypeError):
        return ""


def linha_historico(r, mostrar_jogador=False):
    t, q, nome = r.get("tipo"), r.get("quantidade"), r.get("item_nome")
    cab = f"{_ICONE.get(t, '•')} `{r.get('codigo')}` "
    if t == "compra":
        pag = [x for x in (f"{_n(r['pago_sryo'])} S-Ryo" if num(str(r.get("pago_sryo") or 0)) else "",
                           f"{_n(r['pago_stoken'])} S-Token" if num(str(r.get("pago_stoken") or 0)) else "") if x]
        corpo = f"{q}× **{nome}** — {_n(num(str(r.get('valor_total') or 0)))} ({' + '.join(pag) or '—'})"
    elif t == "entrega":
        corpo = f"{q}× **{nome}** entregue pela staff" + (f" (<@{r['staff_id']}>)" if r.get("staff_id") else "")
    elif t == "remocao":
        corpo = f"{q}× **{nome}** removido" + (f" por <@{r['staff_id']}>" if r.get("staff_id") else "") + (f" · {r['obs']}" if r.get("obs") else "")
    else:
        corpo = f"`{r.get('item_id')}` **{nome}**: estoque {r.get('estoque_antes')} → {r.get('estoque_depois')}" + \
                (f" (<@{r['staff_id']}>)" if r.get("staff_id") else "")
    if mostrar_jogador and r.get("user_id"):
        corpo += f" · <@{r['user_id']}>"
    return f"{cab}{corpo} · {_quando(r)}".rstrip(" ·")


async def _historico(bot, message, args, staff):
    uso = "Uso: `!historico` (o seu) · `!historico 20` · staff: `!historico @usuario` · `!historico todos`"
    todos = any(a.lower() in ("todos", "geral") for a in args)
    args = [a for a in args if a.lower() not in ("todos", "geral")]
    uid, rest = _alvo(args)
    lim = next((int(a) for a in rest if a.isdigit() and len(a) <= 3), 10)
    lim = max(1, min(lim, 25))
    if (todos or (uid and uid != message.author.id)) and not staff:
        return await _say(message, "Só a staff pode ver o histórico de outros jogadores ou o geral.")
    alvo = None if todos else (uid or message.author.id)
    try:
        rows = await bot.base.list_shop_log(alvo, lim)
    except Exception as ex:
        log.warning("loja: não consegui ler o histórico: %s", ex)
        return await _say(message, "❌ Não consegui ler o histórico agora. " + uso)
    if not rows:
        return await _say(message, embed=_embed("📜 Histórico da loja", "Nada registrado ainda."))
    desc, usado = [], 0
    for r in rows:
        ln = linha_historico(r, mostrar_jogador=todos)
        if usado + len(ln) > 3900:
            break
        desc.append(ln)
        usado += len(ln) + 1
    titulo = "📜 Histórico da loja — geral" if todos else "📜 Histórico da loja"
    rodape = f"Últimos {len(desc)} registros"
    if alvo:
        us = await bot.base.load_scope("user", str(alvo))
        rodape += (f" · {fmt(_saldo(us, 'leth_shop_compras'))} compras · gastou {_n(_saldo(us, 'leth_shop_gasto_sryo'))} S-Ryo"
                   f" e {_n(_saldo(us, 'leth_shop_gasto_stoken'))} S-Token")
    await _say(message, embed=_embed(titulo, ("" if todos else f"<@{alvo}>\n") + "\n".join(desc), rodape=rodape))


# (comando, o que faz, quem pode). É a ÚNICA lista da ajuda: ao criar um comando novo da loja, acrescente aqui.
AJUDA = [
    ("!shop", "Abre a loja. Botões **Voltar / Comprar / Avançar**; ao comprar: ID do item → quantidade → pagar em S-Ryo, S-Token ou dividido. Sai um comprovante.", False),
    ("!inventario [@jogador]", "Mostra os itens que você (ou o jogador) tem. Também funciona como `!inventário`.", False),
    ("!esgotados", "Lista os itens da loja que estão sem estoque.", False),
    ("!historico [@jogador] [qtd]", "Suas últimas compras, entregas e remoções (até 25). Ver o de outro jogador é só da staff. Também `!histórico`.", False),
    ("!ajudaloja", "Mostra esta lista. Também `!lojaajuda`.", False),
    ("!historico todos [qtd]", "Histórico geral da loja, inclusive os ajustes de estoque.", True),
    ("!daritem @jogador ID [qtd] [forcar]", "Entrega um item sem cobrar e tira do estoque (`forcar` entrega mesmo sem estoque). Gera comprovante.", True),
    ("!removeritem @jogador ID [qtd] [devolver]", "Tira o item do inventário do jogador (`devolver` põe de volta no estoque). Registra no histórico e avisa no canal dele.", True),
    ("!setestoque ID qtd", "Define o estoque do item. Avisa os canais quando chega a 0.", True),
    ("!addestoque ID qtd", "Soma ao estoque (use número negativo para tirar). Avisa quando chega a 0.", True),
    ("!setcomprovante @jogador #canal", "Define o canal onde vão os comprovantes do jogador (`limpar` remove).", True),
    ("!criarcanal @jogador", "Cria o canal de comprovantes do jogador na categoria configurada.", True),
]


def embed_ajuda():
    pub = "\n".join(f"**`{c}`**\n{d}" for c, d, st in AJUDA if not st)
    adm = "\n".join(f"**`{c}`**\n{d}" for c, d, st in AJUDA if st)
    return _embed("🛍️ Comandos da loja", f"__**Para todos**__\n{pub}\n\n__**🛠️ Só staff**__\n{adm}",
                  rodape="Staff = Command Makers, Testers e Donos")


async def _estoquecmd(bot, message, cmd, args):
    uso = {"!setestoque": "`!setestoque 005 50` (define)", "!addestoque": "`!addestoque 005 10` (soma; use -5 para tirar)"}[cmd]
    toks = [a for a in args if re.fullmatch(r"-?\d+", a)]
    if len(toks) < 2:
        return await _say(message, f"Uso: {uso}")
    iid, valor = norm_id(toks[0].lstrip("-")), int(toks[1])
    if iid not in ESTOQUE:
        return await _say(message, f"O item `{toks[0]}` não existe.")
    antes, depois = await ajustar_estoque(bot, iid, valor, relativo=cmd == "!addestoque", staff=message.author.id)
    await _say(message, f"📦 `{iid}` {nome_item(iid)}: estoque {antes} → **{depois}**.")
    if antes > 0 and depois == 0:
        await _enviar(bot, canais_estoque(), embed_esgotado({"iid": iid, "nome": nome_item(iid)}))


async def _canalcmd(bot, message, cmd, args):
    uid, rest = _alvo(args)
    if cmd == "!criarcanal":
        if uid is None:
            return await _say(message, "Uso: `!criarcanal @usuario` — cria o canal de comprovantes dele (precisa de LETH_SHOP_PLAYER_CATEGORY no .env).")
        atual = await canal_do_jogador(bot, uid, criar=False)
        if atual:
            return await _say(message, f"<@{uid}> já tem canal de comprovantes: <#{atual}>.")
        cid = await criar_canal(bot, uid)
        return await _say(message, f"✅ Canal criado: <#{cid}>" if cid else
                          "❌ Não consegui criar. Confira `LETH_SHOP_PLAYER_CATEGORY`, a permissão **Gerenciar canais** e se o jogador está nesse servidor.")
    uso = "Uso: `!setcomprovante @usuario #canal` (ou o ID do canal) · `!setcomprovante @usuario limpar`"
    if uid is None or not rest:
        return await _say(message, uso)
    if rest[0].lower() in ("limpar", "remover", "tirar"):
        await bot.base.upsert_many([("user", str(uid), VAR_CANAL, "")])
        return await _say(message, f"🧹 Canal de comprovantes de <@{uid}> removido.")
    m = re.fullmatch(r"<#(\d+)>|(\d{15,21})", rest[0])
    if not m:
        return await _say(message, uso)
    cid = int(m.group(1) or m.group(2))
    await bot.base.upsert_many([("user", str(uid), VAR_CANAL, str(cid))])
    await _say(message, f"✅ Comprovantes de <@{uid}> agora vão para <#{cid}>.")


PAGINAS = _montar()