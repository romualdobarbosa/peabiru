# Tarefas: infra-gcp

Spec: `docs/spec/SPEC-infra-gcp.md`. ADRs: 0002, 0003, 0019. I1 e I2 correm em paralelo (arquivos separados). I3 precisa do Romualdo, porque liga a cobrança do IP.

- [x] **I1. Terraform da coleta** (`infra/*.tf`, `infra/startup.sh`, `.gitignore`)
  - [x] Rede e sub-rede próprias em `us-central1`, firewall só com SSH da faixa do IAP
  - [x] VM e2-micro, Debian 12, disco padrão de 30 GB, IP efêmero, conta de serviço que só grava no bucket
  - [x] Bucket em `us-central1`, acesso uniforme, sem acesso público
  - [x] Startup script: Docker e Compose do repositório oficial, swap de 2 GB, unidade systemd que sobe a coleta no boot
  - [x] `terraform fmt -check`, `validate` e `plan` sem erro; o plano só cria recursos do free tier mais o IP
- [x] **I2. Deploy e fim da coleta** (`compose.vm.yaml`, `docker/otel-collector.vm.yaml`, `infra/deploy.sh`, `infra/finish.sh`, `.env.example`)
  - [x] Cache do MongoDB em 256 MB na VM
  - [x] OTel da VM exporta por OTLP pro Grafana Cloud com as variáveis `GRAFANA_*`; a configuração local não muda
  - [x] `deploy.sh` constrói a imagem, copia imagem e arquivos por SSH no IAP e sobe a coleta; o `.env` nunca vai em metadados
  - [x] `finish.sh` exporta, copia pro bucket e confere tamanhos antes de liberar o destroy
  - [x] Imagem reconstruída com o `uv.lock` atual e testada localmente
- [x] **I3. Apply e ensaio** (orquestrador com o Romualdo)
  - [x] `terraform apply` (2026-12-21; e2-micro reprovada no ensaio, coleta na e2-small)
  - [x] Ensaio de 15 a 20 min com os itens do spec, números em `docs/evidencias/ensaio-vm-2026-12-21.md`
