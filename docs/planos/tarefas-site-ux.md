# Tarefas: ajustes de UX do site

Vieram da revisão de UX que o Renan Leitão mandou em 2026-12-31. O Romualdo escolheu quatro sugestões e recusou o resto. Este documento é a instrução completa pra quem for implementar, pessoa ou agente. Marque `[x]` ao concluir, no mesmo PR.

## Antes de começar

- Leia o `CLAUDE.md` da raiz e o `docs/spec/SPEC-replay-web.md`, principalmente as seções "Layout do replay" e "Decisões de 2026-12-22".
- O site fica em `site/`, em Vite e TypeScript, sem framework. Não acrescente dependência.
- Pra rodar com os dados reais, na raiz do repositório:

```
gh release download coleta-2026-12-21 --repo romualdobarbosa/peabiru --dir site/public/data/coleta-2026-12-21
cd site
npm ci --ignore-scripts
npm run dev
```

- Os dados ficam fora do git. Não versione nada de `site/public/data/`.
- Um PR por tarefa, na ordem abaixo. A U4 tem uma parada no meio pra o Romualdo escolher o ícone.
- Os textos entre aspas são os que vão pro site. Se um não couber, avise no PR em vez de trocar.

## Vale pra todas

- `npm test` e `npm run build` passam dentro de `site/`. Regra que dá pra testar sem navegador ganha teste em `site/src/test/`, escrito antes do código.
- Conferido no navegador em 1440 x 900, em 390 x 844 e com o celular deitado (844 x 390), sem erro no console e sem cobrir o painel, a legenda nem a atribuição do mapa. Prints no PR.
- Funciona pelo teclado, com foco visível. Botão tem nome pro leitor de tela e 44 px de área de toque no celular.
- Animação respeita `prefers-reduced-motion`.
- O `SPEC-replay-web.md` ganha uma linha sobre o que mudou, com a data.

## U1: Avisar que é uma gravação

Hoje a página principal só diz isso dentro de "Como funciona", que começa fechado. Quem chega pode achar que o mapa é ao vivo.

- [ ] O texto "Isto é uma gravação, não é ao vivo" fica sempre à vista na faixa dos controles de tempo (`#time-bar`), junto do relógio.
- [ ] No celular ele continua à vista com o painel recolhido e com uma linha em destaque (`#line-note`).
- [ ] É discreto, menor que o relógio, com contraste de pelo menos 4,5:1. Sem piscar e sem fechar.
- [ ] A data não aparece. Tirar a data da tela foi decisão de 2026-12-22.

Arquivos prováveis: `site/index.html`, `site/src/panel/panel.css`, `site/src/panel/search.css`.

## U2: Botão "Ver São Paulo inteira"

Escolher uma linha move o mapa, e aproximar também leva pra longe. Não há um jeito de voltar com um clique.

- [ ] Um botão sobre o mapa, com `aria-label` e `title` "Ver São Paulo inteira", enquadra a cidade toda. É mais aberto que a visão inicial (`CITY_VIEW`, zoom 12), que não mostra a cidade inteira.
- [ ] O enquadramento desconta o painel como ele está, aberto ou recolhido. O `site/src/panel/line-view.ts` já faz isso pra uma linha e explica por que o `fitBounds` do MapLibre não basta. Reaproveite.
- [ ] O `maxBounds` do mapa limita o afastamento. Se em tela estreita a cidade não couber, vai até onde der. Diga no PR se isso acontecer.
- [ ] Também volta a rotação e a inclinação pro zero.
- [ ] Só move o mapa. Não muda a hora, a velocidade, o play nem a linha em destaque.
- [ ] O movimento dura 0,8 s, um gesto o interrompe, e com `prefers-reduced-motion` vai direto, como na escolha de linha.
- [ ] Clicar nele não recolhe o painel no celular.

Arquivos prováveis: `site/index.html`, `site/src/map.ts`, `site/src/main.ts`, `site/src/panel/line-view.ts`, um CSS.

## U3: Orientação da primeira visita

Quem chega não sabe que dá pra buscar uma linha ou tocar num ônibus. O replay já abre rodando, então o texto não manda dar play.

- [ ] Uma caixa curta sobre o mapa diz "Estes são os ônibus de São Paulo num dia que eu gravei. Busque a sua linha ou toque num ônibus pra ver aonde ele vai." e tem um botão "Entendi".
- [ ] Aparece só quando os ônibus já estão na tela.
- [ ] Some no "Entendi", no Escape ou na primeira interação com a página: toque ou clique, roda do mouse ou tecla. A interação também faz o que faria sem a caixa. O Tab não a fecha, porque é ele que leva até o botão.
- [ ] Não é modal. Não prende nem rouba o foco, não escurece o mapa e não impede de usar nada. É anunciada ao leitor de tela uma vez (`role="status"`).

### Como garantir que apareça uma vez só

- [ ] Ao mostrar a caixa, e não ao fechar, grava `peabiru:welcome-seen` = `1` no `localStorage`. Assim, nem quem recarrega sem fechar a vê de novo.
- [ ] Na abertura, se a chave existe, a caixa nem é criada.
- [ ] Ler e gravar ficam dentro de `try`, porque o navegador pode bloquear o armazenamento. Nesse caso o site funciona igual e a caixa aparece a cada visita.
- [ ] A chave não guarda mais nada, nem data nem identificador, e nada sai do navegador.
- [ ] A decisão de mostrar é uma função separada, que recebe o armazenamento, com teste pra três casos: primeira visita, visita repetida e armazenamento bloqueado.

Limite aceito: é uma vez por navegador. Outro aparelho, janela anônima ou dados apagados mostram a caixa de novo. O Safari pode apagar o que o site guardou depois de 7 dias de uso sem visita. Resolver isso pediria login ou servidor, e o site é estático (ADR 0015).

Arquivos prováveis: `site/index.html`, `site/src/panel/welcome.ts` (novo), `site/src/test/welcome.test.ts` (novo), `site/src/main.ts`, um CSS.

## U4: Ícone, descrição e imagem de compartilhamento

As quatro páginas têm favicon vazio (`href="data:,"`), e a principal não tem descrição.

Primeiro, o desenho:

- [ ] Três propostas de ícone em SVG, desenhadas do zero. A ideia a representar é caminho: o Peabiru era uma rede de trilhas indígenas, e o site mostra os caminhos dos ônibus. Pode ser uma trilha que se ramifica, um trajeto com um ponto andando ou os dois juntos.
- [ ] Usam as cores do site, fundo `#0B1220` e âmbar `#F5A524`, e se entendem em 16 x 16. Sem letra miúda, sem degradê.
- [ ] Nada que pareça o logo da SPTrans, do Olho Vivo ou da prefeitura, e nenhum grafismo indígena copiado ou inventado.
- [ ] Um print com as três em 16, 32 e 180 px vai no PR. **Pare aqui e espere o Romualdo escolher.**

Depois da escolha:

- [ ] Favicon em SVG e um PNG de 180 x 180 pro `apple-touch-icon`, em `site/public/`, nas quatro páginas (`index.html`, `como-funciona/`, `estatisticas/`, `404.html`). Endereços a partir da raiz, porque a 404 abre em qualquer caminho.
- [ ] `<meta name="description">` da principal: "24 horas dos ônibus municipais de São Paulo, gravadas e repetidas no mapa. Busque a sua linha e veja onde o trânsito anda mais lento."
- [ ] `og:title`, `og:description`, `og:image`, `og:url`, `og:type` e `twitter:card` na principal, em "como funciona" e em estatísticas, cada uma com a própria descrição. O endereço da imagem é completo, com `https://peabiru.pages.dev`.
- [ ] Imagem de 1200 x 630 em `site/public/`, com até 300 KB: um print do mapa com os ônibus, o nome Peabiru e o ícone. A atribuição do mapa, OpenStreetMap inclusive, fica legível nela.

## O que não fazer

Estas sugestões da mesma revisão foram recusadas pelo Romualdo em 2026-12-31. Não implemente nem "aproveite" pra mexer nelas:

- trocar os ícones dos botões de velocidade por rótulos, ou mudar os controles de tempo;
- mudar a legenda;
- trocar o subtítulo;
- criar painel da linha selecionada ou comparação entre linhas;
- reorganizar o painel ou abrir "Como funciona" em modal.
