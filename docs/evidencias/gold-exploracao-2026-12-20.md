# Evidência: exploração pro gold, 2026-12-20

Medida sobre a silver da coleta `amostra-2026-12-18` (2 h, começo de tarde), em DuckDB, numa máquina local. Serve pra escolher as regras do `SPEC-gold`. Não é resultado do gold, que ainda não existe. O número entre colchetes diz qual consulta gera cada conta.

Movimento é o par de leituras seguidas da mesma viagem. Parado é o movimento de menos de 20 m.

## O terminal não acaba nos 200 m

Parcela do tempo em que o ônibus está parado, pela distância até a ponta mais próxima do traçado [1]:

| Distância da ponta | Começo do traçado | Fim do traçado |
|---|---|---|
| 0 a 100 m | 90% | 95% |
| 100 a 200 m | 46% | 86% |
| 200 a 300 m | 35% | 73% |
| 300 a 500 m | 23% | 61% |
| 500 m a 1 km | 14% | 35% |
| 1 a 2 km | 15% | 16% |
| 2 a 5 km | 11% | 11% |
| Mais de 5 km | 11% | 10% |

A espera se estende bem mais na chegada. O mais provável é fila ou estacionamento antes do fim do traçado, mas isso não foi conferido no mapa.

Velocidade média (distância total dividida pelo tempo total) conforme o corte em cada ponta [2]:

| Corte | Velocidade |
|---|---|
| nenhum | 9,5 km/h |
| 200 m | 12,6 km/h |
| 500 m | 13,3 km/h |
| 1 km | 13,6 km/h |
| 2 km | 13,9 km/h |

Decidido com o Romualdo: 500 m, ou 10% do traçado se ele tiver menos de 5 km. É a mesma tolerância que a silver usa pra viagem completa. Entre 500 m e 1 km da chegada ainda há 35% do tempo parado, então sobra um pouco de terminal na conta.

Com a regra final (as duas leituras fora das pontas, teto de 10%, sem movimentos acima de 120 km/h), a velocidade fica em 13,2 km/h: 1.192 movimentos saem pelos 120 km/h, e 15.251 recuos ficam [3].

## Passagens repetidas

Das 491.704 passagens, 3.387 (0,7%) são do mesmo veículo no mesmo ponto menos de 20 minutos depois da anterior [4]. A espera média da rede quase não muda sem elas: 13,1 minutos nos dois casos [5].

Nenhuma das 1.697.916 leituras válidas tem coordenada diferente da do export. A comparação não chegou ao JSON bruto.

## Espera média

Nas passagens sem repetição, a espera média foi de 13,1 minutos, contra 9,2 se os intervalos planejados fossem cumpridos [5]. É de 2 h de uma tarde só. Intervalos que começaram antes da amostra ou terminaram depois não aparecem, e isso pesa mais nos longos.

## Faixas do intervalo planejado

As faixas de `scheduled_headways` têm uma hora e terminam no minuto 59 (`end_secs` máximo de 86.340). Comparar com `end_secs` deixa sem planejado toda passagem no último minuto da hora. Nenhuma faixa passa das 24:00, e todas as viagens do GTFS valem em dia útil (`USD`, `US_` e `U__`). Então basta casar pela hora local.

## Consultas

Rodam da raiz do projeto, com `LOAD spatial` e o fuso em `America/Sao_Paulo`.

```sql
LOAD spatial;
SET timezone = 'America/Sao_Paulo';
CREATE VIEW r AS FROM 'data/silver/amostra-2026-12-18/readings.parquet';
CREATE VIEW st AS FROM 'data/silver/amostra-2026-12-18/stops.parquet';
CREATE VIEW rd AS FROM 'data/silver/amostra-2026-12-18/route_directions.parquet';
CREATE VIEW sp AS FROM 'data/silver/amostra-2026-12-18/split_points.parquet';
CREATE VIEW h AS FROM 'data/reference/scheduled_headways.parquet';
CREATE TABLE m AS
SELECT *, epoch(t2) - epoch(t1) AS dt FROM (
  SELECT trip_id, vehicle_id, route_id, direction_id, length_m,
    least(500, 0.1 * length_m) AS cut, captured_at AS t1, distance_along_m AS d1,
    max(distance_along_m) OVER w AS hi1,
    lead(captured_at) OVER w AS t2, lead(distance_along_m) OVER w AS d2
  FROM r JOIN rd USING (route_id, direction_id) WHERE trip_id IS NOT NULL
  WINDOW w AS (PARTITION BY trip_id ORDER BY captured_at))
WHERE t2 IS NOT NULL;
CREATE TABLE p AS
SELECT *, epoch(passed_at) - epoch(lag(passed_at) OVER (
    PARTITION BY route_id, direction_id, stop_sequence, vehicle_id ORDER BY passed_at)) AS own
FROM (
  SELECT m.*, s.stop_sequence,
    t1 + to_microseconds((1e6 * dt * (s.distance_along_m - d1) / (d2 - d1))::BIGINT) AS passed_at
  FROM m JOIN st s ON s.route_id = m.route_id AND s.direction_id = m.direction_id
    AND s.distance_along_m > hi1 AND s.distance_along_m <= d2 AND d2 > d1);

-- [1] tempo parado por distância da ponta
SELECT d1 < length_m / 2 AS comeco,
  CASE WHEN e < 100 THEN 0 WHEN e < 200 THEN 100 WHEN e < 300 THEN 200 WHEN e < 500 THEN 300
    WHEN e < 1000 THEN 500 WHEN e < 2000 THEN 1000 WHEN e < 5000 THEN 2000 ELSE 5000 END AS desde_m,
  sum(dt) FILTER (abs(d2 - d1) < 20) / sum(dt) AS parado
FROM (SELECT *, least(d1, length_m - d1) AS e FROM m) GROUP BY ALL ORDER BY ALL;

-- [2] velocidade por corte
SELECT c, sum(d2 - d1) / sum(dt) * 3.6 AS kmh
FROM m, (VALUES (0), (200), (500), (1000), (2000)) v(c)
WHERE c = 0 OR d1 BETWEEN c AND length_m - c GROUP BY c ORDER BY c;

-- [3] regra final
SELECT sum(d2 - d1) FILTER (NOT rapido) / sum(dt) FILTER (NOT rapido) * 3.6 AS kmh,
  count(*) FILTER (rapido) AS acima_de_120, count(*) FILTER (d2 < d1) AS recuos
FROM (SELECT *, (d2 - d1) / dt * 3.6 > 120 AS rapido FROM m
  WHERE least(d1, d2) >= cut AND greatest(d1, d2) <= length_m - cut);

-- [4] passagens repetidas
SELECT count(*) AS passagens, count(*) FILTER (own < 1200) AS repetidas FROM p;

-- [5] espera média, com e sem as repetidas
WITH a AS (
  SELECT sem, route_id, direction_id, hour(passed_at) AS hora,
    epoch(passed_at) - epoch(lag(passed_at) OVER (
      PARTITION BY sem, route_id, direction_id, stop_sequence ORDER BY passed_at)) AS hs
  FROM p, (VALUES (false), (true)) v(sem) WHERE NOT sem OR coalesce(own, 1e9) >= 1200)
SELECT sem AS sem_repetidas, count(*) AS intervalos,
  sum(hs * hs) / sum(hs) / 120 AS espera_min, sum(hs * headway_secs) / sum(hs) / 120 AS planejada_min
FROM a JOIN h ON h.route_id = a.route_id AND h.start_secs = hora * 3600
  AND h.direction_id = CASE WHEN a.route_id IN (SELECT route_id FROM sp) THEN 0 ELSE a.direction_id END
WHERE hs IS NOT NULL GROUP BY sem ORDER BY sem;
```
