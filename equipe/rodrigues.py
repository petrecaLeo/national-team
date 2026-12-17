"""Rodrigues: o planejador que trabalha sozinho e nunca pergunta.

Usa o mesmo guia do Deutner (regras/planejador.md). A diferença é que, numa dúvida, ele decide e anota
em `decisoes`. Num repo sem fluxo de entrega anotado, os PRs seguem o padrão do `equipe configurar`. Antes de planejar, faz de porteiro: se a tarefa estiver vaga demais para um plano honesto,
ele não inventa e diz exatamente o que faltou.

É uma chamada só ao Claude (Opus, esforço xhigh), que devolve o veredito do porteiro e o plano no formato
validado. Se o plano vier fora do formato, ele recebe os erros e corrige uma vez, na mesma conversa.
"""

import subprocess

from pydantic import ValidationError

from . import caixa
from .agentes import carregar
from .claude import ErroClaude, chamar_claude
from .plano import Plano

FERRAMENTAS = [
    "Read", "Glob", "Grep",
    "Bash(git log *)", "Bash(git show *)", "Bash(git branch *)", "Bash(git status *)",
    "Bash(git rev-parse *)", "Bash(git symbolic-ref *)", "Bash(git ls-files *)", "Bash(gh pr list *)",
    "Write(.equipe/**)", "Edit(.equipe/**)",  # escreve só o estudo do repo (.equipe/padroes.md)
]


class TarefaVaga(Exception):
    """O porteiro recusou: a tarefa não tem informação suficiente para um plano honesto."""

    def __init__(self, faltou: list[str]):
        super().__init__("; ".join(faltou))
        self.faltou = faltou


def planejar(tarefa: str, repo: str) -> tuple[dict, dict]:
    """Devolve (plano, gasto). Levanta TarefaVaga se o porteiro recusar."""
    ag = carregar("planejador")
    schema = {
        "type": "object",
        "properties": {
            "clara": {"type": "boolean", "description": "A tarefa tem informação suficiente para um plano honesto?"},
            "faltou": {"type": "array", "items": {"type": "string"}, "description": "Se não está clara: o que exatamente falta saber"},
            "fluxo_anotado": {"type": "boolean", "description": "O .equipe/padroes.md tem o fluxo de entrega anotado (de onde a branch sai e para onde vão os PRs)?"},
            "plano": _sem_referencias(Plano.model_json_schema()),
        },
        "required": ["clara", "faltou", "fluxo_anotado"],
    }
    r = chamar_claude(
        _pedido(tarefa), modelo=ag.modelo, esforco=ag.esforco, regras=ag.regras,
        ferramentas=FERRAMENTAS, schema=schema, pasta=repo,
    )
    gasto = {"custo_usd": r.custo_usd, "duracao_s": r.duracao_s}
    if not r.dados:
        raise ErroClaude(f"o Rodrigues não devolveu o JSON pedido: {r.texto[:300]}")
    if not r.dados["clara"]:
        raise TarefaVaga(r.dados["faltou"] or ["a tarefa está vaga, mas o Rodrigues não disse o que falta"])

    anotado = r.dados.get("fluxo_anotado", True)
    try:
        return _com_padrao(Plano.model_validate(r.dados.get("plano") or {}).model_dump(), anotado, repo), gasto
    except ValidationError as erro:
        # Uma chance de corrigir, continuando a mesma conversa (ele não precisa estudar o repo de novo).
        r2 = chamar_claude(
            f"O plano veio fora do formato. Corrija só o que estes erros apontam e devolva de novo:\n\n{erro}",
            modelo=ag.modelo, esforco=ag.esforco, regras=ag.regras, ferramentas=FERRAMENTAS,
            schema=schema, retomar_sessao=r.sessao, pasta=repo,
        )
        gasto = {"custo_usd": gasto["custo_usd"] + r2.custo_usd, "duracao_s": gasto["duracao_s"] + r2.duracao_s}
        try:
            return _com_padrao(Plano.model_validate((r2.dados or {}).get("plano") or {}).model_dump(), anotado, repo), gasto
        except ValidationError as erro2:
            raise ErroClaude(f"o plano do Rodrigues continuou fora do formato:\n{erro2}")


def _com_padrao(plano: dict, fluxo_anotado: bool, repo: str) -> dict:
    """Repo sem fluxo anotado: os PRs vão para o padrão que a pessoa escolheu no `equipe configurar`.

    Feito no código, e não pelo Claude, para o padrão valer sempre do mesmo jeito.
    """
    if fluxo_anotado:
        return plano
    entrega = plano["entrega"]
    principal = _branch_principal(repo) or entrega["sai_de"]
    entrega["prs_para"] = list(dict.fromkeys(principal if b == "principal" else b for b in caixa.prs_padrao()))
    destino = f"PR para {' e '.join(entrega['prs_para'])}" if entrega["prs_para"] else "só o push, sem PR"
    plano["decisoes"].append(f"Este repo não tem fluxo de entrega anotado, então segui o seu padrão do configurar: {destino}.")
    return plano


def _branch_principal(repo: str) -> str:
    """A branch padrão do remoto (origin/HEAD → main). Vazio se o clone não souber."""
    r = subprocess.run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=repo, capture_output=True, text=True)
    return r.stdout.strip().split("/", 1)[-1] if r.returncode == 0 else ""


def _pedido(tarefa: str) -> str:
    return f"""Você é o Rodrigues, o planejador que trabalha sozinho. Siga o guia de planejamento (no seu system prompt) como Rodrigues: ninguém vai responder perguntas.

## A tarefa, como veio
{tarefa}

## O que fazer
1. **Porteiro:** a tarefa tem informação suficiente para um plano honesto? Detalhes que o código ou o bom senso resolvem não contam: decida (o que muda o que quem pediu vai ver vai em `decisoes`; o técnico, nas instruções da etapa). Conta o que muda o resultado e só quem pediu sabe (ex.: uma regra de negócio sem pista nenhuma no código). Se faltar, responda `clara: false` e liste em `faltou` exatamente o que falta saber, sem plano.
2. Se estiver clara: estude o repo (reaproveite e atualize `.equipe/padroes.md`), planeje e responda `clara: true`, `faltou: []` e o `plano` completo.

## Lembretes
- O fluxo de entrega sai só do que está anotado no `.equipe/padroes.md`, e `fluxo_anotado` diz se ele está lá. Se não houver nada anotado: `fluxo_anotado: false`, `sai_de` é a branch padrão do repo e `prs_para` fica vazio. O motor completa com o padrão que a pessoa escolheu, e anota isso sozinho: não ponha a falta em `decisoes`.
- `ambiente`: descubra no repo como instalar num clone novo, como subir cada serviço (comando, pasta, URL que responde) e os comandos de verificação que o time já usa.
- A `historia` é a tarefa exatamente como veio acima."""


def _sem_referencias(schema: dict) -> dict:
    """Troca os $ref do schema do pydantic pela definição, para o --json-schema não depender deles."""
    definicoes = schema.get("$defs", {})

    def resolver(no):
        if isinstance(no, dict):
            if "$ref" in no:
                return resolver(definicoes[no["$ref"].split("/")[-1]])
            return {k: resolver(v) for k, v in no.items() if k != "$defs"}
        if isinstance(no, list):
            return [resolver(v) for v in no]
        return no

    return resolver(schema)
