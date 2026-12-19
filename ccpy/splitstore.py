"""SplitStore: variáveis do CC divididas em tabelas (ver schema_v3.sql).

  user    -> player_status (uma coluna `text` por variável de status) + player_vars (jsonb com todo o resto)
  channel -> channel_vars (channel_id, name, value)
  server  -> server_vars  (guild_id, name, value)
  message -> message_vars (message_id, name, value)

A interface é a mesma do SupabaseStore (load_scope / list_values / upsert_many / upsert_players; o arsenal é herdado),
então o interpretador, o levels.py e o natives.py não mudam. Variável de usuário que não está em STATUS_COLS cai
sozinha no jsonb: variável nova de um comando importado NÃO exige migração.

Para mover uma variável para uma coluna: acrescente em STATUS_COLS, rode o ALTER TABLE correspondente (schema_v3.sql)
e copie os valores antigos do jsonb.
"""
import re
from collections import defaultdict

from .store import SupabaseStore

# Variáveis de status (nome do CC em minúsculas -> coluna de player_status). Todas as colunas são `text`:
# o CC guarda tudo como texto ("-0", "1.10", "nenhum"), e coluna numérica mudaria isso.
_PLAIN = """
nome clan raca racadesc alignment alignmenttitulo olho sryo essencias doces fotodorgshinobi corbarrastatus
chakrasabio chakraeremitaativo
hp hpextra chakra chakraextra danoextra defesa subs defesamax metadechakramax umquartochakramax
rolldef rolldefadd rollofe rollofeadd
modoum mododois modotres modogigante modo1 modo2 modo3 modog
chpextra1 cchextra1 cdanextra1 defextra1 chpextra2 cchextra2 cdanextra2 defextra2
chpextrag cchextrag cdanextrag defextrag
xp nivel xpboost
""".split()
STATUS_COLS = {n: n for n in _PLAIN}
STATUS_COLS.update({
    "s-token": "s_token",
    "hpmaximo": "hp_maximo",                    # máximo DEPOIS do bônus de raça (o !rs grava HPmaximo = HP final)
    "hpmáximo": "hp_maximo_base",               # máximo ANTES da raça (o !rs grava hpmáximo = HP do nível)
    "chmaximo": "chakra_maximo",
    "chakramáximo": "chakra_maximo_base",
})
COL_TO_VAR = {c: v for v, c in STATUS_COLS.items()}
RESERVED_COLS = {"user_id", "username", "display_name", "updated_at"}
assert len(COL_TO_VAR) == len(STATUS_COLS), "duas variáveis apontam para a mesma coluna"
assert all(re.fullmatch(r"[a-z][a-z0-9_]*", c) and c not in RESERVED_COLS for c in COL_TO_VAR), "coluna inválida"
assert all(v == v.lower() for v in STATUS_COLS), "nomes de variável precisam estar em minúsculas"

KV_TABLES = {"channel": ("channel_vars", "channel_id"), "server": ("server_vars", "guild_id"),
             "message": ("message_vars", "message_id")}
T_STATUS, T_VARS, RPC_MERGE = "player_status", "player_vars", "cc_merge_player_vars"


class SplitStore(SupabaseStore):
    def _t(self, name):
        return self.client.table(name)

    async def _all(self, build):
        """Pagina uma consulta. `build` devolve um builder NOVO a cada chamada (com order por chave estável)."""
        out, start, page = [], 0, 1000
        while True:
            res = await build().range(start, start + page - 1).execute()
            out += res.data
            if len(res.data) < page:
                return out
            start += page

    # ---------------- leitura ----------------
    async def load_scope(self, scope, sid):
        if scope == "user":
            # 1 requisição: a linha de status + o jsonb (FK 1:1 player_vars.user_id -> player_status.user_id)
            res = await self._t(T_STATUS).select(f"*,{T_VARS}(vars)").eq("user_id", sid).limit(1).execute()
            if not res.data:
                return {}
            row = res.data[0]
            out = {COL_TO_VAR[c]: v for c, v in row.items() if c in COL_TO_VAR and v is not None}
            pv = row.get(T_VARS)
            if isinstance(pv, list):
                pv = pv[0] if pv else None
            for k, v in ((pv or {}).get("vars") or {}).items():
                out[k] = v if isinstance(v, str) else str(v)
            return out
        if scope in KV_TABLES:
            table, idcol = KV_TABLES[scope]
            res = await self._t(table).select("name,value").eq(idcol, sid).range(0, 4999).execute()
            return {r["name"]: r["value"] for r in res.data}
        return await super().load_scope(scope, sid)

    async def list_values(self, scope, name):
        """[(id, valor)] de todo mundo que tem essa variável (usado no ranking de XP)."""
        if scope == "user":
            col = STATUS_COLS.get(name)
            if col:
                rows = await self._all(lambda: self._t(T_STATUS).select(f"user_id,{col}").not_.is_(col, "null").order("user_id"))
                return [(r["user_id"], r[col]) for r in rows]
            rows = await self._all(lambda: self._t(T_VARS).select("user_id,vars").order("user_id"))
            return [(r["user_id"], r["vars"][name]) for r in rows if name in (r["vars"] or {})]
        if scope in KV_TABLES:
            table, idcol = KV_TABLES[scope]
            rows = await self._all(lambda: self._t(table).select(f"{idcol},value").eq("name", name).order(idcol))
            return [(r[idcol], r["value"]) for r in rows]
        return await super().list_values(scope, name)

    async def values_of(self, scope, name, ids):
        """{id: valor} de uma coluna de status, só para os jogadores pedidos (confere o XP antes de gravar em lote)."""
        col = STATUS_COLS.get(name) if scope == "user" else None
        if col is None:
            return {i: (await self.load_scope(scope, i)).get(name) for i in ids}
        out = {}
        for k in range(0, len(ids), 200):
            res = await self._t(T_STATUS).select(f"user_id,{col}").in_("user_id", ids[k:k + 200]).execute()
            out.update({r["user_id"]: r[col] for r in res.data})
        return out

    # ---------------- escrita ----------------
    async def upsert_many(self, rows):
        status, extra = defaultdict(dict), defaultdict(dict)
        kv, other = defaultdict(dict), []
        for scope, sid, name, value in rows:
            if scope == "user":
                col = STATUS_COLS.get(name)
                if col:
                    status[sid][col] = value
                else:
                    extra[sid][name] = value
            elif scope in KV_TABLES:
                kv[scope][(sid, name)] = value
            else:
                other.append((scope, sid, name, value))

        # player_status: um upsert por CONJUNTO de colunas. O PostgREST preenche coluna ausente com NULL num upsert em
        # lote; agrupando por conjunto idêntico, nenhuma coluna que não foi alterada é apagada.
        groups = defaultdict(list)
        for uid, cols in status.items():
            groups[tuple(sorted(cols))].append({"user_id": uid, **cols})
        for group in groups.values():
            for k in range(0, len(group), 500):
                await self._t(T_STATUS).upsert(group[k:k + 500], on_conflict="user_id").execute()

        # player_vars: merge atômico no banco (vars || novo); cria a linha de status se faltar
        ids = list(extra)
        for k in range(0, len(ids), 200):
            patches = {uid: extra[uid] for uid in ids[k:k + 200]}
            await self.client.rpc(RPC_MERGE, {"p_patches": patches}).execute()

        for scope, items in kv.items():
            table, idcol = KV_TABLES[scope]
            data = [{idcol: sid, "name": n, "value": v} for (sid, n), v in items.items()]
            for k in range(0, len(data), 500):
                await self._t(table).upsert(data[k:k + 500], on_conflict=f"{idcol},name").execute()

        if other:
            await super().upsert_many(other)

    async def upsert_players(self, rows):
        """Nomes (id, username, display_name) vão para player_status; as outras colunas da linha não são tocadas."""
        for k in range(0, len(rows), 500):
            chunk = [{"user_id": u, "username": n, "display_name": d} for u, n, d in rows[k:k + 500]]
            await self._t(T_STATUS).upsert(chunk, on_conflict="user_id").execute()
