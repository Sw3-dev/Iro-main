"""Testes do SplitStore (roteamento user/channel/server/message, merge do jsonb, upsert em lote) sem rede:
um cliente Supabase falso em memória imita só o que o SplitStore usa."""
import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ccpy.splitstore import COL_TO_VAR, STATUS_COLS, SplitStore
from ccpy.store import ExecStore


def ok(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


class Res:
    def __init__(self, data):
        self.data = data


class FakeDB:
    def __init__(self):
        self.status, self.vars, self.kv, self.cc_vars = {}, {}, {}, {}
        self.calls = []   # (tabela, conjunto de colunas) de cada upsert


class Q:
    def __init__(self, db, table):
        self.db, self.t, self.f, self.op, self.neg, self.sel = db, table, [], None, False, ""

    @property
    def not_(self):
        self.neg = True
        return self

    def select(self, cols):
        self.op, self.sel = "select", cols
        return self

    def eq(self, c, v):
        self.f.append(("eq", c, v))
        return self

    def is_(self, c, v):
        self.f.append(("notnull" if self.neg else "isnull", c, None))
        self.neg = False
        return self

    def range(self, a, b): return self
    def limit(self, n): return self
    def order(self, c): return self

    def upsert(self, rows, on_conflict=""):
        self.op, self.rows, self.oc = "upsert", rows, on_conflict
        return self

    async def execute(self):
        db, t = self.db, self.t
        if self.op == "upsert":
            keys = {frozenset(r) for r in self.rows}
            assert len(keys) == 1, "upsert em lote com conjuntos de colunas diferentes (o PostgREST zeraria as ausentes)"
            db.calls.append((t, tuple(sorted(next(iter(keys))))))
            for r in self.rows:
                if t == "player_status":
                    db.status.setdefault(r["user_id"], {}).update(r)
                elif t in ("channel_vars", "server_vars"):
                    idc = "channel_id" if t == "channel_vars" else "guild_id"
                    db.kv[(t, r[idc], r["name"])] = r["value"]
                elif t == "cc_vars":
                    db.cc_vars[(r["scope"], r["scope_id"], r["name"])] = r["value"]
            return Res([])
        eqs = {c: v for k, c, v in self.f if k == "eq"}
        if t == "player_status":
            rows = [dict(r) for r in db.status.values()]
            if "user_id" in eqs:
                rows = [r for r in rows if r["user_id"] == eqs["user_id"]]
            for _k, c, _v in [x for x in self.f if x[0] == "notnull"]:
                rows = [r for r in rows if r.get(c) is not None]
            if "player_vars(vars)" in self.sel:
                for r in rows:
                    r["player_vars"] = {"vars": db.vars[r["user_id"]]} if r["user_id"] in db.vars else None
            return Res(rows)
        if t == "player_vars":
            return Res([{"user_id": u, "vars": v} for u, v in sorted(db.vars.items())])
        if t in ("channel_vars", "server_vars"):
            idc = "channel_id" if t == "channel_vars" else "guild_id"
            rows = [{idc: i, "name": n, "value": v} for (tt, i, n), v in db.kv.items() if tt == t]
            if idc in eqs:
                rows = [r for r in rows if r[idc] == eqs[idc]]
            if "name" in eqs:
                rows = [r for r in rows if r["name"] == eqs["name"]]
            return Res(rows)
        if t == "cc_vars":
            rows = [{"name": n, "value": v, "scope_id": i} for (s, i, n), v in db.cc_vars.items()
                    if s == eqs.get("scope") and i == eqs.get("scope_id")]
            return Res(rows)
        raise AssertionError(t)


class Rpc:
    def __init__(self, db, patches): self.db, self.p = db, patches

    async def execute(self):
        for uid, patch in self.p.items():
            self.db.status.setdefault(uid, {"user_id": uid})
            self.db.vars.setdefault(uid, {}).update(patch)
        self.db.calls.append(("rpc", tuple(sorted(self.p))))
        return Res([])


class FakeClient:
    def __init__(self, db): self.db = db
    def table(self, name): return Q(self.db, name)

    def rpc(self, fn, args):
        assert fn == "cc_merge_player_vars"
        return Rpc(self.db, args["p_patches"])


def make():
    s = SplitStore("u", "k")
    s.db = FakeDB()
    s.client = FakeClient(s.db)
    return s


async def main():
    r = []
    # ---- mapa
    r.append(ok(len(STATUS_COLS) == 56 and STATUS_COLS["s-token"] == "s_token", "mapa de status: 56 variáveis, s-token -> s_token"))
    r.append(ok(STATUS_COLS["hpmáximo"] != STATUS_COLS["hpmaximo"], "hpmáximo e hpmaximo são colunas diferentes"))
    sql = (ROOT / "schema_v3.sql").read_text("utf-8")
    cols_sql = set(re.findall(r"add column if not exists (\w+) text", sql))
    r.append(ok(cols_sql == set(COL_TO_VAR), "schema_v3.sql tem exatamente as colunas de STATUS_COLS"))
    r.append(ok(all(f"'{v}'" in sql for v in STATUS_COLS), "migração do schema_v3.sql cobre todas as variáveis do mapa"))

    # ---- roteamento de escrita
    s = make()
    await s.upsert_many([("user", "1", "hp", "100"), ("user", "1", "chakra", "50"), ("user", "1", "S-token".lower(), "7"),
                         ("user", "1", "hpmáximo", "3200"), ("user", "1", "hpmaximo", "3520"),
                         ("user", "1", "minion1", "x"), ("user", "1", "água", "1"),
                         ("channel", "c1", "loot1", "espada"), ("server", "g1", "xpboost", "25"),
                         ("message", "m1", "algo", "1")])
    st = s.db.status["1"]
    r.append(ok(st["hp"] == "100" and st["s_token"] == "7" and st["hp_maximo_base"] == "3200" and st["hp_maximo"] == "3520",
                "status vai para colunas (acento e hífen traduzidos)"))
    r.append(ok(s.db.vars["1"] == {"minion1": "x", "água": "1"}, "variável fora do mapa cai no jsonb"))
    r.append(ok(s.db.kv[("channel_vars", "c1", "loot1")] == "espada" and s.db.kv[("server_vars", "g1", "xpboost")] == "25",
                "canal e servidor vão para channel_vars / server_vars"))
    r.append(ok(s.db.cc_vars[("message", "m1", "algo")] == "1", "escopo message continua em cc_vars"))

    # ---- leitura
    got = await s.load_scope("user", "1")
    r.append(ok(got["hpmáximo"] == "3200" and got["hpmaximo"] == "3520" and got["s-token"] == "7" and got["minion1"] == "x"
                and got["água"] == "1", "load_scope devolve os nomes originais do CC (status + jsonb)"))
    r.append(ok("sryo" not in got and "nome" not in got and "username" not in got, "coluna vazia/identidade não vira variável (-> 'undefined')"))
    r.append(ok(await s.load_scope("user", "999") == {}, "player inexistente: vazio"))
    r.append(ok(await s.load_scope("channel", "c1") == {"loot1": "espada"} and await s.load_scope("server", "g1") == {"xpboost": "25"}
                and await s.load_scope("message", "m1") == {"algo": "1"}, "leitura de canal, servidor e mensagem"))

    # ---- upsert em lote: agrupa por conjunto de colunas
    s.db.calls.clear()
    await s.upsert_many([("user", "2", "hp", "1"), ("user", "3", "hp", "2"), ("user", "4", "hp", "3"), ("user", "4", "chakra", "9")])
    sets = [c for t, c in s.db.calls if t == "player_status"]
    r.append(ok(len(sets) == 2 and ("hp", "user_id") in sets and ("chakra", "hp", "user_id") in sets,
                "usuários com colunas diferentes viram upserts separados (nada é zerado)"))
    r.append(ok(s.db.status["1"]["hp"] == "100", "linha de outro player não é tocada"))

    # ---- merge do jsonb não apaga o que já existe
    await s.upsert_many([("user", "1", "minion2", "y")])
    r.append(ok(s.db.vars["1"] == {"minion1": "x", "água": "1", "minion2": "y"}, "rpc faz merge no jsonb (não substitui)"))
    await s.upsert_many([("user", "77", "zushitonpeso", "3")])
    r.append(ok("77" in s.db.status and s.db.vars["77"] == {"zushitonpeso": "3"}, "player só com variável de jsonb também ganha linha de status"))

    # ---- nomes
    await s.upsert_players([("1", "jp", "J.P")])
    r.append(ok(s.db.status["1"]["username"] == "jp" and s.db.status["1"]["hp"] == "100", "upsert_players só mexe em username/display_name"))

    # ---- ranking
    await s.upsert_many([("user", "1", "xp", "5000"), ("user", "2", "xp", "30")])
    r.append(ok(sorted(await s.list_values("user", "xp")) == [("1", "5000"), ("2", "30")], "list_values de status (xp)"))
    r.append(ok(await s.list_values("user", "minion1") == [("1", "x")], "list_values de variável do jsonb"))
    r.append(ok(await s.list_values("server", "xpboost") == [("g1", "25")], "list_values de servidor"))

    # ---- integração com o ExecStore (como o interpretador usa)
    s2 = make()
    ex = ExecStore(s2)
    await ex.set("user", "5", "hp", "2000")
    await ex.set("user", "5", "sryo", "985")
    await ex.set("user", "5", "ataqueranbu", "1")
    await ex.set("channel", "c9", "raidacontecendo", "true")
    await ex.flush()
    ex2 = ExecStore(s2)
    r.append(ok(await ex2.get("user", "5", "hp") == "2000" and await ex2.get("user", "5", "sryo") == "985"
                and await ex2.get("user", "5", "ataqueranbu") == "1" and await ex2.get("user", "5", "nao_existe") is None
                and await ex2.get("channel", "c9", "raidacontecendo") == "true", "ExecStore: grava e lê de volta (inexistente = None)"))

    print(f"\n{sum(r)}/{len(r)} passaram")
    return all(r)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
