"""Convites de squad do Discord, persistidos no Supabase da loja."""

import asyncio
import logging
import re

import discord
from discord.ext import tasks

log = logging.getLogger(__name__)
VALIDADE = 15  # segundos para aceitar ou recusar; igual ao interval "validade" do SQL
COMANDOS = {"!squad": "enviar", "!accept": "aceitar", "!acc": "aceitar", "!reject": "recusar"}


class ConvitesSquad:
    def __init__(self, cliente):
        self.cliente = cliente
        self.timers = {}  # (servidor, convidado, convidou) -> task que avisa a expiração

    def agendar_expiracao(self, chave, aviso):
        """Depois de VALIDADE segundos sem resposta, marca o convite como expirado e chama aviso()."""
        antigo = self.timers.pop(chave, None)
        if antigo is not None:
            antigo.cancel()

        async def esperar():
            await asyncio.sleep(VALIDADE)
            if self.timers.get(chave) is asyncio.current_task():
                del self.timers[chave]
            try:
                await self.executar("expirar")
            except Exception as erro:
                log.warning("Erro ao expirar convite de squad (%s)", type(erro).__name__)
            try:
                await aviso()
            except Exception as erro:
                log.warning("Erro ao avisar expiração de squad (%s)", type(erro).__name__)

        self.timers[chave] = asyncio.create_task(esperar())

    def cancelar_expiracao(self, servidor, convidado):
        for chave in [c for c in self.timers if c[:2] == (servidor, convidado)]:
            self.timers.pop(chave).cancel()

    def cancelar_todos(self):
        for task in self.timers.values():
            task.cancel()
        self.timers.clear()

    async def executar(self, acao, **parametros):
        resposta = await self.cliente.rpc(
            "iro_squad_convite", {"p_acao": acao, **parametros}
        ).execute()
        return resposta.data

    @tasks.loop(seconds=30)
    async def expirar(self):
        try:
            await self.executar("expirar")
        except Exception as erro:
            log.warning("Erro ao expirar convites de squad (%s)", type(erro).__name__)


async def responder(convites, mensagem):
    partes = mensagem.content.split()
    if not partes or partes[0].lower() not in COMANDOS:
        return False

    acao = COMANDOS[partes[0].lower()]
    mencao = discord.AllowedMentions.none()

    async def enviar(texto, usuario=None):
        restricao = mencao if usuario is None else discord.AllowedMentions(
            everyone=False, roles=False, users=[usuario], replied_user=False
        )
        await mensagem.channel.send(texto, allowed_mentions=restricao)

    destino = None
    if acao == "enviar":
        id_marcado = re.fullmatch(r"<@!?(\d+)>", partes[1]) if len(partes) == 2 else None
        if id_marcado:
            destino = discord.utils.get(mensagem.mentions, id=int(id_marcado[1]))
        if destino is None:
            await enviar("Use `!squad @pessoa` e marque um membro do servidor.")
            return True
        if destino.id == mensagem.author.id or destino.bot:
            await enviar("Marque outra pessoa do servidor. Bots não podem entrar no squad.")
            return True
    elif len(partes) != 1:
        await enviar("Use `!acc` para aceitar ou `!reject` para recusar.")
        return True

    if convites is None:
        await enviar("Convites de squad precisam da conexão com o Supabase da loja.")
        return True

    try:
        resultado = await convites.executar(
            acao,
            p_servidor=str(mensagem.guild.id),
            p_autor=str(mensagem.author.id),
            p_destino=str(destino.id) if destino else None,
        )
    except Exception as erro:
        log.warning("Erro no comando de squad (%s)", type(erro).__name__)
        await enviar("Não consegui consultar os convites de squad. Tente novamente.")
        return True

    status = resultado["status"]
    if acao in ("aceitar", "recusar") and status in ("aceito", "recusado"):
        convites.cancelar_expiracao(str(mensagem.guild.id), str(mensagem.author.id))
    equipe = discord.utils.escape_markdown(resultado.get("equipe") or "")
    if status == "enviado":
        autor = discord.utils.escape_markdown(mensagem.author.name)
        await enviar(
            f"{destino.mention}, {autor} te convidou para o squad **{equipe}**. "
            f"Responda `!accept` (ou `!acc`) para entrar ou `!reject` para recusar. "
            f"Você tem **{VALIDADE} segundos**.",
            destino,
        )

        async def avisar_expiracao():
            await enviar(f"⏱️ {destino.mention}, o convite de squad de {autor} expirou "
                         f"({VALIDADE}s sem resposta).")

        convites.agendar_expiracao(
            (str(mensagem.guild.id), str(destino.id), str(mensagem.author.id)), avisar_expiracao
        )
    elif status == "destino_sem_conta":
        await enviar(f"{destino.mention}, entre no site da loja com seu Discord primeiro.", destino)
    elif status == "recusado":
        convidou = resultado.get("convidou")
        if convidou:
            usuario = discord.Object(id=int(convidou))
            nome = discord.utils.escape_markdown(mensagem.author.name)
            await enviar(f"<@{usuario.id}>, {nome} recusou seu convite de squad.", usuario)
        else:
            await enviar("Convite recusado.")
    else:
        respostas = {
            "aceito": f"Você entrou no squad **{equipe}**.",
            "cheio": f"O squad **{equipe}** está cheio (limite de {resultado.get('limite')}).",
            "ja_tem_equipe": f"A pessoa já está no squad **{equipe}**." if destino else
                             f"Você já está no squad **{equipe}**.",
            "autor_sem_conta": "Entre no site da loja com seu Discord primeiro.",
            "mesma_pessoa": "Você não pode convidar a si mesmo.",
            "sem_convite": "Você não tem convite de squad pendente neste servidor.",
            "expirado": "Seu convite de squad expirou. Peça um novo convite.",
            "equipe_mudou": "O squad ou a participação de quem convidou mudou. Peça um novo convite.",
        }
        await enviar(respostas.get(status, "Não consegui concluir a operação de squad."))
    return True
