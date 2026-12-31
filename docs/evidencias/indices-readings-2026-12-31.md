# Índices de `readings`, medição local em 2026-12-31

Base da ADR 0021. Pergunta: quanto os três índices além do `_id` pesam na gravação de um snapshot?

## Como foi medido

- Mongo 8 descartável em Docker, na máquina do Romualdo, com memória e CPU limitadas. O disco é um NVMe, sem imitar o da VM.
- Carga inicial: 6.230.697 leituras reais da `coleta-2026-12-21`, recebidas até 22/12 às 08:00 UTC. Cada medição começou de uma cópia igual, com o Mongo recém-iniciado.
- Depois, snapshots reais da mesma coleta a partir das 10:30 UTC, com cerca de 10,2 mil leituras cada, gravados em sequência por `store.upsert_readings`. O tempo é só o da gravação.
- As quatro medições de cada rodada rodaram ao mesmo tempo, cada uma no seu contêiner.

## Resultado

| Cenário | Snapshots | Índices | Tempo total | Mediana do lote | Lido do disco pro cache |
|---|---|---|---|---|---|
| Contêiner de 700 MB, cache de 256 MB, 0,5 CPU | 15 | quatro | 92 s | 4,98 s | 1.915 MB |
| | 15 | só `_id` | 22 s | 1,21 s | 254 MB |
| O mesmo, com `hint` no `_id` | 15 | quatro | 83 s | 4,43 s | 2.121 MB |
| | 15 | só `_id` | 24 s | 1,43 s | 286 MB |
| Repetição do primeiro | 8 | quatro | 30 s | 2,86 s | 1.287 MB |
| | 8 | só `_id` | 13 s | 1,22 s | 209 MB |
| Contêiner de 1.400 MB, cache de 1 GB, 1 CPU | 12 | quatro | 17 s | 1,19 s | 585 MB |
| | 12 | só `_id` | 9 s | 0,51 s | 137 MB |

A mediana deixa de fora o primeiro terço dos lotes, com o cache ainda frio.

## Outras conferências

- Uso: o `$indexStats` depois de cada medição mostrou zero acessos nos três índices, e nenhum código em `src/` ou `infra/` consulta por eles. Só um teste usava o geográfico, e agora ele cria o índice.
- Unicidade: nas 18.445.993 leituras do Mongo local, o `_id` é sempre veículo mais `captured_at` (0 diferenças).
- Tamanho no Mongo local: `_id` 713 MB, geográfico 674 MB, veículo e hora 509 MB, snapshot de origem 86 MB.

## Limites

- Os segundos não valem pra VM: disco e CPU são outros. Vale a comparação entre as versões.
- Os três índices saíram juntos. O peso de cada um não foi medido.
