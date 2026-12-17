"""Configuração da primeira vez: confere a máquina, guarda os segredos e monta a imagem da caixa.

Cada item que falta vem com o que é, para que serve e como instalar. Cada segredo vem com para que serve,
como gerar e onde fica. Os segredos são digitados escondidos no terminal da pessoa e vão para
~/.equipe/segredos.env, que só ela consegue ler. Eles nunca passam pela conversa com o Claude.
"""

import getpass
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from . import caixa

MAC = platform.system() == "Darwin"

# (nome, para que serve, como instalar, como conferir)
PARA_O_DEUTNER = [
    ("git", "controla as versões do código: a equipe cria uma branch e faz um commit por etapa",
     "brew install git" if MAC else "sudo apt install git",
     lambda: bool(shutil.which("git"))),
    ("uv", "roda o motor da equipe (Python) com as dependências certas, sem mexer no Python da sua máquina",
     "curl -LsSf https://astral.sh/uv/install.sh | sh",
     lambda: bool(shutil.which("uv"))),
    ("Claude Code", "é ele que roda cada agente (claude -p), com o seu login",
     "curl -fsSL https://claude.ai/install.sh | bash   (depois rode `claude` uma vez e faça o login)",
     lambda: bool(shutil.which("claude"))),
    ("Node 18+ e npx", "a Ohara e o Soares controlam o navegador pelo Playwright, que roda em Node",
     "brew install node" if MAC else "instale pelo nvm: https://github.com/nvm-sh/nvm e depois `nvm install 20`",
     lambda: bool(shutil.which("npx"))),
    ("Chromium do Playwright", "o navegador onde a Ohara e o Soares testam as telas, em celular, tablet e desktop",
     "npx playwright install chromium",
     lambda: any((Path.home() / ("Library/Caches" if MAC else ".cache") / "ms-playwright").glob("chromium*"))),
    ("gh (GitHub CLI)", "abre os PRs no fim (o Deutner oferece; o Rodrigues abre sozinho)",
     ("brew install gh" if MAC else "veja https://cli.github.com") + "   e depois `gh auth login`",
     lambda: bool(shutil.which("gh"))),
]

SEGURANCA = f"""   Onde ficam: em {caixa.SEGREDOS}, com permissão só para o seu usuário.
   Não ficam em nenhum repo, não entram na imagem Docker e não passam pela conversa com o Claude:
   você digita escondido, aqui no terminal. A caixa só recebe os segredos na hora em que roda.
   Para ver quais existem (sem mostrar os valores): equipe configurar --checar
   Para apagar tudo: rm {caixa.SEGREDOS}"""


def checar() -> int:
    """Mostra o que está pronto e explica o que falta, sem mostrar segredo nenhum."""
    tudo_ok = True
    print("Para o /deutner (a equipe trabalha na sua pasta, com o seu login do Claude Code):")
    for nome, para_que, instalar, conferir in PARA_O_DEUTNER:
        tudo_ok &= _item(nome, conferir(), para_que, instalar)

    print("\nPara o Rodrigues na caixa Docker (um computador descartável: a equipe trabalha num clone,")
    print("sem mexer na sua pasta nem nas suas portas, e você continua trabalhando):")
    tem_docker = bool(shutil.which("docker"))
    docker_ok = tem_docker and subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    tudo_ok &= _item("Docker", tem_docker, "roda a caixa",
                     "veja https://docs.docker.com/engine/install/" if not MAC else "instale o Docker Desktop: https://docs.docker.com/desktop/")
    if tem_docker:
        tudo_ok &= _item("Docker rodando, com acesso do seu usuário", docker_ok, "sem isso a caixa não sobe",
                         "inicie o Docker; no Linux, para usar sem sudo: sudo usermod -aG docker $USER (e entre de novo na sessão)")

    if caixa.SEGREDOS.exists():
        chaves = [linha.split("=", 1)[0] for linha in caixa.SEGREDOS.read_text().splitlines() if "=" in linha]
        print(f"  ✓ segredos guardados ({', '.join(chaves)})")
    else:
        tudo_ok = False
        _item("segredos da caixa", False,
              "a caixa não tem o seu login: precisa de um token do Claude, um do GitHub e do nome que assina os commits",
              "equipe configurar   (no seu terminal: ele explica cada um, pede com a digitação escondida e guarda)")

    imagem_ok = docker_ok and subprocess.run(["docker", "image", "inspect", caixa.IMAGEM], capture_output=True).returncode == 0
    tudo_ok &= _item(f"imagem da caixa ({caixa.IMAGEM})", imagem_ok,
                     "a caixa já montada, com Node, Chromium, Claude Code e o motor. Monta uma vez (alguns minutos, uns 4 GB)",
                     "equipe configurar   (ou só a imagem: docker build -t " f"{caixa.IMAGEM} -f {caixa.RAIZ}/docker/Dockerfile {caixa.RAIZ})")

    print("\nTudo pronto." if tudo_ok else "\nOs itens com ✗ explicam o que falta e o comando para resolver.")
    return 0 if tudo_ok else 1


def configurar() -> int:
    if not os.isatty(0):
        print("Rode `equipe configurar` direto no seu terminal: ele pede os segredos com a digitação escondida.")
        return 1

    print("Configuração da caixa Docker da national-team.\n")
    print("A caixa é um computador descartável onde o Rodrigues e a equipe trabalham, num clone do repo.")
    print("Como ela não tem o seu login, precisa de três coisas guardadas nesta máquina:\n")
    print(SEGURANCA + "\n")
    segredos = {}

    print("─" * 70)
    print("1. Acesso ao Claude: para os agentes dentro da caixa conversarem com o Claude.\n")
    print("   [1] Token da sua assinatura (recomendado para uso pessoal)")
    print("       Gasta o limite da sua assinatura, junto com o seu uso do dia.")
    print("       Como gerar: abra outro terminal e rode `claude setup-token`. Ele abre o navegador,")
    print("       você confirma, e ele mostra um token que começa com sk-ant-oat. Copie e cole aqui.")
    print("       O token é pessoal: não compartilhe. Trate como uma senha.\n")
    print("   [2] Chave de API (para um robô do time)")
    print("       Paga por uso, na conta da empresa. Dá para pôr um teto de gasto no painel.")
    print("       Como gerar: https://console.anthropic.com > API Keys. Começa com sk-ant-api.\n")
    if _escolha("   Qual você vai usar?", ["1", "2"], "1") == "1":
        segredos["CLAUDE_CODE_OAUTH_TOKEN"] = _segredo("   Cole o token", r"^sk-ant-oat")
    else:
        segredos["ANTHROPIC_API_KEY"] = _segredo("   Cole a chave", r"^sk-ant-api")
        segredos["EQUIPE_USAR_API_KEY"] = "1"  # sem isso, o motor tira a chave do ambiente para não cobrar sem querer

    print("\n" + "─" * 70)
    print("2. Acesso ao GitHub: para a caixa clonar o repo, fazer o push da branch e abrir os PRs.\n")
    print("   Se você já usa o gh, dá para aproveitar o token dele. Senão, gere um em:")
    print("   github.com > Settings > Developer settings > Personal access tokens > Fine-grained tokens,")
    print("   com acesso aos repos que a equipe vai mexer e permissão de leitura e escrita em")
    print("   Contents e Pull requests.\n")
    segredos["GITHUB_TOKEN"] = _token_github()

    print("\n" + "─" * 70)
    print("3. Quem assina os commits feitos na caixa (aparece como autor no GitHub).\n")
    nome = _pergunta("   Nome", _git_global("user.name"))
    email = _pergunta("   E-mail", _git_global("user.email"))
    for papel in ("AUTHOR", "COMMITTER"):
        segredos[f"GIT_{papel}_NAME"], segredos[f"GIT_{papel}_EMAIL"] = nome, email

    caixa.SEGREDOS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    caixa.SEGREDOS.write_text("".join(f"{k}={v}\n" for k, v in segredos.items()))
    caixa.SEGREDOS.chmod(0o600)
    print(f"\n✓ Guardado em {caixa.SEGREDOS} (só o seu usuário lê).")

    print("\n" + "─" * 70)
    print(f"4. A imagem da caixa ({caixa.IMAGEM}): a caixa já montada, com Node, Chromium, Claude Code e o motor.")
    print("   Monta uma vez. Leva alguns minutos e ocupa uns 4 GB.\n")
    if _escolha("   Montar agora?", ["s", "n"], "s") == "s":
        if caixa.construir_imagem() != 0:
            print("✗ A imagem não foi montada. Veja o erro acima e rode `equipe configurar` de novo.")
            return 1
        print("✓ Imagem pronta.")

    atalho = Path.home() / ".local" / "bin" / "equipe"
    if not atalho.exists():
        print("\n" + "─" * 70)
        print(f"5. Atalho: para chamar `equipe` de qualquer pasta (o cron também usa), crio um link em {atalho.parent}.\n")
        if _escolha("   Criar?", ["s", "n"], "s") == "s":
            atalho.parent.mkdir(parents=True, exist_ok=True)
            atalho.symlink_to(caixa.RAIZ / "bin" / "equipe")
            print("✓ Atalho criado.")

    print("\nPronto! Para conferir: equipe configurar --checar")
    print("Para usar: /rodrigues <tarefa> no Claude Code, ou peça ao /deutner para rodar na caixa.")
    return 0


def _item(nome: str, ok: bool, para_que: str, instalar: str) -> bool:
    if ok:
        print(f"  ✓ {nome}")
    else:
        print(f"  ✗ {nome}\n      para quê: {para_que}\n      como resolver: {instalar}")
    return ok


def _token_github() -> str:
    contas = []
    if shutil.which("gh"):
        status = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
        contas = re.findall(r"account (\S+)", status.stdout + status.stderr)
    for conta in dict.fromkeys(contas):
        if _escolha(f"   Usar a conta {conta}, que já está logada no gh?", ["s", "n"], "s") == "s":
            return subprocess.run(["gh", "auth", "token", "--user", conta], capture_output=True, text=True).stdout.strip()
    return _segredo("   Cole o token do GitHub", r"^(gh[pousr]_|github_pat_)")


def _segredo(texto: str, formato: str) -> str:
    while True:
        valor = getpass.getpass(f"{texto} (não aparece na tela): ").strip()
        if re.match(formato, valor):
            return valor
        print("   Isso não parece o formato certo. Tente de novo.")


def _pergunta(texto: str, padrao: str) -> str:
    return input(f"{texto} [{padrao}]: ").strip() or padrao


def _escolha(texto: str, opcoes: list[str], padrao: str) -> str:
    while True:
        r = input(f"{texto} ({'/'.join(opcoes)}, Enter = {padrao}): ").strip().lower() or padrao
        if r in opcoes:
            return r


def _git_global(chave: str) -> str:
    return subprocess.run(["git", "config", "--global", chave], capture_output=True, text=True).stdout.strip()
