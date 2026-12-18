"""Peças de mentira, sem IA e sem git: para testar as setas do grafo sem gastar nada.

Use com `python -m equipe rodar exemplos/plano_exemplo.json --falso`.
Cada etapa do plano de exemplo tem um roteiro: quantas vezes a Ohara e o Soares reprovam antes de aprovar.
"""

import os
import time

from .app import AmbienteComProblema
from .claude import ErroClaude, LimiteAcabou

# id da etapa → quantas vezes cada um reprova antes de aprovar (casa com exemplos/plano_exemplo.json)
ROTEIRO = {
    1: {"ohara": 0, "soares": 0},  # passa de primeira
    2: {"ohara": 1, "soares": 1},  # a Ohara reprova 1x, depois o Soares 1x; passa na 3ª volta
    3: {"ohara": 3, "soares": 0},  # reprova 3x → pausa (com_voce) ou última tentativa, que passa (sozinho)
}


def _vezes(agente: str, etapa: dict, estado: dict) -> int:
    """Quantas vezes esse agente já rodou nesta etapa (conta pelo histórico, que fica salvo)."""
    return sum(1 for h in estado["historico"] if h["etapa"] == etapa["id"] and h["agente"] == agente)


def westim(etapa: dict, estado: dict) -> dict:
    # Para testar o "limite acabou": SIMULAR_LIMITE=2 faz o Westim estourar na etapa 2.
    if os.environ.get("SIMULAR_LIMITE") == str(etapa["id"]):
        raise LimiteAcabou("You've hit your limit · resets 3pm (simulado)")
    # Para testar a luz caindo no meio: SIMULAR_DEMORA=8 faz o Westim levar 8 s em cada etapa.
    time.sleep(float(os.environ.get("SIMULAR_DEMORA", "0")))
    # Para testar uma queda (a rede, a VPN, a API): SIMULAR_ERRO=2 faz o Westim falhar na etapa 2.
    if os.environ.get("SIMULAR_ERRO") == str(etapa["id"]):
        raise ErroClaude("não consegui falar com a API do Claude (simulado)")
    return {"resumo": f"(falso) fiz: {etapa['titulo']}", "arquivos": [], "decisoes": []}


def ohara(etapa: dict, estado: dict) -> dict:
    if _vezes("ohara", etapa, estado) < ROTEIRO.get(etapa["id"], {}).get("ohara", 0):
        return {"passou": False, "motivo": "(falso) o filtro não muda a lista", "resumo": "", "testes": []}
    return {"passou": True, "motivo": "(falso) testei front e back, tudo ok", "resumo": "", "testes": []}


def soares(etapa: dict, estado: dict) -> dict:
    if _vezes("soares", etapa, estado) < ROTEIRO.get(etapa["id"], {}).get("soares", 0):
        return {"passou": False, "motivo": "(falso) a validação da data está duplicada"}
    return {"passou": True, "motivo": "(falso) código ok"}


def preparar(estado: dict) -> dict:
    return {"branch": estado["plano"]["branch"], "base": "(falso)"}


def conferir(etapa: dict, estado: dict) -> dict:
    return {"passou": True, "motivo": "", "arquivos": ["(falso)"]}


def commitar(etapa: dict, estado: dict) -> dict:
    return {"passou": True, "motivo": "", "hash": "(falso)"}


def limpar(etapa: dict, estado: dict) -> list:
    return []


def descartar(etapa: dict, estado: dict) -> None:
    return None


def entregar(estado: dict) -> dict:
    if os.environ.get("SIMULAR_PUSH") == "falha":  # como a entrega de verdade quando o push falha
        raise AmbienteComProblema("o push falhou: could not resolve host github.com (simulado)")
    return {"branch": estado["plano"]["branch"], "push": False, "prs": [], "comando": None,
            "erro": "(falso) não entreguei nada", "resumo": "(falso)"}
