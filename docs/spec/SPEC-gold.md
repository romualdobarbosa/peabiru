# Spec: gold, V1

Status: aprovado em 2026-12-20. Herda de `SPEC-projeto.md`.

## Objetivo

Transformar o movimento da silver em indicadores que uma pessoa entende: a que velocidade o ônibus anda, quanto se espera no ponto e quanto a previsão da SPTrans erra. Daqui saem os números do site e do README, e as trajetórias do replay.

## Custo zero

O projeto não pode gerar gasto (decidido em 2026-12-20). O gold roda no BigQuery sandbox, que não tem conta de cobrança e por isso não tem como cobrar. Conferido na [documentação](https://docs.cloud.google.com/bigquery/docs/sandbox) em 2026-12-20:

| Limite do sandbox | O que muda aqui |
|---|---|
| 10 GiB de armazenamento na vida do projeto, sem devolução ao apagar | Carga só com as colunas usadas, e desenvolvimento com poucas linhas |
| 1 TiB de consultas por mês | Cada `dbt build` registra os bytes processados |
| Tabelas somem em 60 dias | Tudo é recriável a partir da silver local, e os resultados são exportados |
| Sem DML nem streaming | Só `table`, `view` e `ephemeral`. Nada de modelo incremental nem `snapshot` |

Estimativa, ainda não medida: a coleta de 24 h ocupa de 2 a 2,5 GB entre carga e gold, e a amostra de 2 h, cerca de 0,2 GB. Cabem duas rodadas completas das 24 h e umas 20 da amostra. Pra não gastar isso à toa:

- O dia a dia usa só as 10 linhas de previsão do ADR 0007. A amostra inteira roda no fim de cada etapa.
- Antes de carregar, `peabiru load` mostra o tamanho estimado e para se passar de `LOAD_MAX_GB`.
- O BigQuery não mostra quanto já foi gasto do limite (`docs/evidencias/sandbox-2026-12-20.md`). Então tudo que for gravado conta como gasto, inclusive tabela refeita, e a soma fica anotada na evidência.

O BigQuery só entra quando precisar dele. As regras são conferidas antes em DuckDB, sobre a silver local.

## Entradas

- `data/silver/<run_id>/`: `readings`, `trips`, `stops`, `route_directions`, `split_points` e `predictions`. Uma pasta `.rejected` é recusada.
- `data/reference/`: `scheduled_headways`, `corridors` (pro nome e o traçado do corredor) e `route_directions` (pro destino, `headsign`, e o nome da linha, `route_long_name`).
- `data/export/<run_id>/manifest.json`: a janela da coleta, usada só pelo `export-gold`.

## O que faz

1. **Carga** (`peabiru load`): converte as geometrias pra WGS 84, tira as colunas que o gold não usa, troca o `trip_id` por um número e carrega os Parquet da máquina local. Recarregar a mesma coleta substitui a anterior. Cada coleta tem o seu dataset.
2. **Movimento**: o par de leituras seguidas da mesma viagem, com a distância e o tempo. É um modelo intermediário, sem tabela própria.
3. **Velocidade**: distância total dividida pelo tempo total, por linha-sentido e hora e por corredor e hora.
   - Ficam de fora os movimentos com alguma leitura a menos de `TERMINAL_CUT_M` de uma ponta do traçado, ou de `TERMINAL_CUT_SHARE` dele, o que for menor. Assim a espera no terminal não conta como lentidão.
   - Ônibus parado `STAND_MIN_S` ou mais, com menos de `STAND_STEP_M` entre uma leitura e a seguinte, sai: é ônibus estacionado com o letreiro da linha, e não lentidão (aprovado em 2026-12-23). Uma parada real desse tamanho, como um acidente, sai junto.
   - Semáforo, ponto de parada e trânsito ficam.
   - Movimentos acima de `MAX_SPEED_KMH` saem e são contados, pra frente ou pra trás. Os outros recuos ficam, porque tirar só os negativos puxaria a média pra cima.
   - O movimento conta na hora local da segunda leitura, a mesma regra do intervalo.
   - Um movimento é do corredor quando as duas leituras estão no mesmo corredor, e fora de corredor quando nenhuma está em um. Os que entram ou saem só contam na velocidade da linha.
4. **Passagem**: o instante em que a viagem alcança a distância na rota de cada ponto de parada, interpolado entre as duas leituras. Cada viagem passa uma vez só em cada ponto: um recuo não gera outra passagem.
5. **Passagem repetida**: a do mesmo veículo no mesmo ponto da linha-sentido menos de `REPEATED_PASSAGE_S` depois da anterior dele. Vem quase sempre de posição errada na API. Fica na tabela, marcada, e não entra no intervalo.
6. **Intervalo** (ADR 0014): o tempo entre duas passagens seguidas, sem as repetidas, no mesmo ponto da linha-sentido. Vale a hora local da segunda passagem.
   - O intervalo planejado casa pela hora, e não pelo `end_secs`, que termina no minuto 59.
   - As duas metades de uma linha cortada usam o planejado da volta inteira (ADR 0017).
   - Se entre as duas passagens houver uma hora sem intervalo planejado, a linha não estava rodando: o intervalo é marcado e fica fora dos indicadores.
   - Nos pontos a menos de `TERMINAL_CUT_M` de uma ponta do traçado, ou de `TERMINAL_CUT_SHARE` dele, o que for menor, o intervalo é marcado e fica fora dos indicadores. A viagem muitas vezes acaba antes dos últimos pontos, a passagem some e sobra um intervalo falso de horas (emenda de 2026-12-22 no ADR 0014).
7. **Espera média**: quanto espera quem chega ao ponto a qualquer momento, sem olhar o horário. É a soma dos quadrados dos intervalos dividida pelo dobro da soma deles. Ao lado vai a espera planejada, com o mesmo peso. De apoio: a mediana do intervalo, a parcela de ônibus colados (menos de 25% do planejado) e a de buracos (mais do dobro).
8. **Previsão × chegada**: cada previsão com a primeira passagem do veículo naquele ponto depois da consulta. O erro é a chegada menos a previsão: positivo quer dizer que o ônibus atrasou. Os resultados saem por linha e por antecedência (até 5 min, 5 a 10, 10 a 20, 20 a 40 e mais de 40).
   - Ponto que a linha-sentido visita duas vezes fica de fora, porque não dá pra saber a qual visita a previsão se refere.
   - Previsão sem passagem é contada, com o motivo: ponto não encontrado na linha (`stop_id` nulo), ponto visitado duas vezes, depois do fim da coleta ou veículo que não passou.
9. **Replay**: `replay_trips`, uma linha por viagem, com os instantes, as posições e as distâncias na rota, sem as leituras repetidas no mesmo lugar. Dividir em arquivos por hora e reduzir a resolução fica no `replay-web`.
10. **Exportação** (`peabiru export-gold`): grava as tabelas finais em Parquet, em `data/gold/<run_id>/`. O resultado não depende das tabelas que somem em 60 dias. O `manifest.json` traz a janela da coleta em `window`, com `start` e `end` em ISO 8601 UTC: a chegada do primeiro e do último snapshot do raw (`received_at`). As leituras não servem pra isso, porque a API entrega posições de horas antes. Se a exportação da coleta não tiver a janela, o comando para antes de ler o BigQuery.

## Tabelas

| Tabela | Uma linha por |
|---|---|
| `stop_passages` | passagem, com a marca de repetida |
| `headways` | intervalo, com o planejado e as marcas de fora de operação e de perto da ponta |
| `route_speed_hourly` | linha-sentido e hora |
| `corridor_speed_hourly` | corredor e hora, mais uma linha por hora pra fora de corredor |
| `route_wait_hourly` | linha-sentido e hora, com espera média, planejada e os apoios |
| `prediction_errors` | previsão, com a passagem ou o motivo de não ter |
| `prediction_accuracy` | linha e faixa de antecedência |
| `replay_trips` | viagem, com quatro arrays alinhados: `instants`, `lons`, `lats` e `distances_m` |
| `route_directions` | linha-sentido, com o destino (`headsign`), o traçado em `GEOGRAPHY` e o traçado exato em arrays |
| `stops` | ponto da linha-sentido, com `GEOGRAPHY` |
| `corridors` | corredor em operação, com o nome e a `GEOGRAPHY` de todos os trechos, sem simplificar |

O BigQuery altera alguns traçados ao carregar a `GEOGRAPHY` (`docs/evidencias/gold-carga-2026-12-20.md`). Por isso `route_directions` leva também os vértices da silver em três arrays alinhados: `shape_lons` e `shape_lats`, em WGS 84, e `shape_distances_m`, a distância na rota de cada vértice, em metros, de 0 a `length_m`. Ela está na mesma escala do `distances_m` do `replay_trips`, então dá pra achar os vértices entre duas leituras. Quem precisa do traçado exato usa os arrays, não a `GEOGRAPHY`. O `corridors` só tem a `GEOGRAPHY`, porque o site desenha uma linha fina, simplificada a 2 m.

O GTFS só traz o destino da ida nas linhas cortadas. Na volta (sentido 1), o `headsign` vem do nome da linha (`route_long_name`): "Cptm Perus - Morro Doce" vai pra "Morro Doce" e volta pra "Cptm Perus". O destino da ida precisa ser o começo ou o fim do nome, separado do resto por " - ", e a volta é o que sobra: "Pq. Vl. Maria - Term. Princ. Isabel - Circular", com ida pra "Term. Princ. Isabel - Circular", volta pra "Pq. Vl. Maria". Os espaços a mais não contam. Se o destino da ida não estiver em nenhuma ponta, se não sobrar nada, ou se ele estiver nas duas pontas e cada uma deixar um resto diferente, o `headsign` fica nulo, e o destino que veio do GTFS nunca é trocado (decidido em 2026-12-22). Na amostra, as 204 voltas ganham destino. O gold dela foi carregado antes do último ajuste da regra e ainda tem duas nulas, `271C-10` e `874C-10`, até a próxima carga (`docs/evidencias/gold-2026-12-20.md`).

Nas tabelas por hora, a chave é a data e a hora locais (`local_date` e `hour`, de 0 a 23). Sem a data, uma coleta que começa às 10:20 e termina às 10:20 do dia seguinte misturaria as 10h dos dois dias. O intervalo planejado não tem data e casa só pela hora.

As tabelas por hora guardam também as somas e as contagens. Juntar horas ou linhas é somar e dividir de novo, nunca tirar média de médias.

## Configuração

Variáveis do projeto dbt, menos a da carga.

| Nome | Valor | De onde vem |
|---|---|---|
| `TERMINAL_CUT_M` e `TERMINAL_CUT_SHARE` | 500 e 10% | entre 300 e 500 m da chegada, 61% do tempo ainda é parado; é a tolerância da viagem completa |
| `MAX_SPEED_KMH` | 120 | a mesma do salto impossível |
| `STAND_MIN_S` e `STAND_STEP_M` | 1.800 e 20 | nas 24 h, 3,6% do tempo do dia e 43,5% às 2h; com 15 ou 60 min, as 2h mudam pouco (`docs/evidencias/estatisticas-2026-12-23.md`) |
| `REPEATED_PASSAGE_S` | 1.200 | 0,7% das passagens da amostra |
| `BUNCHED_SHARE` e `GAP_SHARE` | 25% e 200% do planejado | escolha, sem medição por trás; na amostra dão 8% de colados e 11% de buracos |
| `MAX_REPEATED_SHARE` | 2% | proposta; acima disso o `dbt build` falha |
| `LOAD_MAX_GB` | 3 | proposta, pouco acima da estimativa das 24 h |

Medições em `docs/evidencias/gold-exploracao-2026-12-20.md`.

## Comandos

```
uv run peabiru load data/silver/amostra-2026-12-18 --routes 6450-10,172R-10
uv run --env-file .env dbt build --project-dir dbt
uv run peabiru export-gold amostra-2026-12-18
```

O login usa a conta pessoal (`gcloud auth application-default login`), sem chave em arquivo.

## Testes

- Unit tests do dbt pras regras, com viagens pequenas de resposta conhecida: recuo que não repete passagem, veículo repetido, intervalo que atravessa horas sem operação, passagem no minuto 59, linha cortada, traçado menor que 5 km, previsão de ponto visitado duas vezes.
- Testes de dados do dbt: chaves únicas, distância e tempo nunca negativos onde não podem ser, e a taxa de passagens repetidas, que falha acima de 2% (proposta).
- `peabiru load` e `export-gold` em pytest. O que fala com o BigQuery leva uma marca própria e não roda no CI.

## Critérios de sucesso

- [x] O projeto no GCP não tem conta de cobrança ligada, e o `dbt build` passa inteiro nele.
- [x] Velocidade, passagens e espera da amostra batem com a mesma conta feita em DuckDB sobre a silver, com diferença só de arredondamento.
- [x] Toda passagem está entre as duas leituras que a geraram, e cada viagem passa no máximo uma vez em cada ponto.
- [x] Nenhuma passagem repetida entra num intervalo, e a taxa delas aparece no resultado.
- [x] Toda previsão tem uma passagem ou um motivo.
- [x] A previsão × chegada roda com a coleta `teste-previsoes-2026-12-18`. Os 10 minutos só provam que a conta funciona.
- [x] Rodar duas vezes com a mesma entrada dá o mesmo resultado.
- [x] Os GB carregados, os bytes processados e o que sobra dos 10 GiB estão em `docs/evidencias/`, com a projeção pras 24 h.

## Fora do escopo

- Corrigir o sentido errado da API: a silver já entrega o sentido corrigido (ADR 0018). O gold usa `direction_id` sem mudança nos modelos.
- Encadear os comandos (`orquestracao`). O `SPEC-silver` deixava a carga pra lá, mas o gold precisa dela pra ser construído, então o comando nasce aqui e a orquestração só chama.
- Indicador por distrito ou subprefeitura. O dado está na silver se fizer falta no site.

## Limites dos resultados

- A espera média supõe que a pessoa chega ao ponto sem olhar o horário. O README diz isso.
- Intervalos que começam antes da coleta ou terminam depois não aparecem, e isso pesa mais nos longos. Na amostra de 2 h o efeito é grande, nas 24 h é menor.
- A amostra serve pra construir. Os números do README saem da coleta de 24 h.

## Perguntas em aberto

- A estimativa de tamanho precisa ser medida na primeira carga da amostra.
