# Evidência: previsão × chegada no BigQuery, 2026-12-20

Coleta `teste-previsoes-2026-12-18` (10 minutos, banco local `peabiru_teste_prev`, lido sem alterar), com as 10 linhas da primeira escolha de previsão, anteriores à emenda do ADR 0007. Prova que a conta funciona. Dez minutos não medem a qualidade da previsão.

```
MONGO_URI=mongodb://localhost:27017/peabiru_teste_prev uv run peabiru export teste-previsoes-2026-12-18 data/export
uv run peabiru silver data/export/teste-previsoes-2026-12-18
uv run --env-file .env peabiru load data/silver/teste-previsoes-2026-12-18
GOLD_DATASET=peabiru_teste_previsoes_2026_12_18 uv run --env-file .env dbt build --project-dir dbt
uv run pytest -m bigquery tests/gold/test_bigquery_predictions.py
```

## Resultado

- Silver aprovada: 155.498 leituras válidas, 12.121 viagens e 18.070 previsões, todas com o ponto encontrado.
- Carga: estimados 40.378.902 bytes, medidos 40.294.446.
- O BigQuery bate com uma conta independente em pandas: mesmo motivo, passagem e faixa em todas as 18.070 previsões, e as 44 linhas de `prediction_accuracy` iguais.
- Na amostra, que não tem previsões, as duas tabelas saem vazias.

| Situação | Previsões |
|---|---|
| Com passagem | 1.161 |
| Chegada prevista depois do fim da coleta | 16.144 |
| Veículo que não passou | 765 |
| Ponto não encontrado ou visitado duas vezes | 0 |

## Regras escolhidas na construção

- O motivo que vale primeiro: ponto não encontrado, ponto visitado duas vezes, depois do fim da coleta, veículo que não passou.
- A chegada é a primeira passagem do veículo no ponto a partir da consulta. Passagem repetida não conta.
- O fim da coleta é a última leitura carregada.
- As faixas de antecedência incluem o limite de cima: exatamente 5 minutos cai em "até 5".

## O que apareceu

- Dos 765 "não passou", 542 tinham chegada prevista nos 2 minutos finais e 186 entre 2 e 5 minutos. O mais provável é atraso, com o ônibus passando depois da última leitura. Fica a decidir uma margem.
- A API dá a chegada em minuto cheio: as 18.070 têm segundo zero. O erro mediano ficou perto de +40 s na maioria das linhas, e parte disso pode ser o arredondamento.

## Espaço

A carga e o gold desta coleta gravaram cerca de 83 MB. `route_directions` e `stops`, com geografia, pesam 31 MB, porque a coleta tem todas as linhas. Em 2026-12-20, já depois de ligada, a `TABLE_STORAGE` listava 165 tabelas, 138 delas apagadas (temporárias do dbt e tabelas refeitas), somando 45,7 MB. O histórico ainda pode estar incompleto.
