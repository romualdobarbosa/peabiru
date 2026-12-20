# Evidência: velocidade no BigQuery, 2026-12-20

Primeiro indicador do gold feito em dbt, nas 10 linhas do ADR 0007, da amostra de 2 h `amostra-2026-12-18`.

## Conferência

O dbt bate com o gabarito (`tests/gold/expected.py`) nas 62 linhas de `route_speed_hourly` e nas 20 de `corridor_speed_hourly`. As contagens são iguais, e a maior diferença relativa nas medidas é de 5,4e-15, que é arredondamento.

```
uv run --env-file .env dbt build --project-dir dbt
uv run pytest -m bigquery tests/gold/test_bigquery_speed.py
```

A comparação também achou um ponto em que o spec deixa duas leituras: se um recuo acima de 120 km/h sai da conta. Nas 10 linhas não há nenhum. Decidido no mesmo dia: sai.

## O sentido errado na API distorce uma linha

A `3459-10` sentido 1 deu 5,59 km/h, muito abaixo das outras. Quatro dos 24 veículos dela andam pra trás no traçado o tempo todo: cada um recua de 17 a 26 km somados em 2 h, e a silver abre de 26 a 38 viagens curtas pra cada. É o padrão de sentido errado já descrito em `silver-2026-12-19.md`.

Nas 10 linhas são 7 casos. Velocidade com todos os veículos e sem esses:

| Linha e sentido | Veículos retirados | Com todos | Sem eles |
|---|---|---|---|
| `3459-10`, 1 | 4 de 24 | 5,59 km/h | 12,62 km/h |
| `4313-10`, 1 | 1 de 22 | 14,21 km/h | 15,06 km/h |
| `3459-10`, 0 | 1 de 31 | 14,52 km/h | 14,69 km/h |
| `576C-10`, 0 | 1 de 15 | 9,38 km/h | 9,44 km/h |

A espera média quase não muda quando eles saem: no maior caso, de 22,6 pra 22,4 minutos na `3459-10` sentido 1. Esta conta só retira os veículos. Pondo-os no sentido certo, a espera muda bastante: ver `gold-espera-2026-12-20.md`.

O critério foi escolhido pra esta medição, e não é uma regra do gold: mais de 2 km de recuo somado, e pelo menos o dobro do avanço, sem contar saltos de 3 km ou mais. Nenhum número do gold foi alterado por ele.

Script, rodado da raiz do projeto com `uv run python`:

```python
import pathlib,sys
sys.path.insert(0,'tests')
from gold import expected as e
import dataclasses, duckdb
R="6450-10,172R-10,5105-10,2730-10,6200-10,5300-10,3459-10,4313-10,6000-10,576C-10".split(',')
r=e.read_run(pathlib.Path('data/silver/amostra-2026-12-18'),pathlib.Path('data/reference'),routes=R)
x=r.readings
c=duckdb.connect()
# movimento entre leituras seguidas do veiculo na mesma linha-sentido, mesmo trocando de viagem
bad=c.execute("""
with m as (select vehicle_id,route_id,direction_id,trip_id,
 lag(trip_id) over w as p, distance_along_m-lag(distance_along_m) over w d
 from x window w as (partition by vehicle_id,route_id,direction_id order by captured_at))
select vehicle_id,route_id,direction_id,count(distinct trip_id) viagens,
 sum(d) filter(d>0 and d<3000) frente, -sum(d) filter(d<0 and d>-3000) tras
from m group by all having tras>2000 and tras>2*coalesce(frente,0) order by 2,3""").df()
print(bad.to_string())
k=c.execute("select x.* from x anti join bad using(vehicle_id,route_id,direction_id)").df()
a=e.speeds(r).route_speed_hourly; b=e.speeds(dataclasses.replace(r,readings=k)).route_speed_hourly
wa=e.waits(r).route_wait_hourly; wb=e.waits(dataclasses.replace(r,readings=k)).route_wait_hourly
for (l,d),g in a.groupby(['route_id','direction_id']):
    f=lambda t:t[(t.route_id==l)&(t.direction_id==d)]
    print(l,d,'kmh %.2f -> %.2f | espera %.1f -> %.1f (plan %.1f)'%(e.speed_kmh(g),e.speed_kmh(f(b)),e.average_wait_secs(f(wa))/60,e.average_wait_secs(f(wb))/60,e.scheduled_wait_secs(f(wa))/60), 'veiculos',x[(x.route_id==l)&(x.direction_id==d)].vehicle_id.nunique())
```
