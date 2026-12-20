# Evidência: sentido errado na API e a espera da `3459-10`, 2026-12-20

Investigação sobre a silver da amostra de 2 h `amostra-2026-12-18` (13:13 às 15:13). Nada no código mudou: a correção foi simulada fora da silver, com as funções dela, e o gold foi recalculado pelo gabarito (`tests/gold/expected.py`). Os scripts estão no fim. Onde está escrito "supõe", não há medição por trás.

## O que acontece

A posição que a API entrega já vem colada no traçado do sentido que ela informa: 99,9% das leituras estão a menos de 1 mm dele. Quando o sentido está errado, o ônibus anda no traçado do outro sentido, a API cola a posição no traçado errado, e a distância na rota recua.

Três casos da `3459-10`:

- `31933`: informa o sentido 1 as 2 h, mas anda o sentido 0 do quilômetro 4,4 ao 32,1. Na silver, recua 26 km e abre 38 viagens.
- `31849`: informa o sentido 1 o tempo todo. De 13:13 a 14:06 anda o sentido 0 até o Pq. D. Pedro II; no terminal vira e passa a andar o sentido 1, e aí a API está certa. O erro dura uma viagem.
- `31830`: informa o sentido 0, anda nele até o km 15,6, para 15 min e volta pelo sentido 1 sem a API mudar. É um retorno no meio da linha.

Medido: o erro quase nunca é do veículo o tempo todo. Ele dura um trecho e termina num terminal, num buraco de dados ou no fim da coleta.

| Como o trecho errado começa e termina | Trechos | Leituras | Mediana |
|---|---|---|---|
| Termina chegando ao terminal (a API trocou de sentido antes da hora) | 165 | 4.486 | 3,1 km, 12 min |
| Começa saindo do terminal (a API não trocou ao virar) | 81 | 3.466 | 5,6 km, 31 min |
| Do terminal ao terminal, uma viagem inteira | 14 | 728 | 9,0 km, 35 min |
| Nenhuma das pontas num terminal | 170 | 5.029 | 3,6 km, 16 min |

"Terminal" aqui é a ponta do traçado, a até 1 km ou 10% dele. Dos 361 veículos afetados, a mediana tem 31% das leituras trocadas, e só 25 têm mais de 90%.

No terminal, a leitura parada às vezes cai no começo de um traçado e às vezes no fim do outro, porque os dois se tocam ali. Isso gera recuos curtos, de dezenas de metros, que não são sentido errado e a regra não troca.

## A regra proposta

Em linguagem simples: um trecho do veículo vai pro outro sentido quando, nele, o ônibus anda pelo menos 1 km pra frente no traçado do outro sentido, em pelo menos 4 leituras, numa velocidade possível, e esse caminho explica as leituras muito melhor que o sentido informado.

1. Cada leitura é localizada nos dois traçados da linha: o do sentido informado e o do outro (`progress.locate_readings` com o sentido trocado).
2. Trecho: leituras seguidas do mesmo veículo, linha e sentido informado, sem buraco de mais de `TRIP_MAX_GAP_S` nem salto. A mudança de sentido da API sempre separa trechos.
3. Em cada trecho, uma busca de menor custo (Viterbi, como a emenda de 2026-12-19 no ADR 0012) escolhe, leitura a leitura, entre o sentido informado e o outro. Custo de um movimento: os metros de recuo no traçado escolhido, mais os metros acima de 120 km/h. Trocar de sentido custa 500 m na entrada e 500 m na saída, mesmo nas pontas do trecho. No outro sentido, cada leitura a mais de 50 m do traçado dele custa 10 por metro além desses 50.
4. Evidência mínima, por trecho trocado: avanço líquido de pelo menos 1.000 m no outro traçado, pelo menos 4 leituras e velocidade média de até 60 km/h. Trecho que não passa volta ao sentido informado.
5. O trecho trocado recebe o sentido e a distância na rota do outro traçado, calculada a partir da posição, e não espelhada. Leitura dele a mais de `OFF_ROUTE_M` do traçado certo vai pra quarentena como `off_route`.

Exemplo: no `31849`, as 69 leituras de 13:13 a 14:06 ficam com o sentido 0 e a distância vai de 13,7 a 32,7 km, pra frente. As de 14:07 em diante continuam no sentido 1. Na silver de hoje, esse trecho está espalhado em 25 viagens. Com a regra, fica em 2, porque uma leitura das 14:00, longe do outro traçado, fica no sentido informado e parte a viagem.

## Quantos são

Amostra inteira, 1.695.908 leituras com viagem.

| | Com a regra |
|---|---|
| Leituras trocadas | 13.709 (0,81%) |
| Das quais vão pra quarentena por ficar a mais de 50 m do traçado certo | 317 (`off_route` passaria de 0,005% pra 0,023%, limite 0,1%) |
| Veículos | 361 de 9.975 |
| Linhas e linhas-sentido | 217 e 248 |
| Viagens da silver tocadas | 3.830 |
| Trechos trocados | 430 |
| Viagens no total | de 37.997 pra 34.909 |
| Viagens abertas por recuo | de 4.890 pra 1.458 |
| Viagens completas | de 6.083 pra 6.102 |

Nas 10 linhas do ADR 0007 só três têm leituras trocadas: `3459-10` (571, em 7 veículos), `4313-10` (221) e `6450-10` (25).

## Alternativas comparadas

Sem gabarito de sentido, os falsos positivos e negativos foram medidos por sinais indiretos:

- Falso positivo provável: movimento de leitura trocada que, já no sentido corrigido, recua mais de 30 m.
- Falso negativo provável: o que sobra de sequências de 4 ou mais recuos seguidos, a medida usada em `silver-2026-12-19.md` [15], que no sentido certo não deveriam existir.

| Critério | Leituras trocadas | Veículos | Trocadas que recuam | Trocadas que avançam | Recuos em sequência que sobram | Viagens abertas por recuo |
|---|---|---|---|---|---|---|
| Hoje, sem correção | 0 | 0 | | | 11.967 | 4.890 |
| A: veículo, linha e sentido inteiros (critério do `gold-velocidade`) | 10.699 | 123 | 459 | 4.536 | 7.829 | 3.575 |
| B: cadeias de 4 viagens abertas por recuo, 2 km pra trás ([12] da silver) | 13.138 | 208 | 572 | 8.066 | 4.237 | 2.490 |
| Proposta, 1.000 m | 13.392 | 361 | 39 | 10.620 | 911 | 1.458 |
| Proposta, 500 m | 13.569 | 379 | 42 | 10.729 | 819 | 1.414 |
| Proposta, 2.000 m | 12.325 | 292 | 35 | 9.932 | 1.634 | 1.647 |
| Proposta, 3.000 m | 11.147 | 232 | 29 | 9.057 | 2.504 | 1.906 |
| Proposta, troca a 250 m | 13.426 | 365 | 38 | 10.636 | 897 | 1.453 |
| Proposta, troca a 1.000 m | 12.415 | 294 | 36 | 9.999 | 1.569 | 1.633 |

Contagens depois da quarentena das leituras longe do traçado certo. A e B erram mais porque trocam blocos inteiros: a parte em que o ônibus já estava certo passa a recuar. Baixar o custo de troca pra 250 m quase não muda nada. Subir pra 1.000 m deixa de fora trechos curtos, como subir o avanço mínimo.

Conferência a olho, em trechos sorteados antes do filtro de evidência (pontos e sequência de cada um):

| Avanço no outro traçado | Parecem sentido errado de verdade |
|---|---|
| 500 a 1.000 m (ficam de fora) | 3 de 6 |
| 1.000 a 1.500 m | 6 de 8 |
| 1.500 a 2.000 m | 6 de 6 |
| 2.000 a 3.000 m | 8 de 8 |
| mais de 3.000 m | 5 de 5 |

Os dois falsos da faixa de 1.000 a 1.500 m são posições que pulam pra frente e pra trás, um perto do terminal e outro no meio da linha. Quatro trechos acima de 60 km/h, não conferidos a olho, saem pelo limite de velocidade.

Sinal independente do recuo: em 250 dos 430 trechos (62% das leituras), as duas pontas se explicam por um terminal do traçado certo ou pela borda do trecho (buraco, salto, troca de linha, começo ou fim da coleta). Em 163, uma ponta fica no meio do traçado, como o retorno do `31830`. Em 17, nenhuma. Não há como confirmar esses 180 com os dados da API. Nas linhas cortadas (ADR 0017), só 58 das 1.215 leituras trocadas estão perto do ponto de corte (medido antes do limite de 60 km/h), então o corte não explica as trocas.

O que sobra sem correção (911 recuos em sequência, em 182 veículos) tem recuo mediano de 509 m: quase tudo é troca antecipada a menos de 1 km do terminal, ruído no terminal e veículos que circulam num laço curto, como o `68279`.

## Casos que a regra não pode estragar

| Caso | O que acontece | Na amostra |
|---|---|---|
| Linha circular | foi cortada em ida e volta (ADR 0017); vale o mesmo que pra linha cortada | sem troca suspeita |
| Linha cortada | as metades são os dois traçados | 9,2% das leituras trocadas, contra 10,9% da amostra; só 58 perto do corte |
| Ida e volta na mesma rua | o ônibus certo avança no próprio traçado e recua no outro, então a busca não troca | "trocadas que recuam" fica em 39 movimentos |
| Manobra no terminal | recua dezenas de metros, abaixo dos 1.000 m | não trocada |
| Ônibus parado | não avança em nenhum dos dois | não trocado |
| Recuo curto por ruído | abaixo de 1.000 m | não trocado |
| Poucas leituras | menos de 4 no trecho | não trocado |
| Troca legítima de sentido | a API muda, e cada sentido informado é um trecho separado | não trocada |
| Linha sem o outro sentido no GTFS | não há o que trocar, a regra não se aplica | nenhuma na amostra: toda linha-sentido com leitura tem o outro |
| Veículo que informa um sentido só e faz ida e volta (`32244`) | corrigido em parte: 2 de 3 trechos | |

## Efeito no gold

Distância recalculada no traçado certo a partir da posição, viagens refeitas com `trips.build_trips` e corredor com `corridors.assign_corridors`. "Hoje" é a mesma conta sem trocar nada, e bate com a silver (37.997 viagens, 6.083 completas) e com `gold-espera-2026-12-20.md`.

| Linha e sentido | Velocidade, hoje e com a regra | Espera, hoje e com a regra | Planejada | Buracos, hoje e com a regra |
|---|---|---|---|---|
| `6450-10`, 0 | 16,0 e 16,2 | 6,6 e 6,6 | 3,3 | 15% e 15% |
| `6450-10`, 1 | 13,9 e 14,0 | 10,4 e 9,9 | 3,8 | 17% e 17% |
| `3459-10`, 0 | 14,5 e 15,4 | 18,1 e 13,5 | 4,5 | 24% e 16% |
| `3459-10`, 1 | 5,6 e 13,8 | 22,6 e 20,6 | 4,7 | 55% e 53% |
| `4313-10`, 0 | 17,2 e 18,1 | 9,1 e 8,9 | 3,4 | 46% e 41% |
| `4313-10`, 1 | 14,2 e 15,8 | 7,3 e 7,1 | 3,9 | 20% e 17% |

As outras sete linhas não mudam na primeira casa decimal.

| Rede | Hoje | A | B | Proposta |
|---|---|---|---|---|
| Velocidade | 13,16 km/h | 13,25 | 13,33 | 13,39 |
| Espera média | 13,12 min | 13,05 | 13,03 | 13,00 |
| Intervalos | 408.757 | | | 415.226 |
| Velocidade em corredor e fora | 15,92 e 12,69 | | | 16,08 e 12,93 |

Por linha-sentido, a velocidade muda mais de 10% em 120 de 2.083, e a espera em 67 de 2.064. A espera cai em 85 e sobe em 14 (mais de 5%). Ela sobe quando o ônibus devolvido ao sentido certo revela um buraco que antes não aparecia: na `2756-10` sentido 0, o `32395` passa às 15:00 depois de 95 min sem ônibus, e a espera vai de 14,8 pra 36,1 min.

A simulação anterior (`gold-espera-2026-12-20.md`) dava 8,9 min de espera na `3459-10` sentido 0. Ela trocava o veículo inteiro e espelhava a distância, então a parte em que o ônibus estava certo virava passagem falsa no outro sentido. Com a regra, 13,5.

## O que a regra não resolve

- Troca antecipada a menos de 1 km do terminal. Pesa pouco: a velocidade já descarta 500 m de cada ponta.
- Os 593 recuos que voltam logo e os veículos que alternam entre duas linhas (`silver-2026-12-19.md`).
- Posição congelada (ver a `3459-10` abaixo).
- Linha sem o outro sentido no GTFS, se aparecer nas 24 h.
- A espera da `3459-10` sentido 1.
- É medido em 2 h de começo de tarde. Madrugada e pico ficam pra coleta de 24 h.

## Onde entraria

- Silver: etapa nova entre a distância na rota (3) e o salto e a viagem (4 e 5), dentro do processamento por parte, porque só olha um veículo de cada vez. Precisa do buraco e do salto pra montar o trecho, que hoje só existem dentro de `trips.build_trips`, então o `link_readings` passaria a ser chamado antes.
- Colunas: `direction_id` passa a ser o sentido corrigido, e `reported_direction_id` guarda o da API, em `readings.parquet` e `quarantine.parquet`. Em `trips.parquet`, `is_direction_corrected`. O relatório de qualidade conta leituras, trechos e veículos corrigidos.
- Custo: localizar cada leitura duas vezes leva uns 20 s a mais na amostra, uns 4 min nas 24 h. A busca leva menos de 1 s.
- Gold: nenhum modelo muda, porque ele só usa `direction_id`. O contrato da carga muda de sentido: `direction_id` deixa de ser o da API. Carregar `reported_direction_id` é opcional, útil pra auditar e pro replay.
- Documentos: ADR novo (corrigir o sentido da API na silver), com emenda no ADR 0011, que diz que o sentido vem da API. `SPEC-silver` (etapa, colunas, configuração e critério de avanço), `SPEC-gold` (sai de "fora do escopo"), glossário (sentido informado e sentido corrigido), `pendencias.md`.
- Tamanho: uma tarefa da silver com TDD, de meio dia a um dia, mais rodar a amostra, conferir os números e refazer o gold das 10 linhas (cerca de 3 MB gravados no sandbox).

## A espera da `3459-10` sentido 1

Medido, já com a regra aplicada:

- A linha tem 41 veículos na amostra. 15 ficam parados a janela inteira: 13 no terminal Itaim Paulista e 2 no Pq. D. Pedro II [b]. Rodando de verdade no sentido 1 (mais de 1 km em 30 min) são de 6 a 10 por meia hora, e no sentido 0, de 11 a 15 [a].
- O GTFS planeja 8 a 12 min entre ônibus de cada sentido nessas horas, e a viagem leva 2 h 30 (sentido 0) e 2 h 45 (sentido 1). Isso pede de 13 a 21 ônibus rodando em cada sentido.
- Saídas do Pq. D. Pedro II no sentido 1: 13:47, 14:05, 14:11, 14:19 (duas) e 14:24 [c]. Às 13:13, o ônibus mais perto do começo (`31966`) estava no km 8,8, e pela velocidade da linha saiu por volta de 12:40. Ninguém saiu dali até 13:47. Esse buraco anda pela linha: 72 a 75 min entre os pontos 17 e 39, 50 a 60 min entre 40 e 48, e uns 35 min do 49 ao 88.
- São 270 intervalos em 88 pontos, 3 por ponto. Os de 30 min ou mais são 39% dos intervalos e 88% da soma dos quadrados, que é o que manda na espera.
- Nenhum veículo troca de linha [d]. A quarentena tem 14 leituras da linha, todas por salto [e]. As 47 viagens do sentido 1 têm passagem em todos os pontos que cobriram: nada some no meio do traçado.
- `31963` e `31967` ficam no Pq. D. Pedro II, na mesma coordenada, de 13:13 às 15:11, e aparecem em Itaim Paulista, 25 km adiante, às 15:13 e 15:11 [f]. Na rede, 174 saltos vêm depois de 20 min ou mais parado, e em 121 a distância bate com ter rodado de 8 a 40 km/h.
- A linha é a 7ª de 2.068 linhas-sentido na razão entre espera e planejada (4,4 vezes). A mediana da rede é 1,39. Não há diferença sistemática entre os sentidos 0 e 1.

Suposto: `31963` e `31967` tinham a posição congelada no Pq. D. Pedro II. Se rodavam, chegaram junto com o `31966`, que chega a Itaim às 15:10, e passaram nos pontos colados nele. Isso não muda a espera, porque um intervalo perto de zero não soma nada. Os 13 parados em Itaim parecem frota reservada fora do pico, ainda com o letreiro da linha. Dos 2 parados no Pq. D. Pedro II (`31106` e `31930`) não dá pra dizer nada.

Conclusão: é serviço real ralo e irregular nessa janela, não defeito nosso. Confiança média-alta. Pesa contra uma certeza maior: a janela de 2 h é mais curta que uma viagem, então cada ponto vê só 2 a 5 intervalos, e os buracos que começam antes ou terminam depois da coleta não entram. A coleta de 24 h mostra se é coisa do horário. O GTFS pode estar acima do que a SPTrans opera ao meio-dia, e esses dados não separam isso de ônibus faltando.

A posição congelada não é só da `3459-10` e não tem regra. Ela some com o ônibus do sentido em que ele roda e pode abrir buraco falso em outras linhas.

## Scripts

Pasta de trabalho fora do projeto. Rodam da raiz, em uns 2 min:

```
mkdir -p <pasta>
uv run python repetir.py <pasta>
```

`repetir.py`:

```python
"""Sentido trocado: deteccao, simulacao da silver e efeito no gold."""
import dataclasses, pathlib, sys

import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.insert(0, "tests")
from gold import expected as e
from peabiru.silver import corridors, progress, settings, trips

OUT = pathlib.Path(sys.argv[1])
SILVER = pathlib.Path("data/silver/amostra-2026-12-18")
REF = pathlib.Path("data/reference")
TEN = "6450-10,172R-10,5105-10,2730-10,6200-10,5300-10,3459-10,4313-10,6000-10,576C-10".split(",")
K, MIN_NET, MIN_N, MAX_KMH = 500.0, 1000.0, 4, 60.0
OA_M, OA_COST, EPS, VMAX = 50.0, 10.0, 1.0, 120 / 3.6

rd = gpd.read_parquet(SILVER / "route_directions.parquet")


def base():
    """Leituras com viagem, localizadas no tracado informado e no do outro sentido."""
    r = gpd.read_parquet(SILVER / "readings.parquet")
    r = r[r.trip_id.notna()].copy()
    r["x"], r["y"] = r.geometry.x, r.geometry.y
    r = pd.DataFrame(r.drop(columns="geometry"))
    o = r[["reading_id", "vehicle_id", "route_id", "direction_id", "captured_at", "x", "y"]].copy()
    o["direction_id"] = 1 - o.direction_id
    o = progress.locate_readings(o, rd)
    r["other_m"], r["other_away"] = o.distance_along_m.to_numpy(), o.distance_from_shape_m.to_numpy()
    r = r.sort_values(["vehicle_id", "captured_at"]).reset_index(drop=True)
    t = pd.read_parquet(SILVER / "trips.parquet", columns=["trip_id", "start_reason"])
    r = r.merge(t, on="trip_id", how="left")
    # trecho: viagens da silver encadeadas so por recuo (mesmo veiculo, linha e sentido
    # informado, sem buraco nem salto)
    r["stretch"] = (r.trip_id.ne(r.trip_id.shift()) & r.start_reason.ne("backward")).cumsum()
    r["t"] = (r.captured_at.dt.tz_localize(None) - pd.Timestamp(0)).dt.total_seconds()
    return r


def viterbi(b):
    """Estado 0: sentido informado. Estado 1: o outro. Menor custo por trecho."""
    st, t = b.stretch.to_numpy(), b.t.to_numpy()
    first = np.r_[True, st[1:] != st[:-1]]
    dt = np.r_[0, np.diff(t)]

    def cost(p):  # metros de recuo, mais metros acima de 120 km/h pra frente
        dd = np.r_[0, np.diff(p)]
        c = np.maximum(0, -dd) + np.maximum(0, dd - VMAX * np.maximum(dt, 1))
        c[first] = 0
        return c

    c0, c1 = cost(b.distance_along_m.to_numpy()), cost(b.other_m.to_numpy())
    e1 = np.minimum(EPS + OA_COST * np.maximum(0, np.nan_to_num(b.other_away.to_numpy(), nan=1e9) - OA_M), 1e7)
    lab = np.zeros(len(b), dtype=np.int8)
    starts = np.flatnonzero(first)
    for a, z in zip(starts.tolist(), np.r_[starts[1:], len(b)].tolist()):
        if z - a < 2:
            continue
        A0, A1 = 0.0, K + e1[a] - EPS
        back = np.zeros((z - a, 2), dtype=np.int8)
        for i in range(1, z - a):
            s00, s10 = A0 + c0[a + i], A1 + K + c0[a + i]
            s11, s01 = A1 + c1[a + i], A0 + K + c1[a + i]
            n0, back[i, 0] = (s00, 0) if s00 <= s10 else (s10, 1)
            n1, back[i, 1] = (s11, 1) if s11 <= s01 else (s01, 0)
            A0, A1 = n0, n1 + e1[a + i]
        s = 0 if A0 <= A1 + K else 1
        for i in range(z - a - 1, -1, -1):
            lab[a + i] = s
            s = back[i, s]
    return lab


def rule(b):
    """Troca so os trechos com evidencia: avanco liquido, leituras e velocidade."""
    lab = viterbi(b)
    st = b.stretch.to_numpy()
    seg = np.r_[True, (lab[1:] != lab[:-1]) | (st[1:] != st[:-1])].cumsum()
    g = pd.DataFrame({"seg": seg, "lab": lab, "o": b.other_m.to_numpy(), "t": b.t.to_numpy()})[lab == 1].groupby("seg")
    net, n, secs = g.o.last() - g.o.first(), g.size(), (g.t.last() - g.t.first()).clip(lower=1)
    ok = net[(net >= MIN_NET) & (n >= MIN_N) & (net / secs * 3.6 <= MAX_KMH)].index
    return (lab == 1) & np.isin(seg, ok)


def alternative_a(b):
    """Criterio do gold-velocidade: veiculo, linha e sentido inteiros."""
    d = b.groupby(["vehicle_id", "route_id", "direction_id"]).distance_along_m.diff()
    k = [b.vehicle_id, b.route_id, b.direction_id]
    fw = d.where((d > 0) & (d < 3000), 0).groupby(k).sum()
    bk = (-d).where((d < 0) & (d > -3000), 0).groupby(k).sum()
    bad = bk[(bk > 2000) & (bk > 2 * fw)].index
    return pd.MultiIndex.from_frame(b[["vehicle_id", "route_id", "direction_id"]]).isin(bad)


def alternative_b(b):
    """Consulta [12] da silver-2026-12-19: cadeias de 4 ou mais viagens abertas por recuo."""
    tr = pd.read_parquet(SILVER / "trips.parquet").sort_values(["vehicle_id", "started_at"])
    tr["chain"] = (tr.start_reason != "backward").cumsum()
    ends = b.groupby("trip_id").distance_along_m.agg(["first", "last"])
    tr = tr.join(ends, on="trip_id")
    c = tr.groupby("chain").agg(n=("trip_id", "size"), a=("first", "first"), z=("last", "last"))
    good = c[(c.n >= 4) & (c.z - c.a < -2000)].index
    return b.trip_id.isin(tr.trip_id[tr.chain.isin(good)]).to_numpy()


def simulate(b, flipped):
    """Refaz distancia na rota, viagens e corredor com o sentido corrigido."""
    x = b[["reading_id", "vehicle_id", "route_id", "direction_id", "captured_at", "x", "y"]].copy()
    x["direction_id"] = np.where(flipped, 1 - x.direction_id, x.direction_id)
    x = progress.locate_readings(x, rd).assign(flipped=flipped)
    x = x[x.distance_from_shape_m <= settings.OFF_ROUTE_M]  # o resto iria pra quarentena
    res = trips.build_trips(x.drop(columns="flipped"), rd, "sim")
    y = res.readings.assign(flipped=x.flipped.to_numpy())
    y = y[~y.is_undone_jump]
    y = corridors.assign_corridors(y, corridors.find_stretches(rd, gpd.read_parquet(REF / "corridors.parquet")))
    return y, res.trips


def gold(y):
    run = e.read_run(SILVER, REF)
    y = y[y.trip_id.notna()][["trip_id", "vehicle_id", "route_id", "direction_id", "captured_at", "distance_along_m", "corridor_id"]]
    run = dataclasses.replace(run, readings=y.assign(corridor_id=y.corridor_id.astype("float64")))
    return e.speeds(run).route_speed_hourly, e.waits(run).route_wait_hourly


b = base()
results = {}
for name, flipped in [("hoje", np.zeros(len(b), bool)), ("A", alternative_a(b)), ("B", alternative_b(b)), ("regra", rule(b))]:
    flipped = np.asarray(flipped) & (b.other_away.to_numpy() <= settings.OFF_ROUTE_M if name in ("A", "B") else True)
    y, tr = simulate(b, flipped)
    y.to_parquet(OUT / f"sim_{name}.parquet")
    s, w = gold(y)
    results[name] = (s, w)
    print(name, "trocadas", int(flipped.sum()), "veiculos", b.vehicle_id[flipped].nunique(),
          "viagens", len(tr), "abertas por recuo", int((tr.start_reason == "backward").sum()),
          "rede %.2f km/h espera %.2f min" % (e.speed_kmh(s), e.average_wait_secs(w) / 60))

for route in TEN:
    for d in (0, 1):
        line = []
        for name in ("hoje", "regra"):
            s, w = results[name]
            s = s[(s.route_id == route) & (s.direction_id == d)]
            w = w[(w.route_id == route) & (w.direction_id == d)]
            line.append("%.1f km/h %.1f min %.0f%%" % (e.speed_kmh(s), e.average_wait_secs(w) / 60, 100 * w.gap_count.sum() / w.headway_count.sum()))
        print(route, d, " | ".join(line))
```

As variantes da tabela de alternativas mudam `MIN_NET` e `K` no topo. Recuos em sequência e trocadas que recuam, sobre um `sim_<nome>.parquet` (DuckDB, com a tabela `y` lida dele):

```sql
WITH m AS (
  SELECT *, distance_along_m - lag(distance_along_m) OVER w AS dd, epoch(captured_at) - epoch(lag(captured_at) OVER w) AS dt,
    lag(route_id) OVER w AS pr, lag(direction_id) OVER w AS pdir
  FROM y WINDOW w AS (PARTITION BY vehicle_id ORDER BY captured_at)),
mv AS (FROM m WHERE pr = route_id AND pdir = direction_id AND dt < 120 AND abs(dd) BETWEEN 30 AND 1500),
g AS (SELECT *, sum((dd > 0)::INT) OVER (PARTITION BY vehicle_id, route_id, direction_id ORDER BY captured_at) AS grp FROM mv),
s AS (SELECT *, count(*) FILTER (dd < 0) OVER (PARTITION BY vehicle_id, route_id, direction_id, grp) AS nb FROM g)
SELECT (SELECT count(*) FROM s WHERE dd < 0 AND nb >= 4) AS recuos_em_sequencia,
  (SELECT count(*) FROM mv WHERE flipped AND dd < 0) AS trocadas_que_recuam,
  (SELECT count(*) FROM mv WHERE flipped AND dd > 0) AS trocadas_que_avancam;
```

`3459-10`, com `<pasta>` no lugar de `W`. Os colchetes do texto apontam pra estas consultas:

```sql
SET timezone = 'America/Sao_Paulo';
CREATE TABLE y AS FROM '<pasta>/sim_regra.parquet' WHERE route_id = '3459-10';
CREATE TABLE r AS SELECT reading_id, lon, lat FROM 'data/silver/amostra-2026-12-18/readings.parquet' WHERE route_id = '3459-10';
-- [a] rodando (mais de 1 km em 30 min) e parados, por sentido corrigido
SELECT direction_id, time_bucket(INTERVAL 30 MINUTE, captured_at) AS janela,
  count(*) FILTER (andou > 1000) AS rodando, count(*) FILTER (andou <= 1000) AS parados
FROM (SELECT vehicle_id, direction_id, time_bucket(INTERVAL 30 MINUTE, captured_at) AS captured_at,
        max(distance_along_m) - min(distance_along_m) AS andou FROM y GROUP BY ALL)
GROUP BY ALL ORDER BY 1, 2;
-- [b] onde ficam os parados a janela inteira (Itaim Paulista a leste de -46,4, Pq. D. Pedro II a oeste de -46,6)
SELECT vehicle_id, round(median(lon), 3) AS lon, round(median(lat), 3) AS lat
FROM y JOIN r USING (reading_id)
WHERE vehicle_id IN (SELECT vehicle_id FROM y GROUP BY 1 HAVING max(distance_along_m) - min(distance_along_m) < 300 AND count(*) > 100)
GROUP BY 1 ORDER BY 2;
-- [c] saídas do Pq. D. Pedro II no sentido 1
SELECT vehicle_id, strftime(min(captured_at), '%H:%M') AS saiu
FROM y WHERE direction_id = 1 AND trip_id IS NOT NULL GROUP BY vehicle_id, trip_id
HAVING min(distance_along_m) < 500 AND max(distance_along_m) > 2000 ORDER BY 2;
-- [d] os veículos da linha em outra linha
SELECT DISTINCT route_id FROM '<pasta>/sim_regra.parquet' WHERE vehicle_id IN (SELECT vehicle_id FROM y);
-- [e] quarentena da linha
SELECT reason, count(*) FROM 'data/silver/amostra-2026-12-18/quarantine.parquet' WHERE route_id = '3459-10' GROUP BY 1;
-- [f] os últimos minutos dos parados no Pq. D. Pedro II
SELECT vehicle_id, strftime(captured_at, '%H:%M:%S') AS t, round(distance_along_m) AS d FROM y
WHERE vehicle_id IN ('31963', '31967') AND captured_at > '2026-12-18 15:09:00-03' ORDER BY 1, captured_at;
```

Os intervalos por ponto, a razão entre espera e planejada na rede e os saltos depois de 20 min parado saíram de consultas descartáveis sobre as mesmas saídas, que não estão aqui.

## Na silver, com o mínimo de 1.500 m (S10)

Aprovado pelo Romualdo com 1.500 m de avanço mínimo (ADR 0018). A investigação refeita com esse valor e a silver nova dão:

| | Investigação a 1.500 m | Silver nova |
|---|---|---|
| Leituras trocadas | 13.144 | 13.144 (12.831 válidas, 312 `off_route`, 1 `impossible_jump`) |
| Veículos | 322 | 322 |
| Viagens | 34.952 | 34.953 |
| Abertas por recuo | 1.542 | 1.542 |
| Recuos em sequência que sobram | 1.235 | 1.235 |

A viagem a mais é do veículo `36060`, cuja posição pisca entre dois lugares a 3 km um do outro: com uma leitura trocada na quarentena, a silver julga os saltos de novo entre as que ficaram, como manda o spec.

Relatório de qualidade da amostra: `off_route` de 0,0046% pra 0,023% (limite 0,1%), viagens de 37.997 pra 34.953, abertas por recuo de 4.890 pra 1.542. Rodar duas vezes, e com 7 ou 16 partes, dá o mesmo resultado byte a byte. Tempo de 43,8 pra 51,7 s, memória igual.

Pelo gabarito, a velocidade da rede vai de 13,16 pra 13,39 km/h e a espera média de 13,12 pra 13,00 min. Nas 10 linhas, mudam só `3459-10` (velocidade do sentido 1 de 5,6 pra 13,8 km/h, espera do sentido 0 de 18,1 pra 13,5 min), `4313-10` e `6450-10`.

Na coleta `teste-previsoes-2026-12-18`, a silver continua aprovada e as previsões saem idênticas: 853 leituras trocadas em 65 veículos.
