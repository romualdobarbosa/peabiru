# Plantão da coleta

Uma sessão do Claude Code, separada da sessão orquestradora e com contexto limpo, fica de plantão enquanto a coleta roda na VM. Ela não gasta tokens vigiando: quem vigia é o `infra/watch.sh`, um script sem IA. A sessão só acorda quando o script termina, e o script só termina quando há algo a fazer.

Primeiro plantão: coleta `coleta-2026-12-21`, de 21/12 17:05 a 22/12 ~17:05, na sessão `peabiru-62`.

## As três camadas

1. **Alerta do Grafana Cloud**, por e-mail pro Romualdo: menos de 2 snapshots por minuto durante 10 min. Roda na nuvem do Grafana e vale mesmo com a máquina local desligada.
2. **Vigia** (`infra/watch.sh`): a cada 3 min entra na VM pelo IAP e confere snapshots nos últimos 5 min (mínimo 10), os quatro containers e o disco. Cada checagem vira uma linha em `data/watch/<run_id>.log`. Termina com `WAKE:` e o motivo quando o mesmo problema aparece em 2 checagens seguidas, ou quando a coleta termina.
3. **Sessão de plantão**: roda o vigia em segundo plano, acorda quando ele termina, investiga, conserta dentro das permissões abaixo, registra e liga o vigia de novo.

## Como a sessão roda o vigia

```
systemd-inhibit --what=idle:sleep --why="peabiru watch" infra/watch.sh coleta-2026-12-21
```

Em segundo plano (`run_in_background`), pra ser acordada quando ele terminar. O `systemd-inhibit` impede o Fedora de suspender sozinho.

## O que a sessão pode fazer sozinha

- Ler logs e métricas na VM (`gcloud compute ssh ... --tunnel-through-iap`).
- Reiniciar um container ou o serviço `peabiru-collect.service`.
- Reiniciar a VM.
- Retomar a coleta com o mesmo `run_id` (o `--resume` conta a duração desde o primeiro snapshot).
- Reaplicar ajustes do Mongo que se perdem num reinício (ver "Estado conhecido").
- Subir a VM pra e2-medium, **uma vez só**, se a gravação passar de 30 s por snapshot (menos de 10 snapshots em 5 min com os containers de pé) e reiniciar não resolver. Autorizado pelo Romualdo em 2026-12-21: leva o total da coleta pra ~US$ 0,95, abaixo do alerta de R$ 6. Comando: `terraform -chdir=infra apply -auto-approve -var project=peabiru-coleta -var machine_type=e2-medium`. A VM reinicia em ~2 min; depois conferir que a coleta voltou no mesmo `run_id`, reaplicar o index filter e subir o cache pra 2 GB (`db.adminCommand({setParameter: 1, wiredTigerEngineRuntimeConfig: "cache_size=2G"})`). Nada além da e2-medium.
- Quando a coleta terminar normalmente: rodar `infra/finish.sh coleta-2026-12-21`, que faz o dump e a cópia pro bucket e não apaga nada.

## O que só o Romualdo decide

- `terraform destroy`, inclusive o da VM depois do `finish.sh`.
- Trocar o tipo de máquina, fora a subida única pra e2-medium acima, ou qualquer outra coisa que mude o gasto.
- Mudar o código do coletor.
- Apagar dados, na VM, no bucket ou local.
- Ler ou imprimir o `.env` ou o token.

Se o conserto precisar de algo dessa lista, a sessão para, registra o diagnóstico e o que faria, e espera.

## Registro

Tudo vai pra `docs/evidencias/plantao-<run_id>.md`, sem commit (a orquestradora revisa e commita):

- Cada acordar: horário, o `WAKE:` do vigia, o que a sessão viu, a causa, o que fez, e a prova de que voltou ao normal (snapshots depois do conserto).
- No fim: quantas checagens o vigia fez (linhas `ok` no log), quantas vezes acordou, o tempo total sem snapshot, e o que ficou garantido.

## Estado conhecido da coleta de 2026-12-21

- VM e2-small. Cada snapshot leva de 15 a 18 s pra gravar (3 a 4 s na primeira meia hora). Isso não perde posição, porque a API move cada ônibus a cada ~45 s.
- O gargalo é o Mongo esperando o disco em cada upsert de `readings` (~190 ms, `storageEngineMicros` no log de slow query). Ajustes feitos às 17:41 e 17:44, com a coleta rodando:
  - cache do WiredTiger em 1 GB (`setParameter wiredTigerEngineRuntimeConfig`). Já está no `compose.vm.yaml` da VM, então volta sozinho num reinício;
  - index filter pondo o upsert de `readings` no índice `_id` (`planCacheSetFilter`). Tirou 189 ms de planejamento por gravação. **Some num reinício do Mongo** e precisa ser reaplicado com o comando abaixo.
- O reinício da VM foi testado às 17:06: a coleta voltou sozinha em 1 min 50 s.

Reaplicar o index filter (na VM):

```
sudo docker exec peabiru-mongo-1 mongosh --quiet peabiru --eval '
db.runCommand({planCacheSetFilter: "readings",
  query: {_id: "x", vehicle_id: "x", captured_at: new Date(), route: "r",
          route_code: 1, direction: 1, accessible: true,
          "location.coordinates": [-46.7, -23.8]},
  indexes: [{_id: 1}]})'
```
