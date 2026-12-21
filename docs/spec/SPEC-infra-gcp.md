# Spec: infra-gcp, V1

Status: aprovado em 2026-12-21. Herda de `SPEC-projeto.md`.

## Objetivo

Rodar a coleta de 12 a 24 h numa VM do GCP sem ninguém olhando, com o gasto abaixo de US$ 1 (ADR 0019), e no fim deixar os dados no Cloud Storage e a VM apagada. A primeira coleta é em 2026-12-21. A de janeiro usa a mesma infra.

## Custo

| Recurso | Configuração | Custo |
|---|---|---|
| VM | e2-micro, `us-central1-a`, Debian 12 | grátis (free tier) |
| Disco | padrão, 30 GB | grátis (free tier) |
| IP externo | efêmero, só enquanto a VM existe | US$ 0,005 por hora |
| Bucket | `us-central1`, classe Standard | grátis até 5 GB por mês |
| Saída pra internet | requisições à API e métricas pro Grafana | grátis até 1 GB por mês |
| Download do bucket | dados pra máquina local | grátis até 100 GB por mês |
| SSH | só por IAP | grátis |

A estimativa é de uns US$ 0,15 por coleta. O orçamento do projeto é de R$ 2, com alerta por e-mail. O custo real vem do relatório de cobrança do dia seguinte e vai pra `docs/evidencias/`.

## O que faz

1. **Terraform** em `infra/` (provider `google`, estado local fora do git):
   - rede própria com uma sub-rede em `us-central1`, sem a rede `default`;
   - regra de firewall que só deixa entrar SSH vindo da faixa do IAP (`35.235.240.0/20`);
   - VM e2-micro com IP efêmero e disco padrão de 30 GB;
   - conta de serviço da VM que só pode gravar no bucket;
   - bucket com acesso uniforme e sem acesso público.
   O projeto vem de uma variável; nada aponta pro `peabiru-sampa`.
2. **Preparo da VM** por startup script: instala o Docker e o plugin do Compose a partir do repositório oficial do Docker, cria um swap de 2 GB e instala a unidade systemd do item 4.
3. **Imagem e arquivos:** a imagem do coletor é construída na máquina local e copiada pra VM com `docker save` por SSH no IAP. Também vão por SSH o `compose.yaml`, um `compose.vm.yaml`, a configuração do OTel, o zip do GTFS do dia e o `.env`. O `.env` nunca vai em metadados nem no Terraform.
4. **Reinício:** uma unidade systemd roda `docker compose --profile collect up -d` no boot. O `--resume` do coletor continua a mesma coleta, contando a duração desde o primeiro snapshot.
5. **Memória:** o `compose.vm.yaml` limita o cache do MongoDB em 256 MB (`--wiredTigerCacheSizeGB 0.25`).
6. **Monitoramento** (ADR 0003): o OTel Collector da VM manda as métricas por OTLP pro Grafana Cloud, com autenticação básica tirada de `GRAFANA_OTLP_ENDPOINT`, `GRAFANA_INSTANCE_ID` e `GRAFANA_API_TOKEN`. A configuração local, que só imprime no log, continua igual pra coletas na máquina.
7. **Fim da coleta:** a VM só faz o dump; a exportação roda na máquina local. No ensaio de 2026-12-21, `peabiru export` na VM levou 13 min pra 20 min de coleta, e o `mongodump` do mesmo dado levou 43 s. O `infra/finish.sh` confere que o coletor terminou (ou segue com `--force`), conta os documentos do run nas quatro coleções e grava um `manifest.json`, faz `mongodump --gzip --archive` da base `peabiru` inteira, copia arquivo e manifesto pro bucket com `gcloud storage cp` e confere tamanho e md5 antes de liberar o `terraform destroy`. O `infra/restore.sh` baixa pra `data/dump/<run_id>/`, restaura no Mongo local sem `--drop` (documento com `_id` que já existe é pulado), confere as contagens contra o manifesto e roda `peabiru export <run_id> data/export`.

## Comandos

```
terraform -chdir=infra apply -var project=peabiru-coleta
infra/deploy.sh <run_id>          # imagem, arquivos e partida
infra/finish.sh <run_id>          # dump e manifesto pro bucket, confere md5
terraform -chdir=infra destroy -var project=peabiru-coleta -target=google_compute_instance.collect
infra/restore.sh <run_id>         # baixa, restaura no Mongo local e exporta
gcloud storage rm -r gs://peabiru-coleta-dados/** --project=peabiru-coleta
terraform -chdir=infra destroy -var project=peabiru-coleta
```

O destroy tem duas etapas porque o bucket não apaga com objetos dentro (`force_destroy = false`, de propósito). A primeira tira a VM, o disco e o IP, que são o que cobra. A segunda apaga o resto depois do download.

## Ensaio

Antes da coleta de verdade, rodar de 15 a 20 min na VM com o mesmo `run_id` de teste e conferir:

- as métricas chegando no Grafana Cloud;
- a memória da VM e o uso do swap;
- a saída de rede, pra projetar 24 h contra o 1 GB grátis;
- o crescimento do Mongo no disco, pra projetar 24 h contra os 30 GB;
- um reinício da VM, com o coletor voltando sozinho na mesma coleta;
- a exportação e a cópia pro bucket.

Os números do ensaio vão pra `docs/evidencias/`. Se alguma projeção passar do limite, a coleta não começa.

## Fora deste spec

- Artifact Registry, Workload Identity Federation e deploy pelo GitHub Actions (ADR 0019).
- Estado remoto do Terraform.
- Dashboard do Grafana, que entra depois que as métricas chegarem.

## Critérios de sucesso

- [ ] `terraform apply` e `destroy` rodam sem erro e o `destroy` não deixa nada pago pra trás.
- [ ] O ensaio passa em todos os itens acima.
- [ ] A coleta roda de 12 a 24 h, com os dados no bucket e depois em `data/export/<run_id>/`.
- [ ] O custo real fica abaixo de US$ 1 e está registrado em `docs/evidencias/`.
