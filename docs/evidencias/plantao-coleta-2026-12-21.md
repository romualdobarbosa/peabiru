# Plantão da coleta coleta-2026-12-21

Registro da sessão de plantão. Roteiro: `docs/planos/plantao-coleta.md`. Log do vigia: `data/watch/coleta-2026-12-21.log`.

## O que se mede, e por quê

- **Leitura em `readings`.** `readings` é a coleção do Mongo com as posições. Cada leitura é um documento com a posição de um ônibus num instante: veículo, linha, sentido, hora registrada pela SPTrans e coordenada. O `_id` junta veículo e hora (`51012@2026-12-21T22:15:05Z`), e é ele que impede gravar a mesma posição duas vezes.
- **Gravação de um lote.** A cada ~10 s o coletor pede à API a frota inteira, perto de 10 mil ônibus (um snapshot), e manda tudo pro Mongo num lote de upserts. Ônibus que a SPTrans ainda não atualizou volta com a mesma hora e sai como `unchanged`. O tempo do lote é o que limita o ritmo: com 25 s por lote, o coletor não consegue um snapshot a cada 10 s.
- **Índices.** `readings` tem quatro: `_id`, veículo e hora, geográfico (coordenada) e snapshot de origem. Cada leitura nova entra nos quatro. Os dados vão pro fim do arquivo, mas no índice a chave começa pelo veículo, então cada lote mexe em pontos espalhados pela árvore inteira. Por isso os índices precisam caber no cache do Mongo. O que não estiver na memória é buscado no disco, em cada lote.
- **Swap.** Área no disco que o Linux usa quando a RAM acaba, guardando lá as páginas menos usadas. Swap ocupado não é problema por si. O problema é swap-in contínuo, quando o que foi pro disco é preciso de novo e volta a cada lote. Foi o que travou a e2-small. Na e2-medium os ~400 MB no swap ficaram parados, e o tempo do lote não subiu.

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

O alerta do Grafana Cloud ("Coleta parada ou lenta": menos de 2 snapshots por minuto durante 10 min) mandou dois e-mails ao Romualdo:

- 21/12 19:12:30 (22:12:30 UTC): `A=1.988` snapshots por minuto. Chegou 7 min antes da primeira checagem ruim do vigia (19:19:12) e 10 min antes do acordar. Print: [`alerta-grafana-1912.png`](plantao-coleta-2026-12-21/alerta-grafana-1912.png).
- 21/12 19:27:30 (22:27:30 UTC): `A=0.715`, no meio da troca pra e2-medium, quando a coleta estava parada. Print: [`alerta-grafana-1927.png`](plantao-coleta-2026-12-21/alerta-grafana-1927.png).

A primeira camada funcionou sozinha e chegou antes do vigia. O limite é o mesmo, 10 snapshots em 5 min, mas o Grafana olha a média contínua. O vigia checa a cada 3 min e só acorda com duas checagens ruins seguidas (às 19:15:47 ainda viu 11). A investigação das 19:15 começou com a pergunta do Romualdo à sessão de plantão às 19:14, um minuto e meio depois do primeiro e-mail, com as palavras do título do alerta: "coleta parada ou lenta?".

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

## Acompanhamento na e2-medium

Medições feitas a pedido do Romualdo, sem o vigia acordar. Em todas as checagens do vigia nesse período: 29 a 31 snapshots em 5 min, containers de pé, sem erro.

| Hora | Leituras em `readings` | Índices | Cache ocupado (de 2 GB) | Lote de upsert | Swap |
|---|---|---|---|---|---|
| 21/12 19:31 | 2,18 milhões | 299 MB (19:15) | | 1,8 a 2,2 s | 0 |
| 21/12 19:46 | 2,48 milhões | 313 MB | 998 MB | | |
| 21/12 22:48 | 4,82 milhões | 515 MB | 1.670 MB | 1,1 a 1,6 s | 208 MB |
| 22/12 10:04 | 10,88 milhões | 1.028 MB | 1.687 MB | 2,3 a 3,8 s | 373 MB |
| 22/12 13:31 | 13,80 milhões | 1.175 MB | 1.650 MB | 2,3 a 2,8 s | 424 MB |

O cache parou perto de 1,65 GB: o Mongo tira páginas antigas de dados pra manter os índices. Os índices cresceram ~42 MB por hora entre 10:04 e 13:31, o que leva a ~1,3 GB no fim, dentro do cache.

## Fim da coleta, 22/12 17:05

O coletor parou às 17:05:37 com `collection run coleta-2026-12-21 ended after 7784 cycles (duration reached), 0 snapshots still pending`, exit code 0. Conferido no log antes do `finish.sh`, por causa da linha `stop requested` que sobrou da troca de máquina.

`infra/finish.sh coleta-2026-12-21`, de 17:10 a ~17:30:

- Contagem da coleta no Mongo da VM: 8.212 `raw_snapshots`, 16.546.212 `readings`, 0 previsões.
- Dump do banco `peabiru` inteiro (inclui os testes feitos na VM; o manifest diz quais contagens são da coleta): 16.745.982 `readings` e 8.256 `raw_snapshots`, arquivo de 2.358.544.572 bytes, md5 `67f458166d540ce0f9fbb55654eed1c7`.
- Cópia pra `gs://peabiru-coleta-dados/coleta-2026-12-21/`: arquivo e manifest com o mesmo tamanho e md5 na VM e no bucket. O script imprimiu `destroy released`.

Nada foi apagado. O destroy é do Romualdo.

## Resumo do plantão

- Checagens do vigia: 433 `ok`, 4 `problem` e 1 `ended`. Das 4, uma é do vigia anterior ao plantão (17:36, com mínimo de 15), duas levaram ao acordar das 19:22 e uma (19:27:45, 3 snapshots) caiu na janela da troca de máquina.
- Acordares: 1 por problema (19:22, gravação lenta) e 1 pelo fim da coleta.
- Tempo sem snapshot: 5 min 54 s nas 24 h, em dois buracos achados pelos horários de `stored hr` no log do coletor (8.210 linhas, nenhum outro intervalo acima de 60 s): 2 min 2 s no teste de reinício da VM, de 21/12 17:06:04 a 17:08:06, antes do plantão começar; e 3 min 51 s na troca pra e2-medium, de 19:24:18 a 19:28:09. A API só dá a posição atual, então as posições desses intervalos não voltam (cerca de 0,4% das 24 h).
- O que ficou garantido: 24 h de coleta com um snapshot a cada ~10 s depois da troca, dump conferido por md5 no bucket, VM intacta até o destroy.

## O que a coleta ensinou

- O vigia pegou uma degradação lenta, não uma queda. Os containers ficaram de pé o tempo todo e não houve erro. O ritmo caiu de 15 pra 8 snapshots em 5 min ao longo de duas horas, e nenhuma checagem de "está rodando?" teria notado. O que tornou a degradação visível foi medir a vazão.
- O diagnóstico veio de números baratos de coletar: `free`, `vmstat` (swap-in e espera de disco), `db.readings.stats()` e o cache do WiredTiger, e o tempo de cada lote no log de slow query do Mongo. Bastaram pra separar falta de memória de outras causas: o index filter estava aplicado, não havia steal de CPU e o disco tinha folga.
- O diagnóstico mudou o roteiro: o reinício previsto antes da troca foi pulado, porque esvaziaria o cache sem mudar a conta de memória.
- Os 2 min 2 s do teste de reinício às 17:06 foram um custo aceito: provaram que a coleta volta sozinha com o mesmo `run_id`, e a troca de máquina dependeu disso às 19:24.
- Dois defeitos achados no caminho, pra corrigir antes da próxima coleta: o cache de 2 GB não está no `compose.vm.yaml`, e o `watch.sh` pode confundir a linha `stop requested` de um desligamento com o fim normal da coleta.
- Pra próxima coleta de 24 h: começar na e2-medium com o cache de 2 GB no compose, ou reduzir os índices de `readings`.
