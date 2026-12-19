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

_BASE = {k: dict(v) for k, v in _estoque_mod.estoque.items()}   # catálogo do leth_stock.py (nunca alterado)
ESTOQUE = {k: dict(v) for k, v in _BASE.items()}                  # catálogo em uso: o do arquivo + itens que surgirem no Supabase
EXPIRA = 120                            # segundos até as mensagens de interação sumirem
VAR_SRYO, VAR_STOKEN, VAR_RYO = "sryo", "s-token", "ryo"
RYO_POR_SRYO = 100                      # 1 S-Ryo = 100 Ryo (só nesse sentido)
INF_MIN, INF_MAX = 80, 99               # estoque entre 80 e 99 = infinito (não baixa e aparece como ∞)
ESCOPO, SID = "server", "leth_shop"          # onde fica o estoque (global: vale para qualquer servidor)
COR = 0xFFBA15
COMANDOS = {"!shop", "!loja", "!daritem", "!esgotados", "!setestoque", "!addestoque", "!inventario", "!inventário",
            "!setcomprovante", "!criarcanal", "!removeritem", "!historico", "!histórico", "!ajudaloja", "!lojaajuda",
            "!converter", "!converterryo",
            "!recarregarloja", "!lerloja", "!sincronizarloja",
            "!additem", "!adicionaritem", "!edititem", "!editaritem", "!excluiritem", "!delitem", "!iteminfo", "!devolveritem"}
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
    if iid in NOMES and not ESTOQUE.get(iid, {}).get("editado"):
        return NOMES[iid]
    s = str(ESTOQUE[iid]["nome"]).strip()
    return s[:1].upper() + s[1:]


def preco(iid):
    return int(num(str(ESTOQUE[iid].get("valor", 0))) or 0)


def emo(nome):
    """Emoji do aplicativo ('sryo' | 'stoken' | 'ryo' padrão): o carregado na partida (bot.refresh_app_emojis) ou o fixo de ccpy/funcs.py."""
    from ccpy import funcs as F
    if nome == "ryo":
        return EMOJI_RYO["ryoj"]
    return F.APP_EMOJIS_DYN.get(nome) or F.APP_EMOJIS[nome]


# ------------------------------------------------------------------ emoji de Ryo escolhido por cada jogador (!inventario mudarmoeda)
EMOJI_RYO = {"ryoj": "<:RyoJ:1579961619482681504>", "ryo": "<:RYO:1583956966068322625>"}   # a 1ª chave é o padrão
VAR_EMOJI_RYO = "emoji_ryo"             # user: "ryoj" | "ryo"
_PREF_RYO = {}                          # uid -> chave. Cache: o escopo do jogador não é relido só por causa do emoji


def lembrar_pref(uid, us):
    """Guarda a escolha do jogador a partir do escopo dele (já lido) e devolve o emoji."""
    v = str(us.get(VAR_EMOJI_RYO) or "").lower()
    _PREF_RYO[str(uid)] = v if v in EMOJI_RYO else "ryoj"
    return emo_ryo(uid)


def emo_ryo(uid=None):
    """Emoji de Ryo do jogador (o que está no cache; sem cache, o padrão)."""
    return EMOJI_RYO[_PREF_RYO.get(str(uid), "ryoj")]


async def carregar_pref(base, uid):
    """Emoji de Ryo do jogador; só lê o escopo dele se ainda não estiver no cache."""
    if str(uid) not in _PREF_RYO:
        lembrar_pref(uid, await base.load_scope("user", str(uid)))
    return emo_ryo(uid)


def _n(x):
    return f"{int(x):,}".replace(",", ".")


def excluido(iid):
    return bool(ESTOQUE.get(iid, {}).get("excluido"))


def expirado(iid):
    """True se o prazo de venda (disponivel_ate) já passou."""
    fim = ESTOQUE.get(iid, {}).get("disponivel_ate")
    if not fim:
        return False
    return datetime.fromisoformat(str(fim).replace("Z", "+00:00")) <= datetime.now(timezone.utc)


def oculto(iid):
    """Fora da vitrine e sem venda (o registro e o inventário continuam)."""
    return excluido(iid) or expirado(iid)


def usos_de(iid):
    """Usos por unidade; 0 = infinito. Item sem a informação é de uso único."""
    v = ESTOQUE.get(iid, {}).get("usos")
    return 1 if v is None else int(v)


def ler_requisitos(txt):
    """'level:10,cargo:123' -> [('level', 10), ('cargo', 123)]."""
    return [(t, int(v)) for t, v in (p.split(":") for p in str(txt or "").split(",") if ":" in p)]


async def faltam_requisitos(bot, uid, iid, membro=None):
    """Lista do que o jogador ainda não cumpre (vazia = pode comprar). Todos os requisitos são obrigatórios."""
    faltam, cargos = [], {r.id for r in getattr(membro, "roles", ())}
    for tipo, v in ler_requisitos(ESTOQUE.get(iid, {}).get("requisitos")):
        if tipo == "level":
            from ccpy import levels
            if (await levels.get_user(bot.base, uid))["level"] < v:
                faltam.append(f"Level {v}")
        else:
            from natives import role_override          # cargos do !cargo e de nível valem como no $hasRole
            tem = await role_override(bot.base, str(uid), str(v))
            if not (v in cargos if tem is None else tem):
                faltam.append(f"<@&{v}>")
    return faltam


def categoria_atual(iid):
    """Categoria do item (a do banco; se vazia, o nome da divisão em que ele aparece)."""
    return ESTOQUE[iid].get("categoria") or (DIVISOES.get(iid) or (0, "", "Outros"))[2]


# ------------------------------------------------------------------ leitura do estado
def _qtd(vars_, iid):
    v = vars_.get(f"leth_stock_{iid}")
    return int(num(v)) if v is not None and is_number(str(v)) else int(ESTOQUE[iid].get("quantidade", 0))


def _inf(q):
    """Estoque de 80 a 99 vale como infinito: a compra não baixa e a loja mostra ∞."""
    return INF_MIN <= int(q) <= INF_MAX


def _qtd_txt(q):
    return "∞" if _inf(q) else str(int(q))


def _est_txt(antes, depois):
    return "∞" if _inf(antes) else f"{antes} → **{depois}**"


def moeda(iid):
    """'ryo' (Loja de Ryo) ou 'sryo' (loja de S-Ryo/S-Token)."""
    return ESTOQUE.get(iid, {}).get("moeda") or "sryo"


def _saldo(vars_, nome):
    v = vars_.get(nome)
    return num(v) if v is not None and is_number(str(v)) else 0.0


def _agora():
    return datetime.now(timezone.utc).isoformat()


_CAT_COLS = ("categoria", "category", "categoria_nome", "secao", "seção", "divisao", "divisão", "grupo", "tipo")   # nomes que o site pode usar


def _cat_row(r):
    """Categoria de uma linha do Supabase: a coluna `categoria` ou, se vazia, a 1ª coluna alternativa preenchida. None se nenhuma."""
    for k in _CAT_COLS:
        v = r.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _cat_label(nome_arquivo):
    """Rótulo gravado no Supabase para uma categoria do leth_stock.py: emoji da seção da loja + o próprio nome do arquivo
    (ex.: '🥋 Estilos Espada'). Usa o nome exato do arquivo para o item voltar sempre à mesma divisão."""
    ch = _sem_acento(nome_arquivo)
    for emoji, titulo, subs in LOJAS[0]["secoes"]:
        if any(c == ch for _, c in subs):
            return f"{emoji} {nome_arquivo}"
    return nome_arquivo


def _moeda_row(r):
    return "ryo" if str(r.get("moeda") or "").strip().lower() == "ryo" else "sryo"


async def _sync(base):
    """1x por execução (ou ao forçar): garante uma linha na tabela leth_shop_stock para cada item do leth_stock.py e mantém nome/valor em dia.
    Itens da Loja de Ryo (moeda = 'ryo') são do Supabase: o arquivo não mexe neles."""
    if getattr(base, "_leth_sync", False):
        return
    rows = await base.stock_list()
    legado = await base.load_scope(ESCOPO, SID)               # estoque antigo (leth_stock_<id>), aproveitado uma única vez
    novos = []
    cat_arq = {i: _cat_label(n) for n, ids in _ler_categorias() for i in ids if i in _BASE}      # só itens do arquivo (os do site têm a categoria do site)
    for iid, d in _BASE.items():
        nome, valor = str(d["nome"]).strip(), int(num(str(d.get("valor", 0))) or 0)
        row = rows.get(iid)
        if row is None:
            q = legado.get(f"leth_stock_{iid}")
            q = int(num(q)) if q is not None and is_number(str(q)) else int(num(str(d.get("quantidade", 0))) or 0)
            novos.append({"item_id": iid, "nome": nome, "quantidade": max(q, 0), "valor": valor, "ativo": valor > 0,
                          "vendidos": 0, "entregues": 0, "atualizado_em": _agora(), "atualizado_por": "sync",
                          **({"categoria": cat_arq[iid]} if iid in cat_arq else {})})
        elif _moeda_row(row) == "ryo" or row.get("editado"):       # editado pelo !edititem: o banco manda
            continue
        elif row.get("nome") != nome or num(str(row.get("valor") or 0)) != valor:      # catálogo mudou no leth_stock.py
            await base.stock_update(iid, {"nome": nome, "valor": valor, "ativo": valor > 0,
                                          "atualizado_em": _agora(), "atualizado_por": "sync"})
    if novos:
        await base.stock_upsert(novos)
    for iid, label in cat_arq.items():          # coluna `categoria` vazia -> preenche com a do leth_stock.py (o que já estiver lá fica)
        row = rows.get(iid)
        if row is not None and _moeda_row(row) == "sryo" and not _cat_row(row):
            try:
                await base.stock_update(iid, {"categoria": label})
            except Exception:
                log.warning("leth_shop: não consegui preencher a categoria do item %s (coluna 'categoria' existe? rode schema_loja_ryo.sql)", iid, exc_info=True)
                break
    base._leth_sync = True


_ASSINATURA = None      # resumo do catálogo que gerou as páginas atuais


def _aplicar_catalogo(rows):
    """Põe em ESTOQUE o que está no Supabase: itens novos (que não estão no leth_stock.py), itens da Loja de Ryo e itens apagados.
    Refaz as páginas da loja só se algo mudou. Devolve (novos, removidos)."""
    global PAGINAS, _ASSINATURA
    antes = {i for i in ESTOQUE if i not in _BASE}
    for iid in list(ESTOQUE):
        if iid not in _BASE and iid not in rows:                  # apagado do Supabase
            del ESTOQUE[iid]
    for iid, r in rows.items():
        m, cat = _moeda_row(r), _cat_row(r)
        if iid in _BASE and m == "sryo" and not r.get("editado") and not r.get("excluido"):
            ESTOQUE[iid] = dict(_BASE[iid], categoria=cat)        # categoria do Supabase (site) manda; vazia = a do leth_stock.py
            continue
        nome = str(r.get("nome") or "").strip()
        if not nome:
            continue
        valor = int(num(str(r.get("valor") or 0)) or 0)
        if r.get("ativo") is False and not r.get("excluido"):
            valor = 0
        ESTOQUE[iid] = {"nome": nome, "quantidade": int(num(str(r.get("quantidade") or 0)) or 0), "valor": valor,
                        "moeda": m, "categoria": cat, "descricao": r.get("descricao"),
                        "editado": bool(r.get("editado")), "excluido": bool(r.get("excluido")),
                        "usos": r.get("usos"), "requisitos": r.get("requisitos"),
                        "disponivel_ate": r.get("disponivel_ate"), "imagem": r.get("imagem")}
    ass = tuple(sorted((i, d.get("moeda") or "sryo", d.get("categoria") or "", str(d.get("nome")), preco(i) > 0, oculto(i)) for i, d in ESTOQUE.items()))
    if ass != _ASSINATURA:
        _ASSINATURA = ass
        PAGINAS = _montar()
    depois = {i for i in ESTOQUE if i not in _BASE}
    return sorted(depois - antes), sorted(antes - depois)


async def _stock_rows(base):
    """Lê o Supabase (sempre fresco): sincroniza o arquivo, traz itens novos/da Loja de Ryo e devolve as linhas."""
    await _sync(base)
    rows = await base.stock_list()
    _aplicar_catalogo(rows)
    return rows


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


def erro_item(iid, stock, modo=None):
    """None se pode comprar; senão, o motivo. `modo` ('sryo'|'ryo'): a loja que está aberta."""
    if iid is None or iid not in ESTOQUE or excluido(iid):
        return "Esse ID não existe na loja. Veja o número em `código` na listagem (ex.: `005`)."
    if expirado(iid):
        return f"**{nome_item(iid)}** não está mais disponível."
    if modo and moeda(iid) != modo:
        return (f"**{nome_item(iid)}** é da **Loja de Ryo**. Aperte **Trocar** para abrir essa loja." if moeda(iid) == "ryo"
                else f"**{nome_item(iid)}** é da loja de **S-Ryo/S-Token**. Aperte **Trocar** para abrir essa loja.")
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


async def _foi_cobrado(base, uid, sr, stk, pago_sryo, pago_stoken, ry=0, pago_ryo=0):
    """True/False conforme o saldo real no banco; None se não deu para ler."""
    try:
        us = await base.load_scope("user", uid)
    except Exception:
        return None
    return _saldo(us, VAR_SRYO) != sr or _saldo(us, VAR_STOKEN) != stk or (bool(pago_ryo) and _saldo(us, VAR_RYO) != ry)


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


async def transacao(bot, uid, iid, qtd, pago_sryo=0, pago_stoken=0, *, cobrar=True, forcar=False, staff=None, pago_ryo=0, membro=None):
    """Compra (cobrar=True) ou entrega de staff (cobrar=False). Tudo ou nada: valida, tira do estoque, entrega e só então cobra.
    Falha em qualquer etapa desfaz as anteriores (rollback); na dúvida sobre a cobrança o jogador fica com o item, nunca perde o dinheiro."""
    if iid not in ESTOQUE or excluido(iid):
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
            if excluido(iid):
                raise ErroLoja("Esse item saiu da loja.")
            total = preco(iid) * qtd
            antes = _qtd(st, iid)
            sr, stk, ry = _saldo(us, VAR_SRYO), _saldo(us, VAR_STOKEN), _saldo(us, VAR_RYO)
            infinito = _inf(antes)
            em_ryo = moeda(iid) == "ryo"
            if cobrar:
                if expirado(iid):
                    raise ErroLoja(f"{nome_item(iid)} não está mais disponível.")
                faltam = await faltam_requisitos(bot, uid, iid, membro)
                if faltam:
                    raise ErroLoja("Requisitos não cumpridos: " + ", ".join(faltam))
                if preco(iid) <= 0:
                    raise ErroLoja(f"{nome_item(iid)} não está à venda.")
                if antes <= 0:
                    raise ErroLoja(f"{nome_item(iid)} está esgotado.")
                if qtd > antes and not infinito:
                    raise ErroLoja(f"Só restam {antes} de {nome_item(iid)}.")
                if pago_sryo < 0 or pago_stoken < 0 or pago_ryo < 0:
                    raise ErroLoja("O pagamento não cobre o valor total.")
                if em_ryo and (pago_sryo or pago_stoken):
                    raise ErroLoja(f"{nome_item(iid)} só é vendido em **Ryo**.")
                if not em_ryo and pago_ryo:
                    raise ErroLoja(f"{nome_item(iid)} não é vendido em Ryo.")
                if abs(pago_sryo + pago_stoken + pago_ryo - total) > 1e-9:
                    raise ErroLoja("O pagamento não cobre o valor total.")
                if sr < pago_sryo:
                    raise ErroLoja(f"S-Ryo insuficiente (você tem {_n(sr)}).")
                if stk < pago_stoken:
                    raise ErroLoja(f"S-Token insuficiente (você tem {_n(stk)}).")
                if ry < pago_ryo:
                    raise ErroLoja(f"Ryo insuficiente (você tem {_n(ry)}).")
            elif antes < qtd and not forcar and not infinito:
                raise ErroLoja(f"Estoque insuficiente: restam {antes} de {nome_item(iid)}. Use `forcar` para entregar mesmo assim.")
            depois = antes if infinito else max(0, antes - qtd)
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
                if pago_ryo:
                    dinheiro.append(("user", uid, VAR_RYO, fmt(ry - pago_ryo)))
                try:
                    await _gravar(bot.base, dinheiro)                                                  # COBRANÇA
                except Exception:
                    log.exception("loja %s: falha na cobrança de %s", cod, uid)
                    cobrou = await _foi_cobrado(bot.base, uid, sr, stk, pago_sryo, pago_stoken, ry, pago_ryo)
                    if cobrou is False:        # saldo intacto: desfaz item e estoque
                        await _desfazer(bot, cod, iid, uid, item0, (sr, stk), antes, vend0, entr0)
                        raise ErroLoja("Não consegui concluir a compra agora. **Nada foi cobrado.** Tente de novo em instantes.")
                    if cobrou is None:         # não deu para conferir: o jogador fica com o item (nunca perde o dinheiro) e a staff é avisada
                        log.error("loja %s: COBRANÇA INCERTA de <@%s> (%s S-Ryo + %s S-Token + %s Ryo por %sx %s). O item foi entregue; "
                                  "confira o saldo do jogador.", cod, uid, pago_sryo, pago_stoken, pago_ryo, qtd, iid)
                    # cobrou is True: a gravação chegou ao banco apesar do erro → segue como compra normal
            extra = [("user", uid, "leth_shop_compras", fmt(_saldo(us, "leth_shop_compras") + 1)),
                     ("user", uid, "leth_shop_gasto_sryo", fmt(_saldo(us, "leth_shop_gasto_sryo") + pago_sryo)),
                     ("user", uid, "leth_shop_gasto_stoken", fmt(_saldo(us, "leth_shop_gasto_stoken") + pago_stoken))]
            if cobrar and pago_ryo:
                extra.append(("user", uid, "leth_shop_gasto_ryo", fmt(_saldo(us, "leth_shop_gasto_ryo") + pago_ryo)))
            if not cobrar:
                extra = [("user", uid, "leth_shop_entregas", fmt(_saldo(us, "leth_shop_entregas") + 1))]
            try:
                await _gravar(bot.base, extra)                                                       # contadores (só estatística)
            except Exception:
                log.warning("loja %s: contadores do jogador %s não gravados (compra concluída)", cod, uid)
    r = {"codigo": cod, "tipo": "compra" if cobrar else "entrega", "uid": int(uid),
            "iid": iid, "nome": nome_item(iid), "qtd": qtd, "total": total if cobrar else 0,
            "pago_sryo": pago_sryo if cobrar else 0, "pago_stoken": pago_stoken if cobrar else 0,
            "pago_ryo": pago_ryo if cobrar else 0, "saldo_ryo": ry - (pago_ryo if cobrar else 0),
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
               pago_sryo=r["pago_sryo"], pago_stoken=r["pago_stoken"], estoque_antes=r["antes"], estoque_depois=r["depois"],
               **({"obs": f"moeda=ryo {_n(r['pago_ryo'])}"} if r.get("pago_ryo") else {}))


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
            depois = antes + qtd if devolver and not _inf(antes) else antes
            if devolver:
                await bot.base.stock_update(iid, {"quantidade": depois, "atualizado_em": _agora(), "atualizado_por": str(staff or "")})
                try:
                    await bot.base.upsert_many([("user", uid, f"leth_shop_{iid}", fmt(tem - qtd))])
                except Exception:
                    await bot.base.stock_update(iid, {"quantidade": antes})
                    raise
            else:
                await bot.base.upsert_many([("user", uid, f"leth_shop_{iid}", fmt(tem - qtd))])
            if tem == qtd and us.get(f"leth_uses_{iid}"):      # sem unidades: zera os usos gastos da antiga
                await bot.base.upsert_many([("user", uid, f"leth_uses_{iid}", "0")])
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
# Seção sem itens não aparece. Categoria do estoque que não esteja aqui entra no fim da loja de itens (nada some).
# "por_pagina" = quantos cartões de item cabem em cada página daquela loja.
LOJAS = [
    {"titulo": "# Lojinha da Lethfumi 🤖", "por_pagina": 8,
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
    # Loja de Ryo: itens com moeda = 'ryo' na tabela leth_shop_stock (Supabase). As seções vêm da coluna "categoria".
    {"titulo": "# Loja de Ryo {ryo}", "por_pagina": 5,
     "abertura": [_DIV, "",
                  "୧ ׅ𖥔 — Aqui os itens são pagos em **Ryo** {ryo}. Troque seus S-Ryo por Ryo com `!converter` (1 S-Ryo = 100 Ryo; não dá para voltar).", "",
                  "୧ ׅ𖥔 — Os ítens são organizados por Nome,Id, quantidade e valor", "", _DIV],
     "secoes": []},
]
_SEM_ITENS = "- *Nenhum item à venda por enquanto.*"
_LINHA = "─" * 24


def cartao(iid, stock):
    """Cartão do item (mesmo visual nas duas lojas): nome · ID, preço · estoque, descrição curta e um separador."""
    p, q = preco(iid), _qtd(stock, iid)
    simbolo = "{ryo}" if moeda(iid) == "ryo" else f"{emo('sryo')}{emo('stoken')}"
    valor = "Indisponível" if p <= 0 else f"{simbolo} {_n(p)}"
    estoque = "Esgotado" if q <= 0 else f"Estoque: {_qtd_txt(q)}"
    desc = " ".join(str(ESTOQUE[iid].get("descricao") or "").split())
    if len(desc) > 180:
        desc = desc[:180].rstrip() + "…"
    nome = f"{EMOJIS_ITEM.get(iid, '')} {nome_item(iid)}".strip()
    return [f"**{nome}** · `{iid}`", f"{valor} · {estoque}", *([f"-# {desc}"] if desc else []), _LINHA]


def _texto(pg, stock, ryo=None):
    """Texto de uma página: título da loja, abertura (só na 1ª página) e os cartões agrupados por seção / subseção."""
    loja = LOJAS[pg["loja"]]
    linhas = [loja["titulo"], *(loja["abertura"] if pg["primeira"] else [_DIV])]
    for sec in pg["secoes"]:
        linhas += ["", f"## [ {sec['emoji']} ] {sec['titulo']}"]
        for sub, ids in sec["subs"]:
            if sub:
                linhas.append(f"### {sub}")
            for i in ids:
                linhas += cartao(i, stock)
    if not pg["secoes"]:
        linhas += ["", _SEM_ITENS]
    return "\n".join(linhas).replace("{ryo}", ryo or emo("ryo"))


def _paginar(li, secs):
    """Páginas da loja `li` com LOJAS[li]['por_pagina'] itens cada, sem perder a seção/subseção de cada item."""
    trios = [(sec, sub, i) for sec in secs for sub, ids in sec["subs"] for i in ids]
    n, paginas = LOJAS[li]["por_pagina"], []
    for k in range(0, len(trios), n):
        grupo = []
        for sec, sub, i in trios[k:k + n]:
            if not grupo or grupo[-1]["titulo"] != sec["titulo"]:
                grupo.append({"emoji": sec["emoji"], "titulo": sec["titulo"], "subs": []})
            subs = grupo[-1]["subs"]
            if not subs or subs[-1][0] != sub:
                subs.append((sub, []))
            subs[-1][1].append(i)
        paginas.append({"loja": li, "primeira": k == 0, "secoes": grupo})
    return paginas or [{"loja": li, "primeira": True, "secoes": []}]


DIVISOES = {}       # item_id -> (ordem, emoji, nome da divisão): o inventário agrupa por isto (preenchido por _montar)


def _cat_emoji(txt):
    """'🥋 Taijutsu' (ou '[🥋] Taijutsu') -> ('🥋', 'Taijutsu'). Sem emoji no começo: 🛒. Vazio: ('🛒', 'Outros')."""
    txt = (txt or "").strip()
    if not txt:
        return "🛒", "Outros"
    m = re.match(r"^(\S+)\s+(.+)$", txt)
    if m and not re.search(r"\w", m.group(1)):
        return m.group(1).strip("[]") or "🛒", m.group(2).strip()
    return "🛒", txt


def _montar():
    """Páginas das duas lojas: {"sryo": [...], "ryo": [...]}, cada página = {"loja": n, "primeira": bool, "secoes": […]}.
    Loja de S-Ryo/S-Token: LOJAS[0] + comentários do leth_stock.py + itens novos do Supabase (pela coluna categoria).
    Loja de Ryo: itens com moeda 'ryo', uma seção por categoria. Também preenche DIVISOES (usado no inventário)."""
    DIVISOES.clear()
    ordem = [0]

    def div(ids, emoji, nome):
        ordem[0] += 1
        for i in ids:
            DIVISOES.setdefault(i, (ordem[0], emoji, nome))

    cats = {_sem_acento(n): (n, [i for i in ids if moeda(i) == "sryo"]) for n, ids in _ler_categorias()}
    alias = {}
    for emoji, titulo, subs in LOJAS[0]["secoes"]:
        for sub, ch in subs:
            alias.setdefault(_sem_acento(sub or titulo), ch)
        alias.setdefault(_sem_acento(titulo), subs[0][1])
    extras = {}
    for iid in sorted(i for i in ESTOQUE if moeda(i) == "sryo" and (i not in _BASE or ESTOQUE[i].get("categoria"))):
        # itens novos do Supabase (loja de S-Ryo) e itens do arquivo cuja categoria no Supabase aponta para outra divisão
        emoji, nome = _cat_emoji(ESTOQUE[iid].get("categoria"))
        chave = _sem_acento(nome)
        ch = chave if chave in cats else alias.get(chave)
        if iid in _BASE and ch in cats and iid in cats[ch][1]:
            continue                                                  # já está na divisão certa (a do arquivo)
        for _n_, ids_ in cats.values():                               # tira da divisão do arquivo antes de mover
            if iid in ids_:
                ids_.remove(iid)
        if ch in cats:
            cats[ch][1].append(iid)
        else:
            extras.setdefault((emoji, nome), []).append(iid)
    secs, usadas = [], set()
    for emoji, titulo, subs in LOJAS[0]["secoes"]:
        lista = []
        for sub, ch in subs:
            ids = list(cats.get(ch, ("", []))[1])
            lista.append((sub, ids))
            usadas.add(ch)
            div(ids, emoji, sub or titulo)
        secs.append({"emoji": emoji, "titulo": titulo, "subs": lista})
    for chave, (nome, ids) in cats.items():          # categorias do estoque que não estão no LOJAS
        if chave not in usadas and ids:
            secs.append({"emoji": "🛒", "titulo": nome, "subs": [(None, list(ids))]})
            div(ids, "🛒", nome)
    for (emoji, nome), ids in extras.items():
        secs.append({"emoji": emoji, "titulo": nome, "subs": [(None, ids)]})
        div(ids, emoji, nome)
    grupos = {}
    for iid in sorted(i for i in ESTOQUE if moeda(i) == "ryo"):
        grupos.setdefault(_cat_emoji(ESTOQUE[iid].get("categoria")), []).append(iid)
    secs_r = []
    for (emoji, nome), ids in grupos.items():
        secs_r.append({"emoji": emoji, "titulo": nome, "subs": [(None, ids)]})
        div(ids, emoji, nome)
    def visiveis(lista):
        return [dict(sec, subs=[(s, [i for i in ids if not oculto(i)]) for s, ids in sec["subs"]]) for sec in lista]

    return {"sryo": _paginar(0, visiveis(secs)), "ryo": _paginar(1, visiveis(secs_r))}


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


def embed_loja(pagina, stock, modo="sryo", ryo=None):
    pags = PAGINAS[modo]
    pagina %= len(pags)
    pagto = "valor em Ryo" if modo == "ryo" else "valor em S-Ryo e/ou S-Token"
    return _embed(None, _texto(pags[pagina], stock, ryo),
                  rodape=f"Página {pagina + 1}/{len(pags)} · {pagto} · 🛒 Comprar e digite o ID do item")


def embed_comprovante(r, staff=None, canal=None):
    entrega = r["tipo"] == "entrega"
    pag = []
    if r["pago_sryo"]:
        pag.append(f"{emo('sryo')} {_n(r['pago_sryo'])} S-Ryo")
    if r["pago_stoken"]:
        pag.append(f"{emo('stoken')} {_n(r['pago_stoken'])} S-Token")
    if r.get("pago_ryo"):
        pag.append(f"{emo_ryo(r['uid'])} {_n(r['pago_ryo'])} Ryo")
    campos = [("Jogador", f"<@{r['uid']}> (`{r['uid']}`)", True),
              ("Item", f"`{r['iid']}` {r['nome']}", True),
              ("Quantidade", str(r["qtd"]), True)]
    if entrega:
        campos.append(("Entregue por", f"<@{staff}> (`{staff}`)" if staff else "—", True))
        campos.append(("Cobrança", "nenhuma (entrega da staff)", True))
    else:
        campos.append(("Valor total", f"{_n(r['total'])}", True))
        campos.append(("Pagamento", " + ".join(pag) or "—", True))
    campos.append(("Estoque", _est_txt(r["antes"], r["depois"]), True))
    if canal:
        campos.append(("Canal", canal, True))
    return _embed("🎁 Comprovante de Entrega (Staff)" if entrega else "🧾 Comprovante de Compra", campos=campos,
                  rodape=f"Código {r['codigo']}", ts=True)


def embed_remocao(r, staff=None):
    campos = [("Jogador", f"<@{r['uid']}> (`{r['uid']}`)", True), ("Item", f"`{r['iid']}` {r['nome']}", True),
              ("Removido", str(r["qtd"]), True), ("Restam com o jogador", str(r["restante"]), True),
              ("Removido por", f"<@{staff}> (`{staff}`)" if staff else "—", True),
              ("Estoque", _est_txt(r["antes"], r["depois"]) + (" (devolvido)" if r["devolver"] and not _inf(r["antes"]) else " (não devolvido)" if not r["devolver"] else ""), True)]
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
            await interaction.response.send_message("Esse menu é de outra pessoa.", ephemeral=True)
            return False
        return True


# ------------------------------------------------------------------ !shop
class ShopView(_ViewDono):
    def __init__(self, bot, dono, pagina=0, modo="sryo", ryo=None):
        super().__init__(dono, timeout=EXPIRA)
        self.bot, self.pagina, self.modo, self.ryo, self.message = bot, pagina, modo, ryo, None
        self.add_item(_botao("Voltar", discord.ButtonStyle.grey, self.voltar, emoji="⬅️"))
        self.add_item(_botao("Comprar", discord.ButtonStyle.green, self.comprar, emoji="🛒"))
        self.add_item(_botao("Avançar", discord.ButtonStyle.grey, self.avancar, emoji="➡️"))
        self.btn_trocar = _botao(self._rotulo_trocar(), discord.ButtonStyle.blurple, self.trocar, emoji="🔁")
        self.add_item(self.btn_trocar)

    def _rotulo_trocar(self):
        return "Trocar: Loja de S-Ryo/S-Token" if self.modo == "ryo" else "Trocar: Loja de Ryo"

    async def _mostrar(self, interaction):
        self.btn_trocar.label = self._rotulo_trocar()
        await interaction.response.edit_message(embed=embed_loja(self.pagina, await _stock_vars(self.bot.base), self.modo, self.ryo), view=self)

    async def comprar(self, interaction):
        await interaction.response.send_modal(ModalId(self.bot, self.dono, self.modo))

    async def voltar(self, interaction):
        self.pagina = (self.pagina - 1) % len(PAGINAS[self.modo])
        await self._mostrar(interaction)

    async def avancar(self, interaction):
        self.pagina = (self.pagina + 1) % len(PAGINAS[self.modo])
        await self._mostrar(interaction)

    async def trocar(self, interaction):
        self.modo, self.pagina = ("sryo" if self.modo == "ryo" else "ryo"), 0
        await self._mostrar(interaction)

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


def _sufixo_moeda(iid, uid=None):
    return f" {emo_ryo(uid)} Ryo" if moeda(iid) == "ryo" else ""


class ModalId(discord.ui.Modal):
    """Passo 1: qual item?"""

    def __init__(self, bot, dono, modo="sryo"):
        super().__init__(title="Comprar — ID do item", timeout=EXPIRA)
        self.bot, self.dono, self.modo = bot, dono, modo
        self.campo = discord.ui.TextInput(label="ID do item (ex.: 005)", placeholder="005", min_length=1, max_length=6)
        self.add_item(self.campo)

    async def on_submit(self, interaction):
        iid = norm_id(self.campo.value)
        stock = await _stock_vars(self.bot.base)
        sessao = Sessao()
        motivo = erro_item(iid, stock, self.modo)
        if not motivo:
            faltam = await faltam_requisitos(self.bot, interaction.user.id, iid, interaction.user)
            motivo = "Requisitos não cumpridos: " + ", ".join(faltam) if faltam else None
        if motivo:
            return await _efemera(interaction, sessao, _embed("❌ Não foi possível", motivo, rodape=_RODAPE))
        view = ViewQtd(self.bot, self.dono, sessao, iid)
        desc = ESTOQUE[iid].get("descricao")
        desc = f"{desc}\n\n" if desc else ""
        await _efemera(interaction, sessao, _embed(
            f"🛒 {nome_item(iid)}", f"{desc}Código `{iid}` · valor **{_n(preco(iid))}**{_sufixo_moeda(iid, interaction.user.id)} por unidade · estoque **{_qtd_txt(_qtd(stock, iid))}**\n\n"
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
        ryo = lembrar_pref(interaction.user.id, us)
        txt = (self.campo.value or "").strip()
        motivo = erro_item(iid, stock)
        if not txt.isdigit() or int(txt) < 1:
            motivo = "Informe um número inteiro maior que 0."
        elif not motivo and int(txt) > _qtd(stock, iid) and not _inf(_qtd(stock, iid)):
            motivo = f"Só restam **{_qtd(stock, iid)}** em estoque."
        if motivo:
            await interaction.response.edit_message(embed=_embed("❌ Quantidade inválida", motivo + "\nTente de novo.", rodape=_RODAPE), view=p)
            return p.sessao.renovar()
        qtd, total = int(txt), preco(iid) * int(txt)
        if moeda(iid) == "ryo":
            view = ViewPagamentoRyo(bot, p.dono, p.sessao, iid, qtd, _saldo(us, VAR_RYO))
            saldo = f"Seu saldo: {ryo} {_n(view.ry)} Ryo"
            dica = "Confirme o pagamento em **Ryo** — ou **Cancelar**."
        else:
            view = ViewPagamento(bot, p.dono, p.sessao, iid, qtd, _saldo(us, VAR_SRYO), _saldo(us, VAR_STOKEN))
            saldo = f"Seu saldo: {emo('sryo')} {_n(view.sr)} S-Ryo · {emo('stoken')} {_n(view.stk)} S-Token"
            dica = "Escolha **como pagar** para confirmar — ou **Cancelar**."
        await interaction.response.edit_message(embed=_embed(
            "❓ Tem certeza da compra?",
            f"**{qtd}× {nome_item(iid)}** (`{iid}`)\nValor total: **{_n(total)}**{_sufixo_moeda(iid, interaction.user.id)}\n\n{saldo}\n\n{dica}", rodape=_RODAPE), view=view)
        p.sessao.trocar(view)


class ViewPagamento(_ViewDono):
    """Passo 3: confirmação = escolher a forma de pagamento (ou cancelar)."""

    def __init__(self, bot, dono, sessao, iid, qtd, sr, stk):
        super().__init__(dono)
        self.bot, self.sessao, self.iid, self.qtd, self.sr, self.stk = bot, sessao, iid, qtd, sr, stk
        self.total = preco(iid) * qtd
        self.add_item(_botao("Pagar com S-Ryo", discord.ButtonStyle.green, self.so_sryo, emo("sryo"), disabled=sr < self.total))
        self.add_item(_botao("Pagar com S-Token", discord.ButtonStyle.green, self.so_stoken, emo("stoken"), disabled=stk < self.total))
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


class ViewPagamentoRyo(_ViewDono):
    """Passo 3 da Loja de Ryo: confirma o pagamento em Ryo (ou cancela)."""

    def __init__(self, bot, dono, sessao, iid, qtd, ry):
        super().__init__(dono)
        self.bot, self.sessao, self.iid, self.qtd, self.ry = bot, sessao, iid, qtd, ry
        self.total = preco(iid) * qtd
        self.add_item(_botao("Pagar com Ryo", discord.ButtonStyle.green, self.pagar, emo_ryo(dono), disabled=ry < self.total))
        self.add_item(_botao("Cancelar", discord.ButtonStyle.red, self.cancelar, "❌"))

    async def pagar(self, interaction):
        await finalizar(self.bot, interaction, self.sessao, self.iid, self.qtd, 0, 0, self.total)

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


async def finalizar(bot, interaction, sessao, iid, qtd, pago_sryo, pago_stoken, pago_ryo=0):
    await interaction.response.defer()
    try:
        r = await transacao(bot, interaction.user.id, iid, qtd, pago_sryo, pago_stoken, pago_ryo=pago_ryo, membro=interaction.user)
    except ErroLoja as e:
        await interaction.edit_original_response(embed=_embed("❌ Compra não realizada", str(e), rodape=_RODAPE), view=None)
        return sessao.trocar(None)
    canal = getattr(interaction.channel, "mention", None)
    chegou = await publicar(bot, r, canal=canal, origem=interaction.channel)   # sem canal no .env: cai no canal da compra
    ryo = emo_ryo(interaction.user.id)
    pag = " + ".join(x for x in (f"{emo('sryo')} {_n(r['pago_sryo'])} S-Ryo" if r["pago_sryo"] else "",
                                 f"{emo('stoken')} {_n(r['pago_stoken'])} S-Token" if r["pago_stoken"] else "",
                                 f"{ryo} {_n(r['pago_ryo'])} Ryo" if r["pago_ryo"] else "") if x)
    saldo = (f"{ryo} {_n(r['saldo_ryo'])} Ryo" if r["pago_ryo"] else
             f"{emo('sryo')} {_n(r['saldo_sryo'])} S-Ryo · {emo('stoken')} {_n(r['saldo_stoken'])} S-Token")
    await interaction.edit_original_response(embed=_embed(
        "✅ Compra realizada!", f"**{r['qtd']}× {r['nome']}** entregue(s).\nPago: {pag}\n"
        f"Saldo: {saldo}\n"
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
    if cmd in ("!shop", "!loja"):
        stock = await _stock_vars(bot.base)             # também traz itens novos do Supabase e refaz as páginas
        modo = "ryo" if args and args[0].lower() == "ryo" else "sryo"
        ryo = await carregar_pref(bot.base, message.author.id)
        view = ShopView(bot, message.author.id, modo=modo, ryo=ryo)
        view.message = await _say(message, embed=embed_loja(0, stock, modo, ryo), view=view)
    elif cmd == "!esgotados":
        stock = await _stock_vars(bot.base)
        lista = [f"`{i}` {nome_item(i)}" for i in ESTOQUE if not oculto(i) and preco(i) > 0 and _qtd(stock, i) <= 0]
        await _say(message, embed=_embed("❌ Itens esgotados", "\n".join(lista) or "Nenhum item esgotado. 🎉"))
    elif cmd == "!iteminfo":
        import loja_uso
        await loja_uso.iteminfo(bot, message, args)
    elif cmd == "!devolveritem":                        # só ADM (confere lá dentro)
        import loja_uso
        await loja_uso.devolveritem(bot, message, args, level_of)
    elif cmd in ("!ajudaloja", "!lojaajuda"):
        await _say(message, embed=embed_ajuda())
    elif cmd in ("!historico", "!histórico"):
        await _historico(bot, message, args, is_staff(message, level_of))
    elif cmd in ("!inventario", "!inventário"):
        await _inventariocmd(bot, message, args)
    elif cmd in ("!converter", "!converterryo"):
        await _convercmd(bot, message, args)
    else:
        if not is_staff(message, level_of):
            return await _say(message, "Você não tem permissão para isso. Só Command Makers, Testers e Donos.")
        if cmd == "!daritem":
            await _daritem(bot, message, args)
        elif cmd == "!removeritem":
            await _removercmd(bot, message, args)
        elif cmd in ("!setcomprovante", "!criarcanal"):
            await _canalcmd(bot, message, cmd, args)
        elif cmd in ("!additem", "!adicionaritem", "!edititem", "!editaritem", "!excluiritem", "!delitem"):
            import loja_admin
            await loja_admin.handle(bot, message, cmd, args)
        elif cmd in ("!recarregarloja", "!lerloja", "!sincronizarloja"):
            await _recarregar(bot, message)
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
    await _say(message, f"✅ **{r['qtd']}× {r['nome']}** entregue(s) a <@{uid}>. Estoque: {_est_txt(r['antes'], r['depois'])}."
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
                        + (f" Estoque: {_est_txt(r['antes'], r['depois'])}." if devolver else " Não voltou ao estoque.")
                        + (" 🧾 Aviso enviado." if chegou else ""))


_ICONE = {"catalogo": "📝", "consumo": "🔥", "devolucao": "🔙", "compra": "🛒", "entrega": "🎁", "remocao": "↩️", "estoque": "📦", "conversao": "💱"}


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
        if str(r.get("obs") or "").startswith("moeda=ryo"):
            pag = [f"{_n(num(str(r.get('valor_total') or 0)))} Ryo"]
        corpo = f"{q}× **{nome}** — {_n(num(str(r.get('valor_total') or 0)))} ({' + '.join(pag) or '—'})"
    elif t == "conversao":
        corpo = f"**{r.get('obs') or 'S-Ryo → Ryo'}**"
    elif t == "catalogo":
        corpo = f"`{r.get('item_id')}` **{nome}** {r.get('obs')}" + (f" (<@{r['staff_id']}>)" if r.get("staff_id") else "")
    elif t in ("consumo", "devolucao"):
        corpo = f"{q}× **{nome}** " + ("usado" if t == "consumo" else f"devolvido por <@{r.get('staff_id')}>")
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


# ------------------------------------------------------------------ inventário por categoria
INV_LIMITE = 3800


FILTROS_INV = {"ambos": "Ambas as lojas", "sryo": "Loja de S-Ryo/S-Token", "ryo": "Loja de Ryo"}


def _itens_do(us, filtro="ambos"):
    """[(item_id, quantidade)] que o jogador tem, só da loja do filtro ('ambos' | 'sryo' | 'ryo')."""
    out = []
    for k, v in us.items():
        iid = k[10:]
        if k.startswith("leth_shop_") and iid in ESTOQUE and is_number(str(v)) and num(v) > 0 and filtro in ("ambos", moeda(iid)):
            out.append((iid, v))
    return out


def linhas_inventario(us, filtro="ambos"):
    """[(chave_divisão, emoji, nome, [linhas])] na ordem das divisões da loja. Linha: '- 1x Nome [ ID ]'."""
    por = {}
    for iid, v in _itens_do(us, filtro):
        ordem, emoji, nome = DIVISOES.get(iid, (10 ** 6, "🛒", "Outros"))
        g = por.setdefault((emoji, _sem_acento(nome)), [ordem, emoji, nome, []])
        g[0] = min(g[0], ordem)
        gasto = int(_saldo(us, f"leth_uses_{iid}"))
        sobra = f" · {int(num(v)) * usos_de(iid) - gasto} usos restantes" if gasto and usos_de(iid) > 1 else ""
        g[3].append((iid, f"- {fmt(num(v))}x {nome_item(iid)} [ {iid} ]{sobra}"))
    return [(o, e, n, [ln for _, ln in sorted(ls)]) for o, e, n, ls in sorted(por.values(), key=lambda g: (g[0], g[2]))]


def valor_inventario(us, filtro="ambos"):
    """(valor em S-Ryo/S-Token, valor em Ryo): soma preço x quantidade dos itens que o jogador tem."""
    sr = ry = 0
    for iid, v in _itens_do(us, filtro):
        if moeda(iid) == "ryo":
            ry += preco(iid) * num(v)
        else:
            sr += preco(iid) * num(v)
    return sr, ry


def bloco_valor(us, filtro="ambos", ryo=None):
    """Valor dos itens (só das lojas do filtro) e, embaixo, a carteira do jogador."""
    ryo = ryo or emo("ryo")
    sr, ry = valor_inventario(us, filtro)
    linhas = ["> ## [💰] Valor do inventário"]
    if filtro != "ryo":
        linhas.append(f"- {emo('sryo')} {emo('stoken')} **{_n(sr)}** (S-Ryo/S-Token)")
    if filtro == "ryo" or ry:
        linhas.append(f"- {ryo} **{_n(ry)}** Ryo (itens da Loja de Ryo)")
    linhas += ["", "> ## [👛] Carteira", f"- {emo('sryo')} **{_n(_saldo(us, VAR_SRYO))}** S-Ryo",
               f"- {emo('stoken')} **{_n(_saldo(us, VAR_STOKEN))}** S-Token", f"- {ryo} **{_n(_saldo(us, VAR_RYO))}** Ryo"]
    return "\n".join(linhas)


def embeds_inventario(uid, us, filtro="ambos", ryo=None):
    """Inventário agrupado por divisão da loja, o valor dos itens e a carteira:
    > ## [🥋] Taijutsu
    - 1x Ryusoken [ 050 ]"""
    blocos = ["\n".join([f"> ## [{e}] {n}", *ls]) for _, e, n, ls in linhas_inventario(us, filtro)]
    cab = f"<@{uid}>\n"
    if not blocos:
        blocos = ["(nenhum item)"]
    blocos.append(bloco_valor(us, filtro, ryo))
    paginas, atual = [], cab
    for b in blocos:
        if len(atual) + len(b) + 2 > INV_LIMITE and atual.strip() != cab.strip():
            paginas.append(atual)
            atual = ""
        atual += b + "\n\n"
    paginas.append(atual)
    titulo = "🎒 Inventário" + ("" if filtro == "ambos" else f" · {FILTROS_INV[filtro]}")
    return [_embed(titulo + (f" ({i + 1}/{len(paginas)})" if len(paginas) > 1 else ""), t.rstrip()) for i, t in enumerate(paginas)]


class InventarioView(_ViewDono):
    """Dropdown que filtra o inventário por loja. Re-renderiza com o escopo já lido: trocar o filtro não lê o Supabase."""

    def __init__(self, dono, uid, us, ryo):
        super().__init__(dono, timeout=EXPIRA)
        self.uid, self.us, self.ryo, self.message = uid, us, ryo, None
        icones = {"ambos": "🎒", "sryo": emo("sryo"), "ryo": ryo}
        self.sel = discord.ui.Select(placeholder="Filtrar por loja", options=[
            discord.SelectOption(label=rot, value=k, emoji=icones[k], default=k == "ambos") for k, rot in FILTROS_INV.items()])
        self.sel.callback = self.filtrar
        self.add_item(self.sel)

    async def filtrar(self, interaction):
        filtro = self.sel.values[0]
        for o in self.sel.options:
            o.default = o.value == filtro
        await interaction.response.edit_message(embeds=embeds_inventario(self.uid, self.us, filtro, self.ryo)[:10], view=self)

    async def on_timeout(self):
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except Exception:
                pass


async def _inventariocmd(bot, message, args):
    if args and args[0].lower() == "mudarmoeda":
        return await _mudarmoeda(bot, message, args[1:])
    uid, _ = _alvo(args)
    uid = uid or message.author.id
    await _stock_vars(bot.base)
    us = await bot.base.load_scope("user", str(uid))
    ryo = lembrar_pref(uid, us) if uid == message.author.id else await carregar_pref(bot.base, message.author.id)
    view = InventarioView(message.author.id, uid, us, ryo)
    view.message = await _say(message, embeds=embeds_inventario(uid, us, ryo=ryo)[:10], view=view)


async def _mudarmoeda(bot, message, args):
    """Alterna (ou define com `ryoj` / `ryo`) o emoji de Ryo que o jogador vê. Uma escrita."""
    uid = message.author.id
    pedido = args[0].lower() if args else ""
    if pedido and pedido not in EMOJI_RYO:
        return await _say(message, "Uso: `!inventario mudarmoeda` (alterna) ou `!inventario mudarmoeda ryoj|ryo`.")
    if not pedido:
        await carregar_pref(bot.base, uid)
        pedido = "ryo" if _PREF_RYO[str(uid)] == "ryoj" else "ryoj"
    await bot.base.upsert_many([("user", str(uid), VAR_EMOJI_RYO, pedido)])
    _PREF_RYO[str(uid)] = pedido
    await _say(message, embed=_embed("💱 Emoji de Ryo alterado", f"Agora o seu Ryo aparece como {EMOJI_RYO[pedido]}.\n"
                                     f"-# Opções: {' · '.join(f'{e} `{k}`' for k, e in EMOJI_RYO.items())}"))


# ------------------------------------------------------------------ Ryo: conversão, saldo e recarga do Supabase
def _valor(txt):
    t = (txt or "").strip().lower().replace(",", ".")
    return round(float(t), 2) if re.fullmatch(r"\d+(\.\d{1,2})?", t) else None


async def converter(bot, uid, qtd_sryo):
    """S-Ryo -> Ryo (1 S-Ryo = 100 Ryo). Nunca o contrário. Uma gravação só (os dois saldos juntos). Devolve (sryo_gasto, ryo_ganho, saldo_sryo, saldo_ryo)."""
    uid = str(uid)
    async with bot.locks.setdefault(int(uid), asyncio.Lock()):
        us = await bot.base.load_scope("user", uid)
        lembrar_pref(uid, us)
        sr, ry = _saldo(us, VAR_SRYO), _saldo(us, VAR_RYO)
        if qtd_sryo is None:                       # "tudo"
            qtd_sryo = sr
        if qtd_sryo <= 0:
            raise ErroLoja("Informe quantos S-Ryo quer converter (ex.: `!converter 5` ou `!converter tudo`).")
        if sr < qtd_sryo:
            raise ErroLoja(f"S-Ryo insuficiente (você tem {_n(sr)}).")
        ganho = round(qtd_sryo * RYO_POR_SRYO, 2)
        novo_sr, novo_ry = round(sr - qtd_sryo, 2), round(ry + ganho, 2)
        try:
            await _gravar(bot.base, [("user", uid, VAR_SRYO, fmt(novo_sr)), ("user", uid, VAR_RYO, fmt(novo_ry))])
        except Exception:
            log.exception("loja: falha ao converter S-Ryo de %s", uid)
            try:
                chegou = _saldo(await bot.base.load_scope("user", uid), VAR_RYO) == novo_ry
            except Exception:
                chegou = False
            if not chegou:
                raise ErroLoja("Não consegui converter agora. **Nada foi alterado.** Tente de novo em instantes.")
    await _log(bot, codigo=_codigo(), tipo="conversao", user_id=uid, staff_id=None, item_id=None, item_nome="S-Ryo → Ryo",
               quantidade=1, valor_total=ganho, pago_sryo=qtd_sryo, pago_stoken=0, estoque_antes=None, estoque_depois=None,
               obs=f"{_n(qtd_sryo)} S-Ryo -> {_n(ganho)} Ryo")
    return qtd_sryo, ganho, novo_sr, novo_ry


async def _convercmd(bot, message, args):
    uso = "Uso: `!converter <quantidade de S-Ryo>` ou `!converter tudo`. 1 S-Ryo = 100 Ryo. Não é possível converter Ryo em S-Ryo."
    if not args:
        return await _say(message, uso)
    tudo = args[0].lower() in ("tudo", "all", "todos")
    qtd = None if tudo else _valor(args[0])
    if not tudo and qtd is None:
        return await _say(message, uso)
    try:
        gasto, ganho, sr, ry = await converter(bot, message.author.id, qtd)
    except ErroLoja as e:
        return await _say(message, f"❌ {e}")
    ryo = emo_ryo(message.author.id)
    await _say(message, embed=_embed("💱 Conversão feita", f"{emo('sryo')} **{_n(gasto)}** S-Ryo → {ryo} **{_n(ganho)}** Ryo\n\n"
                                     f"Saldo: {emo('sryo')} {_n(sr)} S-Ryo · {ryo} {_n(ry)} Ryo", rodape="1 S-Ryo = 100 Ryo · não dá para voltar"))


async def _recarregar(bot, message):
    """Staff: força a leitura do Supabase (estoque, itens novos, Loja de Ryo) e refaz as páginas."""
    antes = {i for i in ESTOQUE if i not in _BASE}
    bot.base._leth_sync = False
    try:
        rows = await _stock_rows(bot.base)
    except Exception as ex:
        log.exception("loja: recarga forçada falhou")
        return await _say(message, f"❌ Não consegui ler o Supabase: `{type(ex).__name__}: {ex}`. A loja continua com os últimos dados que o bot tinha.")
    novos = sorted(i for i in ESTOQUE if i not in _BASE and i not in antes)
    ryo = sorted(i for i in ESTOQUE if moeda(i) == "ryo")
    desc = [f"Itens lidos: **{len(rows)}** · no catálogo do bot: **{len(ESTOQUE)}**",
            f"Loja de Ryo: **{len(ryo)}** item(ns)",
            f"Itens novos desde a última leitura: " + (", ".join(f"`{i}` {nome_item(i)}" for i in novos) if novos else "nenhum"),
            f"Páginas: loja de S-Ryo **{len(PAGINAS['sryo'])}** · Loja de Ryo **{len(PAGINAS['ryo'])}**"]
    await _say(message, embed=_embed("🔄 Loja recarregada do Supabase", "\n".join(desc)))


# (comando, o que faz, quem pode). É a ÚNICA lista da ajuda: ao criar um comando novo da loja, acrescente aqui.
AJUDA = [
    ("!shop · !loja", "Abre a loja (cada item em um cartão: nome, ID, preço, estoque e descrição). Botões **Voltar / Comprar / Avançar / Trocar**; ao comprar: ID do item → quantidade → pagar em S-Ryo, S-Token ou dividido. "
                      "**Trocar** alterna entre a loja de S-Ryo/S-Token e a **Loja de Ryo** (itens pagos só em Ryo). `!shop ryo` já abre na Loja de Ryo. Itens com estoque de 80 a 99 são infinitos (∞). Sai um comprovante.", False),
    ("!converter <S-Ryo|tudo>", "Troca S-Ryo por **Ryo** (1 S-Ryo = 100 Ryo). Só nesse sentido: Ryo não volta a S-Ryo.", False),
    ("!inventario [@jogador]", "Mostra os itens que você (ou o jogador) tem, **agrupados por categoria da loja** (`> ## [🥋] Taijutsu` e, embaixo, `- 1x Item [ ID ]`), o **valor do inventário** (preço × quantidade) e a **carteira** (S-Ryo, S-Token e Ryo). "
                               "O menu embaixo filtra por **Ambas as lojas / Loja de S-Ryo / Loja de Ryo**. Também `!inventário`.", False),
    ("!inventario mudarmoeda [ryoj|ryo]", f"Troca o emoji de Ryo que **você** vê no bot (inventário, loja, conversão, salário): {EMOJI_RYO['ryoj']} ↔ {EMOJI_RYO['ryo']}. Sem nada, alterna.", False),
    ("!esgotados", "Lista os itens da loja que estão sem estoque.", False),
    ("!historico [@jogador] [qtd]", "Suas últimas compras, entregas e remoções (até 25). Ver o de outro jogador é só da staff. Também `!histórico`.", False),
    ("!ajudaloja", "Mostra esta lista. Também `!lojaajuda`.", False),
    ("!historico todos [qtd]", "Histórico geral da loja, inclusive os ajustes de estoque.", True),
    ("!daritem @jogador ID [qtd] [forcar]", "Entrega um item sem cobrar e tira do estoque (`forcar` entrega mesmo sem estoque). Gera comprovante.", True),
    ("!removeritem @jogador ID [qtd] [devolver]", "Tira o item do inventário do jogador (`devolver` põe de volta no estoque). Registra no histórico e avisa no canal dele.", True),
    ("!iteminfo ID", "Ficha de um item da Loja de Ryo: preço, descrição, usos, requisitos, prazo, estoque e imagem.", False),
    ("!devolveritem @jogador ID [qtd]", "Só ADM: devolve um item gasto, sem mexer no estoque da loja.", True),
    ("!additem [estoque]", "Abre o formulário de item novo (nome, descrição, valor, moeda, categoria). Loja de Ryo usa IDs a partir de 900. Sem número, o estoque é ∞.", True),
    ("!edititem ID|nome", "Reabre o formulário preenchido para editar o item (a moeda não muda).", True),
    ("!excluiritem ID|nome", "Tira o item da loja, com confirmação. Quem já comprou continua com ele.", True),
    ("!setestoque ID qtd", "Define o estoque do item. Avisa os canais quando chega a 0.", True),
    ("!addestoque ID qtd", "Soma ao estoque (use número negativo para tirar). Avisa quando chega a 0.", True),
    ("!addryo · !subryo · !setryo @jogador valor", "Soma, tira ou define o Ryo do jogador (comandos do CC: importe `ryo_comandos.json`).", True),
    ("!recarregarloja", "Força a leitura do Supabase: estoque, itens novos e Loja de Ryo (use se a loja não acompanhar o banco). Também `!lerloja`.", True),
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
    await _say(message, f"📦 `{iid}` {nome_item(iid)}: estoque {antes} → **{depois}**." + (" (∞: de 80 a 99 o estoque é infinito)" if _inf(depois) else ""))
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
