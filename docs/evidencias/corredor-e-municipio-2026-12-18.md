# Evidência: regra do corredor e leituras fora do município, 2026-12-18

Base: as camadas do GeoSampa baixadas em 2026-12-18 com `uv run peabiru reference geosampa` (45 corredores, 32 subprefeituras, 96 distritos), os traçados do GTFS de 2026-12-17 e as 1.699.469 leituras da coleta `amostra-2026-12-18` em linhas que estão no GTFS. Os scripts de exploração não foram versionados.

## Quais corredores contam

Das 45 feições, 40 estão "Em Operação", 3 são "Futuro" e 2 estão "Em Implantação". Das 40 em operação, 33 têm origem `SPtrans` (145,6 km) e 7 têm origem `EMTU`. O teste usou só as 33.

## Distância até o corredor

Cada um dos 1.902 traçados de linha-sentido da amostra foi dividido em pontos a cada 10 m. Pra cada ponto, mediu-se a distância até o corredor mais próximo e o ângulo entre os dois. A tabela mostra só os pontos paralelos ao corredor (menos de 20 graus), em km de traçado por metro de distância.

| Distância | km por metro |
|---|---|
| 0 a 2 m | 226 |
| 2 a 5 m | 234 |
| 5 a 10 m | 302 |
| 10 a 15 m | 128 |
| 15 a 20 m | 37 |
| 20 a 25 m | 14 |
| 25 a 30 m | 6,6 |
| 30 a 35 m | 3,9 |
| 35 a 40 m | 3,1 |
| 40 a 100 m | 1,4 a 2,3 |

A densidade despenca até uns 30 m e depois fica quase parada. Até ali é o próprio corredor, com a diferença de desenho entre as duas fontes. Dali em diante são outras ruas.

## Combinações testadas

Um trecho é uma sequência de pontos dentro da distância, aceitando falhas de até 50 m. Em cada célula: km de traçado em corredor, número de linhas e parcela dos trechos que cruzam o corredor em vez de acompanhar (ângulo mediano acima de 30 graus).

| Distância | 100 m | 300 m | 500 m |
|---|---|---|---|
| 15 m | 3.337 km, 469, 0,4% | 3.238 km, 387, 0% | 3.139 km, 351, 0% |
| 30 m | 3.693 km, 480, 2,5% | 3.637 km, 415, 0% | 3.564 km, 375, 0% |
| 50 m | 3.873 km, 575, 27,4% | 3.773 km, 453, 1,1% | 3.702 km, 389, 0% |

Com 30 m e 300 m, nenhum trecho aceito cruza o corredor. Passar de 25 pra 30 m soma 1,4% de km, e de 30 pra 40 m, 2,0%.

## Conferência com as linhas de previsão (ADR 0007)

Parcela do traçado em corredor, com 30 m e 300 m:

| Linha | Em corredor |
|---|---|
| `5105-10` | 99,5% |
| `6450-10` | 95,6% |
| `6000-10` | 93,9% |
| `5300-10` | 44,8% |
| `6200-10` | 37,5% |
| `576C-10` | 1,4% |
| `172R-10`, `2730-10`, `3459-10`, `4313-10` | 0% |

Bate com os contrastes do ADR 0007: `6450-10`, `5105-10` e `6000-10` foram escolhidas como linhas de corredor, e os pares delas (`172R-10`, `2730-10` e `576C-10`), como linhas sem corredor.

## Leituras fora do município

- 13.591 leituras (0,8%) caem fora do limite, em 885 veículos e 115 linhas. A mais distante está a 957 m.
- 99,3% delas são de linhas cujo traçado oficial sai do município por mais de 100 m. São 110 linhas assim.

São ônibus no caminho certo, não erro de posição.

Mapa: `corredor-2026-12-18.png`, com os trechos aceitos e os recusados pela regra de 30 m e 300 m.
