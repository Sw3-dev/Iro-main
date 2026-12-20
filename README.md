# ccpy — interpretador dos comandos do CC bot em Python

Executa os JSONs exportados do CC (`comandos.zip`) sem alterar os comandos. Persistência: `STORE=split` (Supabase, produção) ou `STORE=memory` (arquivo local, só para testes; exige `ALLOW_MEMORY=1`). **`STORE` é obrigatório**: sem ele, ou com `memory` sem `ALLOW_MEMORY=1`, o bot se recusa a subir (evita gravar em arquivo achando que está no banco).

## Rodar
Atalho (Linux): `bash iniciar.sh` — cria o venv, instala as dependências e liga o bot. No VS Code: abra esta pasta, aperte F5.

1. `pip install -r requirements.txt`
2. No Supabase (SQL Editor): rodar `schema.sql` (arsenal) e o `schema_v3.sql` **até a parte 6** (as tabelas `player_status`, `player_vars`, `channel_vars`, `server_vars`, `message_vars` e a função de merge; a parte 7 só migra o antigo `cc_vars`). Use a **service_role key** em `SUPABASE_KEY`.
3. Copiar `.env.example` para `.env` e preencher (o `.env` está no `.gitignore`; nunca o envie ao GitHub). Obrigatórios: `DISCORD_TOKEN`, `STORE=split`, `SUPABASE_URL`, `SUPABASE_KEY`. Em produção: `DEV=0`, `XP_GUILD_IDS` e `COMMAND_CREATOR_IDS` preenchidos. Opcionais: `ANNOUNCE_CHANNEL_ID` (aviso de bot online; vazio = sem aviso) e as `LETH_SHOP_*` da loja (ver comentários no `.env.example`). Habilitar **Message Content** e **Server Members** intents no Developer Portal.
4. `python bot.py`

**Hospedagem (Linux com systemd):** `bash tools/instalar_servico.sh` instala o serviço `iro` (sobe com o servidor, reinicia sozinho se cair, logs em `journalctl -u iro -f`). O bot roda com o seu usuário, nunca como root; use `bash tools/instalar_servico.sh simular` para só ver o arquivo do serviço. O backup e o keepalive usam cron: `bash tools/instalar_backup.sh` e `bash tools/instalar_keepalive.sh`.

## Ferramentas
- `python tests/test_parity.py` — testes com Gravidade, Status (+ library statusbase) e Reset Status.
- `python tests/test_arsenal.py` — testes do arsenal permanente e do `!importar`.
- `python tests/test_loader.py` — testes do loader (dedupe de triggers, caminho inexistente), da troca global de emoji (`trocar_emojis`) e do `$customemoji` com emoji do aplicativo.
- `python tests/test_levels.py` — testes do sistema de níveis/XP.
- `python tests/test_config.py` — testes da validação do `.env` (`STORE` obrigatório, caminhos relativos à pasta do `bot.py`, IDs).
- `python tests/test_splitstore.py` — testes do armazenamento no Supabase (`SplitStore`) com um banco falso.
- `python tests/test_levelup_store.py` — testes do embed de level up nas tabelas `levelup_config` / `levelup_slots` (Supabase falso, aviso à staff se a gravação falhar).
- `python tests/test_racas.py` — confere o Reset Status contra a tabela de raças (`ccpy/racas.py`).
- `python tests/test_combate.py` — testes do combate e do limit break.
- `python tests/test_loja_rollback.py` — testes de falha no meio da compra da loja (nada cobrado em dobro, estoque devolvido).
- `python tests/test_locks.py` — testes do `UserLocks` (um lock por jogador, sem crescer sem limite).
- `python tools/coverage.py comandos.zip` — quantos comandos já rodam por completo e o que falta.
- `python tools/keepalive.py` — 1 requisição ao Supabase (agendar semanalmente: free pausa após 7 dias sem uso).

## Estrutura
`ccpy/parser.py` (texto + `$func[args]` + blocos `$if`), `ccpy/runtime.py` (execução), `ccpy/funcs.py` (funções `$`),
`ccpy/store.py` (ExecStore: 1 leitura por escopo e 1 escrita em lote por execução) e `ccpy/splitstore.py` (backend Supabase: status em colunas, resto em jsonb; mapa `STATUS_COLS`), `ccpy/loader.py` (JSON/ZIP + triggers), `ccpy/config.py` (validação do `.env`: `STORE`, caminhos e IDs), `bot.py` (discord.py).

## Decisões
- Ignorados: Gemini, comandos de teste, comandos em branco, comandos desativados (`status:false`). `channeli`/`rolei` são ignorados.
- `minperms`: 0 None, 1 Delete Message (manage_messages), 2 Kick, 3 Ban, 4 Admin; 5 Command Creator = ids em `COMMAND_CREATOR_IDS`. Hierárquico (nível maior passa nos menores).
- **Emoji do aplicativo (Developer Portal), troca global e sem exclusões**, feita ao carregar os comandos; o `comandos.zip` não é alterado:
  - `TROCAS` em `ccpy/loader.py`: troca `:nome:` e o emoji unicode equivalente (HP, Chakra, Substituições, Modo 1 e 2) pelo markdown do emoji do aplicativo (`<:nome:id>` ou `<a:nome:id>`). Preserva os colchetes (`[:heart:]` vira `[<:health:...>]`) e descarta o U+FE0F invisível. É idempotente. Vale para o `code` de todos os comandos, inclusive os do arsenal.
  - `APP_EMOJIS` em `ccpy/funcs.py`: o `$customemoji[nome]` não acha emoji do aplicativo em `guild.emojis` (devolveria vazio), então o nome usado nos comandos (`Ryo`, `SRyo`, `SToken`; a caixa não importa) é mapeado para o markdown. Nome que não está na tabela segue a busca antiga nos emoji do servidor.
  - Para trocar ou acrescentar um emoji: uma linha em `TROCAS` (e em `_UNICODE`, se também existir como caractere unicode) ou em `APP_EMOJIS`. Os IDs pertencem ao aplicativo atual do Developer Portal: se o bot mudar de aplicativo, atualize as duas tabelas, senão o Discord mostra o texto cru.

## Configuração de produção
- `STORE=split` explícito. Sem `STORE` (ou `memory` sem `ALLOW_MEMORY=1`) o bot não sobe e diz o motivo (`ccpy/config.py`).
- `COMMANDS_PATH` e `MEMORY_STORE_FILE` relativos são resolvidos pela **pasta do `bot.py`**, não pelo diretório de execução (funciona com systemd sem `WorkingDirectory`).
- `ANNOUNCE_CHANNEL_ID` vem do `.env` (vazio desliga o aviso de online).
- Loja: `LETH_SHOP_RECEIPT_CHANNELS` (fallback de comprovante), `LETH_STOCK_CHANNELS` (aviso de esgotado), `LETH_SHOP_PLAYER_CATEGORY` (categoria onde o bot cria o canal de comprovantes de cada jogador).
- `.env` vence variáveis do ambiente (`load_dotenv(override=True)`).

## A validar contra o CC (suposições)
`$roundTenth` devolve string com zeros (`1.10`) · `==` é igualdade de texto e `>`/`>=` só numérico (texto => falso) ·
variável inexistente => `undefined` · `$initVar[user;..]` vale para o autor · `$stop` descarta o embed já montado ·
`$username` = username (não apelido) · `$setuservar` solto (sem `[]`) é ignorado · triggers duplicados (`!ki`, botão `água`) rodam todos.

## Arsenal permanente — `!importar` (`ccpy/arsenal.py`, `natives.py`)
Fluxo: o command maker cria o golpe e manda o `.json` (formato exportado do CC) para o dono; o dono avalia e, se aprovar, envia
`!importar comando` **com o arquivo anexado**. O bot valida, guarda e ativa o comando na hora (sem reiniciar).
- **Onde fica:** na tabela `cc_arsenal` do Supabase (rode o `schema.sql` de novo), não dentro do `comandos.zip`: muitas hospedagens
  apagam os arquivos locais a cada reinício. O zip original continua intocado; ao iniciar, o bot carrega zip + arsenal.
  Se um comando importado tiver o mesmo `token` de um do zip, ele **substitui** o do zip; importar o mesmo token de novo atualiza o golpe.
- **Quem pode:** o dono do servidor e quem estiver em `COMMAND_CREATOR_IDS`. Command makers comuns não conseguem importar.
- **Comandos:** `!importar comando` (+ .json) · `!importar validar` (+ .json; só confere, não salva) · `!importar listar` ·
  `!importar remover <token>` · `!importar exportar` (devolve um `comandos-arsenal.zip` de backup, no mesmo formato do CC).
- **Validação antes de salvar:** JSON válido (até 512 KB e 25 comandos por arquivo), `code`, `ttype` (word/button/library), gatilho
  (`tword`) e token válidos; rejeita comandos desativados, de teste/Gemini e o gatilho reservado `!importar`,
  para nenhum golpe sequestrar o comando de administração. Só avisa (não bloqueia): funções `$` ainda não implementadas, library inexistente
  e gatilho já usado por outro comando.
- O arquivo é interpretado pelo `ccpy`, nunca executado como Python.

## Check automático de chakra (`ccpy/chakra_check.py`)
Roda no `ExecStore.flush()` de **todo** comando que altera `chakra`/`chakraextra` (gasto, ataque, `!status`...), só em memória, só em quem já foi carregado na execução: **sem leitura nova e sem requisição extra** ao Supabase (as correções entram no mesmo `upsert_many`).
- Limites sobre o **máximo verdadeiro** (`CHmaximo`: nível + Limit Break + raça), não sobre `chakramáximo`/`metadechakramax` (base, antes dos buffs).
- `chakra + chakraextra <= 1/2` → modo 2 desativado e buffs devolvidos (contra-variáveis); `<= 1/4` → modo 1 também.
- **Modo definitivo** (`modo3`/`modoG`): ignora o 1/2 e só desativa, tudo junto, em 1/4. **Sábio Divino** (`sabiodivino=1`) nunca desativa por chakra.
- `<= 0` → aviso de desmaio **uma única vez** (flag `desmaiochakra`; só o `!resetstatus` rearma). O aviso sai depois do comando e nunca o impede. Os avisos saem como mensagem curta no canal (`bot.enviar_avisos`).
- O bloco "mantimento de modo por chakra" do `!status` (token `GCEzD`) é removido em memória ao carregar (`loader.sem_manutencao_de_modo`); o `comandos.zip` não muda. Teste: `tests/test_chakra_check.py`.

## Minions (`comandos_minions/`)
Quatro `.json` (rode antes `minions_0_limpeza.json`: neutraliza os tokens `mnA01..mnA09` da 1ª versão, que rodavam em dobro com os comandos antigos) no formato do CC, enviados com `!importar comando` **nesta ordem**: `minions_0_limpeza.json`, `minions_1_libs.json`, `minions_2_comandos.json` e `minions_3_jogador_pct.json` (esse último são os comandos ANTIGOS `!addhp !subhp !sethp !addchakra !subchakra !setchakra !setdef`, mesmos tokens, com `%` e o ramo de minion; mantêm minperms e comportamento). Os tokens `Q30om` e `9cKPD` substituem o `!minion` e o `!setminion` anteriores. Gerados por `tools/gerar_minions.py` (edite lá e gere de novo).
- **Ativos:** 6 slots, `!minion` mostra 1 por página (botões Anterior/Procurar/Próximo; o clique é só de quem abriu). **Guardados:** sem limite, na variável de usuário `minions_salvos` (objeto JSON); `!minionsalvo`, `!trocaminion`, `!setminion <slot> salvo <nome>` (cópia: o guardado nunca muda).
- **Raças:** `ccpy`-independente, tabela na library `mn_raca` (as do `!rs` + Inuzuka, Izunu, Tenro). Roll e Dano Extra vêm da raça.
- **Atributos:** `!add|sub|set` + `hp|chakra|def` para jogador e minion. Em **add/sub** a `%` exige a referência logo depois: `atual` (do valor atual: `HP`/`Chakra`, `minionhp<n>`/`minion_ch<n>`) ou `max`/`maximo`/`máximo` (do máximo: `HPmaximo`/`CHmaximo`, `minionhpmax<n>`/`minion_chmax<n>`); sem a palavra o comando recusa. No **set**, `%` é do máximo. Ex.: `!subhp 10% atual`, `!subhp 15% max semdefesa 50%`. `!nodef` + library `nodef` para os ataques.
- **Imagens:** só por link (`!setminion 1 imagem https://...`).
- Testes: `python tests/test_minions.py`.

## Níveis/XP
XP por mensagem, níveis 0–100 (sem teto para quem quebrou o Unlimited), faixas de HP/Chakra e boost. Lógica em `ccpy/levels.py`; comandos e embeds em `natives.py`.
- **Curva:** sair do nível L custa `(L+1) × 1000` XP; do nível 100 em diante (Ponto Ilimitado) custa `10 × L × L`. Acima de 100, a cada 10 níveis (110, 120…) o HP e o Chakra **base** ganham +1000 (entram no `!rs`).
- **Canais sem XP:** canais fora de categoria, `CATEGORIAS_SEM_XP` e `CANAIS_SEM_XP` (em `ccpy/levels.py`).
- **Supabase:** o estado do jogador fica em cache na memória; o XP de mensagem é gravado em lote a cada `FLUSH_S` (60 s), na hora ao subir de nível e ao desligar o bot. O `xp` mudado por fora (o site dá XP por cupom, lootbox, missão e ajuste da staff) é somado antes de cada gravação e no `!level`. Já `xpboost`/`quebroulimite3` mudados por fora ainda exigem reiniciar o bot (ou 30 min).
- **Migração (uma vez, junto com este deploy):** `python3 tools/migrar_xp_curva.py` (ensaio) e `--aplicar`. Mantém nível e % da barra de cada jogador.
- **Jogador:** `!level` / `!nivel` / `!nível` / `!rank` (cartão de nível; botão "Mostrar mais" abre limite atual, HP/Chakra base, próxima faixa e boost) · `!top` / `!leaderboard` (ranking).
- **Staff** (cargos em `CARGO_AUTORIZADOS` ou `COMMAND_CREATOR_IDS`): `!setlevel`, `!addlevel`, `!sublevel`, `!setxp`, `!addxp`, `!subxp`, `!resetxp`, `!xpboost`.
- **Variáveis:** usuário `xp` (total), `nivel`, `xpboost` (1–100 %), `xpboost_ate` (fim do boost, epoch em s; 0 = sem prazo); servidor `xpboost` e `xpboost_ate` (valem para todos).
- **Boosts (somam entre si):** jogador (`!xpboost @jogador 50 [2h]`), servidor (`!xpboost @everyone 25 [3h]`), cargo (`BOOST_CARGOS` em `ccpy/levels.py`: +80% para o cargo `1134285403021643836`) e tamanho da mensagem (+10% a cada 500 caracteres). A duração é opcional (`30m`, `2h`, `7d`, `1d12h`); sem ela o boost fica até ser removido. Boost vencido deixa de valer sozinho. `!xpboost lista` (`xpboost_lista.py`) abre a lista com botões para editar ou remover.
- **Config:** `XP_MIN`/`XP_MAX` (XP base: sorteio de 50 até X = nº de caracteres, X entre 50 e 250), `BOOST_CARGOS` (cargo → % de boost; +80% para o cargo `1134285403021643836`, soma com os outros boosts), `COOLDOWN_S` (60 s); `XP_GUILD_IDS` no `.env` (ids separados por vírgula; vazio = todos os servidores).
- Os cargos de nível usados em `$hasRole` vêm da faixa do XP (não mais só do cargo do Discord).

## !cargo
Cargos **próprios** do bot (variáveis `cargo_<nome>`), mapeados aos IDs antigos do Discord para `$hasRole`.
- **Subcomandos:** `!cargo dar @usuario <cargo> [cargo...]` · `!cargo tirar @usuario <cargo> [cargo...]` · `!cargo ver @usuario` · `!cargo listar`.
  Grupo `especialismos` = Taijutsu + Genjutsu + Ninjutsu + Kenjutsu.
- **Quem pode:** quem tiver cargo em `CARGO_AUTORIZADOS` (Command Makers, Testers, Donos) ou ID em `COMMAND_CREATOR_IDS`.
- **`ACEITAR_CARGO_DO_DISCORD`:** `True` = na transição, quem ainda tem o cargo no Discord também passa; `False` = só o cargo do bot.

## Segurança
- `.env`, `venv/` e `vars.json*` estão no `.gitignore`. Se um token vazar, gere outro no Developer Portal (Bot → Reset Token) e, no Supabase, rotacione a `service_role` key.
- Requer Python 3.12+.
## Loja de Ryo, estoque infinito e sincronização com o Supabase
- Rode `schema_loja_ryo.sql` uma vez (colunas `moeda` e `categoria` em `leth_shop_stock`).
- `!shop` (ou `!loja`) tem o botão **Trocar** (loja de S-Ryo/S-Token ⇄ Loja de Ryo). As duas lojas usam o mesmo visual de cartão por item (`LOJAS[n]["por_pagina"]`: 8 na de S-Ryo, 5 na de Ryo). Itens da Loja de Ryo = linhas com `moeda = 'ryo'`, `valor` em Ryo e seções pela `categoria` (ex.: `🗡️ Armas`).
- Item novo inserido no Supabase aparece sozinho na próxima abertura da loja; `!recarregarloja` (staff) força a leitura.
- Estoque de 80 a 99 = infinito (∞): não baixa na compra.
- `!converter <S-Ryo|tudo>`: 1 S-Ryo = 100 Ryo, só nesse sentido. staff: `!addryo/!subryo/!setryo`.
- **Categorias:** a coluna `categoria` do Supabase manda na divisão do item (também para itens do `leth_stock.py`). Coluna vazia é preenchida pelo bot, 1x por execução, com a categoria do arquivo (ex.: `🥋 Estilos Espada`); o que já estiver preenchido nunca é sobrescrito. Se o site gravar a categoria em outra coluna (`category`, `categoria_nome`, `secao`, `divisao`, `grupo` ou `tipo`), o bot também lê dela.
- `!inventario` agrupa por categoria da loja, mostra o valor dos itens e a **carteira** (S-Ryo, S-Token, Ryo). O menu embaixo filtra por loja sem reler o Supabase.
- Emoji do Ryo: `RyoJ` por padrão; `!inventario mudarmoeda [ryoj|ryo]` troca para o jogador (variável de usuário `emoji_ryo`, guardada em cache na memória do bot para não reler o Supabase). Nos comandos do CC, `$customemoji[RyoJ]` também segue a escolha de quem usou o comando (ex.: Status Secundário do `!status`). Tabela única: `EMOJI_RYO` em `ccpy/funcs.py`.
- Testes: `python3 tests/test_loja_ryo.py`.

## Recompensas de evento (`recompensas.py`, `schema_recompensas.sql`)
- Rode `schema_recompensas.sql` no Supabase (tabelas `recompensas` e `recompensas_recebidas`). `tools/backup.py` já inclui as duas. Triggers: `!recompensar`, `!recompensa`, `!recompensas`. **Só staff.** Ajuda: `!ajuda recompensar`.
- `!recompensar imediato @p1 @p2 …` → botão **Preencher formulário** (S-Token, S-Ryo, XP, Ryo; padrão 0; aceita `1.500` e `2k`) → todos os marcados (até 50) recebem na hora.
- `!recompensar programar` → formulário com **Nome do evento** + os 4 valores; guarda com **ID automático 001-999** (menor livre; o ID de uma recompensa apagada volta a ficar livre).
- `!recompensar lista` · `ver <id>` · `editar <id>` · `remover <id>` (confirmação; apaga também o histórico).
- `!recompensar <id> @p1 @p2 …` aplica a programada. É reutilizável, mas **quem já recebeu aquela recompensa é pulado** (tabela `recompensas_recebidas`).
- S-Token/S-Ryo/Ryo vão numa única escrita por jogador; o XP vem depois (`levels.add_xp`, ajusta nível e HP/Chakra). Se o XP falhar com as moedas já pagas, o embed avisa para não repetir. Com S-Ryo/S-Token, o dono da auditoria recebe DM (como nos eventos de moeda).

## Reputação (`reputacao.py`)
- `!reputação @jogador [set|add|sub] <pontos>` (sem modo = `set`; `add`/`sub` ficam limitados a -25..25) ou `!reputação @jogador <título>` (também `!reputacao` e os antigos `!align`, `!alignment`, `!ally`): só **Administrador** do Discord (ou Command Creator). Substitui o `!align` do CC (token DEKXS).
- Reputação = pontos de **-25 a 25** em `alignment`; o título (`alignmenttitulo`) sai da faixa: Perfeito 25 · Honrado 20–24 · Aliado 15–19 · Simpático 10–14 · Levemente Positivo 5–9 · Neutro 0–4 · Levemente Negativo -1 a -5 · Suspeito -6 a -10 · Hostil -11 a -15 · Perigoso -16 a -20 · Inimigo Declarado -21 a -24 · **Irredimível -25**. Tabela única: `FAIXAS`.
- Escolher pelo título põe os pontos no início da faixa (Honrado 20, Suspeito -6); se já estiverem nela, ficam. Pontos e título são gravados sempre juntos (1 leitura e 1 escrita por uso).
- Por que mudou: o `!align` só recalculava o título em alguns caminhos (nunca no `set`/`+N` em outro jogador), então título e número divergiam. O `comandos_corrigidos/Status Secundário-25JCo.json` só lê o título e os pontos gravados (reimportar com `!importar comando`; a versão antiga recalcula com a tabela velha, sem Irredimível).
- Testes: `python tests/test_reputacao.py` e `python tests/test_status_secundario.py`.

## Salário (`salario.py`)
- `!salario` (também `!salário`): salário semanal pela **patente mais alta** do jogador, pago em Ryo e **S-Token** (não S-Ryo, para impedir farm com contas extras) (os cargos de patentes anteriores são ignorados). Valores, emojis e cores ficam só na tabela `FAIXAS`. Paga Ryo e **S-Token** (não S-Ryo, para não multiplicar recompensas com contas extras). Do Jounnin de Elite para cima também dá XP igual ao Ryo.
- Recarga de 7 dias na variável de usuário `salario_em`. ADM (permissão de **Administrador** do Discord): `!salario reset @jogador`, `!salario reset todos` (1 escrita: marca `salario_reset` em `server/salario`; vale para quem recebeu antes dessa hora) e `!salario forcar [@jogador]`.
- Testes: `python tests/test_salario.py`.

## Timer de Batalha (`batalha.py`)
Relógio de xadrez para PvP: dois jogadores, um canal, cada um com o seu tempo. Ajuda completa: `!ajuda batalha`.
- **Daily** (`!timer daily @adversário`, também `!timer diario`): formato oficial, sem formulário — `DAILY_TEMPO` (25 min) por jogador e Ação Rápida `DAILY_RAPIDA` (passar em < 100 s devolve 30 s). O adversário **aceita**. **Só a Daily dá XP** e conta no limite de 3 a cada 24 h (`pvp_janela`, `pvp_lutas`).
- **Luta casual** (`!timer iniciar @adversário`): botão → formulário (tempo, no máximo o padrão da staff; Ação Rápida). Sem XP e fora do limite. Admin (`member_level >= 4`) marcando dois jogadores começa qualquer modo sem aceite; na casual pode passar do padrão (`!timer padrao <min>`, em `server/pvp` `tempo_padrao`; padrão 20).
- `!passar` / `!passarturno` / `!pt`: desconta o tempo, conta o turno (geral e de cada jogador), roda os efeitos, lê o HP dos dois e reenvia o embed. `hp + hpextra <= 0` encerra.
- Pausas: voto 2/2 ou admin; `!aplicarefeito` pausa por até `PAUSA_EFEITO_S` (60 s; volta ao aplicar); `!timer pausar forçar` (emergência) volta quando quem pausou manda mensagem ou reage em qualquer canal (`bot.py` chama `batalha.atividade`). Pausa e ajustes **editam** o embed em vez de mandar outro.
- Fim: relógio zerado, HP 0, `!timer desistir`, `!timer encerrar` (2/2 ou admin) ou `!timer anular` (admin, sem XP). Sem vencedor apontado, vence quem tem mais HP/Chakra/Subs sobrando. Resultado no canal (campos por jogador, emojis do bot) e log com análise em `CANAL_LOG`.
- XP da Daily: % da barra do nível de cada um (`levels.add_xp_pct`), começa em 1% e sobe/desce por duração, turnos de 30 s+, gasto dos dois, equilíbrio e diferença de level; vencedor ×1,5, teto 20%. Constantes no topo do `batalha.py`.
- Estado em memória + `.cache/batalhas.json` (sem Supabase). Ao reiniciar o bot, a luta volta **pausada** (`!timer retomar`).
- Supabase por luta: 2 leituras no início, 2 por `!passar`, 2 no fim; escritas só de efeitos com status, XP e limite.
- Testes: `python tests/test_batalha.py`.

## Status do jogador: adicionar, subtrair e setar (`statusop.py`, `statusop_config.json`)
`!addhp`/`!subhp`/`!sethp`, `!addchakra`/`!subchakra`/`!setchakra` e `!adddef`/`!subdef`/`!setdef` (também `…defesa`) são **nativos** (rodam antes dos comandos do CC) e usam o mesmo fluxo para as 9 combinações. Ajuda: `!ajuda combate`.
- Valor fixo ou `%` (`20% atual` / `20% max`; em add/sub a referência é obrigatória, no set o padrão é o máximo; Defesa só aceita valor fixo e nunca fica abaixo de 0). `!subhp` desconta a defesa e aceita `semdefesa [%]`. A Defesa e o HP seguem as regras antigas (HP e Chakra podem passar de 0; o `!subhp` continua gravando `dor_armazenada` para o `!retirardor`).
- Resposta: embed decorado (o que mudou, anterior ➜ atual, quanto a defesa barrou ou se foi ignorada) e botão **Detalhes** (efêmero) com a conta completa. Sem imagens por enquanto: a estrutura já aceita `imagem` e `thumbnail`.
- **Registro por execução** (antes do embed): jogador, status, operação, anterior, pedido, aplicado, final, defesa/modificadores e visual. O botão só **lê** o registro (nunca recalcula); só o autor ou a staff abre. Fica 7 dias em memória (até 2000) e em `.cache/statusop.jsonl`, sobrevive a reinício e **não usa o Supabase** (0 de egress extra).
- Execução pelo `ExecStore`: 1 leitura + 1 escrita em lote, então o check automático de chakra e o `!anular` continuam valendo. Lock por jogador. O comando também rende XP por mensagem, como o do CC rendia.
- **Passa a vez ao CC** (o nativo devolve `False`): `minion`/`m`/menção como 1ª palavra e, no `!subhp`, quem está em Ultra Ego, Nikukyū, RAAAGGGEE!, Barreira do Ilimitado, Marca Incompleta!, Sábio Divino/Inane ativos ou com medidor de transformação cheio (`statusop.mecanica_especial`). Esses casos mantêm o embed antigo; para trazê-los, é preciso portar a regra para o `statusop.py`.
- Visual por modo: `statusop_config.json` (cor `#RRGGBB`, `imagem`, `thumbnail` por modo; `padrao` quando o modo não tem entrada). O modo é o nome em `mododois` e, sem entrada, o de `modoum`. Relido sozinho quando o arquivo muda; valor inválido é ignorado e nunca afeta cálculo.
- Testes: `python tests/test_statusop.py`.

## Raids (`raids.py`, `schema_raids.sql`)
- Rode `schema_raids.sql` no Supabase (tabela `raid_bosses`; quem já rodou a versão anterior roda de novo: ele acrescenta a coluna `dano`). Depois de **restaurar um backup**, rode o `setval` do fim do arquivo. `tools/backup.py` já inclui a tabela.
- `.env`: `RAID_PANEL_CHANNEL_ID` = canal onde os painéis são postados (vazio = padrão `1581690177028493412`; valor inválido impede o bot de subir).
- **Só `!raidstatus` é público** (raids ativas do canal, com ranking de dano). Todo o resto é administrador (nível ≥ 4), conferido no comando, no clique e no envio do formulário.
- `!raid [#canal|id]`: botão **Iniciar raid** → formulário (Nome, HP, Escudos, Imagem). Sem argumento a raid é no canal onde o comando foi usado; com `#canal` ou o ID ela começa nesse canal (precisa ser do mesmo servidor e o bot precisa poder escrever lá). Cria o painel no canal de painéis, anuncia `RAID START!` no canal da raid e liga `raidacontecendo` nele. Vários bosses ativos por canal. Valores aceitam `8000`, `8.000` e `8k`.
- Painel: **Dano** (valor + **autor** opcional, `@jogador` ou ID; vazio = quem clicou), **Cura**, **Editar** (um formulário com nome, HP, HP máximo, escudos e imagem preenchidos), **Quebrar/Adicionar escudo**, **Encerrar raid** (confirmação). Com escudo o golpe não causa dano (gasta 1 escudo, não conta no ranking); HP e escudos nunca ficam negativos; cura limitada ao HP máximo; HP acima do máximo sobe o máximo.
- **Ranking de dano** automático: soma o dano real por jogador (coluna `dano`), aparece no painel (top 5), no `!raidstatus` e, completo (top 10), no log de encerramento.
- Respostas, avisos e logs são embeds: título em texto puro e descrição com linhas `> [emoji] texto` (seções em `> **__Seção__**`). Cada alteração do painel gera log no canal da raid.
- Encerrar desliga `raidacontecendo` só se não sobrar outro boss ativo no canal.
- `!raidstart`, `!raiddmg`, `!raidheal`, `!raidrename`, `!raidset` (e os `2`) avisam (só para administradores) que foram substituídos pelo painel.
- Os botões usam `custom_id` `raid:<acao>:<id>` e continuam valendo depois de reiniciar o bot. Os formulários valem enquanto abertos.
- Testes: `python3 tests/test_raids.py` (sem rede, sem Discord).

### Convites de squad

No mesmo Supabase da loja, com a migração `20261209000057_equipes.sql` do site já aplicada, rode `schema_squad_convites.sql` no SQL Editor e reinicie o Iro. O bot usa o cliente de `STORE=split` e a chave de serviço existente em `SUPABASE_KEY`, somente no servidor.

- `!squad @pessoa` envia o convite. Ambos precisam ter um perfil vinculado ao Discord na loja. Se preciso, o bot cria uma equipe com o nome padrão **Equipe de [nome ninja]**, editável no site.
- `!accept` ou `!acc` aceita o convite pendente mais recente no servidor e limpa os demais convites do Iro para a pessoa. `!reject` apaga o convite mais recente e marca quem convidou.
- O prazo de 15 segundos fica na constante `validade` do SQL (e em `VALIDADE` no `squad.py`; mude os dois juntos). O bot registra expirações periodicamente e confere o prazo antes de aceitar.
- O limite vem de `equipe_max_membros()` da loja. Convites do Iro não reservam vaga, então a lotação é conferida novamente ao aceitar.
- Abra ou recarregue a ficha na loja para conferir o card **EQUIPE**. Os registros ficam em **Auditoria**, com as ações `squad_convite_enviado`, `squad_convite_aceito`, `squad_convite_recusado` e `squad_convite_expirado`.

## Quick-Time Event — `!quicktime` (`quicktime.py`)
Comando **nativo** (só staff: `_staff` = `CARGO_AUTORIZADOS` + Command Creators) que substitui o `!quicktime` do CC.
- `!quicktime` abre um botão → formulário: **quantidade** de emojis (1–10), **tempo** (5–120 s), **ordem importa?**, **fakeout** (não / nível 1–3) e **modo** (Coletivo / Solo).
- Os emojis são sorteados (estáticos, sem repetir) do servidor `GUILD_EMOJIS_ID` (`quicktime.py`); o bot precisa estar nele. Sem lista hardcoded.
- O embed mostra a contagem regressiva (`<t:fim:R>`, atualizada pelo Discord). Cor `#b51728`; fakeout usa a mesma cor misturada com branco (25/50/75%).
- Fim: embed **verde** (deu certo) ou **vermelho com ❌**; quem reagiu igual aparece numa linha só, com *faltou* / *extra* / *ordem errada*.
- `!quicktime #canal` (ou ID): envia o QTE em outro canal, para dar espontaneidade; o formulário some do canal de origem e a confirmação é privada. O bot precisa ver o canal e ter *Enviar mensagens* e *Inserir links*.
- `!quicktime anular [#canal]` (mesma permissão): anula o QTE mais recente em andamento (do canal atual; senão, o mais recente do bot).
- Só entram emojis estáticos e sem restrição de cargo. A thumbnail é a constante `THUMBNAIL` (placeholder).
- **Sequência** (botão 🔁 antes do formulário): N QTEs seguidos (2–20), clonando as propriedades com emojis novos; o tempo varia `±X` s a cada QTE (0 = idêntico). Pausa de 3 s entre eles (`PAUSA_SEQUENCIA`); o primeiro que falhar encerra. Título com contador `(2/5)` e `🏆 SEQUÊNCIA CONCLUÍDA!` no fim; o tempo do último QTE também precisa ficar entre 5 e 120 s. `anular` cancela a sequência toda.
- **QTEs falsos na sequência:** campo opcional do formulário 🔁 (`3, 7` ou `?2` para sortear) + nível 1–3; o 1º nunca é falso; contador normal. Ninguém reagiu = passa; reagiu = falha **na hora** e encerra a sequência. Vale também para fakeouts avulsos (falham assim que alguém reage). Dentro de uma sequência o fakeout do formulário principal é ignorado.
- Solo: verde se ao menos 1 jogador acertou. Coletivo: reações de todos somadas. Fakeout: verde só se ninguém reagiu.
- Emoji extra ou faltando = falha; só o estado final das reações conta. As sessões ficam na memória (reiniciar o bot no meio de um QTE deixa a mensagem sem resultado). Requer `discord.py>=2.6` (selects no formulário).

## Cadastro de itens da loja (`loja_admin.py`)
Staff: `!additem [estoque]`, `!edititem <ID|nome>`, `!excluiritem <ID|nome>`. Antes do primeiro uso, rode `schema_loja_admin.sql` no Supabase. Itens de Ryo começam no ID 900; excluir só marca o item (o ID não é reaproveitado).

### Formulário avançado, ficha e itens consumíveis
- Rode também `schema_loja_v2.sql`. `!additem` e `!edititem` oferecem os botões **Básico** e **Avançado (Ryo)**.
- O **Avançado (Ryo)** mostra **só** as propriedades abaixo (o nome, a descrição, o valor e a categoria ficam no Básico). No `!edititem` salva direto; no `!additem` é a etapa 1, e a etapa 2 pede nome, descrição, valor, categoria e estoque. Depois de criar um item de Ryo pelo Básico, o bot oferece o botão Avançado. Cada campo traz a explicação embaixo do título:

  | Propriedade | Funcionamento |
  |---|---|
  | ID do item | Vazio = automático, ou um número de 900 em diante. Se já estiver em uso, o bot recusa e informa o último ID criado (que também aparece no campo). |
  | Quantidade de usos | Número livre (ex.: `3`) ou `Infinito`. |
  | Requisitos | `level 10`, IDs de cargo, os dois ou `nada`. O bot identifica o tipo sozinho e recusa cargo que não existe no servidor. |
  | Disponibilidade na loja | `30m`, `12h`, `7d` ou `Infinito`. Na edição, `manter` preserva o prazo atual. |
  | Imagem | URL `http(s)` da thumbnail (miniatura no canto do `!iteminfo`; vazio = sem imagem). |

  Ao salvar, o bot mostra como entendeu cada propriedade (usos, requisitos, prazo e imagem).
- `!iteminfo <ID>` mostra a ficha de um item da Loja de Ryo.
- Em um comando: `$gastaritem[900]` (ou `$gastaritem[900;5]`, máximo 5 por vez) pede confirmação e a quantidade; `$qtdgasta` é a quantidade escolhida. Ex.:
  `$gastaritem[900]$onlyIf[$getuservar[chakra]>=$multi[150;$qtdgasta];Chakra insuficiente]$setuservar[chakra;$sub[$getuservar[chakra];$multi[150;$qtdgasta]]]`
  Se o comando parar (`$onlyIf`, `$stop` ou erro), o item é devolvido. Coloque as checagens antes das gravações.
- ADM: `!devolveritem @jogador <ID> [qtd]`.
