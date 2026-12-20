# Tarefas: silver

Plano: `docs/planos/plano-silver.md`. Spec: `docs/spec/SPEC-silver.md`. Marque `[x]` ao concluir.

Verificação padrão de toda tarefa: `uv run pytest -m "not integration"` e `uv run pre-commit run -a`. Regra de domínio entra por TDD.

## Fase 1: movimento na rota

### - [x] S1: Preparo do export (M)

Lê o export de uma coleta e grava as leituras em Parquet, projetadas e divididas em partes por veículo.

- [x] `readings.jsonl.gz` é lido em lotes, sem carregar o arquivo inteiro. As partes somam exatamente as leituras do `manifest.json` do export, e todas as leituras de um veículo caem na mesma parte.
- [x] As colunas são as do contrato do plano, com `x` e `y` em EPSG:31983 e o sentido da API convertido pra `direction_id`.
- [x] O comando para com mensagem clara se o GTFS de `data/reference/manifest.json` não for o do dia da coleta, ou se um arquivo do export não bater com o sha256 do manifesto.
- [x] `settings.py` tem todos os limites do spec, com os mesmos nomes.
- [x] A referência local foi regenerada com `uv run peabiru reference gtfs data/raw/gtfs/2026-12-18.zip`, e a amostra foi exportada pra `data/export/` (só leitura no Mongo).

Arquivos: `src/peabiru/silver/__init__.py`, `src/peabiru/silver/settings.py`, `src/peabiru/silver/stage.py`, `tests/silver/__init__.py`, `tests/silver/test_stage.py`. Depende de: nada.

### - [x] S2: Ponto de corte (M)

Corta em ida e volta os traçados de linha com um sentido só (ADR 0017).

- [x] Numa circular de teste que volta pela mesma rua, o ponto de corte estimado fica no lugar conhecido.
- [x] As duas metades somam o comprimento do original, e cada ponto de parada cai em uma delas, com a distância na rota contada do início da metade.
- [x] Linha abaixo de `SPLIT_MIN_READINGS` ou de `SPLIT_MIN_FIT` sai marcada como excluída, com o motivo.
- [x] Linha com dois sentidos no GTFS passa sem mudança.

Arquivos: `src/peabiru/silver/split.py`, `tests/silver/test_split.py`. Depende de: S1.

### - [x] S3: Distância na rota (M)

Projeta cada leitura no traçado da linha-sentido, com janela à frente da posição anterior do mesmo veículo (ADR 0012).

- [x] Em traçado que passa duas vezes pela mesma rua, um ônibus que avança recebe distâncias que avançam, na ida e na volta.
- [x] A janela recomeça depois de buraco maior que `TRIP_MAX_GAP_S`, de salto e de troca de linha ou sentido.
- [x] Com Hypothesis: a distância fica sempre entre zero e o comprimento do traçado, e a ordem de entrada não muda o resultado.
- [x] Sobre as leituras da amostra, os movimentos que avançam ficam em pelo menos 95% em cada sentido, nas linhas normais e nas cortadas. O relatório da tarefa traz os números.

Arquivos: `pyproject.toml`, `uv.lock`, `src/peabiru/silver/progress.py`, `tests/silver/test_progress.py`. Depende de: S2.

### - [x] S4: Saltos e viagens (M)

- [x] Salto que volta na leitura seguinte marca só a leitura do meio pra quarentena, e a viagem continua. Salto que fica abre viagem nova. Os dois entram na tabela de saltos, com distância, velocidade aparente e o que foi feito.
- [x] Viagem nova também em troca de linha ou sentido, em buraco maior que `TRIP_MAX_GAP_S` e em recuo maior que `TRIP_MAX_BACKWARD_M`.
- [x] Dentro de uma viagem, o tempo sempre cresce e nenhum recuo passa do limite (Hypothesis).
- [x] Cada viagem traz início, fim, trecho coberto, número de leituras e se cobriu o traçado inteiro.
- [x] O relatório da tarefa diz quantos veículos alternam entre duas linhas a cada leitura, como o `3117`.

Arquivos: `src/peabiru/silver/trips.py`, `tests/silver/test_trips.py`. Depende de: S3.

### Checkpoint 1

- [x] Sobre a amostra real, os números de saltos e de avanço batem com os do plano ou a diferença está explicada.
- [x] Revisão com o Romualdo antes de seguir, com 3 ou 4 viagens reais desenhadas num gráfico de distância por tempo.

## Fase 2: contexto geográfico e previsões

### - [x] S5: Trechos em corredor (M)

- [x] Usa só corredor em operação e de origem SPTrans.
- [x] Linha que só cruza o corredor não recebe trecho. Linha que acompanha por pelo menos `CORRIDOR_MIN_OVERLAP_M`, a até `CORRIDOR_MAX_DISTANCE_M`, recebe, aceitando falhas de até `CORRIDOR_MAX_GAP_M`.
- [x] Com as camadas reais, a `6450-10` fica perto de 96% em corredor e a `172R-10` em 0%.

Arquivos: `src/peabiru/silver/corridors.py`, `tests/silver/test_corridors.py`. Depende de: S2.

### - [x] S6: Distrito e fora do município (S)

- [x] Toda leitura dentro do município recebe um distrito só, e a subprefeitura dele pelo código.
- [x] Leitura fora do município, a até `OUTSIDE_CITY_M`, segue válida e sem distrito. Além disso, vai pra quarentena.
- [x] Leitura em cima da divisa entre distritos recebe sempre o mesmo.

Arquivos: `src/peabiru/silver/districts.py`, `tests/silver/test_districts.py`. Depende de: S1.

### - [x] S7: Previsões (S)

- [x] As previsões do export saem tipadas, com linha, sentido convertido, veículo, ponto de parada, momento da consulta e chegada prevista.
- [x] O ponto de parada casa com o GTFS. O que não casa fica com `stop_id` nulo e é contado.
- [x] Coleta sem previsões gera o arquivo vazio, com as mesmas colunas.
- [x] A taxa de casamento foi medida nas previsões reais do banco `peabiru_teste_prev` e registrada no relatório da tarefa.

Arquivos: `src/peabiru/silver/predictions.py`, `tests/silver/test_predictions.py`. Depende de: S2.

## Fase 3: montagem e prova

### - [x] S8: Comando, quarentena e relatório de qualidade (M)

- [x] `peabiru silver <dir do export>` grava todas as saídas do spec em `data/silver/<run_id>/`. Uma falha no meio não deixa uma pasta que pareça completa.
- [x] Toda leitura do export está em `readings.parquet` ou em `quarantine.parquet`, nunca nas duas. Cada uma em quarentena tem um motivo só, na ordem do spec.
- [x] Taxa acima do limite grava o relatório e sai com erro. O relatório traz totais, taxas, limites, linhas excluídas e leituras fora do município.
- [x] Rodar duas vezes dá arquivos idênticos, e mudar o número de partes não muda o conteúdo.
- [x] Os GeoParquet abrem no GeoPandas e no DuckDB `spatial`.
- [x] Um teste vai do export pequeno, de leituras reais, até as saídas.

Arquivos: `src/peabiru/silver/build.py`, `src/peabiru/silver/quality.py`, `src/peabiru/cli.py`, `tests/silver/test_build.py`, `tests/silver/test_quality.py`, `tests/fixtures/export_mini/`. Depende de: S2 a S7.

### - [x] S9: Amostra real e evidência (S)

- [x] `peabiru silver data/export/amostra-2026-12-18` termina com código 0, e os números do plano foram comparados um a um.
- [x] Tempo e pico de memória medidos, com a projeção pras 24 h. Se a projeção não couber na máquina, isso vira pendência antes da coleta oficial.
- [x] Números e comandos em `docs/evidencias/silver-<data>.md`.

Arquivos: `docs/evidencias/silver-<data>.md`. Depende de: S8.

## Fase 4: emenda de 2026-12-20

### - [ ] S10: Sentido errado na API (M)

Regra no passo 3b do `SPEC-silver` e no ADR 0018. Investigação e scripts em `docs/evidencias/sentido-errado-2026-12-20.md`.

- [ ] Unit tests com trechos pequenos de resposta conhecida: sentido errado que termina no terminal, que começa nele, trecho inteiro, retorno no meio da linha, ida e volta na mesma rua, manobra no terminal, ônibus parado, recuo curto, menos de 4 leituras, avanço abaixo de 1.500 m, velocidade acima de 60 km/h, troca legítima de sentido, linha cortada e linha sem o outro sentido.
- [ ] `direction_id` é o sentido corrigido e `reported_direction_id` guarda o da API, em readings e quarantine. `trips.parquet` diz se a viagem foi corrigida, e o relatório de qualidade conta leituras, veículos e trechos corrigidos.
- [ ] Leitura trocada longe do traçado certo vai pra quarentena como `off_route`.
- [ ] Na amostra inteira, os números batem com a investigação refeita a 1.500 m, e a diferença está explicada.
- [ ] Rodar duas vezes e mudar o número de partes dá o mesmo resultado. Tempo e memória medidos.

Arquivos: `src/peabiru/silver/`, `src/peabiru/config.py` se as variáveis forem configuráveis, `tests/silver/`, `tests/fixtures/` se precisar. Depende de: S9.

### Checkpoint final

- [x] Todos os critérios de sucesso do `SPEC-silver` marcados.
- [x] Revisão com o Romualdo.
