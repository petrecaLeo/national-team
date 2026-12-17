"""O que o motor faz no git, sem IA: preparar a branch, ver o que mudou e commitar a etapa.

Na v2, o preparar vira "clonar numa caixa Docker"; o resto continua igual.
"""

import os
import subprocess
from pathlib import Path


class NaoDaPraComecar(Exception):
    """O repo não está pronto para a equipe trabalhar (não é git, tem mudanças pendentes...)."""


def git(repo: str, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} falhou: {r.stderr.strip()}")
    return r.stdout


def mudancas(repo: str) -> list[str]:
    """Arquivos criados, alterados ou apagados que ainda não foram commitados (fora a pasta .equipe)."""
    saida = git(repo, "status", "--porcelain", "-z", "--untracked-files=all")
    campos = saida.split("\0")
    arquivos, i = [], 0
    while i < len(campos):
        item = campos[i]
        i += 1
        if len(item) < 4:
            continue
        status, caminho = item[:2], item[3:]
        if "R" in status or "C" in status:
            i += 1  # renomeado: o campo seguinte é o nome antigo
        if not caminho.startswith(".equipe/"):
            arquivos.append(caminho)
    return arquivos


def preparar(estado: dict) -> dict:
    """Confere o repo, esconde a pasta .equipe do git e vai para a branch do plano."""
    repo, branch = estado["repo"], estado["plano"]["branch"]
    try:
        git(repo, "rev-parse", "--is-inside-work-tree")
    except RuntimeError:
        raise NaoDaPraComecar(f"{repo} não é um repositório git")

    # .git/info/exclude funciona como um .gitignore local, que nunca é commitado.
    exclude = Path(repo, git(repo, "rev-parse", "--git-path", "info/exclude").strip())
    exclude.parent.mkdir(parents=True, exist_ok=True)
    atual = exclude.read_text() if exclude.exists() else ""
    if ".equipe/" not in atual.split():
        exclude.write_text(atual + ("" if atual.endswith("\n") or not atual else "\n") + ".equipe/\n")

    pendentes = mudancas(repo)
    if pendentes:
        lista = ", ".join(pendentes[:5]) + (" ..." if len(pendentes) > 5 else "")
        raise NaoDaPraComecar(
            f"há mudanças não commitadas ({lista}). Faça commit ou stash antes: "
            "cada etapa vira um commit, e as suas mudanças entrariam junto."
        )

    if git(repo, "branch", "--show-current").strip() != branch:
        if _existe(repo, f"refs/heads/{branch}"):
            git(repo, "switch", branch)  # a branch já existe: continua nela
        else:
            git(repo, "switch", "-c", branch, _ponto_de_partida(repo, estado["plano"]["entrega"]["sai_de"]))

    return {"branch": branch, "base": git(repo, "rev-parse", "--short", "HEAD").strip()}


def _existe(repo: str, ref: str) -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref], cwd=repo, capture_output=True).returncode == 0


def _ponto_de_partida(repo: str, sai_de: str) -> str:
    """De onde a branch nova sai: a versão mais nova de `sai_de` no remoto, se der; senão, a local."""
    if subprocess.run(["git", "remote", "get-url", "origin"], cwd=repo, capture_output=True).returncode == 0:
        # GIT_TERMINAL_PROMPT=0: se o git pedir senha, falha na hora em vez de travar esperando alguém digitar.
        busca = subprocess.run(
            ["git", "fetch", "--quiet", "origin", sai_de], cwd=repo, capture_output=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=120,
        )
        if busca.returncode == 0 and _existe(repo, f"refs/remotes/origin/{sai_de}"):
            return f"origin/{sai_de}"
    if _existe(repo, f"refs/heads/{sai_de}"):
        return sai_de
    raise NaoDaPraComecar(f"a branch {sai_de}, de onde a tarefa deveria sair, não existe neste repo")


def commitar(etapa: dict, estado: dict) -> dict:
    """Commita exatamente os arquivos que a conferência registrou (o que o Westim mudou)."""
    repo = estado["repo"]
    conferido = next(
        h for h in reversed(estado["historico"]) if h["etapa"] == etapa["id"] and h["agente"] == "conferir"
    )
    git(repo, "add", "-A", "--", *conferido["arquivos"])
    r = subprocess.run(["git", "commit", "-m", etapa["commit"]], cwd=repo, capture_output=True, text=True)
    if r.returncode != 0:  # quase sempre um hook do repo (lint-staged, commitlint...)
        saida = (r.stdout + r.stderr).strip().splitlines()
        return {"passou": False, "motivo": "o commit falhou (hook do repo?):\n" + "\n".join(saida[-40:])}
    return {"passou": True, "motivo": "", "hash": git(repo, "rev-parse", "--short", "HEAD").strip(), "sobras": _guardar_sobras(estado)}


def _guardar_sobras(estado: dict) -> list[str]:
    """Arquivos novos que apareceram depois da conferência (ex.: um print da Ohara fora da pasta certa).

    Eles não entram no commit e vão para .equipe/execucoes/<id>/sobras/, para a próxima etapa começar limpa.
    """
    repo = estado["repo"]
    novos = [c for c in git(repo, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if c and not c.startswith(".equipe/")]
    destino = Path(repo, ".equipe", "execucoes", estado["execucao"], "sobras")
    for caminho in novos:
        alvo = destino / caminho
        alvo.parent.mkdir(parents=True, exist_ok=True)
        Path(repo, caminho).rename(alvo)
    return novos
