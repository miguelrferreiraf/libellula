# Hospedagem do Libellula

## Decisão recomendada

Para o modo sombra e a futura homologação com uma corretora que ofereça API para Linux, começaria com um **DigitalOcean Droplet Basic de 4 GiB com backup diário por US$ 31,20/mês**. A vantagem é manter o fluxo atual com Docker, arquivos SQLite persistentes e um processo que pode ficar conectado durante o pregão. Uma única máquina ainda é um ponto de falha. A decisão de operar com dinheiro real exige validações adicionais.

## Comparação mensal

Estimativas em dólares americanos para uma instalação, consultadas em 25/12/2026, antes de impostos, câmbio, dados de mercado, tráfego excedente, suporte e eventuais serviços externos. As máquinas virtuais estão ligadas o mês inteiro. Os 4 GiB são uma hipótese de dimensionamento a testar com o carregamento inicial do histórico e com múltiplos ativos.

| Opção | Recursos e custo mensal | Quando escolher |
|---|---|---|
| [Google Cloud Run Jobs](https://cloud.google.com/run/pricing) + [Scheduler](https://cloud.google.com/scheduler/pricing) | Em Iowa, 22 coletas de 5 min, 2 vCPU e 4 GiB. Computação US$ 0 com a franquia disponível ou US$ 0,2904 sem ela. Agendamento de uma tarefa US$ 0 a US$ 0,10. | Coleta diária isolada. É preciso orçar armazenamento, registro de imagens, transferência e eventual IP de saída separadamente. |
| [AWS Lightsail Linux com IPv4](https://aws.amazon.com/lightsail/pricing/) | 2 vCPU, 4 GB, SSD de 80 GB, US$ 24. Cópias de segurança cobradas à parte. | Alternativa se a região da AWS ficar mais próxima da corretora ou se a equipe já operar na AWS. |
| [DigitalOcean Basic](https://www.digitalocean.com/pricing/droplets) | 2 vCPU, 4 GiB, SSD de 80 GiB, US$ 24. Com [backup semanal ou diário](https://www.digitalocean.com/pricing/backups), US$ 28,80 ou US$ 31,20. | Menor mudança no projeto atual. O plano de 8 GiB custa US$ 48 ou US$ 62,40 com backup diário. |

O cálculo do Cloud Run usa 13.200 vCPU-segundos a US$ 0,000018 e 26.400 GiB-segundos a US$ 0,000002. O [sistema de arquivos temporário](https://cloud.google.com/run/docs/container-contract#filesystem) é descartado ao encerrar. Seria preciso redesenhar a persistência e a exclusão mútua entre rodadas. A estimativa não cobre um painel permanente nem conexão contínua ao broker.

## Antes da contratação

1. Confirmar se o broker oferece API direta em Linux ou exige terminal Windows. Se exigir Windows, refazer o orçamento. Verificar também se exige IP de saída fixo e se permite a região escolhida.
2. Medir latência e estabilidade até o endpoint da conta de demonstração e testar desconexão, reconexão e limites de requisições. Escolher a região com base nesses testes.
3. Medir uso máximo de memória, CPU e disco na primeira coleta e nas atualizações. Não carregar vários ativos em paralelo antes de medir a folga da máquina.
4. Implantar uma versão identificada pelo commit aprovado. Manter credenciais fora da imagem, acesso administrativo privado e armazenamento persistente. Fazer cópias consistentes do SQLite fora da máquina e ensaiar a restauração.
5. Executar em sombra com banco separado. Comparar barras e decisões, verificar alarmes e então transferir o agendamento para um único executor. Evitar dois processos enviando a mesma ordem.
6. Antes de ordens reais, testar em demonstração a reconciliação com a corretora, prevenção de duplicatas após reinício, bloqueio por dados atrasados, limites de exposição e parada de emergência. Definir como receber alarmes mesmo se o servidor ou o computador local parar.
