# Custo da coleta de 24 h, 2026-12-23

Compute Engine do projeto `peabiru-coleta`: **R$ 5,31**, lido pelo Romualdo na tela de faturamento do Google Cloud em 2026-12-23.

![Faturamento](custo-coleta-2026-12-23.png)

- A maior parte é CPU: R$ 3,48 (66%) no SKU `E2 Instance Core running in Americas`. O resto o print não detalha.
- O valor é do projeto inteiro, então junta os ensaios de 21/12, a parte da coleta na e2-small e a parte na e2-medium, a partir das 19:24 (`plantao-coleta-2026-12-21.md`).
- Ficou dentro do orçamento de R$ 6. O plano era a e2-micro grátis, reprovada no ensaio (`ensaio-vm-2026-12-21.md`, ADR 0019).
- Lido no dia seguinte ao fim da coleta. O Google pode lançar uso com atraso, então falta conferir de novo. O print só mostra o Compute Engine.
- O BigQuery roda em outro projeto, no sandbox, sem conta de cobrança.
