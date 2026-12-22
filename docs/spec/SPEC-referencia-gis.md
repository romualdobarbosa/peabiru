# Spec: referencia-gis, V1

Status: aprovado em 2026-12-17. Herda de `SPEC-projeto.md`.

## Objetivo

Preparar as camadas de referência que a silver cruza com as leituras: traçados, pontos de parada e intervalo planejado (GTFS da SPTrans), e corredores, subprefeituras e distritos (GeoSampa). Tudo em EPSG:31983, em GeoParquet, com a origem e a data de cada camada registradas.

## O que faz

1. **GTFS** (`peabiru reference gtfs <zip>`): lê um zip do GTFS (o da coleta ou o baixado pra desenvolvimento) e gera:
   - `shapes.parquet`: um LineString por traçado, em EPSG:31983, com o comprimento em metros.
   - `route_directions.parquet`: linha, sentido, traçado, nome do destino (`headsign`) e nome da linha (`route_long_name`, do `routes.txt`, como veio). É a chave pra casar com a API. O nome da linha é o que dá ao gold o destino da volta nas linhas cortadas.
   - `stops.parquet`: pontos de parada em EPSG:31983, com a sequência e a distância na rota de cada ponto em cada linha-sentido.
   - `scheduled_headways.parquet`: intervalo planejado por linha-sentido e faixa de horário (`frequencies.txt`).
2. **GeoSampa** (`peabiru reference geosampa`): baixa pelo WFS as camadas `corredor_onibus`, `subprefeitura` e `distrito_municipal`, em EPSG:31983, e grava um GeoParquet por camada.
3. **Limite do município**: dissolve as subprefeituras num polígono só (`city_boundary.parquet`), que a regra "fora do município" usa.
4. **Manifesto**: `data/reference/manifest.json` com fonte, URL, data do download, licença, CRS e contagem de feições de cada arquivo.

## Comandos

```
uv run peabiru reference gtfs data/raw/gtfs/2026-12-17.zip
uv run peabiru reference geosampa
ls data/reference/
```

## Critérios de sucesso

- [x] Todo arquivo de saída com geometria está em EPSG:31983 e é GeoParquet válido (lido pelo GeoPandas e pelo DuckDB `spatial`). As tabelas sem geometria (`route_directions`, `scheduled_headways`) são Parquet comum. Todo arquivo tem uma entrada no manifesto.
- [x] As contagens batem com a fonte: 32 subprefeituras e 96 distritos (contados no WFS em 2026-12-17); traçados e linhas-sentido iguais ao GTFS de entrada.
- [x] Todo distrito cai dentro de exatamente uma subprefeitura, pelo código e pela geometria.
- [x] A distância na rota dos pontos de parada cresce ao longo de cada linha-sentido, e todo ponto fica a menos de `MAX_STOP_DISTANCE_FROM_SHAPE_M` do seu traçado (as exceções são listadas, não escondidas).
- [x] Comprimento dos traçados plausível: nenhum zerado e nenhum maior que 100 km (as exceções são listadas).
- [x] Rodar duas vezes com a mesma entrada produz os mesmos arquivos.

## Testes

- Unidade com um mini GTFS em `tests/fixtures/gtfs_mini/` (duas linhas, uma circular) e GeoJSON pequeno no formato do WFS.
- A chamada ao WFS de verdade fica fora dos testes. A camada baixada é validada pelos critérios acima no próprio comando.

## Perguntas em aberto

- O GTFS tem linhas circulares em que o traçado volta sobre si mesmo. A distância na rota dos pontos precisa respeitar a sequência de `stop_times`, e não só a projeção mais próxima. Isso vai ser validado no mini GTFS.
