# Pesquisa: mapa base OpenFreeMap e tipografia do replay

Pesquisa feita em 22/12/2026 para o módulo replay-web. Complementa [replay-web-ui-mapas.md](replay-web-ui-mapas.md), que já cobre a escolha do OpenFreeMap, a cor das trilhas, o painel e os exemplos de replay (deck.gl trips, kepler.gl, Mini Tokyo 3D, Flow of Taipei). Aqui o assunto é só o que dá pra mexer no mapa base, as fontes e três propostas de visual.

Todos os links foram abertos nessa data. Medidas marcadas como "medido aqui" foram feitas com `curl`, com a API do GitHub ou no navegador. Contas marcadas como "conta nossa" são aritmética, não vêm de fonte.

A galeria ao vivo fica em `referencias/galeria-openfreemap.html` (fora do git). Abre com duplo clique, mostra os cinco estilos em São Paulo, as três propostas aplicadas em JavaScript com trilhas fictícias e o painel simulado por cima, e as amostras de fonte. Prints de conferência: `referencias/galeria-openfreemap.png` (zoom 11) e `referencias/galeria-openfreemap-paulista.png` (zoom 14).

## Resumo

1. O OpenFreeMap tem cinco estilos que respondem hoje: `liberty`, `bright`, `positron`, `dark` e `fiord`. O `3d` citado no site respondeu 404.
2. Pra trilhas claras por cima, a base é o `dark`. Pra um visual claro, o `positron`. O `fiord` é escuro mas azul médio, as trilhas acendem menos.
3. Dá pra mexer em tudo: o estilo é um JSON da especificação de estilos do MapLibre. Cor, espessura e opacidade de cada camada (inclusive por zoom), esconder camada, filtrar, acrescentar camada nova a partir das mesmas tiles.
4. Editor visual: Maputnik, que abre o estilo do OpenFreeMap por URL. O JSON editado vai na pasta `public/` do Vite e sobe junto no Cloudflare Pages.
5. As tiles do OpenMapTiles já trazem metrô e trem (classes `rail` e `transit`, inclusive túneis). Dá pra desenhar metrô e CPTM discretos sem arquivo próprio, pelo menos como protótipo.
6. Fontes dos rótulos do mapa: o OpenFreeMap só serve Noto Sans (Regular, Bold, Italic). Há três jeitos de usar outra fonte no MapLibre 6: gerar PBFs (font-maker), `font-faces` apontando pra um woff2, ou tirar o `glyphs` do estilo e usar fonte web comum. Os três foram testados na galeria.
7. A fonte da interface (painel, relógio) é CSS comum e independe do mapa. Pro relógio, `font-variant-numeric: tabular-nums` com uma fonte que tenha algarismos tabulares. DM Sans não tem; as outras doze testadas têm.
8. Recomendação: proposta A (noturno azulado, trilha âmbar, Inter no mapa e no painel). B e C ficam como alternativas.

---

## 1. Os estilos do OpenFreeMap

A página de início rápido oferece Positron, Bright e Liberty, com links pro Maputnik para cada um, e cita também Dark, Fiord e 3D ([quick start](https://openfreemap.org/quick_start/)). O repositório de estilos explica de onde vem cada um e diz que Dark e Fiord "não são oferecidos no Quick Start por enquanto", com as URLs diretas ([openfreemap-styles](https://github.com/hyperknot/openfreemap-styles)).

Medido aqui (`curl` em cada URL, 22/12/2026):

| Estilo | URL | Camadas | Origem | Para que serve |
|---|---|---|---|---|
| liberty | `https://tiles.openfreemap.org/styles/liberty` | 111 | fork do OSM Liberty, "fresh and alive" | mapa geral colorido, com POIs e ícones |
| bright | `https://tiles.openfreemap.org/styles/bright` | 119 | fork do OSM Bright (OpenMapTiles) | mapa geral colorido, mais saturado |
| positron | `https://tiles.openfreemap.org/styles/positron` | 55 | fork do Positron (OpenMapTiles) | claro e quieto, sem POIs, feito pra dados por cima |
| dark | `https://tiles.openfreemap.org/styles/dark` | 47 | fork do Dark Matter (OpenMapTiles) | escuro quase preto, pra dados por cima |
| fiord | `https://tiles.openfreemap.org/styles/fiord` | 48 | fork do Fiord Color (OpenMapTiles) | escuro azul-ardósia, médio |
| 3d | `https://tiles.openfreemap.org/styles/3d` | | | respondeu 404. Não achei URL pública |

O README do repositório diz que Bright, Positron, Dark e Fiord foram abandonados no projeto de origem, que o trabalho atual é deixar Bright, Liberty e Positron consistentes, que o Positron teve os POIs removidos, e que Dark e Fiord "não estão completos": são os originais, só com a fonte trocada para Noto Sans ([openfreemap-styles](https://github.com/hyperknot/openfreemap-styles)). Na prática, o `dark` funciona bem (é o que o exemplo oficial do TripsLayer usa, ver a pesquisa anterior), mas não espere correções nele.

Todos usam o mesmo `glyphs` (`https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf`), o mesmo sprite e as fontes `searchable` só da família Noto Sans (medido aqui, lendo os JSON).

### Qual combina com trilhas claras

- **dark**: fundo `rgb(12,12,12)`, água `rgb(27,27,29)`, ruas entre `#181818` e `#2a2a2a`, rótulos `rgb(101,101,101)` (lido do JSON). É o melhor ponto de partida: tudo já está perto do preto, basta escolher uma temperatura (azulada ou neutra). No zoom 11 o original mostra uma via expressa num cinza claro que chama atenção (visível no print da galeria); vale escurecer.
- **positron**: fundo `rgb(242,243,240)`, ruas brancas, rótulos de cidade em preto (`#000`). Pra trilhas, só com cor escura e saturada e sem blending aditivo (que no claro estoura pra branco).
- **fiord**: fundo `#45516E`, ruas `hsl(224,22%,45%)`. Escuro, mas com luminância média, então trilhas claras têm menos contraste. Bonito, porém compete mais.
- **liberty** e **bright**: coloridos, com ícones e muitos rótulos. Ruins como fundo de dados densos.

## 2. O quanto dá pra personalizar

O estilo é um documento JSON da [MapLibre Style Specification](https://maplibre.org/maplibre-style-spec/). Cada item de `layers` desenha uma camada de uma fonte de dados (`source-layer` das tiles OpenMapTiles), com propriedades de `paint` (cor, opacidade, largura) e `layout` (visibilidade, fonte, tamanho do texto) ([layers](https://maplibre.org/maplibre-style-spec/layers/)).

O que dá pra mudar, com exemplos reais das camadas do `dark`:

- **Cor de qualquer coisa**: `background-color` da camada `background`, `fill-color` de `water`, `landuse_park`, `landcover_wood`, `landuse_residential`, `building`, `line-color` de `highway_minor`, `highway_major_inner`, `highway_motorway_inner` e assim por diante.
- **Esconder**: `layout.visibility: "none"`, padrão `"visible"` ([layers](https://maplibre.org/maplibre-style-spec/layers/)). Serve pra POIs, nomes de rua, fronteiras, setas de mão única (`road_oneway`), aeroporto.
- **Espessura e opacidade por zoom**: `line-width`, `line-opacity`, `fill-color` e afins aceitam expressões `interpolate` sobre `["zoom"]` ([layers](https://maplibre.org/maplibre-style-spec/layers/), [expressions](https://maplibre.org/maplibre-style-spec/expressions/)). O próprio `dark` já faz isso, por exemplo `highway_minor` com `["interpolate", ["exponential", 1.55], ["zoom"], 13, 1.8, 20, 20]`.
- **Faixa de zoom**: `minzoom` e `maxzoom` por camada. Na galeria, os nomes de rua só aparecem a partir do zoom 14.
- **Filtros**: `filter` escolhe quais feições a camada desenha.
- **Camada nova a partir das mesmas tiles**. O esquema do OpenMapTiles tem as camadas `water`, `landuse`, `landcover`, `park`, `building`, `transportation`, `transportation_name`, `place`, `poi`, `boundary` e outras ([schema](https://openmaptiles.org/schema/)). Na camada `transportation`, a classe vem de `highway`, `railway`, `busway` e outras tags ([transportation.yaml](https://raw.githubusercontent.com/openmaptiles/openmaptiles/master/layers/transportation/transportation.yaml)), e o SQL do projeto põe `rail`, `narrow_gauge`, `preserved` e `funicular` na classe `rail` e `subway`, `light_rail`, `monorail` e `tram` na classe `transit` ([class.sql](https://raw.githubusercontent.com/openmaptiles/openmaptiles/master/layers/transportation/class.sql)). Há também a classe `busway` (tag `highway=busway`). Não conferi se os corredores de São Paulo estão marcados assim no OSM.

- **Idioma e caixa dos rótulos**: o `dark` monta o texto com `["coalesce", ["get","name_en"], ["get","name"]]` e `text-transform: uppercase` (lido do JSON). Ou seja, prefere o nome em inglês quando o OSM tem um. Pra garantir português, trocar por `["coalesce", ["get","name:pt"], ["get","name"]]`; o esquema oferece `name:xx` por idioma ([schema](https://openmaptiles.org/schema/)). Não conferi quantos lugares de São Paulo têm `name:en` diferente do nome local.

### Metrô e CPTM direto das tiles

O `dark` original só desenha trilho de metrô a partir do zoom 16 e esconde túneis (filtro `brunnel != tunnel`, lido do JSON), por isso o metrô some. Na galeria, uma camada nova com `filter: ["match", ["get","class"], ["rail","transit"], true, false]`, sem filtro de túnel, cinza-azulado com 40% de opacidade, mostra Linha 2 sob a Paulista e as linhas da CPTM já no zoom 11. Isso pode substituir ou adiantar o `reference.json` do spec. Fica a ressalva: a geometria é a do OSM no momento das tiles do OpenFreeMap, sem atributo de número de linha nem cor oficial. Pra rotular "Linha 4" ou realçar uma linha, o GeoSampa continua sendo o caminho.

### Ferramentas

- **Maputnik**: editor visual de estilos MapLibre, licença MIT, roda no navegador e guarda tudo no armazenamento local, com CLI e Docker para desenvolvimento local ([README](https://github.com/maplibre/maputnik)). O endereço atual é <https://maplibre.org/maputnik/>. Ele lê o parâmetro `?style=` da URL ([urlopen.ts](https://github.com/maplibre/maputnik/blob/main/src/libs/urlopen.ts)), então `https://maplibre.org/maputnik/?style=https://tiles.openfreemap.org/styles/dark` abre o `dark` pronto pra editar. A página do OpenFreeMap aponta para o endereço antigo (`maputnik.github.io/editor`), que hoje redireciona.
- **Editor no site do OpenFreeMap**: não existe. O que o site tem é um seletor de estilos no mapa de exemplo e os links pro Maputnik ([quick start](https://openfreemap.org/quick_start/)). O "dá pra mexer em tudo" vem do Maputnik.
- **Em código**: `map.setPaintProperty`, `map.setLayoutProperty`, ou `setStyle(url, { transformStyle })`, que "permite modificar um estilo depois de baixado e antes de ser aplicado ao mapa" ([StyleSwapOptions](https://maplibre.org/maplibre-gl-js/docs/API/type-aliases/StyleSwapOptions/)). A galeria faz o equivalente: `fetch` do JSON, troca de cores num objeto e entrega ao `new Map({ style })`.

### Hospedar o JSON editado

O OpenFreeMap diz que, com estilo customizado, "você precisa hospedar o JSON do estilo e usar a URL dele no MapLibre" ([quick start](https://openfreemap.org/quick_start/)). Pro Peabiru:

- Exportar do Maputnik e salvar em `web/public/map-style.json` (o Vite copia `public/` sem processar). O arquivo do `dark` tem 21 KB (medido aqui).
- O `sources` continua apontando pras tiles do OpenFreeMap, e o `glyphs` e o `sprite` também, a menos que se troque a fonte (seção 3).
- Alternativa sem arquivo: guardar só a lista de mudanças em TypeScript e aplicar com `transformStyle` sobre o `dark` original. É menos coisa versionada, mas quebra se o OpenFreeMap renomear camadas. Como o `dark` está congelado (README acima), o risco é baixo. Eu prefiro o arquivo próprio: o mapa não muda sem a gente saber.
- O Pages aceita até 20 mil arquivos por site no plano grátis e 25 MiB por arquivo ([limites](https://developers.cloudflare.com/pages/platform/limits/)).

## 3. Fontes no mapa

### Como o MapLibre desenha texto

Por padrão, o texto do mapa não usa CSS. A propriedade raiz `glyphs` é "um modelo de URL para carregar conjuntos de glyphs SDF em formato PBF", com `{fontstack}` (os nomes do `text-font` juntados por vírgula) e `{range}` (blocos de 256 pontos Unicode, por exemplo `0-255` pra Latin básico e Latin-1) ([glyphs](https://maplibre.org/maplibre-style-spec/glyphs/)). Cada camada de texto escolhe a fonte em `layout.text-font`, cujo padrão é `["Open Sans Regular","Arial Unicode MS Regular"]` ([layers](https://maplibre.org/maplibre-style-spec/layers/)).

O `0-255` cobre todos os acentos do português (á, â, ã, à, é, ê, í, ó, ô, õ, ú, ç). Nome de rua com travessão ou aspas curvas puxa também o bloco `8192-8447`.

### O que o OpenFreeMap serve

Os estilos usam só `Noto Sans Regular`, `Noto Sans Bold` e `Noto Sans Italic` (lido dos JSON). O script de fontes deles copia as pastas `Noto*` do repositório `maplibre/demotiles` ([fonts/README.md](https://github.com/hyperknot/openfreemap-styles/blob/main/fonts/README.md), [collect.sh](https://github.com/hyperknot/openfreemap-styles/blob/main/fonts/collect.sh)), que tem Noto Sans Bold, Italic e Regular e duas Open Sans ([demotiles/font](https://github.com/maplibre/demotiles/tree/gh-pages/font)). Medido aqui: as três Noto respondem 200, `Noto Sans Medium` e `Open Sans Regular` respondem 404. O OpenFreeMap não publica uma lista de fontstacks; essa é a lista efetiva.

Tamanhos medidos aqui: `Noto Sans Regular/0-255.pbf` tem 77 KB, 43 KB com gzip (o servidor manda `content-encoding: gzip` e `cache-control: max-age=604800`). A pasta inteira da Noto Sans Regular no demotiles tem 257 arquivos e 34,5 MB, mas o navegador só baixa os blocos que os rótulos visíveis usam.

### Três jeitos de usar outra fonte nos rótulos

**a) Gerar PBFs e hospedar.** O [font-maker](https://github.com/maplibre/font-maker) (BSD-3, ativo) é uma página web, <https://maplibre.org/font-maker/>: escolhe o TTF/OTF e baixa um ZIP com todos os blocos. Tem uso por linha de comando no CONTRIBUTING. O README avisa que, se o caractere não existir na fonte, o MapLibre não desenha nada no lugar. Outras ferramentas mantidas: [node-fontnik](https://github.com/mapbox/node-fontnik) (BSD-3) e [sdf_font_tools](https://github.com/stadiamaps/sdf_font_tools) (Rust, BSD-3). Fontes já convertidas: [protomaps/basemaps-assets](https://github.com/protomaps/basemaps-assets) e [openmaptiles/fonts](https://github.com/openmaptiles/fonts).

Pra hospedar: a pasta `fonts/Inter Regular/0-255.pbf` etc. em `public/`, e `"glyphs": "https://<site>/fonts/{fontstack}/{range}.pbf"`. A especificação pede URL absoluta ([glyphs](https://maplibre.org/maplibre-style-spec/glyphs/)), então o código monta a URL com `location.origin` no `transformStyle`. Tamanho, conta nossa a partir da Noto: uns 80 KB por bloco latino, uns 250 KB por peso pros blocos que o português usa, e o resto dos 256 arquivos são pequenos ou vazios. Dois pesos ficam em torno de 0,5 MB no repositório e uns 100 KB baixados por visita. São 256 arquivos por fontstack, longe do limite de 20 mil. Atenção: o `text-font` de todas as camadas precisa apontar pro nome da pasta nova, senão o MapLibre pede uma combinação que não existe e dá 404.

**b) `font-faces` com um arquivo de fonte comum (MapLibre GL JS 6.7 ou mais).** A propriedade `font-faces` "especifica quais arquivos de fonte usar para desenhar texto", com `unicode-range` opcional; caracteres não cobertos caem no `glyphs` ([font-faces](https://maplibre.org/maplibre-style-spec/font-faces/)). Entrou no GL JS 6.7.0 com `map.setFontFaces` ([CHANGELOG](https://github.com/maplibre/maplibre-gl-js/blob/main/CHANGELOG.md)), e o exemplo oficial diz que "qualquer coisa que o navegador consiga usar pra desenhar texto" serve ([exemplo font-faces](https://maplibre.org/maplibre-gl-js/docs/examples/style-labels-with-font-faces/)). Na galeria, a proposta A mapeia o nome `Noto Sans Regular` pro woff2 latino da Inter do Fontsource (24 KB, medido aqui) e mantém o `glyphs` do OpenFreeMap como reserva. Funcionou: o woff2 é baixado e os rótulos saem em Inter. O truque de reaproveitar o nome `Noto Sans Regular` evita que a reserva peça um fontstack que não existe. É o caminho mais barato: um ou dois arquivos woff2 em `public/`, sem conversão.

**c) Sem `glyphs`: fonte web ou do sistema.** Se o estilo não tem `glyphs`, o `text-font` vira uma lista de nomes de fontes locais e o MapLibre desenha o texto com as fontes do navegador. Isso vale desde o GL JS 5.11.0 ([CHANGELOG](https://github.com/maplibre/maplibre-gl-js/blob/main/CHANGELOG.md), [layers, text-font](https://maplibre.org/maplibre-style-spec/layers/)). O exemplo oficial carrega uma fonte do Google Fonts por CSS e chama `document.fonts.load` antes de criar o mapa ([exemplo web fonts](https://maplibre.org/maplibre-gl-js/docs/examples/style-labels-with-web-fonts/)). Na galeria, a proposta B faz isso com IBM Plex Sans e funcionou. Riscos: se a fonte não carregou ainda, o rótulo sai na fonte de reserva; e o MapLibre gera o SDF de cada letra no próprio navegador, o que é custo de CPU no começo (não medi).

Pro Peabiru, o (b) é o que eu escolheria: arquivo pequeno, mesma fonte do painel, reserva garantida.

### Fonte da interface

O painel, o relógio e a página "Como funciona" são HTML. A fonte vem de `@font-face` ou de um pacote do Fontsource importado no Vite, e não tem nada a ver com o `glyphs`. Pro relógio, `font-variant-numeric: tabular-nums` faz cada algarismo ter a mesma largura ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/font-variant-numeric)), desde que a fonte tenha o recurso OpenType `tnum` ou algarismos já de largura fixa. Pra não depender do Google Fonts em produção, o Fontsource publica as mesmas fontes como pacote npm e no CDN (`https://cdn.jsdelivr.net/fontsource/fonts/<id>@<versão>/<subset>-<peso>-normal.woff2`) ([Fontsource](https://fontsource.org/fonts/inter)). Como pacote npm, a dependência precisa de aprovação, como as outras.

## 4. Ideias de tipografia

Verificação feita aqui: baixei os TTFs do repositório [google/fonts](https://github.com/google/fonts) e conferi com fontTools os acentos do português e a presença de `tnum`; depois, no navegador, medi se "00:00:00" e "11:11:11" ficam com a mesma largura com `tabular-nums`. Todas estão na pasta `ofl/` do repositório, ou seja, SIL Open Font License 1.1 ([OFL](https://openfontlicense.org/)), e o Fontsource confirma `OFL-1.1` na API de cada uma. Todas têm os acentos do português.

| Fonte | Links | tnum | Por que serve |
|---|---|---|---|
| Inter | [Google Fonts](https://fonts.google.com/specimen/Inter), [site](https://rsms.me/inter/) | sim, e zero cortado (`zero`) | desenhada pra tela, boa em tamanho pequeno. Serve pro mapa, painel e relógio |
| IBM Plex Sans | [Google Fonts](https://fonts.google.com/specimen/IBM+Plex+Sans), [repo](https://github.com/IBM/plex) | algarismos já tabulares por padrão | tom técnico, cara de instrumento |
| IBM Plex Mono | [Google Fonts](https://fonts.google.com/specimen/IBM+Plex+Mono), [repo](https://github.com/IBM/plex) | monoespaçada | relógio, combinando com o Plex Sans |
| JetBrains Mono | [Google Fonts](https://fonts.google.com/specimen/JetBrains+Mono), [site](https://www.jetbrains.com/lp/mono/) | monoespaçada | relógio muito legível, olho grande |
| Space Grotesk | [Google Fonts](https://fonts.google.com/specimen/Space+Grotesk), [repo](https://github.com/floriankarsten/space-grotesk) | sim | números com personalidade, bom pro relógio e títulos |
| Manrope | [Google Fonts](https://fonts.google.com/specimen/Manrope) | sim | geométrica moderna, painel |
| Barlow e Barlow Condensed | [Barlow](https://fonts.google.com/specimen/Barlow), [Condensed](https://fonts.google.com/specimen/Barlow+Condensed), [repo](https://github.com/jpt/barlow) | sim | clima de sinalização. A condensada cabe nomes longos de avenida no mapa |
| Roboto Flex | [Google Fonts](https://fonts.google.com/specimen/Roboto+Flex), [repo](https://github.com/googlefonts/roboto-flex) | algarismos já tabulares | variável com largura e tamanho óptico. O woff2 variável tem 326 KB, pesado pro ganho |
| Noto Sans | [Google Fonts](https://fonts.google.com/specimen/Noto+Sans), [Noto](https://notofonts.github.io/) | algarismos já tabulares | a fonte que o mapa já usa. Painel igual ao mapa sem esforço |
| Atkinson Hyperlegible Next | [Google Fonts](https://fonts.google.com/specimen/Atkinson+Hyperlegible+Next), [repo](https://github.com/googlefonts/atkinson-hyperlegible-next) | sim | feita pra baixa visão, letras bem distintas |
| Public Sans | [Google Fonts](https://fonts.google.com/specimen/Public+Sans), [repo](https://github.com/uswds/public-sans) | sim | neutra, painel |
| DM Sans (contraexemplo) | [Google Fonts](https://fonts.google.com/specimen/DM+Sans) | **não** | sem `tnum` e com algarismos proporcionais. Na medição, "00:00:00" deu 186,6 px e "11:11:11" deu 102,6 px. Evitar no relógio |

Tamanho do woff2 latino, peso 400, no CDN do Fontsource (medido aqui): de 12 KB (Atkinson Hyperlegible Next) a 24 KB (Inter).

### Pares sugeridos

| Rótulos do mapa | Painel | Relógio | Comentário |
|---|---|---|---|
| Inter (font-faces) | Inter | Inter 600 com `tabular-nums` | uma família só, a mais segura |
| IBM Plex Sans | IBM Plex Sans | IBM Plex Mono 500 | técnico, coerente |
| Noto Sans (padrão) | Public Sans ou Manrope | JetBrains Mono 600 | zero trabalho no mapa |
| Barlow Condensed | Barlow | Barlow Condensed 600 | cara de placa de transporte |
| Noto Sans (padrão) | Atkinson Hyperlegible Next | Atkinson Hyperlegible Next 700 | foco em legibilidade |

## 5. Referências de mapa base personalizado

Complementam os exemplos de replay da pesquisa anterior.

- **Protomaps basemaps, flavors.** Cinco variantes: `light` e `dark` "de uso geral, com ícones", e `white`, `grayscale` e `black` descritas como "flavor para visualização de dados". Um flavor é um objeto de cores que se sobrescreve com spread, por exemplo `{...namedFlavor("light"), buildings: "red"}` ([flavors](https://docs.protomaps.com/basemaps/flavors), [repo](https://github.com/protomaps/basemaps), [visualizador](https://maps.protomaps.com/)). O que copiar: a ideia de um flavor "black" sem ícones, e definir a paleta como uma lista curta de cores nomeadas que gera o estilo inteiro.
- **VersaTiles.** Paletas `colorful`, `natural`, `muted`, `gray` e `toner`, cada uma com versão clara e escura, mais temas parecidos com Positron/Dark Matter (`positrino`) e Fiord (`fnord`). Tem uma opção `recolor` (exemplo `recolor: { gamma: 0.5 }`) que mexe no estilo todo de uma vez; código MIT ([versatiles-style](https://github.com/versatiles-org/versatiles-style), [site](https://versatiles.org/), [playground](https://versatiles.org/playground/)). O que copiar: tratar a cor do basemap como uma transformação global (gama, saturação) em vez de camada por camada.
- **CARTO Dark Matter e Positron.** O repositório oficial descreve o Positron como "bom para dados de ponto" e o Dark Matter como "bom para dados de polígono e linha" ([basemap-styles](https://github.com/CartoDB/basemap-styles)). Não usamos o serviço (pesquisa anterior), mas o `dark` do OpenFreeMap é fork do Dark Matter, então a estética já é essa.
- **Stamen Toner (hoje na Stadia Maps).** Mapas "preto e branco de alto contraste", com variantes Lite, Dark e Blacklite; a Stadia também tem o Alidade Smooth, "feito para mapas com muitos marcadores ou sobreposições" ([temas Stadia](https://docs.stadiamaps.com/themes/)). Não conferi as regras de chave da Stadia; aqui é só referência estética. O que copiar: o Toner mostra que dá pra orientar só com água, vias principais e poucos nomes.
- **All Transit, de Kyle Barron.** Rotas e uma animação de horários de todo o transporte dos EUA com `TripsLayer` sobre tiles OpenMapTiles, site estático no GitHub Pages, e `useDevicePixels: false` pra animação ficar fluida em tela de alta densidade ([post](https://kylebarron.dev/blog/all-transit/), [mapa](https://all-transit.com)). O que copiar: é o caso mais parecido em stack (deck.gl + OpenMapTiles + estático).
- **OpenStreetMap Americana.** Estilo MapLibre feito do zero, CC0, ativo, com linhas e rótulos desenhados com cuidado e legenda dinâmica ([repo](https://github.com/osm-americana/openstreetmap-americana), [mapa](https://americanamap.org/)). O que copiar: o código mostra como um projeto grande organiza um estilo em módulos de camadas, útil se o nosso JSON crescer.
- **Datawrapper, locator maps.** Jornalismo de dados com MapLibre: quatro estilos (Light, Gray, Earth, Maritime) e elementos que o autor liga e desliga (rótulos, prédios, ruas, áreas urbanas, verde, fronteiras, água) ([guia](https://www.datawrapper.de/docs/how-to-create-a-locator-map-design-the-map)). O que copiar: a lista de elementos é exatamente o que vale expor como "camadas" no nosso JSON.
- **Exemplos oficiais do MapLibre sobre fontes**: [web fonts](https://maplibre.org/maplibre-gl-js/docs/examples/style-labels-with-web-fonts/) e [font-faces](https://maplibre.org/maplibre-gl-js/docs/examples/style-labels-with-font-faces/). Mais limitações de texto no MapLibre no guia de [wipfli](https://github.com/wipfli/about-text-rendering-in-maplibre).

Não achei projeto público que junte OpenFreeMap e animação de veículos; uma busca só trouxe projetos com MapLibre e outros basemaps.

## 6. Três propostas para o Peabiru

As três estão aplicadas ao vivo na galeria. Contrastes calculados com a fórmula de luminância relativa da WCAG (conta nossa). Pros elementos gráficos, a referência é 3:1 ([Non-text Contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)); pro texto, 4.5:1. Metrô e ruas ficam abaixo de 3:1 de propósito, são decoração (pesquisa anterior, seção 4).

### A. Noturno azulado (recomendada)

- **Base**: `dark`.
- **Mudanças no JSON**:
  - `background` `#0B1220`; `water` e `waterway` `#13243B`; `landcover_wood` e `landuse_park` `#0F1C26`; `landuse_residential` `#0D1628`; `building` `#0E1830` com contorno `#15213A`.
  - `highway_path` `#111B2E`; `highway_minor` `#141F35`; `highway_major_casing` `#1F2D47`; `highway_major_inner` e `highway_major_subtle` `#1A2740`; `highway_motorway_casing` `#2A3B5A`; `highway_motorway_inner` `#24344F` (substitui a interpolação do original, que fica clara no zoom baixo); `highway_motorway_subtle` `#1A2740`.
  - Rótulos `place_*` `#7F93B2` com halo `rgba(11,18,32,0.85)`; `highway_name_other` `#5C6F8E`, só do zoom 14 pra cima; `highway_name_motorway` `#6F84A3`; `water_name` `#4D6A93`.
  - Escondidas: `railway*`, `boundary_*`, `road_oneway*`, `aeroway-taxiway`, `aeroway-runway-casing`.
  - Nova: `peabiru-metro-trem` (classes `rail` e `transit`), `#8FA3BF` com 40% de opacidade, largura de 0,6 px (z10) a 1,4 px (z14).
- **Trilhas**: âmbar `#F5A524`, que no blending aditivo acumula pra amarelo-claro sem virar branco.
- **Fontes**: mapa em Inter via `font-faces`; painel e relógio em Inter.
- **Contraste**: trilha contra fundo 9,2:1, contra via expressa 6,1:1; rótulo de bairro 6,0:1; ruas 1,3 a 1,5:1 (discretas); metrô efetivo `#404C60`, 2,2:1; texto `#E6EBF2` no painel `#0E1627` 15:1. Uma trilha sozinha a 35% de opacidade fica em 2,1:1, ou seja, um ônibus isolado é tênue e o corredor cheio acende. É o efeito procurado, mas vale um mínimo de 0,5 de opacidade se o ônibus isolado tiver de ser visível.

### B. Grafite neutro

- **Base**: `dark`.
- **Mudanças no JSON**:
  - `background` `#151515`; `water` e `waterway` `#1E2428`; `landcover_wood` e `landuse_park` `#1A1D1B`; `landuse_residential` `#171717`; `building` `#1B1B1B` com contorno `#222222`.
  - `highway_path` `#1C1C1C`; `highway_minor` `#1E1E1E`; `highway_major_casing` `#2A2A2A`; `highway_major_inner` e `highway_major_subtle` `#262626`; `highway_motorway_casing` `#383838`; `highway_motorway_inner` `#303030`.
  - Rótulos `place_*` `#8C8C8C` com halo `rgba(21,21,21,0.85)`; nomes de rua `#6A6A6A` do zoom 14 pra cima; `water_name` `#5E6A70`.
  - Escondidas: `railway*`, `boundary_*`, `road_oneway*`, `aeroway*`.
  - Nova: metrô e trem `#A0A0A0` com 40%.
- **Trilhas**: ciano `#3CCFE0`.
- **Fontes**: mapa em IBM Plex Sans como fonte web (estilo sem `glyphs`); painel em IBM Plex Sans; relógio em IBM Plex Mono.
- **Contraste**: trilha contra fundo 9,7:1, contra via expressa 7,0:1; rótulo 5,4:1; ruas 1,2 a 1,4:1; metrô 2,2:1; texto do painel 14,9:1.
- **Comentário**: o mais sóbrio. O fundo neutro deixa a cor da trilha como única cor da tela, o que ajuda se depois entrar o "colorir por velocidade".

### C. Claro dessaturado

- **Base**: `positron`.
- **Mudanças no JSON**:
  - `background` `#F3F3F0`; `park` `#E9ECE6`; `landcover_wood` `#E4E8E2`; `water` e `waterway` `#D3DBDF`; `landuse_residential` `#EFEFEB`; `building` `#EAEAE6` com contorno `#E0E0DB`.
  - `highway_minor` `#E6E6E2`; `highway_major_casing` `#DCDCD7`; `highway_major_inner` `#FFFFFF`; `highway_motorway_casing` `#D0D0CB`; `highway_motorway_inner` `#E4E4E0`.
  - Rótulos `label_*` `#5F6368` com halo `#F3F3F0` (o original usa preto); `highway-name-major` `#7A7A7A` do zoom 14 pra cima e `highway-name-minor` `#8A8A8A` do 15 pra cima; nomes de água `#7A8FA6`.
  - Escondidas: `railway*`, `boundary_*`, `highway-shield*`, `road_shield_us`, `airport`, `tunnel_*`.
  - Nova: metrô e trem `#8A8F94` com 70%.
- **Trilhas**: magenta escuro `#C2185B`, com blending normal ou `multiply` (o aditivo estoura pra branco no fundo claro).
- **Fontes**: mapa na Noto Sans padrão do OpenFreeMap (nenhuma troca); painel em Public Sans; relógio em JetBrains Mono.
- **Contraste**: trilha contra fundo 5,3:1, contra via principal branca 5,9:1, contra via expressa 4,6:1; rótulo 5,4:1; ruas 1,1 a 1,2:1; metrô efetivo a 70% perto de 2:1; texto do painel 15,8:1.
- **Comentário**: lê bem em print e em tela clara, mas perde o "brilho" do acúmulo nas avenidas, que é o que mais impressiona no replay.

## O que não deu pra confirmar

- URL pública do estilo `3d` do OpenFreeMap (respondeu 404).
- Se os corredores de ônibus de São Paulo estão marcados como `highway=busway` no OSM. Se estiverem, a classe `busway` das tiles daria os corredores de graça.
- O custo de CPU de desenhar rótulos com fonte web ou `font-faces` em vez de PBF. Na galeria, oito mapas carregaram sem problema, mas não medi.
- O tamanho exato dos PBFs de uma fonte nova: não rodei o font-maker. Os números da seção 3 são conta nossa a partir da Noto.
- Os avisos que aparecem no console da galeria vêm dos estilos oficiais, sem mudança nossa: filtros dos escudos de rodovia (`highway-shield-*`, `road_shield_us`, presentes no `liberty`, `bright` e `positron`) com valor nulo, e a imagem `wood-pattern` que o `dark` pede e o sprite do OpenFreeMap não tem. São avisos, não erros. No JSON próprio, vale esconder os escudos e trocar o padrão da camada de mata por uma cor (as propostas A e B já fazem isso, ao definir `fill-color` em `landcover_wood`; o aviso some quando o `fill-pattern` também é removido).
