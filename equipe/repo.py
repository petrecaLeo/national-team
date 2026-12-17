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
            git(repo, "switch", branch)  # a branch já existe aqui: continua nela
        else:
            partida = _ponto_de_partida(repo, estado["plano"]["entrega"]["sai_de"])
            branch = _nome_livre(repo, branch)
            git(repo, "switch", "-c", branch, partida)

    if os.environ.get("EQUIPE_NA_CAIXA"):  # clone novo na caixa Docker: instala o projeto
        for comando in estado["plano"]["ambiente"]["instalar"]:
            r = subprocess.run(comando, shell=True, cwd=repo, capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                fim = "\n".join((r.stdout + r.stderr).strip().splitlines()[-30:])
                raise NaoDaPraComecar(f"`{comando}` falhou ao instalar o projeto:\n{fim}")

    return {"branch": branch, "base": git(repo, "rev-parse", "--short", "HEAD").strip()}


def _nome_livre(repo: str, branch: str) -> str:
    """Se o remoto já tem uma branch com esse nome (ex.: um card refeito), usa branch-2, branch-3..."""
    if subprocess.run(["git", "remote", "get-url", "origin"], cwd=repo, capture_output=True).returncode != 0:
        return branch
    r = subprocess.run(
        ["git", "ls-remote", "--heads", "origin"], cwd=repo, capture_output=True, text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=120,
    )
    no_remoto = {linha.split("refs/heads/", 1)[1] for linha in r.stdout.splitlines() if "refs/heads/" in linha}
    nome, n = branch, 2
    while nome in no_remoto or _existe(repo, f"refs/heads/{nome}"):
        nome, n = f"{branch}-{n}", n + 1
    return nome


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
    git(repo, "add", "-A", "--", *_conferido(etapa, estado)["arquivos"])
    r = subprocess.run(["git", "commit", "-m", etapa["commit"]], cwd=repo, capture_output=True, text=True)
    if r.returncode != 0:  # quase sempre um hook do repo (lint-staged, commitlint...)
        saida = (r.stdout + r.stderr).strip().splitlines()
        return {"passou": False, "motivo": "o commit falhou (hook do repo?):\n" + "\n".join(saida[-40:])}
    return {"passou": True, "motivo": "", "hash": git(repo, "rev-parse", "--short", "HEAD").strip(), "sobras": limpar(etapa, estado)}


def limpar(etapa: dict, estado: dict) -> list[str]:
    """Põe de lado o que mudou no repo depois da conferência e não é do Westim.

    Ex.: um print que a Ohara salvou fora da pasta certa, ou um arquivo de dados que os testes alteraram.
    Os arquivos novos vão para .equipe/execucoes/<id>/sobras/; as alterações em arquivos que já existiam
    viram um .patch lá, e o arquivo volta ao que era. Assim nada disso entra num commit.
    Roda depois do commit e antes de o Westim voltar a uma etapa reprovada.
    """
    repo = estado["repo"]
    conferido = _conferido(etapa, estado)
    if not conferido or not conferido["passou"]:
        return []  # a conferência não passou: a Ohara e o Soares nem rodaram, então não há sobra deles
    sobras = [c for c in mudancas(repo) if c not in set(conferido["arquivos"])]
    if not sobras:
        return []

    destino = _pasta(estado, "sobras") / f"etapa-{etapa['id']}-volta-{estado['voltas']}"
    destino.mkdir(parents=True, exist_ok=True)
    novos = set(git(repo, "ls-files", "--others", "--exclude-standard", "-z").split("\0"))
    alterados = [c for c in sobras if c not in novos]
    for caminho in sobras:
        if caminho in novos:
            alvo = destino / caminho
            alvo.parent.mkdir(parents=True, exist_ok=True)
            Path(repo, caminho).rename(alvo)
    if alterados:
        (destino / "alteracoes.patch").write_text(git(repo, "diff", "--binary", "HEAD", "--", *alterados))
        git(repo, "restore", "--source=HEAD", "--staged", "--worktree", "--", *alterados)
    return sobras


def descartar(etapa: dict, estado: dict) -> str | None:
    """Etapa pulada: guarda num .patch tudo o que não foi commitado e deixa o repo limpo para a próxima."""
    repo = estado["repo"]
    if not mudancas(repo):
        return None
    git(repo, "add", "-A")  # a .equipe/ está no .git/info/exclude, então fica de fora
    patch = _pasta(estado, "puladas") / f"etapa-{etapa['id']}.patch"
    patch.write_text(git(repo, "diff", "--cached", "--binary", "HEAD"))
    git(repo, "reset", "--quiet", "--hard", "HEAD")  # seguro: o repo estava limpo no começo, e tudo está no .patch
    return str(patch.relative_to(repo))


def _conferido(etapa: dict, estado: dict) -> dict | None:
    """O último registro da conferência desta etapa."""
    return next(
        (h for h in reversed(estado["historico"]) if h["etapa"] == etapa["id"] and h["agente"] == "conferir"), None
    )


def _pasta(estado: dict, nome: str) -> Path:
    pasta = Path(estado["repo"], ".equipe", "execucoes", estado["execucao"], nome)
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta
