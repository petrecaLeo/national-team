"""Linha de comando do motor. Quem usa são as skills (/deutner, /rodrigues, /configurar), o Docker e o cron.

    equipe rodar <plano.json> [--modo com_voce|sozinho] [--falso]   executa um plano pronto
    equipe rodrigues (<tarefa> | --arquivo tarefa.md) [--so-planejar] o Rodrigues planeja e a equipe executa sozinha
    equipe caixa <repo> (--arquivo tarefa.md | --plano plano.json)    o mesmo, dentro de uma caixa Docker
    equipe caixa retomar <id> | equipe caixa --pronta
    equipe retomar [<id>]                                            continua de onde parou
    equipe responder <id> tentar|pular|parar                         responde a uma pausa
    equipe status [<id>]                                             como está (padrão: a última)
    equipe validar <plano.json> | equipe schema
    equipe configurar [--checar] [--perfil nome]                     primeira vez: segredos e imagem da caixa
    equipe jira [--perfil nome] [--so-listar]                         faz os cards do Jira atribuídos à conta do perfil

Os comandos de execução aceitam --repo PASTA (padrão: a pasta atual). O estado fica em <repo>/.equipe/equipe.db,
e o log de cada execução em <repo>/.equipe/execucoes/<id>/log.txt.
Códigos de saída: 0 terminou · 1 erro · 2 o limite acabou · 3 pausado esperando você · 4 tarefa vaga.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import ValidationError

from . import agentes, agentes_falsos, app, avisador, caixa, configurar, entrega, jira, repo, rodrigues
from .app import AmbienteComProblema
from .claude import ErroClaude, LimiteAcabou
from .grafo import Pecas, montar_grafo
from .plano import Plano, carregar_plano

OPCOES = ["tentar", "pular", "parar"]

PECAS_DE_VERDADE = Pecas(
    westim=agentes.westim, ohara=agentes.ohara, soares=agentes.soares,
    preparar=repo.preparar, conferir=app.conferir, commitar=repo.commitar,
    limpar=repo.limpar, descartar=repo.descartar, entregar=entrega.entregar,
    avisar=avisador.avisar_no_terminal,
)
PECAS_FALSAS = Pecas(
    westim=agentes_falsos.westim, ohara=agentes_falsos.ohara, soares=agentes_falsos.soares,
    preparar=agentes_falsos.preparar, conferir=agentes_falsos.conferir, commitar=agentes_falsos.commitar,
    limpar=agentes_falsos.limpar, descartar=agentes_falsos.descartar, entregar=agentes_falsos.entregar,
    avisar=avisador.avisar_no_terminal,
)


def config_da(execucao: str) -> dict:
    # recursion_limit: o padrão do LangGraph é 25 passos por chamada, e cada nó conta 1.
    # Um plano de 40 etapas passa de 200. Quem segura o loop infinito são as 3 voltas, não isso.
    return {"configurable": {"thread_id": execucao}, "recursion_limit": 10_000}


def nova_execucao(pasta_repo: Path) -> tuple[str, Path]:
    execucao = datetime.now().strftime("%Y%m%d-%H%M%S")
    pasta = pasta_repo / ".equipe" / "execucoes" / execucao
    pasta.mkdir(parents=True, exist_ok=True)
    avisador.ARQUIVO_LOG = pasta / "log.txt"
    return execucao, pasta


def estado_inicial(plano: dict, modo: str, pasta_repo: Path, execucao: str, falso: bool, historico: list) -> dict:
    return {
        "plano": plano, "modo": modo, "repo": str(pasta_repo), "execucao": execucao, "falso": falso,
        "etapa": -1, "voltas": 0, "passou": False, "feedback": "", "decisao": "", "ultima_tentativa": False,
        "historico": historico, "concluidas": [], "puladas": [],
    }


def executar(checkpointer, plano: dict, modo: str, pasta_repo: Path, execucao: str, pasta: Path, falso: bool, historico=()) -> int:
    grafo = montar_grafo(PECAS_FALSAS if falso else PECAS_DE_VERDADE, checkpointer)
    avisador.avisar_no_terminal("inicio", id=execucao, tarefa=plano["tarefa"], total=len(plano["etapas"]), modo=modo)
    return rodar_ate_parar(grafo, estado_inicial(plano, modo, pasta_repo, execucao, falso, list(historico)), execucao, pasta)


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


def com_rodrigues(checkpointer, tarefa: str, pasta_repo: Path, so_planejar: bool, falso: bool) -> int:
    """O Rodrigues planeja (ou recusa a tarefa vaga) e a equipe executa no modo sozinho."""
    try:
        if repo.mudancas(str(pasta_repo)):  # confere antes de gastar com o planejamento
            print("há mudanças não commitadas no repo: faça commit ou stash antes (cada etapa vira um commit)")
            return 1
    except RuntimeError:
        print(f"{pasta_repo} não é um repositório git")
        return 1

    execucao, pasta = nova_execucao(pasta_repo)
    (pasta / "tarefa.md").write_text(tarefa, encoding="utf-8")
    avisador.avisar_no_terminal("planejando", id=execucao, tarefa=tarefa.strip().splitlines()[0][:100])
    try:
        plano, gasto = rodrigues.planejar(tarefa, str(pasta_repo))
    except rodrigues.TarefaVaga as e:
        (pasta / "resumo.md").write_text("## Não comecei: a tarefa está vaga\n\nFaltou:\n" + "\n".join(f"- {f}" for f in e.faltou) + "\n")
        avisador.avisar_no_terminal("vaga", faltou=e.faltou)
        return 4
    except LimiteAcabou as e:
        avisador.avisar_no_terminal("limite", id=execucao, mensagem=f"{e} (o planejamento não é retomado: rode de novo depois)", volta_em=e.volta_em)
        return 2
    except ErroClaude as e:
        avisador.avisar_no_terminal("erro", id=execucao, mensagem=str(e))
        return 1

    arquivo = pasta_repo / ".equipe" / "planos" / f"{execucao}-rodrigues.json"
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps(plano, ensure_ascii=False, indent=2), encoding="utf-8")
    avisador.avisar_no_terminal("planejado", plano=plano, arquivo=str(arquivo.relative_to(pasta_repo)), **gasto)
    if so_planejar:
        return 0
    registro = [{"etapa": 0, "agente": "rodrigues", "volta": 0, **gasto}]  # entra no gasto total
    return executar(checkpointer, plano, "sozinho", pasta_repo, execucao, pasta, falso, registro)


def dentro_da_caixa(fonte: str, tarefa: str | None, plano: str | None, falso: bool) -> int:
    """Roda dentro da caixa Docker: clona (se ainda não clonou) e chama o Rodrigues ou o plano pronto."""
    alvo = Path("/caixa/repo")
    if os.environ.get("GITHUB_TOKEN"):
        os.environ["GH_TOKEN"] = os.environ["GITHUB_TOKEN"]
        subprocess.run(["gh", "auth", "setup-git"], capture_output=True)  # o git passa a usar o token
    if not (alvo / ".git").exists():
        if subprocess.call(["git", "clone", "--quiet", fonte, str(alvo)]) != 0:
            print(f"não consegui clonar {fonte}")
            return 1
        estudo = Path("/caixa/padroes.md")  # o estudo do repo que a caixa trouxe (veja caixa.py)
        if estudo.exists():
            (alvo / ".equipe").mkdir(exist_ok=True)
            (alvo / ".equipe" / "padroes.md").write_text(estudo.read_text(encoding="utf-8"), encoding="utf-8")
    with SqliteSaver.from_conn_string(str(_banco(alvo))) as checkpointer:
        if plano:
            execucao, pasta = nova_execucao(alvo)
            return executar(checkpointer, carregar_plano(plano), "sozinho", alvo, execucao, pasta, falso)
        return com_rodrigues(checkpointer, Path(tarefa).read_text(encoding="utf-8"), alvo, False, falso)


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

    for nome, limite in (("resumo.md", None), ("log.txt", 15)):
        arquivo = pasta / nome
        if arquivo.exists():
            linhas = arquivo.read_text(encoding="utf-8").splitlines()
            print(f"--- {nome} ---")
            print("\n".join(linhas[-limite:] if limite else linhas))
    return 0


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _banco(pasta_repo: Path) -> Path:
    banco = pasta_repo / ".equipe" / "equipe.db"
    banco.parent.mkdir(parents=True, exist_ok=True)
    return banco


def main() -> int:
    comum = argparse.ArgumentParser(add_help=False)  # opções que valem para os comandos de execução
    comum.add_argument("--repo", default=".", help="pasta do repo onde os agentes trabalham (padrão: a atual)")

    p = argparse.ArgumentParser(prog="equipe")
    sub = p.add_subparsers(dest="comando", required=True)

    p_rodar = sub.add_parser("rodar", parents=[comum], help="executa um plano pronto")
    p_rodar.add_argument("plano")
    p_rodar.add_argument("--modo", choices=["com_voce", "sozinho"], default="com_voce")
    p_rodar.add_argument("--falso", action="store_true", help="agentes de mentira, sem IA e sem git (para testar)")

    p_rod = sub.add_parser("rodrigues", parents=[comum], help="o Rodrigues planeja sozinho e a equipe executa")
    p_rod.add_argument("tarefa", nargs="?")
    p_rod.add_argument("--arquivo", help="lê a tarefa de um arquivo (melhor que texto na linha de comando)")
    p_rod.add_argument("--so-planejar", action="store_true", help="só planeja e salva o plano, sem executar")
    p_rod.add_argument("--falso", action="store_true", help="planeja de verdade, mas executa com agentes de mentira")

    p_caixa = sub.add_parser("caixa", help="o mesmo do rodrigues (ou um plano pronto), numa caixa Docker")
    p_caixa.add_argument("alvo", nargs="?", help="o repo (pasta local ou URL), ou 'retomar'")
    p_caixa.add_argument("id", nargs="?", help="com 'retomar': o id da caixa")
    p_caixa.add_argument("--arquivo", help="a tarefa, para o Rodrigues planejar")
    p_caixa.add_argument("--plano", help="um plano pronto (ex.: o que o Deutner escreveu)")
    p_caixa.add_argument("--falso", action="store_true", help="agentes de mentira (para testar a caixa)")
    p_caixa.add_argument("--pronta", action="store_true", help="só confere se a caixa está configurada")
    p_caixa.add_argument("--perfil", help="usa os segredos deste perfil (padrão: o que cobre o dono do repo)")

    p_dentro = sub.add_parser("dentro-da-caixa", help=argparse.SUPPRESS)
    p_dentro.add_argument("--fonte", required=True)
    p_dentro.add_argument("--tarefa")
    p_dentro.add_argument("--plano")
    p_dentro.add_argument("--falso", action="store_true")

    sub.add_parser("retomar", parents=[comum], help="continua de onde parou (padrão: a última)").add_argument("id", nargs="?")
    p_responder = sub.add_parser("responder", parents=[comum], help="responde a uma pausa")
    p_responder.add_argument("id")
    p_responder.add_argument("resposta", choices=OPCOES)
    sub.add_parser("status", parents=[comum], help="como está uma execução (padrão: a última)").add_argument("id", nargs="?")
    sub.add_parser("validar", help="confere se um plano está no formato certo").add_argument("plano")
    sub.add_parser("schema", help="mostra o formato do plano (JSON Schema)")
    p_cfg = sub.add_parser("configurar", help="primeira vez: segredos e imagem da caixa")
    p_cfg.add_argument("--checar", action="store_true", help="só mostra o que está pronto e o que falta")
    p_cfg.add_argument("--perfil", help="outro perfil de contas (ex.: trabalho), para os repos de outros donos")
    p_jira = sub.add_parser("jira", help="faz os cards do Jira atribuídos à conta do perfil, um de cada vez")
    p_jira.add_argument("--perfil", help="só este perfil (padrão: todos os que têm o Jira configurado)")
    p_jira.add_argument("--so-listar", action="store_true", help="só mostra a fila e em que pé está cada card")
    p_jira.add_argument("--falso", action="store_true", help=argparse.SUPPRESS)  # testes: agentes de mentira e plano de exemplo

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
        e = plano["entrega"]
        print(f"plano ok: {plano['tarefa']} · {len(plano['etapas'])} etapas · branch {plano['branch']} saindo de {e['sai_de']} · PR para {e['prs_para'] or 'ninguém'}")
        return 0
    if args.comando == "configurar":
        return configurar.checar() if args.checar else configurar.configurar(args.perfil)
    if args.comando == "jira":
        return jira.rodada(args.perfil, args.falso, args.so_listar)
    if args.comando == "caixa":
        if args.pronta:
            faltando = caixa.problemas()
            print("caixa pronta" if not faltando else "\n".join(faltando))
            return 0 if not faltando else 1
        if args.alvo == "retomar":
            return caixa.retomar(args.id)
        if not args.alvo or not (args.arquivo or args.plano):
            print("uso: equipe caixa <repo> --arquivo tarefa.md | --plano plano.json")
            return 1
        return caixa.abrir(args.alvo, Path(args.arquivo).resolve() if args.arquivo else None,
                           Path(args.plano).resolve() if args.plano else None, args.falso, args.perfil)

    # Se o Claude Code (ou você) mandar parar, sai direito: o app é derrubado e o estado fica salvo.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

    if args.comando == "dentro-da-caixa":
        return dentro_da_caixa(args.fonte, args.tarefa, args.plano, args.falso)

    pasta_repo = Path(args.repo).resolve()
    with SqliteSaver.from_conn_string(str(_banco(pasta_repo))) as checkpointer:
        if args.comando == "rodar":
            execucao, pasta = nova_execucao(pasta_repo)
            return executar(checkpointer, carregar_plano(args.plano), args.modo, pasta_repo, execucao, pasta, args.falso)

        if args.comando == "rodrigues":
            tarefa = Path(args.arquivo).read_text(encoding="utf-8") if args.arquivo else args.tarefa
            if not tarefa or not tarefa.strip():
                print("qual é a tarefa? (equipe rodrigues \"...\" ou --arquivo tarefa.md)")
                return 1
            return com_rodrigues(checkpointer, tarefa, pasta_repo, args.so_planejar, args.falso)

        execucao = args.id
        if execucao is None:  # sem id: a última execução (os ids são data e hora, então a maior)
            execucao = checkpointer.conn.execute("select max(thread_id) from checkpoints").fetchone()[0]
            if execucao is None:
                print(f"nenhuma execução em {pasta_repo / '.equipe'}")
                return 1

        leitura = montar_grafo(PECAS_FALSAS, checkpointer).get_state(config_da(execucao))
        if not leitura.values:
            print(f"não achei a execução {execucao} em {pasta_repo / '.equipe'}")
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
