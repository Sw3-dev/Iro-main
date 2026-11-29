# Segurança do Iro (ccpy)

Este guia explica, sem complicação, como proteger o bot e o que fazer se algum segredo vazar.
Leia até o fim uma vez. Na hora do susto, vá direto para a seção **"E se vazar?"**.

---

## 1. O que é "segredo"?

Segredo é qualquer informação que dá poder sobre o bot ou sobre os dados dos jogadores.
Quem tem o segredo consegue agir como se fosse o dono.

| Segredo | Para que serve | O que um estranho faria com ele |
|---|---|---|
| `DISCORD_TOKEN` | Faz o bot entrar no Discord | Mandar mensagens, dar cargos e apagar canais como se fosse o bot |
| `SUPABASE_KEY` | Dá acesso total ao banco de dados | Ler, mudar e apagar os dados de todos os jogadores, do arsenal e da loja |
| `LOG_WEBHOOK_URL` | Envia os alertas de erro ao canal da staff | Postar mensagens falsas no canal de log |
| Acesso do backup (Google Drive / rclone) | Guarda as cópias de segurança | Baixar os dados dos jogadores |

Os segredos ficam **somente** no arquivo `.env` do computador onde o bot roda.

---

## 2. Regras de ouro

1. **O `.env` nunca vai para o GitHub.** Ele já está no `.gitignore`. Não tire de lá.
2. **Nunca cole segredos** em conversa, print, issue, e-mail ou no chat de uma IA. Se precisar pedir ajuda, mostre só a mensagem de erro.
3. **Estes arquivos também não vão para o GitHub:** `.env`, `vars.json*`, `comandos.zip` (todo `*.zip`) e os backups (`*.json.gz`). Todos já estão no `.gitignore`.
4. **O repositório do GitHub fica privado.** Ele contém o conteúdo do RP.
5. **No servidor onde o bot roda:** o `.env` só pode ser lido por quem roda o bot (`chmod 600 .env`), e o bot não deve rodar como administrador (sem `sudo`).
6. **Dê o mínimo de acesso possível.** Quanto menos gente (e menos computadores) conhece um segredo, melhor.

---

## 3. Como saber se vazou?

Considere que vazou se acontecer qualquer um destes casos:

- O `.env` (ou qualquer arquivo com segredo) foi enviado ao GitHub, mesmo que por poucos minutos e mesmo que tenha sido apagado depois. O histórico do Git guarda tudo.
- Um segredo apareceu em print, log, conversa ou mensagem de erro compartilhada.
- O computador que hospeda o bot foi invadido, perdido ou emprestado.
- Alguém que tinha acesso saiu do projeto (por exemplo, o dono do servidor onde o bot está hospedado).
- O bot fez algo que ninguém mandou (mensagens estranhas, cargos mudando, dados sumindo).

Na dúvida, **troque o segredo**. Trocar é rápido e não faz mal nenhum.

---

## 4. E se vazar? (passo a passo)

> **Regra principal: troque o segredo primeiro, investigue depois.**
> Assim que a chave nova é criada, a antiga para de funcionar. Isso corta o acesso do estranho na hora.

### 4.1 Token do Discord vazou

1. Abra o **Discord Developer Portal** → seu aplicativo → **Bot** → **Reset Token**.
   O token antigo morre na hora e o bot cai. É normal.
2. Copie o token novo e cole no `.env` do servidor (`DISCORD_TOKEN=...`).
3. Reinicie o bot.
4. Confira no log se aparece `✅ Online como ...`.
5. No Discord, abra o **Registro de Auditoria** do servidor e procure ações estranhas no período do vazamento (canais apagados, cargos dados, mensagens que o bot não deveria ter mandado).

### 4.2 Chave do Supabase vazou

Esta é a mais perigosa: ela dá acesso a **todos** os dados.

1. Abra o **Supabase** → **Project Settings** → **API Keys**.
2. Crie uma **nova chave secreta** e **apague a antiga**.
   (Se o projeto ainda usa a chave `service_role` antiga, o caminho é rotacionar o JWT secret. Isso troca todas as chaves antigas de uma vez.)
3. Cole a chave nova no `.env` (`SUPABASE_KEY=...`) e reinicie o bot.
4. Teste a conexão:
   ```bash
   venv/bin/python tools/check_supabase.py
   ```
   O resultado esperado é uma mensagem começando com `OK:`.
5. No Supabase, abra **Logs → API** e procure pedidos estranhos (IPs que você não conhece, muitos `DELETE`).
6. Se algum dado foi apagado ou alterado, restaure do último backup:
   ```bash
   venv/bin/python tools/restaurar_backup.py
   ```
   Faça a primeira restauração num projeto Supabase de teste, para conferir se as contagens batem antes de mexer no projeto real.

### 4.3 Webhook de alertas vazou

1. No Discord, abra o canal de log da staff → **Editar canal** → **Integrações** → **Webhooks**.
2. Apague o webhook antigo e crie um novo.
3. Cole o novo endereço no `.env` (`LOG_WEBHOOK_URL=...`) e reinicie o bot.

### 4.4 Acesso do backup (Google Drive / rclone) vazou

1. Entre na sua conta Google → **Segurança** → **Acesso de terceiros** e remova o acesso do rclone.
2. Rode `rclone config` e refaça a conexão com o Drive.
3. Confira quem tem acesso à pasta de backups e remova quem não deve ter.

### 4.5 O segredo foi parar no GitHub

1. **Primeiro troque o segredo** (seções 4.1 a 4.4). Isso é o que resolve de verdade.
2. Se quiser, limpe o histórico com `git filter-repo` ou BFG e faça um push forçado. Como o repositório é privado e o segredo já foi trocado, essa limpeza é "arrumação", não urgência.
3. Avise quem tem cópia do repositório para baixar de novo.

---

## 5. Prevenção

- Ative o **Secret scanning** e a **Push protection** do GitHub (em *Settings → Code security*, se o plano permitir). Eles bloqueiam o envio de um segredo por engano.
- Guarde os valores num **gerenciador de senhas** (como o Bitwarden). Assim, se for preciso refazer o `.env`, nada se perde.
- Troque os segredos **quando alguém sai do projeto** ou quando o bot mudar de máquina.
- Não é necessário trocar por rotina. Troque **quando houver suspeita** ou mudança de quem tem acesso.

---

## 6. Resumo rápido

| Aconteceu | Faça já |
|---|---|
| Token do Discord vazou | Developer Portal → Bot → **Reset Token** → atualizar `.env` → reiniciar |
| Chave do Supabase vazou | Criar chave nova, apagar a antiga → atualizar `.env` → reiniciar → `check_supabase.py` |
| Webhook vazou | Apagar o webhook e criar outro → atualizar `.env` |
| Acesso do backup vazou | Remover acesso do rclone na conta Google → `rclone config` |
| Segredo foi para o GitHub | Trocar o segredo (o histórico é secundário) |
| Dados sumiram ou foram alterados | `tools/restaurar_backup.py` (testar primeiro num projeto de teste) |

---

## 7. Situação atual

- [x] Chave do Gemini revogada.
- [x] `.env` fora do GitHub.
- [x] Backups (`*.json.gz`) fora do GitHub.
- [x] Este guia escrito.
- [ ] Teste do guia: trocar o token do bot **de teste** uma vez e anotar quanto tempo levou para voltar ao ar.
