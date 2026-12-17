# Plano: referencia-gis

Spec: `docs/spec/SPEC-referencia-gis.md`. Tarefas: `docs/planos/tarefas-referencia-gis.md`.

## Visão geral

Duas fontes independentes (GTFS e GeoSampa) viram GeoParquet em EPSG:31983, com manifesto de origem. O ponto de maior risco é a distância na rota dos pontos de parada em linhas circulares, então essa tarefa vem cedo, logo depois da leitura básica do GTFS.

## Grafo de dependências

```
R1 leitura do GTFS: linhas-sentido e traçados, manifesto
 ├── R2 pontos de parada com distância na rota   (maior risco)
 └── R3 intervalo planejado
R4 GeoSampa: corredores, subprefeituras, distritos, limite do município
R5 validações do spec e idempotência   (depende de R2, R3, R4)
```

## Decisões deste plano

- **Mini GTFS feito à mão nos testes.** Duas linhas, uma delas circular, com coordenadas conhecidas, pra que a distância na rota tenha resposta exata.
- **Distância dos pontos de parada pela sequência.** Cada ponto é projetado no traçado só a partir da distância do ponto anterior em `stop_times`, e não no ponto mais próximo do traçado inteiro. É a mesma ideia da janela à frente do ADR 0012.
- **Download fora dos testes.** O WFS e o GTFS de verdade são baixados pelos comandos. Os testes usam arquivos pequenos gravados.
- **Saída em `data/reference/`**, fora do git. O manifesto é que garante a origem. A subida pro GCS fica com o `infra-gcp`.

## Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Linha circular com traçado que volta sobre si | Alto: distância errada estraga intervalo e passagem | R2 cedo, com caso circular no mini GTFS e lista de exceções no comando |
| `frequencies.txt` incompleto pra algumas linhas | Médio | R3 lista as linhas-sentido sem intervalo planejado; o gold trata como "sem referência" |
| WFS do GeoSampa fora do ar ou mudando nome de camada | Baixo | Arquivo baixado guardado com data; nomes das camadas em config |

## Paralelização

R4 não depende de R1 a R3. Tudo no módulo é independente do coletor.
