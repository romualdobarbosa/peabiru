# Pendências

Planejamento e decisões que faltam. Ao concluir, marque `[x]` e anote a data.

## Roteiro até a coleta de 24 h (2026-12-20)

Precisa estar pronto antes da coleta o que ela não grava de novo. Regra de cálculo se refaz depois, a partir dos dados brutos.

1. [x] Sentido errado na API e espera da `3459-10` sentido 1: investigar, o Romualdo aprova a regra, e só então a silver muda
2. [x] Terminar o gold, G6 a G9 (2026-12-20). O G9 roda já com a regra do sentido
3. [x] Preparar a coleta (2026-12-21, `evidencias/ensaio-vm-2026-12-21.md`): VM sem gasto, reinício, imagem do coletor, monitoramento, termos de uso da API e escolha do dia, com um ensaio curto
4. [x] Primeira coleta em 2026-12-21, de 12 a 24 h (`coleta-2026-12-21`, de 17:05 de 21/12 a 17:05:37 de 22/12, duração atingida, 16.546.212 leituras; `finish.sh` ok, VM destruída e restore conferido em 22/12 (`data/dump/` e `data/export/`). bucket esvaziado e infra destruída no mesmo dia. Pipeline das 24 h até o site pronto em 2026-12-22, `evidencias/pipeline-24h-2026-12-22.md`. Custo: R$ 5,31, `evidencias/custo-coleta-2026-12-23.md`), pra provar o pipeline de ponta a ponta. Semana de Natal: o README diz isso, e os números valem só pra esse dia
   Enquanto a coleta roda: spec e construção do `replay-web` (site inteiro) e o README, prontos pra um recrutador ver
   - [x] Conferir de novo o faturamento do `peabiru-coleta` por volta de 2026-12-26 e corrigir o README se mudar (2026-12-31: continua R$ 5,31, README certo)
5. [ ] Coleta de 24 h num dia útil comum de janeiro, que substitui os números do README
   Antes dela, do plantão de 2026-12-21 (`evidencias/plantao-coleta-2026-12-21.md`, "O que a coleta ensinou"):
   - [ ] Começar na e2-medium com o cache do Mongo de 2 GB no `compose.vm.yaml` (hoje diz 1 GB; na coleta foi por `setParameter`). Os índices de `readings` já foram reduzidos (ADR 0021), então isto é folga
   - [ ] `infra/watch.sh` conta `collection run <run_id> ended after` em todo o log do container: a linha `stop requested` de um desligamento passa por fim normal se o coletor parar por outro motivo
   - [ ] Pôr `PREDICTION_ROUTES` no `.env` antes do `deploy.sh`, e fazer o `deploy.sh` recusar subir sem ela. A coleta de 2026-12-21 gravou 0 previsões: o `.env` local não tinha a variável (a lista da ADR 0007 só está no `.env.example`) e vazio desliga as previsões. Previsão × chegada e o minuto cheio seguem só com as 18.070 de `teste-previsoes-2026-12-18`

## Acesso e contas

- [x] Cadastrar no DevPlace da SPTrans e criar o aplicativo Peabiru (2026-12-17)
- [x] Criar o repositório no GitHub (2026-12-17)
- [x] Fazer o login da API Olho Vivo funcionar (2026-12-18: login `true` e `/Posicao` com 2.045 linhas e 9.663 veículos às 11:39)
- [x] (2026-12-23) Achar os termos de uso da API Olho Vivo: estão no formulário de cadastro, e proíbem alugar, sublicenciar ou vender os dados (`pesquisas/publicacao-termos-dos-dados.md`)
- [x] (2026-12-23) Romualdo abriu as condições de acesso no site da SPTrans: são as mesmas da cópia de 2025
- [x] (2026-12-23) Confirmar URL de download e licença do GTFS da SPTrans: mesma área e mesmas condições da API, sem licença separada. Os valores de `src/peabiru/reference/gtfs.py` ficam como estão
- [x] Criar o projeto no GCP pro BigQuery sandbox, sem cartão (2026-12-20: `peabiru-sampa`, sem conta de cobrança)
- [x] Pra VM da coleta: conferir custo e região antes de ligar qualquer cobrança (2026-12-21: projeto `peabiru-coleta` com conta de cobrança e orçamento de R$ 2; `peabiru-sampa` segue sem cobrança)
- [x] Criar a conta no Grafana Cloud (plano grátis) (2026-12-21)
- [x] (2026-12-23) Criar a conta no Cloudflare Pages: no ar em <https://peabiru.pages.dev/> (domínio decidido em 2026-12-22: o grátis, `*.pages.dev`)

## Decisões

- [x] Aprovar o mapa de módulos (2026-12-17)
- [x] Decisões de arquitetura, registradas nos ADRs 0001 a 0016 (2026-12-17)
- [x] Glossário (2026-12-17)
- [x] Aprovar `SPEC-projeto`, `SPEC-coletor` e `SPEC-referencia-gis` (2026-12-17)
- [x] Rever o ADR 0006 antes da C14 (2026-12-18: o coletor passa a gravar quando o conteúdo muda, não o `hr`): o `hr` só identifica o minuto. Em 2026-12-18, duas respostas de `/Posicao` com 21 s de diferença e o mesmo `hr` (11:42) tinham `ta` novo em cerca de metade dos veículos, e o coletor descartava a segunda
- [x] Escolher as 10 linhas de previsão, em 5 duplas comparáveis (2026-12-18, emenda do ADR 0007)
- [x] Confirmar `STOPPED_AFTER_S`: 300 s, padrão da config (2026-12-17)
- [x] Decidir o sentido 2 das linhas que o GTFS descreve com um sentido só (2026-12-18: cortar o traçado em ida e volta na silver, ADR 0017)
- [x] Escolher o lugar da leitura no traçado pela sequência inteira, e não leitura a leitura (2026-12-19, emenda do ADR 0012)
- [x] Viagem completa: chega a 500 m das duas pontas, ou a 10% do traçado nos menores que 5 km (2026-12-19)
- [x] Critério de 95% de avanço da silver vale no conjunto das linhas cortadas, por sentido, e não linha a linha (2026-12-19)
- [x] Construir a `silver`, S1 a S9, com o checkpoint final revisado (2026-12-19)
- [x] Velocidade sem os 500 m de cada ponta, ou 10% do traçado nos menores que 5 km (2026-12-20, ver `evidencias/gold-exploracao-2026-12-20.md`)
- [x] Espera média como indicador principal do intervalo, sem as passagens repetidas (2026-12-20, emenda do ADR 0014)
- [x] Custo zero: BigQuery no sandbox, sem conta de cobrança (2026-12-20, emenda do ADR 0001)
- [x] Decidir como rodar a VM da coleta (2026-12-21: a avaliação já tinha sido usada; e2-micro do free tier pagando só o IP, abaixo de US$ 1, ADR 0019)
- [x] Movimento conta na hora da segunda leitura, e as tabelas por hora guardam a data junto da hora (2026-12-20, no `SPEC-gold`)
- [x] Quarto motivo pra previsão sem passagem: ponto não encontrado na linha (2026-12-20, no `SPEC-gold`). Precaução: no teste de 2026-12-18, as 18.070 previsões casaram
- [x] Recuo acima de 120 km/h também sai da velocidade (2026-12-20, no `SPEC-gold`). Na amostra inteira, os retirados passam de 1.192 pra 1.213
- [x] Ajustar o gabarito (`tests/gold/expected.py`) e os números do plano a essa regra (2026-12-20)
- [x] Escolher o dia da primeira coleta: 2026-12-21, sabendo que é semana de Natal (2026-12-20). A de janeiro fica pra escolher

## A medir na amostra

- [x] Cadência real da API (2026-12-18: cada veículo a cada 44 ou 45 s, resposta diferente a cada chamada; ver `evidencias/amostra-2026-12-18.md`)
- [x] Fechar o intervalo de polling da coleta de 24 h (ADR 0006): 10 s (2026-12-18)
- [x] Corrigir a reserva de tempo das previsões (2026-12-18): elas exigiam 10 s livres até o próximo `/Posicao` e nunca rodariam com polling de 10 s. Agora o timeout e a reserva são de 4 s
- [x] Duração da sessão da API (2026-12-18: um login durou as 2 h da amostra; o máximo segue desconhecido, e o coletor refaz o login se cair)
- [x] Validar o casamento de `sl` 1/2 com `direction_id` 0/1 do GTFS (ADR 0011) (2026-12-18: 1.892 combinações de linha e sentido conferem, nenhuma invertida; 211 não têm aquele sentido no GTFS)
- [x] Testar a coleta de previsões contra a API real (2026-12-18, 10 min, ver `evidencias/previsoes-2026-12-18.md`)
- [x] (2026-12-21: mostra só o que existe agora, 0,32 GB lógicos; não diz se apagado conta, a regra conservadora fica) A partir de 2026-12-21, consultar a `TABLE_STORAGE` (query em `evidencias/sandbox-2026-12-20.md`) e comparar com a soma do que foi gravado: ver se tabela refeita ou apagada continua ocupando espaço
- [ ] Previsão × chegada: decidir uma margem antes do fim da coleta. Hoje, previsão com chegada até o último instante conta como "veículo que não passou" se o ônibus ainda não chegou; na coleta de teste, 728 dos 765 casos estavam nos 5 minutos finais
- [ ] A API dá a chegada prevista em minuto cheio (as 18.070 previsões do teste têm segundo zero). Se ela trunca, uns 30 s do erro mediano vêm daí. Medir na coleta e dizer no README
- [ ] Leituras com o mesmo instante e a mesma posição em veículos diferentes: cerca de 17 mil na amostra (1%), às vezes em linhas diferentes. Ver na coleta de 24 h se é comboio de verdade ou a API copiando a posição de um veículo em outro (`evidencias/gold-2026-12-20.md`)
- [x] Reconstruir a imagem do coletor e testar antes da coleta de 24 h (2026-12-21, I2: protobuf 6.33.6 e python-dateutil 2.9.0 na imagem, comandos ok): o `dbt-bigquery` rebaixou o `protobuf` (7.37 pra 6.33) e o `python-dateutil` (4.0 pra 2.9) no `uv.lock`, e a imagem usa essas versões. Os testes passam, a imagem não foi construída
- [x] Decidir como a coleta volta se a VM reiniciar (2026-12-21: unidade systemd sobe a coleta no boot e o `--resume` continua, `SPEC-infra-gcp`)
- [x] Calibrar a regra do corredor: 30 m de distância e 300 m de extensão (2026-12-18, ver `evidencias/corredor-e-municipio-2026-12-18.md`)
- [x] Conferir na coleta de 24 h os limites de quarentena propostos no `SPEC-silver` (ADR 0013) (2026-12-22: todos dentro. `off_route` ficou em 0,090%, perto do limite de 0,1%, por causa das 23 linhas recuperadas no corte, `evidencias/pipeline-24h-2026-12-22.md`)
- [ ] Medir de novo na coleta de 24 h, antes de confiar nos indicadores, os casos que abrem viagens falsas. Na amostra de 2 h: 593 recuos que voltam logo (como o veículo `16993`), 208 veículos contra o sentido informado, com 2.802 viagens, e 2 veículos que alternam entre duas linhas, dos quais só o `3117` abre viagens falsas. O `32244`, que faz ida e volta informando só um sentido, escapa da conta dos 208. Consultas em `evidencias/silver-2026-12-19.md`. Decidido em 2026-12-19 não criar regra antes disso. Medido em 2026-12-22 (`evidencias/pipeline-24h-2026-12-22.md`): 7.348 recuos, 64 veículos contra o sentido com 318 viagens, e os mesmos 2 que alternam. Falta decidir se pede regra
- [x] Sentido errado na API: a silver corrige trechos com avanço de 1,5 km no outro traçado (2026-12-20, ADR 0018). Rever o mínimo na coleta de 24 h
- [ ] Leituras que chegam horas depois do próprio `ta`: na amostra, 181 leituras de 31 ônibus com `ta` entre 9h e 13h chegaram a partir das 13:14, como rastreador despejando posições guardadas (`spec/SPEC-replay-web.md`). O replay corta; medir na coleta de 24 h antes de decidir se a silver trata
- [ ] Posição congelada: o ônibus fica parado 20 min ou mais e reaparece quilômetros adiante (174 saltos na amostra, 121 compatíveis com ter rodado). Medir na coleta de 24 h antes de criar regra
- [x] Rever se o sentido errado na API pode esperar a coleta de 24 h (2026-12-20: não espera, entra antes do G9). Na `3459-10`, pôr os ônibus no sentido certo leva a velocidade do sentido 1 de 5,6 pra 12,7 km/h e a espera do sentido 0 de 18,1 pra 8,9 min (`evidencias/gold-espera-2026-12-20.md`)
- [x] Espera de 22,6 min na `3459-10` sentido 1: serviço ralo de verdade na janela, com 15 de 41 ônibus parados no terminal (2026-12-20, `evidencias/sentido-errado-2026-12-20.md`). Conferir de novo nas 24 h
- [ ] Olhar o avanço por linha: no conjunto é de 97,4% nas linhas cortadas, mas 76 das 408 linhas-sentido cortadas e 198 das 1.679 normais ficam abaixo de 95% (`evidencias/silver-2026-12-19.md`)
- [ ] Conferir na coleta de 24 h o casamento dos pontos de parada das previsões: 5 das 10 linhas finais (`172R-10`, `2730-10`, `6200-10`, `5300-10`, `576C-10`) ainda não foram medidas. A coleta de 2026-12-21 não tem previsões, então fica pra de janeiro

- [ ] Intervalos acima de 2 h no meio das linhas: puxam a espera da tarde pra cima. Descobrir se é falha de serviço ou de rastreamento (`evidencias/pipeline-24h-2026-12-22.md`)
- [ ] 60 linhas fora do gold das 24 h por encaixe ruim no corte, mesmo com a segunda chance. Ver o motivo das maiores (`2079-10`, `6913-21`, `714C-10`)
- [x] Conferir a `606C-10`, a mais lenta das 24 h com 2,9 km/h, antes de citar no site (2026-12-23: não vale, o sentido 1 tem 366 m. O ranking só usa linhas de 5 km ou mais)
- [ ] `export-gold` levou 51 min nas 24 h, contra 6 na amostra. Ver o que demora antes da coleta de janeiro
- [x] Gravação do bronze lenta na VM: na e2-small, cada upsert em `readings` espera ~190 ms o storage engine e o snapshot passou de 3 s pra 15 a 18 s em meia hora (2026-12-21, `planos/plantao-coleta.md`). Antes da coleta de janeiro: medir disco (pd-standard tem poucas IOPS) contra CPU, e ver se o upsert com filtro completo, o índice `2dsphere` durante a coleta ou o index filter que some no reinício pedem mudança no coletor (2026-12-31: era memória, agravada por três índices sem uso, tirados na ADR 0021. Medido só em simulação local, `evidencias/indices-readings-2026-12-31.md`; conferir o tempo do lote na coleta de janeiro)

## Planejamento

- [x] Plano e tarefas do `coletor` (2026-12-17)
- [x] Plano e tarefas do `referencia-gis` (2026-12-17)
- [ ] Spec do `observabilidade`
- [x] Spec do `infra-gcp` (2026-12-21)
- [x] Spec da `silver` (2026-12-18)
- [x] Plano e tarefas da `silver` (2026-12-18)
- [x] Spec do `gold` (2026-12-20)
- [x] Plano e tarefas do `gold` (2026-12-20)
- [x] Spec do `replay-web` (2026-12-22, `spec/SPEC-replay-web.md`, protótipo local em `referencias/prototipo/`). Decidido em 2026-12-17: o foco continua nos ônibus, e as linhas de metrô e trem entram desenhadas como referência de orientação no mapa
- [x] Plano e tarefas do `replay-web` (2026-12-22, `planos/plano-replay-web.md`)
- [ ] Spec do `registro`

## Replay-web, abertas em 2026-12-22

- [x] De onde o `export-replay` tira a janela da coleta: do manifesto do gold, que o `export-gold` preenche a partir de `data/export/<run_id>/manifest.json` (2026-12-22)
- [x] De onde sai o traçado dos corredores do `reference.json`: da tabela `corridors` do gold (2026-12-22)
- [x] Destino da volta nas linhas cortadas: o outro lado do nome da linha (2026-12-22). Preencheu 202 das 204
- [x] Destino da volta das duas que sobraram: `271C-10` volta pra "Pq. Vl. Maria" e `874C-10` pra "Pq. Continental". `6082-10` e `606C-10` ficam como estão (2026-12-22). O gold da amostra ainda tem as duas nulas, até a próxima carga
- [x] Antes da carga da coleta de 24 h, rodar `peabiru reference gtfs` de novo com o GTFS dela: o `load` recusa a referência sem `route_long_name` (2026-12-22)
- [x] Não inserir vértices entre dois pontos na mesma posição com distância diferente (2026-12-22, W3: vale pra todo trecho em que o caminho pelo traçado passa de 5 vezes a reta)
- [ ] Rever na coleta de 24 h o limite de 5 vezes a reta: na amostra, 2.615 trechos ficam em linha reta, e alguns devem ser volta de verdade (`evidencias/replay-2026-12-22.md`)
- [x] Linha cortada que no GTFS só tem o sentido 1: o destino cairia na volta. Na referência de 2026-12-18 só a `502J-21` tem apenas esse sentido, e ela não está na silver da amostra. Conferir na coleta de 24 h (2026-12-22: não acontece. A `502J-21` ficou fora por encaixe ruim, e nenhum destino do gold está nulo)
- [ ] `teste-previsoes-2026-12-18` ficou no contrato antigo da carga e sem a tabela `corridors`. Recarregar antes de rodar o `dbt build` ou o `export-gold` nele. Até lá, a parte dele no teste bigquery da exportação falha
- [ ] Rodar o teste `test_loading_again_replaces_the_tables` (marca bigquery) com as colunas novas. Ele cria outro dataset e ainda não rodou nesta versão
- [x] Crédito à SPTrans na tela do mapa: decidido em 2026-12-22, no canto superior direito, em fonte pequena (W10b)
- [x] Trocar a constante `RUN_ID` de `site/src/main.ts` quando entrar a coleta de 24 h (2026-12-23, agora em `site/src/run.ts`)
- [x] Conferir no navegador, com a coleta de 24 h, a hora 17 em duas partes e a volta do loop. Na amostra só há teste com dados inventados pra hora partida (2026-12-23, `evidencias/pipeline-24h-2026-12-22.md`)
- [ ] Conferir nas 24 h se a cor muda de forma visível na virada da hora, quando a velocidade da cidade troca de degrau. Na amostra as horas são parecidas e não dá pra ver (W8)
- [x] (2026-12-22) Na W13, medir de novo o tempo por quadro e olhar o quadro da virada da hora, que travou entre 36 e 86 ms na W8. Deu de 33 a 59 ms, e a causa é `carryHeadings` (`evidencias/replay-2026-12-22.md`)
- [x] (2026-12-22) Tirar `carryHeadings` do quadro da virada: leva de 13 a 27 ms, e uns 100 ms com o processador 4 vezes mais lento (W13). Feito na W13c: o que muda é achado quando a hora seguinte chega, e na virada só é aplicado (`evidencias/replay-2026-12-22.md`)
- [x] (2026-12-22) Ônibus parado desde antes do começo da coleta some do mapa e da contagem até voltar a andar: `cut_window` descarta a primeira leitura da parada. Na amostra faltam 2.464 dos 9.217 às 13:15 e 445 dos 9.085 às 14:30. Corrigir antes de exportar as 24 h (W13). Corrigido na W13b: a viagem que atravessa a borda da janela ganha um ponto ali, e a contagem bate com a do gold (`evidencias/replay-2026-12-22.md`)
- [x] (2026-12-22) A velocidade da cidade somada no site às 14h dá 13,75 km/h, contra 13,33 do gold. Falta achar a causa dos 3% (W8). Achada na W13: tempo parado que ficou fora da soma, parte pelo jeito de somar por hora e parte pelo defeito do `cut_window`, no item acima
- [x] (2026-12-22) O centro inicial do mapa não desconta a largura do painel, e parte da zona oeste abre atrás dele (W9). Feito na W11, com `padding` em `map.ts`
- [x] (2026-12-23, o Romualdo testou no celular dele com o site no ar e deu certo. Um aparelho só) Conferir o painel recolhível num celular de verdade, iPhone e Android: áreas seguras, toque no polegar da barra, resposta ao apertar os botões e barra de endereço do navegador. Na W11 só houve emulação no Chrome. Fica pra quando o site estiver publicado (Romualdo, 2026-12-22)
- [ ] (falta só o leitor de tela: em 2026-12-23 o Romualdo testou no celular dele e deu certo) No mesmo celular de verdade, conferir a busca com o teclado virtual aberto (campo e resultados à vista, sem zoom no iPhone) e com o VoiceOver e o TalkBack. Na W12 o teclado foi simulado só pela altura da tela. Fica pra quando o site estiver publicado (Romualdo, 2026-12-22)
- [x] Legenda das cores dos ônibus: decidida em 2026-12-22, junto do crédito (W10b)
- [x] (2026-12-22) Destinos com maiúscula errada, como vêm do GTFS: "Jd. âNgela", "Cid. Kemel Ii", "Cem. Da Saudade". Uns 80 dos 672 da amostra. Arrumar no `export-replay` (W10d)
- [x] Crédito do GeoSampa pelos corredores: decidido em 2026-12-22, na mesma frase do da SPTrans (W10c)
- [x] (2026-12-22) Sem placa de vídeo (desenho por software), a página para de responder ao aproximar o mapa, quando entram as trilhas. Visto no Chrome headless em 2026-12-22. Medir na W13 e decidir se vale um modo sem trilha. Medido: a trilha leva o quadro de uns 0,3 s pra mais de 7 s, porque a camada desenha a hora inteira a cada quadro. Na W13c a camada passou a receber só os trechos perto do horário atual, e o quadro caiu pra uns 0,9 s. Ainda é um quadro por segundo. Falta decidir, e a sugestão é desligar a trilha quando os quadros passarem de um limite, o que deixaria o bairro em 0,2 a 0,3 s. Decidido pelo Romualdo em 2026-12-22: fica como está, é raro quem abre assim
- [x] Nos 3 primeiros minutos da coleta quase todos os ônibus ficam na cor "sem dados". Nas 24 h isso cai logo depois das 17:05. Ver se incomoda (W10b) (2026-12-23: às 17:08 quase nenhum ônibus está nessa cor)
- [x] (2026-12-23) Link pras licenças do estilo do mapa (CC BY 4.0) e da Inter na página "como funciona". Os textos já estão em `site/public/licenses/`
- [ ] Ajustes de UX escolhidos em 2026-12-31, da revisão do Renan Leitão: aviso de gravação, botão "Ver São Paulo inteira", orientação da primeira visita, ícone e compartilhamento. Instruções em `planos/tarefas-site-ux.md`

## Textos e fechamento

- [ ] Conferir o significado de Peabiru no Dicionário de Tupi Antigo (Eduardo Navarro). Pesquisado em 2026-12-23 sem achar o verbete: as fontes concordam que "pe" é caminho e divergem no resto ("gramado amassado", "caminho batido"), então o site diz que o nome ainda se discute
- [x] (2026-12-23) Site publicado: endereço que não existe abria o mapa com código 200. Resolvido com `site/404.html`
- [x] (2026-12-23) Descrição do repositório no GitHub (passa pela `voz-romualdo`)
- [x] (2026-12-23) README em inglês, com TL;DR e a seção de números com a origem de cada um (passa pela `voz-romualdo`)
- [x] (2026-12-23) Mandar o `.md` do projeto pra `~/ai_sys/resume_studio/updates/`
