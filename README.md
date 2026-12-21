# Libellula

**Gestão dinâmica de risco para o mercado de câmbio EUR/USD**

![Libellula](img/libellula.png)

## 1. O que é o Libellula

O Libellula estuda como ajustar uma posição em euro contra dólar a cada fechamento diário. Mesmo quando a previsão aponta na mesma direção por dois dias seguidos, a oscilação do mercado e o saldo da conta podem mudar. Por isso, o sistema reavalia quanto expor e onde encerrar a posição a cada nova decisão.

Chamamos as quatro respostas de **outputs sagrados**. Juntas, elas descrevem uma operação simulada.

| Pergunta | Saída | Como ler |
|---|---|---|
| Comprar ou vender euros? | `direction` | `1` indica compra, `-1` indica venda e `0` indica ficar fora do mercado. |
| Quanto da banca usar? | `exposure` | A banca é o capital disponível. Uma exposição de `0.40` corresponde a 40% desse capital. |
| Onde realizar o ganho? | `tp_distance` | Distância do preço de entrada até o alvo de ganho, chamado *take profit*. |
| Onde limitar a perda? | `sl_distance` | Distância do preço de entrada até o limite de perda, chamado *stop loss*. |

**Exemplo de leitura.** Em uma compra simulada a 1,1000 dólar por euro, um alvo de 1% fica em 1,1110 e um stop de 0,5% fica em 1,0945. Em uma venda, o alvo fica abaixo da entrada e o stop fica acima. A exposição mede quanto capital participa da operação. A perda simulada também depende do movimento do preço até a saída.

**Hoje o Libellula opera em modo sombra.** Ele registra o que teria feito e simula o resultado. O envio de ordens à corretora é uma etapa futura. A implantação do serviço continua manual.

## 2. Como funciona o serviço

O *worker* é o programa que processa as cotações. No desenho hospedado, o servidor executa o worker em um contêiner Docker, um ambiente que reúne código e bibliotecas. O banco de dados precisa ficar em armazenamento persistente para que uma nova execução possa continuar de onde a anterior parou.

Na branch [codex/model-bundle-transition](https://github.com/miguelrferreiraf/libellula/tree/codex/model-bundle-transition), com `--hub-v1`, o worker verifica a credencial de leitura, busca uma versão específica dos modelos no Hugging Face e confere os arquivos antes de usá-los. O agendamento local existente continua usando os modelos salvos no projeto.

1. **Obter os preços.** O worker consulta o fornecedor configurado, como Twelve Data ou OANDA Practice. Cada barra diária reúne abertura, máxima, mínima e fechamento. O worker verifica o que já está salvo e incorpora as novas barras encerradas.
2. **Calcular os indicadores.** Médias móveis mostram a tendência em diferentes períodos. Outros indicadores medem a velocidade e a intensidade das mudanças de preço.
3. **Prever o próximo movimento.** O TFT (*Temporal Fusion Transformer*) é um modelo que lê sequências de dados. Ele estima a variação percentual do preço na próxima barra. O sinal da previsão orienta a direção da posição.
4. **Estimar o envelope de risco.** A partir dos mesmos indicadores, o sistema estima uma faixa de retornos e avalia movimentos extremos. Uma faixa mais larga indica maior dispersão dos cenários. Essa análise complementa a previsão do TFT.
5. **Ajustar a posição à banca.** A previsão e o envelope formam 29 variáveis de mercado. O modelo de aprendizagem por reforço (RL) também considera o saldo simulado e quanto ele caiu desde o maior saldo atingido. A estratégia combina a direção com a exposição, o alvo e o stop para produzir os quatro outputs.
6. **Registrar e acompanhar.** O worker grava a decisão no SQLite, um banco de dados em arquivo. Quando chega a barra seguinte, o simulador calcula o resultado da decisão anterior. Por isso, a decisão mais recente pode ainda estar sem resultado.
7. **Abrir a ordem na corretora, na etapa futura.** A integração com o *broker* (corretora) deverá converter a exposição em quantidade negociável, calcular os preços de alvo e stop e acompanhar a confirmação da ordem. O fluxo atual termina no registro em sombra.

O **replay** percorre as barras históricas em ordem para repetir esse processo. A referência v1 contém **1.568 barras e 409 decisões**. As primeiras barras ajudam a formar o histórico dos indicadores e dos modelos. A reprodução exata verifica a consistência do cálculo. O desempenho em operações reais permanece desconhecido.

## 3. Onde encontrar cada parte

| Caminho | Para que serve |
|---|---|
| [src/libellula/shadow.py](src/libellula/shadow.py) e [feeds/](src/libellula/feeds/) | Comece aqui para entender como o worker recebe as barras e salva as decisões. |
| [scheduled_shadow.py](src/libellula/scheduled_shadow.py) | Inicia uma rodada do agendamento local. |
| [features.py](src/libellula/features.py), [tft.py](src/libellula/tft.py) e [rl_policy.py](src/libellula/rl_policy.py) | Calculam indicadores e risco, estimam o retorno e simulam a gestão da banca. |
| [replay.py](src/libellula/replay.py) e [shadow_audit.py](src/libellula/shadow_audit.py) | Reconstroem o histórico e permitem verificar em quais dias houve barras e decisões. |
| [model_bundle.py](https://github.com/miguelrferreiraf/libellula/blob/codex/model-bundle-transition/src/libellula/model_bundle.py) e [hub_bundle.py](https://github.com/miguelrferreiraf/libellula/blob/codex/model-bundle-transition/src/libellula/hub_bundle.py) | Na branch de desenvolvimento, reúnem os modelos e as transformações dos dados em um pacote e verificam a versão baixada. |
| [dashboard.py](src/libellula/dashboard.py) e [dashboard.html](src/libellula/dashboard.html) | Fornecem os dados e a página do painel local. |
| [data/](data/README.md) e [notebooks/](notebooks/) | Documentam os dados e guardam os experimentos de pesquisa. O [CSV de EUR/USD](data/raw/EUR_USD.csv) alimenta o replay. |
| `.libellula/` | Guarda bancos SQLite, cópias locais dos modelos e resultados fora do Git. |
| [Dockerfile](Dockerfile), [dependências](requirements-replay.txt), [tests/](tests/) e [workflow de CI](.github/workflows/shadow-ci.yml) | Definem o ambiente, os testes e a publicação da imagem. Publicar uma imagem deixa uma versão disponível para implantação manual. |

O [guia de operação](OPERACAO.md) reúne comandos de instalação, execução com Docker, replay e auditoria. O [prospecto](libellula%20prospecto.pdf) apresenta a pesquisa original.

## 4. Como ler o painel no localhost

*Localhost* é o próprio computador em que o painel está rodando. Na raiz do projeto, com o ambiente Python ativado, execute os comandos abaixo.

```powershell
python -m pip install -r requirements-dashboard.txt
python -m src.libellula.dashboard
```

Abra [http://127.0.0.1:8000](http://127.0.0.1:8000). Leia os três cartões nesta ordem.

1. **Última barra fechada** — confira a data da sessão e o horário de fechamento em UTC, o horário universal. Os quatro preços aparecem como OHLC, sigla em inglês para abertura, máxima, mínima e fechamento.
2. **Últimos outputs sagrados** — compare a data da decisão com a data da barra. Uma barra de fim de semana pode aparecer no banco da Twelve Data sem gerar nova decisão. Leia a direção primeiro e depois confira exposição, alvo e stop.
3. **CI na main** — mostra o último teste automatizado do código na versão principal do GitHub. Abra o link da execução para investigar falhas. Um teste aprovado não confirma que o serviço hospedado está rodando.

A página se atualiza a cada 30 segundos. **Atualizar** relê o banco, e o resultado do GitHub pode ficar em memória por um minuto. O painel consulta o SQLite em modo somente leitura. Atualizar a página não dispara uma coleta de preços.

**Se a decisão esperada não aparecer**, confira qual banco está aberto. O padrão é `.libellula/twelvedata-shadow.sqlite3`. Para ler a base separada da branch de desenvolvimento do worker com `--hub-v1` e Twelve Data, se ela já existir, encerre o painel com `Ctrl+C` e execute na raiz do projeto.

```powershell
$env:LIBELLULA_DASHBOARD_DB = (Resolve-Path .libellula/twelvedata-shadow-hub-v1.sqlite3).Path
python -m src.libellula.dashboard
```

O painel local só mostra as decisões do banco selecionado. Para acompanhar um worker hospedado, é preciso disponibilizar os registros desse serviço ao painel.

## 5. Modelos e tecnologias

Os dois modelos compartilham o [repositório privado libellula-models](https://huggingface.co/migbora2857/libellula-models). Os links abaixo apontam para a [revisão v1 fixada](https://huggingface.co/migbora2857/libellula-models/tree/371e4752b84d9619c6d5e1632c129c9f6d19d453/v1) e exigem acesso de leitura.

- [TFT preditivo](https://huggingface.co/migbora2857/libellula-models/blob/371e4752b84d9619c6d5e1632c129c9f6d19d453/v1/tft_model.pth) e [agente RL de gestão da banca](https://huggingface.co/migbora2857/libellula-models/blob/371e4752b84d9619c6d5e1632c129c9f6d19d453/v1/agent_checkpoint.pt)
- [Preparação dos dados](https://huggingface.co/migbora2857/libellula-models/blob/371e4752b84d9619c6d5e1632c129c9f6d19d453/v1/preprocessing.joblib) e [manifesto com versões e hashes de integridade](https://huggingface.co/migbora2857/libellula-models/blob/371e4752b84d9619c6d5e1632c129c9f6d19d453/v1/manifest.json)

| Área | Tecnologias |
|---|---|
| Cotações | [Twelve Data](https://twelvedata.com/) e [OANDA](https://developer.oanda.com/rest-live-v20/introduction/) |
| Pesquisa e análise | [Python](https://www.python.org/), [Jupyter](https://jupyter.org/), [NumPy](https://numpy.org/), [pandas](https://pandas.pydata.org/), [SciPy](https://scipy.org/) e [PyArrow](https://arrow.apache.org/docs/python/) |
| Modelagem | [PyTorch](https://pytorch.org/), [Lightning](https://lightning.ai/), [PyTorch Forecasting](https://pytorch-forecasting.readthedocs.io/), [scikit-learn](https://scikit-learn.org/) e [Joblib](https://joblib.readthedocs.io/) |
| Banco e painel | [SQLite](https://sqlite.org/), [FastAPI](https://fastapi.tiangolo.com/) e [Uvicorn](https://www.uvicorn.org/) |
| Execução e distribuição | [Docker](https://www.docker.com/), [GitHub Actions do projeto](https://github.com/miguelrferreiraf/libellula/actions/workflows/shadow-ci.yml) e [imagem do worker](https://github.com/users/miguelrferreiraf/packages/container/package/libellula-shadow) |
