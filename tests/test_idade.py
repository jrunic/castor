import json
from datetime import datetime, timedelta, timezone

import pytest

from castor import idade
from castor.idade import (Candidata, ErroDeRegistro, Recusa, decidir,
                          ler_instalada)
from tests.servidor import ServidorDeArquivos

AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def ha(dias):
    return AGORA - timedelta(days=dias)


def cand(versao, dias):
    return Candidata(versao, ha(dias))


# --------------------------------------------------------- decisão (1, 2, 8, 10, 11)

def test_a_mais_recente_com_dois_dias_perde_para_a_de_nove():
    d = decidir([cand("2.0.0", 2), cand("1.9.0", 9)], "1.0.0", "npm", 7, AGORA)
    assert d.instalar == "1.9.0"
    assert d.espera == ("2.0.0", "14/12/2026")


def test_a_idade_declarada_vale():
    candidatas = [cand("2.0.0", 2), cand("1.9.0", 9)]
    assert decidir(candidatas, "1.0.0", "npm", 1, AGORA).instalar == "2.0.0"
    assert decidir(candidatas, "1.0.0", "npm", 30, AGORA).instalar is None


def test_nunca_rebaixa():
    d = decidir([cand("1.9.0", 9)], "2.0.0", "npm", 7, AGORA)
    assert d.instalar is None
    assert "mais nova que a elegível" in d.razao


def test_mesma_versao_nao_instala():
    d = decidir([cand("1.9.0", 9)], "1.9.0", "npm", 7, AGORA)
    assert d.instalar is None and "já está" in d.razao


def test_um_ponto_dois_e_um_ponto_dois_ponto_zero_sao_a_mesma():
    d = decidir([cand("1.2.0", 9)], "1.2", "pypi", 7, AGORA)
    assert d.instalar is None


def test_nenhuma_elegivel_nao_instala_e_diz_a_razao():
    d = decidir([cand("1.0.0", 2)], "0.9.0", "npm", 7, AGORA)
    assert d.instalar is None and "nenhuma versão tem 7 dias" in d.razao
    assert d.espera == ("1.0.0", "14/12/2026")


def test_a_idade_exata_conta():
    assert decidir([cand("1.1.0", 7)], "1.0.0", "npm", 7, AGORA).instalar == "1.1.0"


def test_versao_no_futuro_e_resposta_inconsistente():
    with pytest.raises(ErroDeRegistro, match="no futuro"):
        decidir([cand("1.1.0", -1)], "1.0.0", "npm", 7, AGORA)


# --------------------------------------------------- sufixo da instalada (8)

@pytest.mark.parametrize("instalada,eco,sentido", [
    ("1.0.0", "npm", "igual"), ("1.0.0-beta.27", "npm", "anterior"),
    ("1.0.0+build.5", "npm", "igual"),
    ("1.0", "pypi", "igual"), ("1.0.post1", "pypi", "posterior"),
    ("1.0+local", "pypi", "posterior"), ("1.0rc1", "pypi", "anterior"),
    ("1.0.dev3", "pypi", "anterior"), ("1.0a2", "pypi", "anterior"),
])
def test_o_sentido_do_sufixo_depende_do_ecossistema(instalada, eco, sentido):
    assert ler_instalada(instalada, eco)[1] == sentido


@pytest.mark.parametrize("instalada,eco", [
    ("1.0.0.estranho", "pypi"), ("1!2.0", "pypi"), ("v1", "npm"), ("", "npm")])
def test_sufixo_desconhecido_recusa(instalada, eco):
    with pytest.raises(Recusa, match="não sei ler"):
        ler_instalada(instalada, eco)


def test_instalada_post_nao_e_trocada_pela_base():
    d = decidir([cand("1.0", 9)], "1.0.post1", "pypi", 7, AGORA)
    assert d.instalar is None


def test_instalada_beta_sobe_para_a_final_do_mesmo_numero():
    d = decidir([cand("1.0.0", 9)], "1.0.0-beta.27", "npm", 7, AGORA)
    assert d.instalar == "1.0.0"


# ---------------------------------------------- candidatas do npm (4, 5)

def documento_npm():
    return {
        "versions": {
            "1.0.0": {}, "1.1.0": {"deprecated": "não use"},
            "2.0.0-rc.1": {}, "1.5.0": {}, "1.6.0": {}},
        "time": {
            "created": "2020-01-01T00:00:00.000Z",
            "modified": "2026-12-01T00:00:00.000Z",
            "0.9.0": "2020-01-02T00:00:00.000Z",    # despublicada
            "1.0.0": "2020-02-01T00:00:00.000Z",
            "1.1.0": "2020-03-01T00:00:00.000Z",
            "2.0.0-rc.1": "2020-04-01T00:00:00.000Z",
            "1.5.0": "2020-05-01T00:00:00.000Z"},   # 1.6.0 sem data
    }


def test_npm_so_concorre_versao_numerica_viva_e_com_data():
    candidatas, conhecidas = idade.candidatas_do_npm(documento_npm(), "exemplo")
    assert sorted(c.versao for c in candidatas) == ["1.0.0", "1.5.0"]
    assert conhecidas == {"1.0.0", "1.1.0", "2.0.0-rc.1", "1.5.0", "1.6.0"}


def test_npm_sem_versoes_ou_datas_e_erro():
    with pytest.raises(ErroDeRegistro, match="não traz versões e datas"):
        idade.candidatas_do_npm({"name": "x"}, "exemplo")


# ------------------------------------------------- candidatas do PyPI (4, 5, 6)

def arquivo(data, yanked=False, requer=""):
    return {"upload_time_iso_8601": data, "yanked": yanked,
            "requires_python": requer}


def documento_pypi():
    return {"releases": {
        "1.0": [arquivo("2020-01-01T00:00:00.000000Z")],
        "1.1": [arquivo("2020-02-01T00:00:00.000000Z"),
                arquivo("2020-03-01T00:00:00.000000Z")],
        "1.2": [arquivo("2020-04-01T00:00:00.000000Z", yanked=True)],
        "1.3": [],
        "1.4.post1": [arquivo("2020-05-01T00:00:00.000000Z")],
        "2.0": [arquivo("2020-06-01T00:00:00.000000Z", requer=">=3.13")],
        "1.5rc1": [arquivo("2020-07-01T00:00:00.000000Z")]}}


def test_pypi_vale_o_arquivo_mais_recente_e_descarta_retirada_e_vazia():
    candidatas, ilegiveis = idade.candidatas_do_pypi(
        documento_pypi(), "exemplo", (3, 12, 3))
    assert ilegiveis == []
    por_versao = {c.versao: c.publicada for c in candidatas}
    assert sorted(por_versao) == ["1.0", "1.1"]
    assert por_versao["1.1"] == datetime(2020, 3, 1, tzinfo=timezone.utc)


def test_pypi_descarta_versao_que_pede_python_que_o_ambiente_nao_tem():
    candidatas, _ = idade.candidatas_do_pypi(documento_pypi(), "exemplo",
                                             (3, 13, 1))
    assert "2.0" in {c.versao for c in candidatas}


@pytest.mark.parametrize("exigencia,python,esperado", [
    (">=3.9", (3, 12, 3), True), (">=3.13", (3, 12, 3), False),
    (">=3.9,<3.13", (3, 12, 3), True), (">=3.9,!=3.12.*", (3, 12, 3), False),
    ("==3.12.*", (3, 12, 3), True), ("~=3.9", (3, 12, 3), None),
    ("", (3, 12, 3), True)])
def test_exigencia_de_python(exigencia, python, esperado):
    assert idade.admite_python(exigencia, python) is esperado


def test_exigencia_que_o_castor_nao_entende_descarta_a_versao():
    doc = {"releases": {"1.0": [arquivo("2020-01-01T00:00:00.000000Z",
                                        requer="~=3.9")]}}
    assert idade.candidatas_do_pypi(doc, "exemplo", (3, 12, 3)) == ([], ["1.0"])


# ------------------------------------------------------- consulta (12)

def servidor_com(corpo=None, codigo_padrao=404):
    mapa = {} if corpo is None else corpo
    return ServidorDeArquivos(mapa, codigo_padrao=codigo_padrao)


def test_consulta_npm_pede_o_documento_do_pacote_com_escopo_codificado():
    servidor = servidor_com({"/%40exemplo%2Fcli": b'{"versions": {}, "time": {}}'})
    try:
        assert idade.consultar_npm("@exemplo/cli", servidor.base) == {
            "versions": {}, "time": {}}
        assert servidor.pedidos == ["/%40exemplo%2Fcli"]
    finally:
        servidor.fechar()


def test_consulta_pypi_pede_o_json_do_pacote():
    servidor = servidor_com({"/exemplo/json": b'{"releases": {}}'})
    try:
        assert idade.consultar_pypi("exemplo", servidor.base) == {"releases": {}}
    finally:
        servidor.fechar()


@pytest.mark.parametrize("corpo,codigo,trecho", [
    (None, 404, "não conhece o pacote 'exemplo'"),
    (None, 503, "respondeu 503"),
    (None, 429, "respondeu 429"),
    ({"/exemplo/json": b"{cortado"}, 404, "resposta inválida"),
    ({"/exemplo/json": b"[1, 2]"}, 404, "resposta inválida")])
def test_consulta_que_falha_nomeia_o_pacote_e_a_causa(corpo, codigo, trecho):
    servidor = servidor_com(corpo, codigo_padrao=codigo)
    try:
        with pytest.raises(ErroDeRegistro, match=trecho):
            idade.consultar_pypi("exemplo", servidor.base)
    finally:
        servidor.fechar()


def test_registro_inalcancavel_nomeia_o_pacote():
    with pytest.raises(ErroDeRegistro, match="'exemplo'"):
        idade.consultar_pypi("exemplo", "http://127.0.0.1:9")


def test_tempo_esgotado_e_erro_de_registro():
    class Saida:
        returncode = 28
        stdout = ""
        stderr = "curl: (28) Operation timed out"

    with pytest.raises(ErroDeRegistro, match="timed out"):
        idade.consultar_npm("exemplo", "http://x", lambda *a, **k: Saida())


# ------------------------------------------------ guarda e ferramenta ausente

def test_a_suite_nao_consulta_o_registro_real():
    """Sem a fixture de conftest, estes dois iriam à internet."""
    for consultar in (idade.consultar_npm, idade.consultar_pypi):
        with pytest.raises(ErroDeRegistro, match="não consegui consultar"):
            consultar("exemplo")


def test_sem_curl_o_alvo_falha_nomeado_e_nao_estoura():
    def sem_curl(*a, **k):
        raise FileNotFoundError("curl")

    with pytest.raises(ErroDeRegistro, match="'exemplo'.*curl"):
        idade.consultar_npm("exemplo", "http://x", sem_curl)


# --------------------------------------------- nenhuma candidata (critério 10)

def test_sem_candidata_a_razao_nao_diz_que_falta_idade():
    d = decidir([], "1.0.0", "npm", 7, AGORA)
    assert d.instalar is None
    assert "não traz versão estável utilizável" in d.razao
    assert "7 dias" not in d.razao
