# Libellula

**Gestão dinâmica de risco para decisões sistemáticas em EUR/USD**

![Identidade visual do Libellula](img/libellula.png)

>**"I have responded this inquiry in other occasions, but, then again, in my point of view, the most beautiful word in brazilian  portuguese is 'libellula' (english: dragonfly). This word is winged flying word! It is an erratic flight, a turbulent yet obstinate, perserverant flight."**

>> ***Aurélio Buarque de Holanda (most important brazilian lexicographer)***

---

## O que o Libellula faz

O Libellula transforma cada barra diária fechada de EUR/USD em uma decisão
simulada de gestão de risco. A pergunta que o sistema tenta responder é
quanto capital expor, em que direção e a que distância posicionar o alvo
e o stop. Esses quatro valores são os **outputs sagrados**.

| Saída | Como interpretar |
| --- | --- |
| `direction` | `1` representa posição comprada, `-1` vendida e `0` fora do mercado. O sinal vem do retorno previsto. |
| `exposure` | Fração da banca disponível para a posição simulada. `0.40` representa 40%. |
| `tp_distance` | Distância relativa entre o preço de entrada simulado e o alvo de ganho. |
| `sl_distance` | Distância relativa entre o preço de entrada simulado e o stop de perda. |

A barra fechada alimenta os indicadores técnicos. O TFT estima o retorno
da próxima barra, enquanto o envelope resume risco de cauda e outras
características da distribuição de retornos. A junção forma um estado
com 29 variáveis de mercado. A política de RL também considera a banca
simulada, inclusive o capital atual e a distância em relação ao pico.
O replay liquida uma decisão na barra seguinte, quando ela está disponível.

O worker roda em **modo sombra**. Ele registra decisões e liquidações
simuladas. O desempenho do replay depende das hipóteses do simulador,
inclusive custos zerados na versão atual. A publicação da imagem Docker
está automatizada e a ativação de um contêiner continua manual.

## Como o repositório está organizado

| Caminho | Responsabilidade |
| --- | --- |
| [`src/libellula/`](src/libellula/) | Pacote operacional Python. |
| [`replay.py`](src/libellula/replay.py), [`features.py`](src/libellula/features.py), [`tft.py`](src/libellula/tft.py), [`rl_policy.py`](src/libellula/rl_policy.py) | Reconstroem o fluxo histórico, calculam indicadores e risco, fazem inferência do TFT e aplicam a política de banca. |
| [`feeds/`](src/libellula/feeds/) | Define o contrato de barras fechadas e os adaptadores de OANDA Practice e Twelve Data. |
| [`shadow.py`](src/libellula/shadow.py), [`scheduled_shadow.py`](src/libellula/scheduled_shadow.py), [`shadow_audit.py`](src/libellula/shadow_audit.py) | Coletam, persistem, agendam uma rodada e auditam barras e decisões por fornecedor. |
| [`model_bundle.py`](src/libellula/model_bundle.py), [`hub_bundle.py`](src/libellula/hub_bundle.py) | Empacotam os modelos e o pré-processamento. A integração com o Hub baixa uma revisão fixa e verifica o manifesto antes da recarga. |
| [`dashboard.py`](src/libellula/dashboard.py), [`dashboard.html`](src/libellula/dashboard.html) | Servem a interface local e os dados do SQLite e do GitHub Actions. |
| [`notebooks/`](notebooks/), [`src/pipelines/`](src/pipelines/), [`src/setup.py`](src/setup.py) | Guardam a pesquisa original, os pesos de referência e o fluxo histórico em Jupyter. |
| [`data/`](data/), `.libellula/` | O primeiro diretório guarda o catálogo e os dados de referência. O segundo guarda SQLite, cache e saídas locais fora do Git. |
| [`tests/`](tests/), [`Dockerfile`](Dockerfile), [`shadow-ci.yml`](.github/workflows/shadow-ci.yml) | Testam o comportamento, empacotam a execução e validam a imagem antes da publicação. |
| [`output/pdf/`](output/pdf/) | Guarda o [guia detalhado da arquitetura e operação](output/pdf/libellula-guia-arquitetura-operacao.pdf). |

## Tecnologias e onde acompanhar

- **Desenvolvimento e pesquisa:** Python 3.13 e PowerShell no Windows,
  Jupyter para os experimentos e Linux no contêiner. NumPy, pandas, SciPy,
  scikit-learn e PyArrow apoiam o cálculo e o armazenamento em Parquet.
- **Modelos:** PyTorch, Lightning e PyTorch Forecasting dão suporte à
  inferência. Joblib preserva o pré-processamento ajustado e os estimadores
  de risco. As dependências estão em [requirements-replay.txt](requirements-replay.txt).
- **Operação:** SQLite guarda barras e decisões. FastAPI e Uvicorn servem o
  painel em [http://127.0.0.1:8000](http://127.0.0.1:8000). Ele atualiza a
  cada 30 segundos, com cache de um minuto para a consulta de CI.
- **Versões:** [GitHub](https://github.com/miguelrferreiraf/libellula)
  guarda o código. [GitHub Actions](https://github.com/miguelrferreiraf/libellula/actions/workflows/shadow-ci.yml)
  valida builds e publica a imagem testada no
  [GitHub Container Registry](https://github.com/users/miguelrferreiraf/packages/container/package/libellula-shadow).
  O [Hugging Face Hub privado](https://huggingface.co/migbora2857/libellula-models/tree/371e4752b84d9619c6d5e1632c129c9f6d19d453/v1)
  versiona os artefatos dos modelos.

## Estado atual dos modelos

A revisão privada `371e4752b84d9619c6d5e1632c129c9f6d19d453` contém os dois
checkpoints, o pré-processamento ajustado e o manifesto. A cópia baixada
durante a publicação reproduziu **1.568 barras e 409 decisões** byte a byte.
O worker também passou na comparação local usando essa cópia baixada.
A autenticação com o token operacional Read devolveu `401` no Hugging Face.
A coleta com a revisão remota ainda depende da resolução desse acesso.
A automação diária continua usando os checkpoints locais.

A procedência e as limitações do histórico estão no
[catálogo de dados](data/README.md). O [prospecto original](libellula%20prospecto.pdf)
registra o desenho de pesquisa, incluindo a expansão de cenários por Monte Carlo.

## Replay diário de EUR/USD

Na raiz do repositório, com Python 3.13, instale as dependências e execute:

```powershell
python -m pip install -r requirements-replay.txt
python -m src.libellula.replay > replay-eurusd.jsonl
```

O worker calcula os indicadores técnicos, as cinco partes do envelope de
risco e as previsões do TFT a partir do CSV original. Em seguida, combina
envelope e previsão por data para reconstruir as 29 variáveis do estado de
RL. Usa os pesos versionados do TFT e do RL. Os argumentos `--csv`,
`--tft` e `--checkpoint` permitem informar arquivos compatíveis.
O argumento `--state` carrega um Parquet materializado para reproduzir o
modo anterior de comparação.

Cada linha JSON representa uma barra em ordem de data. No modo de cálculo,
o registro inclui `indicators`, `risk_envelope`, `tft` e `rl_state`.
Valores indisponíveis são registrados como `null`. Quando há decisão,
`sacred_outputs` contém `direction`, `exposure`, `tp_distance` e `sl_distance`.
Barras sem estado de RL ou com OHLC inválido recebem um status explícito.
A operação simulada aparece em `settlement` na barra seguinte, com a data da
decisão original. Se essa barra tiver OHLC inválido, o worker registra a
ocorrência e descarta a execução simulada. A banca começa com o capital do
checkpoint e segue continuamente, com os custos zerados do simulador original.

O replay reconstrói o pré-processamento do TFT e ajusta EPF e previsão por
quantis no recorte histórico original. A primeira barra elegível é
2024-07-18, cujo fechamento já fornece o último retorno dessa calibração.
Para reusar os pesos, o CSV precisa conter o mesmo histórico de calibração.
As janelas são calculadas sobre a série original, incluindo as barras com
OHLC inconsistente para reproduzir os indicadores históricos. O simulador
bloqueia decisões e liquidações que dependeriam diretamente dessas barras.
As decisões incluem datas usadas no treinamento do RL e servem para
verificar a execução do pipeline.

## Pacote reproduzível de modelos

Na raiz do repositório, com as dependências do replay instaladas:

```powershell
python -m src.libellula.model_bundle .libellula/modelos-v1
python -m src.libellula.replay --bundle .libellula/modelos-v1 > replay-modelos-v1.jsonl
```

O pacote inclui os checkpoints do TFT e do RL, a configuração e as
transformações ajustadas do TFT, e os ajustes do EPF e dos cinco modelos
de quantis. O checkpoint do RL já contém a normalização e a ordem das
variáveis. A recarga reutiliza esses ajustes. Os indicadores e as métricas
de risco que usam janelas móveis continuam sendo calculados a partir das
barras do CSV, que é informado separadamente.

O manifesto registra o SHA-256 do CSV de referência, do código relevante
e dos arquivos exportados, além do esquema e das versões das dependências.
O carregador verifica versões e integridade antes da recarga. O arquivo
Joblib restaura objetos Python, portanto use apenas pacotes de origem
confiável. O exportador exige um diretório de destino novo.

### Worker com a revisão v1 do Hugging Face

Instale as dependências atualizadas com
`python -m pip install -r requirements-replay.txt`. No Hugging Face, crie
um token com papel **Read** que tenha acesso a `migbora2857/libellula-models`.
Cole-o somente no prompt mascarado, na sessão PowerShell do worker:

```powershell
$token = Read-Host "Cole o token Read do Hugging Face" -AsSecureString
$env:LIBELLULA_HF_READ_TOKEN = [System.Net.NetworkCredential]::new('', $token).Password
Remove-Variable token
python -m src.libellula.shadow --provider twelvedata --hub-v1 --once
```

O worker também precisa da credencial do fornecedor de cotações. Ele valida
o papel Read, baixa a revisão `371e4752b84d9619c6d5e1632c129c9f6d19d453`
e confere o hash fixado do manifesto antes de recarregar o pacote. A opção
`--hub-v1` registra o SHA nos resultados e usa por padrão
`.libellula/twelvedata-shadow-hub-v1.sqlite3` com o fornecedor Twelve Data.
O agendamento existente continua usando os checkpoints locais.
Para rodar o contêiner manualmente com a revisão remota, passe
`--env LIBELLULA_HF_READ_TOKEN` ao Docker e `--provider twelvedata --hub-v1 --once`
depois do nome da imagem.

## Feeds de mercado em modo sombra

Os adaptadores ficam em `src/libellula/feeds/`. O comando
`python -m src.libellula.shadow` usa OANDA Practice por padrão. Escolha
`--provider twelvedata` para consultar EUR/USD diário pela Twelve Data.
Configure a credencial indicada na mesma sessão do PowerShell que executará
o worker.

| Fornecedor | Variável de ambiente | SQLite padrão | Intervalo de consulta |
| --- | --- | --- | --- |
| `oanda` | `OANDA_PRACTICE_TOKEN` | `.libellula/oanda-shadow.sqlite3` | 60 s |
| `twelvedata` | `TWELVEDATA_API_KEY` | `.libellula/twelvedata-shadow.sqlite3` | 300 s |

Na raiz do repositório:

```powershell
# Gera o relatório de comparação por data, com diferenças OHLC em pips
python -m src.libellula.shadow --compare-only > comparacao-oanda.json

# Faz uma consulta e processa as barras completas disponíveis
python -m src.libellula.shadow --once

# Consulta continuamente, a cada 60 segundos por padrão
python -m src.libellula.shadow

# Exporta o que já foi persistido, sem precisar do token
python -m src.libellula.shadow --export comparison > comparacao-oanda.json
python -m src.libellula.shadow --export decisions > decisoes-sombra.jsonl
```

Para a Twelve Data, use o mesmo comando com o fornecedor explícito, inclusive
na exportação:

```powershell
python -m src.libellula.shadow --provider twelvedata --compare-only > comparacao-twelvedata.json
python -m src.libellula.shadow --provider twelvedata --once
python -m src.libellula.shadow --provider twelvedata
python -m src.libellula.shadow --provider twelvedata --export decisions > decisoes-twelvedata.jsonl
python -m src.libellula.shadow --provider twelvedata --export candles > barras-twelvedata.jsonl
python -m src.libellula.shadow --provider twelvedata --audit-calendar
```

A OANDA oferece preço médio (mid), abertura sem suavização e fechamento às
17h de Nova York. O adaptador aceita barras marcadas como completas. A Twelve
Data fornece OHLC diário em `Australia/Sydney`. O adaptador usa o fim do dia
local e espera dois minutos antes de aceitar a barra, pois a API não fornece
marcador de conclusão. No modo sombra, apenas as barras da Twelve Data
datadas de segunda a sexta entram nos cálculos. Sábados e domingos ficam
no SQLite para auditoria. O filtro também vale para barras da Twelve Data
já armazenadas. Decisões históricas gravadas antes do filtro seguem
disponíveis no banco. Para verificar o calendário sem consultar a API,
`--audit-calendar` conta barras e outputs por tipo de sessão e lista as
datas de fim de semana, inclusive aquelas com outputs históricos. O relatório compara cada
fonte com o legado pela data da sessão e registra diferenças OHLC por
barra, médias e máximos em pips e lacunas na janela sobreposta. O horário de
fechamento do CSV legado é desconhecido.

O CSV preserva o histórico de calibração dos modelos. O worker acrescenta à
simulação as barras do fornecedor posteriores à última data do CSV, incluindo as que
estiverem disponíveis no primeiro processamento. A banca simulada parte do
capital inicial do checkpoint e percorre o histórico antes de gerar essas
decisões. O campo `Change %` das novas barras é calculado entre fechamentos
consecutivos da série combinada, em pontos percentuais com duas casas.

Cada SQLite local (configurável com `--db`) pertence a um fornecedor.
O worker grava cotação e decisão na mesma transação e retoma a consulta após a última
barra persistida. O ciclo contínuo repete a consulta em falhas temporárias
da rede ou da API. Use outro banco se trocar o CSV ou os pesos dos modelos.
Os únicos resultados operacionais são registros em sombra e liquidações
simuladas. A integração faz consultas GET ao endpoint de cotações.

### Execução agendada da Twelve Data

A automação local **Libellula — Twelve Data em sombra** roda de segunda
a sexta às **11h30 em São Paulo**. Isso corresponde a 00h30 ou 01h30
do dia seguinte em Sydney, conforme o horário de verão australiano.
O worker já pode consultar a barra diária encerrada. O computador e o
Codex precisam estar disponíveis no horário agendado.

A automação chama `python -m src.libellula.scheduled_shadow`. O módulo lê
`TWELVEDATA_API_KEY` do ambiente do usuário do Windows e executa o
worker uma única vez em modo sombra. O banco recorrente é
`.libellula/twelvedata-shadow.sqlite3`. O primeiro processamento pode
consultar várias páginas do histórico. Em regime normal, cada dia
agendado faz no máximo uma requisição, salvo se houver um intervalo de
mais de 1.000 dias a recuperar. Execuções manuais também podem consumir
cota.

Cadastre a chave no PowerShell com entrada mascarada:

```powershell
$chave = Read-Host "Cole a chave da Twelve Data" -AsSecureString
[Environment]::SetEnvironmentVariable(
    'TWELVEDATA_API_KEY',
    [System.Net.NetworkCredential]::new('', $chave).Password,
    'User'
)
Remove-Variable chave
```

Para testar manualmente o mesmo procedimento ou auditar um banco já
preenchido, na raiz do projeto:

```powershell
python -m src.libellula.scheduled_shadow
python -m src.libellula.shadow --provider twelvedata --audit-calendar
```

### Docker e CI do worker em sombra

Na raiz do repositório, construa a imagem e execute uma coleta da Twelve Data.
O Docker lê `TWELVEDATA_API_KEY` do ambiente do PowerShell que chama o
comando. Use o prompt mascarado descrito acima para carregar a chave e,
se ela já estiver salva no Windows, copie-a para a sessão sem imprimir o valor.

```powershell
docker build -t libellula-shadow:local .
$env:TWELVEDATA_API_KEY = [Environment]::GetEnvironmentVariable('TWELVEDATA_API_KEY', 'User')
docker run --rm --env TWELVEDATA_API_KEY --mount source=libellula-twelvedata,target=/app/.libellula libellula-shadow:local
```

A imagem roda em CPU, com usuário sem privilégios e `--once` em modo
sombra por padrão. O volume `libellula-twelvedata` conserva a base SQLite
entre execuções. A chave é fornecida ao contêiner em tempo de execução.
Use um volume separado se executar com outro fornecedor.

Para auditar o volume local:

```powershell
docker run --rm --network none --mount source=libellula-twelvedata,target=/app/.libellula,readonly libellula-shadow:local --provider twelvedata --audit-calendar
```

O GitHub Actions constrói a imagem em pushes e pull requests e roda os
testes do replay, da ingestão e do modo sombra dentro dela, com a rede
desabilitada durante os testes. O workflow também aceita execução manual.
Em pushes na `main`, depois que os jobs do worker e do dashboard passam,
o workflow publica no GitHub Container Registry a mesma imagem que rodou
os testes. A imagem recebe a tag `sha-<SHA completo do commit>`, exibida
no resumo do job de publicação. A publicação usa o `GITHUB_TOKEN` do
workflow. O pacote pode exigir autenticação para baixar a imagem,
conforme sua visibilidade no GitHub.

O deploy é manual. Substitua a tag abaixo pela que apareceu no resumo do
job e rode com a chave de mercado já carregada no ambiente:

```powershell
$imagem = 'ghcr.io/miguelrferreiraf/libellula-shadow:sha-<SHA completo do commit>'
docker pull $imagem
docker run --rm --env TWELVEDATA_API_KEY --mount source=libellula-twelvedata,target=/app/.libellula $imagem
```

## Dashboard local

Na raiz do Libellula, instale as dependências da interface e suba o
FastAPI no endereço local:

```powershell
python -m pip install -r requirements-dashboard.txt
python -m src.libellula.dashboard
```

Abra [http://127.0.0.1:8000](http://127.0.0.1:8000). A página atualiza a
cada 30 segundos. O botão **Atualizar** relê o SQLite e o status do CI
disponível, sujeito ao cache de um minuto da consulta ao GitHub.

- **Última barra fechada** mostra a sessão, o horário UTC de fechamento e o
  OHLC. Uma barra de fim de semana pode ser a mais recente no banco.
- **Últimos outputs sagrados** mostra a última decisão com direção,
  exposição e distâncias percentuais do alvo e do stop. A data pode ser
  anterior à da última barra.
- **CI na main** mostra o último run do workflow, o commit, o resultado e
  o link para os detalhes. Se a consulta ao GitHub falhar, as informações
  do SQLite continuam disponíveis.

O SQLite padrão é `.libellula/twelvedata-shadow.sqlite3`. Para inspecionar
outra base, defina `$env:LIBELLULA_DASHBOARD_DB = 'C:\caminho\base.sqlite3'`
antes de subir o servidor. O dashboard abre a base em modo somente
leitura e consulta apenas o GitHub Actions. Ele usa os registros do worker
em sombra e pode ser encerrado com `Ctrl+C`.
