"""Linha de comando do motor. Fica escondida: quem usa é o /deutner, e na v2 o Docker e o cron.

    equipe rodar <plano.json> [--modo com_voce|sozinho] [--falso]
    equipe retomar <id>
    equipe responder <id> tentar|pular|parar
    equipe status [<id>]
    equipe validar <plano.json>
    equipe schema

Todos aceitam --repo PASTA (padrão: a pasta atual). O estado fica salvo em <repo>/.equipe/equipe.db,
e o log de cada execução em <repo>/.equipe/execucoes/<id>/log.txt.
Códigos de saída: 0 terminou · 1 erro · 2 o limite acabou · 3 pausado esperando você.
"""

import argparse
import json
import os
import signal
import sys
from datetime import datetime
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import ValidationError

from . import agentes, agentes_falsos, app, avisador, repo
from .app import AmbienteComProblema
from .claude import ErroClaude, LimiteAcabou
from .grafo import Pecas, montar_grafo
from .plano import Plano, carregar_plano

OPCOES = ["tentar", "pular", "parar"]

PECAS_DE_VERDADE = Pecas(
    westim=agentes.westim, ohara=agentes.ohara, soares=agentes.soares,
    preparar=repo.preparar, conferir=app.conferir, commitar=repo.commitar,
    avisar=avisador.avisar_no_terminal,
)
PECAS_FALSAS = Pecas(
    westim=agentes_falsos.westim, ohara=agentes_falsos.ohara, soares=agentes_falsos.soares,
    preparar=agentes_falsos.preparar, conferir=agentes_falsos.conferir, commitar=agentes_falsos.commitar,
    avisar=avisador.avisar_no_terminal,
)


def config_da(execucao: str) -> dict:
    # recursion_limit: o padrão do LangGraph é 25 passos por chamada, e cada nó conta 1.
    # Um plano de 40 etapas passa de 200. Quem segura o loop infinito são as 3 voltas, não isso.
    return {"configurable": {"thread_id": execucao}, "recursion_limit": 10_000}


def rodar_ate_parar(grafo, entrada, execucao: str, pasta: Path) -> int:
    """Roda até terminar, pausar (e aí pergunta, se você estiver no terminal), o limite acabar ou dar erro."""
    avisador.ARQUIVO_LOG = pasta / "log.txt"
    pid = pasta / "pid"
    pid.write_text(str(os.getpid()))  # o `status` usa para saber se está rodando agora
    config = config_da(execucao)
    try:
        while True:
            try:
                # durability="sync": grava cada passo no SQLite antes de seguir para o próximo.
                grafo.invoke(entrada, config, durability="sync")
            except LimiteAcabou as e:
                avisador.avisar_no_terminal("limite", id=execucao, mensagem=str(e), volta_em=e.volta_em)
                return 2
            except (repo.NaoDaPraComecar, AmbienteComProblema, ErroClaude) as e:
                avisador.avisar_no_terminal("erro", id=execucao, mensagem=str(e))
                return 1

            estado = grafo.get_state(config)
            if not estado.interrupts:
                return 0  # terminou (o nó fim já avisou)

            avisador.avisar_no_terminal("pausa", id=execucao, **estado.interrupts[0].value)
            if not sys.stdin.isatty():
                return 3  # em segundo plano ninguém responde aqui: espera o `responder`
            entrada = Command(resume=perguntar())
    finally:
        app.parar()
        pid.unlink(missing_ok=True)


def perguntar() -> str:
    while True:
        resposta = input(f"o que eu faço? ({' / '.join(OPCOES)}): ").strip().lower()
        if resposta in OPCOES:
            return resposta


def status(grafo, execucao: str, pasta: Path) -> int:
    estado = grafo.get_state(config_da(execucao))
    v = estado.values
    plano, total = v["plano"], len(v["plano"]["etapas"])

    pid = pasta / "pid"
    if pid.exists() and _vivo(int(pid.read_text())):
        situacao = "rodando agora"
    elif estado.interrupts:
        situacao = f"pausada, esperando resposta: equipe responder {execucao} tentar|pular|parar"
    elif not estado.next:
        situacao = "terminou"
    else:
        situacao = f"parada no meio (limite ou erro): equipe retomar {execucao}"

    chamadas = [h for h in v["historico"] if "custo_usd" in h]
    print(f"execução {execucao} · {plano['tarefa']} · modo {v['modo']} · branch {plano['branch']}")
    print(f"situação: {situacao}")
    if 0 <= v["etapa"] < total:
        etapa = plano["etapas"][v["etapa"]]
        proximo = ", ".join(estado.next) or "-"
        print(f"etapa {v['etapa'] + 1} de {total}: {etapa['titulo']} · volta {v['voltas']} · próximo passo: {proximo}")
    print(f"commitadas: {v['concluidas']} · puladas: {v['puladas']}")
    print(f"gasto até agora: ${sum(h['custo_usd'] for h in chamadas):.4f} (equivalente na API), {len(chamadas)} chamadas")

    log = pasta / "log.txt"
    if log.exists():
        print("--- últimas linhas do log ---")
        print("\n".join(log.read_text(encoding="utf-8").splitlines()[-15:]))
    return 0


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main() -> int:
    comum = argparse.ArgumentParser(add_help=False)  # opções que valem para todos os comandos
    comum.add_argument("--repo", default=".", help="pasta do repo onde os agentes trabalham (padrão: a atual)")

    p = argparse.ArgumentParser(prog="equipe")
    sub = p.add_subparsers(dest="comando", required=True)

    p_rodar = sub.add_parser("rodar", parents=[comum], help="começa uma execução nova a partir de um plano")
    p_rodar.add_argument("plano")
    p_rodar.add_argument("--modo", choices=["com_voce", "sozinho"], default="com_voce")
    p_rodar.add_argument("--falso", action="store_true", help="agentes de mentira, sem IA e sem git (para testar)")

    sub.add_parser("retomar", parents=[comum], help="continua de onde parou").add_argument("id")
    p_responder = sub.add_parser("responder", parents=[comum], help="responde a uma pausa")
    p_responder.add_argument("id")
    p_responder.add_argument("resposta", choices=OPCOES)
    sub.add_parser("status", parents=[comum], help="como está uma execução (padrão: a última)").add_argument("id", nargs="?")
    sub.add_parser("validar", parents=[comum], help="confere se um plano está no formato certo").add_argument("plano")
    sub.add_parser("schema", parents=[comum], help="mostra o formato do plano (JSON Schema)")

    args = p.parse_args()

    if args.comando == "schema":
        print(json.dumps(Plano.model_json_schema(), ensure_ascii=False, indent=2))
        return 0
    if args.comando == "validar":
        try:
            plano = carregar_plano(args.plano)
        except ValidationError as e:
            print(f"plano inválido:\n{e}")
            return 1
        print(f"plano ok: {plano['tarefa']} · {len(plano['etapas'])} etapas · branch {plano['branch']}")
        return 0

    # Se o Claude Code (ou você) mandar parar, sai direito: o app é derrubado e o estado fica salvo.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

    pasta_repo = Path(args.repo).resolve()
    banco = pasta_repo / ".equipe" / "equipe.db"
    banco.parent.mkdir(parents=True, exist_ok=True)

    with SqliteSaver.from_conn_string(str(banco)) as checkpointer:
        if args.comando == "rodar":
            plano = carregar_plano(args.plano)
            execucao = datetime.now().strftime("%Y%m%d-%H%M%S")
            pasta = pasta_repo / ".equipe" / "execucoes" / execucao
            pasta.mkdir(parents=True, exist_ok=True)
            inicial = {
                "plano": plano, "modo": args.modo, "repo": str(pasta_repo), "execucao": execucao,
                "falso": args.falso, "etapa": -1, "voltas": 0, "passou": False, "feedback": "",
                "decisao": "", "historico": [], "concluidas": [], "puladas": [],
            }
            grafo = montar_grafo(PECAS_FALSAS if args.falso else PECAS_DE_VERDADE, checkpointer)
            avisador.ARQUIVO_LOG = pasta / "log.txt"
            avisador.avisar_no_terminal("inicio", id=execucao, tarefa=plano["tarefa"], total=len(plano["etapas"]), modo=args.modo)
            return rodar_ate_parar(grafo, inicial, execucao, pasta)

        execucao = args.id
        if execucao is None:  # status sem id: a última execução (os ids são data e hora, então a maior)
            execucao = checkpointer.conn.execute("select max(thread_id) from checkpoints").fetchone()[0]
            if execucao is None:
                print(f"nenhuma execução em {banco}")
                return 1

        leitura = montar_grafo(PECAS_FALSAS, checkpointer).get_state(config_da(execucao))
        if not leitura.values:
            print(f"não achei a execução {execucao} em {banco}")
            return 1
        grafo = montar_grafo(PECAS_FALSAS if leitura.values["falso"] else PECAS_DE_VERDADE, checkpointer)
        pasta = pasta_repo / ".equipe" / "execucoes" / execucao

        if args.comando == "status":
            return status(grafo, execucao, pasta)
        if not leitura.next:
            print(f"a execução {execucao} já terminou")
            return 0
        if args.comando == "retomar":
            # None = "continua do último passo salvo". Se estava pausada, a pergunta aparece de novo.
            return rodar_ate_parar(grafo, None, execucao, pasta)
        if not leitura.interrupts:
            print(f"a execução {execucao} não está pausada esperando resposta (use retomar)")
            return 1
        return rodar_ate_parar(grafo, Command(resume=args.resposta), execucao, pasta)


if __name__ == "__main__":
    sys.exit(main())
