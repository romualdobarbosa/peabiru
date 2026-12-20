# Plano: silver

Spec: `docs/spec/SPEC-silver.md`. Tarefas: `docs/planos/tarefas-silver.md`.

## Visão geral

A silver é um comando só, `peabiru silver <dir do export>`, feito de etapas que são funções puras sobre DataFrames. O I/O fica no começo (preparo) e no fim (montagem). O maior risco é a distância na rota em traçado que passa duas vezes pela mesma rua, então ela vem cedo, junto com o ponto de corte. O critério de aceite é rodar sobre a amostra real de 2 h e bater com o que já foi medido nela.

## Grafo de dependências

```
S1 preparo: export em Parquet, projeção, checagem do GTFS
 ├── S2 ponto de corte
 │    └── S3 distância na rota        (maior risco)
 │         └── S4 saltos e viagens
 ├── S5 corredor
 ├── S6 distrito e fora do município
 └── S7 previsões
S8 montagem: quarentena, saídas, relatório de qualidade, CLI   (depende de S2 a S7)
S9 amostra real, evidência e projeção pras 24 h                (depende de S8)
```

## Contrato entre as etapas

As etapas conversam por estas colunas. Mudar uma delas é decisão do orquestrador, porque afeta tarefas em paralelo.

| Etapa | Recebe | Acrescenta ou devolve |
|---|---|---|
| S1 | export | `reading_id`, `vehicle_id`, `route_id`, `direction_id` (0 ou 1), `captured_at`, `received_at`, `lon`, `lat`, `x`, `y` |
| S2 | leituras de S1, traçados, pontos de parada | tabela de pontos de corte, linhas-sentido e pontos de parada já com as metades |
| S3 | leituras de S1, linhas-sentido de S2 | `distance_along_m`, `distance_from_shape_m` |
| S4 | leituras de S3 | `trip_id`, marca de salto, tabela de viagens, tabela de saltos |
| S5 | linhas-sentido de S2, corredores | trechos em corredor: `route_id`, `direction_id`, `from_m`, `to_m`, `corridor_id` |
| S6 | leituras de S1, distritos, limite do município | `district_id`, `subprefecture_id`, `distance_outside_city_m` |
| S7 | previsões do export, pontos de parada de S2 | previsões tipadas, com `stop_id` do GTFS ou nulo |

O sentido da API (1 e 2) vira `direction_id` (0 e 1) uma vez só, no S1 (ADR 0011).

## Decisões deste plano

- **Partes por veículo.** Salto, viagem e janela à frente só olham leituras do mesmo veículo. O S1 grava o preparo dividido em partes pelo hash do `vehicle_id`, e o S8 processa uma parte por vez. A máquina tem 15 GB de memória, e as 24 h devem dar umas 20 milhões de leituras.
- **Ponto de corte é a exceção.** Ele precisa das leituras da linha inteira, então roda antes, só com as linhas de sentido único (cerca de 11% da amostra).
- **Ordem da quarentena.** Linha fora do GTFS, fora do município e fora do traçado saem primeiro. O salto é avaliado depois, entre leituras seguidas que sobraram, pra uma leitura ruim não criar dois saltos falsos.
- **Corredor por traçado.** Os trechos são calculados uma vez por linha-sentido, e a leitura herda pela distância na rota. É barato e não depende do número de leituras.
- **Resultado determinístico.** As saídas são ordenadas por veículo e horário, e o `trip_id` sai do conteúdo (coleta, veículo e início da viagem), nunca da ordem em que as partes rodaram.
- **Limites num lugar só.** Todos os valores da tabela de configuração do spec ficam em `src/peabiru/silver/settings.py`, com os nomes do spec, e vão pro relatório.
- **Hypothesis** entra como dependência de desenvolvimento no S3. Já está prevista no `SPEC-projeto`.

## Números de conferência

Vêm de `docs/evidencias/` e servem pra comparar no S9. Diferença pequena é esperada, porque a exploração usou regras mais simples (o GTFS de 17/12 é idêntico ao de 18/12). As diferenças estão explicadas em `docs/evidencias/silver-2026-12-19.md`. Diferença grande precisa de explicação antes de marcar a tarefa.

| Medida | Valor na exploração |
|---|---|
| Leituras do export | 1.700.011 |
| Fora do GTFS | 542 |
| A mais de 50 m do traçado | 68 |
| Fora do município, e a mais de 2 km dele | 13.591 e 0 |
| Saltos | 6.979, com 24,9% voltando na leitura seguinte |
| Linhas de sentido único | 212, com 150 bem cortadas usando metade dos veículos |
| Linhas com trecho em corredor | 415 |

## Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Janela à frente trava no lugar errado depois de um buraco ou salto | Alto: estraga velocidade e intervalo | S3 cedo, com casos de rua repetida e Hypothesis. A janela recomeça do zero quando há buraco ou salto |
| 24 h não cabem na memória | Alto | Partes por veículo desde o S1. O S9 mede tempo e pico de memória e projeta |
| GTFS de referência diferente do dia da coleta | Médio | O comando para se a data não bater. O S1 regenera a referência com o GTFS de 2026-12-18 |
| `stop_id` da API não casar com o do GTFS | Médio: sem isso não há previsão × chegada | O S7 mede a taxa de casamento com as previsões reais de 2026-12-18 |
| Veículo que alterna entre duas linhas | Baixo | O S4 conta quantos fazem isso e reporta antes de qualquer regra nova |

## Paralelização

Depois do S1, o trilho S2, S3 e S4 é sequencial. S6 roda em paralelo com ele. S5 e S7 podem começar quando o S2 terminar. Cada etapa tem arquivo próprio, e só o S1 e o S8 mexem em `cli.py`, o que deixa os conflitos raros. Na dúvida, vale a regra de `orquestracao.md`.
