"""Antes da Ohara, sem IA: roda a verificação do repo e sobe o app para os testes.

Assim a Ohara só gasta tokens com código que compila e com o app de pé.
Os comandos e as URLs vêm do plano (ambiente), que o planejador descobre no repo.
"""

import atexit
import os
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from .repo import mudancas

ESPERA_MAXIMA_S = 180
_rodando: list[tuple[dict, subprocess.Popen, Path]] = []


class AmbienteComProblema(Exception):
    """Um problema que o Westim não resolve (ex.: porta já ocupada). O motor para; depois é só retomar."""


def conferir(etapa: dict, estado: dict) -> dict:
    repo = Path(estado["repo"])
    ambiente = estado["plano"]["ambiente"]

    for comando in ambiente["verificacao"]:
        try:
            r = subprocess.run(comando, shell=True, cwd=repo, capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired:
            return {"passou": False, "motivo": f"`{comando}` passou de 15 minutos"}
        if r.returncode != 0:
            return {"passou": False, "motivo": f"`{comando}` falhou:\n{_fim(r.stdout + r.stderr)}"}

    arquivos = mudancas(str(repo))  # depois da verificação, que pode formatar arquivos
    if not arquivos:
        return {"passou": False, "motivo": "nenhum arquivo mudou: a etapa não foi implementada"}

    erro = subir(ambiente["servicos"], repo, pasta_da_execucao(estado))
    if erro:
        return {"passou": False, "motivo": erro}
    return {"passou": True, "motivo": "", "arquivos": arquivos}


def pasta_da_execucao(estado: dict) -> Path:
    pasta = Path(estado["repo"], ".equipe", "execucoes", estado["execucao"])
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def subir(servicos: list[dict], repo: Path, pasta_logs: Path) -> str | None:
    """(Re)sobe os serviços e espera as URLs responderem. Devolve o erro, ou None se subiu tudo."""
    parar()
    for s in servicos:
        if _responde(s["url"]):
            raise AmbienteComProblema(
                f"já tem algo respondendo em {s['url']} antes de subir o serviço {s['nome']}. "
                "Feche o que está rodando nessa porta (o seu npm run dev?) e rode retomar."
            )
        log = pasta_logs / f"servico-{s['nome']}.log"
        processo = subprocess.Popen(
            s["comando"], shell=True, cwd=repo / s["pasta"],
            stdout=log.open("w"), stderr=subprocess.STDOUT,
            start_new_session=True,  # um grupo de processos próprio, para matar o servidor e os filhos dele
        )
        _rodando.append((s, processo, log))

    for s, processo, log in _rodando:
        limite = time.time() + ESPERA_MAXIMA_S
        while not _responde(s["url"]):
            if processo.poll() is not None:
                return f"o serviço {s['nome']} (`{s['comando']}`) caiu ao subir. Fim do log:\n{_fim(log.read_text())}"
            if time.time() > limite:
                return f"o serviço {s['nome']} não respondeu em {s['url']} em {ESPERA_MAXIMA_S}s. Fim do log:\n{_fim(log.read_text())}"
            time.sleep(1)
    return None


def parar() -> None:
    for _, processo, _ in _rodando:
        if processo.poll() is None:
            os.killpg(processo.pid, signal.SIGTERM)
            try:
                processo.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(processo.pid, signal.SIGKILL)
    _rodando.clear()


atexit.register(parar)  # o app nunca fica rodando depois que o motor sai


def _responde(url: str) -> bool:
    try:
        urllib.request.urlopen(url, timeout=3)
        return True
    except urllib.error.HTTPError:
        return True  # respondeu, mesmo que com erro: o servidor está de pé
    except Exception:
        return False


def _fim(texto: str, linhas: int = 40) -> str:
    return "\n".join(texto.strip().splitlines()[-linhas:])
