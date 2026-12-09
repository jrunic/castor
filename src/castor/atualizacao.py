"""O que cada tipo de alvo roda para se atualizar, e como se confere depois.

Funções puras sobre a declaração: entra o alvo, sai o comando. A decisão de
empurrar da principal — em vez de cada máquina se atualizar sozinha — vive no
cli; aqui ficam só as formas de cada tipo.

Os tipos npm e pipx respeitam uma idade mínima de versão (idade_minima_dias,
padrão 7; 0 desliga) — a decisão mora em `idade`. Não há confiança nem janela de
aprovação: isso é governança de frota, e esta versão não tem. O material diz o
que a regra de idade não cobre, para ninguém achar que há mais proteção do que há.
"""
import json
import re
from dataclasses import dataclass, replace

from castor import idade as mod_idade

INSTALADOR = ("https://raw.githubusercontent.com/jrunic/castor/main/"
              "scripts/instalar.sh")
TIPOS = ("castor", "pipx", "npm", "comando")
NOME_DE_PACOTE = re.compile(r"(@[A-Za-z0-9._-]+/)?[A-Za-z0-9][A-Za-z0-9._-]*")


class AlvoInvalido(Exception):
    pass


def comando_de(declarado: dict) -> str:
    tipo = declarado.get("tipo")
    if tipo not in TIPOS:
        raise AlvoInvalido(
            f"o alvo é do tipo '{tipo}', que não existe. Use um de: "
            f"{', '.join(TIPOS)}.")
    if tipo == "castor":
        # O instalador confere a soma publicada — é ele que cumpre o critério 15.
        return f"curl -fsSL {INSTALADOR} | sh"
    if tipo == "comando":
        if not declarado.get("comando"):
            raise AlvoInvalido("o alvo é do tipo comando e não declara 'comando'.")
        return declarado["comando"]
    if not declarado.get("pacote"):
        raise AlvoInvalido(f"o alvo é do tipo {tipo} e não declara 'pacote'.")
    if tipo == "pipx":
        return f"pipx upgrade {declarado['pacote']}"
    return f"npm update -g {declarado['pacote']}"


def comando_de_versao(nome: str, declarado: dict) -> str:
    """Como perguntar a versão. Sem declaração, pergunta se o comando responde.

    Conferir que o gerenciador de pacotes saiu zero não prova que o programa
    roda — e atualizar deixando o comando quebrado, em silêncio, é o pior
    desfecho.
    """
    if declarado.get("versao"):
        return declarado["versao"]
    if declarado.get("tipo") == "castor":
        from castor import conexao as mod_conexao
        # Com o PATH corrigido: ~/.local/bin fica fora do PATH do ssh
        # não-interativo, e na principal pode estar fora do PATH do shell que o
        # subprocesso abre. A mesma linha serve aos dois casos.
        return mod_conexao.comando_remoto("--versao")
    return f"command -v {nome} >/dev/null 2>&1 && echo presente || true"


def concluir(nome: str, antes: str, depois: str) -> tuple:
    """Devolve (situação, passou). Versão igual não é falha: já estava em dia."""
    if not depois.strip():
        return (f"'{nome}' não respondeu depois da atualização", False)
    if not antes.strip():
        return (f"'{nome}' passou a responder: {depois.strip()}", True)
    if antes.strip() == depois.strip():
        return ("sem mudança", True)
    return (f"{antes.strip()} → {depois.strip()}", True)


# ------------------------------------------------- idade mínima (npm e pipx)

def validar(declarados: dict) -> None:
    """Valida o cadastro inteiro antes de a rodada mexer em qualquer máquina."""
    for nome, declarado in sorted(declarados.items()):
        try:
            comando_de(declarado)
        except AlvoInvalido as erro:
            raise AlvoInvalido(f"alvo '{nome}': {erro}") from None
        tipo = declarado.get("tipo")
        if "idade_minima_dias" in declarado:
            valor = declarado["idade_minima_dias"]
            if tipo not in ("npm", "pipx"):
                raise AlvoInvalido(
                    f"alvo '{nome}': idade_minima_dias só vale nos tipos npm "
                    f"e pipx; este é {tipo}.")
            if isinstance(valor, bool) or not isinstance(valor, int) \
                    or valor < 0:
                raise AlvoInvalido(
                    f"alvo '{nome}': idade_minima_dias é um número inteiro de "
                    f"dias, 0 ou mais; veio {valor!r}.")
        if tipo == "pipx" or mod_idade.vale_a_regra(declarado):
            if tipo in ("npm", "pipx") and not NOME_DE_PACOTE.fullmatch(
                    declarado["pacote"]):
                raise AlvoInvalido(
                    f"alvo '{nome}': 'pacote' deve ser o nome do pacote "
                    f"instalado, não um endereço ('{declarado['pacote']}').")


def _normalizado(nome: str) -> str:
    return re.sub(r"[-_.]+", "-", nome).lower()


def comando_de_leitura(declarado: dict) -> str:
    if declarado["tipo"] == "npm":
        return f"npm ls -g --json --depth=0 {declarado['pacote']}"
    return "pipx list --json"


def ler_instalada(declarado: dict, saida: str,
                  erro: str = "") -> mod_idade.Instalada:
    """O que o gerenciador diz estar instalado, em formato estruturado."""
    pacote = declarado["pacote"]
    try:
        dados = json.loads(saida)
    except ValueError:
        dados = None
    if not isinstance(dados, dict):
        causa = f" A máquina disse: {erro.splitlines()[-1]}" if erro.strip() else ""
        raise mod_idade.Recusa(
            f"não consegui ler o que o {declarado['tipo']} tem instalado de "
            f"'{pacote}': a saída não é estruturada.{causa}")
    if declarado["tipo"] == "npm":
        if "name" not in dados:
            raise mod_idade.Recusa(
                f"não consegui ler o que o npm tem instalado de '{pacote}'.")
        achado = (dados.get("dependencies") or {}).get(pacote)
        if not isinstance(achado, dict) or not achado.get("version"):
            raise mod_idade.Recusa(
                f"'{pacote}' não está instalado nesta máquina; a atualizacao "
                "não instala.")
        return mod_idade.Instalada(achado["version"])
    ambientes = dados.get("venvs")
    if not isinstance(ambientes, dict):
        raise mod_idade.Recusa(
            f"não consegui ler o que o pipx tem instalado de '{pacote}'.")
    for ambiente, conteudo in ambientes.items():
        if _normalizado(ambiente) != _normalizado(pacote):
            continue
        try:
            metadados = conteudo["metadata"]
            principal = metadados["main_package"]
            python = tuple(int(p) for p in re.search(
                r"(\d+(?:\.\d+)+)", metadados["python_version"])
                .group(1).split("."))
            return mod_idade.Instalada(principal["package_version"],
                                       principal["package_or_url"],
                                       ambiente, python)
        except (KeyError, TypeError, AttributeError, ValueError):
            raise mod_idade.Recusa(
                f"não consegui ler o que o pipx tem instalado de '{pacote}'.")
    raise mod_idade.Recusa(
        f"'{pacote}' não está instalado nesta máquina; a atualizacao não "
        "instala.")


def _exigir_origem_do_indice(instalada, pacote: str) -> None:
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\[[^\]]*\](==[^\s]+)?",
                    instalada.origem or ""):
        raise mod_idade.Recusa(
            f"'{pacote}' foi instalado com extras ({instalada.origem}); a "
            "reinstalação por versão não os preservaria. Declare "
            "idade_minima_dias: 0 no alvo para atualizá-lo pela origem.")
    achou = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)(==[0-9A-Za-z.!+_-]+)?",
                         instalada.origem or "")
    if not achou or _normalizado(achou.group(1)) != _normalizado(pacote):
        raise mod_idade.Recusa(
            f"'{pacote}' foi instalado a partir de {instalada.origem}, não do "
            "índice de pacotes; a regra de idade não vale para ele. Declare "
            "idade_minima_dias: 0 no alvo para atualizá-lo pela origem.")


def comando_de_instalacao(declarado: dict, versao: str, instalada) -> str:
    pacote = declarado["pacote"]
    if declarado["tipo"] == "npm":
        return f"npm install -g {pacote}@{versao}"
    # Reinstala apontando o interpretador do ambiente atual, que preserva o
    # Python da instalação original. Instalar por dentro do ambiente deixaria a
    # versão que o pipx informa desatualizada (medido em 09/12/2026).
    return ('pipx install --force --python "$(pipx environment --value '
            f'PIPX_LOCAL_VENVS)/{instalada.nome_do_ambiente}/bin/python" '
            f'"{pacote}=={versao}"')


class Rodada:
    """Um instante e uma consulta por pacote, para a rodada inteira.

    Sem isso, a idade pode cruzar o limite entre uma máquina e outra do mesmo
    alvo, e as duas terminam em versões diferentes.
    """

    def __init__(self):
        self.instante = mod_idade.agora()
        self._documentos = {}

    def documento(self, tipo: str, pacote: str) -> dict:
        chave = (tipo, pacote)
        if chave not in self._documentos:
            consultar = (mod_idade.consultar_npm if tipo == "npm"
                         else mod_idade.consultar_pypi)
            try:
                self._documentos[chave] = consultar(pacote)
            except mod_idade.ErroDeRegistro as erro:
                self._documentos[chave] = erro
        achado = self._documentos[chave]
        if isinstance(achado, Exception):
            raise achado
        return achado


@dataclass(frozen=True)
class Plano:
    instalada: mod_idade.Instalada
    decisao: mod_idade.Decisao
    comando: str | None


def planejar(declarado: dict, rodada: Rodada, ler) -> Plano:
    """Decide sem mexer: lê a máquina (`ler` roda um comando e devolve
    (texto, erro)) e o registro. Qualquer recusa sai como Recusa, com a razão."""
    tipo, pacote = declarado["tipo"], declarado["pacote"]
    instalada = ler_instalada(declarado, *ler(comando_de_leitura(declarado)))
    if tipo == "pipx":
        _exigir_origem_do_indice(instalada, pacote)
    documento = rodada.documento(tipo, pacote)
    if tipo == "npm":
        candidatas, conhecidas = mod_idade.candidatas_do_npm(documento, pacote)
        if instalada.versao not in conhecidas:
            raise mod_idade.Recusa(
                f"a versão instalada de '{pacote}' ({instalada.versao}) não "
                "consta do registro; a regra de idade não vale para ela. "
                "Declare idade_minima_dias: 0 no alvo para atualizá-lo.")
        ilegiveis = []
    else:
        candidatas, ilegiveis = mod_idade.candidatas_do_pypi(
            documento, pacote, instalada.python)
    decisao = mod_idade.decidir(
        candidatas, instalada.versao, "npm" if tipo == "npm" else "pypi",
        mod_idade.idade_do_alvo(declarado), rodada.instante)
    if ilegiveis:
        decisao = replace(decisao, avisos=tuple(ilegiveis))
    comando = (comando_de_instalacao(declarado, decisao.instalar, instalada)
               if decisao.instalar else None)
    return Plano(instalada, decisao, comando)


def descrever(plano: Plano, ensaio: bool = False) -> str:
    if plano.decisao.instalar:
        base = (f"instalaria {plano.decisao.razao} (instalada: "
                f"{plano.instalada.versao})") if ensaio else plano.decisao.razao
    else:
        base = (f"não instalaria: {plano.decisao.razao}" if ensaio
                else f"sem mudança — {plano.decisao.razao}")
    if plano.decisao.espera:
        versao, data = plano.decisao.espera
        base += f"; {versao} só atinge a idade mínima em {data}"
    if plano.decisao.avisos:
        base += ("; ficaram de fora por pedirem um Python em formato que o "
                 f"castor não entende: {', '.join(plano.decisao.avisos)}")
    return base


def mesma_versao(a: str, b: str) -> bool:
    return (mod_idade.numerica(a) is not None
            and mod_idade._chave(mod_idade.numerica(a))
            == mod_idade._chave(mod_idade.numerica(b)))
