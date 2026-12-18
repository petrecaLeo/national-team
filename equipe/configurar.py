"""Configuração da primeira vez: confere a máquina, guarda os segredos e monta a imagem da caixa.

Cada item que falta vem com o que é, para que serve e como instalar. Cada segredo vem com para que serve,
como gerar e onde fica. Os segredos são digitados escondidos no terminal da pessoa e vão para
~/.equipe/segredos.env, que só ela consegue ler. Eles nunca passam pela conversa com o Claude.
Rodar de novo serve para trocar um segredo: Enter mantém o que já está guardado.
"""

import json
import os
import platform
import re
import select
import shutil
import subprocess
import sys
import tempfile
import termios
from pathlib import Path

from . import caixa
from .jira import ErroJira, Jira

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


# Para onde abrir PR nos repos sem fluxo anotado ("principal" = a branch padrão do repo; vazio = só o push).
OPCOES_PR = {"1": ["principal"], "2": ["stg"], "3": ["principal", "stg"], "4": []}

# Tamanho mínimo de cada segredo: pega o token que foi colado pela metade.
MINIMO = {"CLAUDE_CODE_OAUTH_TOKEN": 90, "ANTHROPIC_API_KEY": 90, "GITHUB_TOKEN": 40, "JIRA_TOKEN": 20}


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

    if not caixa.SEGREDOS.exists():
        tudo_ok = False
        _item("segredos da caixa", False,
              "a caixa não tem o seu login: precisa de um token do Claude, um do GitHub e do nome que assina os commits",
              "equipe configurar   (no seu terminal: ele explica cada um, pede com a digitação escondida e guarda)")
    for nome, arquivo in caixa.perfis().items():
        guardados, donos = caixa.ler_env(arquivo), caixa.donos(arquivo)
        if nome == "padrão":
            cobre = "vale para os repos que nenhum outro perfil cobre"
        else:
            cobre = f"repos de {', '.join(donos)}" if donos else f"só com --perfil {nome} (não cobre nenhum dono de repo)"
        print(f"  ✓ perfil {nome}: {cobre} · {_conteudo(guardados)}")
        comando = "equipe configurar" + ("" if nome == "padrão" else f" --perfil {nome}")
        for chave, minimo in MINIMO.items():
            if chave in guardados and len(guardados[chave]) < minimo:
                tudo_ok = _item(f"{chave} do perfil {nome} completo", False, "ele foi colado só pela metade e não funciona",
                                f"{comando}   (Enter mantém os outros segredos; só esse é pedido de novo)") and tudo_ok
    if caixa.SEGREDOS.exists() and len(caixa.perfis()) == 1:
        print("    (usa outra conta em alguns repos, como a do trabalho? crie um perfil: equipe configurar --perfil trabalho)")

    escolhido = caixa.PREFERENCIAS.exists() and "prs_padrao" in json.loads(caixa.PREFERENCIAS.read_text())
    print(f"  {'✓' if escolhido else '·'} PRs nos repos sem fluxo anotado: {_descrever(caixa.prs_padrao())}"
          + ("" if escolhido else " (o padrão; para escolher outro: equipe configurar)"))

    imagem_ok = docker_ok and subprocess.run(["docker", "image", "inspect", caixa.IMAGEM], capture_output=True).returncode == 0
    tudo_ok &= _item(f"imagem da caixa ({caixa.IMAGEM})", imagem_ok,
                     "a caixa já montada, com Node, Chromium, Claude Code e o motor. Monta uma vez (alguns minutos, uns 4 GB)",
                     "equipe configurar   (ou só a imagem: docker build --network host -t " f"{caixa.IMAGEM} -f {caixa.RAIZ}/docker/Dockerfile {caixa.RAIZ})")
    if imagem_ok:
        rede = " (pela rede do computador)" if caixa.rede() else ""
        tudo_ok &= _item(f"internet na caixa{rede}", caixa.internet_na_caixa(),
                         "a caixa clona o repo, fala com o Claude e abre os PRs pela internet",
                         "no Linux, isso costuma ser a VPN (o FortiClient, por exemplo): desligue a VPN, "
                         f"ou ponha a linha EQUIPE_REDE=host em {caixa.SEGREDOS} (ou rode `equipe configurar`, que oferece)")

    print("\nTudo pronto." if tudo_ok else "\nOs itens com ✗ explicam o que falta e o comando para resolver.")
    return 0 if tudo_ok else 1


def configurar(perfil: str | None = None) -> int:
    """Sem perfil: o perfil padrão (vale para todos os repos), a preferência de PR, a imagem e o atalho.
    Com perfil: só as contas de outro perfil (ex.: trabalho) e os donos de repo que ele cobre."""
    if not os.isatty(0):
        print("Rode `equipe configurar` direto no seu terminal: ele pede os segredos com a digitação escondida.")
        return 1
    if perfil in ("padrão", "padrao"):
        perfil = None
    if perfil and not re.fullmatch(r"[a-z0-9_-]+", perfil):
        print("O nome do perfil usa só letras minúsculas, números, - e _ (ex.: trabalho).")
        return 1
    arquivo = caixa.PERFIS / f"{perfil}.env" if perfil else caixa.SEGREDOS

    print("Configuração da caixa Docker da national-team.\n")
    print("A caixa é um computador descartável onde o Rodrigues e a equipe trabalham, num clone do repo.")
    if perfil:
        print(f"Este é o perfil {perfil}: as contas que a caixa usa em alguns repos (ex.: os do trabalho).")
        print("Você escolhe de quais donos de repo ele cuida; nos outros repos, a caixa usa o perfil padrão")
        print("(o do `equipe configurar`, sem --perfil). A troca é sozinha, pelo dono do repo.\n")
    else:
        print("Este é o perfil padrão: vale para todos os repos. Se você usa outra conta em alguns repos")
        print("(ex.: os do trabalho), depois crie um perfil para ela: equipe configurar --perfil trabalho\n")
    print("Como a caixa não tem o seu login, ela precisa de três coisas guardadas nesta máquina:\n")
    print(_seguranca(arquivo) + "\n")
    atuais = caixa.ler_env(arquivo)
    if atuais:
        print("Você já tem segredos guardados: em cada item, dá para manter o que está lá.\n")
    segredos = {}

    print("─" * 70)
    print("1. Acesso ao Claude: para os agentes dentro da caixa conversarem com o Claude.\n")
    segredos.update(_acesso_claude(atuais))

    print("\n" + "─" * 70)
    print("2. Acesso ao GitHub: para a caixa clonar o repo, fazer o push da branch e abrir os PRs.\n")
    segredos["GITHUB_TOKEN"] = _token_github(atuais.get("GITHUB_TOKEN", ""))

    print("\n" + "─" * 70)
    print("3. Quem assina os commits feitos na caixa (aparece como autor no GitHub).\n")
    nome = _pergunta("   Nome", atuais.get("GIT_AUTHOR_NAME") or _git_global("user.name"))
    email = _pergunta("   E-mail", atuais.get("GIT_AUTHOR_EMAIL") or _git_global("user.email"))
    for papel in ("AUTHOR", "COMMITTER"):
        segredos[f"GIT_{papel}_NAME"], segredos[f"GIT_{papel}_EMAIL"] = nome, email

    if perfil:
        print("\n" + "─" * 70)
        print("4. De quais repos este perfil cuida.\n")
        print("   A caixa olha o dono do repo no GitHub (o usuário ou a organização: github.com/<dono>/repo)")
        print("   e usa este perfil quando o dono está nesta lista.\n")
        sugestao = atuais.get("EQUIPE_DONOS") or ",".join(_contas_do_token(segredos["GITHUB_TOKEN"]))
        if sugestao and not atuais.get("EQUIPE_DONOS"):
            print(f"   O token do GitHub deste perfil tem acesso a: {sugestao}")
        donos = _pergunta("   Donos, separados por vírgula", sugestao)
        segredos["EQUIPE_DONOS"] = ",".join(d.strip() for d in donos.split(",") if d.strip())

    print("\n" + "─" * 70)
    print(f"{5 if perfil else 4}. Jira (opcional): para a equipe pegar sozinha os cards do Jira.\n")
    segredos.update(_jira(atuais))
    if atuais.get("EQUIPE_REDE"):  # a escolha do passo da imagem (a rede da caixa), de uma vez anterior
        segredos["EQUIPE_REDE"] = atuais["EQUIPE_REDE"]

    arquivo.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    arquivo.write_text("".join(f"{k}={v}\n" for k, v in segredos.items()))
    arquivo.chmod(0o600)
    print(f"\n✓ Guardado em {arquivo} (só o seu usuário lê).")
    if perfil:
        cobre = segredos["EQUIPE_DONOS"] or f"nenhum: só quando você pedir, com --perfil {perfil}"
        print(f"\nPronto! A caixa usa o perfil {perfil} nos repos de: {cobre}.")
        print("Para conferir: equipe configurar --checar")
        if "JIRA_URL" in segredos:
            print(f"Com o Jira: `equipe jira --perfil {perfil} --so-listar` mostra a fila sem fazer nada.")
        return 0

    print("\n" + "─" * 70)
    print("5. Para onde a equipe abre os PRs no fim de cada tarefa.\n")
    print("   Cada repo pode ter o próprio fluxo: na primeira tarefa num repo, o Deutner pergunta e anota,")
    print("   e o fluxo anotado sempre vale. Esta resposta é o padrão para os repos que ainda não têm fluxo")
    print("   anotado (por exemplo, quando só o Rodrigues trabalhou neles). A equipe nunca faz merge.\n")
    print("   [1] a branch principal do repo (main ou master)")
    print("   [2] stg")
    print("   [3] a principal e a stg (um PR para cada)")
    print("   [4] nenhuma: só faz o push e deixa o comando do PR pronto")
    print("   Se o repo não tiver uma dessas branches, o PR dela é pulado, com aviso.\n")
    atual = next((k for k, v in OPCOES_PR.items() if v == caixa.prs_padrao()), "4")
    prs = OPCOES_PR[_escolha("   Qual vai ser o padrão?", list(OPCOES_PR), atual)]
    caixa.PREFERENCIAS.write_text(json.dumps({"prs_padrao": prs}, indent=2) + "\n")
    print(f"✓ Padrão: {_descrever(prs)}. Guardado em {caixa.PREFERENCIAS}.")

    print("\n" + "─" * 70)
    print(f"6. A imagem da caixa ({caixa.IMAGEM}): a caixa já montada, com Node, Chromium, Claude Code e o motor.")
    print("   Monta uma vez. Leva alguns minutos e ocupa uns 4 GB.\n")
    if subprocess.run(["docker", "image", "inspect", caixa.IMAGEM], capture_output=True).returncode == 0:
        print("   ✓ Já está montada.")
    elif _escolha("   Montar agora?", ["s", "n"], "s") == "s":
        if caixa.construir_imagem() != 0:
            print("✗ A imagem não foi montada. Veja o erro acima e rode `equipe configurar` de novo.")
            return 1
        print("✓ Imagem pronta.")
    if subprocess.run(["docker", "image", "inspect", caixa.IMAGEM], capture_output=True).returncode == 0:
        if caixa.internet_na_caixa():
            print("   ✓ A caixa alcança a internet.")
        else:
            print("\n   ✗ A caixa não alcança a internet. No Linux, isso costuma ser a VPN (o FortiClient, por exemplo).")
            print("   Dá para a caixa usar a rede do computador: aí ela sai pela VPN, como os outros programas.")
            print("   O preço: ela também enxerga os serviços abertos só neste computador (os do localhost).")
            if _escolha("   Usar a rede do computador?", ["s", "n"], "s") == "s":
                segredos["EQUIPE_REDE"] = "host"
                arquivo.write_text("".join(f"{k}={v}\n" for k, v in segredos.items()))
                print("   ✓ Pronto: a caixa alcança a internet." if caixa.internet_na_caixa() else
                      "   ✗ Nem assim: confira a sua conexão e rode `equipe configurar --checar`.")

    atalho = Path.home() / ".local" / "bin" / "equipe"
    if atalho.is_symlink() and "/plugins/cache/" in os.readlink(atalho):
        _criar_atalho(atalho)  # o link antigo ficava preso numa versão do plugin
        print("\n✓ Atalho atualizado: agora acompanha as atualizações do plugin.")
    elif not atalho.exists():
        print("\n" + "─" * 70)
        print(f"7. Atalho: para chamar `equipe` de qualquer pasta (o cron também usa), crio um em {atalho.parent}.\n")
        if _escolha("   Criar?", ["s", "n"], "s") == "s":
            _criar_atalho(atalho)
            print("✓ Atalho criado.")

    print("\nPronto! Para conferir: equipe configurar --checar")
    print("Para usar: /rodrigues <tarefa> no Claude Code, ou peça ao /deutner para rodar na caixa.")
    if "JIRA_URL" in segredos:
        print("Com o Jira: `equipe jira --so-listar` mostra a fila sem fazer nada; `equipe jira` faz os cards.")
    return 0


def _seguranca(arquivo: Path) -> str:
    return f"""   Onde ficam: em {arquivo}, com permissão só para o seu usuário.
   Não ficam em nenhum repo, não entram na imagem Docker e não passam pela conversa com o Claude:
   você digita escondido, aqui no terminal. A caixa só recebe os segredos na hora em que roda.
   Para ver quais existem (sem mostrar os valores): equipe configurar --checar
   Para trocar um: rode o mesmo comando de novo (Enter mantém o que já está guardado).
   Para apagar: rm {arquivo}"""


def _conteudo(guardados: dict) -> str:
    """O que um perfil tem, sem mostrar valor nenhum (o autor dos commits ajuda a saber de quem é)."""
    partes = [nome for chave, nome in (("CLAUDE_CODE_OAUTH_TOKEN", "token do Claude"), ("ANTHROPIC_API_KEY", "chave de API do Claude"),
                                       ("GITHUB_TOKEN", "token do GitHub")) if chave in guardados]
    if "GIT_AUTHOR_NAME" in guardados:
        partes.append(f"commits como {guardados['GIT_AUTHOR_NAME']}")
    if guardados.get("JIRA_URL"):
        partes.append(f"Jira de {guardados['JIRA_URL'].split('://')[-1]}")
    return ", ".join(partes)


def _jira(atuais: dict) -> dict:
    print("   Com o Jira ligado, `equipe jira` procura os cards atribuídos a uma conta (o ideal é uma conta robô,")
    print("   só para isso) e faz um de cada vez, na caixa. Ele comenta no card quando começa e quando termina")
    print("   (com os PRs e as decisões), e pergunta no card quando falta informação, como o repo.")
    print("   Quem não usa Jira pula este passo.\n")
    guardado = {k: v for k, v in atuais.items() if k.startswith("JIRA_")}
    if guardado.get("JIRA_URL"):
        conta = _conta_jira(guardado)
        if _escolha(f"   Já tem o Jira de {guardado['JIRA_URL']} guardado"
                    f"{' (conta ' + conta + ')' if conta else ''}. Manter?", ["s", "n"], "s") == "s":
            return guardado
        if _escolha("   Desligar o Jira neste perfil?", ["s", "n"], "n") == "s":
            return {}
    elif _escolha("   Usar o Jira neste perfil?", ["s", "n"], "n") == "n":
        return {}

    print("\n   O token é da conta que vai pegar os cards. Entre com ela em")
    print("   https://id.atlassian.com/manage-profile/security/api-tokens e clique em \"Create API token\"")
    print("   (o simples, sem escopos). Dê um nome (ex.: national-team), escolha a validade e copie.\n")
    url, email = guardado.get("JIRA_URL", ""), guardado.get("JIRA_EMAIL", "")
    while True:  # numa nova tentativa, Enter mantém o endereço e o e-mail da anterior
        url = _pergunta("   Endereço do Jira (ex.: https://empresa.atlassian.net)", url).rstrip("/")
        if not url.startswith("http"):
            url = "https://" + url
        email = _pergunta("   E-mail da conta", email)
        token = _segredo("   Cole o token do Jira", r"^\S", MINIMO["JIRA_TOKEN"])
        novo = {"JIRA_URL": url, "JIRA_EMAIL": email, "JIRA_TOKEN": token}
        conta = _conta_jira(novo)
        if conta:
            print(f"   ✓ Funcionou: a equipe vai pegar os cards atribuídos a {conta}.")
            break
        print("   ✗ O Jira não aceitou. Confira o endereço, o e-mail e o token, e tente de novo.\n")

    print("\n   No fim de cada card, a equipe também pode mover o card para uma coluna (ex.: Code Review).")
    coluna = input("   Nome da coluna, como aparece no quadro (Enter = não mover): ").strip()
    return {**novo, **({"JIRA_MOVER_PARA": coluna} if coluna else {})}


def _conta_jira(cred: dict) -> str:
    """O nome da conta do Jira, se as credenciais funcionam. Vazio se não."""
    try:
        return Jira(cred["JIRA_URL"], cred.get("JIRA_EMAIL", ""), cred.get("JIRA_TOKEN", "")).eu().get("displayName", "?")
    except (ErroJira, ValueError):
        return ""


def _contas_do_token(token: str) -> list[str]:
    """A conta e as organizações que um token do GitHub enxerga: a sugestão de donos para um perfil."""
    if not shutil.which("gh"):
        return []
    env = {**os.environ, "GH_TOKEN": token}
    contas = []
    for rota, filtro in (("user", ".login"), ("user/orgs", ".[].login")):
        r = subprocess.run(["gh", "api", rota, "--jq", filtro], capture_output=True, text=True, env=env)
        contas += r.stdout.split() if r.returncode == 0 else []
    return contas


def _descrever(prs: list[str]) -> str:
    if not prs:
        return "nenhum (só o push)"
    return "PR para " + " e ".join("a branch principal" if b == "principal" else b for b in prs)


def _criar_atalho(atalho: Path) -> None:
    """Instalado como plugin, cada versão fica numa pasta (.../national-team/0.2.0/): o atalho chama a mais nova.
    Fora do plugin (uma cópia do repo), é um link simples."""
    atalho.parent.mkdir(parents=True, exist_ok=True)
    atalho.unlink(missing_ok=True)
    if "/plugins/cache/" not in str(caixa.RAIZ):
        atalho.symlink_to(caixa.RAIZ / "bin" / "equipe")
        return
    versoes = caixa.RAIZ.parent
    atalho.write_text("#!/bin/sh\n# atalho da national-team: chama a versão instalada mais nova do plugin\n"
                      f'exec "$(ls -d "{versoes}"/*/bin/equipe | sort -V | tail -n 1)" "$@"\n')
    atalho.chmod(0o755)


def _acesso_claude(atuais: dict) -> dict:
    chave = next((k for k in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY") if atuais.get(k)), None)
    if chave and len(atuais[chave]) < MINIMO[chave]:
        print("   ⚠ O que está guardado está incompleto (foi colado só um pedaço). Vamos guardar de novo.\n")
    elif chave:
        tipo = "o token da sua assinatura" if chave == "CLAUDE_CODE_OAUTH_TOKEN" else "uma chave de API"
        if _escolha(f"   Já tem {tipo} guardado. Manter?", ["s", "n"], "s") == "s":
            guardado = {k: atuais[k] for k in (chave, "EQUIPE_USAR_API_KEY") if k in atuais}
            if _claude_aceita(guardado) is not False:
                return guardado
            print("   Vamos guardar outro.\n")

    print("   [1] Token da sua assinatura (recomendado para uso pessoal)")
    print("       Gasta o limite da sua assinatura, junto com o seu uso do dia.")
    print("       Como gerar: abra outro terminal e rode `claude setup-token`. Ele abre o navegador,")
    print("       você entra com a conta que vai pagar o uso, confirma, e ele mostra um token que")
    print("       começa com sk-ant-oat. O token costuma aparecer quebrado em 2 ou 3 linhas: selecione")
    print("       todas, do sk-ant-oat até o fim, e cole aqui de uma vez.")
    print("       O token é pessoal: não compartilhe. Trate como uma senha.\n")
    print("   [2] Chave de API (para um robô do time)")
    print("       Paga por uso, na conta da empresa. Dá para pôr um teto de gasto no painel.")
    print("       Como gerar: https://console.anthropic.com > API Keys. Começa com sk-ant-api.\n")
    usar_token = _escolha("   Qual você vai usar?", ["1", "2"], "1") == "1"
    while True:
        if usar_token:
            novo = {"CLAUDE_CODE_OAUTH_TOKEN": _segredo("   Cole o token", r"^sk-ant-oat", MINIMO["CLAUDE_CODE_OAUTH_TOKEN"])}
        else:  # sem EQUIPE_USAR_API_KEY, o motor tira a chave do ambiente para não cobrar sem querer
            novo = {"ANTHROPIC_API_KEY": _segredo("   Cole a chave", r"^sk-ant-api", MINIMO["ANTHROPIC_API_KEY"]),
                    "EQUIPE_USAR_API_KEY": "1"}
        if _claude_aceita(novo) is not False:
            return novo


def _claude_aceita(acesso: dict) -> bool | None:
    """Testa o acesso com uma chamada mínima ao Haiku (custo desprezível). None = não deu para testar."""
    if not shutil.which("claude"):
        print("   (sem o Claude Code nesta máquina não dá para testar agora; a caixa testa quando rodar)")
        return None
    print("   Testando com uma chamada mínima ao Claude (custo desprezível)...", flush=True)
    # num HOME vazio e sem as variáveis do Claude desta máquina: testa só o que vai para a caixa
    limpo = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
    with tempfile.TemporaryDirectory() as casa:
        try:
            r = subprocess.run(["claude", "-p", "--model", "claude-haiku-5-5", "--effort", "low", "--output-format", "json"],
                               input="Responda só: ok", capture_output=True, text=True, timeout=120, cwd=casa,
                               env={**limpo, **acesso, "HOME": casa},
                               start_new_session=True)  # sem o terminal: senão o claude tenta usá-lo e fica esperando
            resposta = json.loads(r.stdout)
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            print("   (o teste não respondeu; sigo sem testar, e a caixa testa quando rodar)")
            return None
    texto = str(resposta.get("result", ""))
    if not resposta.get("is_error"):
        print("   ✓ Funcionou.")
        return True
    if re.search(r"limit|429|529|overloaded", texto, re.IGNORECASE):  # o token entrou, mas o limite acabou
        print(f"   (o token entrou, mas o Claude respondeu: {texto[:120]}. Guardo assim mesmo.)")
        return None
    print("   ✗ O Claude recusou. Quase sempre é o token colado pela metade: ele aparece quebrado em")
    print("     2 ou 3 linhas, e é preciso selecionar todas, do sk-ant-oat até o fim. Cole de novo.")
    return False


def _token_github(atual: str) -> str:
    if len(atual) >= MINIMO["GITHUB_TOKEN"]:
        dono = _conta_github(atual)
        if _escolha(f"   Já tem o token {'da conta ' + dono if dono else 'do GitHub'} guardado. Manter?", ["s", "n"], "s") == "s":
            return atual

    print("   Se você já usa o gh, dá para aproveitar o token dele. Senão, gere um em:")
    print("   github.com > Settings > Developer settings > Personal access tokens > Fine-grained tokens,")
    print("   com acesso aos repos que a equipe vai mexer e permissão de leitura e escrita em")
    print("   Contents e Pull requests.\n")
    contas = []
    if shutil.which("gh"):
        status = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
        contas = re.findall(r"account (\S+)", status.stdout + status.stderr)
    for conta in dict.fromkeys(contas):
        if _escolha(f"   Usar a conta {conta}, que já está logada no gh?", ["s", "n"], "s") == "s":
            return subprocess.run(["gh", "auth", "token", "--user", conta], capture_output=True, text=True).stdout.strip()
    return _segredo("   Cole o token do GitHub", r"^(gh[pousr]_|github_pat_)", MINIMO["GITHUB_TOKEN"])


def _conta_github(token: str) -> str:
    """De quem é o token, só para mostrar na pergunta. Vazio se não der para saber."""
    if not shutil.which("gh"):
        return ""
    r = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True,
                       env={**os.environ, "GH_TOKEN": token})
    return r.stdout.strip() if r.returncode == 0 else ""


def _item(nome: str, ok: bool, para_que: str, instalar: str) -> bool:
    if ok:
        print(f"  ✓ {nome}")
    else:
        print(f"  ✗ {nome}\n      para quê: {para_que}\n      como resolver: {instalar}")
    return ok


def _segredo(texto: str, formato: str, minimo: int) -> str:
    while True:
        valor = _ler_escondido(f"{texto} (não aparece na tela): ")
        if not re.match(formato, valor):
            print("   Isso não parece o formato certo. Tente de novo.")
        elif len(valor) < minimo:
            print(f"   Veio só um pedaço ({len(valor)} caracteres; o inteiro tem mais de {minimo}).")
            print("   Copie de novo, do começo ao fim, e cole aqui.")
        else:
            return valor


def _ler_escondido(texto: str) -> str:
    """Como o getpass, mas junta as linhas de um token colado quebrado em várias.

    O getpass lê só a primeira linha e descarta o resto: o token ficava pela metade.
    """
    print(texto, end="", flush=True)
    antes = termios.tcgetattr(0)
    sem_eco = antes[:]
    sem_eco[3] &= ~termios.ECHO
    termios.tcsetattr(0, termios.TCSANOW, sem_eco)
    try:
        linhas = [sys.stdin.readline()]
        while select.select([sys.stdin], [], [], 0.3)[0]:  # o resto da colagem chega junto
            linhas.append(sys.stdin.readline())
    finally:
        termios.tcsetattr(0, termios.TCSANOW, antes)
        print()
    # token não tem espaço: alguns terminais colam as quebras de linha como espaços
    return re.sub(r"\s+", "", "".join(linhas))


def _pergunta(texto: str, padrao: str) -> str:
    return input(f"{texto}{f' [{padrao}]' if padrao else ''}: ").strip() or padrao


def _escolha(texto: str, opcoes: list[str], padrao: str) -> str:
    while True:
        r = input(f"{texto} ({'/'.join(opcoes)}, Enter = {padrao}): ").strip().lower() or padrao
        if r in opcoes:
            return r


def _git_global(chave: str) -> str:
    return subprocess.run(["git", "config", "--global", chave], capture_output=True, text=True).stdout.strip()
