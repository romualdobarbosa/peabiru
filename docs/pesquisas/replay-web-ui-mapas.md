# Pesquisa: UI de mapas para o replay dos ônibus

Pesquisa feita em 21/12/2026 para o módulo replay-web. Fontes primárias abertas e conferidas nessa data: documentação do deck.gl, luma.gl e MapLibre, termos dos provedores de tiles, W3C/WAI, MDN, Cloudflare e páginas dos próprios projetos. Onde algo não pôde ser confirmado, está dito. Contas marcadas como "conta nossa" são aritmética feita aqui, não vêm de fonte.

Contexto: site estático no Cloudflare Pages, Vite + TypeScript sem framework, deck.gl (TripsLayer) sobre MapLibre GL JS. Dia inteiro em loop, cerca de 10 mil veículos simultâneos no pico, cerca de 15 milhões de pontos, um ponto a cada ~45 s por veículo, arquivos por hora abaixo de 25 MB, alvo de 100 MB no total.

## Resumo de recomendações

1. **Basemap: OpenFreeMap, estilo `dark`**, sem chave, sem limite de visualização e uso comercial permitido. É o que os próprios demos do deck.gl usam. Atribuição "OpenFreeMap © OpenMapTiles Data from OpenStreetMap" visível no canto. Para deixar o mapa mais quieto, hospedar no próprio site uma cópia do JSON do estilo, com rótulos e POIs reduzidos.
2. **Descartar CARTO e MapTiler.** Desde a atualização dos termos (29/09/2026), o CARTO exige chave própria e pode pôr marca d'água em pedidos sem chave. O plano grátis do MapTiler pausa o serviço quando passa de 5 mil sessões no mês e exige o logo no mapa.
3. **Protomaps/PMTiles fica como plano B, e não no Pages.** O PMTiles precisa de range requests, o Pages tem limite de 25 MiB por arquivo e há relato de que não atende range. Se precisar, o caminho é o R2 (10 GB grátis, egress grátis).
4. **Trilha curta e fina.** Com `trailLength` de 2 a 5 minutos de replay (120 a 300 s nas nossas unidades), `widthMinPixels` 1 a 2, `capRounded` e `jointRounded` ligados, `fadeTrail` ligado. Trilha longa com 10 mil veículos vira tapete.
5. **Uma cor só por padrão, com opção de colorir por velocidade.** Cor por linha não funciona com mais de mil linhas. Para velocidade, usar escala sequencial perceptual (viridis, cividis ou parecida) por vértice, via atributo binário `getColor`.
6. **Blending aditivo com opacidade baixa** (0,2 a 0,4) para os corredores acenderem onde há mais ônibus, e `depthCompare: 'always'` porque o mapa é 2D. Conferir que o centro nunca estoura em branco chapado.
7. **Controles de tempo no padrão de player de vídeo**, dentro do painel: relógio grande, play/pausa, velocidade (por exemplo 60x, 240x, 600x), scrubber de 0 h a 24 h com marcas a cada 3 h e, atrás dele, um histograma de veículos ativos por hora no estilo do kepler.gl.
8. **Atalhos de teclado do YouTube**: espaço ou K para play/pausa, setas no scrubber para andar no tempo, `<` e `>` para velocidade, Home e End. As setas só mexem no tempo com o foco no scrubber. Com foco no mapa, continuam movendo o mapa, que é o padrão do MapLibre.
9. **Painel flutuante com 320 a 360 px de largura e 16 a 24 px de margem**, fundo escuro opaco o bastante (85% ou mais) para o texto passar do contraste 4.5:1 mesmo com uma trilha branca por baixo. Blur é enfeite, não pode ser o que garante a leitura.
10. **Hierarquia no painel**: hora do replay em destaque, dois ou três indicadores com número grande, minigráficos de 24 h com um marcador da hora atual e, no fim, o botão "Como funciona".
11. **Metrô e CPTM em cinza claro, finos e com opacidade baixa**, embaixo das trilhas e dos rótulos. Corredores de ônibus só em contorno sutil, realçados quando o indicador do corredor está em foco no painel.
12. **Acessibilidade**: botão de pausa sempre visível (WCAG 2.2.2), com `prefers-reduced-motion` o replay abre pausado num horário de pico com trilha mais longa (um retrato estático do dia), canvas com `role="img"` e descrição em texto, indicadores do painel em HTML de verdade, alvos de toque de 24 px ou mais.
13. **Mobile**: o painel vira uma faixa compacta no topo com o relógio e o play, e expande ao tocar. `useDevicePixels` reduzido e um "modo econômico" de quadros por segundo, como o do Mini Tokyo 3D. Só a hora atual e a próxima em memória.
14. **Dados em binário próprio por hora**: coordenadas quantizadas em `Uint16` dentro da caixa de São Paulo (cerca de 1,3 m de resolução, conta nossa), tempo em segundos desde a meia-noite, `startIndices` em `Uint32`, tudo gzip no build e descomprimido num Web Worker com `DecompressionStream('gzip')`. Passa os arrays como `data.attributes` com `_pathType: 'open'`.
15. **Sobreposição entre arquivos de hora**: cada arquivo repete os pontos dos últimos `trailLength` segundos da hora anterior, para a trilha não cortar na virada da hora. Carregar a próxima hora em segundo plano antes de precisar dela.

---

## 1. Basemap discreto

O mapa de fundo tem um papel só: dar orientação (rio, marginais, centro) sem competir com as trilhas. Fundo escuro faz as trilhas coloridas "acenderem". O exemplo oficial do TripsLayer usa justamente um basemap escuro ([código do exemplo](https://github.com/visgl/deck.gl/blob/master/examples/website/trips/app.tsx), estilo `https://tiles.openfreemap.org/styles/dark`).

### Opções comparadas

| Provedor | Chave | Limite | Atribuição exigida | Cabe no Peabiru? |
|---|---|---|---|---|
| OpenFreeMap (instância pública) | Não | Sem limite de views ou requests | OpenMapTiles e OpenStreetMap obrigatórios. O crédito ao OpenFreeMap é opcional | **Sim** |
| Protomaps (PMTiles hospedado) | Não | O do seu host | OpenStreetMap (ODbL) | Só fora do Pages |
| CARTO basemaps | Sim, desde os termos de 29/09/2026 | 5 M tiles/mês não comercial, 1 M comercial | "© OpenStreetMap contributors, © CARTO", visível | Não, por causa da chave |
| MapTiler Cloud Free | Sim | 5 mil sessões e 100 mil requests/mês. Ao passar, pausa até o mês seguinte | Logo do MapTiler no mapa | Não |

**OpenFreeMap.** Projeto com licença MIT, dados do OpenStreetMap, sem chave, sem cadastro e sem cookies. A instância pública "não tem limite de map views nem de requests", uso comercial permitido, sem SLA ([openfreemap.org](https://openfreemap.org/)). Estilos: Positron, Bright, Liberty, Dark, Fiord e 3D. Conferi que `https://tiles.openfreemap.org/styles/dark`, `/positron`, `/fiord` e `/liberty` respondem JSON. A atribuição sai automática no MapLibre. Em outro meio (print, vídeo) o texto é "OpenFreeMap © OpenMapTiles Data from OpenStreetMap", e as partes OpenMapTiles e OpenStreetMap são exigidas pelas licenças delas ([openfreemap.org](https://openfreemap.org/)). Os termos de uso só limitam download offline (3.000 tiles, 50 MB, 4 requests paralelos) e proíbem coleta automatizada. Não preveem bloqueio de domínio e avisam que o serviço pode acabar sem aviso ([openfreemap.org/tos](https://openfreemap.org/tos/)). Estilo customizado (feito no Maputnik, por exemplo) tem de ser hospedado como JSON próprio e passado ao MapLibre ([quick start](https://openfreemap.org/quick_start/)). É o que permite apagar POIs, rótulos de bairro e ícones, e escurecer as ruas. A documentação do deck.gl para MapLibre também registra que os demos usam OpenFreeMap ([using with MapLibre](https://deck.gl/docs/developer-guide/base-maps/using-with-maplibre)).

Risco: depender de um serviço gratuito sem SLA. Para portfólio, aceitável. O plano B está abaixo.

**Protomaps / PMTiles.** Builds diários do planeta em `maps.protomaps.com/builds`, licença ODbL como Produced Work, com atribuição ao OpenStreetMap. O planeta tem uns 120 GB (z0 a z15). A recomendação é copiar para o próprio storage, não fazer hotlink ([downloads](https://docs.protomaps.com/basemaps/downloads)). `pmtiles extract` recorta por `--bbox` ou `--region` e corta zoom com `--maxzoom` ([CLI](https://docs.protomaps.com/pmtiles/cli)). O pacote `@protomaps/basemaps` tem as variantes `white`, `grayscale` e `black`, feitas para visualização de dados ([flavors](https://docs.protomaps.com/basemaps/flavors)). A `black` seria a candidata.

O problema é hospedar no Pages:
- limite de 25 MiB por arquivo ([limites do Pages](https://developers.cloudflare.com/pages/platform/limits/));
- o MapLibre lê PMTiles por HTTP range request. Um post de Thomas Gauvin (19/08/2024) afirma que o Pages não atende range requests e contorna com um service worker que baixa o arquivo inteiro e fatia as respostas 206 ([post](https://staging-blog.pages.dev/writing/static-protomaps-on-cloudflare/)). **Não achei documentação oficial do Cloudflare confirmando ou negando** isso para o Pages. Teste com `curl -H 'Range: bytes=0-1023'` antes de decidir.

O caminho documentado pelo Protomaps no Cloudflare é R2 com um Worker ([deploy Cloudflare](https://docs.protomaps.com/deploy/cloudflare)). O R2 dá 10 GB-mês, 10 milhões de leituras por mês e egress grátis ([preço do R2](https://developers.cloudflare.com/r2/pricing/)). O guia cita Workers a US$ 5/mês e domínio próprio para cache, o que sai do custo zero.

**CARTO.** Os termos de 29/09/2026 dizem que o cliente "deve sempre usar os Basemap Services com suas próprias chaves de API", que o acesso grátis é para quem pede e usa uma chave emitida pelo CARTO, e que pedido sem chave válida pode receber marca d'água (seções 3.b, 3.d e 8). Limites: 5 milhões de tiles/mês não comercial, 1 milhão comercial. O acesso grátis pode ser suspenso a qualquer momento. Atribuição ao OSM e ao CARTO "proeminente e visível" ([termos](https://carto.com/legal/basemap-terms/), [página dos basemaps](https://carto.com/basemaps)). Positron e Dark Matter continuam ótimos como estética de referência. Chave exposta num site estático e dependência de cadastro contrariam o "sem chave".

**MapTiler.** O plano Free tem 5 mil sessões de mapa e 100 mil requests de API por mês, "adequado para teste, PoC, protótipo, uso pessoal ou não comercial", logo do MapTiler obrigatório no mapa, e "no plano FREE o serviço pausa até o mês seguinte" quando passa do limite ([preços](https://www.maptiler.com/cloud/pricing/)). Se um post viraliza, o mapa some.

### Como deixar o basemap discreto

- Partir do `dark` do OpenFreeMap e, no JSON próprio, tirar POIs, ícones e a maioria dos rótulos (deixar bairros grandes e o nome de vias expressas), baixar o contraste das ruas e deixar a água um tom acima do fundo. O screenshot do flow-of-taipei mostra o que acontece quando as ruas ficam claras demais: competem com as trilhas (ver seção 9).
- No modo interleaved do deck.gl com MapLibre, `beforeId` põe a camada do deck.gl embaixo dos rótulos do mapa ([using with MapLibre](https://deck.gl/docs/developer-guide/base-maps/using-with-maplibre)). Isso deixa os poucos rótulos que sobrarem legíveis por cima das trilhas. Essa página indica `MapLibreOverlay` de `@deck.gl/maplibre` para MapLibre v4.5.1, v5 e v6.
- `maxBounds` na Grande São Paulo e `renderWorldCopies: false` evitam que o visitante se perca. O controle de atribuição já vem compacto por padrão, e o logo do MapLibre não é obrigatório ([MapOptions](https://maplibre.org/maplibre-gl-js/docs/API/type-aliases/MapOptions/)).
- Atribuição do OSM segue as diretrizes da OSMF ([copyright](https://www.openstreetmap.org/copyright), [guia de atribuição](https://osmfoundation.org/wiki/Licence/Attribution_Guidelines)). Creditar a SPTrans como fonte dos dados no mesmo canto ou no painel.

## 2. Cor e realce das trilhas

### Props do TripsLayer

Da [documentação do TripsLayer](https://deck.gl/docs/api-reference/geo-layers/trips-layer) e da [PathLayer](https://deck.gl/docs/api-reference/layers/path-layer), da qual ele herda:

| Prop | Padrão | Para nós |
|---|---|---|
| `currentTime` | 0 | segundos desde a meia-noite, mesma unidade dos timestamps |
| `trailLength` | 120 | 120 a 300 s. O exemplo oficial usa 180 |
| `fadeTrail` | true | manter. Sem ele, `trailLength` não tem efeito |
| `getTimestamps` | `d => d.timestamps` | Float32. Época Unix crua perde precisão, por isso o tempo relativo |
| `widthUnits` | `'meters'` | `'pixels'` para largura constante em qualquer zoom |
| `widthMinPixels` / `widthMaxPixels` | 0 / sem limite | 1 a 2 px de mínimo, 4 a 6 px de máximo |
| `capRounded` / `jointRounded` | false / false | true / true, pontas e curvas arredondadas |
| `_pathType` | null | `'open'` com dados binários, pula a normalização |

O exemplo oficial NYC usa `trailLength: 180`, `widthMinPixels: 2`, `opacity: 0.3`, `capRounded` e `jointRounded` ligados, e duas cores, laranja `[253,128,93]` e verde-azulado `[23,184,190]` ([app.tsx](https://github.com/visgl/deck.gl/blob/master/examples/website/trips/app.tsx)).

O shader interpola a posição entre dois vértices consecutivos ([código do TripsLayer](https://github.com/visgl/deck.gl/blob/master/modules/geo-layers/src/trips-layer/trips-layer.ts)). Com um ponto a cada ~45 s, a trilha liga as posições em linha reta e corta quarteirão. Se ficar feio no zoom de bairro, o conserto é no pipeline (snap ao traçado da linha na silver ou gold), não na UI. Isso é dedução nossa a partir do shader.

### Cor por linha, sentido ou velocidade

- **Por linha**: com mais de mil linhas, nenhuma paleta categórica dá conta. Diretrizes de visualização costumam parar em 7 a 10 categorias. Serve só para destacar uma linha escolhida, com todo o resto em cinza.
- **Por sentido** (ida e volta): duas cores, como o NYC usa para os dois tipos de táxi. Visualmente interessante (o fluxo da manhã para o centro e da tarde para fora), mas difícil de explicar sem legenda.
- **Por velocidade**: é o que conversa com os indicadores do painel. A PathLayer aceita `getColor` por vértice quando os atributos são binários: "todos os outros atributos (`getColor`, `getWidth` etc.), se fornecidos, devem ter o mesmo layout (número de vértices) do buffer de `getPath`" ([PathLayer, seção de atributos binários](https://github.com/visgl/deck.gl/blob/master/docs/api-reference/layers/path-layer.md)). A velocidade é calculada no pipeline e vira um `Uint8` de cor por vértice.

Sugestão: abrir em **cor única** (um âmbar ou ciano), que é o visual mais limpo, e oferecer um alternador "colorir por velocidade" no painel.

### Blending aditivo

O padrão do luma.gl sobrescreve a cor de destino. Com operação `'add'`, as cores "clareiam aos poucos conforme elementos se sobrepõem", e com `'max'` a cor mais clara é preservada ([parâmetros do luma.gl](https://github.com/visgl/luma.gl/blob/master/docs/packages/core/api/parameters.md)). A configuração para testar no deck.gl 9:

```ts
parameters: {
  depthCompare: 'always',          // mapa 2D, sem z-fighting
  blendColorOperation: 'add',
  blendColorSrcFactor: 'src-alpha',
  blendColorDstFactor: 'one',
  blendAlphaSrcFactor: 'one',
  blendAlphaDstFactor: 'one-minus-src-alpha'
}
```

Os nomes dos fatores vêm do luma.gl. Não achei um exemplo oficial do deck.gl com essa combinação exata, então conferir na prática. `depthCompare: 'always'` é a recomendação oficial para camadas sem extrusão 3D ([tips and tricks](https://github.com/visgl/deck.gl/blob/master/docs/developer-guide/tips-and-tricks.md)). Essa mesma página explica que, no modo sobreposto, a composição final é feita pelo navegador via CSS, e sugere `mix-blend-mode` no canvas. Em fundo escuro o efeito equivalente seria `screen`, mas `multiply` é o que está documentado ali, para fundo claro.

### Como não virar borrão

- Trilha curta (o maior fator).
- Largura em pixels com teto (`widthMaxPixels`), para não engrossar no zoom.
- Opacidade de 0,2 a 0,4 com blending aditivo: onde passa um ônibus fica tênue, onde passam 50 acende. A densidade vira informação.
- Saturação limitada: com `'add'`, muitas cores somadas viram branco. Usar uma cor base não muito clara (por exemplo um âmbar médio) para o acúmulo ir até amarelo-claro, não até branco puro.
- No zoom da cidade inteira, os corredores devem aparecer como "rios". No zoom de bairro, como traços individuais. Se ficar pesado longe, dá para variar a opacidade pelo zoom.

### Paletas legíveis e para daltônicos

- Okabe-Ito, a paleta categórica de referência para daltonismo ([página dos autores](https://jfly.uni-koeln.de/color/)). Os hex usados no R são `#E69F00` laranja, `#56B4E9` azul-céu, `#009E73` verde-azulado, `#F0E442` amarelo, `#0072B2` azul, `#D55E00` vermelhão e `#CC79A7` roxo-avermelhado ([código-fonte do R, `palette.colors`](https://github.com/wch/r-source/blob/trunk/src/library/grDevices/R/colorstuff.R)). A página dos autores só traz a paleta em imagem. Para ida e volta, laranja `#E69F00` e azul-céu `#56B4E9` funcionam em fundo escuro.
- Para velocidade, uma escala sequencial perceptualmente uniforme: viridis, magma e cividis ([BIDS colormap](https://bids.github.io/colormap/), [d3-scale-chromatic](https://d3js.org/d3-scale-chromatic/sequential)). Em fundo escuro, cortar o trecho mais escuro da escala para a parte lenta não sumir no fundo. Evitar arco-íris. Se quiser algo do tipo, o Turbo foi desenhado para corrigir os defeitos do jet ([Google Research](https://research.google/blog/turbo-an-improved-rainbow-colormap-for-visualization/)).
- Para divergente (lento, normal, rápido), as escalas do [ColorBrewer](https://colorbrewer2.org/) marcadas como "colorblind safe".
- Cor nunca pode ser o único canal da informação (WCAG 1.4.1, [Use of Color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html)). A legenda de velocidade precisa de números (km/h) nas pontas.

## 3. Controles de tempo

### Padrões em produtos reais

- **Mini Tokyo 3D**: relógio com data e hora num cartão escuro no canto superior esquerdo. No modo playback, aparecem um botão "editar data e hora" e a velocidade com botões + e −, de 1x (tempo real) a 600x, em passos de 1 até 10x, de 10 até 100x e de 100 até 600x ([display modes](https://minitokyo3d.com/docs/master/user-guide/display-modes.html), [imagem do relógio](https://minitokyo3d.com/docs/master/images/clock-playback.jpg)).
- **kepler.gl**: barra de playback embaixo do mapa, com histograma da distribuição dos dados no tempo atrás do slider, janela de tempo móvel, velocidade em 1x, 2x e 4x, e zoom no próprio eixo do tempo ([playback](https://docs.kepler.gl/docs/user-guides/h-playback)). A camada Trip tem controle de "trail length" em segundos ([trip layer](https://docs.kepler.gl/docs/user-guides/c-types-of-layers/k-trip)).
- **TRAVIC** (Universidade de Freiburg): hora local exibida e controles de reprodução com velocidade ([travic.app](https://travic.app/)).
- **Exemplo oficial do deck.gl**: sem controle nenhum, só loop. Funciona como demo, não como produto ([trips example](https://deck.gl/examples/trips-layer)).
- **YouTube**, o modelo mental de todo mundo: espaço ou K para play/pausa, J e L voltam e avançam 10 s, setas 5 s com o foco na barra, 1 a 9 pulam para 10% a 90%, 0 volta ao início, Home e End, `<` e `>` mudam a velocidade, `,` e `.` andam quadro a quadro pausado ([atalhos do YouTube](https://support.google.com/youtube/answer/7631406?hl=en)).

### Proposta para o Peabiru

- **Relógio** no topo do painel, `HH:MM` grande com algarismos tabulares (`font-variant-numeric: tabular-nums`, [MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/font-variant-numeric)) para o número não "dançar". O dia da coleta em texto menor.
- **Play/pausa** ao lado do relógio, sempre visível.
- **Velocidade** em três ou quatro opções nomeadas pelo efeito, não só pelo multiplicador: "1 min por segundo" (60x), "4 min por segundo" (240x), "10 min por segundo" (600x). A 600x o dia passa em 144 s, a 240x em 6 min (conta nossa). Padrão sugerido: 240x ou 300x.
- **Scrubber de 0 h a 24 h** com marcas a cada 3 h e rótulos 0h, 6h, 12h, 18h, 24h. Atrás dele, o histograma de ônibus ativos por hora (sai pronto do gold), que mostra os dois picos antes mesmo de dar play. Clicar numa barra pula para a hora.
- **Marcadores de momentos**: "pico da manhã", "pico da tarde", "madrugada". Botões que pulam para a hora e recontam a história do dia.
- **Acessibilidade do scrubber**: seguir o exemplo de seek slider da WAI-ARIA APG, com `role="slider"`, `aria-valuemin`, `aria-valuemax`, `aria-valuenow` em segundos e `aria-valuetext` legível ("7 horas e 30 minutos"). Setas andam um passo, Page Up e Page Down andam 15 passos, Home e End vão às pontas ([APG seek slider](https://www.w3.org/WAI/ARIA/apg/patterns/slider/examples/slider-seek/)). Passo sugerido: 5 min, Page Up/Down de 1 h. Um `<input type="range">` nativo já entrega quase tudo isso.

### Atalhos de teclado

| Tecla | Ação | Onde vale |
|---|---|---|
| Espaço, K | play/pausa | página inteira, exceto com foco em botão (aí o espaço ativa o botão) |
| J / L | −15 min / +15 min | página inteira |
| Seta esquerda / direita | −5 min / +5 min | só com foco no scrubber |
| Page Up / Page Down | ±1 h | só com foco no scrubber |
| Home / End | 0 h / 24 h | só com foco no scrubber |
| `<` / `>` | velocidade | página inteira |
| Setas, + e − | mover e dar zoom no mapa | foco no mapa (padrão do MapLibre) |

O `KeyboardHandler` do MapLibre já usa setas para mover 100 px, `+`/`-` para zoom e Shift+setas para girar e inclinar ([KeyboardHandler](https://maplibre.org/maplibre-gl-js/docs/API/classes/KeyboardHandler/)). Por isso as setas do tempo ficam presas ao foco do scrubber. Listar os atalhos na página "Como funciona" e num tooltip do botão play.

## 4. Painel flutuante de indicadores

- **Posição**: canto superior esquerdo, 16 a 24 px das bordas, que é onde o Mini Tokyo 3D põe o relógio ([screenshot](https://minitokyo3d.com/images/screenshot1.jpg)). Os controles do MapLibre (zoom e atribuição) ficam nos cantos da direita.
- **Largura**: 320 a 360 px no desktop. Dá para um número grande, um rótulo e um minigráfico de 24 h por linha. Altura limitada a `calc(100vh - 48px)`, com rolagem interna se precisar, nunca passando da tela.
- **Fundo**: escuro e quase opaco. O `backdrop-filter: blur()` é suportado nos navegadores atuais ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/backdrop-filter)), mas com trilhas animadas por baixo o blur é refeito a cada quadro. Usar opacidade de 85% a 90% e um blur leve como acabamento, não como base do contraste. Conta nossa: texto `#E6E6E6` sobre painel `rgba(15,17,21,0.85)` com pixel branco por baixo dá fundo efetivo perto de `#333`, contraste cerca de 10:1. Com 60% de opacidade, o fundo efetivo vai a cerca de `#6F6F6F` e o contraste cai para perto de 4:1, abaixo de 4.5:1.
- **Hierarquia**, de cima para baixo:
  1. relógio e play (é o que dá sentido ao resto);
  2. "ônibus em circulação agora", número grande;
  3. velocidade média nos corredores, número grande e minigráfico de 24 h com marcador na hora atual;
  4. espera média no ponto, mesmo formato;
  5. velocidade e scrubber (podem morar aqui ou numa faixa própria);
  6. botão "Como funciona", discreto e de largura total, no pé do painel.
- **Minigráficos**: uma linha de 24 pontos, sem eixos, com a hora atual marcada por um ponto e uma linha vertical. Mostrar o valor atual em texto ao lado (o gráfico não substitui o número). O minigráfico é o que liga o painel ao mapa: o marcador anda junto com o relógio.
- **Não cobrir o mapa**: abrir a câmera com a cidade deslocada para a direita (o `padding` da câmera do MapLibre resolve) para o centro expandido não cair embaixo do painel. Botão para recolher o painel até ficar só o relógio.
- **Foco**: o painel fixo não pode esconder elementos focados por inteiro (WCAG 2.4.11, AA). Painel sempre aberto que cobre controles pode falhar. Painel recolhível ou que não se sobrepõe a controles passa ([Focus Not Obscured](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html)).
- **Atualização**: os indicadores mudam na troca de hora ou em passos de 15 min, não a cada quadro. Número que pisca o tempo todo não dá para ler.

## 5. Legenda e camadas de referência

- **Metrô e CPTM**: linhas finas (1 a 1,5 px), em cinza claro com opacidade de 30% a 40%, desenhadas embaixo das trilhas. As cores oficiais das linhas brigariam com a paleta dos ônibus. Se quiser a identidade, usar a cor oficial bem dessaturada ou só um pequeno rótulo com o número da linha nas estações principais. No Mini Tokyo 3D, os trilhos são o assunto e aparecem com cores fortes ([screenshot 2](https://minitokyo3d.com/images/screenshot2.jpg)). No Peabiru o assunto são os ônibus, então a hierarquia é a inversa.
- **Estações**: círculos pequenos vazados, só a partir de um zoom médio.
- **Corredores de ônibus**: contorno sutil, sempre visível ou só no hover, e realçado quando o usuário passa o mouse ou foca o indicador "velocidade nos corredores" no painel. Ligar painel e mapa assim explica o indicador sem texto.
- **Ordem das camadas**, de baixo para cima: basemap, metrô/CPTM, corredores, trilhas, rótulos do basemap (via `beforeId` no modo interleaved).
- **Legenda**: dentro do painel, não flutuando solta. Três itens no máximo: "ônibus" (amostra da trilha), "metrô e trem" (amostra da linha cinza) e, quando a cor por velocidade estiver ligada, a barra de cor com km/h nas pontas.
- **Contraste dos elementos gráficos**: a WCAG 1.4.11 (AA) pede 3:1 para partes de gráficos "necessárias para entender o conteúdo" contra as cores vizinhas ([Non-text Contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)). Para as trilhas, o fundo escuro dá isso de sobra. Para metrô e CPTM, a referência é decorativa, e a discrição proposital é defensável. Se quiser cumprir à risca, o cinza das linhas precisa de 3:1 contra o fundo do mapa.

## 6. Acessibilidade

- **Pausar é obrigatório.** WCAG 2.2.2 (nível A): conteúdo em movimento que começa sozinho, dura mais de 5 s e aparece junto de outro conteúdo precisa de um jeito de pausar, parar ou esconder. A exceção de "essencial" exige que tirar o movimento mude a natureza do conteúdo, e mesmo animação essencial pode ter pausa ([Pause, Stop, Hide](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide.html)). O botão de pausa já cumpre.
- **`prefers-reduced-motion`**: o usuário pediu ao sistema para minimizar "movimento não essencial". A MDN lembra que "escalar ou movimentar objetos grandes" é gatilho vestibular e que a ideia é remover, reduzir ou substituir a animação ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion)). Proposta: com `reduce`, abrir pausado às 7h30 com `trailLength` maior (um retrato das trilhas do pico), sem animações de câmera (`flyTo` vira `jumpTo`), e o play continua disponível. O MapLibre já tem a opção `reduceMotion`, que por padrão segue a preferência do sistema para a inércia dos gestos ([MapOptions](https://maplibre.org/maplibre-gl-js/docs/API/type-aliases/MapOptions/)). A WCAG 2.3.3 (AAA) trata de animação disparada por interação e lista `prefers-reduced-motion` como técnica suficiente. Animação que começa sozinha cai na 2.2.2 ([Animation from Interactions](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html)).
- **Flashes**: blending aditivo com muitas trilhas pode gerar áreas que acendem e apagam. Na troca de hora ou no loop da meia-noite, fazer uma transição suave, sem pulo de brilho ([Three Flashes](https://www.w3.org/WAI/WCAG22/Understanding/three-flashes-or-below-threshold.html)).
- **Contraste do texto**: 4.5:1 para texto normal e 3:1 para texto grande (18 pt, ou 14 pt em negrito). O contraste é medido contra o fundo sobre o qual o texto aparece, sem arredondar ([Contrast Minimum](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)). Com painel translúcido, calcular contra o pior caso (trilha branca por baixo), como na seção 4.
- **Teclado**: ordem de tab lógica (play, velocidade, scrubber, atalhos de hora, alternador de cor, "Como funciona", mapa). Foco visível com contorno de 3:1. Atalhos na seção 3. Modelo geral em [APG, keyboard interface](https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/).
- **Leitor de tela e canvas WebGL**: o canvas não tem conteúdo acessível. A documentação do MapLibre não traz opção de `aria-label` para o canvas ([MapOptions](https://maplibre.org/maplibre-gl-js/docs/API/type-aliases/MapOptions/)). Proposta:
  - contêiner do mapa com `role="img"` e `aria-label` descrevendo o que se vê ("Mapa de São Paulo com o trajeto dos ônibus ao longo do dia") ([MDN, role img](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/img_role));
  - o conteúdo de verdade está no painel, em HTML: hora, número de ônibus, indicadores. Isso já é a alternativa textual;
  - uma região `role="status"` (que é `aria-live="polite"`) anunciando só a troca de hora ("8 horas: 9.800 ônibus, velocidade média nos corredores 18 km/h"), nunca a cada quadro ([MDN, status](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/status_role), [aria-live](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Attributes/aria-live), [técnica ARIA22](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA22)). Anúncio só com o replay pausado ou em velocidade baixa, para não falar sem parar;
  - a página "Como funciona" em HTML normal, com a tabela dos indicadores por hora, é a versão completa sem mapa.
- **Alvos de toque**: 24 x 24 px CSS no mínimo, ou espaçamento equivalente (WCAG 2.5.8, AA) ([Target Size](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)). No mobile, mirar em 44 px para play e scrubber.
- **Reflow**: o painel tem de funcionar a 320 px de largura sem rolagem horizontal ([Reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)).

## 7. Mobile

- **Layout**: em tela estreita, o painel vira uma faixa compacta no topo, com relógio, play e um botão de expandir. Expandido, mostra indicadores e scrubber e pode ocupar a metade de cima ou de baixo da tela. A decisão de "não colado na borda inferior" é para desktop. No celular, um bottom sheet é o padrão que as pessoas conhecem ([Material 3, bottom sheets](https://m3.material.io/components/bottom-sheets/overview), página aberta, mas o conteúdo não carregou no fetch).
- **Scrubber no celular**: altura de toque de 44 px, polegar grande, e os botões de pular hora (pico da manhã, da tarde), que são mais fáceis que arrastar com precisão.
- **Gestos**: mapa em tela cheia, então `cooperativeGestures` fica desligado (ele exige dois dedos para mover, o que serve para mapa embutido numa página que rola) ([MapOptions](https://maplibre.org/maplibre-gl-js/docs/API/type-aliases/MapOptions/)). Aplicar o CSS que o deck.gl recomenda no canvas (`touch-action: none`, `user-select: none`, `-webkit-touch-callout: none`, `-webkit-tap-highlight-color: transparent`) para o toque não selecionar texto nem abrir menu ([tips and tricks, Mobile Browser Touch UI](https://github.com/visgl/deck.gl/blob/master/docs/developer-guide/tips-and-tricks.md)).
- **Desempenho**:
  - celulares modernos desenham bem, mas são "muito mais sensíveis a pressão de memória", o que pode reiniciar a aba ([performance do deck.gl](https://deck.gl/docs/developer-guide/performance));
  - `useDevicePixels: true` é o padrão e numa tela 3x gera muito mais pixels. `false` ou um número como 1,5 melhora o desempenho com alguma perda de nitidez ([Deck, useDevicePixels](https://deck.gl/docs/api-reference/core/deck#usedevicepixels));
  - para pouca memória, o deck.gl tem `_pickable: false` e `_typedArrayManagerProps: {overAlloc: 1, poolSize: 0}` ([tips and tricks](https://github.com/visgl/deck.gl/blob/master/docs/developer-guide/tips-and-tricks.md)). Não precisamos de picking nas trilhas;
  - "modo econômico" como o do Mini Tokyo 3D, que aumenta o intervalo de atualização e reduz consumo e aquecimento ([display modes](https://minitokyo3d.com/docs/master/user-guide/display-modes.html)). Para nós: limitar a 30 fps no celular ou com bateria baixa;
  - só a hora atual e a próxima em memória.
- **Contexto WebGL perdido**: o celular pode derrubar o contexto ao trocar de aba. Ouvir o evento e recriar ([MDN, isContextLost](https://developer.mozilla.org/en-US/docs/Web/API/WebGLRenderingContext/isContextLost), [WebGL best practices](https://developer.mozilla.org/en-US/docs/Web/API/WebGL_API/WebGL_best_practices)).

## 8. Performance e formato dos dados

### Quanto o deck.gl aguenta

Pela documentação: camadas básicas rodam a ~60 fps até ~1 milhão de itens num MacBook Pro 2015 e caem para 10 a 20 fps perto de 10 milhões. Entre 10 e 100 milhões, a maioria das camadas quebra ao gerar os buffers na GPU, e a saída é dividir em várias camadas. O Chrome limita cada alocação a 1 GB ([performance](https://deck.gl/docs/developer-guide/performance)).

Conta nossa: no pico, 10 mil veículos com um ponto a cada 45 s dão ~80 pontos por veículo por hora, ~800 mil vértices por hora. Uma ou duas horas carregadas (de 0,8 a 1,6 milhão de vértices) ficam na faixa confortável. Os 15 milhões do dia inteiro de uma vez, não.

### Carregar por hora

- Um arquivo por hora: `trips-00.bin` até `trips-23.bin`, mais um `index.json` com tamanhos e as séries de 24 h do painel.
- Carregar a hora atual e buscar a próxima em segundo plano quando o replay passar da metade da hora.
- Cada hora vira uma camada própria com `id` estável (`trips-07`, `trips-08`). A documentação recomenda adicionar blocos como camadas separadas com IDs únicos e usar `visible` em vez de remover a camada, porque remover descarta os buffers da GPU ([performance](https://deck.gl/docs/developer-guide/performance)). Descartar a hora antiga quando a nova estiver na tela.
- **Sobreposição**: cada arquivo começa `trailLength` segundos antes da hora (duplica um pouco de dado) para a trilha não nascer cortada na virada.
- Decodificar num Web Worker e transferir os `ArrayBuffer` para a thread principal, que custa "praticamente nada" ([performance, binary data](https://deck.gl/docs/developer-guide/performance)).

### Atributos binários

A PathLayer, e por herança o TripsLayer, aceita `data.attributes` com `data.startIndices` dizendo onde começa cada trajeto. Os demais atributos têm o mesmo layout de vértices de `getPath`, e `_pathType: 'open'` pula a normalização ([PathLayer](https://github.com/visgl/deck.gl/blob/master/docs/api-reference/layers/path-layer.md)). O exemplo oficial usa `startIndices` em `Uint16Array`. Com ~800 mil vértices por hora o índice passa de 65.535, então usar `Uint32Array`.

```ts
new TripsLayer({
  id: 'trips-07',
  data: {
    length: nTrips,
    startIndices,                                   // Uint32Array, nTrips + 1
    attributes: {
      getPath: {value: positions, size: 2},         // Float32Array lon,lat
      getTimestamps: {value: timestamps, size: 1},  // Float32Array, s desde 00:00
      getColor: {value: colors, size: 3}            // Uint8Array, opcional, por vértice
    }
  },
  _pathType: 'open',
  currentTime, trailLength: 180, fadeTrail: true,
  widthUnits: 'pixels', widthMinPixels: 1.5, widthMaxPixels: 5,
  capRounded: true, jointRounded: true
});
```

`getTimestamps` como atributo binário não está escrito na documentação do TripsLayer. No código, o atributo `timestamps` (WebGL) tem `size: 1` e accessor `getTimestamps`, o que indica que funciona do mesmo jeito que `getPath` ([trips-layer.ts](https://github.com/visgl/deck.gl/blob/master/modules/geo-layers/src/trips-layer/trips-layer.ts)). Testar cedo. O mesmo arquivo tem um caminho separado para WebGPU, que materializa os timestamps chamando o accessor por objeto. Fica a atenção se um dia o WebGPU for o padrão.

### Timestamps relativos e precisão

Os timestamps são Float32 no shader, e época Unix crua perde precisão. O teste é `Math.fround(t) === t` ([TripsLayer](https://deck.gl/docs/api-reference/geo-layers/trips-layer)). Segundos desde a meia-noite (0 a 86.400) cabem exatos: o Float32 representa inteiros exatos até 2^24 = 16.777.216 (conta nossa).

### Quantização de coordenadas

Conta nossa, para estimar:
- Float32 em lon/lat perto de −46,6° tem passo de 2^−18 grau, uns 0,4 m. Basta para exibir.
- No arquivo, dá para guardar menos: `Uint16` normalizado dentro da caixa da Grande São Paulo (cerca de 0,8° por 0,6°) dá passo de ~1,2e−5 grau, ~1,3 m. Decodifica no worker para Float32.
- Tempo em `Uint16`: segundos desde o início do arquivo (até ~3.900 s, contando a sobreposição).
- Total por ponto: 2 + 2 + 2 = 6 bytes. 15 milhões de pontos dão ~90 MB sem compressão, mais os `startIndices` e a cor opcional. Cabe no alvo de 100 MB, mas sem folga. Com gzip, coordenadas quantizadas de veículos que se movem pouco entre amostras devem comprimir bem, e codificar em delta (diferença para o ponto anterior do mesmo veículo) ajuda ainda mais. Ônibus parado na garagem pode sair do arquivo.
- Alternativa: `coordinateSystem: 'lnglat-offsets'` com `coordinateOrigin` no centro de SP. A documentação diz que, em escala local como uma cidade, os sistemas de offset dão "precisão muito alta", trocando exatidão de projeção por desempenho ([coordinate systems](https://deck.gl/docs/developer-guide/coordinate-systems)). Não é necessário com a precisão acima, mas fica a opção.
- Formato pronto em vez de binário próprio: Apache Arrow via loaders.gl ([loaders.gl arrow](https://loaders.gl/docs/modules/arrow)). O TripsLayer declara accessor compatível com Arrow (`arrow: 'row'` no código). Para um arquivo só nosso, um cabeçalho pequeno com arrays tipados é mais simples e não adiciona dependência.

### Compressão no Cloudflare Pages

- O Cloudflare comprime por tipo de conteúdo. A lista padrão tem texto, JSON, JS, CSS, SVG, fontes e wasm. `application/octet-stream` **não está na lista**. Se a origem já manda `content-encoding` compatível com o navegador, o Cloudflare repassa ([compression](https://developers.cloudflare.com/speed/optimization/content/compression/)).
- Não achei documentação oficial sobre como o Pages trata compressão ou arquivos `.br` e `.gz` pré-comprimidos. O `_headers` permite definir cabeçalhos por caminho, mas a página não diz se `Content-Encoding` é aceito ([headers](https://developers.cloudflare.com/pages/configuration/headers/)).
- **Recomendação**: não depender da borda. Comprimir com gzip no build (o arquivo `.bin.gz` tem tamanho conhecido para o limite de 25 MiB) e descomprimir no worker com `DecompressionStream('gzip')`, "Baseline amplamente disponível desde maio de 2023". A MDN também lista `brotli` e `zstd` como formatos aceitos e diz que partes da API têm suporte variado ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/DecompressionStream/DecompressionStream)). Gzip é a aposta segura. Cache longo com `Cache-Control: public, max-age=31536000, immutable` via `_headers` e nome de arquivo com hash.
- Limites do Pages: 25 MiB por arquivo, 20 mil arquivos no plano grátis ([limites](https://developers.cloudflare.com/pages/platform/limits/)).

### Outras dicas oficiais que se aplicam

- Accessor constante é muito mais barato que função. Com atributos binários, o problema some ([performance](https://deck.gl/docs/developer-guide/performance)).
- `pickable: false` (é o padrão) nas trilhas.
- Animar `currentTime` por `requestAnimationFrame`, recriando só o objeto da camada. Com atributos binários, nada é recalculado na CPU.
- Não usar o modo debug do luma.gl em produção.

## 9. Exemplos reais para referência visual

Todos os links abaixo foram abertos em 21/12/2026. Não achei nenhum projeto público de replay dos ônibus de São Paulo com a API Olho Vivo. Duas buscas que pareciam promissoras (um "Nordic Transit Replay" no GitHub Pages e o "vehicle timelapse" do transit.land) deram 404 e 403 e ficaram de fora.

### deck.gl, Trips Layer (táxis de NYC)
- Página: https://deck.gl/examples/trips-layer
- Código: https://github.com/visgl/deck.gl/tree/master/examples/website/trips
- Imagem: https://deck.gl/images/examples/trips-layer.jpg
- GIF animado: https://raw.githubusercontent.com/visgl/deck.gl-data/master/images/whats-new/trips-layer.gif
- Versão pydeck: https://raw.githubusercontent.com/visgl/deck.gl/master/bindings/pydeck/docs/gallery/images/trips_layer.png
- Faz bem: fundo azul-petróleo muito escuro, trilhas finas em duas cores, opacidade baixa, o brilho se acumulando nas avenidas. É a referência estética direta.
- Evitar: prédios 3D e câmera inclinada roubam atenção e custam GPU. Sem nenhum controle de tempo ou contexto (que hora é?).

### kepler.gl, camada Trip e playback
- Camada Trip: https://docs.kepler.gl/docs/user-guides/c-types-of-layers/k-trip
  - GIF: https://d1a3f4spazzrp4.cloudfront.net/kepler.gl/documentation/k-trip.gif
  - Cor por atributo: https://d1a3f4spazzrp4.cloudfront.net/kepler.gl/documentation/k-trip-attribute-colors.png
- Playback: https://docs.kepler.gl/docs/user-guides/h-playback
  - Barra com histograma: https://d1a3f4spazzrp4.cloudfront.net/kepler.gl/documentation/h-playback-1.png
  - Troca de velocidade: https://d1a3f4spazzrp4.cloudfront.net/kepler.gl/documentation/h-playback-2.gif
- Amostras: https://s3.amazonaws.com/uber-static/kepler.gl/sample/nyctrips.png e https://s3.amazonaws.com/uber-static/kepler.gl/sample/world_flight_s.png
- Faz bem: histograma atrás do scrubber, que mostra a forma do tempo antes do play. Relógio grande em cápsula escura sobre o mapa. A amostra de voos mostra bem o blending aditivo com cores quentes acendendo nos hubs.
- Evitar: a barra de playback de largura total, colada embaixo, é exatamente o que decidimos não fazer. Visual de ferramenta de analista, não de peça de portfólio.

### Mini Tokyo 3D
- Site: https://minitokyo3d.com/ (código MIT: https://github.com/nagix/mini-tokyo-3d)
- Screenshots: https://minitokyo3d.com/images/screenshot1.jpg (claro), https://minitokyo3d.com/images/screenshot2.jpg (escuro), https://minitokyo3d.com/images/screenshot3.jpg
- Relógio no modo playback: https://minitokyo3d.com/docs/master/images/clock-playback.jpg
- Edição de data e hora: https://minitokyo3d.com/docs/master/images/clock-edit.jpg
- Guia dos modos: https://minitokyo3d.com/docs/master/user-guide/display-modes.html
- Faz bem: cartão de relógio pequeno e escuro no canto superior esquerdo, sem cobrir o mapa. Velocidade com + e −. Modo econômico para celular. Tooltip com linha, próxima parada e horário. Interface traduzida inclusive para português do Brasil (README). Usa deck.gl com Mapbox GL e three.js (package.json).
- Evitar: muitos botões na coluna da direita. Linhas com cores oficiais saturadas e trens 3D, o que é certo para eles (trilho é o assunto) e errado para nós (metrô é só referência). Depende de token Mapbox.

### TRAVIC (Universidade de Freiburg)
- Site: https://travic.app/
- Faz bem: mundo inteiro com filtro por modo (ônibus, metrô, trem), hora local e velocidade de reprodução. Crédito à fonte de cada feed ao clicar no veículo.
- Evitar: o site avisa que está em manutenção e pode ficar fora do ar. Não achei imagem estática oficial. Se quiser, tire um print próprio.

### geOps mobility portal (mapa de transporte ao vivo)
- Página: https://mobility.portal.geops.io/world.geops.transit
- Faz bem: legenda curta pela borda do veículo (sem tempo real, pontual, 3 a 5 min de atraso, mais de 5 min, cancelado). É um bom modelo de legenda de três a cinco itens.
- Evitar: foco em tempo real, sem controle de replay.

### Flow of Taipei (ônibus de Taipé em deck.gl)
- Código: https://github.com/wuduhren/flow-of-taipei
- Screenshots: https://raw.githubusercontent.com/wuduhren/flow-of-taipei/master/img/screenshot-1.png e https://raw.githubusercontent.com/wuduhren/flow-of-taipei/master/img/screenshot-2.png
- Faz bem: é o caso mais parecido com o nosso (ônibus de uma cidade inteira, adaptado do exemplo trips), com laranja e ciano por sentido.
- Evitar: no screenshot, as ruas do basemap são quase tão claras quanto as trilhas, e os ônibus se perdem. É o exemplo do que acontece quando o basemap não é discreto.

### Google Maps com deck.gl TripsLayer
- Página: https://developers.google.com/maps/documentation/javascript/examples/deckgl-tripslayer
- Serve como mais uma variação do mesmo exemplo sobre outro basemap, bom para comparar como o fundo muda a leitura.

### POA Bus (Porto Alegre)
- Site: https://poabus.rafaaudibert.dev/ (código: https://github.com/rafaeelaudibert/POABus)
- Projeto brasileiro de linhas e paradas de Porto Alegre, atualizado por GitHub Action. Não é replay de posições. Serve como referência de projeto pessoal brasileiro de transporte publicado de graça.

### CARTO
- Exemplos de deck.gl com CARTO: https://github.com/CartoDB/deck.gl-examples
- Página dos basemaps (Positron, Dark Matter, Voyager): https://carto.com/basemaps
- O Dark Matter é a referência estética de "fundo quieto para dados", mesmo sem usar o serviço. Não consegui baixar as imagens de prévia da página (o servidor bloqueou o acesso automatizado). Se quiser, tire um print direto.

## Imagens sugeridas para referencias/

1. https://deck.gl/images/examples/trips-layer.jpg. A referência estética principal: fundo escuro, trilhas finas, brilho que se acumula.
2. https://raw.githubusercontent.com/visgl/deck.gl-data/master/images/whats-new/trips-layer.gif. O mesmo exemplo em movimento, para calibrar comprimento da trilha e velocidade.
3. https://minitokyo3d.com/images/screenshot2.jpg. Tema escuro com cartão de relógio no canto superior esquerdo, que é a posição do nosso painel.
4. https://minitokyo3d.com/docs/master/images/clock-playback.jpg. Relógio com velocidade em + e −, compacto e legível sobre o mapa.
5. https://minitokyo3d.com/images/screenshot1.jpg. Tema claro do mesmo produto, para comparar e ver o tooltip com linha e próxima parada.
6. https://d1a3f4spazzrp4.cloudfront.net/kepler.gl/documentation/h-playback-1.png. Histograma atrás do scrubber e relógio em cápsula, a ideia a copiar no nosso scrubber de 24 h.
7. https://d1a3f4spazzrp4.cloudfront.net/kepler.gl/documentation/k-trip.gif. Trilhas animadas com controle de playback, padrão de ferramenta.
8. https://s3.amazonaws.com/uber-static/kepler.gl/sample/world_flight_s.png. Blending aditivo com cores quentes acendendo onde há mais tráfego.
9. https://raw.githubusercontent.com/wuduhren/flow-of-taipei/master/img/screenshot-1.png. Ônibus de uma cidade inteira. Guardar como exemplo do que evitar: basemap claro demais compete com as trilhas.
10. https://d1a3f4spazzrp4.cloudfront.net/kepler.gl/documentation/k-trip-attribute-colors.png. Cor da trilha por atributo, referência para o modo "colorir por velocidade".
11. https://raw.githubusercontent.com/visgl/deck.gl/master/bindings/pydeck/docs/gallery/images/trips_layer.png. Variação do trips em outra moldura, para comparar enquadramento.
12. https://minitokyo3d.com/docs/master/images/clock-edit.jpg. Edição de hora em passos, se quisermos um "pular para hora" mais rico que o scrubber.

Sugestão extra: tirar prints próprios do estilo `dark` do OpenFreeMap em São Paulo (https://openfreemap.org/quick_start/ tem o seletor de estilos) e do TRAVIC, já que nenhum dos dois tem imagem oficial para baixar.
