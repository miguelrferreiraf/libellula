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

Com `--hub-v1`, o worker verifica a credencial de leitura, busca uma versão específica dos modelos no Hugging Face e confere os arquivos antes de usá-los. O agendamento local existente continua usando os modelos salvos no projeto.

1. **Obter os preços.** O worker consulta o fornecedor configurado, como Twelve Data ou OANDA Practice. Cada barra diária reúne abertura, máxima, mínima e fechamento. O worker verifica o que já está salvo e incorpora as novas barras encerradas.
2. **Calcular os indicadores.** Médias móveis mostram a tendência em diferentes períodos. Outros indicadores medem a velocidade e a intensidade das mudanças de preço.
3. **Prever o próximo movimento.** O TFT (*Temporal Fusion Transformer*) é um modelo que lê sequências de dados. Ele estima a variação percentual do preço na próxima barra. O sinal da previsão orienta a direção da posição.
4. **Estimar o envelope de risco.** A partir dos mesmos indicadores, o sistema estima uma faixa de retornos e avalia movimentos extremos. Uma faixa mais larga indica maior dispersão dos cenários. Essa análise complementa a previsão do TFT.
5. **Ajustar a posição à banca.** A previsão e o envelope formam 29 variáveis de mercado. O modelo de aprendizagem por reforço (RL) também considera o saldo simulado e quanto ele caiu desde o maior saldo atingido. A estratégia combina a direção com a exposição, o alvo e o stop para produzir os quatro outputs.
6. **Registrar e acompanhar.** O worker grava a decisão no SQLite, um banco de dados em arquivo. Quando chega a barra seguinte, o simulador calcula o resultado da decisão anterior. Por isso, a decisão mais recente pode ainda estar sem resultado.
7. **Abrir a ordem na corretora, na etapa futura.** A integração com o *broker* (corretora) deverá converter a exposição em quantidade negociável, calcular os preços de alvo e stop e acompanhar a confirmação da ordem. O fluxo atual termina no registro em sombra.

O **replay** percorre as barras históricas em ordem para repetir esse processo. A referência v1 contém **1.568 barras e 409 decisões**. As primeiras barras ajudam a formar o histórico dos indicadores e dos modelos. A reprodução exata verifica a consistência do cálculo. O desempenho em operações reais permanece desconhecido.

### Onde está o Libellula?

| Componente | Localização | Como acompanhar |
|---|---|---|
| Código-fonte | [GitHub](https://github.com/miguelrferreiraf/libellula) e cópia local | Compare a main com a versão em uso, commits e pushes. |
| TFT preditivo e agente RL | [Hugging Face](https://huggingface.co/migbora2857/libellula-models) e arquivos locais | Confira os dois modelos, o pré-processamento e o manifesto da revisão v1. A coleta agendada usa os modelos locais. |
| Testes automáticos | [GitHub Actions](https://github.com/miguelrferreiraf/libellula/actions/workflows/shadow-ci.yml) | Abra cada etapa para localizar a falha nos testes do coletor ou do painel. |
| Publicação da imagem | [GitHub Container Registry](https://github.com/users/miguelrferreiraf/packages/container/package/libellula-shadow) | Confira a etapa de publicação na main e se o manifesto da imagem pode ser lido. |
| Motor, imagens e contêineres | Docker Desktop Linux ou contexto selecionado | A imagem empacota o programa. A execução padrão termina após uma coleta. Com `--rm`, o contêiner desaparece ao sair. |
| Coleta de cotações | Twelve Data e automação local do Codex | Segunda a sexta às 11h30 de São Paulo. Compare a última rodada agendada com a última coleta, que pode ser manual. |
| Preços, decisões e diário | SQLite em `.libellula/` | Confira a última sessão, o sinal, o resultado da simulação e os erros de execução. |
| Servidor independente | Implantação pendente | O monitor remoto fica inativo até que um servidor e uma conexão sejam configurados. |
| Corretora | Integração futura | O modo sombra não envia ordens reais. |

Este quadro descreve a arquitetura. Consulte o [painel local](http://127.0.0.1:8000/) para ver a situação de cada verificação e o horário da leitura.

## 3. Onde encontrar cada parte

| Caminho | Para que serve |
|---|---|
| [src/libellula/shadow.py](src/libellula/shadow.py) e [feeds/](src/libellula/feeds/) | Comece aqui para entender como o worker recebe as barras e salva as decisões. |
| [scheduled_shadow.py](src/libellula/scheduled_shadow.py) | Inicia uma rodada do agendamento local. |
| [features.py](src/libellula/features.py), [tft.py](src/libellula/tft.py) e [rl_policy.py](src/libellula/rl_policy.py) | Calculam indicadores e risco, estimam o retorno e simulam a gestão da banca. |
| [replay.py](src/libellula/replay.py) e [shadow_audit.py](src/libellula/shadow_audit.py) | Reconstroem o histórico e permitem verificar em quais dias houve barras e decisões. |
| [model_bundle.py](src/libellula/model_bundle.py) e [hub_bundle.py](src/libellula/hub_bundle.py) | Reúnem os modelos e as transformações dos dados em um pacote e verificam a versão baixada. |
| [dashboard.py](src/libellula/dashboard.py) e [dashboard.html](src/libellula/dashboard.html) | Fornecem os dados e a página do painel local. |
| [data/](data/README.md) e [notebooks/](notebooks/) | Documentam os dados e guardam os experimentos de pesquisa. O [CSV de EUR/USD](data/raw/EUR_USD.csv) alimenta o replay. |
| `.libellula/` | Guarda bancos SQLite, cópias locais dos modelos e resultados fora do Git. |
| [Dockerfile](Dockerfile), [dependências](requirements-replay.txt), [tests/](tests/) e [workflow de CI](.github/workflows/shadow-ci.yml) | Definem o ambiente, os testes e a publicação da imagem. Publicar uma imagem deixa uma versão disponível para implantação manual. |

O [guia de operação](OPERACAO.md) reúne comandos de instalação, validação com Docker, replay e auditoria. O [prospecto](libellula%20prospecto.pdf) apresenta a pesquisa original.

## 4. Como ler o painel no localhost

Na raiz do projeto, use Python 3.11 ou superior. O painel local usa a biblioteca padrão.

```powershell
python -m src.libellula.dashboard --open
```

Mantenha o terminal aberto. Sem `--open`, abra [http://127.0.0.1:8000/](http://127.0.0.1:8000/) manualmente. Encerre com `Ctrl+C`. O quadro **Onde está o Libellula?** fica no fim do painel, depois de Commits e Pushes. Use os filtros para isolar falhas ou consultas sem confirmação. Clique em **Investigar** para abrir a origem. O registro de mudanças dura enquanto a aba estiver aberta. O diário de coletas permanece no disco.

A verificação do agendamento considera os dias úteis de segunda a sexta, sem calendário de feriados, e tolera 15 minutos de atraso. Uma coleta manual não apaga uma falha agendada. O monitor não consulta a Twelve Data diretamente. Ele verifica a última execução, a atualidade dos preços e a última decisão.

Os três cartões no início do painel resumem a sessão, o sinal e os testes.

1. **Última sessão encerrada** — confira a data da sessão e o horário de fechamento em UTC, o horário universal. Os quatro preços aparecem como OHLC, sigla em inglês para abertura, máxima, mínima e fechamento.
2. **Sinal para a próxima sessão** — compare a data da decisão com a data da barra. Uma barra de fim de semana pode aparecer no banco da Twelve Data sem gerar nova decisão. Leia a direção primeiro e depois confira exposição, alvo e stop.
3. **Testes automáticos · CI** — mostra o último teste automatizado do código na versão principal do GitHub. Abra o link da execução para investigar falhas. Um teste aprovado não confirma que o serviço hospedado está rodando.

O painel mostra as 50 últimas execuções locais de `scheduled_shadow`, com horários de São Paulo, status e erros resumidos. O diário `.libellula/scheduled-runs.sqlite3` é independente do banco de preços. Durante uma rodada, a coluna de detalhes acompanha a etapa em execução. Em caso de falha, ela preserva a última etapa e o erro resumido. A automação usa o comando sem argumentos. Para identificar uma coleta avulsa, execute `python -m src.libellula.scheduled_shadow --manual`. A coleta consome cota da Twelve Data. Se o processo nem iniciar, o diário não terá registro.

O histórico exibe até 30 barras. Commits e pushes vêm do Git local. Para consultar os arquivos privados do TFT e do RL, disponibilize `LIBELLULA_HF_READ_TOKEN` no ambiente do servidor. O painel não baixa pesos. Para acompanhar Docker na nuvem, defina `$env:LIBELLULA_DOCKER_CONTEXT = "nome-do-contexto-remoto"` antes de iniciar, usando um nome existente em `docker context ls`. Por padrão a consulta usa o Docker ativo.

Com a aba aberta, o painel consulta dados locais a cada 10 segundos, Docker e túnel a cada 30 segundos, Hugging Face a cada minuto e GHCR a cada dois minutos. A consulta do GitHub usa cache de quatro minutos para respeitar a cota anônima. Para reduzir a um minuto, configure `LIBELLULA_GITHUB_TOKEN` no ambiente do servidor com leitura de conteúdo e Actions do repositório. Reinicie o painel após alterar variáveis. O botão **Atualizar** respeita o cache. Se a CI estiver inacessível, o GHCR usa a referência local de `origin/main`, que pode estar desatualizada. O painel consulta o SQLite em modo somente leitura. Atualizar a página não dispara uma coleta de preços.

**Se a decisão esperada não aparecer**, confira qual banco está aberto. O padrão é `.libellula/twelvedata-shadow.sqlite3`. Para ler a base separada do worker com `--hub-v1` e Twelve Data, se ela já existir, encerre o painel com `Ctrl+C` e execute na raiz do projeto.

```powershell
$env:LIBELLULA_DASHBOARD_DB = (Resolve-Path .libellula/twelvedata-shadow-hub-v1.sqlite3).Path
python -m src.libellula.dashboard
```

O painel local só mostra as decisões do banco selecionado. Para acompanhar um worker hospedado, é preciso disponibilizar os registros desse serviço ao painel.

### Como acompanhar o futuro servidor pelo painel local

Mantenha o painel do servidor em `127.0.0.1:8000` e execute-o na mesma instalação que recebe os dados do coletor. Para o diário funcionar, o agendador remoto precisa chamar `python -m src.libellula.scheduled_shadow` e compartilhar o diretório persistente `.libellula`. A imagem padrão chama `shadow --once` diretamente, sem criar esse diário. O servidor deve usar o mesmo horário da automação local para os alertas de atraso.

Depois de configurar o acesso SSH ao servidor, abra um túnel em um terminal, substituindo o usuário e o endereço.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 usuario@servidor
```

Em outro terminal, na raiz do projeto, execute os comandos abaixo. Mantenha o túnel e os dois painéis em execução.

```powershell
$env:LIBELLULA_REMOTE_PORT = "18000"
python -m src.libellula.dashboard --open
```

A aba local consulta apenas `/api/monitor/local` do servidor e sinaliza respostas com mais de 90 segundos. O detalhe de preços e o diário completo continuam locais. A conexão ao Docker é independente do túnel. Sem a página aberta não há alertas externos. Para uma instalação permanente, configure monitoramento externo e teste a restauração do banco antes de desligar a automação local.

Veja a [comparação de hospedagem](HOSPEDAGEM.md) para estimativas e critérios de escolha.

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
