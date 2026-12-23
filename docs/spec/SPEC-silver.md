# Spec: silver, V1

Status: aprovado em 2026-12-18, construído e fechado em 2026-12-19. Herda de `SPEC-projeto.md`.

## Objetivo

Transformar as leituras do bronze em movimento na rede: cada leitura com a distância na rota, a viagem, o corredor e o distrito, ou na quarentena com o motivo. É o que o gold usa pra calcular velocidade, intervalo e previsão × chegada, e de onde sai o replay.

## Entradas

- O export de uma coleta (`peabiru export`): `readings.jsonl.gz`, `predictions.jsonl.gz` e o GTFS do dia. A silver não lê o Mongo, então roda igual com a amostra e com a coleta de 24 h.
- As camadas de `data/reference/`. O GTFS usado nelas tem que ser o do dia da coleta (ADR 0011). Se não for, o comando para.

Metrô e CPTM estão no GTFS, mas não na API. Saem sozinhos, porque a silver só usa linhas que têm leitura.

## O que faz

1. **Preparo**: converte o export pra Parquet, em lotes, e projeta as posições pra EPSG:31983.
2. **Ponto de corte** (ADR 0017): estima o ponto de corte de cada linha de sentido único e gera os traçados e os pontos de parada das duas metades. Linha com encaixe ruim é avaliada de novo contando cada parada de um ônibus uma vez só, porque ônibus estacionado com o sentido errado repete a mesma leitura centenas de vezes (emenda de 2026-12-22). Linha com poucas leituras, ou que reprova nas duas contas, vai pra lista de excluídas, com o motivo.
3. **Distância na rota** (ADR 0012): projeta cada leitura no traçado da linha-sentido. Se a coordenada serve a mais de um lugar do traçado, a escolha olha a sequência de leituras do trecho inteiro e fica com a que melhor avança numa velocidade possível (emenda de 2026-12-19 no ADR 0012).
3b. **Sentido errado** (ADR 0018, emenda de 2026-12-20): a API às vezes informa o sentido errado de um veículo, e a posição vem encaixada no traçado desse sentido. Cada leitura é localizada também no traçado do outro sentido da linha. Num trecho (leituras seguidas do mesmo veículo, linha e sentido informado, sem buraco de mais de `TRIP_MAX_GAP_S` nem salto), uma busca de menor custo escolhe o sentido de cada leitura: custam os metros de recuo, os metros acima de 120 km/h, a distância além de `OFF_ROUTE_M` do outro traçado e `DIRECTION_FIX_SWITCH_M` por troca de sentido. Um trecho trocado só vale com avanço de pelo menos `DIRECTION_FIX_MIN_ADVANCE_M` no outro traçado, `DIRECTION_FIX_MIN_READINGS` leituras e velocidade média até `DIRECTION_FIX_MAX_SPEED_KMH`. Ele recebe o outro sentido e a distância na rota recalculada nele. Leitura trocada a mais de `OFF_ROUTE_M` do traçado certo vai pra quarentena como `off_route`. A regra roda antes da viagem, pra ela já nascer no sentido certo.
4. **Salto impossível**: se o veículo salta e a leitura seguinte volta pra perto de onde ele estava, a leitura do meio vai pra quarentena. Se ele salta e fica no lugar novo, nada vai pra quarentena: começa outra viagem. Nos dois casos o salto é registrado em `jumps.parquet`.
5. **Viagem**: numera as viagens de cada veículo. Uma viagem nova começa quando muda a linha ou o sentido, quando há um buraco maior que `TRIP_MAX_GAP_S`, depois de um salto, ou quando o veículo fica mais que `TRIP_MAX_BACKWARD_M` atrás do ponto mais avançado da viagem. Toda viagem diz se cobriu o traçado inteiro: conta como completa a que chega a 500 m das duas pontas, ou a 10% do traçado se ele tiver menos de 5 km.
6. **Distrito e subprefeitura**: spatial join da leitura com o distrito. A subprefeitura vem pelo código. Leitura válida fora do município fica sem distrito, e o relatório conta quantas são.
7. **Corredor**: usa só os corredores em operação e de origem SPTrans. Marca no traçado os trechos que andam junto de um corredor por pelo menos `CORRIDOR_MIN_OVERLAP_M`, a até `CORRIDOR_MAX_DISTANCE_M` dele, e a leitura herda o corredor do trecho. Assim, uma linha que só cruza o corredor não conta como se andasse nele.
8. **Previsões**: grava as previsões tipadas, com o ponto de parada casado com o GTFS. O que não casar é contado.
9. **DQ** (ADR 0013): calcula a taxa de cada motivo de quarentena, grava o relatório e sai com erro se alguma passar do limite.

A passagem nos pontos de parada fica no gold, em dbt, a partir das leituras com viagem e distância na rota. O ADR 0009 quer o gold fazendo trabalho de verdade no BigQuery.

## Saídas

Em `data/silver/<run_id>/`:

| Arquivo | Uma linha por | Geometria |
|---|---|---|
| `readings.parquet` | leitura válida, com viagem, distância na rota, corredor e distrito, o sentido corrigido (`direction_id`) e o da API (`reported_direction_id`) | ponto |
| `trips.parquet` | viagem, com início, fim, trecho coberto, número de leituras e se o sentido foi corrigido | não |
| `quarantine.parquet` | leitura recusada, com o motivo | ponto |
| `jumps.parquet` | salto, com o veículo, a leitura antes e a depois, a distância, a velocidade aparente e o que foi feito (quarentena, viagem nova ou sem viagem, quando cai em linha excluída) | não |
| `split_points.parquet` | linha de sentido único, com o ponto de corte, o acerto e o motivo se foi excluída | ponto |
| `route_directions.parquet` | linha-sentido, já com as metades, e o comprimento | linha |
| `stops.parquet` | ponto de parada em cada linha-sentido, com a distância na rota | ponto |
| `predictions.parquet` | previsão | não |
| `quality_report.json` | não se aplica: totais, taxas e limites usados | não |

Se alguma taxa passar do limite, as mesmas saídas vão pra `data/silver/<run_id>.rejected/`, e um resultado aprovado anterior fica como estava. Assim, a pasta com o nome da coleta está sempre completa e aprovada.

`split_points`, `route_directions` e `stops` só trazem linhas com leitura ou com previsão na coleta.

As geometrias ficam em EPSG:31983. A conversão pra `GEOGRAPHY`, que exige WGS 84, acontece na carga do BigQuery.

## Quarentena

Cada leitura recebe só o primeiro motivo que bater, nesta ordem. A taxa é sobre o total de leituras.

| Motivo | Regra | Na amostra | Limite proposto |
|---|---|---|---|
| `route_not_in_gtfs` | a linha não está no GTFS do dia | 0,03% | 0,5% |
| `outside_city` | a mais de `OUTSIDE_CITY_M` do limite do município | 0% | 0,1% |
| `off_route` | a mais de `OFF_ROUTE_M` do traçado, inclusive depois da correção do sentido | 0,023% | 0,1% |
| `impossible_jump` | salto que volta na leitura seguinte | cerca de 0,1% | 0,5% |

Linha excluída pelo ponto de corte não é leitura ruim, então não entra na quarentena. As leituras dela seguem em `readings.parquet`, sem distância na rota e sem viagem. O relatório mostra quantas são.

## Configuração

| Nome | Valor proposto | De onde vem |
|---|---|---|
| `OFF_ROUTE_M` | 50 | 99,996% da amostra está abaixo |
| `JUMP_MIN_DISTANCE_M` e `JUMP_MIN_SPEED_KMH` | 2.000 e 120 | definição usada na medição dos saltos |
| `JUMP_RETURN_M` | 500 | idem |
| `TRIP_MAX_GAP_S` | 300 | 0,07% dos pares passam disso |
| `TRIP_MAX_BACKWARD_M` | 500 | 0,6% dos pares recuam mais que isso |
| `SPLIT_MIN_READINGS` | 20 por sentido | usado no teste do corte |
| `SPLIT_MIN_FIT` | 95% | 150 de 158 linhas passam |
| `SPLIT_MOVED_M` | 30 | só na segunda chance do corte (emenda de 2026-12-22 no ADR 0017) |
| `OUTSIDE_CITY_M` | 2.000 | a leitura mais distante da amostra está a 957 m, em linhas que saem mesmo do município |
| `CORRIDOR_MAX_DISTANCE_M` | 30 | a partir daí quase só aparecem outras ruas |
| `CORRIDOR_MAX_GAP_M` | 50 | falha aceita dentro de um trecho, usada no teste |
| `DIRECTION_FIX_MIN_ADVANCE_M` | 1.500 | acima disso, 19 de 19 trechos conferidos eram sentido errado; entre 1.000 e 1.500 m, 6 de 8 |
| `DIRECTION_FIX_MIN_READINGS` | 4 | usado na investigação |
| `DIRECTION_FIX_MAX_SPEED_KMH` | 60 | idem |
| `DIRECTION_FIX_SWITCH_M` | 500 | custo de cada troca; 250 m ou 1.000 m mudam pouco |
| `CORRIDOR_MIN_OVERLAP_M` | 300 | com 30 m de distância, nenhum trecho aceito cruza o corredor |

Medições em `docs/evidencias/`: `saltos-2026-12-18.md`, `sentido-unico-2026-12-18.md` e `corredor-e-municipio-2026-12-18.md`.

## Comandos

```
uv run peabiru export amostra-2026-12-18 data/export/
uv run peabiru silver data/export/amostra-2026-12-18
ls data/silver/amostra-2026-12-18/
```

## Critérios de sucesso

- [x] Toda leitura do export está em `readings.parquet` ou em `quarantine.parquet`, nunca nas duas e nunca em nenhuma.
- [x] Dentro de uma viagem, o tempo sempre cresce e a distância na rota nunca recua mais que `TRIP_MAX_BACKWARD_M`.
- [x] No conjunto das linhas de sentido único que ficaram, pelo menos 95% dos movimentos de cada sentido avançam. Não vale linha a linha (decidido em 2026-12-19).
- [x] Todo traçado cortado soma o comprimento do original, e todo ponto de parada dele cai em uma das metades.
- [x] Todo salto está em `jumps.parquet`, e nenhuma viagem tem um salto no meio.
- [x] Uma linha que só cruza um corredor não recebe esse corredor.
- [x] Com uma taxa acima do limite, o comando grava o relatório e sai com erro.
- [x] Rodar duas vezes com a mesma entrada produz os mesmos arquivos.
- [x] Os GeoParquet abrem no GeoPandas e no DuckDB `spatial`.
- [x] A amostra de 2 h passa inteira. O tempo e o pico de memória ficam registrados, com a projeção pras 24 h, que devem ter umas 12 vezes mais leituras.

## Testes

- Regras de domínio por TDD, com traçados pequenos de resposta conhecida: circular que volta pela mesma rua, salto que volta, salto que fica, veículo que alterna entre duas linhas, buraco no meio da viagem.
- Hypothesis (dependência de desenvolvimento, já prevista no `SPEC-projeto`) pras propriedades: nenhuma leitura some, a distância na rota fica entre zero e o comprimento do traçado, a ordem de entrada não muda o resultado.
- Integração: um export pequeno, feito de leituras reais, do começo ao fim.

## Fora do escopo

- Passagem, intervalo e velocidade agregada (gold).
- Simplificar as trajetórias do replay (gold, `replay_trips`, ADR 0015).
- Carga no BigQuery (`gold`).

## Perguntas em aberto

- Um veículo que alterna entre duas linhas a cada leitura, como o `3117` na amostra: a regra do salto manda pra quarentena leituras das duas. Na amostra, além dele só o `5120` alterna, e sem dano, porque uma das linhas está fora do GTFS e sai antes. Sem regra própria por enquanto: conferir de novo na coleta de 24 h.
- A amostra é de um começo de tarde. Os limites precisam ser conferidos com madrugada e pico na coleta de 24 h.
