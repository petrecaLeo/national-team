---
name: configurar
description: Prepara a máquina para a national-team, principalmente para o Rodrigues rodar numa caixa Docker. Confere o que falta e explica como guardar os segredos. Use quando a pessoa digitar /configurar ou perguntar como configurar, instalar ou preparar a equipe, o Rodrigues ou a caixa.
---

# Configurar a national-team

O motor é `${CLAUDE_SKILL_DIR}/../../bin/equipe`.

1. Rode `${CLAUDE_SKILL_DIR}/../../bin/equipe configurar --checar` e explique o resultado em poucas linhas: o que já está pronto e o que falta instalar.
2. Explique a diferença:
   - O **/deutner** já funciona: roda na pasta da pessoa, com o login do Claude Code dela. Não precisa de mais nada.
   - O **Rodrigues na caixa Docker** precisa de credenciais guardadas, porque a caixa não tem o login dela: um token do Claude (gerado com `claude setup-token`, que gasta o limite da assinatura dela, ou uma chave de API, que é paga por uso) e um token do GitHub.
3. Se faltarem os segredos ou a imagem, peça para a pessoa rodar **no terminal dela** (não pelo chat, porque os tokens não devem passar pela conversa):

   `${CLAUDE_SKILL_DIR}/../../bin/equipe configurar`

   Mostre o caminho completo, já resolvido. Avise que o comando pede os tokens com a digitação escondida, salva em `~/.equipe/segredos.env` (que só o usuário dela lê) e monta a imagem da caixa, o que leva alguns minutos. Ele também pergunta para onde abrir os PRs nos repos que ainda não têm fluxo de entrega anotado (a branch principal, a stg, as duas ou nenhuma). Rodar de novo troca só o que ela quiser: Enter mantém o resto.
   O Jira é opcional: no mesmo comando, um passo pergunta se a equipe vai pegar sozinha os cards atribuídos a uma conta (o ideal é uma conta robô) e pede o endereço, o e-mail e um token dela. Depois, `equipe jira --so-listar` mostra a fila sem fazer nada, e `equipe jira` faz os cards.
   Se a pessoa usa outra conta em alguns repos (ex.: os do trabalho), explique os perfis: `equipe configurar --perfil trabalho` guarda as contas desse perfil e de quais donos de repo no GitHub ele cuida, e a caixa troca sozinha pelo dono do repo. O perfil padrão (sem `--perfil`) vale para os outros repos.
4. Nunca peça nem aceite tokens na conversa. Se a pessoa colar um, diga para gerar outro (o colado ficou registrado) e usar o comando acima.
5. Lembre: o token é pessoal. Cada pessoa gera o seu; para um robô do time, o certo é uma chave de API da empresa.
