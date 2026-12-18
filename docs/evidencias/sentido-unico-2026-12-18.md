# Evidência: linhas com um sentido só no GTFS, 2026-12-18

Base: as 1.700.011 leituras da coleta `amostra-2026-12-18` (2 h, banco `peabiru`) e os traçados de `data/reference/`, gerados do GTFS de 2026-12-17. As leituras foram projetadas pra EPSG:31983 e medidas contra o traçado da própria linha-sentido. Os números vêm de scripts de exploração, que não foram versionados. As leituras das linhas `EVEN-10`, `PAE2-10` e `TREI-10`, fora do GTFS, não entram.

## A API já entrega a posição em cima do traçado

- 99,98% das leituras estão a até 1 cm do traçado.
- 68 leituras passam de 50 m, em 12 veículos e 3 linhas: `719R-10` (57), `771P-10` (10) e `8194-10` (1).

A leitura, então, não serve como GPS bruto: o encaixe no traçado já vem pronto da SPTrans.

## Sentido 2 sem traçado próprio

- 212 linhas da amostra têm só o `direction_id` 0 no GTFS e aparecem na API com sentido 2. Em 200, o começo e o fim do traçado ficam a menos de 100 m um do outro.
- O sentido 2 dessas linhas soma 95.475 leituras, 5,6% da amostra. Todas, menos 0,01%, estão a até 50 m do traçado único.

`amostra-2026-12-18.md` conta 211 linhas sem comparação e 189 circulares. A diferença das circulares vem do critério de distância. A da contagem total (211 e 212) não foi investigada.

## Movimentos que avançam no traçado

Pares de leituras seguidas do mesmo veículo na mesma linha-sentido, com menos de 120 s entre elas e deslocamento de 30 a 1.500 m.

| Grupo | Sentido 1 | Sentido 2 |
|---|---|---|
| Linhas com dois sentidos no GTFS | 97,4% | 96,4% |
| Circulares, traçado inteiro | 93,5% | 71,4% |
| Não circulares de um sentido só, traçado inteiro | 94,0% | 63,8% |
| Linhas de um sentido só, traçado cortado (metade de teste) | 96,9% | 96,7% |

## Teste do corte

Os veículos foram divididos em duas metades. Na primeira, o ponto de corte de cada linha foi o que deixou mais leituras a menos de 20 m do trecho certo, no pior dos dois sentidos, procurando de 5% a 95% do traçado em passos de 2,5%. A segunda metade serviu de teste.

- 158 das 212 linhas tinham leituras suficientes (20 em cada sentido na primeira metade, e alguma na segunda). As outras 54 ficaram sem teste.
- 150 das 158 tiveram acerto de pelo menos 95% no ajuste. A pior, `5110-21`, teve 0%.
- O ponto de corte ficou em média em 50% do traçado, de 28% a 73%.
- No teste, 99,3% das leituras do sentido 1 e 99,0% das do sentido 2 ficaram a menos de 20 m do trecho certo.
