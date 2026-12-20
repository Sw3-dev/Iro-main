# agents.md — contexto do projeto Iro

Guia para agentes de IA (e pessoas) que trabalham neste repositório: https://github.com/Sw3-dev/Iro-main

## O que é
**Iro** é um bot de Discord (Python, `discord.py`) para um servidor de RP. Ele executa, **sem alterá-los**, os comandos exportados do bot "Custom Command" (CC) em JSON/ZIP, usando um interpretador próprio chamado **ccpy**. Persistência no **Supabase** (produção). Idioma do projeto: **português (BR)** — código, comentários, commits e documentação.

## Estrutura
| Caminho | Papel |
|---|---|
| `bot.py` | Entrada do bot (discord.py), eventos, carga de comandos |
| `ccpy/parser.py` | Parser de texto + `$func[args]` + blocos `$if` |
| `ccpy/runtime.py` | Execução dos comandos |
| `ccpy/funcs.py`, `funcs_extra.py` | Funções `$` do CC (inclui `APP_EMOJIS`) |
| `ccpy/store.py` | `ExecStore`: 1 leitura por escopo e 1 escrita em lote por execução |
| `ccpy/splitstore.py` | Backend Supabase (status em colunas via `STATUS_COLS`, resto em jsonb) |
| `ccpy/loader.py` | Carrega JSON/ZIP + triggers; `TROCAS` de emoji |
| `ccpy/config.py` | Validação do `.env` (`STORE`, caminhos, IDs) |
| `ccpy/arsenal.py`, `natives.py` | Arsenal permanente e `!importar` |
| `ccpy/levels.py`, `racas.py`, `locks.py`, `logalert.py` | XP/níveis, raças, locks por jogador, alertas de log |
| `leth_shop.py`, `leth_stock.py` | Loja e estoque |
| `salario.py` | Salário semanal por patente (`!salario`) |
| `reputacao.py` | `!reputação` (ADM): pontos de reputação (-25 a 25) → título de Alinhamento (`FAIXAS`); substitui o `!align` do CC |
| `batalha.py` | Timer de Batalha: relógio de xadrez PvP (`!timer daily` com XP, lutas casuais, `!passar`/`!pt`, `!aplicarefeito`) |
| `statusop.py`, `statusop_config.json` | `!add/!sub/!set` de HP, Chakra e Defesa: embed + botão Detalhes por registro de execução; visual por modo (`mododois`/`modoum`) |
| `levelup_embed.py`, `custom_embed.py`, `limitbreak.py`, `reset_status.py` | Recursos específicos |
| `schema*.sql` | Esquema do Supabase (`schema.sql`, `schema_v3.sql` até a parte 6, `schema_levelup.sql`) |
| `tests/` | Testes (scripts Python simples, sem pytest) + `tests/samples/` |
| `tools/` | Backup, keepalive, cobertura, migrações, instaladores systemd/cron |
| `public/index.html` | Página estática (o `npm run build` copia para `dist/`) |
| `comandos.zip` | Comandos originais do CC — **não alterar** |

## Comandos úteis
```bash
pip install -r requirements.txt
cp .env.example .env            # preencher; NUNCA commitar
python bot.py                   # ou: bash iniciar.sh (cria venv e liga)
npm test                        # roda todos os tests/test_*.py em sequência
python tests/test_parity.py     # um teste isolado
python tools/coverage.py comandos.zip   # cobertura dos comandos
python tools/backup.py          # backup das tabelas
```

## Regras e convenções
- **Nunca modificar o `comandos.zip`** nem os JSONs do CC. Ajustes (emoji, triggers, etc.) são feitos em memória ao carregar (`loader.py`) ou via arsenal.
- **`STORE` é obrigatório.** `split` = produção. `memory` só para testes e exige `ALLOW_MEMORY=1`; sem isso o bot se recusa a subir.
- Caminhos relativos (`COMMANDS_PATH`, `MEMORY_STORE_FILE`) são resolvidos pela pasta do `bot.py`, não pelo CWD.
- `.env` vence variáveis de ambiente (`load_dotenv(override=True)`).
- **Segredos** (`DISCORD_TOKEN`, `SUPABASE_KEY`, `LOG_WEBHOOK_URL`): só no `.env`; nunca em commits, logs, prints ou chats. Veja `SEGURANCA.md`. `.env`, `vars.json*`, `*.zip` e `*.json.gz` estão no `.gitignore` — não removê-los de lá.
- Produção: `DEV=0`, `XP_GUILD_IDS` e `COMMAND_CREATOR_IDS` preenchidos. Intents **Message Content** e **Server Members** habilitados.
- `minperms`: 0 None, 1 Delete Message, 2 Kick, 3 Ban, 4 Admin, 5 Command Creator (ids em `COMMAND_CREATOR_IDS`); hierárquico.
- Ignorados na carga: Gemini, comandos de teste, em branco, desativados (`status:false`), `channeli`/`rolei`.
- Emoji do aplicativo: para trocar/acrescentar, edite `TROCAS`/`_UNICODE` (`ccpy/loader.py`) e `APP_EMOJIS` (`ccpy/funcs.py`). Os IDs pertencem ao aplicativo do Developer Portal; se o bot mudar de aplicativo, atualize ambas as tabelas.
- Arsenal: `!importar comando` (com `.json` anexado) só para o dono e `COMMAND_CREATOR_IDS`; guarda na tabela `cc_arsenal`; mesmo `token` substitui o do zip.
- Compras da loja e escritas no Supabase devem ser seguras contra falha parcial (rollback: nada cobrado em dobro, estoque devolvido). Um lock por jogador (`UserLocks`).

## Suposições a validar contra o CC
`$roundTenth` devolve string com zeros (`1.10`) · `==` é igualdade de texto e `>`/`>=` só numérico · variável inexistente => `undefined` · `$initVar[user;..]` vale para o autor · `$stop` descarta o embed já montado · `$username` = username (não apelido) · `$setuservar` solto é ignorado · triggers duplicados rodam todos.

## Ao contribuir
1. Mudou comportamento? Adicione/ajuste um `tests/test_*.py` e inclua no script `test` do `package.json`.
2. Rode `npm test` antes de commitar; todos devem passar.
3. Atualize `README.md` quando mudar configuração, comandos ou decisões.
4. Commits curtos, em português, no estilo do histórico. Branch principal: `master`; mudanças via Pull Request.
5. Não commitar dados de jogadores (`players.csv`, `inventario_vars.*`, backups) nem segredos.
