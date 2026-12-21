# Tarefas: infra-gcp

Spec: `docs/spec/SPEC-infra-gcp.md`. ADRs: 0002, 0003, 0019. I1 e I2 correm em paralelo (arquivos separados). I3 precisa do Romualdo, porque liga a cobrança do IP.

- [ ] **I1. Terraform da coleta** (`infra/*.tf`, `infra/startup.sh`, `.gitignore`)
  - [ ] Rede e sub-rede próprias em `us-central1`, firewall só com SSH da faixa do IAP
  - [ ] VM e2-micro, Debian 12, disco padrão de 30 GB, IP efêmero, conta de serviço que só grava no bucket
  - [ ] Bucket em `us-central1`, acesso uniforme, sem acesso público
  - [ ] Startup script: Docker e Compose do repositório oficial, swap de 2 GB, unidade systemd que sobe a coleta no boot
  - [ ] `terraform fmt -check`, `validate` e `plan` sem erro; o plano só cria recursos do free tier mais o IP
- [ ] **I2. Deploy e fim da coleta** (`compose.vm.yaml`, `docker/otel-collector.vm.yaml`, `infra/deploy.sh`, `infra/finish.sh`, `.env.example`)
  - [ ] Cache do MongoDB em 256 MB na VM
  - [ ] OTel da VM exporta por OTLP pro Grafana Cloud com as variáveis `GRAFANA_*`; a configuração local não muda
  - [ ] `deploy.sh` constrói a imagem, copia imagem e arquivos por SSH no IAP e sobe a coleta; o `.env` nunca vai em metadados
  - [ ] `finish.sh` exporta, copia pro bucket e confere tamanhos antes de liberar o destroy
  - [ ] Imagem reconstruída com o `uv.lock` atual e testada localmente
- [ ] **I3. Apply e ensaio** (orquestrador com o Romualdo)
  - [ ] `terraform apply`
  - [ ] Ensaio de 15 a 20 min com os itens do spec, números em `docs/evidencias/`
