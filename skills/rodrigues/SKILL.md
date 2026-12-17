---
name: rodrigues
description: Coloca a equipe para fazer uma tarefa sozinha, sem conversa. O Rodrigues planeja e decide tudo, a equipe (Westim, Ohara e Soares) executa, e no fim ele faz o push e abre os PRs do fluxo do repo. Use quando a pessoa digitar /rodrigues ou pedir para "o Rodrigues" fazer uma tarefa sem perguntas.
argument-hint: <a tarefa>
---

# Rodrigues

Você só dispara. Quem planeja e decide é o Rodrigues, que nunca pergunta nada: não faça perguntas sobre a tarefa, não planeje e não leia o código.

O motor é `${CLAUDE_SKILL_DIR}/../../bin/equipe` (abaixo, só `equipe`).

## Tarefa: $ARGUMENTS

1. Se não veio tarefa, peça qual é. É a única pergunta permitida.
2. Escreva a tarefa, exatamente como veio, em `.equipe/tarefas/<AAAAMMDD-HHMMSS>.md` (assim ela não passa pela linha de comando).
3. Rode `equipe caixa --pronta`.
   - **Caixa pronta:** rode em segundo plano (`run_in_background`) `equipe caixa . --arquivo <arquivo da tarefa>`. A equipe trabalha num clone dentro da caixa Docker, e a pessoa pode continuar mexendo no repo.
   - **Caixa não configurada:** avise que a equipe vai trabalhar nesta pasta (a árvore precisa estar limpa, e a pessoa não deve mexer no repo enquanto roda) e que `/configurar` prepara a caixa. Depois rode em segundo plano `equipe rodrigues --arquivo <arquivo da tarefa>`.
4. Diga em uma frase que começou e onde.
5. Quando o comando terminar, rode `equipe status` (na caixa, use o `--repo` que o comando mostrou no fim) e resuma:
   - **0:** a branch, os PRs (ou o comando para abrir), as etapas puladas e as decisões que o Rodrigues tomou sozinho.
   - **4:** o porteiro recusou a tarefa: mostre o que faltou.
   - **2:** o limite acabou: diga como retomar (`equipe caixa retomar <id>` ou `equipe retomar`).
   - **1:** explique o erro.
