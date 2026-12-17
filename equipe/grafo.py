"""O motor: o estado, os nós e as setas.

    START → preparar → proxima_etapa ─ acabou ─→ (sozinho: entregar) → fim → END
                            │ tem etapa
                            ↓
          westim → conferir → ohara → soares → commit → (volta para proxima_etapa)
            ↑         │         │        │        │
            └─────────┴─────────┴────────┴────────┘  reprovou e ainda não deu 3 voltas
                      │ já deu 3 voltas
                      ├─ modo com_voce → pausa: você escolhe tentar / pular / parar
                      └─ modo sozinho  → ultima_tentativa (outro jeito, esforço alto) → se falhar de novo: pular

- conferir: roda lint/tipos/testes do repo e sobe o app (código, sem IA).
- commit: commita só os arquivos da etapa. Se um hook do repo recusar, conta como reprovação.
- pular: guarda as mudanças da etapa num .patch e limpa o repo para a próxima.
- entregar (só no modo sozinho): push, PRs e resumo. Nunca merge.

O grafo não sabe quem são os agentes de verdade: recebe tudo pronto em Pecas.
"""

import operator
from dataclasses import dataclass
from typing import Annotated, Callable, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

LIMITE_VOLTAS = 3


class Estado(TypedDict, total=False):
    plano: dict                            # o plano inteiro (formato em plano.py)
    modo: Literal["com_voce", "sozinho"]   # encaixe 2: com_voce pausa e pergunta; sozinho nunca pausa
    repo: str                              # pasta onde os agentes trabalham
    execucao: str                          # id desta execução (também é o thread_id do LangGraph)
    falso: bool                            # True = agentes de mentira, para testar sem gastar
    etapa: int                             # posição da etapa atual em plano["etapas"] (começa em -1)
    voltas: int                            # quantas vezes o Westim já rodou nesta etapa
    passou: bool                           # a última checagem passou?
    feedback: str                          # por que reprovou (o Westim lê na volta seguinte)
    decisao: str                           # a sua resposta na pausa: tentar / pular / parar
    ultima_tentativa: bool                 # modo sozinho: a etapa já está na última tentativa?
    # Annotated + operator.add = "junta na lista" em vez de substituir:
    # o nó devolve {"historico": [item]} e o LangGraph faz lista_antiga + [item].
    historico: Annotated[list[dict], operator.add]   # tudo o que cada agente e cada passo devolveu
    concluidas: Annotated[list[int], operator.add]   # ids das etapas commitadas
    puladas: Annotated[list[int], operator.add]      # ids das etapas puladas


@dataclass
class Pecas:
    """Tudo o que o motor chama de fora. Trocar uma peça não mexe no grafo."""

    westim: Callable[[dict, Estado], dict]     # (etapa, estado) → {"resumo", "arquivos", ...}
    ohara: Callable[[dict, Estado], dict]      # (etapa, estado) → {"passou", "motivo", ...}
    soares: Callable[[dict, Estado], dict]     # (etapa, estado) → {"passou", "motivo", ...}
    preparar: Callable[[Estado], dict]         # (estado) → confere o repo e vai para a branch: {"branch", "base"}
    conferir: Callable[[dict, Estado], dict]   # (etapa, estado) → verificação + sobe o app: {"passou", "motivo", "arquivos"}
    commitar: Callable[[dict, Estado], dict]   # (etapa, estado) → {"passou", "motivo", "hash"}
    limpar: Callable[[dict, Estado], list]     # (etapa, estado) → põe de lado o que os testes deixaram no repo
    descartar: Callable[[dict, Estado], str | None]  # (etapa, estado) → etapa pulada: guarda as mudanças num .patch
    entregar: Callable[[Estado], dict]         # encaixe 5: (estado) → push, PRs e resumo (modo sozinho)
    avisar: Callable[..., None]                # encaixe 3: (evento, **dados) → terminal; na v2, Jira


def montar_grafo(pecas: Pecas, checkpointer=None):
    def etapa_atual(estado: Estado) -> dict:
        return estado["plano"]["etapas"][estado["etapa"]]

    def onde(estado: Estado) -> dict:
        """Dados de "em que etapa estamos", que vão para o avisador."""
        return {"etapa": etapa_atual(estado), "n": estado["etapa"] + 1, "total": len(estado["plano"]["etapas"])}

    def rodar(nome: str, funcao: Callable, estado: Estado, volta: int) -> dict:
        """Chama uma peça, avisando antes e depois (com tempo e custo, quando é IA)."""
        pecas.avisar("trabalhando", agente=nome, volta=volta, **onde(estado))
        saida = funcao(etapa_atual(estado), estado)
        if "custo_usd" in saida:
            pecas.avisar("feito", agente=nome, segundos=saida["duracao_s"], custo=saida["custo_usd"], **onde(estado))
        return saida

    def registro(nome: str, estado: Estado, saida: dict) -> dict:
        return {"etapa": etapa_atual(estado)["id"], "agente": nome, "volta": estado["voltas"], **saida}

    # ---------- nós ----------

    def preparar(estado: Estado) -> dict:
        info = pecas.preparar(estado)
        pecas.avisar("preparado", **info)
        if info["branch"] != estado["plano"]["branch"]:  # o nome já existia no remoto: ganhou um -2
            return {"plano": {**estado["plano"], "branch": info["branch"]}}
        return {}

    def proxima_etapa(estado: Estado) -> dict:
        return {"etapa": estado["etapa"] + 1, "voltas": 0, "feedback": "", "ultima_tentativa": False}

    def westim(estado: Estado) -> dict:
        volta = estado["voltas"] + 1
        if volta == 1 and not estado.get("ultima_tentativa"):
            pecas.avisar("etapa", **onde(estado))
        sobras = pecas.limpar(etapa_atual(estado), estado)  # o que a Ohara e o Soares deixaram na volta anterior
        if sobras:
            pecas.avisar("sobras", arquivos=sobras, **onde(estado))
        saida = rodar("westim", pecas.westim, estado, volta)
        return {"voltas": volta, "historico": [{**registro("westim", estado, saida), "volta": volta}]}

    def checar(nome: str, funcao: Callable, estado: Estado) -> dict:
        """O que conferir, Ohara, Soares e commit têm em comum: passam ou reprovam com um motivo."""
        saida = rodar(nome, funcao, estado, estado["voltas"])
        if saida["passou"]:
            return {"passou": True, "historico": [registro(nome, estado, saida)]}
        pecas.avisar("reprovou", agente=nome, motivo=saida["motivo"], **onde(estado))
        return {"passou": False, "feedback": f"{nome}: {saida['motivo']}", "historico": [registro(nome, estado, saida)]}

    def conferir(estado: Estado) -> dict:
        return checar("conferir", pecas.conferir, estado)

    def ohara(estado: Estado) -> dict:
        return checar("ohara", pecas.ohara, estado)

    def soares(estado: Estado) -> dict:
        return checar("soares", pecas.soares, estado)

    def commit(estado: Estado) -> dict:
        saida = checar("commit", pecas.commitar, estado)
        if saida["passou"]:
            hash_ = saida["historico"][0]["hash"]
            pecas.avisar("aprovada", hash=hash_, **onde(estado))
            saida["concluidas"] = [etapa_atual(estado)["id"]]
        return saida

    def pausa(estado: Estado) -> dict:
        etapa = etapa_atual(estado)
        # interrupt() congela o grafo aqui e devolve a pergunta para quem chamou.
        # Quando você responde (Command(resume="pular")), este nó roda de novo desde o começo,
        # e aí o interrupt() devolve a sua resposta em vez de parar.
        decisao = interrupt({
            "etapa": etapa["id"],
            "titulo": etapa["titulo"],
            "voltas": estado["voltas"],
            "motivo": estado["feedback"],
            "opcoes": ["tentar", "pular", "parar"],
        })
        if decisao == "tentar":
            return {"decisao": decisao, "voltas": 0}  # mais 3 voltas; o feedback continua lá
        if decisao == "pular":
            patch = pecas.descartar(etapa, estado)
            pecas.avisar("pulada", motivo="você mandou pular", patch=patch, **onde(estado))
            return {"decisao": decisao, "puladas": [etapa["id"]]}
        return {"decisao": decisao}

    def ultima_tentativa(estado: Estado) -> dict:
        pecas.avisar("ultima_tentativa", **onde(estado))
        return {"ultima_tentativa": True}

    def pular(estado: Estado) -> dict:
        patch = pecas.descartar(etapa_atual(estado), estado)
        pecas.avisar("pulada", motivo=estado["feedback"], patch=patch, **onde(estado))
        return {"puladas": [etapa_atual(estado)["id"]]}

    def entregar(estado: Estado) -> dict:
        pecas.avisar("entregue", **pecas.entregar(estado))
        return {}

    def fim(estado: Estado) -> dict:
        pecas.avisar(
            "fim",
            concluidas=estado["concluidas"],
            puladas=estado["puladas"],
            total=len(estado["plano"]["etapas"]),
            parou=estado.get("decisao") == "parar",
            custo=sum(h.get("custo_usd", 0) for h in estado["historico"]),
        )
        return {}

    # ---------- setas com regra (o seu código decide, não a IA) ----------

    def tem_etapa(estado: Estado) -> str:
        if estado["etapa"] < len(estado["plano"]["etapas"]):
            return "westim"
        return "entregar" if estado["modo"] == "sozinho" else "fim"

    def reprovado(estado: Estado) -> str:
        if estado["voltas"] < LIMITE_VOLTAS:
            return "westim"
        if estado["modo"] == "com_voce":
            return "pausa"
        return "pular" if estado.get("ultima_tentativa") else "ultima_tentativa"

    def seguir_para(proximo: str) -> Callable[[Estado], str]:
        """Passou → vai para `proximo`. Reprovou → volta para o Westim, pausa ou pula."""
        return lambda estado: proximo if estado["passou"] else reprovado(estado)

    def depois_da_pausa(estado: Estado) -> str:
        return {"tentar": "westim", "pular": "proxima_etapa", "parar": "fim"}[estado["decisao"]]

    # ---------- montagem ----------

    g = StateGraph(Estado)
    for nome, no in [
        ("preparar", preparar), ("proxima_etapa", proxima_etapa), ("westim", westim),
        ("conferir", conferir), ("ohara", ohara), ("soares", soares), ("commit", commit),
        ("pausa", pausa), ("ultima_tentativa", ultima_tentativa), ("pular", pular),
        ("entregar", entregar), ("fim", fim),
    ]:
        g.add_node(nome, no)

    reprovacao = ["westim", "pausa", "ultima_tentativa", "pular"]
    g.add_edge(START, "preparar")
    g.add_edge("preparar", "proxima_etapa")
    g.add_conditional_edges("proxima_etapa", tem_etapa, ["westim", "entregar", "fim"])
    g.add_edge("westim", "conferir")
    g.add_conditional_edges("conferir", seguir_para("ohara"), ["ohara", *reprovacao])
    g.add_conditional_edges("ohara", seguir_para("soares"), ["soares", *reprovacao])
    g.add_conditional_edges("soares", seguir_para("commit"), ["commit", *reprovacao])
    g.add_conditional_edges("commit", seguir_para("proxima_etapa"), ["proxima_etapa", *reprovacao])
    g.add_conditional_edges("pausa", depois_da_pausa, ["westim", "proxima_etapa", "fim"])
    g.add_edge("ultima_tentativa", "westim")
    g.add_edge("pular", "proxima_etapa")
    g.add_edge("entregar", "fim")
    g.add_edge("fim", END)

    return g.compile(checkpointer=checkpointer)
