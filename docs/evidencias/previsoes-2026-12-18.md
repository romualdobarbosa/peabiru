# Evidência: teste das previsões, 2026-12-18

Coleta `teste-previsoes-2026-12-18`, banco `peabiru_teste_prev`, das 16:04 às 16:14, numa máquina local. Polling de 10 s e 10 linhas de previsão, a primeira escolha: `6450-10`, `917H-10`, `5105-10`, `2202-10`, `637A-10`, `675K-10`, `3459-10`, `4313-10`, `6000-10` e `8010-10`.

## Números

- 200 consultas a `/Previsao/Linha` (20 sentidos, 10 rodadas), todas respondidas e gravadas. O intervalo entre consultas do mesmo sentido ficou entre 59,5 e 60,5 s.
- 60 snapshots de `/Posicao`, um por ciclo, com mediana de 10,0 s entre eles e máximo de 12,1 s. As previsões não atrasaram as posições.
- 18.070 previsões. A antecedência vai de 0,4 a 132 min, com mediana de 29 min (medida nas 17.890 gravadas durante a coleta).
- 180 previsões, de 4 pontos da `3459-10`, vieram com o nome do ponto nulo e foram recusadas pelo schema durante a coleta. Depois da correção, `rebuild-bronze` gravou as 18.070, sem falha de schema. Os 4 pontos têm nome no GTFS.

## Nem todo ponto tem previsão

A API prevê só pra parte dos pontos de cada linha. Uma varredura única, às 16:15, consultou os dois sentidos de 52 linhas com pelo menos 11 ônibus em média:

- 20 linhas não tinham nenhum ponto com previsão.
- Nas 10 linhas com mais de metade do trajeto em corredor, em média 47% dos pontos tinham previsão.
- Nas 31 linhas com menos de 5% em corredor, a média foi de 6%.

As linhas da varredura foram escolhidas a dedo, por frota e região, então os percentuais não valem pra cidade toda.

## Lista final (ADR 0007)

Pontos com previsão em cada sentido, sobre o total de pontos da linha no GTFS. A `5105-10` vem da coleta de 10 min, as outras da varredura.

| Linha | Sentido 1 | Sentido 2 | Pontos no GTFS |
|---|---|---|---|
| `6450-10` | 23 | 23 | 65 |
| `172R-10` | 10 | 8 | 102 |
| `5105-10` | 6 | 6 | 16 |
| `2730-10` | 5 | 3 | 72 |
| `6200-10` | 9 | 6 | 62 |
| `5300-10` | 12 | 11 | 57 |
| `3459-10` | 76 | 78 | 182 |
| `4313-10` | 11 | 11 | 136 |
| `6000-10` | 41 | 34 | 96 |
| `576C-10` | 5 | 7 | 115 |
