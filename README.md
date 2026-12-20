# Libellula

**Probabilistic Risk-Control Architecture for Systematic Trading**

![image](img/libellula.png)

>**"I have responded this inquiry in other occasions, but, then again, in my point of view, the most beautiful word in brazilian  portuguese is 'libellula' (english: dragonfly). This word is winged flying word! It is an erratic flight, a turbulent yet obstinate, perserverant flight."**

>> ***Aurélio Buarque de Holanda (most important brazilian lexicographer)***

---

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

## 1. Objective

Libellula is a modular machine learning architecture designed to solve a capital allocation problem under structural uncertainty.

The system reframes systematic trading as a stochastic control problem.
Directional prediction is treated as conditional information.
Capital deployment is treated as the primary optimization target.

The central objective is:

* Maximize risk-adjusted capital growth
* Minimize probability of ruin
* Control drawdown under non-stationary regimes

---

## 2. Conceptual Framework

Financial markets exhibit:

* Non-stationarity
* Heavy-tailed return distributions
* Volatility clustering
* Regime shifts
* Structural uncertainty

Point prediction alone is insufficient to ensure long-term capital survival.
Libellula integrates predictive modeling with probabilistic risk modeling and reinforcement learning–based policy optimization.

The system architecture separates:

* Forecast generation
* Risk-state construction
* Scenario expansion
* Capital control

---

## 3. System Architecture

### 3.1 Predictive Layer — Temporal Fusion Transformer (TFT)

A multivariate Temporal Fusion Transformer models temporal dependencies across structured financial features.

Input:

* Multivariate price series
* Technical indicators
* Structural features
* Contextual macro features (optional)

Output:

* Conditional return forecast
* Directional bias
* Uncertainty proxies (preferred: quantiles or distributional outputs rather than point estimates only)

This layer generates probabilistic expectations but does not issue trade decisions.

---

### 3.2 Risk Envelope Layer

The Risk Envelope is a composite probabilistic modeling framework designed to quantify exposure and structural vulnerability.

Components may include:

* Conditional volatility estimation
* Tail-risk modeling
* Drawdown probability estimation
* Regime detection mechanisms
* Exposure sensitivity metrics
* Correlation structure analysis

Outputs are aggregated into a multivariate risk-state dataset containing:

* Predictive outputs from TFT
* Risk metrics
* Distributional statistics
* Regime indicators
* Structural exposure variables

This dataset represents a probabilistic snapshot of the current market configuration.

---

### 3.3 Monte Carlo Scenario Expansion

The risk-state dataset is expanded using state-conditional Monte Carlo simulation.

Purpose:

* Generate thousands of plausible trajectories
* Approximate empirical outcome distributions
* Stress-test capital allocation decisions
* Reduce deterministic bias

The simulation process is conditional on:

* Current volatility structure
* Estimated regime
* Tail characteristics

The result is a synthetic scenario dataset representing probabilistic future paths.

---

### 3.4 Capital Control Layer — Reinforcement Learning

The final layer is a reinforcement learning agent responsible exclusively for capital management.

Input:

* Monte Carlo–expanded scenario dataset
* Risk-state features
* Predictive outputs

Output:

* Position size
* Stop-loss parameters
* Exposure adjustments

The RL agent learns a policy mapping probabilistic state representations to allocation decisions.

---

## 4. Optimization Objective

The reinforcement learning agent is trained under an explicitly defined objective function.

Possible optimization targets include:

* Risk-adjusted return maximization
* Drawdown minimization
* Utility-based growth optimization
* Risk-of-ruin minimization
* Volatility targeting stability

The reward function is designed to penalize:

* Excessive drawdown
* Capital instability
* Tail exposure amplification

The system does not attempt to maximize raw directional accuracy.
It optimizes capital behavior under uncertainty.

---

## 5. Design Principles

1. Prediction is conditional input, not certainty.
2. Risk is modeled explicitly and structurally.
3. Scenario expansion improves policy robustness.
4. Allocation is optimized via learned policy control.
5. Survival precedes aggressive growth.

---

## 6. Methodological Constraints

To reduce structural overfitting and leakage:

* Training and validation pipelines are strictly segregated.
* Monte Carlo expansion is conditional and regime-aware.
* Reinforcement learning is trained on scenario distributions rather than single historical paths.
* Model stacking avoids circular dependency between predictive and risk layers.
* Backtesting incorporates transaction costs, slippage, and execution constraints.

---

## 7. High-Level Data Flow

Market Data
→ TFT Predictive Model
→ Risk Envelope Models
→ Multivariate Risk-State Dataset
→ Monte Carlo Scenario Expansion
→ Reinforcement Learning Capital Controller
→ Position Size and Risk Parameters

---

## Data provenance and reproducibility

The project data catalogue, current file fingerprints, transformation lineage, and known provenance limitations are documented in [data/README.md](data/README.md). The raw source provider, collection timezone, and vendor export parameters were not recorded for the files presently in the repository; they must be supplied at the next data acquisition.

---

## 8. Research Directions

* Distributional forecasting instead of point forecasting
* Regime-aware Monte Carlo engines
* Tail-risk penalized reward shaping
* Multi-asset portfolio extension
* Dynamic leverage constraints
* Capital efficiency benchmarking

---

## 9. Development Status

* Predictive module: under development
* Risk envelope module: under development
* Monte Carlo expansion engine: conceptual design completed
* Reinforcement learning controller: architecture defined
* Reward function formalization: pending refinement

---

## 10. Positioning

Libellula is not a prediction engine.

It is a probabilistic capital control system built to operate under uncertainty, structural regime shifts, and heavy-tailed market dynamics.

Its goal is not to forecast certainty.

Its goal is to optimize capital behavior within probabilistic reality.
