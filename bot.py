"""Bot Discord que executa os comandos exportados do CC (JSON) usando o interpretador ccpy.

Variáveis de ambiente: veja .env.example. Rodar:  python bot.py
"""
import asyncio
import logging
import os
import random
import re
import sys
from pathlib import Path

import discord

import natives
import leth_shop # noqa: F401
from ccpy.loader import load_commands
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore, SupabaseStore

try:
    from dotenv import load_dotenv
    # lê o .env que está ao lado do bot.py, não importa de onde o comando foi executado
    load_dotenv(Path(__file__).resolve().parent / ".env", override=True)
except ImportError:
    pass

log = logging.getLogger("ccpy")
DEV = os.environ.get("DEV", "0") == "1"
CREATOR_IDS = {x.strip() for x in os.environ.get("COMMAND_CREATOR_IDS", "").split(",") if x.strip()}
COLORS = {"red": 0xED4245, "green": 0x57F287, "blue": 0x3498DB, "yellow": 0xFEE75C, "orange": 0xE67E22,
          "purple": 0x9B59B6, "pink": 0xEB459E, "white": 0xFFFFFF, "black": 0x000001, "gold": 0xF1C40F,
          "blurple": 0x5865F2, "grey": 0x95A5A6, "gray": 0x95A5A6, "transparent": 0x2B2D31}
STYLES = {"blurple": discord.ButtonStyle.primary, "grey": discord.ButtonStyle.secondary,
          "gray": discord.ButtonStyle.secondary, "green": discord.ButtonStyle.success, "red": discord.ButtonStyle.danger}


def parse_color(v):
    v = (v or "").strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", v):
        return discord.Colour(int(v.lstrip("#"), 16))
    if v.lower() == "random":
        return discord.Colour(random.randint(0, 0xFFFFFF))
    return discord.Colour(COLORS[v.lower()]) if v.lower() in COLORS else None


def build_embed(e, fields=()):
    if not e and not fields:
        return None
    emb = discord.Embed(title=e.get("title") or None, description=e.get("description") or None,
                        url=e.get("title_url") or None, colour=parse_color(e.get("color")))
    if str(e.get("image", "")).startswith("http"):
        emb.set_image(url=e["image"])
    if str(e.get("thumbnail", "")).startswith("http"):
        emb.set_thumbnail(url=e["thumbnail"])
    if e.get("footer"):
        icon = e.get("footer_icon") if str(e.get("footer_icon", "")).startswith("http") else None
        emb.set_footer(text=e["footer"], icon_url=icon)
    for name, value, inline in fields:
        emb.add_field(name=name, value=value, inline=inline)
    return emb


def build_view(buttons):
    if not buttons:
        return None
    view, row, in_row = discord.ui.View(timeout=None), 0, 0
    for b in buttons:
        if (b.get("newline") or in_row == 5) and in_row:
            row, in_row = row + 1, 0
        target = b["id"]
        kw = dict(label=b["label"] or None, emoji=b.get("emoji") or None, disabled=b.get("disabled", False), row=min(row, 4))
        if target.startswith("http"):
            btn = discord.ui.Button(style=discord.ButtonStyle.link, url=target, **kw)
        else:
            btn = discord.ui.Button(style=STYLES.get(b["style"].lower(), discord.ButtonStyle.secondary), custom_id=target, **kw)

            async def _noop(interaction):  # o clique é tratado em on_interaction (sobrevive a restart)
                return
            btn.callback = _noop
        view.add_item(btn)
        in_row += 1
    return view


def parse_delay(s, ms=False):
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(ms|s|m|h)?\s*", s or "")
    if not m:
        return None
    v, u = float(m.group(1)), m.group(2) or ("ms" if ms else "s")
    return v * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[u]


class DiscordEnv:
    def __init__(self, client, guild, channel, author, text, message_id, mentions, button_id="", interaction=None):
        self.client, self.guild, self.channel, self.author, self.interaction = client, guild, channel, author, interaction
        self.author_id, self.guild_id, self.channel_id = str(author.id), str(guild.id), str(channel.id)
        self.message_text, self.message_id, self.mention_ids, self.button_id = text, str(message_id), [str(i) for i in mentions], button_id
        self._own_roles = {}   # cache dos cargos próprios por usuário (1 leitura por execução)

    async def _member(self, uid):
        m = self.guild.get_member(int(uid))
        if m is None:
            try:
                m = await self.guild.fetch_member(int(uid))
            except discord.HTTPException:
                m = None
        return m

    async def has_role(self, uid, rid):
        # cargos próprios do bot (!cargo) valem no lugar dos cargos do Discord (ver natives.py)
        own = await natives.role_override(self.client.base, uid, rid, self._own_roles)
        if own is not None:
            return own
        m = await self._member(uid)
        return bool(m and any(str(r.id) == rid for r in m.roles))

    async def username(self, uid):
        m = await self._member(uid)
        return m.name if m else ""

    async def nickname(self, uid):
        m = await self._member(uid)
        return m.display_name if m else ""

    async def avatar(self, uid):
        m = await self._member(uid)
        return m.display_avatar.url if m else ""

    async def send_dm(self, uid, text):
        try:
            user = self.client.get_user(int(uid)) or await self.client.fetch_user(int(uid))
            await user.send(text[:2000])
        except (discord.HTTPException, ValueError):
            pass

    def server_name(self):
        return self.guild.name

    def custom_emoji(self, key):
        e = self.client.get_emoji(int(key)) if key.isdigit() else discord.utils.get(self.guild.emojis, name=key)
        return str(e) if e else ""

    async def deliver(self, spec):
        """Envia a mensagem (resposta à interação, se ainda não respondida; senão no canal). Retorna o id."""
        kw = dict(content=spec.get("content") or None, embed=build_embed(spec.get("embed", {}), spec.get("fields", ())),
                  view=build_view(spec.get("buttons", [])))
        kw = {k: v for k, v in kw.items() if v is not None}
        private = bool(spec.get("flags", set()) & {"ephemeral", "private"})
        i = self.interaction
        if i and not i.response.is_done():
            await i.response.send_message(ephemeral=private, **kw)
            msg = await i.original_response()
        elif i:
            msg = await i.followup.send(ephemeral=private, wait=True, **kw)
        else:
            msg = await self.channel.send(**kw)
        if (d := parse_delay(spec.get("delete") or "")) is not None:
            asyncio.create_task(self._later(d, msg.delete()))
        for ms, text in spec.get("edits", []):
            asyncio.create_task(self._later(parse_delay(ms, ms=True) or 0, msg.edit(content=text)))
        return str(msg.id)

    @staticmethod
    async def _later(seconds, coro):
        await asyncio.sleep(seconds)
        try:
            await coro
        except discord.HTTPException:
            pass

    async def send_message(self, spec):
        return await self.deliver(spec)

    async def edit_embed(self, channel_id, message_id, spec, n):
        ch = self.client.get_channel(int(channel_id)) or await self.client.fetch_channel(int(channel_id))
        msg = await ch.fetch_message(int(message_id))
        emb = msg.embeds[n - 1].copy() if len(msg.embeds) >= n else discord.Embed()
        e = spec.get("embed", {})
        if "title" in e:
            emb.title = e["title"] or None
        if "description" in e:
            emb.description = e["description"] or None
        if "color" in e:
            emb.colour = parse_color(e["color"])
        if "footer" in e:
            emb.set_footer(text=e["footer"], icon_url=e.get("footer_icon") or None)
        if e.get("image", "").startswith("http"):
            emb.set_image(url=e["image"])
        if e.get("thumbnail", "").startswith("http"):
            emb.set_thumbnail(url=e["thumbnail"])
        await msg.edit(embed=emb)


def member_level(member):
    """0 None, 1 Delete Message, 2 Kick, 3 Ban, 4 Admin, 5 Command Creator (ver README)."""
    if str(member.id) in CREATOR_IDS:
        return 5
    p = member.guild_permissions
    return 4 if p.administrator else 3 if p.ban_members else 2 if p.kick_members else 1 if p.manage_messages else 0


class CCBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True   # habilitar no Developer Portal (Privileged Gateway Intents)
        intents.members = True
        super().__init__(intents=intents)
        path = os.environ.get("COMMANDS_PATH", "comandos.zip")
        p = Path(path)
        if not p.is_absolute():
            p = Path(__file__).resolve().parent / p
        self.commands_path = str(p)
        self.registry = load_commands(self.commands_path)
        self.locks = {}
        self._seen = {}
        self._members_synced = False
        # sem STORE definido: usa supabase só se SUPABASE_URL existir; senão, memory (arquivo local)
        store = os.environ.get("STORE", "").strip().lower() or ("supabase" if os.environ.get("SUPABASE_URL") else "memory")
        log.info("STORE=%s", store)
        if store == "supabase":
            self.base = SupabaseStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
        else:
            self.base = MemoryStore(os.environ.get("MEMORY_STORE_FILE", "vars.json"))

    async def reload_registry(self):
        """Recarrega zip + arsenal permanente (usado na partida e após !importar)."""
        rows = await self.base.list_arsenal()
        self.registry = load_commands(self.commands_path, extra=[r["payload"] for r in rows])

    async def setup_hook(self):
        if hasattr(self.base, "connect"):
            await self.base.connect()
        await self.reload_registry()
        log.info("%d comandos, %d libraries carregadas", len(self.registry.commands), len(self.registry.libs))

    async def run_command(self, cmd, env):
        try:
            res = await Run(env, ExecStore(self.base), self.registry.libs).execute(cmd.nodes)
            if res.stop is not None:
                await env.deliver(res.stop)
            elif res.content or res.embed:
                await env.deliver({"content": res.content, "embed": res.embed, "buttons": res.buttons})
            if DEV and (res.unsupported or res.missing_libs):
                await env.channel.send(f"⚠️ [dev] `{cmd.filename}`: não implementado: {sorted(res.unsupported | res.missing_libs)}")
        except Exception:
            log.exception("erro no comando %s", cmd.filename)
            if DEV:
                await env.channel.send(f"⚠️ [dev] erro em `{cmd.filename}` (veja o log)")
    async def remember(self, users):
        """Grava (id, username, nome de exibição) de quem é novo ou mudou de nome."""
        rows = []
        for u in users:
            if getattr(u, "bot", False):
                continue
            val = (u.name, u.display_name)
            if self._seen.get(str(u.id)) != val:
                rows.append((str(u.id), val[0], val[1]))
        if not rows:
            return
        try:
            await self.base.upsert_players(rows)
            for uid, n, d in rows:
                self._seen[uid] = (n, d)
            log.info("%d nome(s) de jogador gravados", len(rows))
        except Exception:
            log.exception("erro ao gravar nomes dos jogadores")

    async def on_ready(self):
        if self._members_synced:
            return
        self._members_synced = True
        for g in self.guilds:
            await self.remember(g.members)

    async def on_message(self, message):
        if message.author.bot or message.guild is None:
            return
        await self.remember([message.author])
        try:
            if await natives.handle(self, message, member_level):   # !importar etc. (antes dos comandos do CC)
                return
        except Exception:
            log.exception("erro em comando nativo")
            return
        cmds, args = self.registry.match_word(message.content)
        if cmds:
            async with self.locks.setdefault(message.author.id, asyncio.Lock()):
                env = DiscordEnv(self, message.guild, message.channel, message.author, args, message.id, message.raw_mentions)
                for cmd in cmds:
                    if cmd.minperms and member_level(message.author) < cmd.minperms:
                        if DEV:
                            await message.channel.send(f"⚠️ [dev] sem permissão para `{cmd.filename}` (nível {cmd.minperms})")
                        continue
                    await self.run_command(cmd, env)
        # XP por mensagem: vale para conversa comum E para comandos do CC (lutas por comando também rendem XP).
        # Roda depois do comando, então o HP/Chakra que ele gravou já está salvo quando o XP ajusta a faixa.
        if message.content.strip():
            try:
                async with self.locks.setdefault(message.author.id, asyncio.Lock()):
                    await natives.award_xp(self, message)
            except Exception:
                log.exception("erro ao dar XP")

    async def on_interaction(self, interaction):
        if interaction.type != discord.InteractionType.component or interaction.guild is None:
            return
        await self.remember([interaction.user])
        cid = interaction.data.get("custom_id", "")
        cmds = self.registry.match_button(cid)
        if not cmds:
            return
        async with self.locks.setdefault(interaction.user.id, asyncio.Lock()):
            msg_id = interaction.message.id if interaction.message else 0
            env = DiscordEnv(self, interaction.guild, interaction.channel, interaction.user, "", msg_id, [], cid, interaction)
            for cmd in cmds:
                if cmd.minperms and member_level(interaction.user) < cmd.minperms:
                    continue
                await self.run_command(cmd, env)
            if not interaction.response.is_done():
                await interaction.response.defer()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    token = os.environ.get("DISCORD_TOKEN", "").strip().strip('"').strip("'")
    if not token or token == "cole_o_token_aqui":
        sys.exit("DISCORD_TOKEN não encontrado. Preencha o arquivo .env (ao lado do bot.py).")
    CCBot().run(token)
