"""Valida o roteamento dos convites do Discord sem chamar o Supabase."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import discord
except ImportError:
    # Os testes também rodam sem as dependências de produção instaladas.
    def loop(**kwargs):
        return lambda funcao: funcao

    def get(itens, *, id):
        return next((item for item in itens if item.id == id), None)

    mencoes = lambda **kwargs: SimpleNamespace(**kwargs)
    mencoes.none = lambda: mencoes(users=False)
    discord = SimpleNamespace(
        AllowedMentions=mencoes,
        utils=SimpleNamespace(get=get, escape_markdown=lambda valor: valor),
        Object=lambda *, id: SimpleNamespace(id=id),
    )
    sys.modules["discord"] = discord
    sys.modules["discord.ext"] = SimpleNamespace(tasks=SimpleNamespace(loop=loop))

import squad
from squad import ConvitesSquad, responder
from unittest.mock import MagicMock


async def main():
    autor = SimpleNamespace(id=11, name="kkfeijo", bot=False)
    pessoa = SimpleNamespace(id=22, name="convidada", mention="<@22>", bot=False)
    bot = SimpleNamespace(id=33, mention="<@33>", bot=True)
    enviar = AsyncMock()
    msg = SimpleNamespace(author=autor, guild=SimpleNamespace(id=44),
                          channel=SimpleNamespace(send=enviar), mentions=[pessoa])
    executar = AsyncMock()
    servico = SimpleNamespace(executar=executar, agendar_expiracao=MagicMock(),
                              cancelar_expiracao=MagicMock())

    msg.content = "!outro"
    assert not await responder(servico, msg)
    executar.assert_not_called()

    msg.content = "!squad <@!22>"
    executar.return_value = {"status": "enviado", "equipe": "Time 14"}
    assert await responder(servico, msg)
    executar.assert_awaited_once_with("enviar", p_servidor="44", p_autor="11", p_destino="22")
    assert "<@22>, kkfeijo" in enviar.call_args.args[0]
    assert enviar.call_args.kwargs["allowed_mentions"].users == [pessoa]
    assert "15 segundos" in enviar.call_args.args[0]
    chave, aviso = servico.agendar_expiracao.call_args.args
    assert chave == ("44", "22", "11")
    await aviso()
    assert "expirou" in enviar.call_args.args[0]
    assert enviar.call_args.kwargs["allowed_mentions"].users is False

    executar.reset_mock()
    for destino in [autor, bot]:
        msg.content = f"!squad <@{destino.id}>"
        msg.mentions = [destino]
        assert await responder(servico, msg)
    executar.assert_not_called()

    msg.author = pessoa
    for comando in ["!acc", "!accept"]:
        executar.reset_mock()
        msg.content = comando
        executar.return_value = {"status": "aceito", "equipe": "Time 14"}
        assert await responder(servico, msg)
        executar.assert_awaited_once_with("aceitar", p_servidor="44", p_autor="22", p_destino=None)
        assert "Time 14" in enviar.call_args.args[0]
        servico.cancelar_expiracao.assert_called_with("44", "22")

    executar.reset_mock()
    msg.content = "!reject"
    executar.return_value = {"status": "recusado", "convidou": "11"}
    assert await responder(servico, msg)
    executar.assert_awaited_once_with("recusar", p_servidor="44", p_autor="22", p_destino=None)
    assert enviar.call_args.kwargs["allowed_mentions"].users[0].id == 11

    msg.content = "!acc"
    executar.return_value = {"status": "expirado"}
    assert await responder(servico, msg)
    assert "expirou" in enviar.call_args.args[0]

    executar_rpc = AsyncMock(return_value=SimpleNamespace(data={"status": "ok"}))
    def rpc(nome, parametros):
        assert nome == "iro_squad_convite"
        assert parametros == {"p_acao": "expirar"}
        return SimpleNamespace(execute=executar_rpc)

    convites = ConvitesSquad(SimpleNamespace(rpc=rpc))
    assert await convites.executar("expirar") == {"status": "ok"}

    # Timer: sem resposta, expira e avisa; respondido, é cancelado sem avisar.
    squad.VALIDADE = 0.01
    avisos = []
    async def avisar():
        avisos.append(1)
    convites.agendar_expiracao(("44", "22", "11"), avisar)
    await asyncio.sleep(0.05)
    assert avisos == [1] and not convites.timers
    convites.agendar_expiracao(("44", "22", "11"), avisar)
    convites.cancelar_expiracao("44", "22")
    await asyncio.sleep(0.05)
    assert avisos == [1] and not convites.timers
    # Reenviar o mesmo convite substitui o timer anterior (um aviso só).
    convites.agendar_expiracao(("44", "22", "11"), avisar)
    convites.agendar_expiracao(("44", "22", "11"), avisar)
    await asyncio.sleep(0.05)
    assert avisos == [1, 1]


if __name__ == "__main__":
    asyncio.run(main())
    print("PASS convites de squad")
