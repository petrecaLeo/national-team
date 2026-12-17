"""Encaixe 3: o avisador, ou seja, como o motor fala com você.

O motor só diz o que aconteceu (o evento e os dados), e o avisador decide como mostrar.
v1: imprime no terminal e guarda numa cópia em .equipe/execucoes/<id>/log.txt (o Deutner lê dali).
Cada evento também vai, com os dados em JSON, para eventos.jsonl na mesma pasta: é dali que o `equipe jira`
tira os PRs, as decisões e o que faltou para comentar no card.
"""

import json
from datetime import datetime
from pathlib import Path

ARQUIVO_LOG: Path | None = None  # o CLI aponta para o log da execução


def avisar_no_terminal(evento: str, **d) -> None:
    onde = f"etapa {d['n']}/{d['total']}" if "n" in d else ""

    match evento:
        case "inicio":
            texto = f"▶ execução {d['id']} · {d['tarefa']} · {d['total']} etapas · modo {d['modo']}"
        case "planejando":
            texto = f"▶ execução {d['id']} · Rodrigues planejando: {d['tarefa']}"
        case "planejado":
            pl = d["plano"]
            etapas = "\n".join(f"     {e['id']}. {e['titulo']}" for e in pl["etapas"])
            pr = ", ".join(pl["entrega"]["prs_para"]) or "ninguém (fluxo não anotado)"
            texto = (
                f"   plano pronto em {_tempo(d['duracao_s'])} · ${d['custo_usd']:.4f} · salvo em {d['arquivo']}\n"
                f"   branch {pl['branch']} saindo de {pl['entrega']['sai_de']} · PR para {pr}\n{etapas}"
            )
            if pl["decisoes"]:
                texto += "\n   decisões:\n" + "\n".join(f"     - {x}" for x in pl["decisoes"])
        case "vaga":
            texto = "■ não comecei: a tarefa está vaga. Faltou:\n" + "\n".join(f"   - {f}" for f in d["faltou"])
        case "preparado":
            texto = f"   branch {d['branch']} (a partir de {d['base']})"
        case "etapa":
            texto = f"── {onde}: {d['etapa']['titulo']}"
        case "trabalhando":
            texto = f"   {d['agente']} (volta {d['volta']})"
        case "feito":
            texto = f"     {d['agente']} terminou em {_tempo(d['segundos'])} · ${d['custo']:.4f}"
        case "reprovou":
            motivo = d["motivo"].replace("\n", "\n       ")
            texto = f"   ✗ {d['agente']} reprovou: {motivo}"
        case "aprovada":
            texto = f"   ✓ etapa {d['n']} aprovada e commitada ({d['hash']})"
        case "pulada":
            texto = f"   ⚠ etapa {d['n']} pulada: {d['motivo']}"
            if d.get("patch"):
                texto += f"\n     as mudanças dela estão guardadas em {d['patch']}"
        case "ultima_tentativa":
            texto = f"   ↻ etapa {d['n']}: última tentativa, de outro jeito e com esforço alto"
        case "sobras":
            texto = f"   (pus de lado o que os testes deixaram no repo: {', '.join(d['arquivos'])})"
        case "entregue":
            if d["erro"]:
                texto = f"■ entrega: {d['erro']}"
            elif d["prs"]:
                texto = f"■ entrega: branch {d['branch']} enviada ao remoto · PRs: {' · '.join(d['prs'])}"
            else:
                texto = f"■ entrega: branch {d['branch']} enviada ao remoto, sem PR. Para abrir: {d['comando']}"
            if d.get("pulados"):
                texto += f"\n   (pulei o PR para {', '.join(d['pulados'])}: não existe no remoto)"
            texto += f"\n   resumo em {d['resumo']}"
        case "pausa":
            texto = (
                f"⏸ a etapa {d['etapa']} ({d['titulo']}) travou depois de {d['voltas']} voltas.\n"
                f"   último motivo: {d['motivo']}\n"
                f"   para responder: equipe responder {d['id']} tentar|pular|parar"
            )
        case "limite":
            volta = f", volta às {d['volta_em']:%H:%M}" if d["volta_em"] else ""
            texto = (
                f"⏸ o limite do Claude acabou{volta}. O estado está salvo.\n"
                f"   ({d['mensagem']})\n"
                f"   para continuar depois: equipe retomar {d['id']}"
            )
        case "erro":
            texto = f"✗ parei: {d['mensagem']}\n   depois de resolver: equipe retomar {d['id']}"
        case "fim":
            texto = f"■ fim: {len(d['concluidas'])} de {d['total']} etapas commitadas"
            if d["puladas"]:
                texto += f", puladas: {d['puladas']}"
            if d["parou"]:
                texto += " (você mandou parar)"
            texto += f" · gasto: ${d['custo']:.4f} (equivalente na API)"
        case _:
            texto = f"{evento}: {d}"

    linha = f"[{datetime.now():%H:%M:%S}] {texto}"
    print(linha, flush=True)
    if ARQUIVO_LOG:
        with ARQUIVO_LOG.open("a", encoding="utf-8") as f:
            f.write(linha + "\n")
        with ARQUIVO_LOG.with_name("eventos.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"evento": evento, **d}, ensure_ascii=False, default=str) + "\n")


def _tempo(segundos: float) -> str:
    m, s = divmod(int(segundos), 60)
    return f"{m}min{s:02d}s" if m else f"{s}s"
