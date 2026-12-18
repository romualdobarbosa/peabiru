# Coletor: o loop de coleta e a deduplicação

Guia de leitura do código de `src/peabiru/collector/loop.py` e `store.py`. Explica como o coletor roda e por que ele pode repetir gravações sem estragar os dados. As decisões por trás estão nas ADRs 0004 (raw e bronze no MongoDB) e 0006 (poll a cada 10 s, grava quando o conteúdo muda).

## O loop (`loop.py`)

A cada `POLL_INTERVAL_S` segundos roda um ciclo: chama `/Posicao`, vê se as linhas e os veículos mudaram e, se mudaram, grava o corpo em raw e as leituras em bronze. Erro de API ou de Mongo nunca derruba o loop. Quando `/Posicao` responde `null`, o que acontece de vez em quando, o cliente tenta de novo na hora. O loop só termina quando acaba a duração ou chega SIGTERM/SIGINT, sempre depois do ciclo atual.

### Peças

- `Sink` é um `Protocol` com `prepare`, `last_content_hash` e `save`. O `Collector` só conhece esse contrato; `MongoSink` é a implementação real e os testes usam fakes.
- `MongoSink.save` grava o raw antes do bronze, então nunca existe leitura sem o snapshot de origem.
- `CycleOutcome` é o relatório de um ciclo (chamou a API, `hr`, se o conteúdo era novo, quantos gravou, pendentes, falhas de schema, conflitos, erro).
- `Collector` recebe `now`, `monotonic` e `sleep` injetáveis. Nos testes dá pra simular 24 h em milissegundos.
- O `sleep` padrão é `threading.Event.wait`: dorme o intervalo, mas acorda na hora se `request_stop()` for chamado.
- `signal_handlers` troca os tratadores de SIGTERM e SIGINT por um que só chama `request_stop()`, e devolve os antigos ao sair.
- `collect` monta tudo com API e Mongo reais (`tz_aware=True`, timeout de 5 s) e fecha a conexão no `finally`.

### `run`

O intervalo é medido de início a início de ciclo: se o ciclo levou 3 s, dorme 7 s. Usa relógio monotônico, que não pula quando o NTP ajusta a hora da máquina. O despertar nunca passa do prazo final.

Ao reiniciar, a duração recomeça do zero. Com `--resume`, que o Docker usa, ela conta a partir do primeiro snapshot da coleta, então uma queda no meio não estica a coleta.

### `run_cycle`

1. Se o storage ainda não está pronto, cria os índices e lê do Mongo o hash do último snapshot da coleta. Falhou, loga e tenta no próximo ciclo sem chamar a API. Como o hash vem do banco, reiniciar com o mesmo id de coleta continua de onde parou.
2. Chama a API. Se o conteúdo mudou, explode o corpo em leituras e põe na fila de pendentes.
3. Descarrega a fila (`_flush`), mesmo que a API tenha falhado nesse ciclo.
4. Se houver linhas de previsão configuradas, consulta as que couberem no tempo que sobra, parando 4 s antes do próximo poll. As que não couberem ficam pro ciclo seguinte.

### Fila de pendentes

Todo snapshot novo entra numa `deque`. O `_flush` grava sempre o primeiro da fila e só o remove depois que o save deu certo. Se o Mongo falhar, para ali e tenta no próximo ciclo. Com o Mongo fora, a API continua sendo consultada e nada se perde. O limite é `MAX_PENDING = 240` (pelo menos 40 minutos a 10 s); acima disso descarta o mais antigo e loga erro.

Essa fila só funciona porque gravar o mesmo snapshot duas vezes é inofensivo. Isso é a deduplicação.

## Deduplicação

### O conceito

Deduplicar é garantir que um mesmo fato fique gravado uma vez só, mesmo chegando várias vezes. O fato é identificado por uma chave natural, os campos que o identificam no mundo real:

| Fato | Chave natural |
|---|---|
| Snapshot da API | coleta + horário de recebimento (`received_at`) |
| Leitura (posição de um ônibus) | `vehicle_id` + `captured_at` |

Conceitos que andam junto:

- Idempotência: rodar a operação uma ou dez vezes dá o mesmo resultado final. A dedup torna o `save` idempotente, e por isso a fila pode reenviar.
- Duplicata: mesma chave, mesmo conteúdo. Descarta em silêncio.
- Conflito: mesma chave, conteúdo diferente. Não pode sumir em silêncio; é contado e logado. A regra é "o primeiro valor vence" (first wins).

As duplicatas aparecem principalmente porque cada snapshot repete as posições dos ônibus que não atualizaram: cada um atualiza a cada 45 s, mais ou menos, e o poll é a cada 10 s. Também aparecem porque falhas e restarts fazem o mesmo snapshot ser gravado de novo.

### Camada 1: filtro de conteúdo em memória

`explode.content_hash` calcula um SHA-256 de `l` (linhas e veículos), e o ciclo compara com o hash do último snapshot gravado. Se for igual, não grava. É só otimização, não garantia.

O `hr` fica de fora de propósito. Ele é só `HH:MM`, então marca o minuto, e as posições mudam várias vezes dentro do mesmo minuto. Até 2026-12-18 o filtro comparava o `hr`, e o primeiro teste com a API real mostrou que isso jogaria respostas novas fora (ADR 0006).

A comparação é só com o último gravado. Se o conteúdo for A, depois B, depois A de novo, os três são gravados. O hash também fica no documento raw, no campo `content_hash`, e é ele que o coletor lê ao reiniciar.

### Camada 2: raw com id determinístico

O `_id` é calculado a partir da coleta e do horário de recebimento, em UTC e cortado em milissegundos, não gerado ao acaso:

```
<collection_run_id>:<received_at UTC>Z      ex.: 2026-12-17:2026-12-17T17:03:40.123Z
```

Ele identifica a resposta, não o minuto, então um mesmo `hr` pode ter vários snapshots. O horário é definido uma vez, quando a resposta chega, e acompanha o snapshot na fila. Por isso uma nova tentativa de gravar gera o mesmo `_id`.

O `hr` continua gravado como dado, junto com `hr_at`, que é ele com a data. Como o `hr` vem sem data, `resolve_hr` escolhe entre ontem, hoje e amanhã a que deixa o `hr` mais perto do recebimento. Um `23:59` recebido às 00:00:20 fica com a data de ontem. Corpos com `hr` inválido também vão pro raw, com `hr_at` nulo.

A gravação tenta inserir e trata `DuplicateKeyError` como "já existe":

```python
try:
    db[RAW_SNAPSHOTS].insert_one(document)
except pymongo.errors.DuplicateKeyError:
    return False
```

Não consulta antes pra ver se existe, porque entre o `find` e o `insert` outro processo poderia gravar. O índice único do `_id` decide de forma atômica. Raw é insert only: o documento original nunca é sobrescrito.

### Camada 3: bronze com upsert first wins

Cada leitura ganha `_id` determinístico, com `captured_at` cortado em milissegundos (a precisão que o Mongo guarda, senão a chave lida de volta não bateria):

```
<vehicle_id>@<captured_at UTC>Z      ex.: 41234@2026-12-17T17:03:12.000Z
```

O filtro do upsert é o `_id` mais todo o conteúdo (linha, código, sentido, acessibilidade, coordenadas), e o documento vai em `$setOnInsert`:

```python
pymongo.UpdateOne(
    content_filter(document), {"$setOnInsert": document}, upsert=True
)
```

Um único comando separa os três casos:

| No banco | Filtro acha? | Mongo faz | Resultado |
|---|---|---|---|
| `_id` não existe | Não | Insere | `inserted` |
| Existe com conteúdo igual | Sim | Nada | `unchanged` (duplicata) |
| Existe com conteúdo diferente | Não | Tenta inserir, índice único recusa (erro 11000) | `conflict` |

O erro de chave duplicada vira o sinal de conflito, sem nenhum `find` extra.

`lineage` fica fora da comparação: a mesma posição repetida no snapshot seguinte tem lineage diferente, mas é o mesmo fato.

### Lote e ordem

Tudo vai num `bulk_write(ordered=False)`, que não garante a ordem de aplicação. Por isso `upsert_first_wins` resolve antes, em Python, os `_id` repetidos dentro do próprio lote: a primeira ocorrência vai pro banco, as seguintes viram `unchanged` ou `conflict`. No `BulkWriteError`, erros 11000 são conflitos; qualquer outro erro é relançado, e é isso que mantém o snapshot na fila do loop.

## Juntando tudo

O raw entrou, mas o Mongo caiu no meio do bronze:

1. No ciclo seguinte o snapshot continua na frente da fila.
2. O raw bate em `DuplicateKeyError` e retorna `False` (log: "raw already stored").
3. As leituras já gravadas viram `unchanged`; as que faltaram são inseridas.

O estado final é idêntico ao de ter dado certo de primeira. Pelo mesmo motivo, `rebuild-bronze` reconstrói o bronze a partir do raw gerando os mesmos documentos, `_id` incluído. Só a ordem dos campos dentro de cada documento pode variar, porque o Mongo não a garante no upsert.
