import json
from datetime import datetime, timedelta, timezone

import pytest

from castor import conexao, idade
from castor.cli import principal

AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def ha(dias):
    return (AGORA - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def registro_pypi(**versoes):
    """versoes: '2_0_0=2' vira a versão 2.0.0 publicada há 2 dias."""
    return {"releases": {
        nome.replace("_", "."): [{"upload_time_iso_8601": ha(dias),
                                  "yanked": False, "requires_python": ""}]
        for nome, dias in versoes.items()}}


def registro_npm(**versoes):
    nomes = {n.replace("_", "."): d for n, d in versoes.items()}
    return {"versions": {v: {} for v in nomes},
            "time": {"created": ha(900), **{v: ha(d) for v, d in nomes.items()}}}


def listagem_pipx(versao, origem="jd-exemplo", python="Python 3.12.3"):
    return json.dumps({"venvs": {"jd-exemplo": {"metadata": {
        "main_package": {"package_version": versao,
                         "package_or_url": origem},
        "python_version": python}}}})


def listagem_npm(versao):
    return json.dumps({"name": "lib", "dependencies": {
        "@exemplo/cli": {"version": versao}}})


class Maquina:
    """Responde por conteúdo do comando; guarda a versão instalada."""

    def __init__(self, instalada, tipo="pipx", origem="jd-exemplo",
                 responde="presente"):
        self.instalada, self.tipo, self.origem = instalada, tipo, origem
        self.responde = responde
        self.comandos = []

    def __call__(self, destino, comando, **opcoes):
        self.comandos.append(comando)
        if comando.startswith("pipx list"):
            return conexao.Saida(0, listagem_pipx(self.instalada, self.origem), "")
        if comando.startswith("npm ls"):
            return conexao.Saida(0, listagem_npm(self.instalada), "")
        if comando.startswith(("pipx install", "npm install")):
            alvo = comando.rstrip('"').split("==" if self.tipo == "pipx" else "@")[-1]
            self.instalada = alvo.strip('"')
            return conexao.Saida(0, "", "")
        if "restart" in comando or "is-active" in comando:
            return conexao.Saida(0, "active", "")
        return conexao.Saida(0, self.responde, "")

    def instalou(self):
        return [c for c in self.comandos
                if c.startswith(("pipx install", "npm install"))]


@pytest.fixture
def cadastro(tmp_path):
    def montar(alvo):
        arquivo = tmp_path / "castor.json"
        arquivo.write_text(json.dumps({
            "chave": str(tmp_path / "chave"),
            "maquinas": {
                "computador-principal": {"papel": "principal", "usuario": "ana",
                            "casa": str(tmp_path), "sistema": "darwin"},
                "computador-auxiliar": {"papel": "cliente", "usuario": "castor",
                            "casa": "/home/castor", "sistema": "linux",
                            "endereco": "computador-auxiliar.exemplo.test"},
                "moinho": {"papel": "cliente", "usuario": "castor",
                           "casa": "/home/castor", "sistema": "linux",
                           "endereco": "moinho.exemplo.test"}},
            "atualizacao": {"alvos": {"jd-exemplo": alvo}}}), encoding="utf-8")
        return arquivo
    return montar


def alvo_pipx(**extra):
    return {"tipo": "pipx", "pacote": "jd-exemplo",
            "maquinas": ["computador-auxiliar"], **extra}


@pytest.fixture(autouse=True)
def relogio_e_registro(monkeypatch):
    monkeypatch.setattr(idade, "agora", lambda: AGORA)
    monkeypatch.setattr(idade, "consultar_pypi",
                        lambda pacote, origem=None, executor=None:
                        registro_pypi(**{"2_0_0": 2, "1_9_0": 9, "1_0_0": 30}))
    monkeypatch.setattr(idade, "consultar_npm",
                        lambda pacote, origem=None, executor=None:
                        registro_npm(**{"2_0_0": 2, "1_9_0": 9, "1_0_0": 30}))


def rodar(cadastro, *extra):
    return principal(["--cadastro", str(cadastro), "atualizacao", "rodar", *extra])


def test_pipx_sem_o_campo_instala_a_de_nove_dias(cadastro, monkeypatch, capsys):
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx())) == 0
    assert "1.0.0 → 1.9.0" in capsys.readouterr().out
    assert maquina.instalou() == [
        'pipx install --force --python "$(pipx environment --value '
        'PIPX_LOCAL_VENVS)/jd-exemplo/bin/python" "jd-exemplo==1.9.0"']


def test_a_idade_declarada_vale(cadastro, monkeypatch):
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    rodar(cadastro(alvo_pipx(idade_minima_dias=1)))
    assert maquina.instalou()[0].endswith('"jd-exemplo==2.0.0"')


def test_zero_nao_consulta_o_registro_e_roda_o_comando_de_antes(
        cadastro, monkeypatch):
    def proibido(*a, **k):
        raise AssertionError("consultou o registro")
    monkeypatch.setattr(idade, "consultar_pypi", proibido)
    maquina = Maquina("1.0.0", responde="1.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    rodar(cadastro(alvo_pipx(idade_minima_dias=0)))
    assert "pipx upgrade jd-exemplo" in maquina.comandos


def test_npm_instala_a_versao_exata(cadastro, monkeypatch, capsys):
    maquina = Maquina("1.0.0", tipo="npm")
    monkeypatch.setattr(conexao, "executar", maquina)
    alvo = {"tipo": "npm", "pacote": "@exemplo/cli",
            "maquinas": ["computador-auxiliar"]}
    assert rodar(cadastro(alvo)) == 0
    assert maquina.instalou() == ["npm install -g @exemplo/cli@1.9.0"]


def test_nao_rebaixa_e_diz_por_que(cadastro, monkeypatch, capsys):
    maquina = Maquina("2.1.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx())) == 0
    assert maquina.instalou() == []
    assert "mais nova que a elegível" in capsys.readouterr().out


def test_diz_quando_a_mais_nova_ainda_espera(cadastro, monkeypatch, capsys):
    monkeypatch.setattr(conexao, "executar", Maquina("1.9.0"))
    rodar(cadastro(alvo_pipx()))
    assert "2.0.0 só atinge a idade mínima em 14/12/2026" in capsys.readouterr().out


def test_nenhuma_elegivel_nao_e_falha(cadastro, monkeypatch, capsys):
    monkeypatch.setattr(idade, "consultar_pypi", lambda *a, **k:
                        registro_pypi(**{"1_0_1": 1}))
    monkeypatch.setattr(conexao, "executar", Maquina("1.0.0"))
    assert rodar(cadastro(alvo_pipx())) == 0
    assert "nenhuma versão tem 7 dias" in capsys.readouterr().out


@pytest.mark.parametrize("origem", [
    "git+ssh://git@exemplo.test/jd-exemplo.git", "https://exemplo.test/x.whl",
    "/tmp/x"])
def test_pipx_instalado_de_endereco_falha_sem_consultar(
        cadastro, monkeypatch, capsys, origem):
    def proibido(*a, **k):
        raise AssertionError("consultou o registro")
    monkeypatch.setattr(idade, "consultar_pypi", proibido)
    maquina = Maquina("1.0.0", origem=origem)
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx())) == 11
    saida = capsys.readouterr().out
    assert "idade_minima_dias: 0" in saida and "jd-exemplo" in saida
    assert maquina.instalou() == []


def test_pipx_fixado_por_versao_conta_como_indice(cadastro, monkeypatch):
    maquina = Maquina("1.0.0", origem="jd-exemplo==1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx())) == 0
    assert maquina.instalou()


def test_npm_com_versao_que_o_registro_nao_tem_falha(
        cadastro, monkeypatch, capsys):
    """Pacote de outro autor com o mesmo nome: a versão instalada não existe lá."""
    maquina = Maquina("0.20.3", tipo="npm")
    monkeypatch.setattr(conexao, "executar", maquina)
    alvo = {"tipo": "npm", "pacote": "@exemplo/cli",
            "maquinas": ["computador-auxiliar"]}
    assert rodar(cadastro(alvo)) == 11
    assert "não consta do registro" in capsys.readouterr().out
    assert maquina.instalou() == []


def test_pacote_ausente_nao_instala(cadastro, monkeypatch, capsys):
    def vazio(destino, comando, **o):
        return conexao.Saida(0, json.dumps({"venvs": {}}) if "pipx" in comando
                             else "", "")
    monkeypatch.setattr(conexao, "executar", vazio)
    assert rodar(cadastro(alvo_pipx())) == 11
    assert "a atualizacao não instala" in capsys.readouterr().out


def test_leitura_ilegivel_falha_nomeada(cadastro, monkeypatch, capsys):
    monkeypatch.setattr(conexao, "executar",
                        lambda d, c, **o: conexao.Saida(127, "", "pipx: not found"))
    assert rodar(cadastro(alvo_pipx())) == 11
    assert "a saída não é estruturada" in capsys.readouterr().out


@pytest.mark.parametrize("falha", [
    idade.ErroDeRegistro("o registro respondeu 503 para 'jd-exemplo'."),
    idade.ErroDeRegistro("o registro não conhece o pacote 'jd-exemplo'.")])
def test_registro_que_falha_nao_cai_para_a_mais_recente(
        cadastro, monkeypatch, capsys, falha):
    def quebra(*a, **k):
        raise falha
    monkeypatch.setattr(idade, "consultar_pypi", quebra)
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx())) == 11
    assert "jd-exemplo" in capsys.readouterr().out
    assert maquina.instalou() == []
    assert not any("upgrade" in c for c in maquina.comandos)


def test_uma_consulta_e_um_instante_para_as_duas_maquinas(
        cadastro, monkeypatch, capsys):
    """A idade cruza o limite no meio da rodada: as duas terminam iguais."""
    relogio = iter([AGORA, AGORA + timedelta(days=5)])
    monkeypatch.setattr(idade, "agora", lambda: next(relogio))
    consultas = []
    registro = registro_pypi(**{"2_0_0": 6, "1_0_0": 30})
    monkeypatch.setattr(idade, "consultar_pypi",
                        lambda pacote, *a, **k: consultas.append(pacote) or registro)
    maquinas = {"computador-auxiliar": Maquina("1.0.0"), "moinho": Maquina("1.0.0")}

    def por_destino(destino, comando, **o):
        return maquinas[destino.endereco.split(".")[0]](destino, comando, **o)
    monkeypatch.setattr(conexao, "executar", por_destino)
    alvo = alvo_pipx(maquinas=["computador-auxiliar", "moinho"])
    rodar(cadastro(alvo))
    assert len(consultas) == 1
    assert maquinas["computador-auxiliar"].instalada == maquinas["moinho"].instalada


def test_reiniciar_nao_depende_do_campo_versao(cadastro, monkeypatch):
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    rodar(cadastro(alvo_pipx(reiniciar="sentinela")))
    assert any("restart sentinela.service" in c for c in maquina.comandos)


def test_sem_mudanca_nao_reinicia(cadastro, monkeypatch):
    maquina = Maquina("1.9.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    rodar(cadastro(alvo_pipx(reiniciar="sentinela")))
    assert not any("restart" in c for c in maquina.comandos)


def test_comando_que_nao_responde_depois_e_falha(cadastro, monkeypatch, capsys):
    monkeypatch.setattr(conexao, "executar", Maquina("1.0.0", responde=""))
    assert rodar(cadastro(alvo_pipx())) == 11
    assert "não respondeu depois da atualização" in capsys.readouterr().out


def test_a_principal_decide_igual_e_sem_ssh(cadastro, monkeypatch, capsys):
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    locais = []

    def aqui(comando):
        locais.append(comando)
        return maquina(None, comando).texto, ""
    monkeypatch.setattr("castor.cli._aqui", aqui)
    assert rodar(cadastro(alvo_pipx(maquinas=["computador-principal"]))) == 0
    assert locais and maquina.instalou()


def test_ensaio_le_a_maquina_e_o_registro_e_nao_instala(
        cadastro, monkeypatch, capsys):
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx()), "--ensaio") == 0
    saida = capsys.readouterr().out
    assert "instalaria 1.9.0, publicada há 9 dias" in saida
    assert maquina.instalou() == []


def test_ensaio_repete_as_recusas_do_rodar(cadastro, monkeypatch, capsys):
    maquina = Maquina("1.0.0", origem="git+ssh://exemplo.test/x.git")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx()), "--ensaio") == 11
    assert "idade_minima_dias: 0" in capsys.readouterr().out


def test_ensaio_com_maquina_fora_do_ar_sai_onze(cadastro, monkeypatch, capsys):
    monkeypatch.setattr(conexao, "executar", lambda d, c, **o: conexao.Saida(
        255, "", "ssh: Could not resolve hostname"))
    assert rodar(cadastro(alvo_pipx()), "--ensaio") == 11
    assert "inalcançável" in capsys.readouterr().out


# ------------------------------------------------ validação do cadastro (18)

@pytest.mark.parametrize("alvo,trecho", [
    ({"tipo": "pipx", "pacote": "x", "maquinas": [], "idade_minima_dias": -1},
     "inteiro de dias"),
    ({"tipo": "pipx", "pacote": "x", "maquinas": [], "idade_minima_dias": True},
     "inteiro de dias"),
    ({"tipo": "pipx", "pacote": "x", "maquinas": [], "idade_minima_dias": "7"},
     "inteiro de dias"),
    ({"tipo": "comando", "comando": "true", "maquinas": [],
      "idade_minima_dias": 7}, "só vale nos tipos npm e pipx"),
    ({"tipo": "castor", "maquinas": [], "idade_minima_dias": 7},
     "só vale nos tipos npm e pipx"),
    ({"tipo": "pipx", "pacote": "git+https://exemplo.test/x.git",
      "maquinas": []}, "não um endereço"),
    ({"tipo": "pipx", "pacote": "git+https://exemplo.test/x.git",
      "maquinas": [], "idade_minima_dias": 0}, "não um endereço"),
])
def test_cadastro_invalido_nomeia_o_alvo(cadastro, monkeypatch, capsys,
                                         alvo, trecho):
    monkeypatch.setattr(conexao, "executar", Maquina("1.0.0"))
    assert rodar(cadastro(alvo)) == 1
    erro = capsys.readouterr().err
    assert "jd-exemplo" in erro and trecho in erro


def test_erro_no_terceiro_alvo_impede_a_atualizacao_dos_primeiros(
        cadastro, tmp_path, monkeypatch):
    arquivo = cadastro(alvo_pipx())
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    dados["atualizacao"]["alvos"]["zeta"] = {
        "tipo": "pipx", "pacote": "z", "maquinas": [],
        "idade_minima_dias": -1}
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(arquivo) == 1
    assert maquina.comandos == []


# ------------------------------------------- achados da revisão do plano

class MaquinaQueNaoInstala(Maquina):
    """A instalação sai com código 0 e não muda nada (prefixo sem permissão)."""

    def __call__(self, destino, comando, **opcoes):
        if comando.startswith(("pipx install", "npm install")):
            self.comandos.append(comando)
            return conexao.Saida(0, "", "EACCES: permission denied, mkdir")
        return super().__call__(destino, comando, **opcoes)


def test_instalacao_que_nao_pegou_e_falha_com_a_causa(cadastro, monkeypatch,
                                                      capsys):
    monkeypatch.setattr(conexao, "executar", MaquinaQueNaoInstala("1.0.0"))
    assert rodar(cadastro(alvo_pipx())) == 11
    saida = capsys.readouterr().out
    assert "1.0.0 → 1.0.0, e eu esperava 1.9.0" in saida
    assert "EACCES" in saida


def test_leitura_que_falha_depois_de_instalar_e_falha(cadastro, monkeypatch,
                                                      capsys):
    maquina = Maquina("1.0.0")

    def quebra_depois(destino, comando, **o):
        if comando.startswith("pipx list") and maquina.instalou():
            return conexao.Saida(0, "lixo", "")
        return maquina(destino, comando, **o)
    monkeypatch.setattr(conexao, "executar", quebra_depois)
    assert rodar(cadastro(alvo_pipx())) == 11
    assert "depois da instalação" in capsys.readouterr().out


def test_ensaio_com_registro_que_falha_sai_onze(cadastro, monkeypatch, capsys):
    def quebra(*a, **k):
        raise idade.ErroDeRegistro("o registro respondeu 503 para 'jd-exemplo'.")
    monkeypatch.setattr(idade, "consultar_pypi", quebra)
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx()), "--ensaio") == 11
    assert "503" in capsys.readouterr().out
    assert maquina.instalou() == []


def alvo_npm(**extra):
    return {"tipo": "npm", "pacote": "@exemplo/cli",
            "maquinas": ["computador-auxiliar"], **extra}


def test_npm_ausente_nao_instala(cadastro, monkeypatch, capsys):
    maquina = Maquina("1.0.0", tipo="npm")
    monkeypatch.setattr(
        conexao, "executar",
        lambda d, c, **o: conexao.Saida(1, json.dumps({"name": "lib"}), "")
        if c.startswith("npm ls") else maquina(d, c, **o))
    assert rodar(cadastro(alvo_npm())) == 11
    assert "a atualizacao não instala" in capsys.readouterr().out
    assert maquina.instalou() == []


def test_npm_ilegivel_falha_nomeado_com_a_causa(cadastro, monkeypatch, capsys):
    monkeypatch.setattr(conexao, "executar",
                        lambda d, c, **o: conexao.Saida(127, "", "npm: not found"))
    assert rodar(cadastro(alvo_npm())) == 11
    saida = capsys.readouterr().out
    assert "a saída não é estruturada" in saida and "npm: not found" in saida


def test_npm_com_zero_roda_o_comando_de_antes_sem_consultar(
        cadastro, monkeypatch):
    def proibido(*a, **k):
        raise AssertionError("consultou o registro")
    monkeypatch.setattr(idade, "consultar_npm", proibido)
    maquina = Maquina("1.0.0", tipo="npm", responde="1.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    rodar(cadastro(alvo_npm(idade_minima_dias=0)))
    assert "npm update -g @exemplo/cli" in maquina.comandos


def test_o_python_do_ambiente_chega_a_escolha(cadastro, monkeypatch):
    """A 2.0.0 pede Python 3.13 e o ambiente tem 3.12: sobra a 1.9.0."""
    doc = registro_pypi(**{"2_0_0": 30, "1_9_0": 30})
    doc["releases"]["2.0.0"][0]["requires_python"] = ">=3.13"
    monkeypatch.setattr(idade, "consultar_pypi", lambda *a, **k: doc)
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    rodar(cadastro(alvo_pipx()))
    assert maquina.instalou()[0].endswith('"jd-exemplo==1.9.0"')


def test_exigencia_de_python_ilegivel_aparece_no_relatorio(
        cadastro, monkeypatch, capsys):
    doc = registro_pypi(**{"2_0_0": 30, "1_9_0": 30})
    doc["releases"]["2.0.0"][0]["requires_python"] = "~=3.9"
    monkeypatch.setattr(idade, "consultar_pypi", lambda *a, **k: doc)
    monkeypatch.setattr(conexao, "executar", Maquina("1.9.0"))
    rodar(cadastro(alvo_pipx()))
    assert "formato que o castor não entende: 2.0.0" in capsys.readouterr().out


def test_dois_alvos_do_mesmo_pacote_com_idades_diferentes_uma_consulta(
        cadastro, monkeypatch):
    consultas = []
    registro = registro_pypi(**{"2_0_0": 2, "1_9_0": 9, "1_0_0": 30})
    monkeypatch.setattr(idade, "consultar_pypi",
                        lambda pacote, *a, **k: consultas.append(pacote) or registro)
    arquivo = cadastro(alvo_pipx(idade_minima_dias=1))
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    dados["atualizacao"]["alvos"]["jd-exemplo-b"] = alvo_pipx(
        idade_minima_dias=30, maquinas=["moinho"])
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    uma, outra = Maquina("1.0.0"), Maquina("1.0.0")
    maquinas = {"computador-auxiliar": uma, "moinho": outra}
    monkeypatch.setattr(
        conexao, "executar",
        lambda d, c, **o: maquinas[d.endereco.split(".")[0]](d, c, **o))
    rodar(arquivo)
    assert len(consultas) == 1
    assert uma.instalada == "2.0.0"      # idade 1
    assert outra.instalada == "1.0.0"    # idade 30: nada serve além da instalada


@pytest.mark.parametrize("registro,trecho", [
    ({"versions": {"1.0.0": {"deprecated": "x"}},
      "time": {"1.0.0": ha(900)}}, "não traz versão estável utilizável"),
    ({"versions": {"1.0.0-rc.1": {}}, "time": {"1.0.0-rc.1": ha(900)}},
     "não traz versão estável utilizável")])
def test_pacote_todo_obsoleto_ou_so_pre_lancamento_diz_a_razao_certa(
        cadastro, monkeypatch, capsys, registro, trecho):
    registro["versions"]["0.5.0"] = {}
    registro["time"]["0.5.0"] = ha(900)
    registro["versions"]["0.5.0"] = {"deprecated": "x"}
    monkeypatch.setattr(idade, "consultar_npm", lambda *a, **k: registro)
    monkeypatch.setattr(conexao, "executar", Maquina("0.5.0", tipo="npm"))
    assert rodar(cadastro(alvo_npm())) == 0
    assert trecho in capsys.readouterr().out


def test_pipx_instalado_com_extras_tem_mensagem_propria(cadastro, monkeypatch,
                                                         capsys):
    maquina = Maquina("1.0.0", origem="jd-exemplo[extra]==1.0.0")
    monkeypatch.setattr(conexao, "executar", maquina)
    assert rodar(cadastro(alvo_pipx())) == 11
    saida = capsys.readouterr().out
    assert "instalado com extras" in saida and "não do índice" not in saida


def test_pacote_do_npm_por_endereco_e_cadastro_invalido(cadastro, monkeypatch,
                                                         capsys):
    monkeypatch.setattr(conexao, "executar", Maquina("1.0.0"))
    alvo = {"tipo": "npm", "pacote": "git+https://exemplo.test/x.git",
            "maquinas": ["computador-auxiliar"]}
    assert rodar(cadastro(alvo)) == 1
    assert "não um endereço" in capsys.readouterr().err


def test_a_principal_decide_a_mesma_versao_sem_tocar_o_ssh(cadastro, monkeypatch):
    chamadas_ssh = []
    maquina = Maquina("1.0.0")
    monkeypatch.setattr(conexao, "executar",
                        lambda *a, **k: chamadas_ssh.append(a) or maquina(*a, **k))
    locais = []

    def aqui(comando):
        locais.append(comando)
        saida = maquina(None, comando)
        return saida.texto, saida.erro
    monkeypatch.setattr("castor.cli._aqui", aqui)
    rodar(cadastro(alvo_pipx(maquinas=["computador-principal"])))
    assert chamadas_ssh == []
    assert any(c.endswith('"jd-exemplo==1.9.0"') for c in locais)


def test_npm_que_responde_erro_em_json_nao_e_pacote_ausente(
        cadastro, monkeypatch, capsys):
    """Sem 'name' a saída não é a listagem: é falha de leitura, não ausência."""
    monkeypatch.setattr(
        conexao, "executar",
        lambda d, c, **o: conexao.Saida(1, json.dumps({"error": {"code": "EACCES"}}), ""))
    assert rodar(cadastro(alvo_npm())) == 11
    saida = capsys.readouterr().out
    assert "não consegui ler o que o npm tem instalado" in saida
    assert "não está instalado" not in saida
