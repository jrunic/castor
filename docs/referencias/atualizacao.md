---
id: 202609140700
projeto: castor
tipo: referencia
escopo: repo:castor
plataforma: "*"
status: ativo
dominios: [tecnologia]
descricao: Referência da área atualizacao — os quatro tipos de alvo, a ordem de execução, o que a atualização confere e o que esta versão não tem
tags: [referencia, atualizacao, pipx, npm, release]
---

# Referência: `atualizacao`

Mantém em dia o que você declarou — e o próprio castor — nas duas máquinas, com
um comando dado na principal.

## Os verbos

| Verbo | O que faz |
|---|---|
| `rodar [--ensaio]` | atualiza os alvos declarados e **confere que o comando ainda responde** |
| `estado` | diz que versão está em cada máquina, **sem atualizar nada** |

## Os quatro tipos de alvo

| Tipo | Declara | Como atualiza |
|---|---|---|
| `castor` | só as máquinas | roda o instalador de bootstrap, que **confere a soma publicada** |
| `pipx` | `pacote` (o nome do pacote instalado, nunca um endereço) | reinstala `<pacote>==<versão>`, com a versão escolhida pela [idade mínima](#idade-mínima-de-versão-npm-e-pipx) |
| `npm` | `pacote` | `npm install -g <pacote>@<versão>`, com a versão escolhida pela [idade mínima](#idade-mínima-de-versão-npm-e-pipx) |
| `comando` | `comando` | roda o que você declarou |

```json
"atualizacao": {
  "alvos": {
    "castor": {"tipo": "castor", "maquinas": ["computador-principal", "computador-auxiliar"]},
    "jd-exemplo": {
      "tipo": "pipx",
      "pacote": "jd-exemplo",
      "maquinas": ["computador-auxiliar"],
      "versao": "jd-exemplo --version",
      "idade_minima_dias": 7,
      "reiniciar": "sentinela"
    }
  }
}
```

| Campo | Para quê |
|---|---|
| `versao` | como perguntar a versão. Sem ele, a conferência é se o comando **responde** |
| `idade_minima_dias` | só em `npm` e `pipx`: idade mínima da versão a instalar, em dias. Padrão **7**; `0` desliga a regra |
| `reiniciar` | serviço a reiniciar quando a versão muda — ver [`servico.md`](servico.md) |
| `maquinas` | onde aquele alvo existe |

## A ordem, e por que ela é essa

1. Todos os alvos que não são o castor.
2. O castor das clientes.
3. **O castor da principal, por último de tudo.**

Um castor novo quebrado não pode derrubar uma rodada que já estava andando, e o
relatório precisa dizer o que já tinha sido feito. Na principal, o processo em
execução continua com o código velho em memória até a próxima invocação — isso
é normal.

**A principal se atualiza localmente**, sem ssh: não há caminho de volta para
ela, e nem deve haver. É a metade macOS do que esta área faz.

## Idade mínima de versão (`npm` e `pipx`)

Os alvos `npm` e `pipx` instalam a **maior versão estável publicada há pelo menos
`idade_minima_dias` dias** (7, se o campo não existir), e nunca a mais recente
do dia. A decisão sai do registro (npm ou PyPI), consultado a partir da
principal, e da versão que o gerenciador diz estar instalada na máquina do alvo.

- **Só concorre versão feita de números e pontos.** Sufixo (`rc`, `beta`, `dev`,
  `post`, `+local`), versão obsoleta (npm) ou retirada (PyPI) e versão sem data
  ficam de fora. No PyPI vale a data do arquivo mais recente da versão, e a
  versão que exige um Python que o ambiente não tem também fica de fora.
- **Nunca rebaixa.** Se a versão instalada é igual ou mais nova que a elegível,
  nada é instalado e o relatório diz por quê.
- **Diz o que espera.** Quando existe versão mais nova que ainda não tem a idade,
  o relatório cita a versão e a data em que ela passa a valer (UTC).
- **Falha sem cair para a mais recente.** Registro fora do ar, resposta inválida
  ou pacote desconhecido falham o alvo, nomeando o pacote e a causa.
- **Um instante e uma consulta por rodada.** As máquinas de um mesmo alvo
  terminam na mesma versão.
- **O reinício e o relatório usam a versão que o gerenciador lê**, não o campo
  `versao`.
- **`idade_minima_dias: 0`** desliga a regra e volta ao comando de antes
  (`npm update -g`, `pipx upgrade`). É a saída para pacote instalado por endereço
  git, que não tem idade de versão.

Pacote **instalado por endereço** (git, URL, caminho) nunca é trocado por um
homônimo do registro: no `pipx` o alvo falha, porque o pipx guarda a origem; no
`npm`, falha quando a versão instalada não consta do registro. **O `npm` não
guarda a origem de uma instalação por git:** se a versão coincide com uma do
registro, a regra não percebe. Pacote ausente na máquina também falha: a
`atualizacao` não instala.

**O que a regra não cobre.** As dependências do pacote, resolvidas na hora da
instalação; versão retirada ou comprometida depois de passar a idade (a
quarentena é de idade, não de qualidade); registro privado configurado só na
máquina do alvo. A reinstalação do `pipx` troca os argumentos extras do pip por
`--force-reinstall` e reinstala as dependências a cada atualização; o pipx
imprime o aviso `--python is ignored when --force is passed`, que não impede o uso
do interpretador indicado. Pacote instalado com extras (`pacote[extra]`) falha
com mensagem própria: a reinstalação não os preservaria. E a espera cria defasagem de propósito entre pacotes que precisam
andar juntos: um servidor com 7 dias de espera fica atrás de um aplicativo que se
atualiza sozinho.

## O que cada atualização confere

A versão é perguntada **antes e depois** — nos alvos `npm` e `pipx` com idade
mínima, ao próprio gerenciador, em formato estruturado; nos demais, pelo comando
que o alvo declara em `versao`, ou pergunta se o comando responde. Três desfechos:

| Relatório | Significa |
|---|---|
| `1.0 → 1.1` | atualizou |
| `sem mudança` | já estava em dia, ou nada tem a idade mínima, ou a instalada é mais nova — **não é falha**; a razão vem no relatório |
| `não respondeu depois da atualização` | **falha**: o gerenciador saiu zero e o comando quebrou |

Conferir só que o `pipx` ou o `npm` saiu zero não prova que o programa roda. É a
diferença entre afirmar sobre o processo e afirmar sobre o mundo.

### O que "sem mudança" não afirma

Ele diz que **a versão não mudou** — não que você está na última. São coisas
diferentes: nos alvos `npm` e `pipx` com idade mínima, **a versão mais nova pode
não ter a idade ainda** (o relatório diz qual e quando passa a valer). E a
distância entre elas aparece em pelo menos três outras situações:

- o artefato publicado ainda não propagou na borda que serve aquela máquina
  (medido em 13/09/2026, minutos depois de publicar uma release: uma máquina
  atualizou e a outra recebeu o artefato antigo, e as duas saíram "ok");
- o pacote saiu do índice de onde era instalado;
- a origem responde, mas com a versão de antes.

Nos três, o relatório está tecnicamente certo e a leitura apressada está errada.
Quando a atualização importa — logo depois de uma release, por exemplo —
**confira a versão com `castor atualizacao estado`** em vez de ler o "ok" da
rodada.

## `--ensaio`

Não instala nada. Nos alvos `npm` e `pipx` com idade mínima, **lê a máquina e o
registro** e mostra a versão que seria instalada e a idade dela, ou a razão de nenhuma
servir, com as mesmas recusas do `rodar`; máquina fora do ar ou registro que falha
saem como no `rodar`, com código 11. Nos demais alvos, mostra o comando que rodaria.

## Códigos de saída

| Código | Significa |
|---|---|
| 0 | tudo em dia ou atualizado |
| 1 | erro de uso, de cadastro, ou alvo mal declarado |
| 2 a 5 | fracassos de conexão — ver [`chave-e-maquina.md`](chave-e-maquina.md) |
| **11** | **algum alvo não atualizou ou ficou sem responder** |

## O que esta versão não tem, dito em voz alta

- **Sem idade mínima nos tipos `castor` e `comando`, e no `npm` e no `pipx` com
  `idade_minima_dias: 0`.** Eles trazem o que estiver na ponta, do jeito que
  estiver. A espera por idade vale só como descrito acima.
- **Sem confiança nem aprovação.** Não há "esta versão precisa de aval". A idade
  é o único filtro.
- **Sem rollback.** Atualizou e quebrou, volta-se à mão. Guardar o artefato
  anterior para desfazer é outra fatia.
- **Sem agendamento na principal.** `rotina agendar` é Linux-only nesta versão;
  na principal, a atualização é manual ou feita no check-in.

Isso está escrito porque um material que cala sobre governança deixa quem lê
supor que ela existe.
