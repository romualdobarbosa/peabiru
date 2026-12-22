# Documentação do Peabiru

Todo markdown do projeto mora aqui, exceto o `README.md` da raiz e o `CLAUDE.md`.

| Pasta ou arquivo | O que guarda | Nome dos arquivos |
|---|---|---|
| `pendencias.md` | Lista do que falta decidir e planejar, marcada conforme anda | um arquivo só |
| `GLOSSARY.md` | Vocabulário do domínio, termo em português com o nome em inglês usado no código | um arquivo só |
| `spec/` | Mapa de módulos e um spec por módulo, em português | `capability-map.md`, `SPEC-<modulo>.md` |
| `adr/` | Decisões de arquitetura, uma por arquivo, numeradas, em inglês | `NNNN-titulo-curto.md` |
| `planos/` | Plano e lista de tarefas de cada módulo, em português | `plano-<modulo>.md`, `tarefas-<modulo>.md`, e `orquestracao.md` (como construir) |
| `guias/` | Explicações de como partes do código funcionam por dentro, em português | `<modulo>-<assunto>.md` |
| `pesquisas/` | Pesquisas em fontes primárias que embasam uma decisão, em português | `<modulo>-<assunto>.md` |
| `evidencias/` | Prova do que rodou: prints e export do Grafana, números da coleta com a origem de cada um | livre, com data no nome |

Nenhum documento é mantido em dois idiomas (ADR 0016).
