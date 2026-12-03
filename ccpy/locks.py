"""Um asyncio.Lock por jogador, sem crescer para sempre.

O bot guarda um lock por usuário (bot.locks.setdefault(uid, asyncio.Lock())) para que dois comandos do mesmo jogador não
rodem ao mesmo tempo (saldo, XP). Antes era um dict comum: cada pessoa que escrevia uma vez ficava na memória até reiniciar.

UserLocks é um dict que, quando passa de LIMITE entradas, descarta os locks que NÃO estão em uso. É seguro:
  - lock em uso (travado, com ou sem fila esperando) nunca é descartado;
  - quem pega o lock com setdefault() e faz `async with` logo em seguida não tem nenhum await no meio, então ninguém
    segura uma referência a um lock já descartado.
"""
import asyncio

LIMITE = 2000


class UserLocks(dict):
    def __init__(self, limite=LIMITE):
        super().__init__()
        self.limite = limite

    def setdefault(self, key, default=None):
        if key not in self and len(self) >= self.limite:
            self.limpar()
        return super().setdefault(key, default if default is not None else asyncio.Lock())

    def limpar(self):
        """Remove os locks livres. Retorna quantos saíram."""
        livres = [k for k, v in self.items() if not v.locked()]
        for k in livres:
            del self[k]
        return len(livres)
