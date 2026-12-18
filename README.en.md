# national team

[Português](README.md) · **English**

A team of agents for Claude Code that works in any repo like people on your team.

You tell **Deutner** the task. He studies the repo, clears up questions with you and writes a plan in steps, where each step becomes a commit. Then the team runs it in the background: **Westim** develops, **Ohara** tests end to end and **Soares** reviews.

If you'd rather not talk, call **Rodrigues**: he plans on his own, decides whatever is missing and writes down his decisions, and at the end he pushes and opens the PRs. He can run in a Docker box, on a clone of the repo, while you keep working, and he can pick up Jira cards on his own. A [LangGraph](https://github.com/langchain-ai/langgraph) graph coordinates everything: code, not AI. It decides the order, how many rounds each step gets and when to stop.

| Agent | Role | Model | Effort |
|---|---|---|---|
| Deutner | Plans with you (Claude Code skill) | your session's | your session's (recommended: `xhigh`) |
| Westim | Dev: follows the repo's patterns, no reinventing | Sonnet 5.5 | `medium`, and `high` when a step comes back rejected |
| Ohara | QA: browser (Chromium via Playwright), curl, Newman, responsive layouts, edge cases | Sonnet 5.5 | `medium` |
| Soares | Reviewer: thinks like whoever asked for the task | Opus 5.5 | `medium` |
| Rodrigues | Planner who works alone and never asks | Opus 5.5 | `xhigh` |

Each agent's rules are in [`equipe/regras/`](equipe/regras/) (in Portuguese).

## Install

```
/plugin marketplace add petrecaLeo/national-team
/plugin install national-team@national-team
```

What the machine needs:
- **Claude Code, logged in.** The agents run with `claude -p` and use your subscription (each call shows the equivalent API cost).
- **git** and **[uv](https://docs.astral.sh/uv/)**. The first time, uv installs the engine's dependencies.
- **Node 18+ and Playwright's Chromium**, for Ohara: `npx playwright install chromium`.
- For Rodrigues in the box: **Docker**. Type `/configurar` in Claude Code: it checks what's missing and explains the secrets step.

The agents, the commands and the messages are in Portuguese. You can write tasks in English.

### Accounts

- **Deutner (in your folder):** nothing to set up. The agents use the Claude Code login of whoever called them, and usage comes out of that person's limit.
- **Docker box:** the box doesn't have your login, so it needs stored credentials. You run `equipe configurar` in your terminal (the tokens never go through the conversation with Claude), and it stores them in `~/.equipe/segredos.env`, which only your user can read:
  - **Claude:** a token from your subscription (`claude setup-token`), which uses your limit; or an API key, which is pay as you go. The token is personal: each person generates their own. For a team robot, use a company API key.
  - **GitHub:** a token, to clone, push and open PRs.
  - **The name and e-mail** that sign the commits.
  - **Jira (optional):** the address, the e-mail and a token of the account that will pick up the cards. See [Jira](#jira).

  You set it up once and it works for every repo. To change a secret, run `equipe configurar` again: Enter keeps what's already stored.

  If you use another account in some repos (for example, work ones), create a profile for it: `equipe configurar --perfil trabalho`. It asks for that profile's accounts and which GitHub repo owners it covers (the user or the organization, as in `github.com/<owner>/repo`), and it suggests the ones the GitHub token can see. The box switches on its own, by repo owner: it uses the profile in those owners' repos and the default everywhere else. To force a profile: `equipe caixa <repo> --perfil trabalho`. `equipe configurar --checar` shows the profiles and which repos each one covers.

## Use

```
/deutner I want to filter the orders list by date range
```

The skill's full name is `/national-team:deutner`. You only need it if another plugin also has a `deutner` skill.

He talks with you, shows the plan and, when you say "go", starts the team: in your folder, or in the Docker box if it's set up. Ask "how's it going?" whenever you want. If a step gets stuck after 3 rounds, he asks whether to try again, skip it or stop.

```
/rodrigues I want pagination on the orders list, 20 per page
```

Rodrigues doesn't ask anything. Before planning, he acts as a gatekeeper: if the task is too vague, he doesn't make things up and says what's missing. If a step gets stuck, he makes one last attempt, a different way; if that fails, he skips the step, saves its changes in a `.patch` and notes it. At the end, he pushes and opens the PRs. If the repo's delivery flow hasn't been written down yet, he doesn't open a PR and leaves you the command ready.

The team works on a new branch, in the repo's folder, and needs a clean tree to start.

The branch comes off the repo's base branch (usually main, never stg). At the end, Deutner offers to push and open PRs to the target branches (for example, stg and main). On the first task in each repo, he finds that flow in old PRs and in the CI and confirms it with you. In a repo without a written-down flow (for example, one only Rodrigues has worked on), the default you chose in `equipe configurar` applies: the main branch, stg, both or none. If the repo doesn't have one of those branches, its PR is skipped, with a notice. The team never merges: steps like deploying stg by hand stay with you. Everything the team keeps lives in `.equipe/`, which the engine keeps out of git by itself, through `.git/info/exclude`:

| File | What it holds |
|---|---|
| `padroes.md` | the repo study, reused across tasks |
| `planos/` | the plans |
| `execucoes/<id>/` | the log, Ohara's screenshots and the app's logs |
| `equipe.db` | the graph state, to pick up where it stopped |

### Jira

```
equipe jira --so-listar   # shows the queue and where each card stands, without doing anything
equipe jira               # does the cards, one at a time
```

With Jira turned on in a profile (in `equipe configurar`), the team picks up the cards assigned to the token's account. Ideally that's a robot account, used only for this: to send a card to the team, just assign it to that account.

- **The repo:** if the card has the GitHub link (or `owner/repo`, for one of the profile's owners), that's the one. If not, a short Claude call compares the card with the profile owners' repos. When it isn't sure, it asks on the card instead of guessing.
- **The comments:** the team comments when it starts and when it finishes, with the PRs, the steps left out, the decisions it made and what's left for you. If information is missing (the repo, or the task is vague), it asks on the card and tries again when someone replies in the comments.
- **The limit:** if the Claude limit runs out midway, the round stops, and the next one picks up where it left off.
- **Outages:** if the machine shuts down midway, the next round resumes where it stopped. If the network, the VPN or the API goes down, the team comments the error and the step it stopped at, and resumes from there once someone replies on the card. If the push fails at the end (after 3 tries), the reply redoes only the push and the PRs.
- **The column:** if you choose a column in `configurar` (e.g. Code Review), the team moves the card there at the end.
- Only one round runs at a time on the machine. For a different card filter, put `JIRA_JQL=...` in the profile file (the default is `assignee = currentUser() AND statusCategory != Done`).
- **One machine per robot account:** a card's box lives on the machine that started it, and the "comecei" (started) comment names that machine. If another machine runs the same account, it leaves the card to the one that started it (within the same minute, the first to comment keeps it).
- The Jira token never enters the box: only `equipe jira`, outside it, talks to Jira.

To run on a schedule, one cron line is enough (`crontab -e`). For example, Monday to Friday at 8am and 1pm:

```
0 8,13 * * 1-5 ~/.local/bin/equipe jira >> ~/.equipe/jira.log 2>&1
```

Cron needs no open terminal, but the computer has to be on (with Docker running) at that time. If it's off, that round is skipped and the next one picks up whatever is left. If it shuts down in the middle of a card, the next round resumes where it stopped.

**VPN on Linux:** some VPNs (FortiClient, for example) leave the box without internet. `equipe configurar --checar` warns about it, and `equipe configurar` offers the way out: the box uses the computer's network (`EQUIPE_REDE=host` in the secrets). The trade-off is that the box also sees services open only on the computer (the localhost ones).

## The flows

### With Deutner

```mermaid
flowchart TD
    A["you: /deutner task"] --> B["Deutner studies the repo and clears up questions with you"]
    B --> C["plan: steps with files, criteria, edge cases and commit"]
    C -->|"go"| D["prepare: new branch"]
    D --> E{"is there a next step?"}
    E -->|yes| F["Westim develops"]
    E -->|no| Z["end: Deutner shows you the summary"]
    F --> G["check: lint, types, tests and start the app"]
    G -->|ok| H["Ohara tests end to end"]
    H -->|passed| I["Soares reviews"]
    I -->|approved| J["step commit"]
    J --> E
    G -->|failed| K{"3 rounds already?"}
    H -->|failed| K
    I -->|rejected| K
    J -->|hook refused| K
    K -->|no| F
    K -->|yes| L["pause: Deutner asks you: try, skip or stop"]
    L -->|try| F
    L -->|skip| E
    L -->|stop| Z
```

### With Rodrigues

```mermaid
flowchart TD
    A["you: /rodrigues task (and go do something else)"] --> B["Docker box: clones the repo, creates the branch and installs the project"]
    B --> C{"is the task clear?"}
    C -->|no| X["end: says what's missing"]
    C -->|yes| D["Rodrigues plans alone and writes down his decisions"]
    D --> E{"is there a next step?"}
    E -->|no| Z["end: push and PRs (from the repo's flow or your default), with the decisions he made"]
    E -->|yes| F["Westim → check → Ohara → Soares"]
    F -->|approved| J["commit"]
    J --> E
    F -->|rejected 3 rounds| K["last attempt, a different way, with high effort"]
    K -->|passed| J
    K -->|didn't pass| P["skips the step and notes it in the PR"]
    P --> E
```

### From Jira

```mermaid
flowchart TD
    A["equipe jira (by hand or by cron)"] --> B{"is a round already running?"}
    B -->|yes| N["does nothing"]
    B -->|no| C["fetches the cards assigned to the profile's account"]
    C --> D{"where does the next card stand?"}
    D -->|"already done, or waiting for a reply"| D
    D -->|"stopped midway"| R["resumes the box where it stopped"]
    D -->|"new, or someone answered the question"| E{"is the repo known?"}
    E -->|"link on the card, or Claude is sure"| F["comments that it started"]
    E -->|no| Q["asks for the repo on the card"]
    Q --> D
    F --> G["Docker box + Rodrigues (the flow above)"]
    R --> G
    G -->|"the limit ran out"| P["comments the pause and stops the round"]
    G --> H["comments the result: the PRs and decisions, or what's missing; moves the card"]
    H --> D
```

### The real graph

Generated from the code with `montar_grafo(...).get_graph().draw_mermaid()`. Dashed arrows depend on a rule.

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

## Inside the engine

The engine is the Python package `equipe/`, and `bin/equipe` runs it in any repo.

| File | What it does |
|---|---|
| `equipe/grafo.py` | the state, the nodes and the arrows |
| `equipe/plano.py` | the plan format (pydantic) |
| `equipe/agentes.py` and `equipe/prompts.py` | each agent: a `claude -p` with its rules, its tools and a JSON answer |
| `equipe/claude.py` | the only function that calls Claude Code: isolates your plugins and MCPs and detects when the limit runs out |
| `equipe/repo.py` and `equipe/app.py` | git, checks and starting the app, no AI |
| `equipe/rodrigues.py` | the planner who works alone, with the gatekeeper |
| `equipe/entrega.py` | push, PRs and the summary, in solo mode |
| `equipe/caixa.py` and `docker/Dockerfile` | the Docker box: one per task |
| `equipe/configurar.py` | the first-time setup |
| `equipe/jira.py` | Jira: the card queue, each card's repo and the comments |

Within a step, each agent continues its own conversation, so on the second round it doesn't reread the repo. If the subscription limit runs out midway, the engine stops, saves the state and later continues where it left off.

To test the graph without spending anything:

```
bin/equipe rodar exemplos/plano_exemplo.json --falso --repo /tmp/anything
```
