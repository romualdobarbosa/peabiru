# Custo da coleta de 24 h, 2026-12-23

Compute Engine do projeto `peabiru-coleta`: **R$ 5,31**, lido pelo Romualdo na tela de faturamento do Google Cloud em 2026-12-23.

![Faturamento](custo-coleta-2026-12-23/faturamento.png)

- A maior parte é CPU: R$ 3,48 (66%) no SKU `E2 Instance Core running in Americas`. O resto o print não detalha.
- O valor é do projeto inteiro, então junta os ensaios de 21/12, a parte da coleta na e2-small e a parte na e2-medium, a partir das 19:24 (`plantao-coleta-2026-12-21.md`).
- Ficou dentro do orçamento de R$ 6 (abaixo). O plano era a e2-micro grátis, reprovada no ensaio (`ensaio-vm-2026-12-21.md`, ADR 0019).
- Lido no dia seguinte ao fim da coleta. Como o Google pode lançar uso com atraso, o Romualdo conferiu de novo em 2026-12-31: continua R$ 5,31.
- O BigQuery roda em outro projeto, no sandbox, sem conta de cobrança.

## Orçamento e avisos

O orçamento `peabiru-alerta`, mensal e de R$ 6, foi criado à mão no console e vale pra conta de cobrança. Ele avisa por e-mail em 50%, 90% e 100%, e só avisa, não corta o gasto.

![Limites dos avisos](custo-coleta-2026-12-23/orcamento-limites.png)

Em 2026-12-23 marcava R$ 5,31 de R$ 6,00, sem crédito usado. É o mesmo valor do Compute Engine, então nenhum outro serviço tinha sido cobrado até ali.

![Gasto contra o orçamento](custo-coleta-2026-12-23/orcamento-gasto.png)

O aviso de 50% chegou em 22/12 às 9:56, com a coleta ainda rodando.

![Aviso de 50%](custo-coleta-2026-12-23/alerta-50.png)
