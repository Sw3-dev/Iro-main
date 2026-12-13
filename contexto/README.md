# Contexto do projeto Iro

**Testes relatados** — Apenas no interpretador local. Nenhuma validação ao vivo no Discord.

## Ambientes

- Iro é um bot de Discord em Python (`discord.py`). O interpretador `ccpy` executa os comandos CC em JSON importados via `!importar`. Os dados ficam no Supabase.
- Rika é a cópia de testes. Usa `STORE=memory` e `BOT_PREFIX=r!` para evitar conflitos com o Iro.
- Manter branches e arquivos `.env` separados. Nunca incluir Rika no deploy do Iro. Nunca versionar o `.env`, que no Iro contém a chave do Supabase.

## Minions e combate (CC JSON)

- `!minion` e `!setminion` foram reformulados. A mensagem vazia de `!minion` foi corrigida. Imagens são aceitas somente por link. O suporte a anexos foi removido.
- `minions_0_limpeza.json` neutraliza os tokens antigos de `mnA01` a `mnA09`.
- `!addhp`, `!subhp`, `!sethp`, os comandos de chakra, `!setdef`, `!adddef` e `!subdef` aceitam porcentagens.
- O ramo de minion só é ativado com a palavra `minion`. Em `!subhp`, `semdefesa [%]` ignora parte da defesa.
- Em `!ajuda`, os comandos do jogador ficam em Combate e os de minion em Minions.

## Loja (`leth_shop.py`)

- A loja de Ryo usa o emoji RyoJ. O botão Trocar alterna entre as duas lojas.
- `!converter` converte 1 S-Ryo em 100 Ryo, somente nesse sentido.
- Estoques de 80 a 99 aparecem como ∞ e permanecem iguais após a compra.
- O uso da loja sincroniza o estoque com o Supabase. `!recarregarloja` força a leitura.
- `!inventario` agrupa itens por categoria e soma o preço de cada item multiplicado pela quantidade.
- `!addryo`, `!subryo` e `!setryo` são comandos CC de nível 3. O comando nativo `!ryo` foi removido. Ryo aparece no Status Secundário.
- A coluna `categoria` do Supabase determina a divisão inclusive para itens do arquivo. O bot preenche apenas valores vazios. Também lê `category`, `categoria_nome`, `secao`, `divisao`, `grupo` e `tipo`.

## XP

`!travarxp [on|off|ver]` (CC, nível 3) controla a trava global de ganho de XP por mensagem.

## Raids (`raids.py`)

- Substituem `!raidstart`, `!raiddmg`, `!raidheal`, `!raidrename`, `!raidset` e suas variantes com sufixo `2`. Storm e `comandos.zip` ficaram intactos.
- `!raid [#canal|id]` abre um formulário com nome, HP, escudos e imagem. O painel vai para `RAID_PANEL_CHANNEL_ID` e o anúncio `RAID START!` vai para o canal da raid.
- O painel oferece Dano, Cura, Editar (formulário preenchido), Quebrar escudo, Adicionar escudo e Encerrar. Só `!raidstatus` é público.
- Dano aceita o autor por menção ou ID e alimenta o ranking automático. O escudo bloqueia o dano do golpe.
- Embeds usam título em texto puro, linhas no formato `> [emoji] texto` e seções em `> **__Seção__**`.
- A tabela `raid_bosses` (`schema_raids.sql`, coluna `dano`) está incluída no backup e na restauração. Foram relatadas 123 verificações locais.

## Jokenpô (`jokenpo.py`)

- `!jokenpo @adversário`: disputa com botões. Só os dois jogam; o desafiante escolhe primeiro. Empate abre uma nova rodada. 60 s por escolha: quem atrasar perde e o outro ganha um golpe garantido (só dano).
- Cores: desafiante azul (`#000A6F`, GIFs AZUL), adversário vermelho (`#D20000`, GIFs BLACK FLASH). O resultado é um embed na cor de quem venceu.
- Se o desafiante vencer, ele recebe uma mensagem efêmera para escolher a postura (Pedra, Papel ou Tesoura). A escolha é gravada na variável de usuário `jogo`, lida pela arte ninja Toya. O valor padrão `0` fica no JSON da Toya, e o jokenpô nunca zera essa variável.
- `!jokenpo status [@jogador]` mostra a postura e o status de adaptação.
- Ficam por preencher no topo do arquivo: `COR_EMPATE` (amarela) e os links `IMAGEM_*` e `IMAGEM_POSTURA`.

## Sistema de Adaptação (`adaptacao.py` + `adaptacao_config.json`)

- **Um contador só:** a variável de usuário `adaptacao` (mesmo modelo do `Volts` do Goroton e da `peçonha` do Ouroboros), de 0 a 50. Os contadores por especialidade (`adapt_taijutsu`…), a lojinha, `adapt_efeitos` e os comandos de JC foram removidos.
- `!adaptação` (também `!adaptacao` e `!adapt`) mostra `Adaptação: X/50`, a tabela de preços (Taijutsu, Kenjutsu, Ninjutsu e Genjutsu × níveis 1 a 5 = 5, 10, 15, 20 e 25 pts) e as regras no rodapé. Os botões são **Adicionar** (formulário; aceita só inteiro maior que 0) e **Reset**. Só quem usou o comando aperta os botões.
- Cap: a soma para em 50 e avisa "Limite de 50 atingido" com o que foi cortado. 50 também é o máximo de gasto por batalha.
- Jokenpô: cada vitória do desafiante sorteia de 1 a 5 pontos, mostrados no resultado e na mensagem da postura. **O bot não grava esses pontos:** o jogador lança no botão Adicionar.
- **Ativar:** o botão abre o menu na mesma mensagem, com uma página por estilo. **Nível 1–5** ativa o efeito e desconta o preço; é recusado se faltar ponto, se já estiver ativo ou se passar de 50 gastos na batalha. ◀ ▶ trocam o estilo (dá a volta), 🔍 pesquisa sem diferenciar maiúsculas e acentos e aceita o começo do nome, e Voltar retorna ao painel. Os efeitos ativos ficam em `adaptacao_ativos` (lista JSON, ex.: `["Taijutsu:2"]`). No painel, o efeito aparece como `Bloqueado` até ser ativado; depois mostra o nome da técnica.
- O botão Reset e o `!rst` zeram `adaptacao` e `adaptacao_ativos` (`reset_status.SISTEMAS_ZERADOS`); o resto do reset não mudou.
- **Como editar:** em `adaptacao_config.json`, troque `"Efeito 1"` a `"Efeito 5"` de cada especialidade pelos nomes e ajuste `precos`, `limite`, `pontos_jokenpo`, `usuarios`/`cargos` (vazio = qualquer jogador) e `cor`/`thumbnail`/`imagem`.
- Testes: `tests/test_adaptacao.py` e `tests/test_jokenpo.py`.

## Pendências e propostas

- Identificar qual coluna ou tabela o site consulta para a categoria da loja.
- Duas propostas aguardam aprovação. Uma prevê atualização periódica da loja em segundo plano. A outra permite que o Supabase defina nome e valor dos itens do arquivo.

## Entregas relatadas

Patches completos de loja, minions e Supabase já entregues. Pacotes mais recentes informados para raids e loja, respectivamente, `Iro-raids4.zip` e `Iro-loja-categorias.zip`.
