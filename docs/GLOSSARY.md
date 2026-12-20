# Glossário do Peabiru

Vocabulário do domínio: ônibus de São Paulo observados pela API Olho Vivo e comparados com a programação da SPTrans. Cada termo tem o nome em português (docs) e o nome em inglês (código e tabelas).

## Coleta

**Coleta** (`collection run`):
Uma janela contínua de captura das posições da frota, identificada pela data. A coleta oficial dura 24 h.
_Evitar_: execução, ingestão

**Snapshot** (`snapshot`):
Uma resposta completa da API com as posições de toda a frota, identificada pelo momento em que o Peabiru a recebeu. Traz o horário de referência `hr` da SPTrans, que só marca o minuto: um mesmo `hr` pode ter vários snapshots diferentes.
_Evitar_: foto, dump

**Leitura** (`reading`):
A posição de um veículo num instante, informada pela SPTrans com o horário de captura `ta`. Um snapshot contém milhares de leituras.
_Evitar_: posição, ponto, registro

**Conflito de leitura** (`reading conflict`):
Duas leituras do mesmo veículo com o mesmo `ta` mas conteúdo diferente, como outra linha ou outra coordenada. Não é duplicata: a repetição exata do mesmo conteúdo é.
_Evitar_: duplicata (só pra repetição idêntica)

**Cadência** (`refresh cadence`):
O tempo entre dois snapshots com conteúdo diferente (linhas e veículos, sem contar o `hr`), ou seja, de quanto em quanto tempo a SPTrans de fato atualiza os dados.
_Evitar_: frequência (reservado ao intervalo planejado)

**Atraso de captura** (`capture lag`):
O tempo entre o `ta` de uma leitura e o momento em que o Peabiru recebeu essa leitura.
_Evitar_: latência (reservado ao tempo de resposta da API)

## Rede

**Veículo** (`vehicle`):
Um ônibus físico, identificado pelo prefixo pintado na lataria.
_Evitar_: carro

**Linha** (`route`):
Um serviço identificado pelo letreiro numérico completo, como `1012-10`. É o mesmo valor nos dados da API e na programação da SPTrans.
_Evitar_: rota, itinerário

**Sentido** (`direction`):
Para qual lado a linha está rodando: do terminal principal para o secundário, ou o contrário.
_Evitar_: direção, ida/volta

**Sentido informado** (`reported direction`):
O sentido que a API diz que o veículo está fazendo. Às vezes está errado, e a silver guarda os dois.
_Evitar_: sentido da API, sentido original

**Linha-sentido** (`route direction`):
Uma linha num sentido. É a unidade em que o traçado, os pontos e o intervalo fazem sentido.
_Evitar_: viagem, trip (a programação da SPTrans chama isso de "trip", mas aqui viagem é outra coisa)

**Traçado** (`shape`):
O caminho planejado de uma linha-sentido, como uma linha no mapa.
_Evitar_: rota, percurso, itinerário

**Ponto de corte** (`split point`):
O lugar do traçado em que a ida termina e a volta começa, nas linhas em que a programação da SPTrans descreve a volta completa como um sentido só.
_Evitar_: ponto de virada, ponto final

**Ponto de parada** (`stop`):
Um local onde a linha-sentido para pra embarque e desembarque.
_Evitar_: parada, estação

**Corredor** (`corridor`):
Um eixo viário com infraestrutura dedicada a ônibus, como cadastrado pela prefeitura no GeoSampa.
_Evitar_: faixa exclusiva (é outra camada, fora da V1)

**Subprefeitura** (`subprefecture`) e **Distrito** (`district`):
As divisões administrativas do município de São Paulo. Cada distrito pertence a exatamente uma subprefeitura.
_Evitar_: região, bairro, zona

## Medidas

**Distância na rota** (`distance along route`):
Quantos metros, contados ao longo do traçado desde o início, separam o começo da linha-sentido da posição de um veículo.
_Evitar_: distância percorrida, odômetro

**Viagem** (`trip`):
Um percurso contínuo de um veículo numa linha-sentido, do começo ao fim do traçado.
_Evitar_: corrida, trip da programação

**Passagem** (`stop passage`):
O instante em que um veículo atinge a distância na rota de um ponto de parada.
_Evitar_: chegada (usado só ao lado de previsão), parada

**Intervalo** (`headway`):
O tempo entre duas passagens consecutivas de veículos da mesma linha-sentido num mesmo ponto de parada. É a espera que o passageiro sente.
_Evitar_: espaçamento, distância entre ônibus

**Intervalo planejado** (`scheduled headway`):
O intervalo que a programação da SPTrans promete para uma linha-sentido numa faixa de horário.
_Evitar_: frequência

**Passagem repetida** (`repeated passage`):
A passagem de um veículo num ponto de parada pouco depois de outra dele mesmo ali, quase sempre por posição errada na API. Não conta como outro ônibus.
_Evitar_: duplicata

**Espera média** (`average wait`):
Quanto espera, em média, quem chega a um ponto de parada a qualquer momento, sem olhar o horário. Cresce quando os intervalos são irregulares, mesmo com a mesma quantidade de ônibus.
_Evitar_: tempo de espera (parece medido com passageiros), metade do intervalo

**Previsão** (`prediction`):
O horário de chegada a um ponto de parada que a SPTrans estimava para um veículo, num dado momento.
_Evitar_: estimativa, ETA

**Velocidade** (`speed`):
Distância na rota dividida pelo tempo, entre leituras consecutivas do mesmo veículo na mesma viagem.
_Evitar_: velocidade em linha reta

## Qualidade

**Quarentena** (`quarantine`):
O lugar onde ficam as leituras que violaram uma regra espacial, com o motivo de cada uma. Leitura em quarentena não entra nos indicadores.
_Evitar_: descarte, lixo

**Salto impossível** (`impossible jump`):
Duas leituras consecutivas do mesmo veículo separadas por uma distância que exigiria uma velocidade fisicamente impossível.
_Evitar_: outlier

**Fora do traçado** (`off route`):
Uma leitura longe demais do traçado da própria linha-sentido.
_Evitar_: desvio (o ônibus pode estar desviado de verdade)

## Entrega

**Trajetória** (`trajectory`):
A sequência simplificada das posições de um veículo ao longo do dia, no formato que o replay anima.
_Evitar_: rastro, track

**Replay** (`replay`):
A animação do dia inteiro de uma coleta no mapa do site, rodando em loop.
_Evitar_: ao vivo, tempo real
