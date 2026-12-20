# Evidência: conferência dos números do gold, 2026-12-20

Os indicadores do gold são calculados duas vezes, por caminhos separados, e os resultados precisam bater. Este documento registra como a conferência funciona, o que já foi conferido e os primeiros achados.

## Como funciona

1. A exploração (`gold-exploracao-2026-12-20.md`) mediu a amostra em DuckDB, pra escolher as regras.
2. As regras foram escritas no `SPEC-gold`.
3. O G2 (`tests/gold/expected.py`) refez a conta em DuckDB a partir do texto do spec. É o gabarito.
4. O dbt vai fazer a mesma conta no BigQuery, e os testes vão comparar com o gabarito. **Ainda não foi feito**: entra nas tarefas G4, G5 e G9.

Um teste comum confere se o código faz o que quem escreveu quis. Ele não pega uma regra mal entendida, porque o teste nasce do mesmo entendimento. Com duas contas escritas separadamente a partir do spec, a regra mal entendida aparece como diferença. O limite: se o próprio spec estiver errado, as duas erram juntas.

O gabarito também é testado, com viagens pequenas de resposta calculada à mão (recuo, passagem repetida, minuto 59, hora sem operação, linha cortada, traçado menor que 5 km).

## O que já bateu

Amostra `amostra-2026-12-18` inteira, 2 h de uma tarde:

| Medida | Exploração | Gabarito (G2) |
|---|---|---|
| Velocidade | 13,16 km/h | 13,16 km/h |
| Movimentos acima de 120 km/h, retirados | 1.192 | 1.192 |
| Passagens | 491.704 | 491.704 |
| Passagens repetidas | 3.387 | 3.387 |
| Intervalos na conta da espera | 408.779 | 408.757 |
| Espera média | 13,1251 min | 13,1226 min |
| Espera planejada | 9,2014 min | 9,1978 min |

A diferença na espera tem causa conhecida: 22 intervalos atravessam uma hora sem operação da linha. A exploração os contava, e o spec manda tirar. Com eles de volta, o gabarito dá os números da exploração, e há um teste pra isso.

Escrever o gabarito também mostrou duas regras que o spec não definia: em que hora conta um movimento que cruza a hora cheia, e a falta da data nas tabelas por hora, que numa coleta de 24 h misturaria a mesma hora de dois dias. As duas foram fechadas no spec antes de existir código no BigQuery.

## Primeiros achados

- A espera média foi 43% maior que a planejada: 13,1 contra 9,2 minutos.
- Nos corredores, os ônibus andaram a 15,9 km/h. Fora deles, a 12,7.
- 8,4% dos intervalos foram de ônibus colados (menos de 25% do planejado), e 11,3% foram buracos (mais do dobro).

Por que a espera sobe sem faltar ônibus: com dois intervalos de 10 minutos, quem chega a qualquer momento espera 5 em média. Com um de 2 e outro de 18, espera 8,2, porque é mais provável chegar durante o intervalo longo.

Depois desta conferência, os recuos acima de 120 km/h também passaram a sair da velocidade: os retirados foram de 1.192 pra 1.213, e a velocidade continua em 13,16 km/h.

São 2 h de uma tarde só, então estes números não vão pro README. Os de lá saem da coleta de 24 h. A diferença entre corredor e fora dele também não prova que o corredor é a causa: as vias são diferentes.

## Como repetir

`uv run pytest tests/gold` confere os números da amostra. Os testes dela são pulados se `data/silver/amostra-2026-12-18/` não existir, porque os dados ficam fora do git. Os achados saem deste script, rodado da raiz do projeto com `uv run python`:

```python
import pathlib,sys
sys.path.insert(0,'tests')
from gold import expected as e
r=e.read_run(pathlib.Path('data/silver/amostra-2026-12-18'),pathlib.Path('data/reference'))
s=e.speeds(r);w=e.waits(r);c=s.corridor_speed_hourly;h=w.route_wait_hourly
i=c.corridor_id.isna()
print('kmh',e.speed_kmh(s.route_speed_hourly),'corredor',e.speed_kmh(c[~i]),'fora',e.speed_kmh(c[i]))
print('rapidos',s.route_speed_hourly.too_fast_count.sum(),'mov',s.route_speed_hourly.movement_count.sum())
print('passagens',len(w.stop_passages),'rep',w.stop_passages.is_repeated.sum())
a,p=e.average_wait_secs(h)/60,e.scheduled_wait_secs(h)/60
n=h.headway_count.sum()
print('espera',a,p,a/p-1,'n',n,'colados',h.bunched_count.sum()/n,'buracos',h.gap_count.sum()/n)
```
