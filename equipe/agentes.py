"""Os agentes de verdade. Cada um é um `claude -p` com:
- as regras e as ferramentas do seu regras/<nome>.md;
- o pedido montado em prompts.py;
- uma resposta em JSON, no formato do schema abaixo.

Dentro da mesma etapa, cada agente continua a própria conversa (--resume): na volta 2, ele
já leu o código e só recebe o que mudou. Isso economiza tokens. Etapa nova = conversa nova.
"""

from dataclasses import dataclass
from pathlib import Path

import yaml

from . import prompts
from .app import pasta_da_execucao
from .claude import ErroClaude, chamar_claude

PASTA = Path(__file__).parent / "regras"
PLAYWRIGHT_MCP = "@playwright/mcp@0.0.87"


@dataclass
class Agente:
    nome: str
    modelo: str
    esforco: str
    esforco_nas_voltas: str | None
    ferramentas: list[str]
    proibidas: list[str]
    mcp: list[str]
    regras: str


def carregar(nome: str) -> Agente:
    """Lê regras/<nome>.md: a parte entre --- é a configuração (YAML), o resto são as regras."""
    _, frente, regras = (PASTA / f"{nome}.md").read_text(encoding="utf-8").split("---", 2)
    meta = yaml.safe_load(frente)
    return Agente(
        nome=nome,
        modelo=meta["modelo"],
        esforco=meta["esforco"],
        esforco_nas_voltas=meta.get("esforco_nas_voltas"),
        ferramentas=meta.get("ferramentas", []),
        proibidas=meta.get("proibidas", []),
        mcp=meta.get("mcp", []),
        regras=regras.strip(),
    )


# ---------- formatos de resposta ----------

_TEXTOS = {"type": "array", "items": {"type": "string"}}

SCHEMA_WESTIM = {
    "type": "object",
    "properties": {
        "resumo": {"type": "string", "description": "O que você fez, em 2 a 5 frases"},
        "arquivos": {**_TEXTOS, "description": "Arquivos criados, alterados ou apagados"},
        "verificacoes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"comando": {"type": "string"}, "passou": {"type": "boolean"}},
                "required": ["comando", "passou"],
            },
        },
        "decisoes": {**_TEXTOS, "description": "Escolhas de código ou de comportamento que o plano não definia e você "
                     "teve que fazer, e por quê. Não liste o que deixou de fazer por regra do seu papel (commit, subir o app) "
                     "nem como trabalhou. Vazio se não houve"},
        "observacoes": {**_TEXTOS, "description": "Problemas fora do escopo que você notou e que valem uma tarefa futura. "
                        "Vazio se não houve"},
    },
    "required": ["resumo", "arquivos", "verificacoes", "decisoes", "observacoes"],
}

SCHEMA_OHARA = {
    "type": "object",
    "properties": {
        "passou": {"type": "boolean"},
        "resumo": {"type": "string", "description": "O veredito em 1 a 3 frases"},
        "testes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "caso": {"type": "string"},
                    "resultado": {"type": "string", "enum": ["passou", "falhou"]},
                    "evidencia": {"type": "string", "description": "Print salvo, resposta do curl ou o que foi observado"},
                },
                "required": ["caso", "resultado", "evidencia"],
            },
        },
        "bugs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string"},
                    "passos": {"type": "string", "description": "Como reproduzir"},
                    "esperado": {"type": "string"},
                    "obtido": {"type": "string"},
                    "gravidade": {"type": "string", "enum": ["alta", "media", "baixa"]},
                    "evidencia": {"type": "string"},
                },
                "required": ["titulo", "passos", "esperado", "obtido", "gravidade", "evidencia"],
            },
        },
        "observacoes": {**_TEXTOS, "description": "Problemas fora do escopo que você notou e que valem uma tarefa futura "
                        "(ex.: um bug que já existia). Não descreva como testou. Vazio se não houve"},
    },
    "required": ["passou", "resumo", "testes", "bugs", "observacoes"],
}

SCHEMA_SOARES = {
    "type": "object",
    "properties": {
        "passou": {"type": "boolean"},
        "resumo": {"type": "string", "description": "O veredito em 1 a 3 frases"},
        "problemas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "arquivo": {"type": "string"},
                    "descricao": {"type": "string"},
                    "sugestao": {"type": "string", "description": "O que fazer"},
                    "obrigatorio": {"type": "boolean", "description": "true = bloqueia o commit"},
                },
                "required": ["arquivo", "descricao", "sugestao", "obrigatorio"],
            },
        },
    },
    "required": ["passou", "resumo", "problemas"],
}


# ---------- os agentes ----------

def westim(etapa: dict, estado: dict) -> dict:
    ag = carregar("westim")
    anterior = _ultimo(estado, etapa, "westim")
    if estado.get("ultima_tentativa") and not (anterior or {}).get("ultima"):
        # Modo sozinho, 3 voltas reprovadas: conversa NOVA (para não insistir no mesmo caminho) e esforço alto.
        motivos = [h["motivo"] for h in estado["historico"] if h["etapa"] == etapa["id"] and h.get("passou") is False]
        prompt = prompts.westim_ultima_tentativa(etapa, estado, motivos)
        d = _rodar(ag, prompt, SCHEMA_WESTIM, etapa, estado, ag.esforco_nas_voltas or ag.esforco, None)
        return {**d, "ultima": True}
    if anterior:  # voltou reprovado: continua a conversa e pensa mais
        prompt, esforco = prompts.westim_de_novo(estado), ag.esforco_nas_voltas or ag.esforco
    else:
        prompt, esforco = prompts.westim(etapa, estado), ag.esforco
    return _rodar(ag, prompt, SCHEMA_WESTIM, etapa, estado, esforco, anterior)


def ohara(etapa: dict, estado: dict) -> dict:
    ag = carregar("ohara")
    anterior = _ultimo(estado, etapa, "ohara")
    w = _ultimo(estado, etapa, "westim")
    if anterior:
        prompt = prompts.ohara_de_novo(estado, w)
    else:
        prompt = prompts.ohara(etapa, estado, w, _evidencias(etapa, estado))
    d = _rodar(ag, prompt, SCHEMA_OHARA, etapa, estado, ag.esforco, anterior)

    if d["passou"]:
        d["motivo"] = d["resumo"]
    else:
        bugs = [
            f"- [{b['gravidade']}] {b['titulo']}\n  passos: {b['passos']}\n  esperado: {b['esperado']}\n  obtido: {b['obtido']}"
            for b in d["bugs"]
        ]
        d["motivo"] = "\n".join([d["resumo"], *bugs])
    return d


def soares(etapa: dict, estado: dict) -> dict:
    ag = carregar("soares")
    anterior = _ultimo(estado, etapa, "soares")
    w, o = _ultimo(estado, etapa, "westim"), _ultimo(estado, etapa, "ohara")
    prompt = prompts.soares_de_novo(estado, w, o) if anterior else prompts.soares(etapa, estado, w, o)
    d = _rodar(ag, prompt, SCHEMA_SOARES, etapa, estado, ag.esforco, anterior)

    obrigatorios = [p for p in d["problemas"] if p["obrigatorio"]]
    d["passou"] = d["passou"] and not obrigatorios  # problema obrigatório sempre reprova
    d["motivo"] = "\n".join(
        [d["resumo"], *(f"- {p['arquivo']}: {p['descricao']} → {p['sugestao']}" for p in obrigatorios)]
    )
    return d


# ---------- por baixo ----------

def _rodar(ag: Agente, prompt: str, schema: dict, etapa: dict, estado: dict, esforco: str, anterior: dict | None) -> dict:
    r = chamar_claude(
        prompt,
        modelo=ag.modelo,
        esforco=esforco,
        regras=ag.regras,
        ferramentas=ag.ferramentas,
        proibidas=ag.proibidas,
        mcp=_mcp(ag, etapa, estado),
        schema=schema,
        retomar_sessao=anterior["sessao"] if anterior else None,
        pasta=estado["repo"],
    )
    if r.dados is None:
        raise ErroClaude(f"o {ag.nome} não devolveu o JSON pedido: {r.texto[:300]}")
    return {**r.dados, "sessao": r.sessao, "custo_usd": r.custo_usd, "duracao_s": r.duracao_s}


def _ultimo(estado: dict, etapa: dict, agente: str) -> dict | None:
    """A última resposta desse agente nesta etapa (com a sessão, para continuar a conversa)."""
    for h in reversed(estado["historico"]):
        if h["etapa"] == etapa["id"] and h["agente"] == agente:
            return h
    return None


def _evidencias(etapa: dict, estado: dict) -> Path:
    pasta = pasta_da_execucao(estado) / f"etapa-{etapa['id']}"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _mcp(ag: Agente, etapa: dict, estado: dict) -> dict | None:
    if "playwright" not in ag.mcp:
        return None
    # --browser chromium: o Chromium do Playwright. Sem isso, o MCP procura o Google Chrome do sistema,
    # que a caixa não tem (e quem instalou só o Chromium também não).
    args = ["-y", PLAYWRIGHT_MCP, "--headless", "--isolated", "--browser", "chromium", "--output-dir", str(_evidencias(etapa, estado))]
    return {"playwright": {"command": "npx", "args": args}}
