"""O pedido que cada agente recebe a cada chamada.

As regras fixas (quem ele é, como trabalha) estão em regras/*.md e vão no system prompt.
Aqui entra o contexto: a história, o plano, os padrões do repo e a etapa da vez.
Na volta seguinte da mesma etapa, o agente continua a conversa anterior: aí ele só recebe o que mudou.
"""

from pathlib import Path


def _lista(itens: list[str], vazio: str = "(nenhum)") -> str:
    return "\n".join(f"- {i}" for i in itens) or vazio


def contexto(etapa: dict, estado: dict) -> str:
    plano = estado["plano"]
    total = len(plano["etapas"])
    n = next(i for i, e in enumerate(plano["etapas"], 1) if e["id"] == etapa["id"])

    linhas_plano = []
    for e in plano["etapas"]:
        if e["id"] == etapa["id"]:
            marca = "  ← ESTA ETAPA"
        elif e["id"] in estado["concluidas"]:
            marca = " (feita e commitada)"
        elif e["id"] in estado["puladas"]:
            marca = " (pulada)"
        else:
            marca = ""
        linhas_plano.append(f"{e['id']}. {e['titulo']}{marca}")

    p = plano["padroes"]
    arquivos = "\n".join(f"- `{a['caminho']}`: {a['o_que']}" for a in etapa["arquivos"])
    decisoes = f"\n## Decisões do planejamento\n{_lista(plano['decisoes'])}\n" if plano["decisoes"] else ""

    return f"""# Tarefa: {plano['tarefa']}

## História (o pedido original)
{plano['historia']}

## Objetivo final
{plano['objetivo']}
{decisoes}
## Plano (cada etapa vira um commit)
{chr(10).join(linhas_plano)}

## Padrões deste repo
**Stack e versões:** {p['stack']}

**Organização:** {p['organizacao']}

**Como o time escreve:** {p['codigo']}

**Nomes:** {p['nomes']}

**Testes:** {p['testes']}

**Arquivos de referência:**
{_lista(p['referencias'])}

## Esta etapa ({n} de {total}): {etapa['titulo']}
**Objetivo:** {etapa['objetivo']}

**Arquivos:**
{arquivos}

**Pronto quando:**
{_lista(etapa['pronto_quando'])}

**Casos de borda:**
{_lista(etapa['casos_de_borda'])}

**Atenção:**
{_lista(etapa['atencao'])}
"""


def _app(estado: dict) -> str:
    ambiente = estado["plano"]["ambiente"]
    servicos = _lista([f"{s['nome']}: {s['url']}" for s in ambiente["servicos"]], "(não há app para subir)")
    acesso = ambiente["acesso"] or "não precisa de login"
    return f"**App rodando:**\n{servicos}\n\n**Acesso:** {acesso}"


def _relatorio_westim(westim: dict) -> str:
    return f"""## O que o Westim fez
{westim['resumo']}

**Arquivos:** {', '.join(westim['arquivos']) or '(nenhum)'}

**Decisões que ele tomou sozinho:**
{_lista(westim['decisoes'])}"""


def _relatorio_ohara(ohara: dict) -> str:
    testes = _lista([f"[{t['resultado']}] {t['caso']}" for t in ohara["testes"]])
    return f"""## O que a Ohara testou
{ohara['resumo']}

{testes}"""


# ---------- Westim ----------

def westim(etapa: dict, estado: dict) -> str:
    verificacao = _lista(estado["plano"]["ambiente"]["verificacao"], "(o repo não tem comandos de verificação)")
    return f"""{contexto(etapa, estado)}
## Para você, Westim
{etapa['instrucoes']['westim']}

**Verificação do repo (rode antes de entregar):**
{verificacao}

Implemente esta etapa. Quando terminar, responda no formato pedido."""


def westim_de_novo(estado: dict) -> str:
    return f"""A etapa voltou reprovada. O motivo:

{estado['feedback']}

Corrija e responda de novo no formato pedido."""


def westim_ultima_tentativa(etapa: dict, estado: dict, motivos: list[str]) -> str:
    reprovacoes = "\n\n".join(f"Volta {i}:\n{m}" for i, m in enumerate(motivos, 1))
    return f"""{westim(etapa, estado)}

## Última tentativa
Outra conversa já tentou esta etapa 3 vezes, e todas reprovaram. O código dela ainda está no repo (`git status`, `git diff`).
Os motivos:

{reprovacoes}

Não insista no mesmo caminho: entenda por que não funcionou e resolva de outro jeito. Pode refazer do zero o que for preciso.
Se não passar desta vez, a etapa será pulada."""


# ---------- Ohara ----------

def ohara(etapa: dict, estado: dict, westim: dict, evidencias: Path) -> str:
    return f"""{contexto(etapa, estado)}
{_relatorio_westim(westim)}

## Para você, Ohara
{etapa['instrucoes']['ohara']}

{_app(estado)}

**Pasta de evidências:** {evidencias}
Salve os prints nela, com o caminho completo no nome (ex.: {evidencias}/bug-1-lista-vazia.png).

Teste esta etapa e responda no formato pedido."""


def ohara_de_novo(estado: dict, westim: dict) -> str:
    return f"""A etapa voltou para o Westim por este motivo:

{estado['feedback']}

Ele corrigiu: {westim['resumo']}

Teste de novo: os bugs que você tinha achado (se havia), o que mudou e uma regressão rápida do resto da etapa. O app foi reiniciado com o código novo. Responda de novo no formato pedido."""


# ---------- Soares ----------

def soares(etapa: dict, estado: dict, westim: dict, ohara: dict) -> str:
    return f"""{contexto(etapa, estado)}
{_relatorio_westim(westim)}

{_relatorio_ohara(ohara)}

## Para você, Soares
{etapa['instrucoes']['soares']}

{_app(estado)}

Revise esta etapa e responda no formato pedido."""


def soares_de_novo(estado: dict, westim: dict, ohara: dict) -> str:
    return f"""A etapa voltou para o Westim por este motivo:

{estado['feedback']}

Ele corrigiu: {westim['resumo']}

A Ohara testou de novo: {ohara['resumo']}

Revise de novo: o que você tinha apontado (se apontou algo) e o que mudou. O app foi reiniciado com o código novo. Responda de novo no formato pedido."""
