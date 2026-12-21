# Capability Map: Peabiru

Status: aprovado em 2026-12-17

| Módulo | Responsabilidade | Depende de |
|---|---|---|
| `coletor` | Cliente da API Olho Vivo (login, sessão, `/Posicao`), polling, grava a resposta intacta no raw e as leituras tipadas no bronze (Mongo, `2dsphere`, idempotente, reconstruível do raw), e a posição atual no Redis (GEOADD). Emite métricas OTel. Roda local em Docker Compose. | nenhum |
| `observabilidade` | OTel Collector mandando OTLP pro Grafana Cloud. Painel (latência, status, falha de login/sessão, cadência real, atraso `ta` × coleta, volume por snapshot, falha de schema) e alertas. Export do painel como evidência. | `coletor` |
| `infra-gcp` | Terraform (provider google): VM e2-micro do Compute Engine, bucket GCS, firewall só com IAP. A imagem vai por SSH; Artifact Registry e Workload Identity Federation ficaram fora da primeira coleta (ADR 0019). | `coletor` (imagem) |
| `referencia-gis` | Camadas de referência: GTFS da SPTrans (`shapes.txt`, `stops.txt`, `trips.txt`), corredores (GeoSampa), subprefeituras/distritos. Tudo em EPSG:31983, versionado como GeoParquet. | nenhum |
| `silver` | Lê o bronze exportado (GCS), projeção pra EPSG:31983, map matching (linear referencing no shape da linha), spatial join com corredores e regiões, DQ espacial que falha o pipeline. Saída em GeoParquet. | `coletor`, `referencia-gis` |
| `gold` | dbt: velocidade por linha/corredor/hora, headway por distância na rota, previsão × chegada. Desenvolvido em DuckDB (`spatial`), publicado no BigQuery com `GEOGRAPHY`. | `silver` |
| `orquestracao` | DAG do Airflow (Docker local) encadeando export, silver, dbt e carga no BigQuery. | `silver`, `gold` |
| `replay-web` | Site estático com o dia inteiro em loop (deck.gl TripsLayer), dados pré-agregados em arquivo estático, deploy público. | `silver` (trajetórias), `gold` (indicadores no painel lateral) |
| `registro` | README (TL;DR em inglês, "## Em números" com origem), ADRs, update pro resume_studio. | todos |

## Ordem de construção

1. `coletor` + `observabilidade` local, coletando algumas horas pra ter amostra real.
2. `referencia-gis` em paralelo (não depende da API).
3. `infra-gcp`, e aí a coleta oficial de 24 h na VM. Destroy no fim.
4. `silver`, depois `gold`, desenvolvidos sobre a amostra local enquanto a coleta de 24 h não existe; rodados de novo sobre o dia completo.
5. `orquestracao`.
6. `replay-web`.
7. `registro` (ADRs vão sendo escritos ao longo; README e update no fim).

## Por que essa ordem

A coleta de 24 h é um evento único e caro de repetir. Tudo que mede ela (coletor, observabilidade, infra) precisa estar pronto e testado antes. O resto trabalha em cima dos dados depois e pode ser refeito à vontade.
