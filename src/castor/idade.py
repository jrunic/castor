"""Idade mínima de versão: escolher o que instalar a partir do registro.

A decisão é função pura sobre o que o registro devolveu, a idade mínima, a
versão instalada e o instante da rodada. A consulta ao registro é uma função
à parte, injetável. Só concorre versão composta de números e pontos; sufixo,
versão obsoleta ou retirada, e versão sem data ficam de fora.

A regra vale para pacote instalado a partir do registro. Pacote instalado de
endereço nunca é trocado por um homônimo do registro.
"""
import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

PADRAO_DIAS = 7
TEMPO_LIMITE = 30
REGISTRO_NPM = "https://registry.npmjs.org"
REGISTRO_PYPI = "https://pypi.org/pypi"


class Recusa(Exception):
    """O alvo não é atualizado, e a razão é dita ao usuário."""


class ErroDeRegistro(Recusa):
    pass


@dataclass(frozen=True)
class Candidata:
    versao: str
    publicada: datetime


@dataclass(frozen=True)
class Instalada:
    versao: str
    origem: str | None = None
    nome_do_ambiente: str | None = None
    python: tuple | None = None


@dataclass(frozen=True)
class Decisao:
    instalar: str | None
    razao: str
    espera: tuple | None = None   # (versão, data em que atinge a idade)
    avisos: tuple = ()


def agora() -> datetime:
    return datetime.now(timezone.utc)


def idade_do_alvo(declarado: dict) -> int:
    return declarado.get("idade_minima_dias", PADRAO_DIAS)


def vale_a_regra(declarado: dict) -> bool:
    return (declarado.get("tipo") in ("npm", "pipx")
            and idade_do_alvo(declarado) != 0)


# ---------------------------------------------------------------- versões

def numerica(versao: str) -> tuple | None:
    """(1, 2, 3) para '1.2.3'; None se houver qualquer outra coisa."""
    if not re.fullmatch(r"\d+(\.\d+)*", versao):
        return None
    return tuple(int(parte) for parte in versao.split("."))


def _chave(numeros: tuple) -> tuple:
    """1.2 e 1.2.0 são a mesma versão."""
    recorte = list(numeros)
    while len(recorte) > 1 and recorte[-1] == 0:
        recorte.pop()
    return tuple(recorte)


_NPM = re.compile(r"(\d+(?:\.\d+)*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?")
_PRE_PYPI = re.compile(
    r"[._-]?(?:a|b|c|rc|alpha|beta|pre|preview)[._-]?\d*(?:[._-]?dev[._-]?\d*)?"
    r"|[._-]?dev[._-]?\d*")
_POS_PYPI = re.compile(r"[._-]?(?:post|rev|r)[._-]?\d*")


def ler_instalada(versao: str, ecossistema: str) -> tuple:
    """(numeros, sentido): o sentido é o do sufixo em relação à versão base.

    'anterior' (1.0.0-beta, 1.0rc1), 'igual' (1.0.0, 1.0.0+build) ou
    'posterior' (1.0.post1, 1.0+local). Sufixo desconhecido é recusa: sem
    saber para que lado ele aponta, qualquer troca pode ser um rebaixamento.
    """
    versao = versao.strip()
    if ecossistema == "npm":
        achou = _NPM.fullmatch(versao)
        if not achou:
            raise Recusa(f"não sei ler a versão instalada '{versao}'.")
        base, pre, _metadado = achou.groups()
        return numerica(base), ("anterior" if pre else "igual")
    achou = re.fullmatch(r"(\d+(?:\.\d+)*)([^+]*)(\+.*)?", versao)
    if not achou:
        raise Recusa(f"não sei ler a versão instalada '{versao}'.")
    base, sufixo, local = achou.groups()
    if sufixo == "":
        sentido = "posterior" if local else "igual"
    elif _POS_PYPI.fullmatch(sufixo):
        sentido = "posterior"
    elif _PRE_PYPI.fullmatch(sufixo):
        sentido = "anterior"
    else:
        raise Recusa(f"não sei ler a versão instalada '{versao}'.")
    return numerica(base), sentido


# --------------------------------------------------------------- registro

def _consultar(url: str, pacote: str, executor=subprocess.run) -> dict:
    try:
        concluido = executor(
            ["curl", "-sS", "--connect-timeout", "15", "--max-time",
             str(TEMPO_LIMITE), "-w", "\n%{http_code}", url],
            capture_output=True, text=True)
    except FileNotFoundError:
        raise ErroDeRegistro(
            f"não consegui consultar o registro de '{pacote}': o curl não "
            "está instalado nesta máquina.")
    if concluido.returncode != 0:
        causa = (concluido.stderr or "").strip().splitlines()
        raise ErroDeRegistro(
            f"não consegui consultar o registro de '{pacote}': "
            f"{causa[-1] if causa else 'sem resposta'}")
    corpo, _, status = concluido.stdout.rpartition("\n")
    if status == "404":
        raise ErroDeRegistro(f"o registro não conhece o pacote '{pacote}'.")
    if status != "200":
        raise ErroDeRegistro(
            f"o registro respondeu {status} para '{pacote}'.")
    try:
        documento = json.loads(corpo)
    except ValueError:
        raise ErroDeRegistro(
            f"o registro devolveu uma resposta inválida para '{pacote}'.")
    if not isinstance(documento, dict):
        raise ErroDeRegistro(
            f"o registro devolveu uma resposta inválida para '{pacote}'.")
    return documento


def consultar_npm(pacote: str, origem: str | None = None,
                  executor=subprocess.run) -> dict:
    origem = origem or REGISTRO_NPM
    return _consultar(f"{origem}/{quote(pacote, safe='')}", pacote, executor)


def consultar_pypi(pacote: str, origem: str | None = None,
                   executor=subprocess.run) -> dict:
    origem = origem or REGISTRO_PYPI
    return _consultar(f"{origem}/{quote(pacote, safe='')}/json", pacote,
                      executor)


def _instante(texto: str, pacote: str) -> datetime:
    try:
        instante = datetime.fromisoformat(texto)
    except (TypeError, ValueError):
        raise ErroDeRegistro(
            f"o registro de '{pacote}' trouxe uma data inválida: {texto!r}.")
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    return instante


def candidatas_do_npm(documento: dict, pacote: str) -> tuple:
    """(candidatas, versões conhecidas). Conhecida é toda versão publicada."""
    versoes = documento.get("versions")
    datas = documento.get("time")
    if not isinstance(versoes, dict) or not isinstance(datas, dict):
        raise ErroDeRegistro(
            f"o registro de '{pacote}' não traz versões e datas.")
    candidatas = []
    for versao, dados in versoes.items():
        if numerica(versao) is None:
            continue
        if isinstance(dados, dict) and dados.get("deprecated"):
            continue
        if versao not in datas:
            continue
        candidatas.append(Candidata(versao, _instante(datas[versao], pacote)))
    return candidatas, set(versoes)


_CLAUSULA = re.compile(r"(>=|<=|==|!=|>|<)\s*(\d+(?:\.\d+)*)(\.\*)?")


def admite_python(exigencia: str, python: tuple) -> bool | None:
    """None quando a exigência está em formato que o castor não entende."""
    for clausula in (c.strip() for c in exigencia.split(",") if c.strip()):
        achou = _CLAUSULA.fullmatch(clausula)
        if not achou:
            return None
        operador, texto, curinga = achou.groups()
        alvo = tuple(int(p) for p in texto.split("."))
        if curinga:
            if operador not in ("==", "!="):
                return None
            confere = python[:len(alvo)] == alvo
            if confere != (operador == "=="):
                return False
            continue
        tamanho = max(len(alvo), len(python))
        a = python + (0,) * (tamanho - len(python))
        b = alvo + (0,) * (tamanho - len(alvo))
        resultado = {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b,
                     "==": a == b, "!=": a != b}[operador]
        if not resultado:
            return False
    return True


def candidatas_do_pypi(documento: dict, pacote: str, python: tuple) -> tuple:
    """(candidatas, versões descartadas por exigência de Python ilegível)."""
    liberadas = documento.get("releases")
    if not isinstance(liberadas, dict):
        raise ErroDeRegistro(f"o registro de '{pacote}' não traz versões.")
    candidatas, ilegiveis = [], []
    for versao, arquivos in liberadas.items():
        if numerica(versao) is None or not isinstance(arquivos, list):
            continue
        vivos = [a for a in arquivos
                 if isinstance(a, dict) and not a.get("yanked")]
        if not vivos:
            continue
        admitidas = [admite_python(a.get("requires_python") or "", python)
                     for a in vivos]
        if any(r is None for r in admitidas):
            ilegiveis.append(versao)
            continue
        if not all(admitidas):
            continue
        datas = [_instante(a.get("upload_time_iso_8601"), pacote)
                 for a in vivos]
        candidatas.append(Candidata(versao, max(datas)))
    return candidatas, sorted(ilegiveis, key=lambda v: _chave(numerica(v)))


# ---------------------------------------------------------------- decisão

def decidir(candidatas: list, instalada: str, ecossistema: str,
            idade_dias: int, instante: datetime) -> Decisao:
    base, sentido = ler_instalada(instalada, ecossistema)
    for c in candidatas:
        if c.publicada > instante:
            raise ErroDeRegistro(
                f"o registro traz a versão {c.versao} publicada no futuro; "
                "o relógio desta máquina está certo?")
    minima = timedelta(days=idade_dias)
    elegiveis = [c for c in candidatas if instante - c.publicada >= minima]
    em_espera = [c for c in candidatas if instante - c.publicada < minima]

    def chave(c):
        return _chave(numerica(c.versao))

    if not candidatas:
        return Decisao(None, "o registro não traz versão estável utilizável "
                       "(todas têm sufixo, estão obsoletas ou retiradas, ou "
                       "pedem outro Python)")
    escolhida = max(elegiveis, key=chave) if elegiveis else None
    referencia = _chave(base)
    if escolhida is not None and chave(escolhida) > referencia:
        referencia = chave(escolhida)
    nova = [c for c in em_espera if chave(c) > referencia]
    espera = None
    if nova:
        mais_nova = max(nova, key=chave)
        quando = (mais_nova.publicada + minima).astimezone(timezone.utc)
        espera = (mais_nova.versao, quando.strftime("%d/%m/%Y"))

    if escolhida is None:
        return Decisao(None, f"nenhuma versão tem {idade_dias} dias ou mais",
                       espera)
    elegida = chave(escolhida)
    atual = _chave(base)
    if atual > elegida:
        return Decisao(None, f"a instalada {instalada} é mais nova que a "
                       f"elegível {escolhida.versao}", espera)
    if atual == elegida and sentido != "anterior":
        return Decisao(None, "já está na versão elegível", espera)
    idade = (instante - escolhida.publicada).days
    return Decisao(escolhida.versao,
                   f"{escolhida.versao}, publicada há {idade} dias", espera)
