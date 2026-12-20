"""Comandos nativos do ccpy (não vêm do CC): !importar (arsenal permanente de comandos) e !cargo (cargos próprios do bot)."""
import asyncio
import io
import logging
import json
import os
import re
import socket
import sys
import time
import unicodedata
import zipfile
from pathlib import Path


import discord

import statusop
from ccpy import arsenal, levels
from ccpy.util import fmt, is_number, num

log = logging.getLogger("ccpy.natives")

_INICIO = time.time()      # quando esta cópia do bot ligou (para o !instancia)


async def _instancia(bot, message, level_of):
    """!instancia (staff): mostra DE ONDE esta resposta está saindo. Se o bot estiver respondendo em dobro, use este comando:
    cada cópia ligada responde com o seu PID, máquina e pasta, e dá para ver qual é a cópia extra."""
    if not _staff(message, level_of):
        return await _say(message, "Você não tem permissão para isso. Só Command Makers, Testers e Donos podem usar o !instancia.")
    try:
        import getpass
        usuario = getpass.getuser()
    except Exception:
        usuario = "?"
    ligada = int(time.time() - _INICIO)
    h, m, sec = ligada // 3600, ligada % 3600 // 60, ligada % 60
    desde = time.strftime("%d/%m %H:%M:%S", time.localtime(_INICIO))
    await _say(message,
               "🖥️ **Esta cópia do bot**\n"
               f"• PID `{os.getpid()}` · máquina `{socket.gethostname()}` · usuário `{usuario}`\n"
               f"• Pasta: `{Path(__file__).resolve().parent}`\n"
               f"• Ligada há {h}h{m:02d}m{sec:02d}s (desde {desde})\n"
               f"• Armazenamento: `{type(bot.base).__name__}` · Python {sys.version.split()[0]}\n"
               "-# Se este comando receber **duas** respostas com PIDs ou pastas diferentes, há duas cópias do bot ligadas.")


PRIORITY = {"!importar", "!cargo", "!recompensar", "!recompensas", "!recompensa", "!raid", "!raidstatus", "!raidstart", "!raidstart2", "!raiddmg", "!raiddmg2", "!raidheal", "!raidheal2",
            "!raidrename", "!raidrename2", "!raidset", "!raidset2", "!raidstatus2"}   # os comandos de nível (LEVEL_CMDS, mais abaixo) também são tratados antes dos do CC   # tratado ANTES dos comandos do CC (nenhum golpe importado pode sequestrar o gatilho)


async def _say(message, text=None, embed=None):
    if embed is not None:
        await message.reply(text, embed=embed, mention_author=False)
    else:
        await message.reply(text, mention_author=False)


def _emb(titulo, desc="", rodape=None, cor=0x5865F2):
    e = discord.Embed(title=titulo, description=desc, colour=discord.Colour(cor))
    if rodape:
        e.set_footer(text=rodape)
    return e


IMPORTAR_AUTORIZADOS = {680157105592074285, 634899575492182036}     # além do dono e dos Command Creators, podem usar o !importar


def _is_owner(message, level_of):
    """Quem pode usar o !importar: dono do servidor, Command Creator (COMMAND_CREATOR_IDS) ou ID em IMPORTAR_AUTORIZADOS."""
    return (message.author.id == message.guild.owner_id or message.author.id in IMPORTAR_AUTORIZADOS
            or level_of(message.author) >= 5)


def _tokens_linhas(registry, filtro=""):
    """Linhas `token · arquivo · gatilhos · origem` de TODOS os comandos carregados (zip original + arsenal), filtráveis."""
    import re as _re
    f = _norm(filtro)
    linhas = []
    for c in registry.commands:
        origem = "arsenal" if c.source == "arsenal" else "zip original"
        trig = ", ".join(f"`{t}`" for t in c.triggers[:4]) + ("…" if len(c.triggers) > 4 else "")
        linhas.append((f"`{c.token or '—'}` **{c.filename}** · {c.ttype} · {trig} · {origem}", c.token, c.filename, " ".join(c.triggers)))
    for nome, tk in registry.lib_tokens.items():
        linhas.append((f"`{tk or '—'}` **{nome}** · library", tk, nome, nome))
    for label, why in registry.skipped:
        if "substituído pelo arsenal" in why:
            m = _re.match(r"(.*) \[(.*)\]$", label)
            fn, tk = (m.group(1), m.group(2)) if m else (label, "")
            linhas.append((f"`{tk}` **{fn}** · zip original · ↪ substituído pelo arsenal", tk, fn, ""))
    if f:
        linhas = [l for l in linhas if f in _norm(" ".join(str(x) for x in l[1:]))]
    return [l[0] for l in sorted(linhas, key=lambda l: _norm(l[2]))]


def _clip(lines, limit=1800):
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"


def _summary(rep, saved):
    lines = []
    for it in rep.accepted:
        trig = ", ".join(f"`{t.strip()}`" for t in str(it.get("tword", "")).split("|") if t.strip())
        tag = " (atualizado)" if any(f"[{it['token']}]" in r for r in rep.replaced) else ""
        lines.append(f"{'✅' if saved else '🔎'} **{it['filename']}** [{it['token']}] · {it['ttype']} · {trig} · permissão {it['minperms']}{tag}")
    lines += [f"❌ **{label}** — {why}" for label, why in rep.rejected]
    lines += [f"⚠️ **{label}** — {why}" for label, why in rep.warnings]
    return lines


COMMAND_MAKERS_ID = 1529861458475880508
IMPORTAR_LEITURA = {"tokens", "token", "buscar", "exportar"}      # o que o cargo Command Makers pode usar (nada que altere)


class PesquisaArsenal(discord.ui.Modal, title="Pesquisar no arsenal"):
    campo = discord.ui.TextInput(label="Título (ou gatilho, se não achar)", max_length=60)

    def __init__(self, view):
        super().__init__()
        self.v = view

    async def on_submit(self, interaction):
        termo = self.campo.value.strip()
        r = self.v._procurar(termo) if termo else None
        if not r:
            return await interaction.response.send_message(f"Nada encontrado para `{termo}`.", ephemeral=True)
        v = self.v
        v.modo, v.campo, v.termo = r[0], r[1], termo
        v.pag = 0
        for n, pg in enumerate(v._paginas()):
            if any(f"`{r[2]['token']}`" in l.split(" ", 1)[0] for l in pg):
                v.pag = n
                break
        await v._atualizar(interaction)


class ArsenalView(discord.ui.View):
    """!importar listar: embed paginado, com botão para alternar entre todos / só ativos / só removidos."""
    MODOS = ("todos", "ativos", "removidos")
    POR_PAGINA = 15

    def __init__(self, autor_id, itens):
        super().__init__(timeout=300)
        self.autor_id, self.itens, self.modo, self.pag, self.msg = autor_id, itens, 0, 0, None
        self.termo, self.campo = "", ""      # pesquisa ativa (campo: "nome" ou "trig"): só sublinha, não refaz consulta
        self._sync()

    def _filtrados(self):
        m = self.MODOS[self.modo]
        return [i for i in self.itens if m == "todos" or (m == "removidos") == i["rem"]]

    def _linha(self, i):
        def sub(txt, campo):
            if self.termo and self.campo == campo:
                return re.sub(re.escape(self.termo), lambda m: f"__{m.group(0)}__", txt, flags=re.I)
            return txt
        return f"`{i['token']}` **{sub(i['nome'], 'nome')}** — {sub(i['trig'], 'trig')}"

    def _procurar(self, termo):
        """Acha o 1º item (na visão atual; senão em todos) pelo título; se não houver, pelo trigger. Só memória, sem Supabase."""
        t = _norm(termo)
        for modo in (self.modo, 0):
            vis = [i for i in self.itens if self.MODOS[modo] == "todos" or (self.MODOS[modo] == "removidos") == i["rem"]]
            for campo in ("nome", "trig"):
                for i in vis:
                    if t in _norm(i[campo]):
                        return modo, campo, i
        return None

    def _paginas(self):
        linhas, paginas, atual, tam = [self._linha(i) for i in self._filtrados()], [], [], 0
        for l in linhas:
            if atual and (tam + len(l) > 3500 or len(atual) >= self.POR_PAGINA):
                paginas.append(atual); atual, tam = [], 0
            atual.append(l); tam += len(l) + 1
        if atual:
            paginas.append(atual)
        return paginas

    def embed(self):
        paginas = self._paginas()
        self.pag = min(self.pag, max(len(paginas) - 1, 0))
        n_rem = sum(1 for i in self.itens if i["rem"])
        desc = "\n".join(paginas[self.pag]) if paginas else "Nenhum comando nesta visão."
        return _emb(f"📦 Arsenal — {self.MODOS[self.modo]}", desc,
                    f"Página {self.pag + 1 if paginas else 0}/{len(paginas)} · {len(self._filtrados())} comando(s) · "
                    f"{len(self.itens) - n_rem} ativos, {n_rem} removidos", 0x3498DB)

    def _sync(self):
        n = len(self._paginas())
        self.anterior.disabled = self.pag <= 0
        self.proxima.disabled = self.pag >= n - 1
        for o in self.filtro.options:
            o.default = o.value == self.MODOS[self.modo]

    async def _atualizar(self, interaction):
        self._sync()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def interaction_check(self, interaction):
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Só quem usou o comando pode mexer nesta lista.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def anterior(self, interaction, button):
        self.pag = max(0, self.pag - 1)
        await self._atualizar(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def proxima(self, interaction, button):
        self.pag += 1
        await self._atualizar(interaction)

    @discord.ui.select(placeholder="Filtro", row=1, options=[
        discord.SelectOption(label="Todos os comandos", value="todos", emoji="📦"),
        discord.SelectOption(label="Só ativos", value="ativos", emoji="✅"),
        discord.SelectOption(label="Só removidos", value="removidos", emoji="🗑️")])
    async def filtro(self, interaction, select):
        self.modo, self.pag, self.termo = self.MODOS.index(select.values[0]), 0, ""
        await self._atualizar(interaction)

    @discord.ui.button(label="🔍 Pesquisar", style=discord.ButtonStyle.success)
    async def pesquisar(self, interaction, button):
        await interaction.response.send_modal(PesquisaArsenal(self))

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.msg:
            try:
                await self.msg.edit(view=self)
            except Exception:
                pass


async def _importar(bot, message, args, level_of):
    sub, rest = (args[0].lower() if args else ""), args[1:]
    if not _is_owner(message, level_of):
        maker = any(r.id == COMMAND_MAKERS_ID for r in getattr(message.author, "roles", ()))
        if not maker:
            return await _say(message, "Só o dono do servidor e os autorizados podem usar o !importar.")
        if sub not in IMPORTAR_LEITURA:
            return await _say(message, "Command Makers só podem **ver tokens** (`!importar tokens`) e **puxar o JSON** (`!importar exportar`). "
                                       "Importar, remover e validar são só do dono e dos autorizados.")
    if sub in ("comando", "comandos", "validar", "testar"):
        save = sub in ("comando", "comandos")
        files = [a for a in message.attachments]
        if not files:
            return await _say(message, "Anexe o arquivo `.json` do comando na mesma mensagem: `!importar comando` + arquivo.")
        lines, saved_n = [], 0
        for att in files:
            if not att.filename.lower().endswith(".json"):
                lines.append(f"❌ **{att.filename}** — só aceito arquivos `.json`")
                continue
            if att.size > arsenal.MAX_BYTES:
                lines.append(f"❌ **{att.filename}** — maior que {arsenal.MAX_BYTES // 1024} KB")
                continue
            rep = arsenal.inspect(await att.read(), bot.registry)
            if save and rep.accepted:
                await bot.base.save_arsenal(rep.accepted, message.author.id)
                saved_n += len(rep.accepted)
            lines += _summary(rep, save)
        if save and saved_n:
            await bot.reload_registry()
            lines.append(f"\n📦 {saved_n} comando(s) guardado(s) no arsenal e já ativos. Total: {len(bot.registry.commands)} comandos.")
        elif not save:
            lines.append("\n(Só validei; nada foi salvo. Use `!importar comando` para guardar.)")
        return await _say(message, _clip(lines))
    if sub in ("tokens", "token", "buscar"):
        pag = 1
        if rest and rest[-1].isdigit() and (len(rest) > 1 or len(rest[0]) <= 3):
            pag, rest = max(1, int(rest[-1])), rest[:-1]
        filtro = " ".join(rest)
        linhas = _tokens_linhas(bot.registry, filtro)
        if not linhas:
            return await _say(message, f"Nenhum comando encontrado para `{filtro}`." if filtro else "Nenhum comando carregado.")
        paginas, atual, tam = [], [], 0
        for l in linhas:
            if atual and (tam + len(l) > 3600 or len(atual) >= 20):
                paginas.append(atual); atual, tam = [], 0
            atual.append(l); tam += len(l) + 1
        paginas.append(atual)
        pag = min(pag, len(paginas))
        e = _emb(f"🔑 Tokens{' — ' + filtro if filtro else ''}", "\n".join(paginas[pag - 1]),
                 f"Página {pag}/{len(paginas)} · {len(linhas)} resultado(s) · `!importar tokens <nome> [página]`", 0x3498DB)
        return await _say(message, embed=e)
    if sub in ("listar", "lista"):
        rows = await bot.base.list_arsenal()
        if not rows:
            return await _say(message, "O arsenal está vazio.")
        itens = [{"token": str(r["token"]), "nome": str(r["filename"]),
                  "trig": ", ".join(t.strip() for t in str(r["payload"].get("tword", "")).split("|")),
                  "rem": "(removido)" in str(r["filename"]).lower()} for r in rows]
        view = ArsenalView(message.author.id, itens)
        view.msg = await message.reply(embed=view.embed(), view=view, mention_author=False)
        return
    if sub in ("remover", "apagar") and rest:
        ok = await bot.base.delete_arsenal(rest[0])
        if ok:
            await bot.reload_registry()
        return await _say(message, f"`{rest[0]}` {'removido do arsenal.' if ok else 'não está no arsenal (comandos do zip original não são removidos por aqui).'}")
    if sub == "exportar":
        rows = await bot.base.list_arsenal()
        if not rows:
            return await _say(message, "O arsenal está vazio.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for r in rows:
                name = re.sub(r"[^\w-]+", "_", r["filename"] or "comando")[:40]
                z.writestr(f"{name}-{r['token']}.json", json.dumps(r["payload"], ensure_ascii=False, indent=2))
        buf.seek(0)
        return await message.reply("Backup do arsenal (mesmo formato do CC):", file=discord.File(buf, "comandos-arsenal.zip"),
                                   mention_author=False)
    await _say(message, "Uso: `!importar comando` (+ .json anexado) · `!importar validar` (+ .json, não salva) · "
                        "`!importar listar` · `!importar remover <token>` · `!importar exportar`")


# ---------------- !cargo: cargos PRÓPRIOS do bot (substituem os cargos do Discord) ----------------
# O cargo fica guardado no banco do bot (variável de usuário `cargo_<nome>` = 1), não no Discord.
# Os comandos do CC continuam usando `$hasRole[$authorID;<ID do cargo do Discord>]`: o bot traduz esse ID para o cargo
# próprio correspondente (tabela ROLES abaixo). Para incluir outro cargo, basta uma linha nova em ROLES.
ACEITAR_CARGO_DO_DISCORD = False   # False = cargos da tabela ROLES só valem se forem do bot. Os demais (testers, donos, adms) seguem no Discord.

# nome do comando -> (ID do cargo ANTIGO no Discord, nome de exibição, apelidos, categoria)
ESP, BIJ, RACA, SANNIN, KKG, UPG = "esp", "bij", "raca", "sannin", "kkg", "upg"
CATEGORIAS = [(ESP, "[🥋] Especialidades:"), (SANNIN, "[🐸] Sannin:"), (KKG, "[🧿] Kekkei Genkai:"), (UPG, "[⬆️] Upgrade:"),
              (BIJ, "[🦊] Bijuus:"), (RACA, "[🧬] Raças:")]
ROLES = {
    "taijutsu": (1134285258888589323, "Taijutsu", (), ESP),
    "genjutsu": (1134285261069635605, "Genjutsu", (), ESP),
    "ninjutsu": (1134285260486615050, "Ninjutsu", (), ESP),
    "kenjutsu": (1137782250818261053, "Kenjutsu", (), ESP),
    "ninjutsu medicinal": (1134285264269881506, "Ninjutsu Medicinal", (), ESP),
    "kinjutsu": (1134285262726385795, "Kinjutsu", (), ESP),
    "marionetismo": (1134285265305870458, "Marionetismo", (), ESP),
    # Sannin (None = cargo só do bot, sem ID antigo no Discord)
    "senninsapos":   (1134285287476965416, "Sennin dos Sapos", ("sapos", "sennindossapos"), SANNIN),
    "senninlesmas":  (1134285286281584742, "Sennin das Lesmas", ("lesmas", "sennindaslesmas"), SANNIN),
    "senninscobras": (1134285288194183209, "Sennin das Cobras", ("cobras", "sennindascobras"), SANNIN),
    "senninmacacos": (1144031689505513492, "Sennin dos Macacos", ("macacos", "sennindosmacacos"), SANNIN),
    "senninmadeira": (1134285285656641586, "Sennin da Madeira", ("sennindamadeira",), SANNIN),
    # Kekkei Genkai (None = cargo só do bot, sem ID antigo no Discord)
    "som": (1134285336302866442, "Som", (), KKG),
    "salmoura": (1163559669428666378, "Salmoura", (), KKG),
    "escuridao": (1134285338597150870, "Escuridão", (), KKG),
    "magnetismo": (1134285339494727771, "Magnetismo", (), KKG),
    "cristal": (1134285340518125608, "Cristal", (), KKG),
    "poeira": (1134285341059203133, "Poeira", (), KKG),
    "pedra": (1134285342699180092, "Pedra", (), KKG),
    "onda": (1134285343722582086, "Onda", (), KKG),
    "osso": (1134285344813109248, "Osso", (), KKG),
    "aonokaton": (1134285345823928441, "Ao No Katon", (), KKG),
    "sombras": (1134285324848205834, "Sombras", ("sombra",), KKG),
    "acido": (1134285325791920248, "Ácido", (), KKG),
    "fumaca": (None, "Fumaça", (), KKG),
    "aco": (None, "Aço", (), KKG),
    "tremor": (None, "Tremor", (), KKG),
    "tornado": (None, "Tornado", (), KKG),
    "genkiton": (None, "Genkiton", (), KKG),
    "gravidade": (None, "Gravidade", (), KKG),
    "alma": (None, "Alma", (), KKG),
    "materia": (None, "Matéria", (), KKG),
    "antimateria": (None, "Anti-matéria", (), KKG),
    "vapor": (1134285322826567680, "Vapor", (), KKG),
    "lava": (1134285321908015214, "Lava", (), KKG),
    "luz": (1134285320876212254, "Luz", (), KKG),
    "areiabranca": (1134285319647273010, "Areia Branca", (), KKG),
    "areia": (None, "Areia", (), KKG),
    "tempestade": (None, "Tempestade", (), KKG),
    "calor": (1134285318535778404, "Calor", (), KKG),
    "madeira": (1134285317311041648, "Madeira", (), KKG),
    "gelo": (1134285316644147291, "Gelo", (), KKG),
    "yinyang": (1134285315377483816, "Yin e Yang", ("yineyang",), KKG),
    # Upgrade
    "limitbroken1": (None, "Limit Broken I", ("lb1", "limitbrokeni"), UPG),
    "limitbroken2": (None, "Limit Broken II", ("lb2", "limitbrokenii"), UPG),
    "unlimited":    (None, "Unlimited", (), UPG),
    "tsusagi":  (1134285293374148698, "Tsusagi ( 0 Caudas )", ("0caudas", "coelho","tsusagi"), BIJ),
    "shukaku":  (1134285295978815568, "Shukaku ( 1 Cauda )", ("1cauda","shukaku"), BIJ),
    "matatabi": (1134285297622974525, "Matatabi ( 2 Caudas )", ("2caudas","matatabi"), BIJ),
    "isobu":    (1134285299002916925, "Isobu ( 3 Caudas )", ("3caudas","isobu"), BIJ),
    "songoku":  (1134285299854360647, "Songoku ( 4 Caudas )", ("4caudas", "goku"), BIJ),
    "kokuo":    (1134285300621901886, "Kokuo ( 5 Caudas )", ("5caudas","kokuo"), BIJ),
    "saiken":   (1134285302257696778, "Saiken ( 6 Caudas )", ("6caudas","saiken"), BIJ),
    "chomei":   (1134285303583080589, "Chomei ( 7 Caudas )", ("7caudas","choumei"), BIJ),
    "gyuuki":   (1134285304627470336, "Gyuuki ( 8 Caudas )", ("gyuki", "8caudas"), BIJ),
    "kurama":   (1134285305571184640, "Kurama ( 9 Caudas )", ("9caudas","kurama"), BIJ),
    # raças: só uma por pessoa (o Reset Status multiplica HP/Chakra/Defesa por cada raça que a pessoa tiver)
    "humano":      (1476212093781938217, "Humano/Shinobi", ("humanoshinobi", "shinobi"), RACA),
    "homemcobra":  (1476212301257244772, "Homem Cobra", ("cobra", "humanocobra"), RACA),
    "homempeixe":  (1476213325850349618, "Homem Peixe", ("peixe", "humanopeixe"), RACA),
    "marionete":   (1476213982183428106, "Marionete", (), RACA),
    "mecha":       (1476213125484380180, "Mecha", (), RACA),
    "otsutsuki":   (1476213406888366212, "Otsutsuki", (), RACA),
    "wendigo":     (1476213585267920980, "Wendigo", (), RACA),
}
GROUPS = {"especialismos": ("taijutsu", "genjutsu", "ninjutsu", "kenjutsu"),
          "especialidades": ("taijutsu", "genjutsu", "ninjutsu", "kenjutsu")}
# Quem pode usar o !cargo: quem tiver QUALQUER um destes cargos do Discord (em qualquer servidor onde o bot esteja).
CARGO_AUTORIZADOS = {
    1529861458475880508: "Command Makers",
    1507026116723081236: "Testers",
    1529861401831805089: "Donos (servidor de Command Makers)",
    1134285162738372731: "Donos (servidor principal)",
    1134285163463983177: "ADM (servidor principal)",
    1134285166848790569: "Moderador (servidor principal)",
    1134285397757792286: "Substaff (servidor principal)",
}
def _norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


_ALIAS, _BY_ID = {}, {}
for _k, (_id, _nome, _al, _cat) in ROLES.items():
    _ALIAS[_k] = _k
    _ALIAS[_norm(_k)] = _k
    _ALIAS.update({_norm(a): _k for a in _al})
    if _id is not None:
        _BY_ID[_id] = _k


def _var(key):
    return f"cargo_{key}"


async def user_roles(base, uid):
    """Conjunto de cargos próprios (chaves de ROLES) que o usuário tem."""
    data = await base.load_scope("user", str(uid))
    return {k for k in ROLES if str(data.get(_var(k), "")).strip() == "1"}


async def internal_has_role(base, uid, rid, cache=None):
    """Usada por $hasRole. Devolve True/False se `rid` é um cargo que o bot gerencia; None = não é, consulte o Discord.
    Cargo próprio concedido -> True. Sem o cargo próprio: False (ou None se ACEITAR_CARGO_DO_DISCORD, p/ checar o Discord)."""
    try:
        key = _BY_ID.get(int(str(rid).strip()))
    except ValueError:
        return None
    if key is None:
        return None
    try:
        if cache is not None and uid in cache:
            have = cache[uid]
        else:
            have = await user_roles(base, uid)
            if cache is not None:
                cache[uid] = have
    except Exception:    # banco indisponível: não derruba o comando, cai no cargo do Discord
        return None
    if key in have:
        return True
    return None if ACEITAR_CARGO_DO_DISCORD else False


def _cargo_target(tokens):
    """Primeiro token que for menção (<@id>) ou ID numérico. Devolve (id, tokens_restantes)."""
    for i, t in enumerate(tokens):
        m = re.fullmatch(r"<@!?(\d+)>|(\d{15,21})", t)
        if m:
            return int(m.group(1) or m.group(2)), tokens[:i] + tokens[i + 1:]
    return None, tokens


def _embed_lista_cargos(have=None, titulo="📜 Cargos disponíveis", dono=None):
    """Embed com os cargos por categoria. `have` (chaves): mostra só os que a pessoa tem. Sem `have`: nome + como digitar."""
    e = _emb(titulo, (f"Cargos de {dono}" if dono else "Use o nome (ou apelido) em `!cargo dar @usuario <cargo>`."), cor=0x9B59B6)
    for cat, nome_cat in CATEGORIAS:
        linhas = []
        for k, v in ROLES.items():
            if v[3] != cat or (have is not None and k not in have):
                continue
            if have is None:
                al = f" · *{', '.join(v[2])}*" if v[2] else ""
                linhas.append(f"• **{v[1]}** — `{k}`{al}")
            else:
                linhas.append(f"• {v[1]}")
        parte, tam, nome = [], 0, nome_cat
        for ln in (linhas or ["• (nenhum)"]):
            if tam + len(ln) + 1 > 1000:
                e.add_field(name=nome, value="\n".join(parte), inline=False)
                parte, tam, nome = [], 0, nome_cat + " (cont.)"
            parte.append(ln)
            tam += len(ln) + 1
        e.add_field(name=nome, value="\n".join(parte), inline=False)
    if have is None:
        e.set_footer(text="especialidades = as 4 de uma vez · Raça: só uma por pessoa (a nova substitui a anterior)")
    return e


def _embed_cargo_ajuda():
    e = _emb("🎭 !cargo — cargos do bot", "Cargos próprios do bot (valem no lugar dos do Discord). Só para a **staff**.", cor=0x9B59B6)
    e.add_field(name="Comandos", inline=False, value=(
        "`!cargo dar @usuario <cargo> [cargo...]` — concede\n"
        "`!cargo tirar @usuario <cargo> [cargo...]` — retira\n"
        "`!cargo ver @usuario` — mostra os cargos dele\n"
        "`!cargo listar` — lista todos os cargos e como digitar"))
    e.add_field(name="Bom saber", inline=False, value=(
        "• `especialidades` concede as 4 de uma vez\n"
        "• Raça: só uma por pessoa — a nova substitui a anterior\n"
        "• Depois de dar uma raça, a pessoa usa `!rs` para aplicar os bônus"))
    return e


def _staff(message, level_of):
    """Autorizado: cargo da lista CARGO_AUTORIZADOS ou Command Creator (IDs em COMMAND_CREATOR_IDS no .env)."""
    tem_cargo = any(r.id in CARGO_AUTORIZADOS for r in getattr(message.author, "roles", ()))
    return tem_cargo or level_of(message.author) >= 5


async def role_override(base, uid, rid, cache=None):
    """$hasRole: cargos próprios (!cargo) e cargos de nível (faixas do XP) substituem os cargos do Discord."""
    r = await internal_has_role(base, uid, rid, cache)
    return r if r is not None else await levels.tier_has_role(base, uid, rid, cache)


def _resolve(names):
    """Tokens -> (chaves de cargo, desconhecidos). Junta palavras vizinhas ('homem cobra' -> homemcobra)."""
    keys, unknown, i = [], [], 0
    toks = [_norm(t) for t in names]
    toks = [t for t in toks if t]
    while i < len(toks):
        for span in (3, 2, 1):
            cand = "".join(toks[i:i + span])
            if len(toks[i:i + span]) < span:
                continue
            if cand in GROUPS:
                keys += [k for k in GROUPS[cand] if k not in keys]
            elif cand in _ALIAS:
                if _ALIAS[cand] not in keys:
                    keys.append(_ALIAS[cand])
            else:
                continue
            i += span
            break
        else:
            unknown.append(toks[i])
            i += 1
    return keys, unknown


async def _cargo(bot, message, args, level_of):
    if not _staff(message, level_of):
        return await _say(message, "Você não tem permissão para conceder ou retirar cargos. "
                                   "Só Command Makers, Testers e Donos podem usar `!cargo`.")
    sub, rest = (args[0].lower() if args else ""), args[1:]
    if sub in ("listar", "lista"):
        return await _say(message, embed=_embed_lista_cargos())
    if sub in ("ver", "mostrar"):
        uid, _ = _cargo_target(rest)
        if uid is None:
            return await _say(message, "Marque o usuário (ou use o ID dele).", embed=_embed_cargo_ajuda())
        have = await user_roles(bot.base, uid)
        member = message.guild.get_member(uid)
        nome = member.display_name if member is not None else str(uid)
        return await _say(message, embed=_embed_lista_cargos(have, "📜 Cargos do jogador", nome))
    if sub not in ("dar", "dá", "da", "add", "tirar", "remover", "rm"):
        return await _say(message, embed=_embed_cargo_ajuda())
    give = sub in ("dar", "dá", "da", "add")
    uid, names = _cargo_target(rest)
    if uid is None:
        return await _say(message, "Marque o usuário (ou use o ID dele).", embed=_embed_cargo_ajuda())
    keys, unknown = _resolve(names)
    if unknown or not keys:
        return await _say(message, f"Cargo desconhecido: {', '.join('`' + u + '`' for u in unknown) or '(nenhum informado)'}. Veja `!cargo listar`.",
                          embed=_embed_cargo_ajuda())
    racas = [k for k in keys if ROLES[k][3] == RACA]
    if give and len(racas) > 1:
        return await _say(message, "Uma pessoa só pode ter **uma raça**. Escolha apenas uma: " + ", ".join(f"**{ROLES[k][1]}**" for k in racas))
    have = await user_roles(bot.base, uid)
    trocadas = [k for k in have if give and racas and ROLES[k][3] == RACA and k not in racas]   # raça nova substitui a antiga
    changed = [k for k in keys if (k in have) != give]
    same = [k for k in keys if k not in changed]
    rows = [("user", str(uid), _var(k), "1" if give else "0") for k in changed] + [("user", str(uid), _var(k), "0") for k in trocadas]
    if rows:
        await bot.base.upsert_many(rows)
    lines = []
    if changed:
        lines.append(f"{'✅ Concedido a' if give else '🗑️ Retirado de'} <@{uid}>: " + ", ".join(f"**{ROLES[k][1]}**" for k in changed))
    if trocadas:
        lines.append("🔁 Raça anterior removida: " + ", ".join(f"**{ROLES[k][1]}**" for k in trocadas))
    if same:
        lines.append("↪️ Sem mudança: " + ", ".join(f"**{ROLES[k][1]}** ({'já tinha' if give else 'não tinha'})" for k in same))
    if racas and changed:
        lines.append("ℹ️ A pessoa precisa usar `!rs` para aplicar os bônus da raça.")
    await _say(message, _clip(lines))


# ---------------- níveis / XP (ver ccpy/levels.py) ----------------
LEVEL_CMDS = {"!level", "!nivel", "!nível", "!rank", "!top", "!leaderboard", "!setlevel", "!addlevel", "!sublevel",
              "!setxp", "!addxp", "!subxp", "!removexp", "!removerxp", "!resetxp", "!xpboost"}
_STAFF_ONLY = LEVEL_CMDS - {"!level", "!nivel", "!nível", "!rank", "!top", "!leaderboard"}


def _num_arg(tokens):
    for t in tokens:
        if re.fullmatch(r"\d[\d.,]*", t):
            return int(re.sub(r"[.,]", "", t)), [x for x in tokens if x is not t]
    return None, tokens


_PCT = re.compile(r"([+-]?)\s*(\d+(?:[.,]\d+)?)\s*%")


def _pct_arg(tokens):
    """Acha `50%`, `+50%` ou `-50%` entre os tokens. Devolve (sinal '' | '+' | '-', porcentagem, tokens_restantes) ou (None, None, tokens)."""
    for i, t in enumerate(tokens):
        m = _PCT.fullmatch(t)
        if m:
            return m.group(1), float(m.group(2).replace(",", ".")), tokens[:i] + tokens[i + 1:]
    return None, None, tokens


def _fmt_pct(p):
    return f"{p:g}%"


async def _xp_percentual(bot, message, cmd, uid, sign, pct):
    """!setxp/!addxp/!subxp com porcentagem da barra do nível atual."""
    if cmd == "!setxp" and sign == "":
        if not 0 <= pct <= 100:
            return await _say(message, "Para definir por porcentagem use de 0% a 100% (ex.: `!setxp @usuario 50%`).")
        res = await levels.set_xp_pct(bot.base, uid, pct)
        txt = f"✅ <@{uid}> ficou com **{_fmt_pct(pct)}** da barra → {_resumo(res)}"
    else:
        direcao = {"!addxp": 1, "!subxp": -1}.get(cmd, 1 if sign == "+" else -1)       # !setxp +50% soma · !setxp -50% remove
        if cmd == "!addxp" and sign == "-":
            return await _say(message, "`!addxp` soma. Para remover use `!subxp` (ou `!removexp`), ex.: `!subxp @usuario 50%`.")
        if cmd == "!subxp" and sign == "+":
            return await _say(message, "`!subxp` remove. Para somar use `!addxp`, ex.: `!addxp @usuario 50%`.")
        res = await levels.add_xp_pct(bot.base, uid, direcao * pct)
        txt = f"✅ {'+' if direcao > 0 else '−'}{_fmt_pct(pct)} da barra em <@{uid}> → {_resumo(res)}"
    await _say(message, txt)


_IDS = re.compile(r"<@!?(\d+)>|(?<!\d)(\d{15,21})(?!\d)")
EVENTO_MAX = 50


def _evento_args(args):
    """Separa `<jogadores> <valor>` de um comando de evento. Devolve (ids, sinal, pct, fixo, erro). pct None = valor fixo."""
    texto = " ".join(args)
    ids = list(dict.fromkeys(int(a or b) for a, b in _IDS.findall(texto)))
    resto = re.sub(r"[(),;]", " ", _IDS.sub(" ", texto)).split()
    if not ids:
        return ids, "", None, None, "Marque os jogadores do evento. "
    if len(ids) > EVENTO_MAX:
        return ids, "", None, None, f"No máximo {EVENTO_MAX} jogadores por vez."
    sign, pct, resto = _pct_arg(resto)
    fixo = None
    if pct is None:
        for t in resto:
            m = re.fullmatch(r"([+-]?)(\d[\d.,]*)", t)
            if m:
                sign, fixo = m.group(1), int(re.sub(r"[.,]", "", m.group(2)))
                break
    if pct is None and fixo is None:
        return ids, "", None, None, "Informe o valor. "
    return ids, sign, pct, fixo, None


async def _xp_evento(bot, message, cmd, args):
    """!setxp evento <jogadores> <valor> — dá XP a vários de uma vez (valor fixo ou %). Também com !addxp/!subxp."""
    uso = ("Uso: `!setxp evento @p1 @p2 @p3 500` · `!setxp evento (@p1, @p2, @p3) 10%` · IDs também servem. "
           "`500` soma 500 XP a cada um, `-500` remove (ou use `!subxp evento ...`).")
    ids, sign, pct, fixo, erro = _evento_args(args)
    if erro:
        return await _say(message, erro + (uso if erro.endswith(" ") else ""))
    direcao = (-1 if cmd == "!subxp" else 1) * (-1 if sign == "-" else 1)
    linhas = []
    for uid in ids:
        try:
            res = await (levels.add_xp_pct(bot.base, uid, direcao * pct) if pct is not None
                         else levels.add_xp(bot.base, uid, direcao * fixo))
            seta = f" (antes: nível {res['old_level']})" if res["old_level"] != res["level"] else ""
            linhas.append(f"<@{uid}> — nível **{res['level']}** · {levels.n(res['xp'])} XP{seta}")
        except Exception as ex:
            log.warning("evento de XP: falhou para %s: %s", uid, ex)
            linhas.append(f"<@{uid}> — ❌ não consegui alterar")
    valor = _fmt_pct(pct) + " da barra" if pct is not None else f"{levels.n(fixo)} XP"
    titulo = f"🎉 Evento: {'−' if direcao < 0 else '+'}{valor} para {len(ids)} jogador(es)"
    await message.reply(embed=discord.Embed(title=titulo, description="\n".join(linhas)[:4000], colour=discord.Colour(0x2ECC71)),
                        mention_author=False)


# ---------------- evento de S-Ryo / S-Token ----------------
# nome do comando -> (variável, nome, emoji, cor, +1 soma / -1 remove). Os comandos normais (!addsryo ...) continuam sendo os do CC;
# só quando o 1º argumento é "evento" o bot nativo assume.
MOEDAS = {"!addsryo": ("sryo", "S-Ryo", "💴", 0xFFD700, 1), "!setsryo": ("sryo", "S-Ryo", "💴", 0xFFD700, 1),
          "!subsryo": ("sryo", "S-Ryo", "💴", 0xFFD700, -1),
          "!addstoken": ("s-token", "S-Token", "SToken", 0x8825D5, 1), "!setstoken": ("s-token", "S-Token", "SToken", 0x8825D5, 1),
          "!substoken": ("s-token", "S-Token", "SToken", 0x8825D5, -1)}
AUDITORIA_DM = 542520073382789131      # o CC avisa este usuário por DM a cada uso de !addsryo/!addstoken; o evento faz o mesmo


def _emoji_moeda(bot, e):
    if e.isascii():           # nome de emoji personalizado do servidor (ex.: SToken)
        for em in getattr(bot, "emojis", []):
            if em.name.lower() == e.lower():
                return str(em)
        return "🪙"
    return e


async def _moeda_evento(bot, message, cmd, args):
    var, nome, emoji, cor, dir0 = MOEDAS[cmd]
    uso = (f"Uso: `{cmd} evento @p1 @p2 @p3 500` · `{cmd} evento (@p1, @p2, @p3) 500` · IDs também servem. "
           f"`500` soma, `-500` inverte (remove). `!sub{'sryo' if var == 'sryo' else 'token'} evento ...` remove. "
           f"(`!set{'sryo' if var == 'sryo' else 'token'} evento` também SOMA, como no XP.)")
    ids, sign, pct, fixo, erro = _evento_args(args)
    if erro:
        return await _say(message, erro + (uso if erro.endswith(" ") else ""))
    if pct is not None:
        return await _say(message, f"Para {nome} o evento aceita só valor fixo (sem %). " + uso)
    direcao = dir0 * (-1 if sign == "-" else 1)
    locks = getattr(bot, "locks", None)
    if locks is None:
        from ccpy.locks import UserLocks
        locks = bot.locks = UserLocks()
    linhas = []
    for uid in ids:
        try:
            async with locks.setdefault(uid, asyncio.Lock()):
                us = await bot.base.load_scope("user", str(uid))
                v = us.get(var, "0")
                antes = float(v) if levels.is_number(str(v)) else 0.0
                depois = max(0.0, antes + direcao * fixo)               # saldo nunca fica negativo
                await bot.base.upsert_many([("user", str(uid), var, fmt(depois))])
            linhas.append(f"<@{uid}> — {levels.n(antes)} → **{levels.n(depois)}** {nome}")
        except Exception as ex:
            log.warning("evento de %s: falhou para %s: %s", nome, uid, ex)
            linhas.append(f"<@{uid}> — ❌ não consegui alterar")
    em = _emoji_moeda(bot, emoji)
    titulo = f"🎉 Evento: {'−' if direcao < 0 else '+'}{levels.n(fixo)} {nome} para {len(ids)} jogador(es)"
    await message.reply(embed=discord.Embed(title=f"{em} {titulo}", description="\n".join(linhas)[:4000], colour=discord.Colour(cor)),
                        mention_author=False)
    try:                                                              # aviso de auditoria (igual ao dos comandos do CC)
        user = bot.get_user(AUDITORIA_DM) or await bot.fetch_user(AUDITORIA_DM)
        await user.send(f"COMANDO `{nome.upper()}` UTILIZADO (EVENTO)!\nUsuário: <@{message.author.id}>\n"
                        f"Servidor: {message.guild.name}\nCanal: <#{message.channel.id}>\n{titulo}")
    except Exception:
        pass


def _resumo(res):
    txt = f"**nível {res['level']}** · {levels.n(res['xp'])} XP"
    if res["old_level"] != res["level"]:
        txt += f" (antes: nível {res['old_level']})"
    if res["tier"][1:] != res["old_tier"][1:]:
        txt += f"\n⚔️ Nova faixa: **{levels.n(res['tier'][1])} HP / {levels.n(res['tier'][2])} Chakra** base"
        if res["applied"]:
            txt += " — HP/Chakra atuais ajustados pela diferença."
        else:
            txt += " — use `!rs` para aplicar." if not levels.APLICAR_HP_AO_MUDAR_DE_FAIXA else " — (nenhuma variável de HP/Chakra existente para ajustar; use `!rs`)."
    return txt


_BOT = [None]


async def levelup_message(message, res):
    """Aviso de nível no canal (só quando subiu de nível)."""
    if not (levels.ANUNCIAR_LEVELUP and res and res["level"] > res["old_level"]):
        return
    import levelup_embed
    if await levelup_embed.anunciar(_BOT[0], message, res, levels.n):
        return
    txt = f"🎉 {message.author.mention} subiu para o **nível {res['level']}**!"
    if res["tier"][1:] != res["old_tier"][1:]:
        txt += f"\n⚔️ Nova faixa: **{levels.n(res['tier'][1])} HP / {levels.n(res['tier'][2])} Chakra**" + (
            " (HP/Chakra atuais ajustados)" if res["applied"] else " — use `!rs` para aplicar")
    await message.channel.send(txt)


async def award_xp(bot, message):
    """Chamado pelo bot em toda mensagem comum (sem '!'): dá XP e avisa se subiu de nível.
    Canal fora de categoria, categorias/canais que não são de RP (levels.CATEGORIAS_SEM_XP/CANAIS_SEM_XP) não dão XP."""
    if not levels.canal_da_xp(message.channel):
        return
    res = await levels.award_message_xp(bot.base, message.author.id, message.guild.id, chars=len(message.content or ""),
                                          extra_boost=levels.boost_de_cargos(message.author))
    _BOT[0] = bot
    await levelup_message(message, res)


def _emojis_barra(bot):
    """Acha os 6 emojis da barra (Barraesqcheia, Barrameiocheia, Barradircheia e as 3 vazias) em qualquer servidor do bot."""
    achados = {}
    for e in getattr(bot, "emojis", []):
        k = e.name.lower()
        if k in levels.BAR_EMOJIS and k not in achados and getattr(e, "available", True):
            achados[k] = str(e)
    return achados


def _limite_atual(u):
    """('Nenhum' | 'Limite 1' | 'Limite 2' | 'Unlimited', texto dos níveis retrocedidos ou '') a partir de levels.get_user."""
    import limitbreak
    atual = u["limite"] if u["limite"] in (1, 2, 3) and u["lb"].get(u["limite"]) is not None else max(
        (k for k, v in u["lb"].items() if v is not None), default=0)
    nome = limitbreak.LIMITES[atual][0] if atual else "Nenhum"
    retro = " · ".join(f"{limitbreak.LIMITES[k][0]}: {v} nív." for k, v in u["lb"].items() if v is not None)
    return nome, retro


class LevelView(discord.ui.View):
    """Botão 'Mostrar mais' / 'Voltar' do !level: alterna entre o cartão (barra) e os detalhes (limite, HP/Chakra base, boost)."""

    def __init__(self, dono, principal, detalhes):
        super().__init__(timeout=300)
        self.dono, self.principal, self.detalhes, self.message, self.mais = dono, principal, detalhes, None, False
        self.botao = discord.ui.Button(label="Mostrar mais", style=discord.ButtonStyle.secondary)
        self.botao.callback = self._alternar
        self.add_item(self.botao)

    async def interaction_check(self, interaction):
        if interaction.user.id != self.dono:
            await interaction.response.send_message("Só quem usou o comando pode mexer nesse botão. Use `!level`.", ephemeral=True)
            return False
        return True

    async def _alternar(self, interaction):
        self.mais = not self.mais
        self.botao.label = "Voltar" if self.mais else "Mostrar mais"
        await interaction.response.edit_message(embed=self.detalhes if self.mais else self.principal, view=self)

    async def on_timeout(self):
        self.botao.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


async def _level_card(bot, message, uid):
    u = await levels.get_user(bot.base, uid, fresco=True)
    sb = await levels.get_server_boost(bot.base, message.guild.id)
    unl = u["unlimited"]
    lvl, cur, need = levels.progress(u["xp"], unl)
    _, hp, ch = levels.tier_for(lvl)
    nxt = levels.next_tier(lvl) if unl else None          # "Próxima faixa" só aparece para quem quebrou o Unlimited
    emojis = levels.BAR_EMOJIS_UNLIMITED if unl else _emojis_barra(bot)      # Unlimited: barra dourada
    barra = levels.bar_emoji(u["xp"], emojis, unlimited=unl) or f"`{levels.bar(u['xp'], unlimited=unl)}`"   # sem os emojis: barra de texto
    if unl:                              # sem cap: não mostra "/ 100"
        topo = f"**Nível {lvl}**" + (" · ♾️ **Ponto Ilimitado**" if lvl >= levels.PONTO_ILIMITADO else "")
    else:
        topo = f"**Nível {lvl}** / {levels.LEVEL_MAX}"
    limite, retro = _limite_atual(u)
    extra = levels.bonus_base(lvl)
    principal = (f"{topo}\n{barra}\n"
                 + (f"{levels.n(cur)} / {levels.n(need)} XP\n" if need else "**NÍVEL MÁXIMO** — quebre o limite com `!limitebreak`\n")
                 + f"XP total: `{levels.n(u['xp'])}`")
    detalhes = (f"🔥 Limite atual: **{limite}**" + (f"\n-# {retro}" if retro else "") + "\n"
                f"❤️ HP base: `{levels.n(hp)}` · 🌀 Chakra base: `{levels.n(ch)}`" + (f" (+{levels.n(extra)} do Ponto Ilimitado)" if extra else "")
                + ("\n" + f"⬆️ Próxima faixa: nível **{nxt[0]}** → `{levels.n(nxt[1])}` HP / `{levels.n(nxt[2])}` Chakra" if nxt else "")
                + ("\n" + f"🚀 Boost de XP: **+{u['boost'] + sb}%**" if u["boost"] + sb else ""))
    cor = discord.Colour(levels.COR_UNLIMITED if unl else 0x9B59B6)
    emb = discord.Embed(title="📊 Nível", description=principal, colour=cor)
    emb2 = discord.Embed(title="📊 Nível — detalhes", description=detalhes, colour=cor)
    member = message.guild.get_member(uid)
    if member is not None:
        for e in (emb, emb2):
            e.set_author(name=member.display_name, icon_url=member.display_avatar.url)
    view = LevelView(message.author.id, emb, emb2)
    view.message = await message.reply(embed=emb, view=view, mention_author=False)


_TOP = {}   # id do banco -> (instante, linhas): o ranking varre todos os jogadores, então fica 60 s em cache


async def _top(bot, message):
    agora = time.monotonic()
    hit = _TOP.get(id(bot.base))
    if hit and agora - hit[0] < 60:
        rank = hit[1]
    else:
        await levels.flush(bot.base)          # XP ainda só na memória entra no ranking
        rows = await bot.base.list_values("user", "xp")
        rank = sorted(((int(float(v)), sid) for sid, v in rows if levels.is_number(str(v)) and float(v) > 0), reverse=True)[:10]
        _TOP[id(bot.base)] = (agora, rank)
    if not rank:
        return await _say(message, "Ninguém tem XP ainda.")
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"{medals[i] if i < 3 else f'`{i + 1}.`'} <@{sid}> — nível **{levels.level_from_xp(xp, True)}** · {levels.n(xp)} XP"
             for i, (xp, sid) in enumerate(rank)]
    await message.reply(embed=discord.Embed(title="🏆 Ranking de XP", description="\n".join(lines),
                                            colour=discord.Colour(0xF1C40F)), mention_author=False)


async def _levelcmd(bot, message, cmd, args, level_of):
    if cmd in ("!level", "!nivel", "!nível", "!rank"):
        uid, _ = _cargo_target(args)
        return await _level_card(bot, message, uid or message.author.id)
    if cmd in ("!top", "!leaderboard"):
        return await _top(bot, message)
    if not _staff(message, level_of):
        return await _say(message, "Você não tem permissão para isso. Só Command Makers, Testers e Donos podem alterar XP/nível.")
    if cmd == "!xpboost":
        return await _xpboost(bot, message, args)
    cmd = {"!removexp": "!subxp", "!removerxp": "!subxp"}.get(cmd, cmd)
    if cmd in ("!setxp", "!addxp", "!subxp") and args and args[0].lower() in ("evento", "event"):
        return await _xp_evento(bot, message, cmd, args[1:])
    uid, rest = _cargo_target(args)
    if uid is None:
        return await _say(message, f"Marque o usuário (ou use o ID). Ex.: `{cmd} @usuario 100`" if cmd != "!resetxp" else "Uso: `!resetxp @usuario`")
    if cmd == "!resetxp":
        res = await levels.set_xp(bot.base, uid, 0)
        return await _say(message, f"♻️ XP de <@{uid}> zerado → {_resumo(res)}")
    sign, pct, rest = _pct_arg(rest)
    if pct is not None and cmd in ("!setxp", "!addxp", "!subxp"):
        return await _xp_percentual(bot, message, cmd, uid, sign, pct)
    value, _ = _num_arg(rest)
    if value is None:
        return await _say(message, f"Informe um número. Ex.: `{cmd} @usuario 100`" + (" ou `50%`" if cmd in ("!setxp", "!addxp", "!subxp") else ""))
    if cmd == "!setlevel":
        teto = levels.cap_level((await levels.get_user(bot.base, uid))["unlimited"])
        if not 0 <= value <= teto:
            if teto == levels.LEVEL_MAX:
                return await _say(message, f"O nível vai de 0 a {levels.LEVEL_MAX}. Acima disso só quem quebrou o **Unlimited** (limit break 3).")
            return await _say(message, f"O nível vai de 0 a {levels.n(teto)}.")
        res = await levels.set_level(bot.base, uid, value)
    elif cmd == "!addlevel":
        res = await levels.add_level(bot.base, uid, value)
    elif cmd == "!sublevel":
        res = await levels.add_level(bot.base, uid, -value)
    elif cmd == "!setxp":
        res = await levels.set_xp(bot.base, uid, value)
    elif cmd == "!addxp":
        res = await levels.add_xp(bot.base, uid, value)
    else:  # !subxp
        res = await levels.add_xp(bot.base, uid, -value)
    await _say(message, f"✅ <@{uid}> agora está no {_resumo(res)}")


async def _xpboost(bot, message, args):
    """!xpboost @usuario 1-100 [duração] · !xpboost @everyone 1-100 [duração] · !xpboost @usuario 0 (remove) · !xpboost ver [@usuario] · !xpboost lista"""
    uso = ("Uso: `!xpboost @usuario 50 [2h]` (1 a 100%; duração opcional: `30m`, `2h`, `7d`) · `!xpboost @everyone 25 [3h]` (todos) · "
           "`!xpboost @usuario 0` remove · `!xpboost ver [@usuario]` · `!xpboost lista` (editar pelos botões)")
    if args and args[0].lower() in ("lista", "listar", "list"):
        import xpboost_lista
        return await xpboost_lista.abrir(bot, message)
    if args and args[0].lower() in ("ver", "mostrar"):
        uid, _ = _cargo_target(args[1:])
        sb, sate = await levels.get_server_boost(bot.base, message.guild.id, com_prazo=True)
        stxt = f"**+{sb}%**" + (f" (até <t:{sate}:f>)" if sate else "")
        if uid is None:
            return await _say(message, f"🚀 Boost para todos: {stxt}")
        u = await levels.get_user(bot.base, uid)
        membro = message.guild.get_member(uid)
        cargo = levels.boost_de_cargos(membro) if membro is not None else 0
        return await _say(message, f"🚀 <@{uid}>: boost próprio **+{u['boost']}%**" + (f" (até <t:{u['ate']}:f>)" if u["ate"] else "")
                          + f" · para todos {stxt}" + (f" · cargo **+{cargo}%**" if cargo else "")
                          + f" · total **+{u['boost'] + sb + cargo}%** (sem o bônus de tamanho da mensagem)")
    dur = next((t for t in args if levels.parse_duracao(t) is not None), None)
    if dur is not None:
        args = [t for t in args if t is not dur]
    ate = int(time.time()) + levels.parse_duracao(dur) if dur else 0
    everyone = any(t.lower() in ("@everyone", "everyone", "@here", "todos", "all") for t in args)
    uid, rest = _cargo_target(args)
    pct, _ = _num_arg(rest)
    if pct is None and any(t.lower() in ("remover", "tirar", "off") for t in rest):
        pct = 0
    if pct is None or not 0 <= pct <= 100 or (uid is None and not everyone):
        return await _say(message, uso)
    quando = f" por **{dur}** (até <t:{ate}:f>)" if ate else ""
    if everyone and uid is None:
        await levels.set_server_boost(bot.base, message.guild.id, pct, ate)
        return await _say(message, f"🚀 Boost de XP para **todos**: **+{pct}%**{quando}" if pct else "🚀 Boost de XP para todos **removido**.")
    await levels.set_user_boost(bot.base, uid, pct, ate)
    await _say(message, f"🚀 Boost de XP de <@{uid}>: **+{pct}%**{quando}" if pct else f"🚀 Boost de XP de <@{uid}> **removido**.")


_CUSTOM_EMBED_CMDS = {"!validarembed", "!vaziochakra", "!vaziodefesa", "!vaziohp", "!vaziostatus"}        # mantenha igual a custom_embed.COMANDOS (o teste confere)
_LETH_SHOP_CMDS = {"!shop", "!loja", "!daritem", "!esgotados", "!setestoque", "!addestoque", "!inventario", "!inventário",
                    "!setcomprovante", "!criarcanal",
                    "!removeritem", "!historico", "!histórico", "!ajudaloja", "!lojaajuda",
                    "!converter", "!converterryo",
                    "!recarregarloja", "!lerloja", "!sincronizarloja",
                    "!additem", "!adicionaritem", "!edititem", "!editaritem", "!excluiritem", "!delitem", "!iteminfo", "!devolveritem"}


# ---------------- !ajuda: ajuda geral do bot ----------------
# (comando, o que faz, quem usa): False = todos · True = staff · "dono" = dono do servidor. Ao criar um comando novo, acrescente aqui.
AJUDA_SECOES = {
    "loja": ("🛍️", "Loja", "Comprar, estoque, histórico e entregas", None),
    "salario": ("💼", "Salário", "Salário semanal pela sua patente", [
        ("!salario", "Recebe o salário da sua **patente mais alta** (cargos de patentes anteriores são ignorados). Recarga de **7 dias**; "
                     "em recarga, mostra quando libera. Também `!salário`.\n"
                     "Genin 500 Ryo + 10 S-Token · Chunnin/Renegado 1.500 + 20 · Jounnin/Nukenin Procurado 3.000 + 25 · "
                     "Jounnin de Elite 5.000 + 35 · Anbu 7.500 + 45 · Capitão Anbu/Akatsuki/Kamakuri 10.000 + 75. "
                     "Do Jounnin de Elite para cima, ganha também **XP igual ao Ryo**.", False),
        ("!salario reset @jogador", "Zera a recarga do salário do jogador.", "admin"),
        ("!salario reset todos", "Zera a recarga do salário de **todos**.", "admin"),
        ("!salario forcar [@jogador]", "Paga o salário mesmo em recarga (para você ou o marcado) e reinicia a recarga.", "admin"),
    ]),
    "xp": ("📊", "Nível e XP", "Seu nível, ranking e ajustes de XP", [
        ("!level [@jogador]", "Mostra nível, barra de progresso e XP. O botão **Mostrar mais** abre os detalhes (**limite atual**, HP/Chakra base, próxima faixa e boost) e vira **Voltar**. Também `!nivel` e `!rank`. Quem quebrou o Unlimited não tem teto, então some o `/ 100`.", False),
        ("!top", "Ranking dos 10 com mais XP. Também `!leaderboard`.", False),
        ("!setxp @jogador valor", "Define o XP total. Com `%` (ex.: `50%`) deixa o jogador com essa parte da **barra do nível atual**; `+10%` / `-10%` soma/remove.", True),
        ("!addxp @jogador valor", "Soma XP. Com `%` soma essa parte da barra (pode subir de nível).", True),
        ("!subxp @jogador valor", "Remove XP (nunca abaixo de 0). Com `%` remove essa parte da barra. Também `!removexp`.", True),
        ("!setxp evento @p1 @p2 … valor", "**Evento:** soma XP a vários de uma vez (até 50; valor fixo ou `%`; `-valor` remove). Também `!addxp evento` e `!subxp evento`.", True),
        ("!setlevel @jogador nível", "Define o nível (0 a 100; sem teto para quem quebrou o Unlimited).", True),
        ("!addlevel @jogador n · !sublevel @jogador n", "Sobe ou desce `n` níveis.", True),
        ("!resetxp @jogador", "Zera o XP.", True),
        ("!travarxp [on|off|ver]", "Trava/libera o ganho de XP por mensagem para **todos** (sem argumento alterna). `!addxp/!setxp/!subxp` continuam funcionando. Comando do CC: importe `travar_xp.json`.", True),
        ("!xpboost @jogador 1-100 [duração]", "Boost de XP em %. Duração opcional (`30m`, `2h`, `7d`, `1d12h`); sem duração fica até remover. `@everyone 25 3h` vale para todos · `0` remove · `ver [@jogador]` mostra (com o prazo).", True),
        ("!xpboost lista", "Lista os boosts em vigor (servidor, cargo e jogadores) com **botões**: escolha um jogador no menu e **Editar** (% e duração) ou **Remover**; **Servidor** edita o boost de todos.", True),
    ]),
    "recompensar": ("🎁", "Recompensar", "Recompensas de evento: S-Token, S-Ryo, XP e Ryo para vários jogadores (formulário)", [
        ("!recompensar imediato @p1 @p2 …", "Abre um **formulário** (S-Token, S-Ryo, XP, Ryo; padrão 0) e, ao enviar, **todos os marcados recebem na hora** (até 50). Também `!recompensa` e `!recompensas`.", True),
        ("!recompensar programar", "Formulário com **Nome do evento** + os 4 valores. Guarda a recompensa com um **ID automático 001-999**, para aplicar depois (nada é pago agora).", True),
        ("!recompensar lista", "Lista paginada das recompensas programadas (ID, nome e valores).", True),
        ("!recompensar <id> @p1 @p2 …", "Aplica a recompensa programada. **Quem já recebeu aquela recompensa é pulado** (e avisado), então dá para rodar de novo só com os que faltaram.", True),
        ("!recompensar ver <id>", "Mostra os valores e quantos jogadores já receberam.", True),
        ("!recompensar editar <id>", "Formulário preenchido para mudar nome e valores (quem já recebeu continua marcado).", True),
        ("!recompensar remover <id>", "Apaga a recompensa (pede confirmação) e o histórico de quem recebeu; o ID volta a ficar livre.", True),
    ]),
    "raid": ("⚔️", "Raid", "Painel de boss com botões e formulários (vários bosses por canal). Só `!raidstatus` é público", [
        ("!raidstatus", "Mostra nome, HP, escudos e o ranking de dano das raids ativas **do canal** onde você usa.", False),
        ("!raid [#canal|id]", "Posta o botão **Iniciar raid** (formulário: Nome, HP, Escudos, Imagem). Sem argumento usa o canal atual; com `#canal` ou o ID, a raid começa nesse canal. O painel vai para o canal de painéis e `RAID START!` é anunciado no canal da raid. Aceita `8000`, `8.000` ou `8k`.", "admin"),
        ("Painel: Dano", "Formulário com **valor** e **autor** (`@jogador` ou ID; vazio = você). Com escudo o golpe **não** causa dano (gasta 1 escudo, não entra no ranking). O dano real alimenta o **ranking de dano** automático.", "admin"),
        ("Painel: Cura", "Formulário de 1 campo; não passa do HP máximo.", "admin"),
        ("Painel: Editar", "**Um formulário** com nome, HP, HP máximo, escudos e imagem já preenchidos. HP acima do máximo sobe o máximo.", "admin"),
        ("Painel: Quebrar / Adicionar escudo", "Tira ou põe 1 escudo.", "admin"),
        ("Painel: Encerrar raid", "Pede confirmação; o painel vira ENCERRADA, o ranking final é postado e `raidacontecendo` só desliga se não sobrar outro boss ativo no canal.", "admin"),
        ("!raidstart · !raiddmg · !raidheal · !raidrename · !raidset (e os `2`)", "Substituídos pelo painel: avisam para usar `!raid`.", "admin"),
    ]),
    "levelup": ("🎉", "Embed de level-up", "Aviso automático ao subir de nível (só staff)", None),
    "vazio": ("⚫", "Embed do Vazio (botão)", "Clique no botão **Vazio** (id `custom`) para abrir o seu editor de embed", [
        ("Botão Vazio", "Abre um painel só seu: **Título** (depois de “⚫ Ciclo do Vazio - ”), **Imagem** e **Descrição**; "
                        "**Salvar** (até 25), **Enviar** no canal, e carregar ou apagar os salvos.", False),
        ("✔️ no rodapé", "Só aparece em embed **validado pela staff**. Se você editar o conteúdo depois, o ✔️ some até validarem de novo.", False),
        ("!validarembed @jogador", "Lista os embeds salvos do jogador (✔️ validado · ⏳ aguardando).", True),
        ("!validarembed @jogador <nome>", "Mostra o embed salvo e **valida** (passa a sair com ✔️).", True),
        ("!validarembed @jogador remover <nome>", "Tira a validação.", True),
        ("Status no embed", "HP, defesa e gasto de chakra definidos pela staff aparecem no embed enviado; o gasto é descontado do seu `chakra` a cada envio.", False),
        ("!vaziohp @jogador [valor]", "Define o HP do Vazio (`8000`, `8k`; com sinal soma/subtrai: `-500`, `+1000`). Sem valor, mostra.", True),
        ("!vaziodefesa @jogador [valor]", "Define a defesa do Vazio (mesmas regras do HP).", True),
        ("!vaziochakra @jogador [valor]", "Define o gasto de chakra por envio (`0` desliga o desconto).", True),
        ("!vaziostatus @jogador", "Mostra HP, defesa e gasto de chakra do Vazio do jogador.", True),
    ]),
    "moedas": ("💴", "S-Ryo e S-Token", "Saldo dos jogadores (comandos do CC + evento)", [
        ("!addsryo [@jogador] valor", "Soma S-Ryo (sem marcar: para você). Igual: `!addstoken`.", True),
        ("!subsryo [@jogador] valor", "Remove S-Ryo. Igual: `!substoken`.", True),
        ("!setsryo [@jogador] valor", "Define o saldo exato. Igual: `!setstoken`.", True),
        ("!addsryo evento @p1 @p2 … valor", "**Evento:** soma S-Ryo a vários de uma vez (até 50; só valor fixo; `-valor` remove; saldo não fica negativo). "
                                            "Também `!subsryo evento`, `!setsryo evento` (soma) e as versões `…stoken`.", True),
    ]),
    "reputacao": ("🧭", "Reputação", "Pontos de reputação (-25 a 25) e título de Alinhamento do Status Secundário, só ADM", [
        ("!reputação @jogador [set] <pontos>", "Define os pontos (de -25 a 25; sem modo = `set`) e o título é recalculado: Perfeito 25 · Honrado 20 a 24 · Aliado 15 a 19 · "
                                         "Simpático 10 a 14 · Levemente Positivo 5 a 9 · Neutro 0 a 4 · Levemente Negativo -1 a -5 · Suspeito -6 a -10 · "
                                         "Hostil -11 a -15 · Perigoso -16 a -20 · Inimigo Declarado -21 a -24 · Irredimível -25.", "admin"),
        ("!reputação @jogador add <pontos> · sub <pontos>", "Soma ou tira pontos (ex.: `!reputação @fulano add 5`, `!reputação @fulano sub 3`). "
                                                            "O resultado fica entre -25 e 25 e o título acompanha.", "admin"),
        ("!reputação @jogador <título>", "Escolhe o título direto (sem acento ou só o começo: `!reputação @fulano irredimivel`). Os pontos vão para o "
                                         "início da faixa (ex.: Honrado = 20, Suspeito = -6); se já estiverem nela, continuam iguais.", "admin"),
        ("!reputação @jogador", "Mostra pontos e título (sem nada gravado = 0, Neutro).", "admin"),
        ("!reputação", "Lista as faixas. Também `!reputacao` e os antigos `!align`, `!alignment`, `!ally`.", "admin"),
        ("Status Secundário", "O campo **Alinhamento** mostra o título e, embaixo, os pontos de reputação.", False),
    ]),
    "limit": ("🔥", "Limit Break e Reset", "Quebrar limites (buffs permanentes) e resetar o status", [
        ("!limitebreak [@jogador] níveis", "No **nível 100**, retrocede 1-33 níveis (10 S-Ryo por nível) e dá buffs permanentes. Paga com S-Ryo, S-Token ou os dois. Máx. 3 (Limit 1, Limit 2, Unlimited). Sem a patente exigida (ou uma mais alta), custa **+50%**; no **Unlimited** sem Anbu (ou mais alto) custa o **dobro** (20 por nível). Quebrar o Unlimited **remove o teto de nível 100** (Ponto Ilimitado). Staff pode abrir para outro jogador.", False),
        ("!rs", "Reset Status: recalcula HP, Chakra, defesa, dano e subs (nível + limit break + raça). Use depois de quebrar o limite. Também `!rst` e `!resetstatus`.", False),
        ("!limitebreak reset @jogador", "Zera os limit breaks do jogador (limites, níveis retrocedidos e cargos Upgrade). Depois ele precisa de `!rs`.", True),
    ]),
    "cargo": ("🎭", "Cargos", "Cargos próprios do bot", [
        ("!cargo dar @jogador <cargo> [cargo…]", "Concede cargos (`especialidades` dá as 4). Raça: só uma, a nova substitui a antiga.", True),
        ("!cargo tirar @jogador <cargo> [cargo…]", "Retira cargos.", True),
        ("!cargo ver @jogador", "Mostra os cargos do jogador.", True),
        ("!cargo listar", "Lista todos os cargos e como digitá-los.", True),
    ]),
    "importar": ("📦", "Importar comandos", "Arsenal permanente de comandos do CC", [
        ("!importar comando (+ .json anexado)", "Valida e **guarda** o comando no arsenal. Fica ativo na hora, sem reiniciar o bot. Se o token já existir (no arsenal **ou** no zip original), o comando novo **substitui** o antigo; token novo = comando a mais.", "dono"),
        ("!importar validar (+ .json anexado)", "Ensaio: mostra o que seria aceito, substituído (“atualizado”) ou recusado, e avisa de gatilho repetido. **Não guarda nada** — use antes de importar.", "dono"),
        ("!importar tokens [nome] [página]", "Mostra o **token** de qualquer comando carregado (zip original e arsenal), com a origem. Filtra por nome, gatilho ou parte do token. Ex.: `!importar tokens soco`. Marca os que o arsenal já substituiu. **Command Makers também podem usar.**", "dono"),
        ("!importar listar", "Lista só os comandos **do arsenal** (os importados), com o token de cada um.", "dono"),
        ("!importar remover <token>", "Tira um comando do arsenal. Se ele substituía um do zip, o original volta a valer. Os comandos do zip em si não saem por aqui.", "dono"),
        ("!importar exportar", "Gera um `.zip` de backup do arsenal, no formato do CC (dá para reimportar depois). **Command Makers também podem usar.**", "dono"),
    ]),
    "minions": ("🐾", "Minions", "Minions ativos (6 slots), guardados ilimitados, HP/Chakra/Defesa com %, NoDef e raças", [
        ("!minion [nome|slot]", "Mostra seus minions **ativos**, 1 por página, com botões **Anterior / Procurar / Próximo**. `!minion @jogador` vê os de outro; `!minion manual` explica o sistema.", False),
        ("!setminion <slot 1-6> <campo> <valor>", "Cria/edita o minion do slot. Campos: `nome` `hp` `chakra` `defesa` `raca` `roll` `hab1` `hab2` `hab3` `cor` `imagem` `nodef` `dano`. "
                                                 "HP/Chakra/Defesa/Raça recalculam os bônus de raça e enchem HP e Chakra.", False),
        ("!setminion <slot> imagem", "Use um link: `!setminion 1 imagem https://...`.", False),
        ("!setminion <slot> salvo <nome>", "Coloca uma **cópia** de um minion guardado no slot. O guardado nunca é alterado.", False),
        ("!minionsalvo [lista [pág]]", "Seus minions guardados (sem limite, 15 por página). Também `!salvos`.", False),
        ("!minionsalvo criar <nome>", "Cria um guardado em branco. Use `_` no lugar de espaço (ou digite com espaço onde couber).", False),
        ("!minionsalvo <nome> <campo> <valor>", "Edita um guardado (mesmos campos do `!setminion`, menos `nome`).", False),
        ("!minionsalvo ver <nome> · apagar <nome>", "Mostra ou apaga um guardado (cópias nos slots continuam).", False),
        ("!minionsalvo guardar <slot>", "Guarda o minion de um slot ativo (se já existir com esse nome, é atualizado).", False),
        ("!trocaminion <slot> <nome>", "Troca: o minion do slot vai para os guardados (se ainda não estiver lá) e o guardado entra no slot. Também `!troca`.", False),
        ("!addhp · !subhp · !sethp minion <slot> <valor | % atual | % max>", "Vida do minion, ex.: `!addhp minion 2 20% max`, `!subhp minion 1 10% atual`, `!subhp minion 1 600 semdefesa 50%`. "
                                                                            "Em add/sub, `%` exige `atual` ou `max`; no set, `%` é do máximo. Só reage com a palavra `minion`.", False),
        ("!addchakra · !subchakra · !setchakra minion <slot> <valor | % atual | % max>", "Chakra do minion, valor fixo ou `%` do atual/máximo.", False),
        ("!setdef · !adddef · !subdef minion <slot> <valor>", "Defesa do minion (valor fixo).", False),
        ("!nodef [minion <slot>] [valor|off]", "Quanto da defesa do alvo os seus ataques **ignoram**: sem valor = 100%, `50` = 50%, `off` desliga. Os comandos de ataque usam a library `nodef`.", True),
        ("Raças", "As do `!rs` + **Inuzuka** 🐶 (d13, +15% dano, +5% HP/Def), **Izunu** 🐱 (d13, +15% dano, +5% HP/Chakra), **Tenro** 🐺 (d12, +25% dano, +10% HP/Def).", False),
    ]),
    "quicktime": ("⚡", "Quick-Time Event", "Minigame de reações: o bot sorteia emojis e a staff vê quem reagiu certo", [
        ("!quicktime [#canal|id]", "Abre o botão **Preencher Quicktime**. O formulário pede: **quantidade** de emojis (1 a 10), **tempo** em segundos (5 a 120), se a **ordem importa**, **fakeout** (não / nível 1–3) e o **modo**. Os emojis são sorteados do servidor de emojis do bot. O embed mostra a contagem regressiva e, no fim, o resultado. **Com `#canal` ou o ID do canal**, o QTE é enviado lá (efeito surpresa) e o formulário some do canal onde você usou o comando.", True),
        ("!quicktime anular [#canal|id]", "Anula o Quick-Time **mais recente em andamento** (do canal atual; se não houver, o mais recente do bot, mesmo enviado a outro canal; com `#canal` anula o desse canal): o embed vira *ANULADO* (cinza) e nenhum resultado é contado. Mesma permissão do `!quicktime`. Também `!quicktime cancelar`.", True),
        ("Modo Coletivo", "As reações de todos são somadas: verde se, juntas, cobrem todos os emojis sem nenhum extra (com ordem: a ordem da primeira reação de cada emoji).", True),
        ("Modo Solo", "Cada jogador é avaliado sozinho (✅/❌); verde se ao menos um acertou.", True),
        ("Ordem importa", "Reagir com os emojis certos em outra ordem conta como falha. Emoji extra ou faltando também falha.", True),
        ("Botão 🔁 Sequência", "Opcional, antes de preencher: escolha **quantos QTEs** (2 a 20) e a **variação do tempo** por QTE (`-1` diminui 1 s a cada um, `+1` aumenta, `0` repete idêntico). O primeiro QTE usa o tempo do formulário; os seguintes nascem sozinhos, com as mesmas propriedades e **emojis novos**, 3 s depois do anterior ser concluído. **O primeiro que falhar encerra a sequência.** O título mostra o contador `(2/5)` e, no fim, `🏆 SEQUÊNCIA CONCLUÍDA!`. O tempo de todos os QTEs precisa ficar entre 5 e 120 s. **QTEs falsos no meio:** campo opcional do formulário da sequência — posições fixas (`3, 7`) ou sorteadas (`?2`, sorteadas quando a sequência começa), com nível de nitidez 1–3; **o 1º QTE nunca é falso**. O falso parece igual aos outros (só a cor é mais clara) e o contador segue normal. Ninguém reagiu = passa e a sequência continua; **reagiu = falha na hora** e encerra a sequência. O fakeout do formulário principal é ignorado dentro de uma sequência. `!quicktime anular` cancela a sequência inteira (também na pausa).", True),
        ("Fakeout", "QTE falso: ninguém deve reagir. O embed fica mais claro (nível 1 = mais nítido, 3 = menos). **Quem reagir falha na hora** (o QTE termina sem esperar o tempo). Verde se ninguém reagiu até o fim; quem reagiu aparece como *caiu no fakeout*.", True),
        ("Cores e resultado", "Rodando `#b51728` · fim: **verde** ✅ se deu certo, **vermelho** ❌ se falhou. Quem reagiu igual aparece numa linha só; diferenças mostram *faltou*, *extra* ou *ordem errada*.", True),
    ]),
    "batalha": ("⏱️", "Timer de Batalha", "PvP com relógio de xadrez: Daily (vale XP) e lutas casuais", [
        ("!timer daily @adversário", "**Formato oficial**, sem formulário: **25 min** para cada um; passar o turno em **menos de 100 s** devolve **+30 s**. "
                                     "O adversário **aceita** (2 min). O **status dos dois é resetado automaticamente** (igual ao `!rst`) antes de começar. **Só a Daily dá XP** e conta no limite de **3 a cada 24 h**. Também `!timer diario`. **Atalhos:** `!batalha` e `!batalhar` valem como `!timer` em todos os comandos (ex.: `!batalha daily @adversário`).", False),
        ("!timer iniciar @adversário", "**Luta casual**: botão **Configurar luta** com o tempo de cada um (no máximo o padrão da staff) e a Ação Rápida. "
                                       "Antes de começar, o bot pergunta a cada jogador se quer **resetar o status** (igual ao `!rst`; sem resposta em 1 min = mantém). Não dá XP nem conta no limite. Uma luta por canal; ninguém luta em duas ao mesmo tempo.", False),
        ("!passar · !passarturno · !pt", "Passa o seu turno: o seu relógio para e o do adversário começa. Conta o turno (geral e de cada um), roda os efeitos, "
                                         "confere o HP e reenvia o embed. **HP + HPextra ≤ 0** encerra a luta.", False),
        ("!aplicarefeito [@alvo]", "Abre o formulário do efeito e **pausa o relógio** até ele ser aplicado (no máximo 60 s). Campos: nome, duração em turnos, "
                                   "se desce **só nos turnos do alvo** ou **a cada turno**, qual status muda (HP, Chakra, Defesa, Dano, Subs) e quanto por tique. "
                                   "Status/quantidade em branco = só contagem regressiva. HP/Chakra não passam do máximo.", False),
        ("!timer ver · !timer efeitos", "Reenvia o embed da luta · lista os efeitos ativos.", False),
        ("!timer desistir", "Desiste: o outro vence.", False),
        ("!timer pausar · retomar · encerrar", "Os **dois** precisam usar o mesmo comando (em até 2 min). Encerrar decide o vencedor pelos status restantes.", False),
        ("!timer pausar forçar", "**Emergência**: pausa na hora, sem voto. Volta sozinho assim que **quem pausou** mandar uma mensagem ou reagir em qualquer canal.", False),
        ("!timer removerefeito <nº>", "Tira um efeito (combatentes ou admin).", False),
        ("!timer limite [@jogador]", "Quantas das **3 Dailies com XP** ainda restam (renova 24 h depois da 1ª). Depois disso pode lutar, mas sem XP.", False),
        ("!timer daily @p1 @p2 · !timer iniciar @p1 @p2", "Admin força a luta entre os dois (sem aceite). Na casual pode passar do tempo padrão.", "admin"),
        ("!timer pausar · retomar · encerrar [@vencedor]", "Admin age direto, sem a confirmação dos dois.", "admin"),
        ("!timer anular", "Encerra **sem XP** e sem contar no limite diário.", "admin"),
        ("!timer tempo @jogador +5 | -5 | 10", "Soma, tira ou define os minutos do relógio de alguém.", "admin"),
        ("!timer turno", "Força a passagem do turno da vez.", "admin"),
        ("!timer padrao [minutos]", "Mostra ou muda o tempo padrão das lutas casuais (padrão 20).", "admin"),
        ("!timer resetlimite @jogador", "Zera o limite diário de Dailies do jogador.", "admin"),
    ]),
    "combate": ("⚔️", "Combate", "Vida, chakra e defesa do jogador, semdefesa e desfazer gasto de chakra", [
        ("!anular", "Devolve o chakra do **último gasto** (soma ao chakra atual). Só desfaz um gasto por vez.", False),
        ("!addhp · !subhp · !sethp", "Vida do jogador: valor fixo ou porcentagem. Em **add/sub** a `%` precisa dizer a referência: "
                                     "`atual` (do HP atual) ou `max`/`máximo` (do HP máximo, o do `!rs`). Ex.: `!subhp 10% atual`, `!subhp 15% max`, `!addhp 20% max`. "
                                     "No `!sethp`, `%` é do máximo (`!sethp 50%`). `!subhp` desconta a defesa.", False),
        ("!subhp <dano> semdefesa [%]", "Defesa ignorada: `!subhp 600 semdefesa 50%` (dano 600, ignora 50% da defesa); sem `%` ignora 100%. "
                                        "Também `semdefesa 50% 600` e `10% atual semdefesa 50%`.", False),
        ("!addchakra · !subchakra · !setchakra", "Chakra do jogador, igual ao HP: `!subchakra 50% atual`, `!addchakra 10% max`, `!setchakra 50%`.", False),
        ("!setdef · !adddef · !subdef", "Defesa do jogador (valor fixo, sem `%`; nunca fica abaixo de 0). Também `…defesa`.", False),
        ("Embed e botão Detalhes", "As 9 combinações (adicionar/subtrair/setar × HP/Chakra/Defesa) respondem com o mesmo embed: o que mudou, valor anterior e atual "
                                   "(e, no `!subhp`, quanto a defesa barrou ou se foi ignorada). O botão **Detalhes** abre, só para você (ou a staff), a conta completa **daquela** "
                                   "operação; ela fica guardada por 7 dias e não muda se o status mudar depois. A cor, imagem e thumbnail seguem o seu **modo ativo** "
                                   "(`statusop_config.json`).", False),
        ("minion · modos especiais", "`!addhp minion 1 …` etc. continuam nos comandos de minion. O `!subhp` de quem está em Ultra Ego, Nikukyū, Barreira do Ilimitado, "
                                     "ou com medidor de transformação cheio segue o comando do CC (mesma conta, embed antigo).", False),
    ]),
}
_SECAO_APELIDOS = {"rep": "reputacao", "align": "reputacao", "alignment": "reputacao", "alinhamento": "reputacao", "ally": "reputacao", "timer": "batalha", "pvp": "batalha", "passar": "batalha", "pt": "batalha", "aplicarefeito": "batalha", "daily": "batalha", "diario": "batalha", "batalhar": "batalha", "efeito": "batalha", "efeitos": "batalha", "qte": "quicktime", "quick": "quicktime", "quicktimeevent": "quicktime", "raids": "raid", "boss": "raid", "recompensa": "recompensar", "recompensas": "recompensar", "recompensar": "recompensar", "evento": "recompensar", "premio": "recompensar", "prêmio": "recompensar", "painel": "raid", "nivel": "xp", "nível": "xp", "level": "xp", "levels": "xp", "ranking": "xp", "sryo": "moedas", "s-ryo": "moedas",
                   "stoken": "moedas", "s-token": "moedas", "moeda": "moedas", "cargos": "cargo", "roles": "cargo",
                   "limitbreak": "limit", "limitebreak": "limit", "lb": "limit", "rs": "limit", "reset": "limit", "resetstatus": "limit", "vazio": "vazio", "custom": "vazio", "embedvazio": "vazio", "validarembed": "vazio",
                   "vaziohp": "vazio", "vaziodefesa": "vazio", "vaziochakra": "vazio", "vaziostatus": "vazio",
                   "importacao": "importar", "import": "importar", "salário": "salario", "salary": "salario", "shop": "loja", "embed": "levelup", "lvl": "levelup", "slots": "levelup", "ajudaloja": "loja", "converter": "loja", "recarregarloja": "loja", "lerloja": "loja", "inventario": "loja", "shop": "loja",
                   "anular": "combate", "addchakra": "combate", "subchakra": "combate", "setchakra": "combate", "adddef": "combate", "subdef": "combate", "setdef": "combate", "minion": "minions", "minions": "minions", "setminion": "minions", "minionsalvo": "minions",
                   "salvos": "minions", "trocaminion": "minions", "nodef": "minions", "addhp": "combate", "subhp": "combate", "sethp": "combate"}


def embed_ajuda_geral():
    linhas = [f"{ic} **{nome}** — {desc}\n`!ajuda {k}`" for k, (ic, nome, desc, _) in AJUDA_SECOES.items()]
    return _emb("📖 Ajuda do bot", "Escolha uma seção:\n\n" + "\n\n".join(linhas),
                rodape="Staff = Command Makers, Testers e Donos · Importar: dono, Command Creators e autorizados (Command Makers só leitura)")


AJUDA_NOTAS = {
    "batalha": ("**Fim da luta:** relógio de alguém zerado ou `!timer encerrar` → vence quem tem mais HP/Chakra/Subs sobrando em relação ao início; "
                "HP + HPextra ≤ 0 → o outro vence; desistência → o outro vence. O resultado vai no canal e o log completo no canal de logs.\n"
                "**XP (só na Daily)** — % da barra do **seu** nível: começa em **1%** e soma por esforço — duração ativa (até +4, de 15 a 50 min), "
                "turnos de 30 s ou mais (até +3, de 10 a 40), luta acirrada: os dois gastaram muito HP/Chakra/Subs (até +4), "
                "luta justa: status finais parecidos (+1,33 até −2) e −0,3 por nível de diferença. Vencedor ×1,5, **teto de 20%**, piso 0,5%. "
                "Menos de 5 min ou 4 turnos válidos não dá XP nem gasta uma das 3 Dailies. Lutas casuais nunca dão XP."),
    "xp": ("**Como o XP funciona:** cada mensagem em canal de RP dá de **50 a X** XP, sendo X o nº de caracteres (mínimo 50, máximo 250), com recarga de "
           f"{levels.COOLDOWN_S}s. **Boosts que somam:** +10% a cada 500 caracteres, `!xpboost` do jogador e do servidor e **+80%** para quem tem o cargo de boost. "
           "**Não dão XP:** canais fora de categoria e as categorias/canais que não são de RP.\n"
           "**Não dão XP:** canais fora de categoria e as categorias/canais que não são de RP.\n"
           "• Sair do nível **L** custa **(L+1) × 1.000** XP. No **Ponto Ilimitado** (nível 100) passa a **10 × L × L**, cada vez mais difícil.\n"
           "• O nível **100 é o teto** até quebrar o **Unlimited** (3º limit break): depois dele o nível não tem limite.\n"
           "• Acima de 100, a cada **10 níveis** (110, 120…) o HP e o Chakra **base** ganham **+1.000** (entram no `!rs` antes dos bônus de raça)."),
    "importar": ("**Como funciona:** o bot nasce com os comandos do `comandos.zip` (originais). O arsenal é uma lista "
                 "**extra e permanente** (fica no banco) que você alimenta com `!importar`, sem mexer no zip nem reiniciar.\n"
                 "• Cada comando tem um **token** (campo `\"token\"` do `.json`). É ele que decide: **mesmo token = substitui** "
                 "(zip ou arsenal); **token novo = adiciona**.\n"
                 "• Os comandos valem em **todos** os servidores do bot (não há separação por servidor).\n"
                 "• Dois comandos com o mesmo gatilho e tokens diferentes ficam os dois, e o bot avisa do conflito.\n"
                 "• Quem pode: dono do servidor, Command Creators e IDs autorizados (tudo). **Command Makers: só ver tokens e puxar o JSON — nunca importar, validar ou remover.**"),
}


def embed_ajuda_secao(chave):
    ic, nome, desc, itens = AJUDA_SECOES[chave]
    if chave == "levelup":
        import levelup_embed
        return levelup_embed.embed_ajuda()
    if itens is None:                       # loja: a lista vive no leth_shop.py
        import leth_shop
        return leth_shop.embed_ajuda()
    grupos = (("Para todos", False), ("🛠️ Só staff", True), ("🛠️ Só administrador", "admin"), ("👑 Só o dono do servidor", "dono"))
    partes = [f"__**{t}**__\n" + "\n".join(f"**`{c}`**\n{d}" for c, d, q in itens if q == flag)
              for t, flag in grupos if any(q == flag for _, _, q in itens)]
    nota = AJUDA_NOTAS.get(chave)
    return _emb(f"{ic} {nome}", f"{desc}\n\n" + (nota + "\n\n" if nota else "") + "\n\n".join(partes), rodape="Staff = Command Makers, Testers e Donos")


def _paginar(linhas, por_pagina, limite=3300):
    paginas, atual, tam = [], [], 0
    for l in linhas:
        if atual and (tam + len(l) > limite or len(atual) >= por_pagina):
            paginas.append(atual); atual, tam = [], 0
        atual.append(l); tam += len(l) + 2
    return paginas + ([atual] if atual else [])


_TAG_QUEM = {False: "", True: " 🛠️ staff", "admin": " 🛠️ admin", "dono": " 👑 dono"}


def _resolver_secao(termo):
    q = _norm(termo)
    q = _SECAO_APELIDOS.get(termo.lower(), _SECAO_APELIDOS.get(q, q))
    return q if q in AJUDA_SECOES else None


class PesquisaAjuda(discord.ui.Modal, title="Pesquisar na ajuda"):
    campo = discord.ui.TextInput(label="Comando, palavra ou seção", max_length=60)

    def __init__(self, view):
        super().__init__()
        self.v = view

    async def on_submit(self, interaction):
        termo = self.campo.value.strip()
        if _norm(termo) and (_resolver_secao(termo) or self.v.buscar(termo)):
            self.v.abrir(termo)
            return await self.v.atualizar(interaction)
        await interaction.response.send_message(f"Nada encontrado para `{termo}`.", ephemeral=True)


class AjudaView(discord.ui.View):
    """!ajuda: índice paginado, seções paginadas e busca (comando, descrição ou seção). Só memória, sem Supabase."""

    def __init__(self, autor_id):
        super().__init__(timeout=300)
        self.autor_id, self.chave, self.termo, self.pag, self.msg = autor_id, None, "", 0, None
        self.seletor.options = [discord.SelectOption(label=nome, value=k, emoji=ic, description=desc[:100])
                                for k, (ic, nome, desc, _) in AJUDA_SECOES.items()]
        self._sync()

    def abrir(self, termo=""):
        """Seção (por nome/apelido), senão busca. Sem termo: volta ao índice."""
        self.pag, self.chave, self.termo = 0, None, ""
        if termo:
            self.chave = _resolver_secao(termo)
            self.termo = "" if self.chave else termo

    @staticmethod
    def buscar(termo):
        """Linhas: seções cujo nome/descrição combina + comandos cujo texto ou descrição combina."""
        t = _norm(termo)
        if not t:
            return []
        achados = [f"{ic} **{nome}** — {desc}\n`!ajuda {k}`" for k, (ic, nome, desc, _) in AJUDA_SECOES.items()
                   if t in _norm(k + nome + desc)]
        for k, (ic, nome, _, itens) in AJUDA_SECOES.items():
            for c, d, q in itens or ():
                if t in _norm(c + d):
                    achados.append(f"**`{c}`**{_TAG_QUEM[q]} · {ic} {nome}\n{d if len(d) <= 170 else d[:167] + '...'}")
        return achados

    def _linhas(self):
        if self.termo:
            return self.buscar(self.termo), 6
        if self.chave:
            itens = AJUDA_SECOES[self.chave][3]
            if itens is None:                 # loja / levelup: a ajuda vive no módulo deles
                return None, 1
            ordem = (False, True, "admin", "dono")
            return [f"**`{c}`**{_TAG_QUEM[q]}\n{d}" for c, d, q in sorted(itens, key=lambda i: ordem.index(i[2]))], 6
        return [f"{ic} **{nome}** — {desc}\n`!ajuda {k}`" for k, (ic, nome, desc, _) in AJUDA_SECOES.items()], 8

    def _paginas(self):
        linhas, por = self._linhas()
        return None if linhas is None else _paginar(linhas, por)

    def embed(self):
        if self.chave and AJUDA_SECOES[self.chave][3] is None:
            return embed_ajuda_secao(self.chave)
        paginas = self._paginas()
        self.pag = min(self.pag, max(len(paginas) - 1, 0))
        corpo = "\n\n".join(paginas[self.pag]) if paginas else "Nada encontrado."
        rodape = f"Página {self.pag + 1 if paginas else 0}/{len(paginas)} · 🔍 Pesquisar para buscar comandos"
        if self.termo:
            return _emb(f"🔍 Ajuda — {self.termo}", corpo, rodape + " · Staff = Command Makers, Testers e Donos")
        if self.chave:
            ic, nome, desc, _ = AJUDA_SECOES[self.chave]
            nota = AJUDA_NOTAS.get(self.chave)
            pre = f"{desc}\n\n" + (nota + "\n\n" if nota and self.pag == 0 else "") if self.pag == 0 else ""
            return _emb(f"{ic} {nome}", pre + corpo, rodape + " · Staff = Command Makers, Testers e Donos")
        return _emb("📖 Ajuda do bot", "Escolha uma seção no menu ou pesquise:\n\n" + corpo,
                    rodape + " · Importar: dono, Command Creators e autorizados")

    def _sync(self):
        paginas = self._paginas()
        n = len(paginas) if paginas else 1
        self.anterior.disabled = self.pag <= 0
        self.proxima.disabled = self.pag >= n - 1
        self.indice.disabled = not (self.chave or self.termo)

    async def atualizar(self, interaction):
        self._sync()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def interaction_check(self, interaction):
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Só quem usou o comando pode mexer nesta ajuda.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def anterior(self, interaction, button):
        self.pag = max(0, self.pag - 1)
        await self.atualizar(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def proxima(self, interaction, button):
        self.pag += 1
        await self.atualizar(interaction)

    @discord.ui.button(label="Índice", emoji="📖", style=discord.ButtonStyle.secondary)
    async def indice(self, interaction, button):
        self.abrir()
        await self.atualizar(interaction)

    @discord.ui.button(label="Pesquisar", emoji="🔍", style=discord.ButtonStyle.success)
    async def pesquisar(self, interaction, button):
        await interaction.response.send_modal(PesquisaAjuda(self))

    @discord.ui.select(placeholder="Abrir uma seção", row=1, options=[discord.SelectOption(label="-", value="-")])
    async def seletor(self, interaction, select):
        self.pag, self.chave, self.termo = 0, select.values[0], ""
        await self.atualizar(interaction)

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.msg:
            try:
                await self.msg.edit(view=self)
            except Exception:
                pass


async def _ajuda(message, args):
    """!ajuda [seção | termo]: seção conhecida abre nela; qualquer outro termo vira busca; sem nada, o índice."""
    view = AjudaView(message.author.id)
    termo = " ".join(args).strip()
    if termo:
        view.abrir(termo)
        if view.termo and not view.buscar(termo):
            return await _say(message, f"Nada encontrado para `{termo}`. Veja as seções com `!ajuda`.")
        view._sync()
    view.msg = await message.reply(embed=view.embed(), view=view, mention_author=False)


async def _anular(bot, message):
    """!anular: devolve o chakra do último gasto do autor (soma ao chakra atual) e zera o registro."""
    uid = str(message.author.id)
    async with bot.locks.setdefault(message.author.id, asyncio.Lock()):     # natives.handle roda antes do lock do on_message
        d = await bot.base.load_scope("user", uid)
        v = d.get("ultimogasto")
        if v is None or not is_number(str(v)) or num(v) <= 0:
            return await _say(message, "Não há nenhum gasto de chakra para anular.")
        gasto = num(v)
        atual = num(d["chakra"]) if is_number(str(d.get("chakra", ""))) else 0.0
        novo = atual + gasto
        cmd, ts = d.get("ultimogasto_cmd") or "último comando", str(d.get("ultimogasto_ts") or "")
        await bot.base.upsert_many([("user", uid, "chakra", fmt(novo)), ("user", uid, "ultimogasto", "0"),
                                    ("user", uid, "ultimogasto_cmd", ""), ("user", uid, "ultimogasto_ts", "")])
    quando = f" <t:{ts}:R>" if ts.isdigit() else ""
    await _say(message, f"↩️ Gasto de **{cmd}**{quando} anulado: +{levels.n(gasto)} de chakra → **{levels.n(novo)}**.")

async def handle(bot, message, level_of):
    """Roda um comando nativo se a mensagem for um. Devolve True se tratou."""
    parts = message.content.split()
    if not parts:
        return False
    cmd = parts[0].lower()
    if cmd == "!importar":
        await _importar(bot, message, parts[1:], level_of)
        return True
    if cmd == "!cargo":
        await _cargo(bot, message, parts[1:], level_of)
        return True
    if cmd in ("!recompensar", "!recompensas", "!recompensa"):     # recompensas de evento (recompensas.py), só staff
        import recompensas
        pedaco = message.content.split(None, 1)
        await recompensas.handle(bot, message, cmd, pedaco[1] if len(pedaco) > 1 else "", level_of, _say,
                                 _staff(message, level_of), AUDITORIA_DM)
        return True
    if cmd in ("!reputação", "!reputacao", "!align", "!alignment", "!ally"):   # reputação por título, só ADM (reputacao.py); substitui o !align do CC
        import reputacao
        await reputacao.handle(bot, message, parts[1:], level_of, _say)
        return True
    if cmd in ("!salario", "!salário", "!salary"):          # salário semanal por patente (salario.py)
        import salario
        await salario.handle(bot, message, parts[1:], _say)
        return True
    if cmd in ("!instancia", "!instância"):
        await _instancia(bot, message, level_of)
        return True
    if cmd == "!anular":
        await _anular(bot, message)
        return True
    if cmd in ("!ajuda", "!help", "!comandos"):
        await _ajuda(message, parts[1:])
        return True
    if cmd in statusop.COMANDOS and await statusop.handle(bot, message, cmd, parts[1:]):   # False = minion/mecânica especial: segue no CC
        async with bot.locks.setdefault(message.author.id, asyncio.Lock()):      # o comando do CC também rendia XP por mensagem
            await award_xp(bot, message)
        return True
    if cmd.startswith("!raid"):                             # !raid / !raidstatus e os antigos (!raidstart…: avisam do painel)
        import raids                                        # import tardio: só quem usa raid precisa do discord.ui
        if cmd not in raids.COMANDOS and cmd not in raids.ANTIGOS:
            return False
        pedaco = message.content.split(None, 1)
        await raids.handle(bot, message, cmd, pedaco[1] if len(pedaco) > 1 else "", level_of, _say)
        return True
    if cmd in _CUSTOM_EMBED_CMDS:            # !validarembed (staff): valida o embed salvo de um jogador (✔️ no rodapé)
        import custom_embed
        pedaco = message.content.split(None, 1)
        await custom_embed.handle(bot, message, cmd, pedaco[1] if len(pedaco) > 1 else "", level_of, _staff, _say)
        return True
    import levelup_embed
    if cmd in levelup_embed.COMANDOS:
        pedaco = message.content.split(None, 1)
        await levelup_embed.handle(bot, message, cmd, pedaco[1] if len(pedaco) > 1 else "", level_of, _staff, _say)
        return True
    if cmd in LEVEL_CMDS:
        await _levelcmd(bot, message, cmd, parts[1:], level_of)
        return True
    if cmd in MOEDAS and len(parts) > 1 and parts[1].lower() in ("evento", "event"):     # o resto continua nos comandos do CC
        if not _staff(message, level_of):
            await _say(message, "Você não tem permissão para isso. Só Command Makers, Testers e Donos podem usar o evento.")
        else:
            await _moeda_evento(bot, message, cmd, parts[2:])
        return True
    if cmd in ("!resetstatus", "!rst", "!rs"):     # Reset Status nativo (reset_status.py), no lugar do do CC
        import reset_status
        await reset_status.handle(bot, message)
        return True
    if cmd in ("!adaptacao", "!adaptação", "!adapt"):     # Sistema de Adaptação (adaptacao.py + adaptacao_config.json)
        import adaptacao
        await adaptacao.handle(bot, message, parts[1:], level_of, _staff)
        return True
    if cmd == "!quicktime":          # Quick-Time Event por reações, só staff (quicktime.py); substitui o do CC
        import quicktime
        await quicktime.handle(bot, message, _say, _staff(message, level_of))
        return True
    import batalha
    if cmd in batalha.COMANDOS:      # Timer de Batalha: !timer (e !batalha/!batalhar), !passar/!passarturno/!pt, !aplicarefeito
        await batalha.handle(bot, message, cmd, parts[1:], level_of, _say)
        return True
    if cmd == "!jokenpo":            # disputa de Pedra, Papel e Tesoura com botões (jokenpo.py)
        import jokenpo
        await jokenpo.handle(bot, message, _say)
        return True
    if cmd == "!limitebreak":        # limit break automático (limitbreak.py)
        import limitbreak
        await limitbreak.handle(bot, message, cmd, parts[1:], level_of, _staff, _cargo_target, None)
        return True
    if cmd in _LETH_SHOP_CMDS:       # loja (leth_shop.py): !shop, !daritem, !esgotados, !setestoque, !addestoque, !inventario
        import leth_shop
        await leth_shop.handle(bot, message, cmd, parts[1:], level_of, _staff)
        return True
    return False
