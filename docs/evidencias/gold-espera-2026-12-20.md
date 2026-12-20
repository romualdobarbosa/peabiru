# Evidência: espera no BigQuery, 2026-12-20

Passagens, intervalos e espera média em dbt, nas 10 linhas do ADR 0007, da amostra de 2 h `amostra-2026-12-18` (começo de tarde).

## Conferência

O dbt bate com o gabarito linha a linha: 10.648 passagens, 9.735 intervalos e 60 linhas-sentido por hora. A maior diferença relativa é de 3,4e-15. As repetidas são 24 (0,23%).

As 10 linhas não têm intervalo fora de operação, linha cortada nem ponto visitado duas vezes. Essas regras só têm unit test até a amostra inteira rodar (G9).

```
uv run --env-file .env dbt build --project-dir dbt
uv run pytest -m bigquery tests/gold/test_bigquery_waiting.py
```

## As 5 duplas

Espera em minutos, velocidade em km/h. O sentido 0 é o primeiro número, e o 1, o segundo.

| Contraste | Linha | Velocidade | Espera | Planejada | Buracos |
|---|---|---|---|---|---|
| Com e sem corredor | `6450-10` | 16,0 e 13,9 | 6,6 e 10,4 | 3,3 e 3,8 | 15% e 17% |
| | `172R-10` | 13,1 e 10,0 | 7,5 e 5,0 | 3,2 e 3,6 | 23% e 11% |
| Centro com corredor, periferia sem | `5105-10` | 34,8 e 35,5 | 5,0 e 2,9 | 2,5 e 2,5 | 3% e 2% |
| | `2730-10` | 13,7 e 13,6 | 6,8 e 6,5 | 3,4 e 3,3 | 24% e 21% |
| Marginal Pinheiros e corredor | `6200-10` | 13,3 e 22,3 | 4,1 e 4,1 | 2,6 e 2,9 | 9% e 6% |
| | `5300-10` | 18,8 e 11,0 | 8,4 e 6,2 | 3,1 e 3,7 | 19% e 10% |
| Lenta e rápida | `3459-10` | 14,5 e 5,6 | 18,1 e 22,6 | 4,5 e 4,7 | 24% e 55% |
| | `4313-10` | 17,2 e 14,2 | 9,1 e 7,3 | 3,4 e 3,9 | 46% e 20% |
| Periferia com e sem corredor | `6000-10` | 16,0 e 20,3 | 4,2 e 3,9 | 2,5 e 2,4 | 12% e 12% |
| | `576C-10` | 9,4 e 10,7 | 10,3 e 9,8 | 7,1 e 8,2 | 6% e 8% |

Os números da `3459-10` não são confiáveis, pelo motivo abaixo.

## O sentido errado também distorce a espera

Um ônibus com o sentido trocado na API some do sentido em que está andando e deixa um buraco falso. Simulação: os veículos achados em `gold-velocidade-2026-12-20.md` foram postos no outro sentido, com a distância espelhada na proporção do comprimento.

| Linha e sentido | Velocidade, hoje e simulada | Espera, hoje e simulada | Buracos, hoje e simulados |
|---|---|---|---|
| `3459-10`, 0 | 14,5 e 14,1 | 18,1 e 8,9 | 24% e 13% |
| `3459-10`, 1 | 5,6 e 12,7 | 22,6 e 22,6 | 55% e 51% |
| `4313-10`, 0 | 17,2 e 17,2 | 9,1 e 8,7 | 46% e 42% |
| `4313-10`, 1 | 14,2 e 15,1 | 7,3 e 7,3 | 20% e 20% |

Espelhar a distância é uma aproximação: a ida e a volta não passam pelas mesmas ruas. Serve pra ver o tamanho do efeito, não como número final. A espera da `3459-10` sentido 1 não muda, e a causa dela não foi investigada.

## Custo

- Gravados no G5: cerca de 3,2 MB, contando tabelas refeitas.
- Projeção grosseira pras 24 h: perto de 0,9 GB por `dbt build` em `stop_passages` e `headways`, além de cerca de 1 GB da carga. Medir no G9.
- Refazer `route_wait_hourly` muda os últimos dígitos, pela ordem das somas. O G8 precisa arredondar ou comparar com tolerância.

## Scripts

Duplas, no BigQuery:

```sql
with s as (select route_id,direction_id,3.6*sum(distance_m)/sum(duration_secs) kmh from peabiru_amostra_2026_12_18.route_speed_hourly group by 1,2),
w as (select route_id,direction_id,sum(headway_sq_sum)/sum(headway_sum_secs)/120 espera,sum(scheduled_product_sum)/sum(headway_sum_secs)/120 plan,100*sum(bunched_count)/sum(headway_count) colados,100*sum(gap_count)/sum(headway_count) buracos from peabiru_amostra_2026_12_18.route_wait_hourly group by 1,2)
select route_id,direction_id,round(kmh,1) kmh,round(espera,1) espera,round(plan,1) plan,round(colados) colados,round(buracos) buracos from s join w using(route_id,direction_id) order by 1,2
```

Simulação, da raiz do projeto com `uv run python`:

```python
import pathlib,sys,dataclasses
sys.path.insert(0,'tests')
from gold import expected as e
import duckdb
R=['3459-10','4313-10']
r=e.read_run(pathlib.Path('data/silver/amostra-2026-12-18'),pathlib.Path('data/reference'),routes=R)
x=r.readings; rd=r.route_directions
c=duckdb.connect()
c.execute("""create table bad as with m as (select vehicle_id,route_id,direction_id,
 distance_along_m-lag(distance_along_m) over (partition by vehicle_id,route_id,direction_id order by captured_at) d from x)
select vehicle_id,route_id,direction_id from m group by all
having -sum(d) filter(d<0 and d>-3000)>2000 and -sum(d) filter(d<0 and d>-3000)>2*coalesce(sum(d) filter(d>0 and d<3000),0)""")
k=c.execute("""
with f as (select 'flip'||x.vehicle_id||x.route_id||x.direction_id as trip0, x.vehicle_id,x.route_id,1-x.direction_id direction_id,x.captured_at,
  (1-x.distance_along_m/a.length_m)*b.length_m distance_along_m,x.corridor_id
 from x join bad using(vehicle_id,route_id,direction_id) join rd a on a.route_id=x.route_id and a.direction_id=x.direction_id
 join rd b on b.route_id=x.route_id and b.direction_id=1-x.direction_id),
g as (select *, sum(case when j<-3000 then 1 else 0 end) over (partition by trip0 order by captured_at) n from
 (select *, distance_along_m-lag(distance_along_m) over(partition by trip0 order by captured_at) j from f))
select trip0||n as trip_id,vehicle_id,route_id,direction_id,captured_at,distance_along_m,corridor_id from g
union all by name select trip_id,vehicle_id,route_id,direction_id,captured_at,distance_along_m,corridor_id from x anti join bad using(vehicle_id,route_id,direction_id)""").df()
for n,q in (('hoje',r),('corrigido',dataclasses.replace(r,readings=k))):
    s=e.speeds(q).route_speed_hourly; w=e.waits(q).route_wait_hourly
    for (l,d),g in s.groupby(['route_id','direction_id']):
        h=w[(w.route_id==l)&(w.direction_id==d)]
        print(n,l,d,'kmh %.1f espera %.1f plan %.1f n %d buracos %.0f%%'%(e.speed_kmh(g),e.average_wait_secs(h)/60,e.scheduled_wait_secs(h)/60,h.headway_count.sum(),100*h.gap_count.sum()/h.headway_count.sum()))
```
