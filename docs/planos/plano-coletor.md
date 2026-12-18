# Plano: coletor

Spec: `docs/spec/SPEC-coletor.md`. Tarefas: `docs/planos/tarefas-coletor.md`.

## Visão geral

Construir o coletor em fatias que já rodam de ponta a ponta contra uma API simulada. Primeiro o caminho mínimo (login, um snapshot, raw e bronze no Mongo, loop de coleta). Depois cada capacidade entra como uma fatia própria: Redis, métricas, previsões, GTFS, reconstrução do bronze e export. A última tarefa empacota em Docker e faz a coleta de amostra de 2 h, que é o critério de aceite do módulo.

## Grafo de dependências

```
C1 esqueleto (pacote, config, CLI)
 └── C2 cliente da API (login, sessão, /Posicao)
      └── C3 modelos do snapshot e explosão em leituras
           └── C4 raw e bronze no Mongo (upsert, conflito)
                └── C5 loop de coleta (conteúdo mudou, duração, SIGTERM, retomada)
                     ├── C6 Redis e `peabiru near`
                     ├── C7 métricas OTel e OTel Collector local
                     ├── C8 previsões
                     ├── C9 GTFS do dia
                     ├── C10 rebuild-bronze
                     │    └── C11 export
                     └── C12 teste de vazamento do token
C13 fixture real e checagem contra a API   (bloqueada pelo login)
C14 Docker e coleta de amostra de 2 h      (depende de tudo acima)
```

## Decisões deste plano

- **Fixture sintética primeiro.** Enquanto o login não funciona, as fixtures seguem o formato documentado da API e ficam marcadas como sintéticas no nome (`posicao_sintetico.json`). A C13 troca por respostas reais e ajusta os modelos se o formato real divergir. Isso destrava C2 a C12 sem esperar a SPTrans.
- **`pydantic-settings` para a config.** Fica no mesmo ecossistema do pydantic, que já está na stack, e lê o `.env` num lugar só, como o spec pede. É a única dependência fora da tabela do `SPEC-projeto`, e entra na C1.
- **Coleta síncrona.** Um GET a cada 15 s mais um a cada 60 s não justifica asyncio. httpx síncrono com timeout explícito.
- **Fake API para testes de ponta a ponta.** Um `httpx.MockTransport` com estado (`hr` e posições que avançam, 401 programado) serve aos testes de integração de C5 em diante.
- **OTel Collector local exporta pra console.** O envio pro Grafana Cloud é do módulo `observabilidade`. Aqui basta provar que as métricas saem do coletor.

## Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Login continua recusado | Alto: sem fixture real nem coleta de amostra | Teste automático de login em segundo plano; C2 a C12 andam com a fixture sintética; C13 isolada |
| Formato real diverge do documentado | Médio | Modelos pydantic com `extra="allow"` no raw; C13 ajusta os modelos e a falha de schema vira métrica, não crash |
| API com limite de requisição não publicado | Médio | Backoff exponencial em 429 e 5xx desde a C2; intervalo configurável |
| Mongo cresce além do esperado em 24 h | Baixo | A amostra de 2 h (C14) mede o volume por hora e projeta 24 h antes da coleta oficial |

## Paralelização

C6 a C12 dependem só da C5 e não dependem entre si. Dá pra fazer em qualquer ordem, ou em paralelo. O `referencia-gis` é independente do coletor inteiro.

## Perguntas em aberto

- Quais são as cerca de 10 linhas de previsão. Não bloqueia: a C8 lê a lista da config.
