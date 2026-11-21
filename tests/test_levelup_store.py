"""Embed de level-up no Supabase: usa um Supabase FALSO que só aceita as tabelas/colunas do schema_levelup.sql.
Prova que (1) tudo o que o código grava existe no SQL, (2) o dado vai para as tabelas e não para o cc_vars,
(3) o cc_vars antigo é migrado, (4) se a tabela não existe, o erro aparece (não fica escondido)."""
import asyncio, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    import discord  # noqa
except ImportError:       # ambiente sem discord.py: só montar() usa; aqui não é testado
    import types
    sys.modules["discord"] = types.SimpleNamespace(Embed=object, Colour=int)
import levelup_embed as L
from ccpy.splitstore import SplitStore

SQL = (ROOT / "schema_levelup.sql").read_text("utf-8")
TABELAS = {}
for nome, corpo in re.findall(r"create table if not exists public\.(\w+) \((.*?)\n\);", SQL, re.S):
    TABELAS[nome] = {l.split()[0] for l in corpo.splitlines() if l.strip() and not l.strip().startswith(("primary", "--"))}


class Q:
    def __init__(s, db, t): s.db, s.t, s.op, s.f, s.row, s.conf = db, t, "select", [], None, None
    def select(s, *a): return s
    def eq(s, c, v): s.f.append((c, v)); return s
    def upsert(s, row, on_conflict=None): s.op, s.row, s.conf = "upsert", row, on_conflict; return s
    def delete(s): s.op = "delete"; return s
    async def execute(s):
        if s.t not in s.db.tabelas:
            raise Exception(f"PGRST205 Could not find the table 'public.{s.t}' in the schema cache")
        rows = s.db.dados.setdefault(s.t, [])
        if s.op == "upsert":
            extra = set(s.row) - s.db.tabelas[s.t]
            if extra:
                raise Exception(f"PGRST204 coluna inexistente em {s.t}: {extra}")
            chave = [c.strip() for c in s.conf.split(",")]
            for r in rows:
                if all(r.get(c) == s.row.get(c) for c in chave):
                    r.update(s.row); break
            else:
                rows.append(dict(s.row))
        sel = [r for r in rows if all(r.get(c) == v for c, v in s.f)]
        if s.op == "delete":
            s.db.dados[s.t] = [r for r in rows if r not in sel]
        return type("R", (), {"data": [dict(r) for r in sel] if s.op == "select" else []})()


class Fake:
    def __init__(s, tabelas): s.tabelas, s.dados = tabelas, {}
    def table(s, t): return Q(s, t)


def novo(tabelas):
    b = SplitStore.__new__(SplitStore)
    b.client = Fake(tabelas)
    kv = {}
    async def load_scope(scope, sid): return dict(kv.get((scope, sid), {}))
    async def upsert_many(rows):
        for sc, sid, k, v in rows: kv.setdefault((sc, sid), {})[k] = v
    b.load_scope, b.upsert_many, b.kv = load_scope, upsert_many, kv
    return b


ok = bad = 0
def t(nome, cond):
    global ok, bad
    print(("PASS " if cond else "FAIL ") + nome); ok += cond; bad += (not cond)


async def main():
    L._erros.set([])
    b = novo(TABELAS)
    await L._gravar(b, "1", por=7, canal="555", cfg=dict(L.PADRAO, titulo="Oi {user}", cor=0xFF9900), slot_ativo="x")
    await L._gravar_slots(b, "1", {"x": dict(L.PADRAO, titulo="Oi")}, por=7)
    s = await L._ler(b, "1")
    t("embed grava e lê das tabelas levelup_config/levelup_slots", s["canal"] == "555" and s["cfg"]["titulo"] == "Oi {user}" and s["cfg"]["cor"] == 0xFF9900 and "x" in s["slots"])
    t("nada foi para o cc_vars (server_vars)", not b.kv)
    t("sem erros registrados", L._erros.get() == [])
    await L._apagar_slot(b, "1", "x")
    t("apagar slot remove da tabela", (await L._ler(b, "1"))["slots"] == {})

    # migração do cc_vars antigo
    L._erros.set([])
    b = novo(TABELAS)
    import json
    b.kv[("server", "2")] = {"lvlup_canal": "999", "lvlup_cfg": json.dumps({"titulo": "Antigo"}), "lvlup_slots": json.dumps({"natal": {"titulo": "Natal"}}), "lvlup_slot_ativo": "natal"}
    s = await L._ler(b, "2")
    t("migra canal/cfg/slots do cc_vars", s["canal"] == "999" and s["cfg"]["titulo"] == "Antigo" and s["slots"]["natal"]["titulo"] == "Natal" and s["ativo"] == "natal")
    t("depois da migração os dados estão nas tabelas", len(b.client.dados["levelup_slots"]) == 1 and b.client.dados["levelup_config"][0]["canal_id"] == "999")

    # tabela inexistente: cai no cc_vars MAS o erro fica registrado para avisar a staff
    L._erros.set([])
    b = novo({})
    await L._gravar(b, "3", por=7, canal="42")
    t("sem tabela: grava no modo provisório", b.kv[("server", "3")]["lvlup_canal"] == "42")
    t("sem tabela: erro registrado (aparece no chat)", len(L._erros.get()) == 1 and "PGRST205" in L._erros.get()[0])

async def main2():
    """O comando de verdade (handle): com a tabela ausente, a resposta no chat traz o aviso com o erro."""
    class G:
        id = 9
        def get_channel(s, i): return object()
    class M:
        guild, author = G(), type("A", (), {"id": 1})()
    class Bot: base = novo({})
    saida = []
    async def say(m, text=None, embed=None): saida.append(text or "")
    await L.handle(Bot, M, "!lvlcanal", "<#123456789012345678>", None, lambda m, l: True, say)
    t("handle: sem tabela, a staff é avisada no chat com o erro", "Não consegui gravar no Supabase" in saida[-1] and "PGRST205" in saida[-1])
    Bot.base = novo(TABELAS)
    await L.handle(Bot, M, "!lvlcanal", "<#123456789012345678>", None, lambda m, l: True, say)
    t("handle: com as tabelas, grava e NÃO mostra aviso", "Supabase" not in saida[-1] and Bot.base.client.dados["levelup_config"][0]["canal_id"] == "123456789012345678")

asyncio.run(main())
asyncio.run(main2())
print(f"\n{ok}/{ok + bad} passaram")
sys.exit(1 if bad else 0)
