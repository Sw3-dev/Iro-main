# ccpy — interpretador dos comandos do CC bot em Python

Executa os JSONs exportados do CC (`comandos.zip`) sem alterar os comandos. Persistência: `STORE=memory` (arquivo local, para testes) ou Supabase (produção).

## Rodar
Atalho (Linux): `bash iniciar.sh` — cria o venv, instala as dependências e liga o bot. No VS Code: abra esta pasta, aperte F5.

1. `pip install -r requirements.txt`
2. No Supabase: rodar `schema.sql` (SQL Editor). Use a **service_role key** em `SUPABASE_KEY`.
3. Copiar `.env.example` para `.env` e preencher (o `.env` está no `.gitignore`; nunca o envie ao GitHub). Habilitar **Message Content** e **Server Members** intents no Developer Portal.
4. `python bot.py`

## Ferramentas
- `python tests/test_parity.py` — testes com Gravidade, Status (+ library statusbase) e Reset Status.
- `python tests/test_arsenal.py` — testes do arsenal permanente e do `!importar`.
- `python tools/coverage.py comandos.zip` — quantos comandos já rodam por completo e o que falta.
- `python tools/keepalive.py` — 1 requisição ao Supabase (agendar semanalmente: free pausa após 7 dias sem uso).

## Estrutura
`ccpy/parser.py` (texto + `$func[args]` + blocos `$if`), `ccpy/runtime.py` (execução), `ccpy/funcs.py` (funções `$`),
`ccpy/store.py` (variáveis: 1 leitura por escopo e 1 escrita em lote por execução), `ccpy/loader.py` (JSON/ZIP + triggers), `bot.py` (discord.py).

## Decisões
- Ignorados: Gemini, comandos de teste, comandos em branco, comandos desativados (`status:false`). `channeli`/`rolei` são ignorados.
- `minperms`: 0 None, 1 Delete Message (manage_messages), 2 Kick, 3 Ban, 4 Admin; 5 Command Creator = ids em `COMMAND_CREATOR_IDS`. Hierárquico (nível maior passa nos menores).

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

## Segurança
- `.env`, `venv/` e `vars.json*` estão no `.gitignore`. Se um token vazar, gere outro no Developer Portal (Bot → Reset Token) e, no Supabase, rotacione a `service_role` key.
- Requer Python 3.12+.
