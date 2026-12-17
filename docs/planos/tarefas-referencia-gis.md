# Tarefas: referencia-gis

Plano: `docs/planos/plano-referencia-gis.md`. Marque `[x]` ao concluir.

Verificação padrão de toda tarefa: `uv run pytest -m "not integration"` e `uv run pre-commit run -a`.

## Fase 1: GTFS

### - [x] R1: Linhas-sentido e traçados (M)

Lê o zip do GTFS e grava `route_directions.parquet` e `shapes.parquet` em EPSG:31983, mais o manifesto.

- [x] Um LineString por traçado com comprimento em metros. Uma linha por linha-sentido com linha (`lt-tl`), sentido, traçado e destino.
- [x] `manifest.json` com fonte, data, licença, CRS e contagem de cada arquivo.
- [x] Testes com o mini GTFS conferem contagens, CRS e comprimentos conhecidos.

Arquivos: `src/peabiru/reference/gtfs.py`, `src/peabiru/reference/manifest.py`, `src/peabiru/cli.py`, `tests/reference/test_gtfs.py`, `tests/fixtures/gtfs_mini/`. Depende de: C1 (esqueleto e CLI).

### - [x] R2: Pontos de parada com distância na rota (M)

- [x] `stops.parquet` com cada ponto em cada linha-sentido, sequência e distância na rota.
- [x] A distância cresce em toda linha-sentido, inclusive na circular do mini GTFS.
- [x] Pontos a mais de `STOP_SNAP_MAX_M` do traçado são listados na saída do comando, não escondidos.

Arquivos: `src/peabiru/reference/stops.py`, `tests/reference/test_stops.py`. Depende de: R1.

### - [x] R3: Intervalo planejado (S)

- [x] `scheduled_headways.parquet` com linha-sentido, início e fim da faixa de horário e intervalo em segundos.
- [x] Linhas-sentido sem `frequencies` são listadas na saída.

Arquivos: `src/peabiru/reference/headways.py`, `tests/reference/test_headways.py`. Depende de: R1.

### Checkpoint 1

- [ ] `uv run peabiru reference gtfs <zip real>` roda sobre o GTFS de hoje e as exceções listadas fazem sentido.
- [ ] Revisão com o Romualdo.

## Fase 2: GeoSampa e validação

### - [x] R4: Camadas do GeoSampa e limite do município (M)

- [x] `peabiru reference geosampa` baixa `corredor_onibus`, `subprefeitura` e `distrito_municipal` pelo WFS e grava um GeoParquet por camada.
- [x] `city_boundary.parquet` sai da dissolução das subprefeituras.
- [x] Testes com GeoJSON pequeno no formato do WFS. Licença CC BY-SA 4.0 registrada no manifesto.

Arquivos: `src/peabiru/reference/geosampa.py`, `src/peabiru/cli.py`, `tests/reference/test_geosampa.py`, `tests/fixtures/geosampa_mini/`. Depende de: C1, R1 (manifesto).

### - [ ] R5: Validações do spec e idempotência (S)

- [x] Checagens rodam no fim de cada comando: 32 subprefeituras, 96 distritos, cada distrito em exatamente uma subprefeitura, traçados sem comprimento zerado nem acima de 100 km.
- [x] Rodar duas vezes com a mesma entrada produz arquivos idênticos (teste).
- [ ] Contagens reais registradas em `docs/evidencias/` com a data do download. (GeoSampa feito em 2026-12-17; falta o GTFS real)

Arquivos: `src/peabiru/reference/validate.py`, `tests/reference/test_validate.py`, `docs/evidencias/referencia-<data>.md`. Depende de: R2, R3, R4.

### Checkpoint final

- [ ] Todos os critérios de sucesso do `SPEC-referencia-gis` marcados.
- [ ] Arquivos lidos pelo GeoPandas e pelo DuckDB `spatial` sem erro.
