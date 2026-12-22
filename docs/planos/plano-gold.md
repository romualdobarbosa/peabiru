# Plano: gold

Spec: `docs/spec/SPEC-gold.md`. Tarefas: `docs/planos/tarefas-gold.md`.

## Visão geral

Três peças: um comando que carrega a silver no BigQuery, um projeto dbt que calcula os indicadores lá dentro, e um comando que traz o resultado de volta. O maior risco é o sandbox não aceitar a carga da máquina local, então isso é testado primeiro, com um arquivo pequeno. O critério de aceite é o BigQuery dar os mesmos números que uma conta separada em DuckDB.

## Grafo de dependências

```
G1 prova do sandbox (precisa do Romualdo)      G2 conta de conferência em DuckDB
 └── G3 carga (peabiru load)                    │
      └── G4 projeto dbt e velocidade ──────────┤
           ├── G5 passagem, intervalo e espera ─┘
           │    └── G6 previsão × chegada
           └── G7 replay e tabelas do mapa
G8 exportação (peabiru export-gold)            (depende de G5 a G7)
G9 amostra inteira, evidência e projeção       (depende de G8)
```

## Contrato da carga

Um dataset por coleta, `peabiru_<run_id>`, com `_` no lugar de `-`. Mudar uma coluna é decisão do orquestrador.

| Tabela | Colunas |
|---|---|
| `src_readings` | `trip_key`, `captured_at`, `distance_along_m`, `corridor_id`, `lon`, `lat` (só leituras com viagem) |
| `src_trips` | `trip_key`, `vehicle_id`, `route_id`, `direction_id`, `started_at`, `ended_at`, `is_complete`, `start_reason` |
| `src_stops` | `route_id`, `direction_id`, `stop_sequence`, `stop_id`, `stop_name`, `distance_along_m`, `geography` |
| `src_route_directions` | `route_id`, `direction_id`, `length_m`, `is_split`, `headsign`, `shape_lons`, `shape_lats`, `shape_distances_m`, `geography` |
| `src_scheduled_headways` | `route_id`, `direction_id`, `hour`, `headway_secs` |
| `src_corridors` | `corridor_id`, `name`, `geography` |
| `src_predictions` | `vehicle_id`, `route_id`, `direction_id`, `stop_id`, `queried_at`, `arrival_at` |

Em `src_route_directions`, `shape_lons`, `shape_lats` e `shape_distances_m` são arrays de `FLOAT64` (modo `REPEATED`), do mesmo tamanho e na ordem dos vértices da silver. A distância é medida no CRS da silver, em metros, na mesma escala da `distance_along_m` das leituras: começa em 0 e termina em `length_m`, também em cada metade de linha cortada. O `headsign` vem de `route_directions.parquet`, da referência. Na volta das linhas cortadas, que o GTFS não tem, ele sai do nome da linha (`route_long_name`), pela regra do `SPEC-gold.md`, ou fica nulo. Uma referência gerada antes dessa coluna é recusada, com o comando a rodar. Colunas acrescentadas em 2026-12-22 pro `replay-web`.

Em `src_corridors`, `geography` é um MultiLineString em WGS 84 com todos os trechos em operação do corredor, sem simplificar. São os mesmos corredores que a silver usa no `corridor_id`. Coluna acrescentada em 2026-12-22 pro `replay-web`.

## Decisões deste plano

- **`trip_key` inteiro.** O `trip_id` tem 49 caracteres e se repete em cada leitura. O número sai da ordem dos `trip_id` da coleta inteira, antes de filtrar as linhas, então é o mesmo em qualquer carga.
- **Linha, sentido e veículo só em `src_trips`.** Pelo mesmo motivo: repetir em cada leitura gastaria os 10 GiB à toa.
- **`src_scheduled_headways` já resolvido.** A carga troca a faixa pela hora e repete o planejado da volta inteira nas duas metades das linhas cortadas. O dbt só faz um join simples.
- **Movimento é `ephemeral`.** Entra nas tabelas que o usam, sem ocupar espaço.
- **Conferência por fora.** A conta em DuckDB fica em `tests/gold/`, escrita a partir do spec e não traduzida do dbt. Um erro de interpretação aparece como diferença.
- **Região `US`**, a padrão do sandbox. Os dados são públicos e o volume é pequeno.
- **Arquivos por tema no dbt:** `staging/`, `speed/`, `waiting/`, `predictions/` e `replay/`. Cada tarefa mexe na sua pasta.

## Números de conferência

Da amostra de 2 h inteira, em `docs/evidencias/gold-exploracao-2026-12-20.md`.

| Medida | Valor na exploração |
|---|---|
| Velocidade da rede com a regra final | 13,16 km/h |
| Movimentos acima de 120 km/h retirados | 1.192 pra frente; 1.213 com os recuos, que a regra final também tira |
| Passagens, e as repetidas | 491.704 e 3.387 |
| Espera média e planejada | 13,1 e 9,2 min |

A espera pode mudar um pouco, porque a exploração não tirou os intervalos que atravessam horas sem operação.

## Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| O sandbox recusar a carga local ou o `create table` do dbt | Alto: muda o ADR 0009 ou a regra de custo zero | G1 testa os dois antes de qualquer outra coisa. Se falhar, parar e conversar |
| Gastar os 10 GiB no desenvolvimento | Alto: apagar não devolve | 10 linhas no dia a dia, `LOAD_MAX_GB`, e o consumo anotado a cada carga |
| Estimativa de tamanho errada | Médio: as 24 h podem não caber | G3 mede com as 10 linhas, G9 com a amostra inteira, e projeta |
| Tabelas apagadas em 60 dias | Baixo | Tudo recriável, e o G8 exporta |
| O dbt puxar versões que quebram o resto: numa cópia do projeto, ele baixou o `protobuf` de 7 pra 6 e o `python-dateutil` | Baixo | O G1 roda a suíte inteira depois do `uv add`, com atenção à telemetria do coletor, que usa o `protobuf` |

## Paralelização

O G2 não depende da nuvem e começa junto com o G1, inclusive antes de o projeto no GCP existir. Depois do G4, o G5 e o G7 correm em paralelo, cada um na sua pasta do dbt. G3 e G8 mexem em `cli.py`, então não rodam juntos. Na dúvida, vale a regra de `orquestracao.md`.
