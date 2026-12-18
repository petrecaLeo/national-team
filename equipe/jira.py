"""O Jira: a equipe pega sozinha os cards atribuídos à conta do perfil (o ideal é uma conta robô, só para isso).

`equipe jira` faz uma rodada, um card de cada vez:
1. Procura os cards atribuídos à conta do token (JIRA_JQL no perfil troca o filtro).
2. Lê os comentários do card para saber em que pé ele está. Os comentários da equipe começam com
   "🤖 national-team · <situação>": um card novo entra na fila; um card em que a equipe perguntou algo (ou parou
   num erro) volta para a fila quando alguém responde nos comentários; um card que parou no meio (o limite do
   Claude acabou, ou a máquina desligou) continua de onde parou.
3. Acha o repo: o link do GitHub escrito no card, ou uma chamada curta ao Claude que compara o card com os repos dos
   donos do perfil. Sem certeza, pergunta no card em vez de chutar.
4. Comenta que começou, roda a caixa com o Rodrigues e comenta o resultado: os PRs, as decisões e o que ficou para a
   pessoa. Com JIRA_MOVER_PARA no perfil, também move o card para essa coluna.

Uma conta robô deve rodar numa máquina só. Se duas rodarem, o comentário "comecei" diz a máquina, e a outra deixa o
card com quem começou (no mesmo minuto, fica quem comentou primeiro).

As credenciais (JIRA_URL, JIRA_EMAIL, JIRA_TOKEN) ficam no perfil, guardadas pelo `equipe configurar`, e não entram
na caixa: só este módulo, aqui fora, fala com o Jira. Usa a API REST v3 do Jira Cloud.
"""

import base64
import fcntl
import json
import os
import re
import socket
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from . import caixa
from .claude import ErroClaude, LimiteAcabou, chamar_claude

JQL_PADRAO = "assignee = currentUser() AND statusCategory != Done ORDER BY priority DESC, created ASC"
MARCA = "🤖 national-team · "
MAQUINA = os.environ.get("EQUIPE_MAQUINA") or socket.gethostname()  # vai no "comecei": a caixa do card mora aqui
MODELO_REPO = "claude-sonnet-5-5"  # escolhe o repo quando o card não diz
EXEMPLO = caixa.RAIZ / "exemplos" / "plano_exemplo.json"  # o plano dos testes sem IA (--falso)

# Em que pé está o card, pelo último comentário da equipe (e se alguém respondeu depois dele)
SITUACOES = {
    "nova": "novo: entra na fila",
    "respondida": "responderam no card: volta para a fila",
    "continuar": "parou no meio: continua de onde parou",
    "esperando": "esperando uma resposta no card",
    "feita": "já foi feito",
}


class ErroJira(Exception):
    pass


class Jira:
    def __init__(self, url: str, email: str, token: str):
        self.url = url.rstrip("/")
        self.auth = "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()

    def pedir(self, metodo: str, rota: str, corpo: dict | None = None) -> dict:
        req = urllib.request.Request(
            self.url + rota, method=metodo, data=None if corpo is None else json.dumps(corpo).encode(),
            headers={"Authorization": self.auth, "Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                texto = r.read().decode()
        except urllib.error.HTTPError as e:
            raise ErroJira(f"o Jira respondeu {e.code} em {metodo} {rota}: {e.read().decode(errors='replace')[:300]}")
        except (urllib.error.URLError, TimeoutError) as e:
            raise ErroJira(f"não consegui falar com {self.url}: {getattr(e, 'reason', e)}")
        return json.loads(texto) if texto.strip() else {}

    def eu(self) -> dict:
        return self.pedir("GET", "/rest/api/3/myself")

    def buscar(self, jql: str) -> list[dict]:
        cards, pagina = {}, None
        for _ in range(10):  # até 500 cards; a paginação do Jira já foi vista andando em círculo
            corpo = {"jql": jql, "fields": ["summary", "description"], "maxResults": 50}
            if pagina:
                corpo["nextPageToken"] = pagina
            r = self.pedir("POST", "/rest/api/3/search/jql", corpo)
            for card in r.get("issues", []):
                cards.setdefault(card["key"], card)
            pagina = r.get("nextPageToken")
            if not pagina or r.get("isLast"):
                break
        return list(cards.values())

    def comentarios(self, chave: str) -> list[dict]:
        todos = []
        while True:
            r = self.pedir("GET", f"/rest/api/3/issue/{chave}/comment?orderBy=created&startAt={len(todos)}&maxResults=100")
            todos += r.get("comments", [])
            if not r.get("comments") or len(todos) >= r.get("total", 0):
                return todos

    def comentar(self, chave: str, situacao: str, blocos: list) -> str:
        """Devolve o id do comentário. "comecei" e "pausa" levam o nome da máquina: a caixa do card fica nela."""
        titulo = MARCA + situacao + (f" · máquina {MAQUINA}" if situacao in ("comecei", "pausa") else "")
        return self.pedir("POST", f"/rest/api/3/issue/{chave}/comment", {"body": _adf(titulo, blocos)}).get("id", "")

    def apagar_comentario(self, chave: str, id_: str) -> None:
        self.pedir("DELETE", f"/rest/api/3/issue/{chave}/comment/{id_}")

    def mover(self, chave: str, coluna: str) -> bool:
        """Move o card pela transição que leva à coluna (pelo nome da transição ou do status de destino)."""
        opcoes = self.pedir("GET", f"/rest/api/3/issue/{chave}/transitions").get("transitions", [])
        alvo = next((t for t in opcoes if coluna.lower() in (t.get("name", "").lower(), t.get("to", {}).get("name", "").lower())), None)
        if alvo:
            self.pedir("POST", f"/rest/api/3/issue/{chave}/transitions", {"transition": {"id": alvo["id"]}})
        return bool(alvo)


def rodada(perfil: str | None = None, falso: bool = False, so_listar: bool = False) -> int:
    """Uma rodada em cada perfil com Jira (ou só no pedido). Só uma rodada por vez nesta máquina."""
    com_jira = {n: a for n, a in caixa.perfis().items() if caixa.ler_env(a).get("JIRA_URL")}
    if perfil:
        nome = "padrão" if perfil == "padrao" else perfil
        if nome not in com_jira:
            print(f"o perfil {nome} não tem o Jira configurado: rode `equipe configurar"
                  + ("`" if nome == "padrão" else f" --perfil {nome}`"))
            return 1
        com_jira = {nome: com_jira[nome]}
    if not com_jira:
        print("nenhum perfil tem o Jira configurado: rode `equipe configurar` (ou com --perfil) e ligue o Jira")
        return 1
    if not so_listar and (faltando := caixa.problemas()):
        print("a caixa não está pronta:\n" + "\n".join(f"  - {f}" for f in faltando))
        return 1

    caixa.PASTA.mkdir(parents=True, exist_ok=True)
    with open(caixa.PASTA / "jira.lock", "w") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("já tem uma rodada do Jira em andamento nesta máquina: esta não faz nada")
            return 0
        codigo = 0
        for nome, arquivo in com_jira.items():
            try:
                if not _rodada_do_perfil(nome, arquivo, falso, so_listar):
                    break  # o limite do Claude acabou: o resto fica para a próxima rodada
            except ErroJira as e:
                print(f"perfil {nome}: {e}")
                codigo = 1
        return codigo


def _rodada_do_perfil(nome: str, arquivo: Path, falso: bool, so_listar: bool) -> bool:
    """Devolve False se o limite do Claude acabou (aí a rodada para)."""
    env = caixa.ler_env(arquivo)
    jira = Jira(env["JIRA_URL"], env.get("JIRA_EMAIL", ""), env.get("JIRA_TOKEN", ""))
    eu = jira.eu()
    jql = env.get("JIRA_JQL") or JQL_PADRAO
    cards = jira.buscar(jql)
    print(f"perfil {nome} · conta {eu.get('displayName', '?')} · {len(cards)} card(s) em: {jql}", flush=True)
    for card in cards:
        comentarios = jira.comentarios(card["key"])
        sit = situacao(comentarios, eu["accountId"])
        print(f"  {card['key']} · {SITUACOES[sit]} · {card['fields'].get('summary', '')[:70]}", flush=True)
        if so_listar or sit in ("esperando", "feita"):
            continue
        dona = maquina_do_card(comentarios, eu["accountId"])
        if sit == "continuar" and dona and dona != MAQUINA:
            print(f"    quem começou foi a máquina {dona}, e a caixa dele está lá: deixo com ela", flush=True)
            continue
        try:
            codigo = fazer_card(jira, nome, env, card, comentarios, eu["accountId"], sit, falso)
        except LimiteAcabou:
            print("    o limite do Claude acabou antes de começar: o card fica para a próxima rodada")
            return False
        except ErroClaude as e:
            print(f"    não consegui escolher o repo ({e}): o card fica para a próxima rodada")
            continue
        if codigo == 2:
            print("    o limite do Claude acabou: paro a rodada aqui, e este card continua na próxima")
            return False
    return True


def situacao(comentarios: list[dict], eu_id: str) -> str:
    ultima, responderam = None, False
    for c in comentarios:
        if c.get("author", {}).get("accountId") == eu_id:
            achou = re.search(r"national-team · (\w+)", texto_adf(c.get("body")))
            if achou:
                ultima, responderam = achou.group(1), False
        elif ultima:
            responderam = True
    if ultima is None:
        return "nova"
    if ultima in ("pergunta", "parei"):
        return "respondida" if responderam else "esperando"
    if ultima in ("comecei", "pausa"):  # "comecei" sem fim, fora de uma rodada: a máquina caiu no meio
        return "continuar"
    return "feita"


def maquina_do_card(comentarios: list[dict], eu_id: str) -> str | None:
    """A máquina do último "comecei"/"pausa" da equipe (None nos comentários de antes de existir a marca)."""
    dona = None
    for c in comentarios:
        if c.get("author", {}).get("accountId") == eu_id:
            achou = re.search(r"national-team · (\w+)(?: · máquina (\S+))?", texto_adf(c.get("body")))
            if achou:
                dona = achou.group(2) if achou.group(1) in ("comecei", "pausa") else None
    return dona


def _primeiro_a_comecar(comentarios: list[dict], eu_id: str) -> str | None:
    """Entre os "comecei" seguidos do fim da lista (duas máquinas no mesmo minuto), a máquina do primeiro."""
    primeiro = None
    for c in reversed(comentarios):
        if c.get("author", {}).get("accountId") != eu_id:
            continue
        achou = re.search(r"national-team · (\w+)(?: · máquina (\S+))?", texto_adf(c.get("body")))
        if not achou:
            continue
        if achou.group(1) != "comecei":
            break
        primeiro = achou.group(2)
    return primeiro


def fazer_card(jira: Jira, perfil: str, env: dict, card: dict, comentarios: list[dict], eu_id: str,
               sit: str, falso: bool) -> int | None:
    """Faz um card na caixa e comenta o resultado. Devolve o código da caixa (None se só perguntou algo)."""
    chave = card["key"]
    antiga = _caixa_do_card(perfil, chave) if sit in ("continuar", "respondida") else None
    if sit == "respondida" and not _da_para_retomar(antiga):
        antiga = None  # responderam a uma pergunta (ou ela parou antes do plano): começa de novo, com a resposta
    if antiga and not (antiga / "repo").exists():  # a caixa terminou, mas o comentário do fim não chegou ao card
        codigo = json.loads((antiga / "caixa.json").read_text()).get("codigo", 1)
        comentar_resultado(jira, chave, antiga, codigo, env.get("JIRA_MOVER_PARA", ""))
        return codigo
    if antiga and _rodando(antiga.name):
        print(f"    a caixa {antiga.name} deste card ainda está rodando: deixo como está")
        return None
    if _da_para_retomar(antiga):  # a equipe já tinha começado: continua dali, com o que já foi feito
        jira.comentar(chave, "comecei", [f"Continuo de onde parei: {_onde_parou(_eventos(antiga))}."])
        codigo = caixa.retomar(antiga.name)
        comentar_resultado(jira, chave, antiga, codigo, env.get("JIRA_MOVER_PARA", ""))
        return codigo

    repo = json.loads((antiga / "caixa.json").read_text())["origem"] if antiga else None
    if antiga:
        shutil.rmtree(antiga)  # parou antes do plano: não há o que aproveitar, começa do zero
    if not repo:
        repo, pergunta = achar_repo(card, comentarios, env, falso)
        if pergunta:
            jira.comentar(chave, "pergunta", pergunta)
            print("    perguntei no card qual é o repo")
            return None
        repo = f"https://github.com/{repo}.git"

    nome_repo = repo.split("github.com/", 1)[-1].removesuffix(".git")
    meu = jira.comentar(chave, "comecei", [
        f"Vou fazer este card no repo {nome_repo}. O Rodrigues planeja, o Westim programa, a Ohara testa e o Soares "
        "revisa, uma etapa por commit. Quando terminar, comento aqui com os PRs."])
    primeiro = _primeiro_a_comecar(jira.comentarios(chave), eu_id)
    if primeiro and primeiro != MAQUINA:  # outra máquina pegou o mesmo card agora há pouco: fica com ela
        jira.apagar_comentario(chave, meu)
        print(f"    a máquina {primeiro} pegou este card no mesmo minuto: deixo com ela", flush=True)
        return None
    caixa_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    with tempfile.TemporaryDirectory() as tmp:
        tarefa = Path(tmp) / "tarefa.md"
        tarefa.write_text(tarefa_do_card(card, comentarios, jira.url, eu_id, nome_repo), encoding="utf-8")
        pedido = {"plano": EXEMPLO} if falso else {"tarefa": tarefa}
        codigo = caixa.abrir(repo, **pedido, falso=falso, perfil=perfil, caixa_id=caixa_id,
                             card={"perfil": perfil, "chave": chave})
    comentar_resultado(jira, chave, caixa.CAIXAS / caixa_id, codigo, env.get("JIRA_MOVER_PARA", ""))
    return codigo


def comentar_resultado(jira: Jira, chave: str, pasta: Path, codigo: int, mover: str) -> None:
    ev = _eventos(pasta)
    if codigo == 2:
        jira.comentar(chave, "pausa", [f"O limite do Claude acabou {_onde_parou(ev)}. O que já foi feito está salvo: "
                                       "continuo daí na próxima rodada."])
        return
    if codigo == 4:
        jira.comentar(chave, "pergunta", [
            "Não comecei: falta informação para planejar sem chutar. Faltou:", ev.get("vaga", {}).get("faltou", []),
            "Responda aqui nos comentários que eu tento de novo na próxima rodada."])
        return
    entregue = ev.get("entregue", {})
    if codigo != 0 or not entregue.get("push"):
        motivo = entregue.get("erro") or ev.get("erro", {}).get("mensagem") or "a caixa parou sem dizer o motivo"
        if _da_para_retomar(pasta):
            depois = [f"Parei {_onde_parou(ev)}, e o que já foi feito está salvo.",
                      "Quando der para tentar de novo, responda aqui nos comentários: continuo de onde parei."]
        else:
            depois = ["Quando der para tentar de novo, responda aqui nos comentários."]
        jira.comentar(chave, "parei", [f"Não consegui terminar: {motivo[:600]}", *depois])
        return

    plano = ev.get("planejado", {}).get("plano") or {}
    fim = ev.get("fim", {})
    blocos = []
    if entregue.get("prs"):
        blocos += ["PRs para revisar:", entregue["prs"]]
    else:
        blocos.append(f"Subi a branch {entregue.get('branch')}, sem PR (este repo não tem para onde abrir). "
                      f"Para abrir: {entregue.get('comando')}")
    if entregue.get("pulados"):
        blocos.append(f"Pulei o PR para {', '.join(entregue['pulados'])}: a branch não existe no repo.")
    blocos.append(f"Etapas: {len(fim.get('concluidas', []))} de {fim.get('total', '?')} feitas, "
                  "cada uma testada pela Ohara e revisada pelo Soares.")
    titulos = {e["id"]: e["titulo"] for e in plano.get("etapas", [])}
    if fim.get("puladas"):
        blocos += ["Não consegui fazer (ficaram de fora dos PRs):", [titulos.get(i, f"etapa {i}") for i in fim["puladas"]]]
    if plano.get("decisoes"):
        blocos += ["Decisões que tomei sozinho (confira na revisão):", plano["decisoes"]]
    if plano.get("entrega", {}).get("obs"):
        blocos.append(f"Fica com você: {plano['entrega']['obs']}")
    blocos.append("A equipe nunca faz merge: revise e aprove os PRs.")
    jira.comentar(chave, "terminei", blocos)
    if mover and not jira.mover(chave, mover):
        print(f"    não achei como mover o card para \"{mover}\" (confira o nome da coluna no perfil)")


def achar_repo(card: dict, comentarios: list[dict], env: dict, falso: bool) -> tuple[str | None, list | None]:
    """Devolve (dono/repo, None) ou (None, a pergunta para o card)."""
    texto = "\n".join([card["fields"].get("summary", ""), texto_adf(card["fields"].get("description")),
                       *(texto_adf(c.get("body")) for c in comentarios)])
    donos = [d.strip() for d in env.get("EQUIPE_DONOS", "").split(",") if d.strip()]
    citados = repos_citados(texto, donos)
    if len(citados) > 1:  # vale o repo do comentário mais recente que cita um só (a resposta a uma pergunta)
        for c in reversed(comentarios):
            no_comentario = repos_citados(texto_adf(c.get("body")), donos)
            if len(no_comentario) == 1:
                citados = no_comentario
                break
    if len(citados) == 1:
        print(f"    repo citado no card: {citados[0]}")
        return citados[0], None
    if len(citados) > 1:
        return None, ["O card cita mais de um repo, e a equipe faz um por vez. Em qual deles é este card?", citados,
                      "Responda aqui nos comentários (se forem vários, crie um card para cada repo)."]

    repos = repos_dos_donos(env.get("GITHUB_TOKEN", ""), donos)
    if not repos:
        return None, ["Em qual repo é este card? Não achei o link no card e não consegui listar os repos do GitHub. "
                      "Responda aqui com o link do repo."]
    escolha = _escolher_com_claude(texto, repos, env) if not falso else \
        {"repo": "", "certeza": "baixa", "candidatos": [r["nome"] for r in repos[:3]], "motivo": "(falso) não escolhi"}
    nomes = {r["nome"].lower(): r["nome"] for r in repos}
    if escolha["certeza"] == "alta" and escolha["repo"].lower() in nomes:
        print(f"    repo escolhido pelo Claude: {nomes[escolha['repo'].lower()]} ({escolha['motivo']})")
        return nomes[escolha["repo"].lower()], None
    candidatos = [nomes[c.lower()] for c in escolha.get("candidatos", []) if c.lower() in nomes][:3]
    return None, ["Em qual repo é este card? O card não diz, e eu não tive certeza.",
                  *(["Os mais prováveis:", [f"https://github.com/{c}" for c in candidatos]] if candidatos else []),
                  "Responda aqui nos comentários com o link do repo."]


def repos_citados(texto: str, donos: list[str]) -> list[str]:
    """Os repos escritos no card: links do GitHub e, dos donos do perfil, dono/repo."""
    achados = [f"{d}/{r}" for d, r in re.findall(r"github\.com[/:]([\w.-]+)/([\w.-]+)", texto, re.IGNORECASE)
               if d.lower() not in ("orgs", "settings", "apps")]
    if donos:
        achados += re.findall(rf"(?<![\w./-])((?:{'|'.join(map(re.escape, donos))})/[\w.-]+)", texto, re.IGNORECASE)
    unicos = {}
    for a in achados:
        a = a.removesuffix(".git").rstrip(".")
        unicos.setdefault(a.lower(), a)
    return list(unicos.values())


def repos_dos_donos(token: str, donos: list[str]) -> list[dict]:
    """Os repos (não arquivados) dos donos do perfil; sem donos, os da conta e das organizações do token."""
    try:
        login = _github(token, "/user")["login"]
        donos = donos or [login] + [o["login"] for o in _github(token, "/user/orgs")]
        repos = []
        for dono in dict.fromkeys(donos):
            if dono.lower() == login.lower():
                rota = "/user/repos?affiliation=owner&sort=pushed"
            else:
                tipo = _github(token, f"/users/{dono}").get("type")
                rota = f"/orgs/{dono}/repos?type=all&sort=pushed" if tipo == "Organization" else f"/users/{dono}/repos?sort=pushed"
            for pagina in range(1, 11):
                lote = _github(token, f"{rota}&per_page=100&page={pagina}")
                repos += [{"nome": r["full_name"], "descricao": r.get("description") or "", "linguagem": r.get("language") or ""}
                          for r in lote if not r.get("archived")]
                if len(lote) < 100:
                    break
        return repos
    except (urllib.error.URLError, KeyError, TypeError) as e:
        print(f"    não consegui listar os repos do GitHub: {e}")
        return []


def _github(token: str, rota: str):
    req = urllib.request.Request("https://api.github.com" + rota, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "national-team"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def _escolher_com_claude(texto: str, repos: list[dict], env: dict) -> dict:
    linhas = []
    for r in repos:
        linha = f"- {r['nome']}" + (f" ({r['linguagem']})" if r["linguagem"] else "") + (f": {r['descricao']}" if r["descricao"] else "")
        estudo = caixa.REPOS / f"github.com__{r['nome'].replace('/', '__')}" / "padroes.md"
        if estudo.exists():  # a equipe já trabalhou nele: o começo do estudo ajuda a reconhecer
            linha += "\n  estudo da equipe: " + " ".join(estudo.read_text(encoding="utf-8").split())[:400]
        linhas.append(linha)
    pedido = (
        "Um card do Jira pede uma mudança de código, mas não diz em qual repo. Escolha o repo na lista abaixo.\n"
        "Certeza alta só quando o card deixa claro (o nome do sistema, da tela, do serviço ou algo que só um repo tem). "
        "Se ficar entre dois ou mais, responda certeza baixa com os candidatos: a equipe pergunta no card, "
        "e uma pergunta custa menos que um PR no repo errado.\n\n"
        f"<card>\n{texto.strip()}\n</card>\n\n<repos>\n" + "\n".join(linhas) + "\n</repos>"
    )
    schema = {
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "dono/nome do repo escolhido, exatamente como na lista. Vazio com certeza baixa"},
            "certeza": {"type": "string", "enum": ["alta", "baixa"]},
            "candidatos": {"type": "array", "items": {"type": "string"},
                           "description": "Com certeza baixa: até 3 repos da lista que podem ser, do mais provável ao menos"},
            "motivo": {"type": "string", "description": "Em uma frase: por que esse repo, ou por que não deu para saber"},
        },
        "required": ["repo", "certeza", "candidatos", "motivo"],
    }
    # com as contas do perfil (não o login desta máquina), num HOME vazio, como na caixa
    limpo = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
    contas = {k: env[k] for k in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "EQUIPE_USAR_API_KEY") if k in env}
    with tempfile.TemporaryDirectory() as casa:
        r = chamar_claude(pedido, modelo=MODELO_REPO, esforco="low", ferramentas=[], schema=schema,
                          pasta=casa, timeout_s=600, ambiente={**limpo, **contas, "HOME": casa})
    print(f"    escolha do repo: ${r.custo_usd:.4f} em {r.duracao_s:.0f}s")
    if not r.dados:
        raise ErroClaude(f"a escolha do repo não devolveu o JSON pedido: {r.texto[:200]}")
    return r.dados


def tarefa_do_card(card: dict, comentarios: list[dict], url: str, eu_id: str, repo: str) -> str:
    """O pedido para o Rodrigues: o card como veio, com os comentários (inclusive as respostas às perguntas)."""
    f = card["fields"]
    partes = [f"Card {card['key']} do Jira: {f.get('summary', '')}", f"Link: {url}/browse/{card['key']}", f"Repo: {repo}", "",
              texto_adf(f.get("description")).strip() or "(o card não tem descrição)"]
    if comentarios:
        partes += ["", "Comentários no card, do mais antigo para o mais novo:"]
        for c in comentarios:
            autor = c.get("author", {})
            quem = "a equipe (national-team)" if autor.get("accountId") == eu_id else autor.get("displayName", "alguém")
            partes.append(f"- {quem}, em {c.get('created', '')[:10]}: {texto_adf(c.get('body')).strip()}")
    return "\n".join(partes) + "\n"


def texto_adf(no) -> str:
    """O texto de um campo do Jira, que na API v3 vem no formato ADF (uma árvore de blocos)."""
    if not no:
        return ""
    if isinstance(no, str):
        return no
    tipo, attrs = no.get("type"), no.get("attrs", {})
    if tipo == "text":
        texto = no.get("text", "")
        link = next((m.get("attrs", {}).get("href") for m in no.get("marks", []) if m.get("type") == "link"), None)
        return f"{texto} ({link})" if link and link != texto else texto
    if tipo == "hardBreak":
        return "\n"
    if tipo in ("mention", "emoji"):
        return attrs.get("text", "")
    if tipo in ("inlineCard", "blockCard", "embedCard"):
        return attrs.get("url", "")
    if tipo == "media":
        return "[anexo: imagem ou arquivo, que a equipe não consegue ver]"
    dentro = "".join(texto_adf(filho) for filho in no.get("content", []))
    if tipo == "listItem":
        return "- " + dentro.strip() + "\n"
    if tipo in ("tableCell", "tableHeader"):
        return dentro.strip() + " | "
    if tipo in ("paragraph", "heading", "codeBlock", "blockquote", "panel", "tableRow", "mediaSingle", "mediaGroup"):
        return dentro + "\n"
    return dentro


def _adf(titulo: str, blocos: list) -> dict:
    """Um comentário no formato do Jira: o título em negrito e, depois, parágrafos (texto) e listas (listas)."""
    conteudo = [{"type": "paragraph", "content": [{"type": "text", "text": titulo, "marks": [{"type": "strong"}]}]}]
    for bloco in blocos:
        if isinstance(bloco, list):
            if bloco:
                conteudo.append({"type": "bulletList", "content": [
                    {"type": "listItem", "content": [{"type": "paragraph", "content": _linha(str(item))}]} for item in bloco]})
        elif bloco:
            conteudo.append({"type": "paragraph", "content": _linha(bloco)})
    return {"type": "doc", "version": 1, "content": conteudo}


def _linha(texto: str) -> list[dict]:
    """Texto com os links clicáveis e as quebras de linha do jeito do ADF."""
    nos = []
    for i, linha in enumerate(texto.split("\n")):
        if i:
            nos.append({"type": "hardBreak"})
        for j, pedaco in enumerate(re.split(r"(https?://[^\s)]+)", linha)):
            if pedaco:
                nos.append({"type": "text", "text": pedaco, **({"marks": [{"type": "link", "attrs": {"href": pedaco}}]} if j % 2 else {})})
    return nos


def _caixa_do_card(perfil: str, chave: str) -> Path | None:
    """A última caixa deste card: com o clone, parou no meio; sem o clone e com o código anotado, terminou."""
    for dados in sorted(caixa.CAIXAS.glob("*/caixa.json"), reverse=True):
        info = json.loads(dados.read_text())
        if (info.get("card") or {}) == {"perfil": perfil, "chave": chave}:
            return dados.parent if (dados.parent / "repo").exists() or "codigo" in info else None
    return None


def _da_para_retomar(pasta: Path | None) -> bool:
    """A caixa ainda tem o clone e a equipe já tinha começado as etapas (o plano está pronto e salvo)."""
    return bool(pasta) and (pasta / "repo").exists() and "inicio" in _eventos(pasta)


def _onde_parou(ev: dict) -> str:
    """"na etapa 2 de 3 (título)", pelos eventos da caixa."""
    t = ev.get("trabalhando")
    if not t:
        return "antes da primeira etapa"
    feita = max(ev.get("aprovada", {}).get("n", 0), ev.get("pulada", {}).get("n", 0))  # a última resolvida
    if feita >= t["n"]:
        return f"depois da etapa {feita} de {t['total']}" + (", na entrega (push e PRs)" if feita == t["total"] else "")
    titulo = (t.get("etapa") or {}).get("titulo", "")
    return f"na etapa {t['n']} de {t['total']}" + (f" ({titulo})" if titulo else "")


def _rodando(caixa_id: str) -> bool:
    r = subprocess.run(["docker", "ps", "-q", "--filter", f"name=national-team-{caixa_id}"], capture_output=True, text=True)
    return bool(r.stdout.strip())


def _eventos(pasta: Path) -> dict:
    """O último dado de cada evento da execução mais recente da caixa (veja avisador.py)."""
    arquivos = sorted(pasta.glob("*/.equipe/execucoes/*/eventos.jsonl"), key=lambda a: a.parent.name)
    eventos = {}
    for linha in (arquivos[-1].read_text(encoding="utf-8").splitlines() if arquivos else []):
        dado = json.loads(linha)
        eventos[dado.pop("evento")] = dado
    return eventos
