"""A caixa Docker: um computador descartável por tarefa.

A caixa clona o repo, cria a branch, instala o projeto, roda a equipe no modo sozinho e faz a entrega.
A sua pasta e as suas portas ficam intactas, e você pode continuar trabalhando enquanto ela roda.

Tudo de uma caixa fica em ~/.equipe/caixas/<id>/, ligado à caixa como /caixa:
- repo/      o clone onde a equipe trabalha (com o .equipe/ dentro: log, prints, estado);
- home/      a "pasta de usuário" da caixa (sessões do Claude Code, cache do npm);
- tarefa.md  ou plano.json, o que foi pedido;
- padroes.md o estudo do repo, que a caixa leva para dentro do clone.
O estudo de cada repo fica guardado em ~/.equipe/repos/<repo>/padroes.md: a caixa leva na ida e traz
a versão atualizada na volta. Assim o Rodrigues não estuda o repo do zero a cada tarefa e acha o
fluxo de entrega que o Deutner anotou com você.
Se o limite acabar, a pasta fica, e `equipe caixa retomar <id>` continua de onde parou.
Quando termina, o clone é apagado e só o registro fica (registro/.equipe), para consulta.

Os segredos vêm de ~/.equipe/segredos.env, o perfil padrão (veja `equipe configurar`). Quem usa outra conta em
alguns repos (ex.: a do trabalho) cria um perfil em ~/.equipe/perfis/<nome>.env, com os donos de repo que ele
cobre (EQUIPE_DONOS), e a caixa escolhe sozinha pelo dono do repo. Os segredos nunca vão para a imagem.
"""

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VERSAO = json.loads((RAIZ / ".claude-plugin" / "plugin.json").read_text())["version"]
IMAGEM = f"national-team:{VERSAO}"
PASTA = Path(os.environ.get("EQUIPE_PASTA", Path.home() / ".equipe"))
# O perfil padrão. EQUIPE_SEGREDOS=/caminho/arquivo.env força outro arquivo.
SEGREDOS = Path(os.environ.get("EQUIPE_SEGREDOS", PASTA / "segredos.env"))
# Os outros perfis (ex.: perfis/trabalho.env), cada um com os donos de repo que cobre em EQUIPE_DONOS.
PERFIS = PASTA / "perfis"
CAIXAS = PASTA / "caixas"
REPOS = PASTA / "repos"
# Escolhas da pessoa que não são segredo (ex.: para onde abrir PR nos repos sem fluxo anotado).
PREFERENCIAS = PASTA / "preferencias.json"


def problemas() -> list[str]:
    """O que falta para a caixa funcionar. Vazio = pronta."""
    faltando = []
    if not shutil.which("docker"):
        return ["o Docker não está instalado"]
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        faltando.append("o Docker não está rodando (ou o seu usuário não tem acesso a ele)")
    if not SEGREDOS.exists():
        faltando.append(f"faltam os segredos ({SEGREDOS}): rode `equipe configurar`")
    from .configurar import MINIMO
    for nome, arquivo in perfis().items():
        cortados = [k for k, v in ler_env(arquivo).items() if len(v) < MINIMO.get(k, 0)]
        if cortados:
            comando = "equipe configurar" + ("" if nome == "padrão" else f" --perfil {nome}")
            faltando.append(f"{', '.join(cortados)} do perfil {nome} foi colado pela metade: rode `{comando}` (Enter mantém os outros)")
    if subprocess.run(["docker", "image", "inspect", IMAGEM], capture_output=True).returncode != 0:
        faltando.append(f"falta a imagem {IMAGEM}: rode `equipe configurar` (ele monta a imagem)")
    elif not faltando and not internet_na_caixa():
        faltando.append("a caixa não alcança a internet. No Linux, isso costuma ser a VPN (o FortiClient, por exemplo): "
                        f"desligue a VPN, ou ponha a linha EQUIPE_REDE=host em {SEGREDOS} para a caixa usar a rede do computador")
    return faltando


def rede() -> list[str]:
    """EQUIPE_REDE=host nos segredos: a caixa usa a rede do computador (para quando a VPN deixa a caixa sem internet)."""
    return ["--network", "host"] if ler_env(SEGREDOS).get("EQUIPE_REDE", "").strip() == "host" else []


def internet_na_caixa() -> bool:
    teste = ["docker", "run", "--rm", *rede(), "--entrypoint", "sh", IMAGEM, "-c", "getent hosts github.com >/dev/null"]
    try:
        return subprocess.run(teste, capture_output=True, timeout=60).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def ler_env(arquivo: Path) -> dict:
    if not arquivo.exists():
        return {}
    return dict(linha.split("=", 1) for linha in arquivo.read_text().splitlines() if "=" in linha)


def perfis() -> dict[str, Path]:
    """Os arquivos de segredos: o padrão (se existir) e os de ~/.equipe/perfis/."""
    todos = {"padrão": SEGREDOS} if SEGREDOS.exists() else {}
    todos.update({a.stem: a for a in sorted(PERFIS.glob("*.env"))})
    return todos


def donos(arquivo: Path) -> list[str]:
    """Os donos de repo (usuário ou organização do GitHub) que um perfil cobre."""
    return [d.strip().lower() for d in ler_env(arquivo).get("EQUIPE_DONOS", "").split(",") if d.strip()]


def escolher_perfil(fonte: str, pedido: str | None = None) -> tuple[str, Path]:
    """Que segredos a caixa usa: o perfil pedido, o que cobre o dono do repo, ou o padrão."""
    if pedido:
        arquivo = SEGREDOS if pedido in ("padrão", "padrao") else PERFIS / f"{pedido}.env"
        if not arquivo.exists():
            raise FileNotFoundError(f"o perfil {pedido} não existe: crie com `equipe configurar --perfil {pedido}`")
        return pedido, arquivo
    if "EQUIPE_SEGREDOS" in os.environ:
        return "o de EQUIPE_SEGREDOS", SEGREDOS
    dono = _dono(fonte)
    for nome, arquivo in perfis().items():
        if dono and dono in donos(arquivo):
            return nome, arquivo
    return "padrão", SEGREDOS


def prs_padrao() -> list[str]:
    """Para onde abrir PR nos repos sem fluxo de entrega anotado ("principal" = a branch padrão do repo).

    Vazio = só o push. Escolhido no `equipe configurar`; dentro da caixa, chega por EQUIPE_PRS_PADRAO.
    """
    if "EQUIPE_PRS_PADRAO" in os.environ:
        return [b for b in os.environ["EQUIPE_PRS_PADRAO"].split(",") if b]
    if PREFERENCIAS.exists():
        return json.loads(PREFERENCIAS.read_text()).get("prs_padrao", [])
    return []


def construir_imagem() -> int:
    # --network host: a montagem baixa pacotes, e algumas VPNs (o FortiClient no Linux) deixam a rede do Docker sem internet
    return subprocess.call(["docker", "build", "--network", "host", "-t", IMAGEM, "-f", str(RAIZ / "docker" / "Dockerfile"), str(RAIZ)])


def abrir(origem: str, tarefa: Path | None = None, plano: Path | None = None, falso: bool = False,
          perfil: str | None = None, caixa_id: str | None = None, card: dict | None = None) -> int:
    """Abre uma caixa nova para uma tarefa (o Rodrigues planeja) ou para um plano pronto.

    card: quando a tarefa veio do Jira ({"perfil", "chave"}), para o `equipe jira` achar a caixa depois.
    """
    caixa_id = caixa_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    pasta = CAIXAS / caixa_id
    if "://" not in origem and not origem.startswith("git@"):
        origem = str(Path(origem).resolve())  # caminho local: guarda o absoluto
    fonte, montagens = _fonte(origem)
    try:
        nome_perfil, segredos = escolher_perfil(fonte, perfil)
    except FileNotFoundError as erro:
        print(erro)
        return 1
    (pasta / "home").mkdir(parents=True)

    if plano:
        shutil.copy(plano, pasta / "plano.json")
        pedido = ["--plano", "/caixa/plano.json"]
    else:
        shutil.copy(tarefa, pasta / "tarefa.md")
        pedido = ["--tarefa", "/caixa/tarefa.md"]
    estudo = _estudo(origem, fonte)
    if estudo:
        shutil.copy(estudo, pasta / "padroes.md")
    (pasta / "caixa.json").write_text(json.dumps({"origem": origem, "fonte": fonte, "imagem": IMAGEM,
                                                  "perfil": nome_perfil, "segredos": str(segredos),
                                                  **({"card": card} if card else {})}, indent=2))

    print(f"caixa {caixa_id}: {pasta} · perfil {nome_perfil}", flush=True)
    comando = ["equipe", "dentro-da-caixa", "--fonte", fonte, *pedido, *(["--falso"] if falso else [])]
    codigo = _rodar(caixa_id, comando, montagens, segredos)
    _guardar_registro(pasta, codigo)
    return codigo


def _anotar_codigo(pasta: Path, codigo: int) -> None:
    """Guarda como a caixa terminou da última vez (0 terminou, 2 o limite acabou...): o `equipe jira` usa."""
    dados = json.loads((pasta / "caixa.json").read_text())
    (pasta / "caixa.json").write_text(json.dumps({**dados, "codigo": codigo}, indent=2))


def retomar(caixa_id: str) -> int:
    pasta = CAIXAS / caixa_id
    if not (pasta / "repo").exists():
        print(f"não há o que retomar na caixa {caixa_id} (ela já terminou ou não existe)")
        return 1
    dados = json.loads((pasta / "caixa.json").read_text())
    montagens = _fonte(dados["origem"])[1] if dados["fonte"] == "/origem" else []
    segredos = Path(dados.get("segredos", SEGREDOS))  # o mesmo perfil da ida
    codigo = _rodar(caixa_id, ["equipe", "retomar", "--repo", "/caixa/repo"], montagens, segredos)
    _guardar_registro(pasta, codigo)
    return codigo


def _rodar(caixa_id: str, comando: list[str], montagens: list[str], segredos: Path = SEGREDOS) -> int:
    # Os segredos entram na caixa pelo ambiente do docker (-e NOME, sem o valor: não aparece na lista de processos).
    # Os do Jira ficam de fora: quem fala com o Jira é o `equipe jira`, aqui fora, e os agentes não precisam dele.
    levar = {k: v for k, v in ler_env(segredos).items() if not k.startswith("JIRA_")}
    docker = [
        "docker", "run", "--rm", "--name", f"national-team-{caixa_id}",
        "--user", f"{os.getuid()}:{os.getgid()}",  # os arquivos da caixa ficam com o seu usuário, não com o root
        *[x for nome in levar for x in ("-e", nome)],
        "-e", "HOME=/caixa/home",
        "-e", f"TZ={_fuso()}",  # o relógio da caixa no seu fuso (sem isso, é UTC)
        "-e", f"EQUIPE_PRS_PADRAO={','.join(prs_padrao())}",  # o padrão de PR que você escolheu
        "--shm-size", "1g",  # o Chromium precisa de memória compartilhada
        *rede(),
        "-v", f"{CAIXAS / caixa_id}:/caixa",
        *montagens,
        IMAGEM, *comando,
    ]
    # Se a máquina caiu no meio, pode ter sobrado a caixa parada com este nome: sem tirar, o docker run recusa.
    subprocess.run(["docker", "rm", f"national-team-{caixa_id}"], capture_output=True)  # sem -f: nunca uma que está rodando
    codigo = subprocess.call(docker, env={**os.environ, **levar})
    _anotar_codigo(CAIXAS / caixa_id, codigo)
    return codigo


def _guardar_registro(pasta: Path, codigo: int) -> None:
    """Traz o estudo do repo de volta. Se terminou (0) ou o porteiro recusou (4), apaga o clone e guarda só o .equipe/."""
    estudo = pasta / "repo" / ".equipe" / "padroes.md"
    if estudo.exists():
        destino = REPOS / _nome_do_repo(json.loads((pasta / "caixa.json").read_text())["fonte"], pasta)
        destino.mkdir(parents=True, exist_ok=True)
        shutil.copy(estudo, destino / "padroes.md")
    if codigo not in (0, 4) or not (pasta / "repo").exists():
        return
    registro = pasta / "registro"
    registro.mkdir(exist_ok=True)
    if (pasta / "repo" / ".equipe").exists():
        shutil.move(str(pasta / "repo" / ".equipe"), str(registro / ".equipe"))
    shutil.rmtree(pasta / "repo")
    print(f"o registro desta caixa ficou em {registro}/.equipe (equipe status --repo {registro})", flush=True)


def _estudo(origem: str, fonte: str) -> Path | None:
    """O estudo do repo para levar à caixa: o da sua pasta (o Deutner mantém), ou o guardado da última caixa."""
    if "://" not in origem and not origem.startswith("git@"):
        local = Path(origem).resolve() / ".equipe" / "padroes.md"
        if local.exists():
            return local
    if fonte == "/origem":
        return None  # sem remoto, o estudo só pode vir da própria pasta (acima)
    guardado = REPOS / _nome_do_repo(fonte, None) / "padroes.md"
    return guardado if guardado.exists() else None


def _dono(fonte: str) -> str:
    """https://github.com/dono/repo.git → dono (vazio para um repo local sem remoto)."""
    partes = fonte.split("://", 1)[-1].split("/")
    return partes[1].lower() if len(partes) > 2 else ""


def _nome_do_repo(fonte: str, pasta: Path | None) -> str:
    """https://github.com/dono/repo.git → github.com__dono__repo (o nome da pasta em ~/.equipe/repos)."""
    if fonte == "/origem":  # repo local sem remoto: o nome da pasta
        origem = json.loads((pasta / "caixa.json").read_text())["origem"] if pasta else ""
        return f"local__{Path(origem).name}"
    limpo = fonte.split("://", 1)[-1].removesuffix(".git").strip("/")
    return limpo.replace("/", "__").replace(":", "_")


def _fuso() -> str:
    if os.environ.get("TZ"):
        return os.environ["TZ"]
    try:
        return Path("/etc/timezone").read_text().strip()
    except OSError:
        pass
    destino = str(Path("/etc/localtime").resolve())  # ex.: /usr/share/zoneinfo/America/Sao_Paulo
    return destino.split("zoneinfo/", 1)[1] if "zoneinfo/" in destino else "UTC"


def _fonte(origem: str) -> tuple[str, list[str]]:
    """De onde a caixa clona. Um caminho local vira o endereço do remoto dele, se tiver."""
    if "://" in origem or origem.startswith("git@"):
        return _https(origem), []
    local = Path(origem).resolve()
    remoto = subprocess.run(["git", "remote", "get-url", "origin"], cwd=local, capture_output=True, text=True)
    if remoto.returncode == 0 and remoto.stdout.strip():
        return _https(remoto.stdout.strip()), []
    return "/origem", ["-v", f"{local}:/origem:ro"]  # sem remoto: clona da sua pasta, só para leitura


def _https(url: str) -> str:
    """git@github.com:dono/repo.git → https://github.com/dono/repo.git (a caixa usa token, não chave SSH)."""
    if url.startswith("git@"):
        host, caminho = url[4:].split(":", 1)
        return f"https://{host}/{caminho}"
    return url
