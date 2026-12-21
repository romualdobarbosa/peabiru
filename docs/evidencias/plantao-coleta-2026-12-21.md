# Plantão da coleta coleta-2026-12-21

Registro da sessão de plantão. Roteiro: `docs/planos/plantao-coleta.md`. Log do vigia: `data/watch/coleta-2026-12-21.log`.

## 21/12 19:15, investigação sem acordar (pedido do Romualdo)

O vigia não acordou, mas o ritmo caiu: 15 a 16 snapshots em 5 min no começo, 10 a 11 desde ~18:50 (27 a 30 s por gravação, no limite do mínimo de 10).

O que se viu na VM (e2-small, 2 GB de RAM):

- `readings`: 2,07 milhões de documentos, 832 MB de dados descomprimidos e 299 MB de índices. Juntos (~1,1 GB) já passam do cache do WiredTiger (1074 MB configurados, 832 MB ocupados).
- Memória: Mongo com 971 MB, coletor com 183 MB, 554 MB disponíveis. Swap em 540 MB e subindo (491 MB um minuto antes), com swap-in de 170 a 620 KB/s.
- `vmstat`: 17 a 33% de CPU esperando disco (`wa`), steal zero.
- Um lote de upserts de ~10 mil leituras: 25,5 s no total, 9,6 s de CPU, 1,4 s lendo do disco (3,7 MB). O index filter continua aplicado (`IXSCAN { _id: 1 }`, planejamento de 134 µs).

Causa: falta memória. O cache de 1 GB mais o resto dos containers não cabe nos 2 GB da e2-small, então o sistema vai pro swap, e os dados e índices de `readings` já não cabem no cache. As duas coisas crescem com a coleção, então a lentidão tende a piorar até o fim da coleta. Reiniciar esvazia o cache e não muda a conta, então não deve resolver. O conserto é a e2-medium (4 GB) com cache de 2 GB, já autorizada pelo Romualdo para quando o vigia acordar com menos de 10 snapshots em 5 min.

Nada foi alterado.

Decisão do Romualdo às 19:20: quando o vigia acordar com menos de 10 snapshots em 5 min e os containers de pé, subir direto pra e2-medium, sem tentar o reinício antes, porque o diagnóstico acima já mostra que ele não muda a falta de memória.

## 21/12 19:22, acordar 1: gravação lenta, subida pra e2-medium

`WAKE:` do vigia às 19:22:40: `only 9 snapshots in 5 min (min 10); | snapshots=9 collector=running mongo=running redis=running otel=running disk=30% errors=0`. A checagem anterior (19:19:12) teve 8.

Antes (19:23, e2-small): 2.178.232 leituras em `readings`, swap em 526 MB com swap-in contínuo, 8 a 28% de CPU esperando disco, lotes de upsert de `readings` entre 12 e 26 s (24,2, 25,2, 12,0, 26,3, 19,0 s).

Causa: a mesma da investigação das 19:15, falta de memória. Pela decisão do Romualdo, sem reinício antes.

O que foi feito:

1. `terraform plan` com `machine_type=e2-medium`: `0 to add, 1 to change, 0 to destroy`, só `machine_type = "e2-small" -> "e2-medium"`.
2. `terraform -chdir=infra apply -auto-approve -var project=peabiru-coleta -var machine_type=e2-medium` de 19:24:15 a 19:25:52 (1 min 32 s no recurso).
3. A VM voltou com 2 vCPUs e 3.924 MB. O serviço subiu os containers sozinho e o coletor retomou às 19:27:17: `resuming collection run coleta-2026-12-21 after content 8c7910b33cc9`.
4. Index filter reaplicado (`ok: 1`, 1 filtro em `readings`) e cache do WiredTiger em 2 GB (`ok: 1`, 2147 MB configurados), às 19:27:41.
5. Vigia religado às 19:28.

Tempo sem snapshot: do último gravado antes da troca (22:24:18 UTC) ao primeiro depois (22:28:09 UTC), 3 min 51 s.

Depois (19:31, e2-medium): 23 snapshots em 4 min (~29 em 5 min, contra 8 e 9 antes), lotes de upsert de 1,8 a 2,2 s, swap em 0, CPU 96 a 99% ociosa, nada esperando disco.

Pontas que ficam pra orquestradora:

- O cache de 2 GB foi aplicado com `setParameter` e some num reinício do Mongo: o `compose.vm.yaml` da VM ainda diz 1 GB. Se o Mongo reiniciar, reaplicar o cache junto com o index filter.
- O `watch.sh` conta `collection run <run_id> ended after` em todo o log do container. O desligamento da troca gravou essa linha (`ended after 424 cycles (stop requested)`) e ela continua no log, porque o container é o mesmo. Se o coletor parar com `exited` por outro motivo antes do fim, o vigia vai dizer que a coleta terminou normalmente. Antes de rodar o `finish.sh`, conferir que a linha final diz que a duração foi atingida.
