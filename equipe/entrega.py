"""Encaixe 5: o passo final do modo sozinho (Rodrigues). Push, PRs e o resumo. Nunca faz merge.

- Faz o push da branch.
- Abre um PR para cada branch de `plano.entrega.prs_para`, todos a partir da mesma branch.
- Com `prs_para` vazio (o fluxo do repo, ou o padrão da pessoa, é não abrir PR), não abre: deixa o comando pronto.
- Uma branch de destino que não existe no remoto é pulada, com aviso (ex.: o padrão diz stg e o repo não tem).
- Guarda o resumo em .equipe/execucoes/<id>/resumo.md. Ele vira a descrição dos PRs e, na v2, o comentário do Jira.

Credenciais: as do git e do gh de quem roda. Se GITHUB_TOKEN estiver no ambiente (a caixa Docker põe),
ele é usado pelo gh e pelo git.
"""

import os
import subprocess
import time
from pathlib import Path

from .app import AmbienteComProblema


def entregar(estado: dict) -> dict:
    repo, plano = estado["repo"], estado["plano"]
    branch, entrega = plano["branch"], plano["entrega"]
    pasta = Path(repo, ".equipe", "execucoes", estado["execucao"])
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo_resumo = pasta / "resumo.md"
    arquivo_resumo.write_text(resumo(estado), encoding="utf-8")

    saida = {"branch": branch, "push": False, "prs": [], "pulados": [], "comando": None, "erro": None,
             "resumo": str(arquivo_resumo.relative_to(repo))}
    if not estado["concluidas"]:
        saida["erro"] = "nenhuma etapa foi commitada, então não há o que entregar"
        return saida

    env = _ambiente_com_token()
    for tentativa in range(3):  # uma queda rápida da rede (ou da VPN) não derruba a entrega
        push = subprocess.run(["git", "push", "--set-upstream", "origin", branch], cwd=repo, capture_output=True, text=True, env=env, timeout=300)
        if push.returncode == 0:
            break
        if tentativa < 2:
            time.sleep(30)
    else:
        # As etapas estão commitadas: parar com erro (em vez de terminar) deixa o `retomar` refazer só a entrega.
        raise AmbienteComProblema(f"o push falhou: {(push.stderr or push.stdout).strip()[-500:]}")
    saida["push"] = True

    if not entrega["prs_para"]:
        saida["comando"] = f"gh pr create --base {entrega['sai_de']} --head {branch}"
        return saida

    for base in entrega["prs_para"]:
        existe = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", "origin", base],
                                cwd=repo, capture_output=True, env=env, timeout=60)
        if existe.returncode != 0:
            saida["pulados"].append(base)
            continue
        pr = subprocess.run(
            ["gh", "pr", "create", "--base", base, "--head", branch, "--title", plano["tarefa"], "--body-file", str(arquivo_resumo)],
            cwd=repo, capture_output=True, text=True, env=env, timeout=120,
        )
        if pr.returncode == 0:
            saida["prs"].append(pr.stdout.strip().splitlines()[-1])  # o gh imprime a URL do PR
        else:
            saida["prs"].append(f"(PR para {base} falhou: {(pr.stderr or pr.stdout).strip()[-300:]})")
    if not saida["prs"]:
        saida["comando"] = f"gh pr create --base {entrega['sai_de']} --head {branch}"
    return saida


def resumo(estado: dict) -> str:
    """O resumo da execução em markdown, montado com o que os agentes já devolveram (não gasta tokens)."""
    plano, historico = estado["plano"], estado["historico"]

    def registros(agente: str, etapa_id: int) -> list[dict]:
        return [h for h in historico if h["agente"] == agente and h["etapa"] == etapa_id]

    etapas = []
    for e in plano["etapas"]:
        commit = next((h for h in reversed(registros("commit", e["id"])) if h.get("passou")), None)
        if commit:
            etapas.append(f"- ✅ {e['id']}. {e['titulo']} (`{commit['hash']}` {e['commit']})")
        elif e["id"] in estado["puladas"]:
            reprovacoes = [h for h in historico if h["etapa"] == e["id"] and h.get("passou") is False]
            motivo = reprovacoes[-1]["motivo"].splitlines()[0] if reprovacoes else "sem motivo registrado"
            etapas.append(f"- ⚠️ {e['id']}. {e['titulo']}: pulada. Último motivo: {motivo}")
        else:
            etapas.append(f"- ⏳ {e['id']}. {e['titulo']}: não chegou a ser feita")

    testes = []
    for e in plano["etapas"]:
        ohara = registros("ohara", e["id"])
        if ohara and ohara[-1].get("passou"):
            n = len(ohara[-1].get("testes", []))
            testes.append(f"- Etapa {e['id']}: {ohara[-1].get('resumo', '')} ({n} {'caso' if n == 1 else 'casos'})")

    # Só das etapas commitadas: o código das puladas não está no PR. Sem repetir o que veio em mais de uma volta.
    decisoes = [f"- No plano: {d}" for d in plano["decisoes"]]
    fora_do_escopo = []
    for h in historico:
        if h["etapa"] not in estado["concluidas"]:
            continue
        for d in h.get("decisoes", []) if h["agente"] == "westim" else []:
            linha = f"- Etapa {h['etapa']} (Westim): {d}"
            if linha not in decisoes:
                decisoes.append(linha)
        for o in h.get("observacoes", []) if h["agente"] in ("westim", "ohara") else []:
            if o not in fora_do_escopo:
                fora_do_escopo.append(o)

    custo = sum(h.get("custo_usd", 0) for h in historico)
    partes = [
        f"## O que foi feito\n{plano['objetivo']}",
        "## Etapas\n" + "\n".join(etapas),
        "## O que a Ohara testou\n" + ("\n".join(testes) or "- nada aprovado"),
        "## Decisões que tomei sozinho\n" + ("\n".join(decisoes) or "- nenhuma"),
    ]
    if fora_do_escopo:
        partes.append("## Notado fora do escopo (não foi feito)\n" + "\n".join(f"- {o}" for o in fora_do_escopo))
    if plano["entrega"]["obs"]:
        partes.append(f"## Fica com você\n{plano['entrega']['obs']}")
    partes.append(f"---\nFeito pela national-team: Rodrigues planejou; Westim, Ohara e Soares executaram. Custo: ${custo:.2f} (equivalente na API).")
    return "\n\n".join(partes) + "\n"


def _ambiente_com_token() -> dict:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if env.get("GITHUB_TOKEN"):
        env["GH_TOKEN"] = env["GITHUB_TOKEN"]  # o gh lê GH_TOKEN; o git usa o gh como credencial
    return env
