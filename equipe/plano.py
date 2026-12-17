"""Encaixe 1: o formato do plano.

O planejador (Deutner, que conversa; ou Rodrigues, que decide sozinho) estuda o repo e escreve
um JSON neste formato. O motor só lê, e cada agente recebe o pedaço que precisa.
A validação é com pydantic, que funciona como o zod no TS. As descrições dos campos são
as instruções para quem escreve o plano: elas viram o JSON Schema (Plano.model_json_schema()).
"""

from pathlib import Path

from pydantic import BaseModel, Field


class Padroes(BaseModel):
    """Como este repo trabalha. É o que faz os agentes parecerem gente do time, e não uma IA perdida."""

    stack: str = Field(description="Linguagem, framework e as versões das bibliotecas que importam para a tarefa, e o que cada uma oferece (ex.: tailwind 3.4 + tailwind-variants 0.2 para variantes de componente)")
    organizacao: str = Field(description="Onde fica cada coisa: componentes, páginas, rotas, serviços, hooks, tipos, estilos, utils. Com caminhos reais")
    codigo: str = Field(description="Como o time escreve: estilo (tailwind? tv? css?), utils e componentes que já existem e quando usar cada um, onde ficam as tipagens, tratamento de erro, padrão dos commits recentes que foram aprovados")
    nomes: str = Field(description="Idioma (português ou inglês) e convenções de nomes de arquivos, componentes, funções, variáveis e rotas, com exemplos reais")
    testes: str = Field(description="O repo testa esse tipo de coisa? Onde, com quê e como rodar. Se não testa, escreva explicitamente: não criar testes")
    commits: str = Field(description="Padrão das mensagens de commit e dos nomes de branch, com exemplos reais tirados do git log")
    referencias: list[str] = Field(description="Arquivos existentes que servem de modelo para esta tarefa (o Westim copia a forma deles)")


class Servico(BaseModel):
    nome: str = Field(description="Ex.: api, web")
    comando: str = Field(description="Como subir, ex.: npm run dev")
    pasta: str = Field(default=".", description="Pasta onde rodar o comando, relativa à raiz do repo")
    url: str = Field(description="URL que responde quando o serviço está de pé. O motor espera ela responder antes de chamar a Ohara")


class Ambiente(BaseModel):
    instalar: list[str] = Field(default=[], description="Comandos para instalar o projeto num clone novo (ex.: npm ci). Só a caixa Docker roda; na sua pasta, já está instalado")
    servicos: list[Servico] = Field(default=[], description="O que subir para testar. Vazio se não há app para rodar (ex.: uma lib)")
    verificacao: list[str] = Field(default=[], description="Comandos que o motor roda depois do Westim e antes da Ohara: lint, checagem de tipos, testes. Só os que o repo já usa")
    acesso: str = Field(default="", description="Como entrar no app para testar (usuário de teste, onde está a senha). Vazio se não precisa de login")


class Entrega(BaseModel):
    """O caminho até o código chegar no time. O planejador descobre no repo, e o Deutner confirma com a pessoa."""

    sai_de: str = Field(description="Branch de onde a branch da tarefa sai, normalmente a main (nunca a stg: ela carregaria para a main o que só está na stg)")
    prs_para: list[str] = Field(description="Branches para onde abrir PR, na ordem (ex.: [\"stg\", \"main\"]). Vazio se o fluxo deste repo não é conhecido: aí ninguém abre PR")
    obs: str = Field(default="", description="Passos manuais que ficam com a pessoa depois dos PRs (ex.: a stg é subida na mão pelo terminal). Vazio se não houver nenhum. A equipe nunca faz merge")


class Arquivo(BaseModel):
    caminho: str
    o_que: str = Field(description="O que criar ou mudar nesse arquivo, e por quê")


class Instrucoes(BaseModel):
    """O que cada agente precisa saber nesta etapa, além das regras fixas dele."""

    westim: str = Field(description="Como implementar: o passo a passo técnico, o que reaproveitar, armadilhas")
    ohara: str = Field(description="O que testar e como: telas, chamadas de API, tamanhos de tela, casos de borda que mais preocupam")
    soares: str = Field(description="No que prestar atenção na revisão e o que conferir funcionando")


class Etapa(BaseModel):
    id: int
    titulo: str
    objetivo: str = Field(description="O que esta etapa entrega, por que existe e como se conecta com o resto da tarefa")
    arquivos: list[Arquivo] = Field(description="Os arquivos a criar ou mudar")
    instrucoes: Instrucoes
    pronto_quando: list[str] = Field(description="Critérios objetivos e testáveis de pronto")
    casos_de_borda: list[str] = Field(description="Caminhos tristes, limites e entradas estranhas: o Westim trata, a Ohara testa")
    atencao: list[str] = Field(default=[], description="Riscos de bug, performance, acessibilidade e segurança nesta etapa")
    commit: str = Field(description="A mensagem do commit desta etapa, no padrão do repo")


class Plano(BaseModel):
    tarefa: str = Field(description="Título curto da tarefa")
    historia: str = Field(description="O pedido original, como veio (o que a pessoa disse, ou o texto do card), mais o que ficou combinado nas perguntas")
    objetivo: str = Field(description="O resultado final esperado, do ponto de vista de quem pediu")
    branch: str = Field(description="Nome da branch, no padrão do repo")
    entrega: Entrega
    decisoes: list[str] = Field(default=[], description="Até 5 decisões que quem pediu precisa saber para revisar o PR (regra de negócio assumida, escopo). "
                                                         "Detalhe técnico vai nas instruções da etapa")
    padroes: Padroes
    ambiente: Ambiente
    etapas: list[Etapa] = Field(min_length=1, description="Cada etapa vira um commit: pequena, completa e testável sozinha")


def carregar_plano(caminho: str | Path) -> dict:
    """Lê o JSON, valida e devolve como dict (é isso que vai para o estado do grafo)."""
    texto = Path(caminho).read_text(encoding="utf-8")
    return Plano.model_validate_json(texto).model_dump()


if __name__ == "__main__":
    import sys

    caminho = sys.argv[1] if len(sys.argv) > 1 else "exemplos/plano_exemplo.json"
    plano = carregar_plano(caminho)
    e = plano["entrega"]
    print(f"plano ok: {plano['tarefa']} ({len(plano['etapas'])} etapas, branch {plano['branch']} saindo de {e['sai_de']}, PR para {e['prs_para']})")
    for etapa in plano["etapas"]:
        print(f"  {etapa['id']}. {etapa['titulo']}  →  {etapa['commit']}")
