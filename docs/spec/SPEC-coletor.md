# Spec: coletor, V1

Status: aprovado em 2026-12-17. Herda de `SPEC-projeto.md`.

## Objetivo

Capturar as posições de toda a frota durante uma coleta, sem perder snapshot e sem depender de alguém olhando. O coletor guarda no raw tudo o que a API mandou, deixa no bronze tudo o que a silver vai precisar, e emitir as métricas que provam como a coleta foi. Ele roda igual na máquina local (coletas de amostra) e na VM (coleta oficial de 24 h).

## O que faz

1. **Sessão**: autentica com `POST /Login/Autenticar?token=`. Se a API responder 401 ou o login voltar `false`, tenta de novo com backoff exponencial e conta a falha na métrica.
2. **Polling**: chama `GET /Posicao` a cada `POLL_INTERVAL_S` (padrão 15). Só grava quando o conteúdo de `l` (linhas e veículos) é diferente do último snapshot gravado na coleta. Mudança só no `hr` não conta, porque ele marca apenas o minuto (ADR 0006, emenda de 2026-12-18). Às vezes a API responde HTTP 200 com o corpo `null` (9 de 358 ciclos na coleta de 30 min de 2026-12-18). Em `/Posicao` isso é falha transitória e repete com o mesmo backoff de 429, 5xx e timeout. Outro formato errado não repete. Em `/Previsao/Linha` nada repete, pra não atrasar o próximo `/Posicao`.
3. **Raw e bronze** (ADR 0004):
   - Raw, imutável e só com inserção:
     - `raw_snapshots`: um documento por conteúdo novo, com o corpo da API intacto, `hr`, horário de recebimento, hash do conteúdo e id da coleta. O `_id` vem do id da coleta e do horário de recebimento em UTC, com milissegundos.
     - `raw_predictions`: a cada 60 s, a resposta de `/Previsao/Linha` pras linhas em `PREDICTION_ROUTES` (ADR 0007). Toda resposta é gravada, com `_id` pelo horário de recebimento.
     - GTFS: o zip do dia é baixado à mão logo antes da coleta (o site da SPTrans exige login) e fica em `data/raw/gtfs/<data>.zip`. Ao iniciar, o coletor confere se ele existe e, se faltar, registra um aviso e segue coletando (ADR 0011).
   - Bronze, derivado do raw na hora, com upsert pela chave natural:
     - `readings`: uma leitura por (`vehicle_id`, `captured_at`), com ponto GeoJSON e índice `2dsphere`.
     - `predictions`: uma previsão por (veículo, ponto de parada, momento da consulta). O momento da consulta é o horário de recebimento da resposta.
     - Metadados de linhagem em todo documento: id da coleta, id e `hr` do snapshot de origem, horário de recebimento e versão do schema.
     - Mesma chave com conteúdo diferente é um conflito de leitura: entra na métrica `reading_conflicts_total` e no log, e o primeiro valor é mantido.
   - `peabiru rebuild-bronze <run_id>` apaga e refaz o bronze de uma coleta só a partir do raw, usando o mesmo código da coleta.
4. **Validação de schema**: cada snapshot passa por modelos pydantic. Se falhar, o raw é gravado mesmo assim, a leitura problemática não entra no bronze e a falha é contada com o motivo.
5. **Redis** (ADR 0005): GEOADD da última posição de cada veículo e horário da última mudança de posição. Comando `peabiru near <lat> <lon> <radius_m>` via GEOSEARCH.
6. **Métricas** (OTLP pro OTel Collector):

   | Métrica | Tipo | O que mede |
   |---|---|---|
   | `api_request_duration_seconds` | histograma, por endpoint e status | latência da API |
   | `api_requests_total` | contador, por endpoint e status | volume e erros |
   | `api_login_total` | contador, por resultado | falha de login e de sessão |
   | `snapshot_refresh_seconds` | histograma | cadência real (tempo entre duas mudanças de conteúdo) |
   | `snapshot_unchanged_total` | contador | polls que vieram com o mesmo conteúdo |
   | `reading_capture_lag_seconds` | histograma | atraso entre `ta` e o recebimento |
   | `snapshot_vehicles` | gauge | veículos por snapshot |
   | `schema_errors_total` | contador, por motivo | falha de schema |
   | `reading_conflicts_total` | contador | mesma chave com conteúdo diferente |
   | `vehicles_active` / `vehicles_stopped` | gauge, lido do Redis | ônibus ativos e parados há mais de `STOPPED_AFTER_S` |

7. **Encerramento**: `--duration` (ex.: `24h`) ou SIGTERM terminam a coleta de forma limpa. Se o processo reinicia, retoma com o mesmo id de coleta, e as chaves únicas evitam duplicata. Com `--resume`, a duração conta a partir do primeiro snapshot da coleta, então uma queda no meio não estica o total, e uma coleta que já acabou não recomeça.
8. **Export**: `peabiru export <collection_run_id> <destino>` gera JSONL comprimido de cada coleção mais o GTFS, num diretório local ou `gs://`. É o que roda antes do destroy da VM.

## Comandos

```
docker compose up -d mongo redis otel-collector
uv run peabiru collect --duration 2h          # amostra local
uv run peabiru near -23.5505 -46.6333 500
uv run peabiru export <run_id> data/export/
uv run peabiru rebuild-bronze <run_id>
```

### Coleta pelo Docker

```
COLLECT_RUN_ID=amostra-2026-12-18 COLLECT_DURATION=2h POLL_INTERVAL_S=10 \
  docker compose up -d --build collector      # começa a coleta
docker compose logs -f --tail 50 collector    # acompanha
docker compose stop collector                 # para depois do ciclo corrente
```

O serviço `collector` fica no profile `collect`. Um `docker compose up` sem nome de serviço não sobe o coletor, só o comando acima, que também sobe Mongo, Redis e OTel Collector e espera os dois primeiros ficarem saudáveis.

| Variável | Padrão | O que define |
|---|---|---|
| `COLLECT_RUN_ID` | nenhum, obrigatória | id da coleta. Sem ela o container sai com erro antes de chamar a API e fica tentando de novo, até um `docker compose stop collector` |
| `COLLECT_DURATION` | `2h` | duração total, contada do primeiro snapshot da coleta |
| `POLL_INTERVAL_S` | `15` | segundos entre dois polls |
| `MONGO_URI` | `mongodb://mongo:27017/peabiru` | banco de destino. Dentro do container o servidor é `mongo`, não `localhost` |

- As variáveis valem no terminal ou no `.env`, e o terminal ganha. O token e as outras configurações do coletor (`PREDICTION_ROUTES`, `STOPPED_AFTER_S`) vêm do `.env` quando o container é criado. Nada disso entra na imagem.
- Se o coletor cair, o Docker reinicia o container e ele termina a mesma coleta, no horário previsto. Quando a duração acaba ou alguém para o serviço, ele fica parado (`restart: on-failure`).
- O `on-failure` não religa o container quando o próprio Docker ou a máquina reinicia. Nesse caso, repita o comando com o mesmo `COLLECT_RUN_ID`: ele continua a coleta se ainda houver tempo.
- O GTFS do dia entra por um bind mount somente leitura de `data/raw/gtfs/`. Copie o zip antes de subir o coletor.
- `near`, `export` e `rebuild-bronze` rodam do host, com `uv run`.
- `docker compose config` imprime o token. Não rode com a saída visível.

## Critérios de sucesso

- [x] Coleta local de 2 h termina sozinha, com raw e bronze preenchidos e o GTFS do dia salvo.
- [x] Nenhum snapshot com o mesmo conteúdo do anterior em `raw_snapshots`, e nenhuma chave natural repetida no bronze.
- [x] Toda leitura do bronze aponta pro snapshot do raw que a gerou, e todo veículo do raw está no bronze ou contado como falha de schema ou conflito.
- [x] `rebuild-bronze` rodado duas vezes produz coleções idênticas às gravadas durante a coleta.
- [x] Derrubar o Mongo ou a rede no meio da coleta não mata o coletor: ele registra o erro, tenta de novo e volta a gravar quando o serviço volta.
- [x] Sessão expirada (401) gera novo login automático, visível em `api_login_total`.
- [x] Todas as métricas da tabela aparecem no OTel Collector local.
- [x] `peabiru near` devolve ônibus reais durante uma coleta.
- [x] `peabiru export` gera arquivos que, reimportados, reproduzem as contagens das coleções.
- [x] O token não aparece em nenhum log, métrica, documento do Mongo ou fixture (teste automatizado verifica).
- [x] Testes de unidade cobrem: parse e validação do snapshot, decisão "o conteúdo mudou", upsert idempotente e detecção de conflito, retry de login, cálculo de atraso de captura e de cadência.

## Testes

- Unidade, com fixtures reais gravadas da API (`tests/fixtures/posicao_*.json`) e `httpx.MockTransport` simulando 401, `false`, timeout e JSON quebrado.
- Integração (`-m integration`): coleta curta contra a API simulada, com Mongo e Redis reais, conferindo índices, chaves únicas e export e reimportação.

## Perguntas em aberto

- O login passou em 2026-12-18. A cadência e a sessão foram medidas na amostra (ver `docs/evidencias/amostra-2026-12-18.md`).
- Quais são as cerca de 10 linhas de previsão (ADR 0007). O coletor aceita a lista por config, então isso não bloqueia o código.
- A sessão da API dura pelo menos 2 h. O máximo não foi medido.
