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

## Níveis/XP
XP por mensagem (estilo Arcane), níveis 0–100, faixas de HP/Chakra e boost. Lógica em `ccpy/levels.py`; comandos e embeds em `natives.py`.
- **Jogador:** `!level` / `!nivel` / `!nível` / `!rank` (cartão de nível) · `!top` / `!leaderboard` (ranking).
- **Staff** (cargos em `CARGO_AUTORIZADOS` ou `COMMAND_CREATOR_IDS`): `!setlevel`, `!addlevel`, `!sublevel`, `!setxp`, `!addxp`, `!subxp`, `!resetxp`, `!xpboost`.
- **Variáveis:** usuário `xp` (total), `nivel`, `xpboost` (1–100 %); servidor `xpboost` (vale para todos).
- **Config:** `XP_MIN`/`XP_MAX` (15–40 por mensagem), `COOLDOWN_S` (30 s); `XP_GUILD_IDS` no `.env` (ids separados por vírgula; vazio = todos os servidores).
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
### Convites de squad

No mesmo Supabase da loja, com a migração `20261209000057_equipes.sql` do site já aplicada, rode `schema_squad_convites.sql` no SQL Editor e reinicie o Iro. O bot usa o cliente de `STORE=split` e a chave de serviço existente em `SUPABASE_KEY`, somente no servidor.

- `!squad @pessoa` envia o convite. Ambos precisam ter um perfil vinculado ao Discord na loja. Se preciso, o bot cria uma equipe com o nome padrão **Equipe de [nome ninja]**, editável no site.
- `!accept` ou `!acc` aceita o convite pendente mais recente no servidor e limpa os demais convites do Iro para a pessoa. `!reject` apaga o convite mais recente e marca quem convidou.
- O prazo de 10 minutos fica na constante `validade` do SQL. O bot registra expirações periodicamente e confere o prazo antes de aceitar.
- O limite vem de `equipe_max_membros()` da loja. Convites do Iro não reservam vaga, então a lotação é conferida novamente ao aceitar.
- Abra ou recarregue a ficha na loja para conferir o card **EQUIPE**. Os registros ficam em **Auditoria**, com as ações `squad_convite_enviado`, `squad_convite_aceito`, `squad_convite_recusado` e `squad_convite_expirado`.
