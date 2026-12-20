"""Variáveis permanentes. ExecStore = cache por execução (1 leitura por escopo, 1 escrita em lote no fim)."""
import time
import json
from datetime import datetime, timezone
from pathlib import Path
from . import chakra_check
from .util import fmt, is_number, num

SCOPES = ("user", "channel", "server", "message")


class MemoryStore:
    """Backend em memória (testes / uso offline). Persiste em JSON se `path` for dado."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.data = {}
        if self.path and self.path.exists():
            self.data = {tuple(k.split("|", 1)): v for k, v in json.loads(self.path.read_text("utf-8")).items()}
        self.arsenal_path = self.path.with_name(self.path.name + ".arsenal.json") if self.path else None
        self.arsenal = json.loads(self.arsenal_path.read_text("utf-8")) if self.arsenal_path and self.arsenal_path.exists() else {}
        self.shoplog_path = self.path.with_name(self.path.name + ".shoplog.json") if self.path else None
        self.shoplog = json.loads(self.shoplog_path.read_text("utf-8")) if self.shoplog_path and self.shoplog_path.exists() else []
        self.stock_path = self.path.with_name(self.path.name + ".stock.json") if self.path else None
        self.stock = json.loads(self.stock_path.read_text("utf-8")) if self.stock_path and self.stock_path.exists() else {}
        self.lu_path = self.path.with_name(self.path.name + ".levelup.json") if self.path else None
        self.lu = json.loads(self.lu_path.read_text("utf-8")) if self.lu_path and self.lu_path.exists() else {"config": {}, "slots": {}}
        self.vz_path = self.path.with_name(self.path.name + ".vazio.json") if self.path else None
        self.vz = json.loads(self.vz_path.read_text("utf-8")) if self.vz_path and self.vz_path.exists() else {}
        for k in ("rascunho", "embeds", "status"):
            self.vz.setdefault(k, {})
        self.rd_path = self.path.with_name(self.path.name + ".raids.json") if self.path else None
        self.rd = json.loads(self.rd_path.read_text("utf-8")) if self.rd_path and self.rd_path.exists() else {}
        self.rd.setdefault("seq", 0)
        self.rd.setdefault("bosses", {})
        self.rc_path = self.path.with_name(self.path.name + ".recompensas.json") if self.path else None
        self.rc = json.loads(self.rc_path.read_text("utf-8")) if self.rc_path and self.rc_path.exists() else {}
        self.rc.setdefault("recompensas", {})      # "id" -> linha
        self.rc.setdefault("recebidos", {})        # "id" -> [user_id, ...]

    def _dump_arsenal(self):
        if self.arsenal_path:
            self.arsenal_path.write_text(json.dumps(self.arsenal, ensure_ascii=False), "utf-8")

    async def list_arsenal(self):
        """Comandos importados: [{token, filename, payload, added_by}]."""
        return [dict(v, token=k) for k, v in sorted(self.arsenal.items())]

    async def save_arsenal(self, items, added_by):
        for it in items:
            self.arsenal[it["token"]] = {"filename": it.get("filename", ""), "payload": it, "added_by": str(added_by)}
        self._dump_arsenal()

    async def delete_arsenal(self, token):
        found = self.arsenal.pop(token, None) is not None
        self._dump_arsenal()
        return found

    async def add_shop_log(self, row):
        """Histórico da loja (compras e entregas). No Supabase: tabela leth_shop_log."""
        self.shoplog.append(dict(row, created_at=datetime.now(timezone.utc).isoformat()))
        if self.shoplog_path:
            self.shoplog_path.write_text(json.dumps(self.shoplog, ensure_ascii=False), "utf-8")

    async def list_shop_log(self, uid=None, limit=10):
        rows = [r for r in self.shoplog if uid is None or r.get("user_id") == str(uid)]
        return list(reversed(rows))[:limit]

    # estoque da loja (no Supabase: tabela leth_shop_stock)
    def _dump_stock(self):
        if self.stock_path:
            self.stock_path.write_text(json.dumps(self.stock, ensure_ascii=False), "utf-8")

    async def stock_list(self):
        return {k: dict(v) for k, v in self.stock.items()}

    async def stock_upsert(self, rows):
        for r in rows:
            self.stock.setdefault(r["item_id"], {}).update(r)
        self._dump_stock()

    async def stock_update(self, iid, fields):
        if iid in self.stock:
            self.stock[iid].update(fields)
            self._dump_stock()

    async def trocar_id_item(self, antigo, novo):
        """Leva estoque, inventários, usos e histórico para o ID novo."""
        if novo in self.stock:
            raise ValueError("ID em uso")
        self.stock[novo] = dict(self.stock.pop(antigo), item_id=novo)
        for (escopo, _), vars_ in self.data.items():
            for p in ("leth_shop_", "leth_uses_"):
                if escopo == "user" and p + antigo in vars_:
                    vars_[p + novo] = vars_.pop(p + antigo)
        for r in self.shoplog:
            if r.get("item_id") == antigo:
                r["item_id"] = novo
        self._dump_stock()
        await self.upsert_many([])

    # embed de level-up (no Supabase: tabelas levelup_config e levelup_slots)
    def _dump_lu(self):
        if self.lu_path:
            self.lu_path.write_text(json.dumps(self.lu, ensure_ascii=False), "utf-8")

    async def levelup_get(self, gid):
        r = self.lu["config"].get(str(gid))
        return dict(r) if r else None

    async def levelup_save(self, gid, row):
        self.lu["config"].setdefault(str(gid), {}).update(row, guild_id=str(gid))
        self._dump_lu()

    async def levelup_slots(self, gid):
        return {k: dict(v) for k, v in self.lu["slots"].get(str(gid), {}).items()}

    async def levelup_slot_save(self, gid, nome, row):
        self.lu["slots"].setdefault(str(gid), {})[nome] = dict(row, guild_id=str(gid), nome=nome)
        self._dump_lu()

    async def levelup_slot_del(self, gid, nome):
        self.lu["slots"].get(str(gid), {}).pop(nome, None)
        self._dump_lu()

    # raids (no Supabase: tabela raid_bosses, ver schema_raids.sql)
    def _dump_rd(self):
        if self.rd_path:
            self.rd_path.write_text(json.dumps(self.rd, ensure_ascii=False), "utf-8")

    async def raid_create(self, row):
        self.rd["seq"] += 1
        agora = datetime.now(timezone.utc).isoformat()
        r = dict(row, id=self.rd["seq"], criado_em=agora, atualizado_em=agora)
        r.setdefault("ativo", True)
        self.rd["bosses"][str(r["id"])] = r
        self._dump_rd()
        return dict(r)

    async def raid_get(self, rid):
        r = self.rd["bosses"].get(str(rid))
        return dict(r) if r else None

    async def raid_update(self, rid, fields):
        r = self.rd["bosses"].get(str(rid))
        if r is None:
            return None
        r.update(fields, atualizado_em=datetime.now(timezone.utc).isoformat())
        self._dump_rd()
        return dict(r)

    async def raid_delete(self, rid):
        self.rd["bosses"].pop(str(rid), None)
        self._dump_rd()

    async def raid_list(self, guild_id=None, channel_id=None, ativos=True):
        rows = [dict(r) for r in self.rd["bosses"].values()
                if (guild_id is None or r.get("guild_id") == str(guild_id))
                and (channel_id is None or r.get("channel_id") == str(channel_id))
                and (not ativos or r.get("ativo"))]
        return sorted(rows, key=lambda r: r["id"])

    # recompensas programadas (no Supabase: tabelas recompensas e recompensas_recebidas, ver schema_recompensas.sql)
    def _dump_rc(self):
        if self.rc_path:
            self.rc_path.write_text(json.dumps(self.rc, ensure_ascii=False), "utf-8")

    async def recompensa_criar(self, row):
        """Cria com o menor ID livre (1-999). Devolve a linha ou None se os 999 IDs estão em uso."""
        usados = {int(k) for k in self.rc["recompensas"]}
        livre = next((i for i in range(1, 1000) if i not in usados), None)
        if livre is None:
            return None
        r = dict(row, id=livre, criado_em=datetime.now(timezone.utc).isoformat())
        self.rc["recompensas"][str(livre)] = r
        self.rc["recebidos"].pop(str(livre), None)
        self._dump_rc()
        return dict(r)

    async def recompensa_obter(self, rid):
        r = self.rc["recompensas"].get(str(int(rid)))
        return dict(r) if r else None

    async def recompensa_listar(self, guild_id):
        rows = [dict(r) for r in self.rc["recompensas"].values() if r.get("guild_id") == str(guild_id)]
        return sorted(rows, key=lambda r: r["id"])

    async def recompensa_editar(self, rid, fields):
        r = self.rc["recompensas"].get(str(int(rid)))
        if r is None:
            return None
        r.update(fields)
        self._dump_rc()
        return dict(r)

    async def recompensa_remover(self, rid):
        self.rc["recompensas"].pop(str(int(rid)), None)
        self.rc["recebidos"].pop(str(int(rid)), None)
        self._dump_rc()

    async def recompensa_recebidos(self, rid):
        return set(self.rc["recebidos"].get(str(int(rid)), []))

    async def recompensa_marcar(self, rid, uids):
        atual = self.rc["recebidos"].setdefault(str(int(rid)), [])
        atual.extend(str(u) for u in uids if str(u) not in atual)
        self._dump_rc()

    # embed do Vazio (no Supabase: tabelas vazio_rascunho, vazio_embeds e vazio_status)
    def _dump_vz(self):
        if self.vz_path:
            self.vz_path.write_text(json.dumps(self.vz, ensure_ascii=False), "utf-8")

    async def vazio_rascunho_get(self, uid):
        r = self.vz["rascunho"].get(str(uid))
        return dict(r) if r else None

    async def vazio_rascunho_save(self, uid, row):
        self.vz["rascunho"].setdefault(str(uid), {}).update(row, user_id=str(uid))
        self._dump_vz()

    async def vazio_embeds(self, uid):
        return {k: dict(v) for k, v in self.vz["embeds"].get(str(uid), {}).items()}

    async def vazio_embed_save(self, uid, chave, row):
        self.vz["embeds"].setdefault(str(uid), {}).setdefault(chave, {}).update(row, user_id=str(uid), chave=chave)
        self._dump_vz()

    async def vazio_embed_del(self, uid, chave):
        self.vz["embeds"].get(str(uid), {}).pop(chave, None)
        self._dump_vz()

    async def vazio_status_get(self, uid):
        r = self.vz["status"].get(str(uid))
        return dict(r) if r else None

    async def vazio_status_save(self, uid, row):
        self.vz["status"].setdefault(str(uid), {}).update(row, user_id=str(uid))
        self._dump_vz()

    async def load_scope(self, scope, sid):
        return dict(self.data.get((scope, sid), {}))

    async def list_values(self, scope, name):
        """[(scope_id, valor)] de todas as linhas com essa variável (usado no ranking de XP)."""
        return [(sid, v[name]) for (sc, sid), v in self.data.items() if sc == scope and name in v]

    async def upsert_players(self, rows):
        """Nomes dos jogadores (id, username, nome de exibição): só o Supabase guarda; em memória não faz nada."""
        return None

    async def upsert_many(self, rows):
        for scope, sid, name, value in rows:
            self.data.setdefault((scope, sid), {})[name] = value
        if self.path:
            self.path.write_text(json.dumps({f"{a}|{b}": v for (a, b), v in self.data.items()}, ensure_ascii=False), "utf-8")


class SupabaseStore:
    """Backend Supabase (tabela cc_vars, ver schema.sql). Requer `pip install supabase`."""

    def __init__(self, url, key, table="cc_vars"):
        self.url, self.key, self.table, self.client = url, key, table, None

    async def connect(self):
        from supabase import acreate_client
        self.client = await acreate_client(self.url, self.key)

    async def load_scope(self, scope, sid):
        res = await (self.client.table(self.table).select("name,value")
                     .eq("scope", scope).eq("scope_id", sid).range(0, 4999).execute())
        return {r["name"]: r["value"] for r in res.data}

    async def list_values(self, scope, name):
        out, start, page = [], 0, 1000
        while True:
            res = await (self.client.table(self.table).select("scope_id,value").eq("scope", scope).eq("name", name)
                         .order("scope_id").range(start, start + page - 1).execute())
            out += [(r["scope_id"], r["value"]) for r in res.data]
            if len(res.data) < page:
                return out
            start += page

    async def list_arsenal(self):
        """Comandos importados (tabela cc_arsenal): [{token, filename, payload, added_by, added_at}]."""
        out, start, page = [], 0, 1000
        while True:
            res = await (self.client.table("cc_arsenal").select("token,filename,payload,added_by,added_at")
                         .order("added_at").range(start, start + page - 1).execute())
            out += res.data
            if len(res.data) < page:
                return out
            start += page

    async def save_arsenal(self, items, added_by):
        rows = [{"token": it["token"], "filename": it.get("filename", ""), "payload": it, "added_by": str(added_by)}
                for it in items]
        await self.client.table("cc_arsenal").upsert(rows, on_conflict="token").execute()

    async def delete_arsenal(self, token):
        res = await self.client.table("cc_arsenal").delete().eq("token", token).execute()
        return bool(res.data)

    async def add_shop_log(self, row):
        await self.client.table("leth_shop_log").insert(row).execute()

    async def trocar_id_item(self, antigo, novo):
        await self.client.rpc("leth_trocar_item_id", {"p_old": antigo, "p_new": novo}).execute()

    async def list_shop_log(self, uid=None, limit=10):
        q = self.client.table("leth_shop_log").select("*")
        if uid is not None:
            q = q.eq("user_id", str(uid))
        res = await q.order("created_at", desc=True).limit(limit).execute()
        return res.data

    async def levelup_get(self, gid):
        res = await self.client.table("levelup_config").select("*").eq("guild_id", str(gid)).execute()
        return res.data[0] if res.data else None

    async def levelup_save(self, gid, row):
        await self.client.table("levelup_config").upsert(dict(row, guild_id=str(gid)), on_conflict="guild_id").execute()

    async def levelup_slots(self, gid):
        res = await self.client.table("levelup_slots").select("*").eq("guild_id", str(gid)).execute()
        return {r["nome"]: r for r in res.data}

    async def levelup_slot_save(self, gid, nome, row):
        await self.client.table("levelup_slots").upsert(dict(row, guild_id=str(gid), nome=nome), on_conflict="guild_id,nome").execute()

    async def levelup_slot_del(self, gid, nome):
        await self.client.table("levelup_slots").delete().eq("guild_id", str(gid)).eq("nome", nome).execute()

    # raids (schema_raids.sql)
    async def raid_create(self, row):
        res = await self.client.table("raid_bosses").insert(dict(row)).execute()
        return res.data[0]

    async def raid_get(self, rid):
        res = await self.client.table("raid_bosses").select("*").eq("id", int(rid)).execute()
        return res.data[0] if res.data else None

    async def raid_update(self, rid, fields):
        res = await self.client.table("raid_bosses").update(dict(fields, atualizado_em=datetime.now(timezone.utc).isoformat())).eq("id", int(rid)).execute()
        return res.data[0] if res.data else None

    async def raid_delete(self, rid):
        await self.client.table("raid_bosses").delete().eq("id", int(rid)).execute()

    async def raid_list(self, guild_id=None, channel_id=None, ativos=True):
        q = self.client.table("raid_bosses").select("*")
        if guild_id is not None:
            q = q.eq("guild_id", str(guild_id))
        if channel_id is not None:
            q = q.eq("channel_id", str(channel_id))
        if ativos:
            q = q.eq("ativo", True)
        res = await q.order("id").execute()
        return res.data

    # recompensas programadas (schema_recompensas.sql)
    async def recompensa_criar(self, row):
        """Cria com o menor ID livre (1-999); tenta de novo se outro processo pegou o mesmo ID. None = os 999 IDs estão em uso."""
        for _ in range(5):
            res = await self.client.table("recompensas").select("id").execute()
            usados = {int(r["id"]) for r in res.data}
            livre = next((i for i in range(1, 1000) if i not in usados), None)
            if livre is None:
                return None
            try:
                res = await self.client.table("recompensas").insert(dict(row, id=livre)).execute()
                return res.data[0]
            except Exception as ex:
                if "duplicate" not in str(ex).lower() and "23505" not in str(ex):
                    raise
        raise RuntimeError("não consegui reservar um ID de recompensa (muitas tentativas simultâneas)")

    async def recompensa_obter(self, rid):
        res = await self.client.table("recompensas").select("*").eq("id", int(rid)).execute()
        return res.data[0] if res.data else None

    async def recompensa_listar(self, guild_id):
        res = await self.client.table("recompensas").select("*").eq("guild_id", str(guild_id)).order("id").execute()
        return res.data

    async def recompensa_editar(self, rid, fields):
        res = await self.client.table("recompensas").update(dict(fields)).eq("id", int(rid)).execute()
        return res.data[0] if res.data else None

    async def recompensa_remover(self, rid):
        await self.client.table("recompensas").delete().eq("id", int(rid)).execute()      # o histórico some junto (on delete cascade)

    async def recompensa_recebidos(self, rid):
        res = await self.client.table("recompensas_recebidas").select("user_id").eq("recompensa_id", int(rid)).execute()
        return {str(r["user_id"]) for r in res.data}

    async def recompensa_marcar(self, rid, uids):
        rows = [dict(recompensa_id=int(rid), user_id=str(u)) for u in uids]
        if rows:
            await self.client.table("recompensas_recebidas").upsert(rows, on_conflict="recompensa_id,user_id").execute()

    # embed do Vazio (schema_vazio.sql)
    async def vazio_rascunho_get(self, uid):
        res = await self.client.table("vazio_rascunho").select("*").eq("user_id", str(uid)).execute()
        return res.data[0] if res.data else None

    async def vazio_rascunho_save(self, uid, row):
        await self.client.table("vazio_rascunho").upsert(dict(row, user_id=str(uid)), on_conflict="user_id").execute()

    async def vazio_embeds(self, uid):
        res = await self.client.table("vazio_embeds").select("*").eq("user_id", str(uid)).execute()
        return {r["chave"]: r for r in res.data}

    async def vazio_embed_save(self, uid, chave, row):
        await self.client.table("vazio_embeds").upsert(dict(row, user_id=str(uid), chave=chave), on_conflict="user_id,chave").execute()

    async def vazio_embed_del(self, uid, chave):
        await self.client.table("vazio_embeds").delete().eq("user_id", str(uid)).eq("chave", chave).execute()

    async def vazio_status_get(self, uid):
        res = await self.client.table("vazio_status").select("*").eq("user_id", str(uid)).execute()
        return res.data[0] if res.data else None

    async def vazio_status_save(self, uid, row):
        await self.client.table("vazio_status").upsert(dict(row, user_id=str(uid)), on_conflict="user_id").execute()

    async def stock_list(self):
        res = await self.client.table("leth_shop_stock").select("*").execute()
        return {r["item_id"]: r for r in res.data}

    async def stock_upsert(self, rows):
        """Insere/atualiza linhas COMPLETAS (todas as colunas que você quer manter)."""
        await self.client.table("leth_shop_stock").upsert(rows, on_conflict="item_id").execute()

    async def stock_update(self, iid, fields):
        await self.client.table("leth_shop_stock").update(fields).eq("item_id", iid).execute()

    async def upsert_many(self, rows):
        for k in range(0, len(rows), 500):
            chunk = [{"scope": s, "scope_id": i, "name": n, "value": v} for s, i, n, v in rows[k:k + 500]]
            await self.client.table(self.table).upsert(chunk, on_conflict="scope,scope_id,name").execute()


class ExecStore:
    """Uma instância por execução de comando: lê cada escopo uma vez e grava tudo no final.

    uid/label -> acompanha o chakra do autor: se o comando terminou com menos chakra do que começou, grava
                 `ultimogasto` (quanto), `ultimogasto_cmd` (qual comando) e `ultimogasto_ts` (quando) para o !anular.
    """

    def __init__(self, base, uid=None, label=""):
        self.base, self.cache, self.dirty = base, {}, set()
        self.label = label
        self.uid = str(uid) if uid is not None else None
        self._chakra0 = None
        self.avisos = []          # [(user_id, texto)]: o bot envia no canal depois do comando (modo desativado, desmaio)

    async def _scope(self, scope, sid):
        key = (scope, str(sid))
        if key not in self.cache:
            self.cache[key] = await self.base.load_scope(*key)
            if key == ("user", self.uid):
                v = self.cache[key].get("chakra")
                self._chakra0 = num(v) if v is not None and is_number(str(v)) else None
        return self.cache[key]

    async def scope(self, scope, sid):
        """Variáveis do escopo (a mesma dict que get/set usam; leitura única por execução)."""
        return await self._scope(scope, sid)

    async def get(self, scope, sid, name):
        return (await self._scope(scope, sid)).get(name)

    async def set(self, scope, sid, name, value):
        (await self._scope(scope, sid))[name] = value
        self.dirty.add((scope, str(sid), name))

    def _gasto_rows(self):
        """Linhas do registro de gasto (vazio se o chakra do autor não diminuiu)."""
        if self.uid is None or self._chakra0 is None:
            return []
        atual = self.cache.get(("user", self.uid), {}).get("chakra")
        if atual is None or not is_number(str(atual)):
            return []
        delta = num(atual) - self._chakra0
        self._chakra0 = num(atual)
        if delta >= 0:
            return []
        return [("user", self.uid, "ultimogasto", fmt(round(-delta, 6))),
                ("user", self.uid, "ultimogasto_cmd", self.label),
                ("user", self.uid, "ultimogasto_ts", str(int(time.time())))]

    def _checar_chakra(self):
        """Desativa modos por falta de chakra e marca o desmaio (ccpy/chakra_check.py). Só em memória, só em quem teve
        chakra/chakraextra alterado e já está carregado: não lê nada do Supabase e entra no mesmo lote de escrita."""
        for sid in {i for s, i, n in self.dirty if s == "user" and n in ("chakra", "chakraextra")}:
            d = self.cache[("user", sid)]
            mudancas, avisos = chakra_check.avaliar(d)
            for n, v in mudancas.items():
                if str(d.get(n, "")) != v:
                    d[n] = v
                    self.dirty.add(("user", sid, n))
            self.avisos += [(sid, a) for a in avisos]

    async def flush(self):
        if self.dirty:
            self._checar_chakra()
            rows = [(s, i, n, self.cache[(s, i)][n]) for s, i, n in sorted(self.dirty)]
            self.dirty.clear()
            await self.base.upsert_many(rows + self._gasto_rows())