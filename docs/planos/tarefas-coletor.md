# Tarefas: coletor

Plano: `docs/planos/plano-coletor.md`. Marque `[x]` ao concluir.

Verificação padrão de toda tarefa: `uv run pytest -m "not integration"`, `uv run pre-commit run -a` e, quando a tarefa tiver testes de integração, `docker compose up -d mongo redis && uv run pytest -m integration`.

## Fase 1: caminho mínimo

### - [x] C1: Esqueleto do pacote, config e CLI (S)

Cria `src/peabiru/` como pacote instalável, a config lida do ambiente e o comando `peabiru` com subcomandos vazios.

- [x] `uv run peabiru --help` lista `collect`, `near`, `export` e `rebuild-bronze`.
- [x] A config lê `SPTRANS_TOKEN`, `POLL_INTERVAL_S`, `MONGO_URI`, `REDIS_URL`, `PREDICTION_ROUTES` e `STOPPED_AFTER_S` do `.env`, com valores padrão onde o spec define.
- [x] O `repr` da config não mostra o token (teste).

Arquivos: `pyproject.toml`, `src/peabiru/__init__.py`, `src/peabiru/cli.py`, `src/peabiru/config.py`, `tests/test_config.py`. Depende de: nada.

### - [x] C2: Cliente da API Olho Vivo (M)

Login, manutenção da sessão por cookie e `GET /Posicao`, com retry e backoff.

- [x] Login `false` ou 401 em qualquer chamada dispara novo login com backoff exponencial e limite de tentativas.
- [x] 429, 5xx e timeout são repetidos com backoff. Erro definitivo sobe como exceção tipada.
- [x] Testes com `httpx.MockTransport` cobrem: sucesso, login `false`, 401 no meio da sessão, timeout e JSON quebrado.

Arquivos: `src/peabiru/collector/api.py`, `tests/collector/test_api.py`, `tests/fixtures/posicao_sintetico.json`. Depende de: C1.

### - [x] C3: Modelos do snapshot e explosão em leituras (S)

Modelos pydantic da resposta de `/Posicao` e uma função pura que transforma um snapshot em leituras com metadados de linhagem.

- [x] Uma leitura por veículo, com `vehicle_id`, `route` (`lt-tl`), `direction`, `captured_at` (UTC), ponto GeoJSON e linhagem (id da coleta, `hr`, id do snapshot, recebimento, versão do schema).
- [x] Veículo com campo inválido vira falha de schema com motivo e não derruba os outros.
- [x] Função que decide se o snapshot mudou em relação ao último gravado (pelo `hr` na entrega original, pelo conteúdo desde 2026-12-18, ADR 0006).

Arquivos: `src/peabiru/collector/models.py`, `src/peabiru/collector/explode.py`, `tests/collector/test_explode.py`. Depende de: C1.

### - [x] C4: Raw e bronze no Mongo (M)

Gravação do raw (só inserção) e do bronze (upsert pela chave natural), com índices e detecção de conflito.

- [x] Índices criados na subida: único em `raw_snapshots.hr` por coleta (removido em 2026-12-18, ADR 0006), único em `readings.(vehicle_id, captured_at)` e `2dsphere` em `readings`.
- [x] Gravar o mesmo snapshot duas vezes não muda nada (teste de integração).
- [x] Mesma chave com conteúdo diferente mantém o primeiro valor e devolve o conflito para contagem.

Arquivos: `compose.yaml`, `src/peabiru/collector/store.py`, `tests/collector/test_store.py`, `tests/conftest.py`. Depende de: C3.

### - [x] C5: Loop de coleta (M)

`peabiru collect` junta cliente, explosão e armazenamento num loop com intervalo, duração e encerramento limpo.

- [x] Contra uma API simulada com `hr` avançando, uma coleta de 1 min grava só os snapshots com conteúdo novo no raw e as leituras no bronze.
- [x] SIGTERM ou fim do `--duration` encerra depois de terminar o ciclo corrente. Reiniciar com o mesmo `--run-id` continua sem duplicar.
- [x] Mongo fora do ar durante o ciclo gera erro registrado e nova tentativa, sem derrubar o processo.

Arquivos: `src/peabiru/collector/loop.py`, `src/peabiru/cli.py`, `tests/collector/fake_api.py`, `tests/collector/test_loop.py`. Depende de: C2, C4.

### Checkpoint 1

- [x] Coleta de ponta a ponta contra a API simulada, com raw e bronze corretos.
- [x] Todos os testes passando.
- [x] Revisão com o Romualdo antes de seguir.

## Fase 2: capacidades (dependem só da C5; qualquer ordem)

### - [x] C6: Redis e `peabiru near` (M)

- [x] Cada ciclo faz GEOADD da última posição de cada veículo e guarda o horário da última mudança de posição.
- [x] `peabiru near <lat> <lon> <raio_m>` lista veículo, linha e distância via GEOSEARCH.
- [x] Contagem de ativos e de parados há mais de `STOPPED_AFTER_S` testada contra Redis real.

Arquivos: `src/peabiru/collector/live.py`, `src/peabiru/cli.py`, `tests/collector/test_live.py`. Depende de: C5.

### - [x] C7: Métricas OTel e OTel Collector local (M)

- [x] As métricas da tabela do spec (incluindo `reading_conflicts_total`) são emitidas por OTLP.
- [x] `compose.yaml` sobe um OTel Collector que imprime as métricas recebidas. Uma coleta curta mostra todas elas.
- [x] Testes de unidade com leitor de métricas em memória conferem cadência, atraso de captura e contadores de erro.

Arquivos: `src/peabiru/collector/telemetry.py`, `docker/otel-collector.yaml`, `compose.yaml`, `tests/collector/test_telemetry.py`. Depende de: C5.

### - [x] C8: Previsões (M)

- [x] A cada 60 s, `/Previsao/Linha` para cada linha em `PREDICTION_ROUTES` vai pro `raw_predictions`.
- [x] O bronze `predictions` tem uma previsão por veículo, ponto de parada e momento da consulta, com upsert idempotente.
- [x] Lista vazia na config desliga as previsões sem erro.

Arquivos: `src/peabiru/collector/predictions.py`, `src/peabiru/collector/loop.py`, `tests/collector/test_predictions.py`, `tests/fixtures/previsao_sintetico.json`. Depende de: C5.

### - [x] C9: GTFS do dia (S)

- [x] Ao iniciar uma coleta, confere se `data/raw/gtfs/<data>.zip` existe e é um GTFS legível (zip com os arquivos obrigatórios). O download é manual, antes da coleta (ADR 0011, emenda de 2026-12-17).
- [x] Zip ausente ou inválido gera aviso registrado (log e métrica ou campo no resultado) e não impede a coleta.

Arquivos: `src/peabiru/collector/gtfs.py`, `tests/collector/test_gtfs.py`. Depende de: C5.

### - [x] C10: `rebuild-bronze` (S)

- [x] Apaga e refaz o bronze de uma coleta só a partir do raw, com o mesmo código usado na coleta.
- [x] Rodar duas vezes produz coleções idênticas às gravadas durante a coleta (teste de integração).

Arquivos: `src/peabiru/collector/rebuild.py`, `src/peabiru/cli.py`, `tests/collector/test_rebuild.py`. Depende de: C5.

### - [x] C11: Export (M)

- [x] `peabiru export <run_id> <destino>` gera JSONL comprimido de raw e bronze mais o GTFS, num diretório local. `gs://` fica pra quando existir o bucket (módulo `infra-gcp`).
- [x] Reimportar o export reproduz as contagens de cada coleção (teste de integração).
- [x] Um manifesto no export registra contagens, intervalo de horários e checksum de cada arquivo.

Arquivos: `src/peabiru/collector/export.py`, `src/peabiru/cli.py`, `tests/collector/test_export.py`. Depende de: C10.

### - [x] C12: Teste de vazamento do token (XS)

- [x] Depois de uma coleta simulada, o valor do token não aparece em logs capturados, métricas, documentos do Mongo, export nem `tests/fixtures/`.

Arquivos: `tests/collector/test_token_leak.py`. Depende de: C5 (ampliar conforme C7, C8 e C11 entram).

### Checkpoint 2

- [x] Todos os critérios do spec verificáveis com API simulada passam.
- [ ] Revisão com o Romualdo antes de seguir.

## Fase 3: API real e amostra

### - [x] C13: Fixture real e checagem contra a API (S)

- [x] Uma resposta real de `/Posicao` e uma de `/Previsao/Linha` gravadas em `tests/fixtures/`, sem token.
- [x] Os modelos validam a resposta real. Divergências corrigidas e testadas.
- [x] Fixtures sintéticas removidas ou mantidas só onde simulam erro.

Arquivos: `tests/fixtures/`, `src/peabiru/collector/models.py`. Depende de: login da API, C3, C8.

### - [ ] C14: Docker e coleta de amostra de 2 h (M)

- [ ] Imagem do coletor e serviço no `compose.yaml`, com `restart: on-failure`. O `unless-stopped` da versão original reiniciaria também a coleta que terminou bem (saída 0). Com `--resume`, quem cai no meio volta e termina a mesma coleta.
- [ ] `docker compose up collector` (comando completo no spec, em "Coleta pelo Docker") faz uma coleta de 2 h que termina sozinha e passa em todos os critérios do spec.
- [ ] Números da amostra registrados em `docs/evidencias/` com a origem: cadência medida, veículos por snapshot, volume do Mongo por hora, duração da sessão e taxa de conflitos.

Arquivos: `docker/collector.Dockerfile`, `.dockerignore`, `compose.yaml`, `src/peabiru/cli.py`, `src/peabiru/collector/loop.py`, `docs/evidencias/amostra-<data>.md`. Depende de: C6 a C13.

### Checkpoint final

- [ ] Todos os critérios de sucesso do `SPEC-coletor` marcados.
- [ ] Pendências de medição atualizadas em `docs/pendencias.md` (cadência, sessão).
