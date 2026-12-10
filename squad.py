"""Convites de squad do Discord, persistidos no Supabase da loja."""

import logging
import re

import discord
from discord.ext import tasks

log = logging.getLogger(__name__)
COMANDOS = {"!squad": "enviar", "!accept": "aceitar", "!acc": "aceitar", "!reject": "recusar"}


class ConvitesSquad:
    def __init__(self, cliente):
        self.cliente = cliente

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
    equipe = discord.utils.escape_markdown(resultado.get("equipe") or "")
    if status == "enviado":
        autor = discord.utils.escape_markdown(mensagem.author.name)
        await enviar(
            f"{destino.mention}, {autor} te convidou para o squad **{equipe}**. "
            "Responda `!accept` (ou `!acc`) para entrar ou `!reject` para recusar.",
            destino,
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
