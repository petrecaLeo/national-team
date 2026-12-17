# national team

Uma equipe de agentes para o Claude Code, que trabalha em qualquer repo como se fosse gente do time.

Você conta a tarefa para o **Deutner**. Ele estuda o repo, tira as dúvidas com você e escreve um plano em etapas, em que cada etapa vira um commit. Depois, a equipe executa em segundo plano: o **Westim** desenvolve, a **Ohara** testa de ponta a ponta e o **Soares** revisa. Quem coordena é um grafo em [LangGraph](https://github.com/langchain-ai/langgraph): código, não IA. É ele que decide a ordem, quantas voltas cada etapa pode dar e quando parar.

| Agente | Papel | Modelo | Esforço |
|---|---|---|---|
| Deutner | Planeja com você (skill do Claude Code) | o da sua sessão | o da sua sessão (recomendado: `xhigh`) |
| Westim | Dev: segue os padrões do repo, sem inventar moda | Sonnet 5.5 | `medium`, e `high` quando volta reprovado |
| Ohara | QA: navegador (Chromium via Playwright), curl, Newman, responsivo, casos de borda | Sonnet 5.5 | `medium` |
| Soares | Revisor: pensa como quem pediu a tarefa | Opus 5.5 | `medium` |
| Rodrigues | Planejador autônomo, que nunca pergunta (próxima versão) | Opus 5.5 | `xhigh` |

As regras de cada um estão em [`equipe/regras/`](equipe/regras/).

## Instalar

```
/plugin marketplace add petrecaLeo/national-team
/plugin install national-team@national-team
```

O que precisa estar na máquina:
- **Claude Code com login.** Os agentes rodam com `claude -p` e usam a sua assinatura (cada chamada mostra o custo equivalente na API).
- **git** e **[uv](https://docs.astral.sh/uv/)**. Na primeira vez, o uv instala as dependências do motor.
- **Node 18+ e o Chromium do Playwright**, para a Ohara: `npx playwright install chromium`.

## Usar

```
/deutner quero filtrar a lista de pedidos por período
```

O nome completo da skill é `/national-team:deutner`. Ele só é necessário se outro plugin também tiver uma skill `deutner`.

Ele conversa, mostra o plano e, quando você disser "manda ver", dispara a equipe. Pergunte "como tá?" quando quiser. Se uma etapa travar depois de 3 voltas, ele te pergunta se tenta de novo, pula ou para.

A equipe trabalha numa branch nova, na pasta do repo, e precisa da árvore limpa para começar.

A branch sai da branch base do repo (normalmente a main, nunca a stg). No fim, o Deutner oferece o push e os PRs para as branches de destino (por exemplo, stg e main). Na primeira tarefa em cada repo, ele descobre esse fluxo nos PRs antigos e no CI e confirma com você. A equipe nunca faz merge: passos como subir a stg na mão ficam com você. Tudo dela fica em `.equipe/`, que o motor tira do git sozinho, por `.git/info/exclude`:

| Arquivo | O que guarda |
|---|---|
| `padroes.md` | o estudo do repo, reaproveitado entre tarefas |
| `planos/` | os planos |
| `execucoes/<id>/` | o log, os prints da Ohara e os logs do app |
| `equipe.db` | o estado do grafo, para retomar de onde parou |

## Os fluxos

### Usando o Deutner

```mermaid
flowchart TD
    A["você: /deutner tarefa"] --> B["Deutner estuda o repo e tira dúvidas com você"]
    B --> C["plano: etapas com arquivos, critérios, casos de borda e commit"]
    C -->|"manda ver"| D["preparar: branch nova"]
    D --> E{"tem próxima etapa?"}
    E -->|sim| F["Westim desenvolve"]
    E -->|não| Z["fim: Deutner te mostra o resumo"]
    F --> G["conferir: lint, tipos, testes e sobe o app"]
    G -->|ok| H["Ohara testa de ponta a ponta"]
    H -->|passou| I["Soares revisa"]
    I -->|aprovou| J["commit da etapa"]
    J --> E
    G -->|falhou| K{"já deu 3 voltas?"}
    H -->|falhou| K
    I -->|reprovou| K
    J -->|hook recusou| K
    K -->|não| F
    K -->|sim| L["pausa: Deutner te pergunta: tentar, pular ou parar"]
    L -->|tentar| F
    L -->|pular| E
    L -->|parar| Z
```

### Usando o Rodrigues (próxima versão)

```mermaid
flowchart TD
    A["você: /rodrigues tarefa (e vai fazer outra coisa)"] --> B["caixa Docker: clona o repo e cria a branch"]
    B --> C{"a tarefa está clara?"}
    C -->|não| X["fim: diz o que faltou"]
    C -->|sim| D["Rodrigues planeja sozinho e anota as decisões"]
    D --> E{"tem próxima etapa?"}
    E -->|não| Z["fim: push e PR com as decisões que tomou"]
    E -->|sim| F["Westim → conferir → Ohara → Soares"]
    F -->|aprovou| J["commit"]
    J --> E
    F -->|3 voltas reprovado| K["última tentativa, de outro jeito, com esforço alto"]
    K -->|passou| J
    K -->|não passou| P["pula a etapa e anota no PR"]
    P --> E
```

### Gatilho automático no Jira (próxima versão)

```mermaid
flowchart TD
    A["cron: 8h e 13h, de segunda a sexta"] --> B{"tem tarefa rodando?"}
    B -->|sim| N["não faz nada"]
    B -->|não| C{"tem tarefa parada pelo limite?"}
    C -->|sim| R["continua de onde parou"]
    C -->|não| D{"tem card na fila?"}
    D -->|não| S["dorme até o próximo horário"]
    D -->|sim| E["pega o 1º (prioridade, depois o mais antigo), move para Em andamento e comenta"]
    E --> F["caixa Docker + Rodrigues"]
    F --> G["comenta o plano no card e vai marcando cada etapa"]
    G --> H["push e PR, comenta o link, move para Code Review"]
    H --> D
```

### O grafo de verdade

Gerado do código com `montar_grafo(...).get_graph().draw_mermaid()`. As setas tracejadas são as que dependem de uma regra.

```mermaid
graph TD;
	__start__([<p>__start__</p>]):::first
	preparar(preparar)
	proxima_etapa(proxima_etapa)
	westim(westim)
	conferir(conferir)
	ohara(ohara)
	soares(soares)
	commit(commit)
	pausa(pausa)
	pular(pular)
	fim(fim)
	__end__([<p>__end__</p>]):::last
	__start__ --> preparar;
	commit -.-> pausa;
	commit -.-> proxima_etapa;
	commit -.-> pular;
	commit -.-> westim;
	conferir -.-> ohara;
	conferir -.-> pausa;
	conferir -.-> pular;
	conferir -.-> westim;
	ohara -.-> pausa;
	ohara -.-> pular;
	ohara -.-> soares;
	ohara -.-> westim;
	pausa -.-> fim;
	pausa -.-> proxima_etapa;
	pausa -.-> westim;
	preparar --> proxima_etapa;
	proxima_etapa -.-> fim;
	proxima_etapa -.-> westim;
	pular --> proxima_etapa;
	soares -.-> commit;
	soares -.-> pausa;
	soares -.-> pular;
	soares -.-> westim;
	westim --> conferir;
	fim --> __end__;
```

## O motor por dentro

O motor é o pacote Python `equipe/`, e o `bin/equipe` roda ele em qualquer repo.


| Arquivo | O que faz |
|---|---|
| `equipe/grafo.py` | o estado, os nós e as setas |
| `equipe/plano.py` | o formato do plano (pydantic) |
| `equipe/agentes.py` e `equipe/prompts.py` | cada agente: um `claude -p` com as suas regras, as suas ferramentas e a resposta em JSON |
| `equipe/claude.py` | a única função que chama o Claude Code: isola os seus plugins e MCPs e detecta quando o limite acaba |
| `equipe/repo.py` e `equipe/app.py` | git, verificação e subir o app, sem IA |

Dentro de uma etapa, cada agente continua a própria conversa, então na segunda volta ele não relê o repo. Se o limite da assinatura acabar no meio, o motor para, guarda o estado e depois continua de onde parou.

Para testar o grafo sem gastar nada:

```
bin/equipe rodar exemplos/plano_exemplo.json --falso --repo /tmp/qualquer
```
