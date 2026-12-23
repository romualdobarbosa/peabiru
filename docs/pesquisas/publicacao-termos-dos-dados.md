# Termos dos dados, antes de publicar

Pesquisa de 2026-12-23, pra decidir se o replay pode ir pro ar e com que ressalvas. É leitura dos textos, não parecer jurídico.

## SPTrans: API Olho Vivo e GTFS

As condições não têm página própria hoje. Elas abrem numa janela do formulário de cadastro de desenvolvedor, onde a pessoa marca "Estou ciente das condições de acesso ao conteúdo". Texto do trecho que importa:

> O cadastramento é aberto a todos de forma gratuita e os dados disponibilizados pela SPTrans neste sítio são gratuitos. Entretanto, esses dados não poderão ser alugados, sub-licenciados ou vendidos, pois constituem dados públicos.

O resto diz que a SPTrans não garante dados sem erro nem o site sempre no ar, e que ela e a prefeitura não respondem por mau uso.

- Fonte mais recente lida: [cadastro de pessoa física, cópia de 2025-04-28](http://web.archive.org/web/20250428221628/https://www.sptrans.com.br/desenvolvedores/cadastro-desenvolvedores/registro-desenvolvedores-pf/).
- O mesmo trecho estava na antiga página de termos em [2016](http://web.archive.org/web/20161102130231/http://www.sptrans.com.br:80/desenvolvedores/Termos.aspx) e [2018](http://web.archive.org/web/20180927112935/http://www.sptrans.com.br/desenvolvedores/Termos.aspx). Em 2019 ela já dava 404.
- O site da SPTrans recusa acesso automático (403), então o Romualdo abriu as condições no navegador em 2026-12-23. São iguais às da cópia de 2025.
- "Neste sítio" inclui o GTFS, que é baixado da mesma área. Não achei licença separada pra ele, nem o GTFS no [portal de dados abertos](https://dados.prefeitura.sp.gov.br/) da prefeitura (busca por "gtfs" sem resultado).

O que isso muda aqui:

- Nada no texto proíbe publicar uma visualização gratuita feita com os dados.
- O site e os arquivos ficam sempre de graça.
- A licença do código não pode cobrir os dados. O README precisa dizer isso, e a GitHub Release também, porque os arquivos do replay derivam das posições e dos traçados.
- O texto não exige crédito. O site credita mesmo assim, sem sugerir vínculo.
- O zip do GTFS e as respostas da API não vão pra Release, só os arquivos do replay.

## GeoSampa

Corredores em CC BY-SA 4.0. O `reference.json` leva o traçado deles, então esse trecho segue na mesma licença, com crédito e link. A página "como funciona" e o README já citam os dois.

## Cloudflare Pages

- Grátis até 20 mil arquivos por site e 25 MiB por arquivo ([limites](https://developers.cloudflare.com/pages/platform/limits/)). O maior arquivo do replay tem 3,7 MB.
- Projeto criado com integração do Git não passa depois pra envio direto, nem o contrário ([Direct Upload](https://developers.cloudflare.com/pages/get-started/direct-upload/)). O plano daqui é envio direto pelo GitHub Actions, então a conta não deve ser ligada ao repositório.
- O workflow precisa do ID da conta e de um token com permissão `Account`, `Cloudflare Pages`, `Edit`, guardados como segredos do GitHub ([envio direto com CI](https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/)).
