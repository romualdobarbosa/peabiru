# Spec: replay-web, V1

Status: aprovado em 2026-12-22, com as perguntas em aberto no fim. Pesquisas em `docs/pesquisas/replay-web-ui-mapas.md` e `docs/pesquisas/replay-web-mapa-base-e-fontes.md`. Herda de `SPEC-projeto.md`.

## Objetivo

Um site estático que mostra o dia da coleta inteiro em loop: os ônibus de São Paulo andando no mapa, com os indicadores do gold da hora que está passando. Quem abre é o recrutador ou o revisor técnico, sem instalar nada. Em poucos segundos ele precisa ver a cidade se mexendo e, se quiser, chegar em como aquilo foi feito.

O site nunca consulta o BigQuery nem a API. Tudo sai dos arquivos do `export-gold` (ADR 0015).

## Páginas

| Página | Idioma | O que tem |
|---|---|---|
| `/` | português | Mapa em tela cheia com o replay, painel flutuante e controles de tempo |
| `/como-funciona/` | português e inglês, com botão de troca | O pipeline da coleta ao site, os números com origem, os limites dos dados e o link pro repositório |
| `/estatisticas/` | português | Perguntas respondidas com os dados do dia. As cinco perguntas estão na tarefa W14b, e os números saem do `statistics.json` (emenda de 2026-12-22) |

A página de explicação nos dois idiomas é exceção ao ADR 0016 ("nenhum documento em dois idiomas"), aprovada em 2026-12-22 e registrada como emenda nele. Vale só pra ela, porque é a porta de entrada do recrutador estrangeiro. O texto em inglês reaproveita o README onde der, pra não divergir.

Todo texto das páginas passa pela `voz-romualdo`.

## Layout do replay

- Mapa ocupa a tela toda.
- Painel flutuante no canto superior esquerdo, com margem das bordas. A altura acompanha o conteúdo e nunca encosta na borda de baixo: se faltar espaço, o painel rola por dentro.
- O painel abre enxuto: título e frase, ônibus em circulação e dois botões lado a lado, "Como funciona" e "Estatísticas", que expandem ali mesmo (emenda de 2026-12-22). Os dois começam fechados e só um fica aberto por vez. "Como funciona" abre um texto curto, pra qualquer pessoa, e termina num botão pra `/como-funciona/`. "Estatísticas" abre os indicadores da hora e termina num botão pra `/estatisticas/`.
- Controles de tempo (relógio, play e pausa, velocidade, barra das 24 h) ficam presos embaixo do painel, sempre visíveis, com ele aberto ou fechado.
- No celular, o painel fica embaixo, recolhe e abre por toque (emenda de 2026-12-22, ver as decisões).
- No canto superior direito, em fonte pequena, a legenda das cores e o crédito dos dados dos ônibus à SPTrans e dos corredores ao GeoSampa, no computador e no celular (emenda de 2026-12-22, ver as decisões).

## O que o painel mostra

O relógio e os ônibus em circulação ficam sempre à vista. Os outros indicadores ficam em "Estatísticas". A data não fica à vista: o texto de "Como funciona" diz em que dia, ou entre quais dias, a gravação foi feita, a partir do `manifest.json` (emenda de 2026-12-22).

Os números saem das tabelas por hora do gold, que guardam um valor por linha-sentido e hora. O painel mostra a cidade inteira, então junta as linhas somando as partes e dividindo no fim, nunca tirando a média da coluna já calculada (`SPEC-gold`).

Exemplo, às 14h: a linha A rodou 10 km em 60 min (10 km/h) e a linha B, 1 km em 3 min (20 km/h). A média das duas velocidades daria 15 km/h, com a linha B pesando igual mesmo tendo rodado só 3 minutos. Somando distância e tempo antes de dividir, dá 11 km em 63 min, 10,5 km/h: cada linha pesa pelo quanto rodou. A espera segue a mesma ideia: soma de `headway_sq_sum` dividida por duas vezes a soma de `headway_sum_secs`, juntando todas as linhas antes da divisão.

| Indicador | Origem | Muda com |
|---|---|---|
| Relógio do replay, em horário de São Paulo | `instants` do `replay_trips` | cada quadro |
| Ônibus em circulação agora, arredondado pra centena (emenda de 2026-12-22, ver as decisões) | viagens ativas no instante | a centena |
| Velocidade média na cidade | `route_speed_hourly`: soma de `distance_m` sobre soma de `duration_secs` | a hora |
| Velocidade dentro e fora de corredor | `corridor_speed_hourly` | a hora |
| Espera média no ponto, com a planejada ao lado | `route_wait_hourly`, pelas somas | a hora |
| Gráfico pequeno de cada indicador da hora, de 0h a 23h, com a hora atual marcada | as mesmas tabelas | a hora |

Ao passar o mouse ou tocar num ônibus: linha e destino, velocidade nos últimos minutos e há quanto tempo está parado. Busca de linha com destaque (ver decisões de 2026-12-22).

A previsão × chegada só cobre 10 linhas. Fica na página de explicação, não no painel.

## Dados

Um comando novo, `peabiru export-replay <run_id>`, lê `data/gold/<run_id>/` e grava em `site/public/data/<run_id>/`:

| Arquivo | Conteúdo |
|---|---|
| `manifest.json` | coleta, janela (início e fim em UTC), o segundo zero (`time_origin`), fuso, caixa de coordenadas, lista de arquivos com tamanho e SHA-256, os `intervals` de cada hora, e a origem (o `manifest.json` do gold) |
| `trips-HH.bin.gz` | viagens que rodam na hora `HH`, em binário (formato abaixo) |
| `routes.json` | tabela de `route_id` e sentido pra índice, usada no binário e no destaque. O destino sai com maiúsculas e espaços corrigidos, e o gold não muda (emenda de 2026-12-22) |
| `indicators.json` | os indicadores da hora já somados, 24 entradas |
| `statistics.json` | os números da página de estatísticas: a espera que falta por linha e minuto já esperado, a espera da cidade, as linhas dos duelos e as curiosidades. As regras estão na docstring de `src/peabiru/replay/statistics.py` (emenda de 2026-12-22) |
| `reference.json` | os corredores de ônibus da tabela `corridors` do gold, simplificados. Metrô e CPTM vêm dos tiles do mapa |

A janela da coleta vem do `manifest.json` do gold, e os corredores, da tabela `corridors`. O comando não lê mais nada fora de `data/gold/<run_id>/`.

### Formato do `trips-HH.bin.gz`

A descrição completa, coluna por coluna, é a docstring de `src/peabiru/replay/binary.py`. O decodificador do site segue ela. O que importa saber (emenda de 2026-12-22):

- Cabeçalho de 20 bytes com a versão e o número de viagens, de pontos e de pausas longas. Depois as colunas, uma atrás da outra, do tipo mais largo pro mais estreito, pra o navegador abrir cada uma no lugar, sem copiar.
- Coordenadas em 16 bits dentro de uma caixa fixa, a cidade mais 2 km (0,8 m por passo na longitude e 1,2 m na latitude). A caixa vai no manifesto, e ponto fora dela é erro.
- O primeiro ponto de cada viagem vai inteiro, e os outros são a diferença pro anterior, em 16 bits. A soma é módulo 65536, então um pulo de mais de meia caixa também volta certo. Pausa de 65536 s ou mais tem uma lista à parte.
- Tempo em segundos inteiros desde o `time_origin` do manifesto, que é o início da janela sem a fração. Dois pontos da mesma viagem podem cair no mesmo segundo: vale o último.
- Um byte de marcas por ponto. Bit 0: na ponta da linha. Bit 1: quebra da trilha, no ponto que vem depois do salto. O trecho que termina nele não é desenhado.

### Trilha pelo traçado

Entre duas leituras entram os vértices do traçado do gold, com o instante proporcional à distância na rota. Só entram os que a trilha precisa pra ficar a no máximo 15 m do traçado (Douglas-Peucker entre as duas leituras). Decidido em 2026-12-22 pela medida em `docs/evidencias/replay-2026-12-22.md`:

- Com todos os vértices, a projeção das 24 h passa dos 100 MB. Com os 15 m, fica em 73,7 MB.
- Trecho acima de 120 km/h na distância na rota, o mesmo limite do gold, não recebe vértice e leva a marca de quebra.
- Quando o caminho pelo traçado é mais de 5 vezes a linha reta, também não entra vértice, e não há quebra. É o caso do ônibus parado onde o traçado passa duas vezes pelo mesmo lugar: ele daria uma volta que não deu.
- As leituras nunca mudam de lugar, nem as poucas que ficam fora do traçado.

### Horas

O arquivo é da hora do dia em São Paulo. Uma coleta das 17:05 às 17:05 passa duas vezes pelas 17h, em datas diferentes, e as duas partes ficam no mesmo arquivo. O manifesto traz as partes em `intervals`, com `start_secs` e `end_secs` em segundos desde o `time_origin`, sem incluir o fim. A viagem que está nas duas partes aparece duas vezes, como duas viagens.

Cada viagem leva uma folga em volta da hora. Antes, os pontos dos últimos 180 s mais o anterior a eles, porque a cor do ônibus é a velocidade dos últimos 3 minutos e sairia errada logo depois da virada. Depois da hora, um ponto. A folga de 3 minutos custa 4,3% a mais que a de um ponto.

### Tamanho

Na amostra de 2 h, as três horas somam 1.782.849 pontos e 6,14 MB com gzip. Vezes 12, as 24 h dão 73,7 MB. Os JSON somam menos de 0,2 MB, e o JavaScript com as fontes, uns 0,8 MB, então o site inteiro fica perto de 75 MB, dentro do alvo de 100 MB do ADR 0015. A conta por 12 é simples, e a evidência diz o que pode fugir dela. Cada hora fica bem abaixo dos 25 MB por arquivo do Cloudflare Pages.

A documentação do Cloudflare Pages não diz se ele comprime binário. Por isso o arquivo já sai em gzip do `export-replay`, e o navegador abre com `DecompressionStream('gzip')` num Web Worker (`docs/pesquisas/replay-web-ui-mapas.md`).

O site carrega a hora atual e a seguinte. As outras entram sob demanda, quando a barra de tempo pula pra elas.

O replay corta tudo fora da janela da coleta. Na amostra (13:14 às 15:14), 181 leituras de 31 ônibus chegaram com `ta` entre 9h e 13h: às 13:14:09 o `63561` (`6000-10`) veio com 09:13:45, dez segundos depois com 09:21, e assim por diante, como um rastreador que guardou as posições sem sinal e despejou tudo ao voltar. Se a silver deve tratar isso se decide depois de medir nas 24 h (`docs/pendencias.md`).

A viagem que atravessa o começo ou o fim da janela ganha um ponto exatamente ali (emenda de 2026-12-22, W13b). Ele fica no caminho entre os dois pontos vizinhos, já com os vértices do traçado, no instante da borda. Sem ele, o ônibus que já estava parado quando a coleta começou só aparecia ao voltar a andar, porque o gold guarda só a primeira e a última leitura de uma parada.

- As leituras de fora da janela continuam cortadas. O ponto da borda não é uma leitura, e nada no arquivo o distingue, como os vértices.
- Se o ônibus saltou por cima da borda, o ponto fica onde ele esperava antes do salto, e a marca de quebra continua na leitura de depois.
- Vale pra qualquer viagem do gold com leitura dos dois lados da borda. A silver já parte a viagem quando passa mais de 5 min sem leitura, então quem o gold não conta em circulação não ganha ponto.
- A viagem com leituras só antes e depois da janela entra com os dois pontos de borda.
- O ponto do fim fica no segundo em que o último intervalo acaba, que o relógio não alcança. É como o ponto de folga depois de cada hora.

## Mapa

- `TripsLayer` do deck.gl pros ônibus, sobre MapLibre GL JS.
  - Emenda de 2026-12-22, W13c. A trilha vai pra camada em fatias de 2 minutos do dia, e não a hora inteira, porque a placa refaz a cada quadro tudo o que recebe. O worker acha os trechos de cada fatia, com folga pros 75 s da trilha, e a página copia a fatia seguinte antes de ela aparecer. Na visão de cidade nenhuma é preparada. O que se vê é igual.
- Mapa base: OpenFreeMap, que serve tiles no padrão OpenMapTiles, gratuito e sem chave, com a atribuição OpenMapTiles e OpenStreetMap visível (decidido em 2026-12-22). Os tiles vêm do servidor deles e não contam no limite de 25 MB por arquivo do Cloudflare Pages. Visual decidido em 2026-12-22: proposta A, "noturno azulado", de `docs/pesquisas/replay-web-mapa-base-e-fontes.md` (estilo `dark` editado, fundo `#0B1220`, trilha âmbar `#F5A524`). Fonte da interface: Inter.
- Metrô e CPTM desenhados como orientação, discretos (decidido em 2026-12-17). Vêm dos próprios tiles.
- Corredores de ônibus do `reference.json` como camada fina, ligada ao indicador de corredor.

## Stack e estrutura

Vite + TypeScript, sem framework (aprovado em 2026-12-21). Dependências aprovadas em 2026-12-22, com os `overrides` abaixo:

| Pacote | Pra quê |
|---|---|
| `vite`, `typescript` | build e tipos |
| `@deck.gl/core`, `@deck.gl/layers`, `@deck.gl/geo-layers`, `@deck.gl/maplibre` | `TripsLayer` e integração com o MapLibre (`MapLibreOverlay`) |
| `maplibre-gl` | mapa base |
| `vitest` | testes do decodificador e das contas do painel |

Conferidas em 2026-12-22 (versões do npm nesse dia): vite 8.4.5 (MIT), typescript 7.1.2 (Apache-2.0), deck.gl 9.4.2 (MIT), maplibre-gl 6.23.1 (BSD-3-Clause), vitest 5.1.2 (MIT). Os quatro pacotes do deck.gl pedem a mesma versão menor entre si, e o vitest aceita o vite 8.

O `npm audit` acusou 11 alertas, todos vindos do `@deck.gl/geo-layers` por dependências de 3D Tiles e glTF que o replay não usa: `fflate` 0.7.4 (laço infinito ao abrir ZIP64 malformado, GHSA-px8p-9vwx-vf98) e `image-size` 0.7.4 (laço infinito ao ler ICNS, GHSA-w3rx-r6r6-pgpr). A correção sugerida pelo npm rebaixaria o deck.gl pra 9.0. Em vez disso, `overrides` no `package.json` sobem `fflate` pra ^0.8 e `image-size` pra ^2.0.3, e o audit fica zerado. Num build de teste só com `TripsLayer` e `MapboxOverlay`, nenhum dos dois entrou no JavaScript final, que deu 0,49 MB com gzip.

O `@deck.gl/mapbox` lê `map.transform`, que o MapLibre 6 removeu, e quebra no modo interleaved. O `@deck.gl/maplibre` 9.4.2 (peer `maplibre-gl` até ^6) funciona: testado em 2026-12-22 com o MapLibre 6.23.1, build de produção do Vite, sem erro no console e com os rótulos intactos (o bug de rótulos do deck.gl #10700 foi corrigido no MapLibre 6.9.1). O worker do MapLibre 6 precisa de `setWorkerUrl` com a URL vinda de `maplibre-gl/dist/maplibre-gl-worker.mjs?url`, senão o Vite quebra o caminho.

Node 22 LTS (o da máquina é o 22.23.1), fixado em `site/.nvmrc`, `package-lock.json` versionado e `npm ci --ignore-scripts` no CI.

```
site/
  index.html              replay
  como-funciona/index.html
  estatisticas/index.html
  src/                    TypeScript
  public/data/<run_id>/   gerado pelo export-replay, fora do git
  package.json
```

O comando `export-replay` fica em Python, em `src/peabiru/replay/`, com os testes em `tests/replay/`.

## Publicação

- Os arquivos de `site/public/data/<run_id>/` vão como anexo de uma GitHub Release datada (ADR 0015).
- Um workflow do GitHub Actions baixa a release, roda o build e publica no Cloudflare Pages. Mudança de CI: precisa do Romualdo, assim como a conta no Cloudflare e o domínio (pendências).
- Até a coleta de 24 h estar no gold, o site é desenvolvido com a amostra `amostra-2026-12-18`.

## Testes

- `export-replay` em pytest, com viagens pequenas de resposta conhecida: ida e volta da quantização (erro de no máximo meio passo), viagem que atravessa a hora, vértices do traçado entre as leituras, salto, corte fora da janela, manifesto com os tamanhos e hashes certos.
- Decodificador em vitest, com um arquivo pequeno gerado pelo Python, conferindo os mesmos pontos dos dois lados.
- Contas do painel em vitest: soma sobre soma, nunca média de médias.
- Conferência no navegador com o Chrome DevTools: sem erro no console, quadros por segundo no pico, tamanho baixado.

## Critérios de sucesso

- [x] `export-replay` sobre a amostra gera os arquivos e o manifesto, e as leituras decodificadas batem com o `replay_trips` dentro do meio passo da quantização.
- [ ] O replay roda as 24 h em loop sem erro no console, e a troca de hora não deixa buraco nem trilha cortada.
- [x] Os números do painel batem com a mesma conta feita em DuckDB sobre o gold. (na amostra, 2026-12-22, `evidencias/replay-2026-12-22.md`)
- [ ] O site inteiro baixa no máximo 100 MB nas 24 h, e a primeira tela aparece antes de baixar as horas seguintes.
- [ ] Funciona no celular, com o painel recolhível.
- [ ] Nenhum texto afirma o que não rodou, e todo número da página de explicação tem origem em `docs/evidencias/`.
- [x] (2026-12-23) Publicado no Cloudflare Pages a partir de uma GitHub Release.

## Fora do escopo

- Mapa ao vivo ou consulta a qualquer serviço em tempo de execução (ADR 0015).
- Indicador por distrito ou subprefeitura.
- Comparar dias diferentes no mesmo site. A coleta de janeiro substitui os dados.

## Perguntas em aberto

- Parte visual que falta: fonte dos nomes do mapa, forma e tamanho do ônibus, degradê de velocidade. Decidir num protótipo com dados da amostra.
- Trilha ao longo do traçado: resolvida em 2026-12-22, com os vértices que se afastam mais de 15 m. Ver "Trilha pelo traçado".
- Domínio do site: decidido o grátis (`*.pages.dev`).

## Decisões de 2026-12-22

- Duas visões. Cidade: só pontos de 2 px, sem trilha. Bairro (zoom 14 pra cima): trilha curta e fina, e o ônibus vira um retângulo com a frente em seta apontando o rumo, em pixels. A trilha aparece aos poucos entre os zooms 13 e 14.
- Trilha mais curta que os 3 min do protótipo, e quebrada onde há salto (trecho acima de 120 km/h, o mesmo limite do gold), pra não riscar retas atravessando quarteirões.
- Cor pela velocidade média dos últimos 3 minutos de cada ônibus, **relativa à velocidade da cidade naquela hora** (do `route_speed_hourly`, soma sobre soma). Na média da hora ou acima: âmbar, fluindo. Abaixo da metade dela: vermelho-alaranjado, lento. Entre os dois, degradê, com diferença de brilho além do tom pra quem é daltônico. Na amostra, às 14h, a cidade andava a 13,3 km/h, então o lento ficava abaixo de uns 6,5 km/h, cerca de 15% das medidas de 3 minutos. Por que relativa: um limite fixo pintaria a madrugada inteira de âmbar e o pico inteiro de vermelho. Relativa à hora, a cor mostra os trechos piores que o resto da cidade naquele momento, que é o engarrafamento que importa. Atraso não existe nos dados (o GTFS da SPTrans traz frequência, não horário por viagem).
- Ônibus na ponta da linha (a 500 m de uma das pontas do traçado, ou a 10% nos menores que 5 km, a mesma regra que tira as pontas da velocidade do gold) ganham uma cor própria, um amarelo diferente do âmbar, e saem da conta do lento. Continuam desenhados: parado no terminal esperando a hora de sair é outra informação, não trânsito.
- Fonte dos nomes do mapa: Inter, por legibilidade (Barlow Condensed testada no protótipo).
- Ao passar o mouse ou tocar: linha e destino (`headsign` do GTFS), velocidade nos últimos minutos e há quanto tempo está parado, quando estiver.
- Busca de linha entra na V1, por número ou destino: os ônibus da linha acendem e o resto apaga. Fica pro fim da construção.
  - Emenda de 2026-12-22, W12. O campo fica no painel, entre os ônibus em circulação e os dois botões, sempre à vista com o painel aberto. A lista só aparece ao digitar e mostra até 6 linhas, com um aviso de quantas faltam.
  - Acha pelo começo do número, com ou sem o hífen, e pelas palavras do destino, sem ligar pra acento, maiúscula ou ponto. As abreviações do GTFS valem por extenso também ("jardim" acha "Jd."). Número vem antes de destino.
  - Cada resultado é uma linha com os dois sentidos juntos, e escolher acende os dois.
  - Os ônibus da linha ficam com a cor de velocidade de sempre, maiores, e a trilha mais grossa. Os outros ficam bem apagados, com a trilha e o contorno. São desenhados duas vezes: todos numa camada quase transparente, e os da linha por cima. Assim a cor de cada ponto não é refeita. As trilhas da linha são copiadas uma vez por escolha e por hora.
  - A posição da rota no `routes.json` é a mesma em todas as horas, então o destaque atravessa a virada, o pulo e o loop.
  - Ao escolher uma linha, o mapa vai até ela (emenda de 2026-12-22, W12b, pedida pelo Romualdo). Na W12 ele não se movia.
    - Enquadra os pontos de todas as viagens da linha na hora carregada, dos dois sentidos, e não só onde os ônibus estão no instante. As leituras já vêm em cima do traçado (ADR 0012), então um GPS ruim não leva o enquadramento pra fora da linha, e nenhum ponto é descartado.
    - Chega no máximo ao zoom 13, um antes da visão de bairro. Linha comprida fica mais longe, pra caber inteira. Quem quiser mais perto aproxima.
    - Desconta o painel como ele está, aberto ou recolhido, e no celular já de volta ao lugar. Desvia também da legenda, a não ser que isso deixe a linha com menos da metade do tamanho, o que acontece em tela pequena. Nesse caso parte dela pode passar por baixo da legenda.
    - O `padding` do mapa não muda. A inclinação e a rotação também não: com o mapa inclinado, ele se afasta até a linha caber.
    - Só a escolha move o mapa. Virada de hora, pulo, loop, limpar e recolher o painel não movem. Se a hora ainda está baixando, ele vai uma vez quando ela chega, a não ser que a pessoa mexa no mapa, limpe ou troque de linha antes. Se a linha não roda naquela hora, ele fica onde está.
    - O movimento dura 0,8 s e um gesto o interrompe. Com `prefers-reduced-motion`, vai direto.
  - Embaixo do campo fica quantos ônibus da linha rodam agora, em número exato, e o contador da cidade não muda. Entre uma viagem e outra o ônibus some da conta por um instante, então o número da tela só troca depois de 0,4 s errado. Linha sem ônibus no momento diz isso, e o destaque continua.
  - O X limpa. Escape fecha a lista e, com ela fechada, limpa. O texto apagado inteiro também limpa.
  - A dica prefere os ônibus acesos dentro do raio do toque ou do mouse. Os apagados ainda respondem.
  - No celular, com o campo em foco, o painel vira só a busca e vai pro topo da parte da tela que o teclado deixa livre (`visualViewport`). Depois da escolha ele volta pro lugar. Recolhido, a faixa mostra a linha em destaque no lugar da frase da velocidade, sem crescer.
- Leituras com horário antes da janela da coleta são cortadas no replay. Se a silver deve tratá-las se decide depois de medir nas 24 h.
- Nomes do mapa em português (`name:pt`, com o nome local como reserva).
- O replay abre na mesma hora do relógio de quem visita, no horário de São Paulo.
- Velocidades de 60x, 240x e 600x. O replay abre em 60x pra todo mundo, inclusive pra quem pede menos movimento (emenda de 2026-12-22). Os botões mostram um, dois e três triângulos, e uma linha embaixo deles diz o que a escolhida faz: cada segundo na tela vale 1, 4 ou 10 minutos do dia. O leitor de tela e o `title` dizem o mesmo.
- Na virada da hora, o aviso falado diz o que está à vista (emenda de 2026-12-22): com as estatísticas abertas, a velocidade e a espera médias da hora. Com elas fechadas, a hora e os ônibus em circulação.
- Gráficos e barra de tempo na ordem do dia, de 0h a 24h em São Paulo, e não na ordem da coleta (emenda de 2026-12-22, pedida pelo Romualdo). Quem entra começa na hora do próprio relógio, então o começo da coleta não diz nada pra ele.
  - A hora que a coleta parte em duas (as 17h, de 17:05 a 17:05) aparece uma vez só. Hora sem dado fica vazia, nunca zero.
  - O relógio continua correndo na ordem da coleta, em loop. À meia-noite o cursor passa do fim da barra pro começo. A data do instante não aparece mais (emenda de 2026-12-22).
  - Pulo pra uma hora que a coleta não tem vai pro ponto com dados mais perto na barra. O trecho com dados é o mais grosso da barra. Segundo que existe nas duas pontas da coleta vale na primeira.
  - No teclado, Home vai pra 0h e End pro último segundo do dia. As setas param nas pontas da barra.
- Ônibus em circulação arredondados pra centena mais próxima, como "cerca de 8.700" (emenda de 2026-12-22, pedida pelo Romualdo). O número exato muda a cada quadro e piscava. A centena mostrada só troca quando a contagem se afasta mais de 70 dela, pra não alternar na fronteira entre duas, e por isso um pulo no tempo chega na hora ao valor certo. Abaixo de 100 fica "menos de 100", e zero é zero. O aviso falado da virada da hora usa o mesmo texto.
- Legenda e crédito no canto superior direito (emenda de 2026-12-22). A legenda usa as cores do próprio código: o degradê com "Lento" e "Fluindo" nas pontas, "Fim de linha/garagem", "Calculando velocidade" e "Corredor de ônibus", os mesmos termos da dica do ônibus. "Calculando velocidade" é o cinza, de ônibus com menos de 30 s de medida nos últimos 3 minutos: começo de viagem, saída do terminal ou depois de um salto. Que a cor compara com a média da cidade na hora fica explicado em "Como funciona". O crédito cita, numa frase só, o Olho Vivo, da SPTrans, como fonte dos dados dos ônibus e o GeoSampa como fonte dos corredores, sem sugerir vínculo. O mapa de fundo não é do GeoSampa e tem a própria atribuição. Os dois deixam o ponteiro passar pro mapa, e a dica do ônibus desvia deles. A atribuição do mapa continua embaixo à direita no computador e no topo no celular, com a legenda logo abaixo.
- Barra de tempo presa embaixo do painel, igual no computador e no celular. No celular, o painel abre embaixo e recolhe, deixando os controles de tempo e o mapa.
- Painel no celular (emenda de 2026-12-22, W11). Vale até 640 px de largura e também com o aparelho deitado, até 500 px de altura.
  - Em pé, o painel ocupa a largura toda, embaixo, com no máximo 65% da altura. Deitado, fica à esquerda como no computador, encostado embaixo, e o mapa fica com o resto.
  - A página abre com o painel aberto. Recolhido, sobra a faixa dos controles de tempo. O botão fica nela e não muda de lugar, então o mesmo toque recolhe e reabre. O que foi recolhido sai do Tab e do leitor de tela, e o aviso da virada da hora diz só a hora.
  - Um toque no mapa onde não há ônibus também recolhe, 300 ms depois, o tempo de saber que não é o toque duplo que aproxima. Toque em ônibus, arraste e zoom não mexem no painel. Tocar no mapa nunca reabre.
  - Os controles têm 44 px de área de toque. Abaixo de 360 px de largura os botões de velocidade ficam mais estreitos.
  - Painel, legenda, atribuição, aviso e dica respeitam as áreas seguras do aparelho (`viewport-fit=cover`).
- O centro inicial do mapa desconta o painel, com o `padding` do MapLibre, no computador e no celular (emenda de 2026-12-22). Abrir e recolher não move o mapa. O desconto só é refeito quando o painel muda de lado, como ao girar o aparelho.
- A dica do ônibus desvia do painel e da legenda (emenda de 2026-12-22). Se o painel tapa o ônibus, a dica some e volta quando ele reaparece. Se não couber em lugar nenhum, ela cobre a legenda, nunca o painel.
- Metrô e CPTM só como orientação, dos próprios tiles, sem número nem cor oficial.
- Domínio grátis do Cloudflare Pages (`*.pages.dev`).
- A página "como funciona" é escrita junto com o README, depois do replay pronto.
