# Evidência: camadas de referência, 2026-12-17

Contagens reais das camadas de referência, com a data do download e o comando que gerou cada número. A saída foi gravada num diretório temporário fora do repositório, nada em `data/` nem no git.

## GeoSampa

Download em 2026-12-17, pelo WFS `https://wfs.geosampa.prefeitura.sp.gov.br/geoserver/geoportal/wfs`, licença CC BY-SA 4.0.

Comando:

```
uv run peabiru reference geosampa --out-dir <diretório temporário>
```

Saída do comando, com as checagens do R5 ligadas (código de saída 0, nenhuma checagem falhou):

```
Wrote 45 corridors, 32 subprefectures, 96 districts and the city boundary to <diretório temporário>.
```

| Arquivo | Camada do WFS | Feições | CRS |
|---|---|---|---|
| `corridors.parquet` | `corredor_onibus` | 45 | EPSG:31983 |
| `subprefectures.parquet` | `subprefeitura` | 32 | EPSG:31983 |
| `districts.parquet` | `distrito_municipal` | 96 | EPSG:31983 |
| `city_boundary.parquet` | dissolução de `subprefeitura` | 1 | EPSG:31983 |

As contagens vêm do `feature_count` do `manifest.json` gravado pelo comando e foram conferidas lendo cada arquivo com `geopandas.read_parquet`.

### Distrito em exatamente uma subprefeitura

Medido sobre os arquivos do download acima, cruzando cada distrito com cada subprefeitura (`shapely.intersection`, área em EPSG:31983):

- Todo distrito tem pelo menos 99,997% da área numa só subprefeitura. A segunda maior fatia de qualquer distrito é 0,003% da área dele.
- A subprefeitura que contém o distrito é sempre a apontada pelo código `cd_identificador_subprefeitura` do distrito (96 de 96).
- A chave entre as camadas é `cd_identificador_subprefeitura` (inteiro, presente nas duas). O `cd_subprefeitura` da camada de subprefeituras é outro código (texto, ex.: `"02"`) e não existe na camada de distritos.

Por isso a checagem considera um distrito dentro de uma subprefeitura quando pelo menos 99% da área dele está lá (`DISTRICT_MIN_SHARE` em `src/peabiru/reference/validate.py`).

### Limite do município

A união direta das 32 subprefeituras deu um Polygon de 1.522,53 km² com 234 buracos. Todos são frestas entre subprefeituras vizinhas, que não compartilham a borda exatamente:

- Área somada dos buracos: 9,0 m². O maior tem 4,8 m².
- Largura do buraco mais largo (diâmetro do maior círculo inscrito): 0,51 m.

O município de São Paulo não tem enclave, então o limite esperado é um polígono sem buracos. O `city_boundary` agora preenche todo buraco mais estreito que `BOUNDARY_GAP_MAX_WIDTH_M` (2 m, em `src/peabiru/reference/geosampa.py`), e a checagem falha se sobrar algum buraco. Depois disso, o limite saiu Polygon, 1.522,53 km², 0 buracos. Sobre o arquivo gravado antes da correção, a checagem acusa `city boundary has 234 holes (largest 5 m²)`.

### Mesma entrada, mesmos arquivos

O comando rodou duas vezes no mesmo dia, em diretórios diferentes. `corridors.parquet`, `subprefectures.parquet` e `districts.parquet` saíram byte a byte iguais (`cmp`). O `city_boundary.parquet` não entra na comparação porque a primeira rodada foi antes do preenchimento das frestas. A garantia de arquivos idênticos para todos os arquivos dos dois comandos fica no teste `test_both_commands_twice_give_identical_files` (`tests/reference/test_validate.py`), sobre as fixtures.

## GTFS

Zip baixado em 2026-12-17 do site de desenvolvedores da SPTrans (exige login), salvo em `data/raw/gtfs/2026-12-17.zip` (14,2 MB, 10 arquivos).

Comando:

```
uv run peabiru reference gtfs data/raw/gtfs/2026-12-17.zip
```

Rodou em 2 min 50 s, código de saída 0 (nenhuma checagem falhou). Saída:

```
Wrote 2246 shapes and 2246 route directions to data/reference.
Wrote 98431 stops.
Wrote 40237 scheduled headways.
2 issues:
  stop 18987 (sequence 1) of route direction CPTM L12/0 is 4086.7 m from shape 17856, over the 50.0 m limit
  stop 18987 (sequence 13) of route direction CPTM L12/1 is 4086.7 m from shape 17857, over the 50.0 m limit
```

| Arquivo | Linhas | CRS |
|---|---|---|
| `shapes.parquet` | 2246 | EPSG:31983 |
| `route_directions.parquet` | 2246 | sem geometria |
| `stops.parquet` | 98431 | EPSG:31983 |
| `scheduled_headways.parquet` | 40237 | sem geometria |

As contagens vêm do `feature_count` do `manifest.json` gravado pelo comando. Comprimento dos traçados, lido do `shapes.parquet` com `geopandas.read_parquet`: mínimo 772,4 m, máximo 57.009,3 m (dentro do limite de 100 km da checagem).

As duas exceções são o mesmo ponto de parada da linha 12 da CPTM (trem, não ônibus), a 4,1 km do traçado nos dois sentidos.
