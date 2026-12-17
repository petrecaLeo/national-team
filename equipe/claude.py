"""Encaixe 4: a única função que chama o Claude Code (`claude -p`).

Todo agente passa por aqui. A chamada usa o login do Claude Code (a sua assinatura), e não a API.
Se o limite acabar, ela levanta LimiteAcabou; o motor para, e o estado fica salvo.
"""

import json
import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from datetime import datetime


class LimiteAcabou(Exception):
    """O limite da assinatura acabou. O motor para e salva; depois é só retomar."""

    def __init__(self, mensagem: str, volta_em: datetime | None = None):
        super().__init__(mensagem)
        self.volta_em = volta_em


class ErroClaude(Exception):
    """O claude -p falhou por outro motivo (que não é o limite)."""


@dataclass
class Resposta:
    texto: str            # a resposta final, em texto
    dados: dict | None    # o JSON validado, quando a chamada passa um schema
    custo_usd: float      # quanto custaria na API (na assinatura, sai do seu limite)
    duracao_s: float
    sessao: str           # para ver depois o que o agente fez: claude --resume <sessao>
    inicio: dict          # a mensagem de início: modelo, ferramentas, plugins e MCPs que ele carregou


# Frases que o Claude Code usa quando o limite acaba (achadas no binário da versão 2.1.349).
_FRASES_DE_LIMITE = re.compile(
    r"hit your (usage |monthly spend )?limit|usage limit reached|(sonnet|opus) limit|out of usage credits",
    re.IGNORECASE,
)


def montar_comando(
    *,
    modelo: str,
    esforco: str | None = None,
    regras: str | None = None,
    ferramentas: list[str] | None = None,
    proibidas: list[str] | None = None,
    mcp: dict | None = None,
    schema: dict | None = None,
    retomar_sessao: str | None = None,
) -> list[str]:
    """Monta o comando sem rodar nada (dá para conferir antes de gastar)."""
    cmd = [
        "claude", "-p",
        "--output-format", "stream-json", "--verbose",  # uma linha JSON por mensagem
        "--model", modelo,
        # Isolamento: o agente não carrega os seus plugins nem os hooks de usuário (ex.: superpowers),
        # nem os seus MCPs (Jira, Datadog...). Carrega só o que é do repo (CLAUDE.md e .claude/).
        "--setting-sources", "project,local",
        "--strict-mcp-config",
        # Ninguém está olhando: o que precisaria de permissão é negado na hora, sem travar.
        "--permission-prompts", "none",
    ]
    if esforco:
        cmd += ["--effort", esforco]
    if regras:
        cmd += ["--append-system-prompt", regras]
    if ferramentas is not None:
        # --tools: quais ferramentas existem para ele (ex.: o Soares nem enxerga o Edit).
        # --allowedTools: quais rodam sem pedir permissão, com padrões como "Bash(git diff *)".
        # As do MCP (mcp__...) não entram no --tools, que é só para as nativas do Claude Code.
        existem = sorted({f.split("(")[0] for f in ferramentas if not f.startswith("mcp__")})
        cmd += ["--tools", ",".join(existem)]  # lista vazia = "" = nenhuma ferramenta
        if ferramentas:
            cmd += ["--allowedTools", *ferramentas]
    if proibidas:
        # Proibir vence liberar: "Bash" liberado + "Bash(git push *)" proibido = tudo menos push.
        cmd += ["--disallowedTools", *proibidas]
    if mcp:
        cmd += ["--mcp-config", json.dumps({"mcpServers": mcp})]
    if schema:
        cmd += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
    if retomar_sessao:
        # Continua a conversa anterior do agente: ele já leu o código, e o cache aproveita.
        cmd += ["--resume", retomar_sessao]
    return cmd


def chamar_claude(
    prompt: str,
    *,
    modelo: str,
    esforco: str | None = None,
    regras: str | None = None,
    ferramentas: list[str] | None = None,
    proibidas: list[str] | None = None,
    mcp: dict | None = None,
    schema: dict | None = None,
    retomar_sessao: str | None = None,
    pasta: str = ".",
    timeout_s: int = 3600,
    ambiente: dict | None = None,
) -> Resposta:
    cmd = montar_comando(
        modelo=modelo, esforco=esforco, regras=regras, ferramentas=ferramentas,
        proibidas=proibidas, mcp=mcp, schema=schema, retomar_sessao=retomar_sessao,
    )

    # Se a ANTHROPIC_API_KEY estiver no ambiente, o claude -p cobra da API em vez de usar o login.
    # Por isso ela é tirada, a não ser que a pessoa tenha escolhido pagar pela API (equipe configurar).
    env = dict(os.environ if ambiente is None else ambiente)
    if env.get("EQUIPE_USAR_API_KEY") != "1":
        env.pop("ANTHROPIC_API_KEY", None)

    try:
        proc = subprocess.run(
            cmd, input=prompt, capture_output=True, text=True, cwd=pasta, env=env, timeout=timeout_s
        )
    except subprocess.TimeoutExpired:
        raise ErroClaude(f"o claude -p passou de {timeout_s}s e foi interrompido")

    mensagens = [json.loads(linha) for linha in proc.stdout.splitlines() if linha.startswith("{")]
    inicio = next((m for m in mensagens if m.get("type") == "system" and m.get("subtype") == "init"), {})
    fim = next((m for m in reversed(mensagens) if m.get("type") == "result"), None)

    if fim is None:  # nem chegou a rodar (login, flag errada...)
        erro = proc.stderr.strip() or proc.stdout.strip() or f"saiu com código {proc.returncode}"
        if _FRASES_DE_LIMITE.search(erro):
            raise LimiteAcabou(erro, _quando_volta(mensagens))
        raise ErroClaude(erro)

    if fim.get("is_error"):
        erro = fim.get("result") or "; ".join(map(str, fim.get("errors") or [])) or fim.get("subtype", "erro")
        if _FRASES_DE_LIMITE.search(erro) or fim.get("api_error_status") == 429:
            raise LimiteAcabou(erro, _quando_volta(mensagens))
        raise ErroClaude(erro)

    return Resposta(
        texto=fim.get("result", ""),
        dados=fim.get("structured_output"),
        custo_usd=fim.get("total_cost_usd", 0.0),
        duracao_s=fim.get("duration_ms", 0) / 1000,
        sessao=fim.get("session_id", ""),
        inicio=inicio,
    )


def _quando_volta(mensagens: list[dict]) -> datetime | None:
    """Pega o horário em que o limite volta, quando o Claude Code manda um rate_limit_event."""
    for m in reversed(mensagens):
        info = m.get("rate_limit_info") or {}
        quando = info.get("resetsAt") or info.get("resets_at")
        if isinstance(quando, (int, float)):
            return datetime.fromtimestamp(quando / 1000 if quando > 1e12 else quando)
    return None


if __name__ == "__main__":
    import sys

    exemplo = dict(
        modelo="claude-haiku-5-5",
        esforco="low",
        regras="Responda em português, numa frase.",
        ferramentas=["Glob"],
        schema={
            "type": "object",
            "properties": {"arquivos_py": {"type": "integer"}, "resumo": {"type": "string"}},
            "required": ["arquivos_py", "resumo"],
        },
    )
    print("comando:", shlex.join(montar_comando(**exemplo)))

    if "--rodar" not in sys.argv:
        print("\nNão chamei o Claude. Para chamar de verdade (gasta um pouquinho do limite):")
        print("  python -m equipe.claude --rodar")
        sys.exit()

    r = chamar_claude("Quantos arquivos .py existem nesta pasta e subpastas? Use o Glob.", **exemplo)
    print(f"\ndados: {r.dados}")
    print(f"modelo: {r.inicio.get('model')} · ferramentas: {r.inicio.get('tools')}")
    print(f"plugins: {r.inicio.get('plugins')} · mcps: {r.inicio.get('mcp_servers')}")
    print(f"tempo: {r.duracao_s:.1f}s | custo: ${r.custo_usd:.6f} (equivalente na API) | sessão: {r.sessao}")
