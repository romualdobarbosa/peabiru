# Tarefas: replay-web

Plano: `docs/planos/plano-replay-web.md`. Spec: `docs/spec/SPEC-replay-web.md`. Marque `[x]` ao concluir.

Verificação padrão de toda tarefa: `uv run pytest -m "not integration and not bigquery"` e `uv run pre-commit run -a`. Nas tarefas do site, também `npm run build`, `npm test` e `npm audit` (zerado) dentro de `site/`. Regra de domínio entra por TDD: o teste vem antes do código.

Tudo é desenvolvido com a amostra `amostra-2026-12-18`. Nenhuma tarefa consulta a API nem liga cobrança.

## Fase 1: dados

### - [x] W1: O que o site precisa no gold (M)

- [x] `replay_trips` ganha `distances_m`, alinhado com `instants`, e o teste de alinhamento cobre os quatro arrays.
- [x] `route_directions` ganha `headsign` e o traçado exato da silver como arrays de números (`shape_lons`, `shape_lats`, `shape_distances_m`), em WGS 84. Um vértice conhecido cai no lugar certo, inclusive nos cinco traçados que o BigQuery altera.
- [x] Contrato da carga atualizado no `plano-gold.md`, com teste no `peabiru load`.
- [x] A amostra foi recarregada e o `export-gold` rodado de novo. O consumo dos 10 GiB está anotado.
- [x] `SPEC-gold` atualizado com as colunas novas.

Arquivos: `src/peabiru/gold/load.py`, `tests/gold/test_load.py`, `dbt/models/replay/`, `dbt/models/map/`, `dbt/models/sources.yml`, `docs/spec/SPEC-gold.md`, `docs/planos/plano-gold.md`, `docs/evidencias/gold-2026-12-20.md` (consumo). Depende de: nada.

### - [x] W1b: Janela, corredores e destino da volta no gold (S)

Aprovada pelo Romualdo em 2026-12-22, depois da W1.

- [x] O `export-gold` grava a janela da coleta no manifesto, pela chegada do primeiro e do último snapshot.
- [x] `src_corridors` ganha o traçado, e o gold ganha a tabela `corridors`.
- [x] A volta das linhas cortadas recebe como destino o outro lado do nome da linha, quando o nome tem dois lados e um deles é o destino da ida.

Arquivos: `src/peabiru/gold/`, `src/peabiru/reference/gtfs.py`, `src/peabiru/cli.py`, `dbt/models/map/`, `dbt/models/sources.yml`, os testes e os docs do gold. Depende de: W1.

### - [x] W2: `export-replay`: formato e horas (M)

- [x] `peabiru export-replay <run_id>` grava `manifest.json`, `routes.json` e os `trips-HH.bin.gz` do spec em `site/public/data/<run_id>/`.
- [x] Ida e volta da quantização com erro de no máximo meio passo, inclusive nos cantos da caixa.
- [x] Viagem que atravessa a virada da hora aparece nos dois arquivos, com um ponto de folga de cada lado.
- [x] Pontos fora da janela da coleta saem, e a viagem que fica sem ponto some.
- [x] Cada ponto leva a marca de ponta da linha, com a regra de 500 m ou 10% do gold.
- [x] `routes.json` traz linha, sentido e destino.
- [x] O manifesto traz tamanho e SHA-256 certos de cada arquivo e o manifesto do gold como origem. Falha no meio não deixa pasta que pareça completa.
- [x] Um arquivo pequeno de exemplo, gerado por este código, fica em `site/src/test/fixtures/` pra a W6.

Arquivos: `src/peabiru/replay/`, `src/peabiru/cli.py`, `tests/replay/`, `site/src/test/fixtures/`. Depende de: W1.

### - [x] W3: Trilha pelo traçado (M)

- [x] Entre duas leituras, os vértices do traçado do gold entram pela distância ao longo dele, com o instante interpolado.
- [x] Trecho acima de 120 km/h não recebe vértice e leva a marca de quebra.
- [x] Medido nas 2 h da amostra, com gzip: só leituras, todos os vértices, e só os que se afastam mais de 15 m da reta. Projeção das três pras 24 h.
- [x] A versão escolhida (a menor e mais simples entre as que tiram as cordas) virou o padrão, e as cordas da Rebouças com a Dr. Arnaldo sumiram no protótipo.
- [x] Números e comandos em `docs/evidencias/replay-<data>.md`. O spec recebe a emenda do formato.

Arquivos: `src/peabiru/replay/`, `tests/replay/`, `docs/evidencias/`, `docs/spec/SPEC-replay-web.md`. Depende de: W2.

### - [x] W4: Indicadores e referência (S)

- [x] `indicators.json` com as 24 horas da cidade: velocidade, dentro e fora de corredor, espera e planejada, todas por soma sobre soma, e hora sem dado como nula, não zero.
- [x] Conferido em pytest contra uma conta separada em DuckDB sobre o gold, e com o exemplo das linhas A e B do spec.
- [x] `reference.json` com os corredores simplificados, em WGS 84.

Arquivos: `src/peabiru/replay/indicators.py`, `src/peabiru/replay/reference.py`, `tests/replay/` (a W2 liga as funções ao comando). Depende de: nada.

### Checkpoint 1

- [x] Revisão com o Romualdo: tamanho medido na W3 e a versão da trilha escolhida. Aprovados em 2026-12-22: só os vértices que se afastam mais de 15 m da reta, uns 75 MB no site inteiro.

## Fase 2: site

### - [x] W5: Esqueleto do site (S)

- [x] Vite + TypeScript com as versões e os `overrides` do spec, `site/.nvmrc`, `package-lock.json` versionado.
- [x] Mapa em tela cheia com o estilo da proposta A, nomes em `name:pt`, Inter, e a atribuição visível. Worker do MapLibre por `setWorkerUrl`.
- [x] `npm audit` zerado e build de produção sem erro.

Arquivos: `site/` (menos `src/replay/` e `src/panel/`), `.gitignore`. Depende de: nada.

### - [x] W6: Decodificador (S)

- [x] Um Web Worker baixa a hora, abre o gzip (só se o arquivo ainda estiver comprimido) e devolve `Float32Array` sem cópia.
- [x] O vitest abre o arquivo de exemplo da W2 e confere os mesmos pontos que o Python gerou.

Arquivos: `site/src/replay/decode.ts`, `site/src/replay/worker.ts`, `site/src/test/`. Depende de: W2 e W5.

### - [x] W7: Replay no mapa (M)

- [x] `TripsLayer` com atributos binários. Cidade: pontos de 2 px. Bairro, do zoom 14: trilha curta e o retângulo com a frente em seta. Entre 13 e 14 a trilha aparece aos poucos.
- [x] Carrega a hora atual e a seguinte. As outras vêm ao pular na barra. A troca de hora não deixa buraco nem trilha cortada.
- [x] A trilha quebra na marca de salto.
- [x] Abre na hora do relógio de quem visita, no horário de São Paulo, e roda as 24 h em loop.

Arquivos: `site/src/replay/`, `site/src/map.ts`. Depende de: W3 e W6.

### - [x] W8: Cor e visual (S)

- [x] Cor pela velocidade dos últimos 3 minutos, relativa à da cidade na hora: âmbar na média ou acima, vermelho-alaranjado abaixo da metade, degradê com diferença de brilho entre os dois. Teste em vitest das bordas.
- [x] Ônibus na ponta da linha com a cor própria, fora da conta do lento.
- [x] Com movimento reduzido no sistema, o replay abre na menor velocidade (60x).
- [x] Tamanho do ônibus e tons do lento e da ponta tirados do protótipo aprovado.
- [x] Corredores do `reference.json` como camada fina.

Arquivos: `site/src/replay/color.ts`, `site/src/layers/`. Depende de: W4 e W7.

### - [x] W9: Painel e controles de tempo (M)

- [x] Painel no canto superior esquerdo com os indicadores do spec, gráfico pequeno das 24 h de cada um e a hora atual marcada. Rola por dentro se faltar altura.
- [x] Ônibus em circulação contados a cada quadro.
- [x] Barra de tempo presa embaixo do painel: relógio, play e pausa, 60x, 240x e 600x, e as 24 h com pulo.
- [x] Botão pra `/como-funciona/` no fim do painel (a página pode estar vazia).
- [x] Os números do painel na tela batem com o `indicators.json`.

Arquivos: `site/src/panel/`, `site/index.html`. Depende de: W4 e W7.

### - [x] W10: Dica do ônibus (S)

- [x] Mouse ou toque num ônibus: linha, destino, velocidade nos últimos minutos e há quanto tempo está parado, quando estiver.

Arquivos: `site/src/replay/tooltip.ts`. Depende de: W7.

### - [x] W10b: Crédito, legenda e dia de 0h a 23h (S)

Pedida pelo Romualdo em 2026-12-22, antes do Checkpoint 2.

- [x] Crédito dos dados à SPTrans e legenda das cores dos ônibus no canto superior direito, em fonte pequena, no computador e no celular.
- [x] Gráficos de 0h a 23h, e não na ordem da coleta: quem entra começa na hora do próprio relógio. A barra de tempo segue o mesmo eixo, pra continuar alinhada com eles.

Arquivos: `site/index.html`, `site/src/panel/`, `site/src/main.css`, `docs/spec/SPEC-replay-web.md`. Depende de: W8, W9 e W10.

### - [x] W10c: Ajustes de interface (M)

Pedida pelo Romualdo em 2026-12-22, no Checkpoint 2, antes da versão mobile.

- [x] Crédito numa frase só: ônibus da SPTrans e corredores do GeoSampa.
- [x] Legenda enxuta: só "Lento" e "Fluindo" no degradê, "Fim de linha/garagem" e "Corredor de ônibus". O cinza deixa de se chamar "Sem dados".
- [x] O replay abre em 60x. As velocidades viram um, dois e três triângulos, com uma explicação curta do que cada uma faz.
- [x] Painel enxuto: título, ônibus em circulação e dois botões que expandem, "Como funciona" (texto curto pra qualquer pessoa, com link pra página detalhada) e "Estatísticas" (os indicadores de hoje, com link pra página de estatísticas). Os dois começam fechados.
- [x] `/estatisticas/` existe, com uma página mínima.

Arquivos: `site/`, `docs/spec/SPEC-replay-web.md`. Depende de: W10b.

### - [x] W10d: Nomes dos destinos (S)

- [x] O `routes.json` sai sem os erros de maiúscula e de espaço do GTFS ("Jd. âNgela", "Cid. Kemel Ii", "Cem. Da Saudade"). O gold não muda.

Arquivos: `src/peabiru/replay/`, `tests/replay/`. Depende de: W2.

### - [x] W10e: Ajustes da tela inicial (S)

Pedida pelo Romualdo em 2026-12-22, no Checkpoint 2.

- [x] "Peabiru" maior e centralizado no topo do painel, com a frase centralizada embaixo.
- [x] Ônibus em circulação arredondados pra centena, como "cerca de 8.700", sem piscar nem alternar na fronteira entre duas centenas.
- [x] Relógio à mesma distância do botão de pausar e do primeiro botão de velocidade, sem tremer quando o minuto muda.
- [x] A linha da data sai da tela. O texto de "Como funciona" diz quando a gravação foi feita, a partir do `manifest.json`, também quando ela cruza a meia-noite.

Arquivos: `site/index.html`, `site/src/panel/`, `site/src/main.css`, `docs/spec/SPEC-replay-web.md`. Depende de: W10c.

### Checkpoint 2

- [x] Revisão com o Romualdo no navegador, com a amostra. Aprovado em 2026-12-22, depois dos ajustes da W10b à W10e.

## Fase 3: acabamento

### - [x] W11: Celular (S)

- [x] Painel abre embaixo e some ao toque, deixando só o mapa. A barra de tempo continua presa.
- [x] Conferido no DevTools em tela de celular, sem nada atrás do entalhe.

Arquivos: `site/src/panel/`, `site/src/styles/`. Depende de: W9.

### - [x] W12: Busca de linha (S)

- [x] Por número ou destino: os ônibus da linha acendem e o resto apaga. Limpar volta ao normal.

Arquivos: `site/src/panel/search.ts`, `site/src/replay/`. Depende de: W8 e W9.

### - [x] W12b: O mapa vai até a linha (S)

Pedida pelo Romualdo em 2026-12-22, depois de usar a busca.

- [x] Escolher uma linha enquadra ela inteira no espaço livre, com zoom no máximo 13, no computador e no celular, com o painel aberto e recolhido.
- [x] Só a escolha move o mapa, e um gesto interrompe. Com a hora ainda baixando, ele vai uma vez quando os dados chegam.
- [x] Com `prefers-reduced-motion`, o mapa vai direto.

Arquivos: `site/src/panel/`, `site/src/main.ts`, `site/src/style/map-style.ts`, `docs/spec/SPEC-replay-web.md`. Depende de: W11 e W12.

### - [x] W13: Conferência no navegador (S)

- [x] Chrome DevTools: sem erro no console, quadros por segundo no pico, tamanho baixado, e a primeira tela antes das horas seguintes.
- [x] Números em `docs/evidencias/replay-<data>.md`.

Arquivos: `docs/evidencias/`. Depende de: W11 e W12.

### - [x] W13b: Ônibus parados no começo da coleta (S)

Defeito achado na W13.

- [x] Ônibus parado desde antes do começo da coleta aparece no mapa e na contagem desde o primeiro segundo. A contagem bate com a do gold nos horários da evidência.
- [x] A amostra do site foi exportada de novo, e os números estão em `docs/evidencias/`.

Arquivos: `src/peabiru/replay/`, `tests/replay/`, `docs/evidencias/`. Depende de: W13.

### - [x] W13c: Trilha e virada mais leves (S)

Defeitos achados na W13.

- [x] A camada da trilha recebe só os trechos perto do horário atual, sem mudar o que se vê.
- [x] `carryHeadings` sai do quadro da virada.
- [x] Antes e depois medidos, com e sem placa de vídeo, em `docs/evidencias/`.

Arquivos: `site/src/replay/`, `docs/evidencias/`. Depende de: W13.

### Checkpoint 3

- [x] Critérios de sucesso do spec que dependem só da amostra marcados.
- [x] Revisão com o Romualdo. Aprovado em 2026-12-22. O teste em celular de verdade fica pra depois da publicação.

## Depois do README e da coleta de 24 h

### - [x] W14: Página "como funciona" (M)

Escrita junto com o README, em português e inglês, pela `voz-romualdo`. Todo número com origem em `docs/evidencias/`.

### - [x] W14b: Página de estatísticas (M)

Pedida pelo Romualdo em 2026-12-22. Precisa do gold da coleta de 24 h.

Perguntas fechadas com o Romualdo em 2026-12-22:

1. "Quanto mais eu espero, menos falta?" A página abre com o paradoxo da espera do ônibus. A pessoa escolhe a linha e há quantos minutos já espera, e vê quanto ainda falta em média, pelos intervalos medidos no dia. A conta é por linha, porque juntar linhas de frequência diferente exagera o efeito.
2. Por que você sempre pega o intervalo ruim? A espera se os ônibus viessem espaçados por igual contra a espera média medida, e a parcela de ônibus colados.
3. Corredor ajuda mesmo? Velocidade dentro e fora de corredor por hora, com a `6450-10` e a `172R-10` de exemplo.
4. Duelos de linhas, as outras quatro duplas do ADR 0007: `5105-10` e `2730-10`, `6200-10` e `5300-10`, `3459-10` e `4313-10`, `6000-10` e `576C-10`. O texto diz que o duelo mostra diferença e não prova a causa.
5. Curiosidades do dia: a hora mais lenta, a linha mais lenta e a mais rápida, e quantas voltas na Terra a frota deu.

Ficam de fora: previsto contra real (a coleta não gravou previsões) e centro e periferia da cidade toda (pede um modelo novo por distrito).

- [x] As perguntas e os recortes são fechados com o Romualdo antes de construir.
- [x] A página e o `statistics.json` prontos e testados com a amostra de 2 h (2026-12-22). A pergunta 1 usa só os intervalos das 6h às 20h, porque juntar a madrugada com o pico exagera o efeito como juntar linhas.
- [x] Botão "de dia / de madrugada" na pergunta 1, com uma conta separada pra cada período (2026-12-23). Dia das 6h às 20h, madrugada da 0h às 4h.
- [x] "A linha mais lenta" na página, com o gold sem os ônibus parados (2026-12-23).
- [x] As cinco perguntas respondidas com os dados do dia, como um dashboard curto. Todo número com origem em `docs/evidencias/`.
- [x] Ficha técnica do curta "O Paradoxo da Espera do Ônibus" conferida antes de citar com crédito (2026-12-22). Pela descrição do vídeo no canal do autor (https://www.youtube.com/watch?v=Ibow_K7fqF0): de Christian Caselli, desenhos de Gabriel Renner e narração de Chico Serra. O ano, 2007, vem do IMDb.

### - [x] W15: Publicação (M)

Antes, com o Romualdo: conta no Cloudflare Pages e aprovação do workflow (mudança de CI).

- [x] Os arquivos da coleta de 24 h vão como anexo de uma GitHub Release datada.
- [x] O workflow baixa a release, roda o build com `npm ci --ignore-scripts` e publica.
- [x] No ar, o `.gz` abre certo e o site inteiro baixa no máximo 100 MB (2026-12-23: 64.217.308 bytes em <https://peabiru.pages.dev/>. O Cloudflare serve o `.bin.gz` como `application/gzip`, sem mexer: o `trips-08.bin.gz` baixado tem o SHA-256 do manifesto).
