# national team

**Português** · [English](README.en.md)

Uma equipe de agentes para o Claude Code, que trabalha em qualquer repo como se fosse gente do time.

Você conta a tarefa para o **Deutner**. Ele estuda o repo, tira as dúvidas com você e escreve um plano em etapas, em que cada etapa vira um commit. Depois, a equipe executa em segundo plano: o **Westim** desenvolve, a **Ohara** testa de ponta a ponta e o **Soares** revisa.

Se preferir não conversar, chame o **Rodrigues**: ele planeja sozinho, decide o que faltar e anota as decisões, e no fim faz o push e abre os PRs. Ele pode rodar numa caixa Docker, num clone do repo, enquanto você continua trabalhando, e pode pegar sozinho os cards do Jira. Quem coordena é um grafo em [LangGraph](https://github.com/langchain-ai/langgraph): código, não IA. É ele que decide a ordem, quantas voltas cada etapa pode dar e quando parar.

| Agente | Papel | Modelo | Esforço |
|---|---|---|---|
| Deutner | Planeja com você (skill do Claude Code) | o da sua sessão | o da sua sessão (recomendado: `xhigh`) |
| Westim | Dev: segue os padrões do repo, sem inventar moda | Sonnet 5.5 | `medium`, e `high` quando volta reprovado |
| Ohara | QA: navegador (Chromium via Playwright), curl, Newman, responsivo, casos de borda | Sonnet 5.5 | `medium` |
| Soares | Revisor: pensa como quem pediu a tarefa | Opus 5.5 | `medium` |
| Rodrigues | Planejador que trabalha sozinho e nunca pergunta | Opus 5.5 | `xhigh` |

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
- Para o Rodrigues na caixa: **Docker**. Digite `/configurar` no Claude Code: ele confere o que falta e explica o passo dos segredos.

### As contas

- **Deutner (na sua pasta):** não precisa configurar nada. Os agentes usam o login do Claude Code de quem chamou, e o gasto sai do limite dessa pessoa.
- **Caixa Docker:** a caixa não tem o seu login, então precisa de credenciais guardadas. Você roda `equipe configurar` no seu terminal (os tokens não passam pela conversa com o Claude), e ele guarda em `~/.equipe/segredos.env`, que só o seu usuário lê:
  - **Claude:** um token da sua assinatura (`claude setup-token`), que gasta o seu limite; ou uma chave de API, que é paga por uso. O token é pessoal: cada pessoa gera o seu. Para um robô do time, o certo é uma chave de API da empresa.
  - **GitHub:** um token, para clonar, fazer push e abrir PRs.
  - **O nome e o e-mail** que assinam os commits.
  - **Jira (opcional):** o endereço, o e-mail e um token da conta que vai pegar os cards. Veja [Jira](#jira).

  Configura uma vez e vale para todos os repos. Para trocar um segredo, rode `equipe configurar` de novo: Enter mantém o que já está guardado.

  Quem usa outra conta em alguns repos (por exemplo, os do trabalho) cria um perfil para ela: `equipe configurar --perfil trabalho`. Ele pede as contas desse perfil e de quais donos de repo no GitHub ele cuida (o usuário ou a organização, como em `github.com/<dono>/repo`), e já sugere os que o token do GitHub enxerga. A caixa troca sozinha, pelo dono do repo: nos repos desses donos usa o perfil, e nos outros usa o padrão. Para forçar um perfil: `equipe caixa <repo> --perfil trabalho`. O `equipe configurar --checar` mostra os perfis e de quais repos cada um cuida.

## Usar

```
/deutner quero filtrar a lista de pedidos por período
```

O nome completo da skill é `/national-team:deutner`. Ele só é necessário se outro plugin também tiver uma skill `deutner`.

Ele conversa, mostra o plano e, quando você disser "manda ver", dispara a equipe: na sua pasta, ou na caixa Docker se ela estiver configurada. Pergunte "como tá?" quando quiser. Se uma etapa travar depois de 3 voltas, ele te pergunta se tenta de novo, pula ou para.

```
/rodrigues quero paginação na lista de pedidos, 20 por página
```

O Rodrigues não pergunta nada. Antes de planejar, ele faz de porteiro: se a tarefa estiver vaga demais, ele não inventa e diz o que faltou. Se uma etapa travar, ele faz uma última tentativa, de outro jeito; se não der, pula a etapa, guarda as mudanças dela num `.patch` e anota. No fim, faz o push e abre os PRs. Se o fluxo de entrega do repo ainda não foi anotado, ele não abre PR e te deixa o comando pronto.

A equipe trabalha numa branch nova, na pasta do repo, e precisa da árvore limpa para começar.

A branch sai da branch base do repo (normalmente a main, nunca a stg). No fim, o Deutner oferece o push e os PRs para as branches de destino (por exemplo, stg e main). Na primeira tarefa em cada repo, ele descobre esse fluxo nos PRs antigos e no CI e confirma com você. Num repo sem fluxo anotado (por exemplo, um em que só o Rodrigues trabalhou), vale o padrão que você escolheu no `equipe configurar`: a branch principal, a stg, as duas ou nenhuma. Se o repo não tiver uma dessas branches, o PR dela é pulado, com aviso. A equipe nunca faz merge: passos como subir a stg na mão ficam com você. Tudo dela fica em `.equipe/`, que o motor tira do git sozinho, por `.git/info/exclude`:

| Arquivo | O que guarda |
|---|---|
| `padroes.md` | o estudo do repo, reaproveitado entre tarefas |
| `planos/` | os planos |
| `execucoes/<id>/` | o log, os prints da Ohara e os logs do app |
| `equipe.db` | o estado do grafo, para retomar de onde parou |

### Jira

```
equipe jira --so-listar   # mostra a fila e em que pé está cada card, sem fazer nada
equipe jira               # faz os cards, um de cada vez
```

Com o Jira ligado num perfil (no `equipe configurar`), a equipe pega os cards atribuídos à conta do token. O ideal é uma conta robô, só para isso: para mandar um card para a equipe, basta atribuir a ela.

- **O repo:** se o card tem o link do GitHub (ou `dono/repo`, de um dos donos do perfil), vale esse. Se não tem, uma chamada curta ao Claude compara o card com os repos dos donos do perfil. Sem certeza, ela pergunta no card em vez de chutar.
- **Os comentários:** a equipe comenta quando começa e quando termina, com os PRs, as etapas que ficaram de fora, as decisões que tomou e o que ficou com você. Se faltar informação (o repo, ou a tarefa estiver vaga), ela pergunta no card e tenta de novo quando alguém responder nos comentários.
- **O limite:** se o limite do Claude acabar no meio, a rodada para, e a próxima continua de onde parou.
- **As quedas:** se a máquina desligar no meio, a próxima rodada continua de onde parou. Se a rede, a VPN ou a API caírem, a equipe comenta o erro e a etapa em que parou, e continua dali quando alguém responder no card. Se o push falhar no fim (depois de 3 tentativas), a resposta refaz só o push e os PRs.
- **A coluna:** se você escolher uma coluna no `configurar` (ex.: Code Review), a equipe move o card para ela no fim.
- Só roda uma rodada por vez na máquina. Para outro filtro de cards, ponha `JIRA_JQL=...` no arquivo do perfil (o padrão é `assignee = currentUser() AND statusCategory != Done`).
- **Uma máquina por conta robô:** a caixa do card fica na máquina que começou, e o comentário "comecei" diz qual é. Se outra máquina rodar a mesma conta, ela deixa o card com quem começou (no mesmo minuto, fica quem comentou primeiro).
- O token do Jira não entra na caixa: só o `equipe jira`, fora dela, fala com o Jira.

Para rodar sozinho em horários fixos, basta uma linha no cron (`crontab -e`). Por exemplo, de segunda a sexta, às 8h e às 13h:

```
0 8,13 * * 1-5 ~/.local/bin/equipe jira >> ~/.equipe/jira.log 2>&1
```

O cron não precisa de terminal aberto, mas o computador precisa estar ligado (e o Docker rodando) na hora. Se estiver desligado, aquela rodada não acontece, e a próxima pega tudo o que ficou. Se ele desligar no meio de um card, a próxima rodada continua de onde parou.

**VPN no Linux:** algumas VPNs (o FortiClient, por exemplo) deixam a caixa sem internet. O `equipe configurar --checar` avisa, e o `equipe configurar` oferece a saída: a caixa usar a rede do computador (`EQUIPE_REDE=host` nos segredos). O preço é que a caixa também enxerga os serviços abertos só no computador (os do localhost).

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

### Usando o Rodrigues

```mermaid
flowchart TD
    A["você: /rodrigues tarefa (e vai fazer outra coisa)"] --> B["caixa Docker: clona o repo, cria a branch e instala o projeto"]
    B --> C{"a tarefa está clara?"}
    C -->|não| X["fim: diz o que faltou"]
    C -->|sim| D["Rodrigues planeja sozinho e anota as decisões"]
    D --> E{"tem próxima etapa?"}
    E -->|não| Z["fim: push e PRs (do fluxo do repo ou do seu padrão), com as decisões que tomou"]
    E -->|sim| F["Westim → conferir → Ohara → Soares"]
    F -->|aprovou| J["commit"]
    J --> E
    F -->|3 voltas reprovado| K["última tentativa, de outro jeito, com esforço alto"]
    K -->|passou| J
    K -->|não passou| P["pula a etapa e anota no PR"]
    P --> E
```

### Pelo Jira

```mermaid
flowchart TD
    A["equipe jira (na mão ou pelo cron)"] --> B{"já tem uma rodada rodando?"}
    B -->|sim| N["não faz nada"]
    B -->|não| C["busca os cards atribuídos à conta do perfil"]
    C --> D{"em que pé está o próximo card?"}
    D -->|"já feito, ou esperando resposta"| D
    D -->|"parou no meio"| R["continua a caixa de onde parou"]
    D -->|"novo, ou responderam a pergunta"| E{"sabe o repo?"}
    E -->|"link no card, ou o Claude tem certeza"| F["comenta que começou"]
    E -->|não| Q["pergunta o repo no card"]
    Q --> D
    F --> G["caixa Docker + Rodrigues (o fluxo acima)"]
    R --> G
    G -->|"o limite acabou"| P["comenta a pausa e para a rodada"]
    G --> H["comenta o resultado: os PRs e as decisões, ou o que faltou; move o card"]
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
	ultima_tentativa(ultima_tentativa)
	pular(pular)
	entregar(entregar)
	fim(fim)
	__end__([<p>__end__</p>]):::last
	__start__ --> preparar;
	commit -.-> pausa;
	commit -.-> proxima_etapa;
	commit -.-> pular;
	commit -.-> ultima_tentativa;
	commit -.-> westim;
	conferir -.-> ohara;
	conferir -.-> pausa;
	conferir -.-> pular;
	conferir -.-> ultima_tentativa;
	conferir -.-> westim;
	entregar --> fim;
	ohara -.-> pausa;
	ohara -.-> pular;
	ohara -.-> soares;
	ohara -.-> ultima_tentativa;
	ohara -.-> westim;
	pausa -.-> fim;
	pausa -.-> proxima_etapa;
	pausa -.-> westim;
	preparar --> proxima_etapa;
	proxima_etapa -.-> entregar;
	proxima_etapa -.-> fim;
	proxima_etapa -.-> westim;
	pular --> proxima_etapa;
	soares -.-> commit;
	soares -.-> pausa;
	soares -.-> pular;
	soares -.-> ultima_tentativa;
	soares -.-> westim;
	ultima_tentativa --> westim;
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
| `equipe/rodrigues.py` | o planejador que trabalha sozinho, com o porteiro |
| `equipe/entrega.py` | push, PRs e o resumo, no modo sozinho |
| `equipe/caixa.py` e `docker/Dockerfile` | a caixa Docker: uma por tarefa |
| `equipe/configurar.py` | a configuração da primeira vez |
| `equipe/jira.py` | o Jira: a fila de cards, o repo de cada um e os comentários |

Dentro de uma etapa, cada agente continua a própria conversa, então na segunda volta ele não relê o repo. Se o limite da assinatura acabar no meio, o motor para, guarda o estado e depois continua de onde parou.

Para testar o grafo sem gastar nada:

```
bin/equipe rodar exemplos/plano_exemplo.json --falso --repo /tmp/qualquer
```
