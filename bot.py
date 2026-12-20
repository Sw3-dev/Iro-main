"""Bot Discord que executa os comandos exportados do CC (JSON) usando o interpretador ccpy.

Variáveis de ambiente: veja .env.example. Rodar:  python bot.py
"""
import json
import time
import asyncio
import io
import logging
import os
import random
import re
import sys
from pathlib import Path


import discord

import natives
import batalha
import leth_shop  # noqa: F401  (carrega a loja já na partida: erro de sintaxe aparece logo)
import custom_embed
import raids
import squad
import statusop
import versao
from ccpy.loader import load_commands
from ccpy.locks import UserLocks
from ccpy.runtime import Run
from ccpy.store import ExecStore, MemoryStore, SupabaseStore
from ccpy.splitstore import SplitStore
from ccpy.config import ConfigError, parse_id, resolve_path, resolve_store, resolve_raid_panel

try:
    from dotenv import load_dotenv
    # lê o .env que está ao lado do bot.py, não importa de onde o comando foi executado
    load_dotenv(Path(__file__).resolve().parent / ".env", override=True)
except ImportError:
    pass

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")

from ccpy import chakra_check, levels, logalert
logalert.setup()

BASE_DIR = Path(__file__).resolve().parent

log = logging.getLogger("ccpy")
DEV = os.environ.get("DEV", "0") == "1"

try:
    ANNOUNCE_CHANNEL_ID = parse_id(os.environ.get("ANNOUNCE_CHANNEL_ID"), "ANNOUNCE_CHANNEL_ID")
    resolve_raid_panel(os.environ)           # valida RAID_PANEL_CHANNEL_ID já na partida
except ConfigError as e:
    sys.exit(f"CONFIGURAÇÃO INVÁLIDA: {e}")
# comandos que aceitam a imagem anexada à própria mensagem (o link permanente entra no fim dos argumentos)
PAINEL = os.environ.get("PAINEL") == "1"    # ligado pelo tools/painel.py: emite linhas @@STATUS

CREATOR_IDS = {x.strip() for x in os.environ.get("COMMAND_CREATOR_IDS", "").split(",") if x.strip()}
COLORS = {"red": 0xED4245, "green": 0x57F287, "blue": 0x3498DB, "yellow": 0xFEE75C, "orange": 0xE67E22,
          "purple": 0x9B59B6, "pink": 0xEB459E, "white": 0xFFFFFF, "black": 0x000001, "gold": 0xF1C40F,
          "blurple": 0x5865F2, "grey": 0x95A5A6, "gray": 0x95A5A6, "transparent": 0x2B2D31}
STYLES = {"blurple": discord.ButtonStyle.primary, "grey": discord.ButtonStyle.secondary,
          "gray": discord.ButtonStyle.secondary, "green": discord.ButtonStyle.success, "red": discord.ButtonStyle.danger}
CUSTOM_EMOJI = re.compile(r"<a?:\w{2,32}:\d{15,22}>")
SHORTCODES = {":scroll:": "📜"}   # atalhos :nome: usados em botões do CC (o Discord só aceita unicode ou <:nome:id>)


def button_emoji(raw):
    """Emoji de botão: unicode ou custom. Texto que não é emoji ('emoji(optional)', 'no') é ignorado,
    porque o Discord recusa a mensagem inteira (400 'Invalid emoji')."""
    e = (raw or "").strip()
    e = SHORTCODES.get(e.lower(), e)
    if not e:
        return None
    if CUSTOM_EMOJI.fullmatch(e):
        return e
    if len(e) <= 16 and any(ord(c) > 127 for c in e) and not re.search(r"[A-Za-z()$:\[\]{}]", e):
        return e
    log.warning("emoji de botão inválido ignorado: %r", e)
    return None

ASSETS = Path(__file__).resolve().parent / "assets"
# URL usada nos comandos do CC -> nome do arquivo em ./assets (sem extensão). Os JSONs do CC ficam intocados.
ASSET_OVERRIDES = {
    "https://i.ibb.co/7ddRML1b/Blaz-Blue-Cross-Tag-Battle-Susanoo-Main.png": "ouroborostrueform",
}


def local_asset(name):
    for ext in ("png", "jpg", "jpeg", "webp", "gif"):
        p = ASSETS / f"{name}.{ext}"
        if p.is_file():
            return p
    return None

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
    if str(e.get("image", "")).startswith(("http", "attachment://")):
        emb.set_image(url=e["image"])
    if str(e.get("thumbnail", "")).startswith(("http", "attachment://")):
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
        kw = dict(label=b["label"] or None, emoji=button_emoji(b.get("emoji")), disabled=b.get("disabled", False), row=min(row, 4))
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


def files_for(spec_like, files):
    """discord.File só dos arquivos (imagens do $imageOutput) que a mensagem referencia por attachment://nome."""
    blob = str(spec_like.get("content") or "") + str(spec_like.get("embed", {}))
    return [discord.File(io.BytesIO(data), filename=name) for name, data in files if f"attachment://{name}" in blob]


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
        self.trigger_message, self.trigger_id = None, 0
        self.gasto, self.alvo = None, None      # $gastaritem: gasto confirmado e mensagem a editar
        self._own_roles = {}   # cache dos cargos próprios por usuário (1 leitura por execução)

    async def _member(self, uid):
        if not str(uid).strip().isdigit():   # "undefined", vazio ou lixo: não é um usuário (antes dava ValueError)
            return None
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
                  view=build_view(spec.get("buttons", [])), files=files_for(spec, spec.get("files", [])) or None)
        kw = {k: v for k, v in kw.items() if v is not None}
        private = bool(spec.get("flags", set()) & {"ephemeral", "private"})
        i = self.interaction
        alvo, self.alvo = self.alvo, None
        if alvo is not None:          # resposta do comando substitui o pedido de confirmação
            msg = await alvo.edit(content=kw.get("content"), embed=kw.get("embed"), view=kw.get("view"),
                                  attachments=kw.get("files", []))
        elif i and not i.response.is_done():
            await i.response.send_message(ephemeral=private, **kw)
            msg = await i.original_response()
        elif i:
            msg = await i.followup.send(ephemeral=private, wait=True, **kw)
        else:
            msg = await self.channel.send(**kw)
        if (d := parse_delay(spec.get("delete") or "")) is not None:
            asyncio.create_task(self._later(d, msg.delete()))
        for ms, text in spec.get("edits", []):
            asyncio.create_task(self._later(parse_delay(ms, ms=True) or 0, self._edit(msg, text, spec.get("files", []))))
        return str(msg.id)

    async def _edit(self, msg, text, files):
        """{edit:tempo:...}/$editIn: texto simples troca só o conteúdo; curl ({title:..}{image:..}) troca o embed também."""
        from ccpy.curl import text_to_spec
        e = text_to_spec(text)
        kw = {"content": e.get("content") or None}
        if e.get("embed") or e.get("fields"):
            kw["embed"] = build_embed(e["embed"], e.get("fields", ()))
        fs = files_for(e, files)
        if fs:
            kw["attachments"] = fs
        await msg.edit(**kw)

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


    # ---- hooks usados por ccpy/funcs_extra.py ----
    async def _channel(self, channel_id):
        return self.client.get_channel(int(channel_id)) or await self.client.fetch_channel(int(channel_id))

    async def fetch_bytes(self, url, limit=10_000_000):
        import aiohttp, hashlib, time

        name = ASSET_OVERRIDES.get(url)
        if name:
            p = local_asset(name)
            if p:
                return await asyncio.to_thread(p.read_bytes)
            log.warning("asset local '%s' não encontrado em %s; tentando baixar da URL", name, ASSETS)

        cache = Path(__file__).resolve().parent / ".cache" / "img" / (hashlib.sha1(url.encode()).hexdigest() + ".bin")
        try:
            if cache.exists() and time.time() - cache.stat().st_mtime < 7 * 86400:    # cache de 7 dias
                return await asyncio.to_thread(cache.read_bytes)
        except OSError:
            pass
        # O i.ibb.co deixa a requisição pendurada com o User-Agent padrão do aiohttp (e com UA de navegador falso);
        # o de curl passa. Se um dia voltar a dar timeout, veja o aviso de $imageLoadFromURL no log.
        headers = {"User-Agent": "curl/8.5.0", "Accept": "*/*"}
        async with aiohttp.ClientSession(headers=headers) as ses, ses.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
            r.raise_for_status()
            buf = bytearray()
            async for chunk in r.content.iter_chunked(65536):
                buf += chunk
                if len(buf) > limit:
                    break
            data = bytes(buf)
        if len(data) > limit:
            raise ValueError("imagem grande demais")
            
        def _save():
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(cache)      # troca atômica: nunca fica arquivo pela metade
        try:
            await asyncio.to_thread(_save)
        except OSError:
            pass
        return data

    async def send_to_channel(self, channel_id, spec):
        try:
            ch = await self._channel(channel_id)
            kw = dict(content=spec.get("content") or None, embed=build_embed(spec.get("embed", {}), spec.get("fields", ())),
                      view=build_view(spec.get("buttons", [])), files=files_for(spec, spec.get("files", [])) or None)
            msg = await ch.send(**{k: v for k, v in kw.items() if v is not None})
        except (discord.HTTPException, ValueError):
            return ""
        if (d := parse_delay(spec.get("delete") or "")) is not None:
            asyncio.create_task(self._later(d, msg.delete()))
        return str(msg.id)

    async def interaction_reply(self, spec):
        return await self.deliver(spec)

    async def delete_command(self, delay):
        msg = getattr(self, "trigger_message", None)
        if msg is not None:
            asyncio.create_task(self._later(delay, msg.delete()))

    async def delete_message(self, channel_id, message_id):
        try:
            ch = await self._channel(channel_id)
            await (await ch.fetch_message(int(message_id))).delete()
        except (discord.HTTPException, ValueError):
            pass

    async def edit_message(self, channel_id, message_id, spec):
        try:
            ch = await self._channel(channel_id)
            msg = await ch.fetch_message(int(message_id))
            kw = {"content": spec.get("content") or None}
            if spec.get("embed"):
                kw["embed"] = build_embed(spec["embed"], spec.get("fields", ()))
            await msg.edit(**kw)
        except (discord.HTTPException, ValueError):
            pass

    async def latest_message(self, channel_id, user_id, want_id):
        try:
            ch = await self._channel(channel_id)
            async for m in ch.history(limit=50):
                if m.id == self.trigger_id:
                    continue
                if not user_id or str(m.author.id) == user_id:
                    return str(m.id) if want_id else m.content
        except (discord.HTTPException, ValueError):
            pass
        return None

    async def edit_buttons(self, channel_id, message_id, action, keys):
        """action: 'remove' ou 'disable'. keys = ids/labels/emojis/urls; vazio = todos (remove) / o último (disable)."""
        try:
            ch = await self._channel(channel_id)
            msg = await ch.fetch_message(int(message_id))
            view = discord.ui.View.from_message(msg, timeout=None)
        except (discord.HTTPException, ValueError):
            return
        btns = [i for i in view.children if isinstance(i, discord.ui.Button)]

        def hit(b):
            return any(k in (b.custom_id, b.label, b.url, str(b.emoji) if b.emoji else None,
                             b.emoji.name if b.emoji else None) for k in keys)
        targets = [b for b in btns if hit(b)] if keys else (btns if action == "remove" else btns[-1:])
        for b in targets:
            if action == "remove":
                view.remove_item(b)
            else:
                b.disabled = True
        try:
            await msg.edit(view=view if view.children else None)
        except discord.HTTPException:
            pass

    async def give_roles(self, uid, role_ids):
        m = await self._member(uid)
        roles = [r for r in (self.guild.get_role(int(x)) for x in role_ids) if r]
        if m and roles:
            try:
                await m.add_roles(*roles, reason="$giveRoles")
            except discord.HTTPException:
                log.warning("$giveRoles falhou (falta Manage Roles ou cargo acima do bot)")

    async def list_values(self, scope, name):
        return await self.client.base.list_values(scope, name)

    async def await_message(self, user_id, timeout):
        """Espera a próxima mensagem no canal (de `user_id`, ou de qualquer um). Retorna (texto, id) ou None."""
        fut = asyncio.get_running_loop().create_future()
        entry = (self.channel_id, user_id, fut)
        self.client.waiters.append(entry)
        try:
            m = await asyncio.wait_for(fut, timeout)
            return m.content, str(m.id)
        except asyncio.TimeoutError:
            return None
        finally:
            if entry in self.client.waiters:
                self.client.waiters.remove(entry)


def member_level(member):
    """0 None, 1 Delete Message, 2 Kick, 3 Ban, 4 Admin, 5 Command Creator (ver README)."""
    if str(member.id) in CREATOR_IDS:
        return 5
    p = member.guild_permissions
    return 4 if p.administrator else 3 if p.ban_members else 2 if p.kick_members else 1 if p.manage_messages else 0


async def enviar_avisos(env, avisos):
    """Avisos do check de chakra (modo desativado, desmaio) depois de um comando do CC."""
    await chakra_check.enviar_avisos(env.channel, avisos)


class CCBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True   # habilitar no Developer Portal (Privileged Gateway Intents)
        intents.members = True
        super().__init__(intents=intents)
        self._members_synced = False
        self._status_task = None
        self._seen = {}
        try:
            store = resolve_store(os.environ)
            self.commands_path = str(resolve_path(os.environ.get("COMMANDS_PATH") or "comandos.zip", BASE_DIR))
            memory_file = resolve_path(os.environ.get("MEMORY_STORE_FILE") or "vars.json", BASE_DIR)
        except ConfigError as e:
            sys.exit(f"CONFIGURAÇÃO INVÁLIDA: {e}")
        log.info("STORE=%s | COMMANDS_PATH=%s", store, self.commands_path)
        if DEV:
            log.warning("DEV=1: o bot avisa erros e funções não implementadas no canal. Em produção use DEV=0.")
        self.store_name = store
        self.convites_squad = None
        self.registry = load_commands(self.commands_path)
        self.locks = UserLocks()   # um lock por jogador; limpa sozinho os que ficaram parados
        self.waiters = []      # $awaitMessage: [(channel_id, user_id|'', future)]
        if store == "split":
            self.base = SplitStore(os.environ["SUPABASE_URL"].strip(), os.environ["SUPABASE_KEY"].strip())
        else:
            self.base = MemoryStore(str(memory_file))

    async def reload_registry(self):
        """Recarrega zip + arsenal permanente (usado na partida e após !importar)."""
        rows = await self.base.list_arsenal()
        self.registry = load_commands(self.commands_path, extra=[r["payload"] for r in rows])

    async def refresh_app_emojis(self):
        """Carrega os emojis do aplicativo (Developer Portal) para o $customemoji."""
        from ccpy import funcs
        try:
            emojis = await self.fetch_application_emojis()
            novos = {e.name.lower(): str(e) for e in emojis}
        except Exception as e:   # nunca derruba a partida do bot por causa de emoji
            log.warning("não consegui carregar os emojis do aplicativo: %s: %s", type(e).__name__, e)
            return
        funcs.APP_EMOJIS_DYN.clear()
        funcs.APP_EMOJIS_DYN.update(novos)
        log.info("%d emoji(s) do aplicativo carregados", len(novos))

    async def setup_hook(self):
        if hasattr(self.base, "connect"):
            await self.base.connect()
        await self.reload_registry()
        await self.refresh_app_emojis()
        batalha.restaurar(self)                 # lutas do Timer de Batalha voltam pausadas (.cache/batalhas.json)
        statusop.restaurar()                    # registros do botão Detalhes (!addhp/!subhp…) voltam do .cache/statusop.jsonl
        if self.store_name == "split":
            self.convites_squad = squad.ConvitesSquad(self.base.client)
            self.convites_squad.expirar.start()
        self._xp_flush = levels.iniciar_flush(self.base)     # grava o XP acumulado na memória, em lote
        log.info("%d comandos, %d libraries carregadas", len(self.registry.commands), len(self.registry.libs))

    async def run_command(self, cmd, env):
        """Devolve True se o comando rodou até o fim (usado para devolver o item de um $gastaritem)."""
        try:
            if env.gasto is None:
                import loja_uso
                try:
                    pede = loja_uso.exigencia(cmd) is not None
                except ValueError:
                    pede = True
                if pede:
                    await loja_uso.pedir_confirmacao(self, cmd, env)
                    return False
            store = ExecStore(self.base, uid=env.author_id, label=cmd.filename)
            res = await Run(env, store, self.registry.libs, cmd_key=cmd.filename, cmd_token=cmd.token).execute(cmd.nodes)
            if res.stop is not None:
                if res.stop.get("content") or res.stop.get("embed"):     # $cooldown/$argsCheck sem mensagem: só para
                    await env.deliver(res.stop)
            elif res.content or res.embed:
                spec = {"content": res.content, "embed": res.embed, "buttons": res.buttons, "files": res.files}
                if res.delete_in is not None:
                    spec["delete"] = f"{res.delete_in}s"
                spec["edits"] = [(f"{int(sec * 1000)}ms", text) for sec, text in res.edits]
                await env.deliver(spec)
            if res.delete_in is not None:       # $deleteIn também vale p/ o que foi enviado por $sendMessage
                for mid in res.sent:
                    asyncio.create_task(env._later(res.delete_in, env.delete_message(env.channel_id, mid)))
            if DEV and (res.unsupported or res.missing_libs):
                await env.channel.send(f"⚠️ [dev] `{cmd.filename}`: não implementado: {sorted(res.unsupported | res.missing_libs)}")
            await enviar_avisos(env, store.avisos)
            return res.stop is None
        except Exception:
            log.exception("erro no comando %s", cmd.filename)
            if DEV:
                await env.channel.send(f"⚠️ [dev] erro em `{cmd.filename}` (veja o log)")
            return False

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

    async def close(self):
        task = getattr(self, "_xp_flush", None)
        if task is not None:
            task.cancel()
            try:
                await levels.flush(self.base)            # não perde o XP que ainda só estava na memória
            except Exception:
                log.exception("não consegui gravar o XP pendente ao encerrar")
        if self.convites_squad is not None:
            self.convites_squad.expirar.cancel()
            self.convites_squad.cancelar_todos()
        if not self.is_closed():
            log.info("Encerrando: fechando a conexão com o Discord...")
        await super().close()
        log.info("✅ Desconectado do Discord")

    def emit_status(self):
        if not PAINEL:
            return
        lat = self.latency
        data = dict(ready=self.is_ready(), user=str(self.user), guilds=len(self.guilds),
                    members=sum(g.member_count or 0 for g in self.guilds),
                    ping=None if lat != lat else round(lat * 1000),
                    commands=len(self.registry.commands), libs=len(self.registry.libs), store=self.store_name)
        print("@@STATUS " + json.dumps(data, ensure_ascii=False), flush=True)

    async def _status_loop(self):
        while not self.is_closed():
            self.emit_status()
            await asyncio.sleep(5)

    async def announce_online(self):
        try:
            ch = self.get_channel(ANNOUNCE_CHANNEL_ID) or await self.fetch_channel(ANNOUNCE_CHANNEL_ID)
            v = await asyncio.to_thread(versao.versao)
            atualizou = await asyncio.to_thread(versao.mudou_desde_ultima, v["commit"])
            ver = f" · versão `{v['curto']}`" if v["curto"] else ""
            emb = discord.Embed(title="🟢 Bot online", colour=discord.Colour(0x57F287),
                                description=f"**{len(self.registry.commands)}** comandos carregados · store `{self.store_name}`{ver}\n"
                                            f"<t:{int(time.time())}:F>")
            await ch.send(embed=emb, view=versao.botao(v["commit"]) if atualizou else None)
            log.info("✅ Aviso de online enviado em #%s", getattr(ch, "name", ANNOUNCE_CHANNEL_ID))
        except Exception as e:
            log.warning("não consegui avisar no canal %s: %s (confira o ID e as permissões Ver Canal/Enviar Mensagens)",
                        ANNOUNCE_CHANNEL_ID, e)

    async def on_ready(self):
        if self._members_synced:      # on_ready dispara de novo em reconexões
            return
        self._members_synced = True
        log.info("✅ Online como %s (%d servidor(es))", self.user, len(self.guilds))
        self._status_task = asyncio.create_task(self._status_loop())
        await self.announce_online()
        for g in self.guilds:
            await self.remember(g.members)

    async def on_member_join(self, member):
        await self.remember([member])      # quem entra depois da partida já ganha o nome gravado

    async def on_message(self, message):
        if message.author.bot:
            return
        await batalha.atividade(self, message.author.id)     # desfaz a pausa de emergência de quem a fez (qualquer canal)
        if message.guild is None:
            return
        for w in list(self.waiters):            # resposta a um $awaitMessage em andamento (antes do lock do usuário)
            ch, uid, fut = w
            if ch == str(message.channel.id) and (not uid or uid == str(message.author.id)) and not fut.done():
                fut.set_result(message)
                return
        try:
            if await squad.responder(self.convites_squad, message):
                return
            if await natives.handle(self, message, member_level):   # !importar etc. (antes dos comandos do CC)
                return
        except Exception:
            log.exception("erro em comando nativo")
            return
        cmds, args = self.registry.match_word(message.content)
        if cmds:
            async with self.locks.setdefault(message.author.id, asyncio.Lock()):
                env = DiscordEnv(self, message.guild, message.channel, message.author, args, message.id, message.raw_mentions)
                env.trigger_message, env.trigger_id = message, message.id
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

    async def on_raw_reaction_add(self, payload):
        await batalha.atividade(self, payload.user_id)       # reagir também desfaz a pausa de emergência
        import quicktime                         # reações do !quicktime (só mensagens com sessão ativa)
        await quicktime.on_reaction(self, payload, True)

    async def on_raw_reaction_remove(self, payload):
        import quicktime
        await quicktime.on_reaction(self, payload, False)

    async def on_interaction(self, interaction):
        if (interaction.type == discord.InteractionType.modal_submit and interaction.guild is not None
                and interaction.data.get("custom_id", "").startswith("adapt:")):
            import adaptacao                     # formulários da Adaptação: pelo custom_id (valem depois de reiniciar)
            await adaptacao.on_modal(self, interaction)
            return
        if (interaction.type == discord.InteractionType.modal_submit and interaction.guild is not None
                and interaction.data.get("custom_id", "").startswith("batalha:")):
            await batalha.on_modal(self, interaction)        # formulários do Timer de Batalha (batalha.py)
            return
        if (interaction.type == discord.InteractionType.modal_submit and interaction.guild is not None
                and interaction.data.get("custom_id", "").startswith("quicktime:")):
            import quicktime                     # formulário do !quicktime (quicktime.py)
            await quicktime.on_modal(self, interaction)
            return
        if interaction.type != discord.InteractionType.component or interaction.guild is None:
            return
        cid = interaction.data.get("custom_id", "")
        if cid.startswith(versao.PREFIXO):       # botão "Novidades" do aviso de online (versao.py)
            await versao.on_component(interaction)
            return
        if raids.eh_raid(cid):                   # painel de raid (botões raid:<acao>:<id>); antes do registry.match_button
            async with self.locks.setdefault(interaction.user.id, asyncio.Lock()):
                await raids.on_component(self, interaction, member_level)
            return
        if cid.startswith("adapt:"):            # botões da tabela de adaptação (adaptacao.py)
            import adaptacao
            await adaptacao.on_component(self, interaction)
            return
        if cid.startswith("quicktime:"):        # botão "Preencher Quicktime" (quicktime.py)
            import quicktime
            await quicktime.on_component(self, interaction)
            return
        if cid.startswith(batalha.PREFIXO):     # botões do Timer de Batalha (batalha.py)
            await batalha.on_component(self, interaction)
            return
        if cid.startswith(statusop.PREFIXO):    # botão Detalhes de !addhp/!subhp/!sethp e afins (statusop.py)
            await statusop.on_component(self, interaction, member_level)
            return
        if cid.startswith("jokenpo:"):          # botões do !jokenpo (jokenpo.py); lock próprio por disputa
            import jokenpo
            await jokenpo.on_component(self, interaction)
            return
        if custom_embed.eh_custom(cid):          # botão "Vazio" (id "custom") e o painel do embed customizado
            # sem defer aqui: o painel responde por conta própria (mensagem privada / modal) dentro dos 3 s
            async with self.locks.setdefault(interaction.user.id, asyncio.Lock()):
                await custom_embed.on_component(self, interaction)
            return
        cmds = self.registry.match_button(cid)
        if not cmds:
            return
        # O Discord exige a 1ª resposta em 3 s: confirma já, antes de qualquer trabalho (imagem, banco, API).
        # Depois disso, DiscordEnv.deliver usa followup.send (vale por 15 min).
        try:
            await interaction.response.defer()
        except discord.NotFound:   # clique já expirado (bot reiniciando/lento)
            log.warning("interação expirada antes do defer: %s", cid)
            return
        async with self.locks.setdefault(interaction.user.id, asyncio.Lock()):
            msg_id = interaction.message.id if interaction.message else 0
            env = DiscordEnv(self, interaction.guild, interaction.channel, interaction.user, "", msg_id, [], cid, interaction)
            for cmd in cmds:
                if cmd.minperms and member_level(interaction.user) < cmd.minperms:
                    continue
                await self.run_command(cmd, env)


def _trava_instancia(token=""):
    """Impede DUAS cópias do bot com o MESMO token na mesma máquina, mesmo que estejam em pastas diferentes
    (ex.: 'O mais forte/Iro-main' e 'Iro-main-master'): as duas respondem a tudo e toda resposta sai em dobro.
    A trava vale enquanto o processo existir (se ele cair, solta sozinha)."""
    try:
        import fcntl
    except ImportError:        # Windows: sem trava (confira no Gerenciador de Tarefas se só há um python rodando o bot)
        return None
    import hashlib
    import tempfile
    nome = "iro_" + hashlib.sha1((token or str(Path(__file__).resolve().parent)).encode()).hexdigest()[:12] + ".lock"
    f = open(Path(tempfile.gettempdir()) / nome, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.seek(0)
        info = f.read().strip() or "?"
        sys.exit(f"Já existe outro bot com este token rodando nesta máquina ({info}). Feche-o antes de abrir outro "
                 f"(kill <PID>). Duas cópias fazem toda resposta sair em dobro.")
    f.seek(0)
    f.truncate()
    f.write(f"PID {os.getpid()}, pasta {Path(__file__).resolve().parent}")
    f.flush()
    return f


if __name__ == "__main__":
    token = os.environ.get("DISCORD_TOKEN", "").strip().strip('"').strip("'")
    if not token or token == "cole_o_token_aqui":
        sys.exit("DISCORD_TOKEN não encontrado. Preencha o arquivo .env (ao lado do bot.py).")
    _trava = _trava_instancia(token)   # manter a referência viva: é ela que segura a trava
    CCBot().run(token, log_handler=None)