# Evidência: carga no BigQuery, 2026-12-20

Primeira carga de verdade do gold: as 10 linhas do ADR 0007, da silver `amostra-2026-12-18`, no dataset `peabiru_amostra_2026_12_18` do sandbox. Feita duas vezes seguidas, com as mesmas contagens e os mesmos bytes.

```
uv run peabiru load data/silver/amostra-2026-12-18 --routes 6450-10,172R-10,5105-10,2730-10,6200-10,5300-10,3459-10,4313-10,6000-10,576C-10
```

## Tamanho

| Tabela | Linhas | Estimado (bytes) | Medido (bytes) |
|---|---|---|---|
| `src_readings` | 48.247 | 2.075.496 | 2.075.496 |
| `src_trips` | 1.147 | 70.311 | 70.311 |
| `src_stops` | 903 | 98.296 | 98.296 |
| `src_route_directions` | 20 | 256.992 | 257.016 |
| `src_scheduled_headways` | 416 | 13.728 | 13.728 |
| `src_corridors` | 13 | 587 | 587 |
| `src_predictions` | 0 | 0 | 0 |
| Total | | 2.515.410 | 2.515.434 |

Os 24 bytes de diferença são um vértice a mais num traçado. O resto da estimativa é exato.

## Projeção

Conta local, sem enviar nada:

- Amostra de 2 h inteira: 0,105 GB.
- 24 h: cerca de 0,90 GB, multiplicando leituras e viagens por 12 e mantendo o resto. Com as previsões, cerca de 1,03 GB.

É só a carga, sem as tabelas que o dbt cria. A amostra é de começo de tarde, sem pico nem madrugada, então a conta por 12 é aproximada.

## Gravado até aqui

Contando recarga como gasto: 5.037.390 bytes no G3 (duas cargas e duas rodadas do teste), mais cerca de 38 KB da prova do sandbox. Dá uns 5,1 MB dos 10 GiB.

## Traçados que o BigQuery altera

Dos 20 traçados, cinco mudaram na carga: ganharam vértices onde a linha se cruza (`5300-10` nos dois sentidos e `6200-10` sentido 1), perderam 5 onde ela volta sobre si mesma (`5105-10` sentido 0) ou viraram `MULTILINESTRING` (`576C-10` sentido 0, sem causa descoberta). Por isso o gold usa o comprimento e a distância calculados na silver, e não mede pela geometria.

## Conferência

- As 48.247 leituras têm `trip_key` e instante distintos, e todas têm viagem.
- O ponto 190014056 (Terminal Capelinha, Plat. 2) está em -46,762695 de longitude e -23,653882 de latitude, igual ao `stops.txt` do GTFS.
- Conta de cobrança desligada depois da carga.
