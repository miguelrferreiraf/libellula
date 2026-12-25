# Guia de operação do Libellula

[Voltar ao README](README.md)

Os exemplos com fornecedores de mercado fazem consultas externas e podem consumir cota. Para validar apenas com dados locais e modelos do Hub, use o teste Docker descrito a seguir.

## Validação em sombra com Docker

Execute na raiz do projeto com Docker para Linux e a referência local já validada. O teste usa o Hub para obter o pacote e substitui o fornecedor de mercado pelo CSV. A imagem é local e descartamos o contêiner ao terminar.

```powershell
$ref = (Resolve-Path .libellula/hub-download-v1/replay-huggingface-v1.jsonl).Path
docker build -t libellula-shadow:check .
if ($LASTEXITCODE) { throw "Falha no build" }
$anterior = $env:LIBELLULA_HF_READ_TOKEN
try {
    $env:LIBELLULA_HF_READ_TOKEN = [Environment]::GetEnvironmentVariable("LIBELLULA_HF_READ_TOKEN", "User")
    docker run --rm --env LIBELLULA_HF_READ_TOKEN --env HOME=/tmp --env PYTHONPATH=/app --env HF_HUB_DISABLE_XET=1 `
        --mount "type=bind,source=$ref,target=/tmp/reference.jsonl,readonly" `
        --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" `
        --entrypoint python libellula-shadow:check tests/verify_hub_v1.py /tmp/reference.jsonl
    if ($LASTEXITCODE) { throw "Validação falhou" }
} finally {
    $env:LIBELLULA_HF_READ_TOKEN = $anterior
}
```

A comparação usa o formato da referência Windows (JSON por linha com CRLF). O teste captura o replay antes de o worker acrescentar os dados de origem e verifica separadamente o modo sombra e a revisão.

### Critérios de aprovação do replay v1

O teste exige 1.568 barras e 409 decisões na ordem original. Datas, indicadores, direção, status e motivos de encerramento devem coincidir. Só os campos listados em [replay_equivalence.py](tests/replay_equivalence.py) admitem diferenças absolutas, sem arredondamento.

| Campo | Diferença máxima |
|---|---|
| Exposição | 1e-7 |
| Distâncias e preços de alvo e stop, preço de saída | 1e-8 |
| Capital, pico e resultados bruto e líquido | 1e-6 |
| Quantidade | 1e-5 |
| Previsão, retorno previsto e confiança | 2e-9 |
| Campos EPF e EVT especificados no teste | 1e-12 |

O SHA-256 também precisa coincidir exatamente com o da plataforma. A referência Linux corresponde à imagem local em CPU com o paralelismo padrão. Mudanças de hardware, bibliotecas ou número de threads podem alterar os bytes. Investigue antes de atualizar qualquer hash.

Para comparar as cópias locais sem rede, use o comando abaixo. Os testes históricos usam a referência Windows indicada acima e `.libellula/docker-validation/reference-linux-v1.jsonl`. Sem esses arquivos, a suíte pula os testes históricos e executa os testes unitários do comparador. O comando Docker acima calcula um replay novo e precisa apenas da referência Windows e do acesso Read ao Hub.

```powershell
python -m unittest discover -s tests -p test_replay_equivalence.py -v
```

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
python -m src.libellula.scheduled_shadow --manual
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

Na raiz do projeto, execute no PowerShell com Python 3.11 ou superior.
O servidor local usa a biblioteca padrão do Python.

```powershell
python -m src.libellula.dashboard --open
```

Mantenha o terminal aberto. Se o servidor já estiver em execução, acesse
[http://127.0.0.1:8000/](http://127.0.0.1:8000/) diretamente. Para encerrar,
pressione `Ctrl+C`. Reinicie o servidor após alterar variáveis de ambiente.

### Como acompanhar uma rodada

1. Compare a última sessão encerrada com o sinal para a próxima sessão.
   O resultado líquido de uma simulação vem do sinal da sessão anterior.
2. Confira **Execuções da coleta local**. O diário
   `.libellula/scheduled-runs.sqlite3` mostra a etapa em andamento ou o
   erro resumido. Uma coleta manual bem-sucedida não apaga a última falha
   agendada. Se a automação nem iniciar, o painel sinaliza a ausência de
   registro após 15 minutos de tolerância nos dias previstos.
3. No fim da página, depois de Commits e Pushes, abra **Onde está o
   Libellula?**. Filtre por falhas e use **Investigar** para abrir os
   relatórios disponíveis. Uma consulta sem confirmação pode indicar
   problema de rede, permissão ou limite de acesso.

O painel consulta `.libellula/twelvedata-shadow.sqlite3` em modo somente
leitura. Para abrir outra base, defina `$env:LIBELLULA_DASHBOARD_DB = 'C:\caminho\base.sqlite3'` antes de iniciar o servidor. O diário de
execuções permanece independente da base de preços selecionada.

Com a página aberta, as consultas locais ocorrem a cada 10 segundos.
Docker e o túnel remoto são consultados a cada 30 segundos, Hugging Face
a cada minuto e o registro de imagens a cada dois minutos. O GitHub usa
cache de quatro minutos ou um minuto com `LIBELLULA_GITHUB_TOKEN`.
**Atualizar** respeita o cache e não consome cota da Twelve Data.

Consulte o [README](README.md) para configurar o acesso ao Hugging Face,
o contexto Docker e o túnel SSH. Sem o túnel, o diário remoto fica inativo.
A imagem padrão executa `shadow --once`. Para registrar as etapas no diário,
o agendador deve chamar `scheduled_shadow` com armazenamento persistente.
