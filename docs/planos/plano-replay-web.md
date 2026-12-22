# Plano: replay-web

Spec: `docs/spec/SPEC-replay-web.md`. Tarefas: `docs/planos/tarefas-replay-web.md`. Protótipo com dados reais: `referencias/prototipo/` (fora do git, serve de consulta, não de base de código).

## Visão geral

Duas metades. Em Python, o `peabiru export-replay` transforma o gold em arquivos pequenos que o navegador abre rápido. Em TypeScript, o site desenha esses arquivos sobre o mapa e mostra o painel. O maior risco é o tamanho: a trilha pelo traçado pode inflar os arquivos, então ela é medida logo no começo, antes de o site depender do formato. O critério de aceite é o replay das 24 h rodar sem buraco na troca de hora e os números do painel baterem com o DuckDB.

## Grafo de dependências

```
W1 o que o site precisa no gold         W4 indicadores e referência    W5 esqueleto do site
 └── W2 export-replay: formato e horas        │                          │
      └── W3 trilha pelo traçado (mede) ──────┼──────────────────────────┤
           └── W6 decodificador no worker ────┼──────────────────────────┘
                └── W7 replay no mapa         │
                     ├── W8 cor e visual      │
                     ├── W9 painel e tempo ───┘
                     └── W10 dica do ônibus
W11 celular        (depende de W9)
W12 busca de linha (depende de W8 e W9)
W13 conferência no navegador e evidência (depende de W11 e W12)
W14 página "como funciona" e W15 publicação: depois do README e da coleta de 24 h no gold
```

## O que falta no gold

Tudo que o site usa passa pelo gold (ADR 0015): o `export-replay` lê só `data/gold/<run_id>/`. Hoje faltam três coisas, e a W1 traz as três:

| Dado | Pra quê | Como entra no gold |
|---|---|---|
| Distância ao longo do traçado de cada ponto | Inserir os vértices do traçado entre duas leituras e marcar o ônibus na ponta da linha | `distances_m` no `replay_trips`, alinhado com `instants`, a partir da `distance_along_m` da silver |
| Traçado exato, com a distância de cada vértice | Os vértices inseridos | Em `route_directions`, como arrays de números (`shape_lons`, `shape_lats`, `shape_distances_m`) e não como `GEOGRAPHY`, que o BigQuery altera na carga (`docs/evidencias/gold-carga-2026-12-20.md`). Sai da silver, em WGS 84 |
| Destino (`headsign`) | Dica do ônibus e busca | Em `route_directions`, vindo da referência na carga |

Isso muda o contrato da carga (`src_route_directions` ganha as colunas) e pede recarregar a amostra no sandbox: alguns MB dos 10 GiB.

## Decisões deste plano

- **Ponta da linha calculada no Python.** Cada ponto leva um byte de marca (na ponta ou não), com a mesma regra do gold: 500 m de cada ponta, ou 10% em traçado menor que 5 km. Repetido em longas sequências, o gzip quase apaga o custo. O navegador não precisa conhecer o traçado.
- **Soma sobre soma no Python.** O `indicators.json` já sai com as 24 horas da cidade somadas, conferidas em pytest contra uma conta separada em DuckDB. No TypeScript sobra só a cor relativa à hora, que tem teste em vitest.
- **Trilha pelo traçado decidida por medida.** A W3 mede três versões nas 2 h da amostra: só as leituras, todos os vértices do traçado entre elas, e só os vértices que se afastam mais de 15 m da reta. Entre as que tiram as cordas, fica a menor e mais simples, desde que a projeção das 24 h caiba nos 100 MB (decidido em 2026-12-22). Se a diferença de tamanho for pequena, a mais simples ganha.
- **Salto fica marcado no arquivo, não no site.** Trecho acima de 120 km/h (o limite do gold) não recebe vértices e leva uma marca de quebra, pra a trilha não riscar o quarteirão.
- **Metrô e CPTM vêm dos tiles.** O `reference.json` leva só os corredores do `referencia-gis`, simplificados.
- **O protótipo é consulta.** Ele está aprovado: estilo do mapa, cores, tamanho do ônibus e os tons do lento e da ponta saem dele. O código do site é escrito do zero, com testes.
- **Movimento reduzido.** Com a preferência ligada no sistema, o replay abre rodando na menor velocidade (60x), decidido em 2026-12-22.

## Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Vértices do traçado estourarem os 100 MB | Alto: muda o formato | W3 mede antes do site depender do formato, e a versão "só onde se afasta" é a reserva |
| Recarregar a amostra no sandbox | Baixo: alguns MB dos 10 GiB | Recarregar só `src_route_directions` se a carga permitir, e anotar o consumo, como no gold |
| `TripsLayer` lento no pico, com milhares de ônibus | Médio | Atributos binários desde a W7 e medida de quadros por segundo na W13 |
| Cloudflare Pages servir o `.gz` com `Content-Encoding` e o navegador abrir duas vezes | Médio | A W6 detecta pelo cabeçalho mágico do gzip antes de descomprimir; testar no deploy (W15) |
| Mudança de CI e conta no Cloudflare | Bloqueia a W15 | Precisam do Romualdo (pendências) |

## Paralelização

W1, W4 e W5 começam juntas: dbt, Python do painel e site não compartilham arquivo. W2 e W4 mexem em `cli.py`, então a segunda a terminar integra por cima da primeira. Depois da W7, W8, W9 e W10 mexem em arquivos diferentes do `site/src/`, mas todas tocam o módulo do mapa: rodar em `worktree` e integrar uma de cada vez. Na dúvida, vale a regra de `orquestracao.md`.
