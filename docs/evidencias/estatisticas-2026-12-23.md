# Números da página de estatísticas, 2026-12-23

Fonte: `data/gold/coleta-2026-12-21`, coleta das 17:05 de 21/12 às 17:05 de 22/12/2026, semana de Natal. A página lê `statistics.json` e `indicators.json`, gerados por `peabiru export-replay coleta-2026-12-21`. As regras estão na docstring de `src/peabiru/replay/statistics.py`.

## Conferência

- A conta da espera que falta foi refeita em DuckDB sobre `headways.parquet`, pra 0, 5, 10, 20 e 30 minutos já esperados, de dia: 5.146 respostas, nenhuma com mais de 0,51 s de diferença. Foi feita com o critério antigo de poucos casos (5 ônibus). O critério novo tem a mesma conferência nos testes, sobre a amostra de 2 h.
- Um teste compara a fórmula com 400 mil chegadas sorteadas ao acaso.
- O `export-replay` para se `headways` e `route_wait_hourly` não contarem os mesmos intervalos em cada linha.

## Pergunta 1, o paradoxo

| Período | Linhas com resposta pra 10 min | Falta menos que ao chegar | Quanto 10 min tiram, na mediana |
|---|---|---|---|
| Dia, 6h às 20h | 1.057 | 988 | 2,6 min |
| Madrugada, 0h às 4h | 257 | 257 | 4,7 min |

A `3459-10`, que abre a página: 12,6 min ao chegar e 12,1 depois de esperar 10.

Poucos casos: a resposta só aparece com 5 ônibus efetivos, contando o peso de cada um. Antes bastavam 5 ônibus quaisquer, e na `3725-10` um único buraco de 134 min levava a espera de 9 pra 46 min.

Limites:

- Juntar as horas do dia ainda disfarça parte da queda. Separando por hora e sentido, a mediana sobe de 2,6 pra 3,4 min, e só 11 linhas não caem, em vez de 69. A `4313-10` sobe de 11,4 pra 13,5 na conta da página, mas dentro da mesma hora cai de 14,5 pra 13,5.
- Algumas linhas têm buracos de horas no meio do dia, sem causa provada, como a `4734-10` (até 350 min) e a `3026-10` (até 469 min). Nelas a espera que falta dispara. Está no ADR 0014 como limite.

## Pergunta 2, o intervalo ruim

Espera média de 14,5 min, contra 11,9 se os mesmos ônibus viessem espaçados por igual em cada hora. Colados, 8%. Mais que o dobro do planejado, 10%.

## Pergunta 3, corredor

Mais rápido dentro que fora em todas as 24 horas. Já era assim antes de tirar os ônibus parados (abaixo).

## Pergunta 4, duelos

| Linha | Velocidade (km/h) | Com os parados, regra antiga | Espera (min) | Colados |
|---|---|---|---|---|
| `6450-10` | 19,0 | 18,9 | 6,5 | 11% |
| `172R-10` | 13,5 | 12,8 | 6,8 | 10% |
| `5105-10` | 35,0 | 35,0 | 3,4 | 2% |
| `2730-10` | 15,3 | 15,0 | 6,8 | 6% |
| `6200-10` | 21,1 | 18,7 | 5,0 | 8% |
| `5300-10` | 18,4 | 16,7 | 6,3 | 9% |
| `3459-10` | 17,9 | 17,8 | 11,8 | 15% |
| `4313-10` | 17,8 | 17,6 | 10,0 | 14% |
| `6000-10` | 20,6 | 19,2 | 4,1 | 17% |
| `576C-10` | 12,2 | 10,1 | 10,0 | 17% |

No gráfico por hora, uma hora com menos de 30 min de ônibus rodando fica sem valor.

A dupla `3459-10` e `4313-10` foi escolhida como lenta e rápida pela amostra de 2 h (14,9 contra 16,8 km/h). No dia inteiro as duas quase empatam.

## Pergunta 5, curiosidades

- Hora mais lenta: 17h, 13,1 km/h. As 16h têm 13,2 e as 18h, 13,3, então a diferença é pequena.
- Distância: 1.721.090 km, 42 voltas de 40.075 km. É um piso, porque a velocidade do gold não conta as pontas das linhas nem os saltos.
- Ranking entre as 949 linhas com 5 km ou mais em cada sentido e 10 h de movimento.
- Mais rápida: `5109-10`, 37,8 km/h.
- Mais lenta: `502J-22`, 8,2 km/h em 38,2 h. Só rodou da tarde em diante. As 14 viagens inteiras do sentido 0, com 11 ônibus, levaram 74 min na mediana, num traçado de 11,6 km. Depois vêm a `8060-10` e a `6050-10`, com 9,3.
- Mais ônibus ao mesmo tempo: 10.278 às 8h27. Entre 8h27 e 8h47 a conta passa de 10.250, então o pico é a hora toda. Menos: 1.012 às 2h41, e o mesmo às 3h. É o número de viagens em andamento em cada minuto, como no contador do mapa, conferido em DuckDB sobre `replay_trips`.
- Às 2h41, 707 dos 1.012 estavam parados: andaram menos de 100 m entre 15 min antes e 15 min depois, com pelo menos 25 min de leituras, contando as pontas da linha. Às 8h27 eram 714 dos 10.278.

## Ônibus parados no meio da linha

Há ônibus parados por horas no mesmo ponto do traçado, longe das pontas, ainda com o letreiro da linha. O gold contava esse tempo como lentidão. A `519L-10` era a mais lenta, com 4,4 km/h, e ficava em 0,0 das 5h às 16h. Em 2026-12-23 o Romualdo decidiu tirar esse tempo da velocidade (commit 33b6f41), e o gold novo dá os valores medidos aqui.

Medido em DuckDB sobre `readings.parquet` da silver, com a regra antiga de velocidade do gold (sem o corte, dá os mesmos 12,93 km/h das 2h e 15,19 do dia). Parado é ficar 30 min ou mais sem andar 20 m entre uma leitura e a seguinte.

| Hora | Regra antiga (km/h) | Sem os parados (km/h) | Parte do tempo |
|---|---|---|---|
| Dia inteiro | 15,2 | 15,8 | 3,6% |
| 1h | 18,1 | 23,0 | 21,6% |
| 2h | 12,9 | 22,9 | 43,5% |
| 3h | 14,4 | 22,3 | 35,4% |
| 17h | 12,8 | 13,1 | 2,1% |

Com o corte em 15 ou em 60 min, as 2h dariam 23,7 ou 21,5.

Limite: ônibus parado com o GPS pulando mais de 20 m escapa da regra. O `64421`, da `576C-10`, ficou entre 2.943 e 2.973 m do traçado da 1h às 4h, e por isso a linha aparece com 0 km/h à 1h e às 2h no gráfico. Quantos casos assim há na cidade não foi medido.

## Onde estavam os 707 parados das 2h41

Cada ônibus entra na primeira categoria em que couber:

| Lugar | Ônibus |
|---|---|
| Até 300 m de uma garagem com o número achado no mapa | 44 |
| Até 250 m de um terminal | 130 |
| Até 400 m de uma garagem localizada só pela rua | 151 |
| Na ponta da linha (500 m, ou 10% nas curtas) | 299 |
| Nenhum desses | 83 |

São 624 de 707, 88%. Dos 83 que sobram, 22 estão a 415 m do ponto achado pra garagem da MobiBrasil na Av. Eng. George Corbisier, 10 na Av. do Cursino, a mesma avenida da garagem da Via Sudeste, e 10 num grupo encostado no Terminal Santo Amaro. Só 15 estavam sozinhos no lugar.

Fontes:

- Garagens: tabela do ICCT com 46 endereços, https://theicct.org/wp-content/uploads/2026/04/B-Table-of-depots-with-addresses.pdf. Não achei lista oficial da SPTrans.
- Terminais: camada `geoportal:terminal_onibus` do GeoSampa, 50 pontos.
- Posição dos endereços: Nominatim, do OpenStreetMap. Seis não foram achados, e a maioria só pela rua, então a distância até essas garagens é aproximada.

A API não diz se havia motorista, nem por que o ônibus estava parado.
