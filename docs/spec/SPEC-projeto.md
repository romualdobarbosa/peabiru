# Spec: Peabiru (partes comuns), V1

Status: aprovado em 2026-12-17

Vale pra todos os módulos. Cada `SPEC-<modulo>.md` herda daqui e só registra o que for específico dele.

## Objetivo

Projeto de portfólio de Engenharia de Dados. Coletar 24 h de posições dos ônibus de São Paulo (API Olho Vivo), levar os dados por um medallion com GIS até o gold no BigQuery e publicar um replay estático do dia. Quem usa o resultado é o recrutador ou revisor técnico, que abre o site e o README e precisa ver, sem instalar nada, que cada afirmação tem evidência.

Sucesso da V1: uma coleta de 24 h feita, indicadores do gold calculados sobre ela, replay no ar e README com números de origem registrada.

## Stack

| Camada | Ferramenta |
|---|---|
| Linguagem | Python 3.12 (uv, `.venv` local) |
| Coleta | httpx, pydantic, pymongo, redis-py, OpenTelemetry SDK com exportador OTLP, typer (CLI) |
| Armazenamento | MongoDB 8 (raw e bronze), Redis 8 (posição atual), Cloud Storage, BigQuery |
| GIS | GeoPandas, Shapely 2, pyproj, GeoParquet (pyarrow), DuckDB `spatial` |
| Transformação | dbt-bigquery, Airflow em Docker |
| Infra | Docker Compose, Terraform (provider google), GitHub Actions com Workload Identity Federation |
| Observabilidade | OpenTelemetry Collector, Grafana Cloud |
| Site | Node 22, Vite, TypeScript, deck.gl, MapLibre GL JS, vitest, Cloudflare Pages |

Versões exatas ficam no `uv.lock`. Dependência fora desta tabela precisa de aprovação.

## Comandos

```
uv sync                                   # instala tudo
docker compose up -d mongo redis          # serviços locais
uv run peabiru --help                     # CLI do projeto
uv run pytest -m "not integration"        # testes rápidos, sem serviços
uv run pytest                             # todos, exige docker compose up
uv run pytest --cov=peabiru               # com cobertura
uv run ruff check --fix . && uv run ruff format .
uv run pre-commit run -a
```

## Estrutura

```
src/peabiru/              pacote Python (nomes em inglês)
  collector/              módulo coletor
  reference/              módulo referencia-gis
  silver/                 módulo silver (depois)
  cli.py                  ponto de entrada `peabiru`
tests/                    espelha src/peabiru/ (tests/collector/, tests/reference/)
tests/fixtures/           respostas reais da API, anonimizadas se preciso
dbt/                      projeto dbt (gold)
airflow/                  DAGs e compose do Airflow
infra/                    Terraform
site/                     replay-web
docker/                   Dockerfiles e config do OTel Collector
compose.yaml              serviços locais (Mongo, Redis, OTel Collector, coletor)
data/                     dados locais, fora do git
docs/                     documentação (ver docs/README.md)
```

O módulo do mapa (em português) e a pasta de código (em inglês) se correspondem: `coletor` é `collector/`, `referencia-gis` é `reference/`.

## Estilo de código

Segue o [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html), conferido pelo ruff (configuração em `pyproject.toml`):

- Linha de 80 caracteres. `ruff format` cuida da formatação.
- Importar módulos, não nomes: `import pydantic` e `pydantic.BaseModel`. Exceções do próprio guia: `typing` e `collections.abc`. Alguns módulos têm apelido fixo cobrado pelo ruff (ICN001): `import datetime as dt`, `import pandas as pd`, `import pyarrow as pa`. Por convenção, `import geopandas as gpd`. O ruff barra `from` nas bibliotecas listadas em `banned-from`. Biblioteca nova entra nessa lista.
- Um import por linha, ordenados.
- Docstring no formato Google (`Args:`, `Returns:`, `Raises:`) em todo módulo, classe e função pública. Testes estão dispensados.
- Regras do pylint e de nomes via ruff (`PL`, `N`).
- Nomes em inglês, vindos do glossário. Tipos em toda assinatura pública. Funções puras pra regra de domínio, I/O nas bordas.

```python
"""Typed view of the SPTrans vehicle position payload."""

import datetime as dt

import pydantic


class Reading(pydantic.BaseModel):
    """One vehicle position reported by SPTrans (glossary: leitura)."""

    vehicle_id: str
    route: str
    direction: int
    captured_at: dt.datetime  # `ta`, UTC
    lon: float
    lat: float


def capture_lag_seconds(reading: Reading, received_at: dt.datetime) -> float:
    """Returns how long SPTrans took to deliver a reading.

    Args:
        reading: The reading as reported by the API.
        received_at: When Peabiru received the snapshot, in UTC.

    Returns:
        Seconds between `ta` and reception.
    """
    return (received_at - reading.captured_at).total_seconds()
```

Config sai de variáveis de ambiente (`.env`), lidas num lugar só. Nada de constante mágica espalhada: limites e intervalos ficam em config com nome.

Ficam pra revisão humana, porque nenhuma ferramenta cobra bem: import de módulo em bibliotecas fora da lista `banned-from`, nomes descritivos e as regras do guia sobre exceções, comprehensions e valores padrão mutáveis que o ruff não cobre.

## Testes

- pytest. Testes rápidos sem rede nem serviço rodam em todo commit (`-m "not integration"`).
- `@pytest.mark.integration`: precisa de Mongo e Redis reais via `docker compose`. Nada de mock de banco.
- Chamadas HTTP nos testes usam `httpx.MockTransport` com respostas reais gravadas em `tests/fixtures/`. Teste nunca chama a SPTrans.
- Regra de domínio (projeção, salto impossível, intervalo) entra por TDD. Hypothesis entra quando chegar a silver.
- Sem meta numérica de cobertura. Toda regra de domínio e todo caminho de erro do coletor precisam de teste.

## Limites

- Sempre: rodar testes e pre-commit antes de commit. Usar os termos do glossário. Marcar o que foi feito em `docs/pendencias.md`. Registrar a origem de todo número que for pro README em `docs/evidencias/`.
- Perguntar antes: adicionar dependência fora da stack acima. Qualquer coisa que gaste dinheiro no GCP (`terraform apply`, subir VM). Mudar CI. Contrariar um ADR. Rodar coleta contra a API além das coletas de amostra e da oficial.
- Nunca: commitar `.env` ou token. Escrever o token em log, métrica, banco ou fixture. Afirmar em doc ou README algo que não rodou. Copiar `referencias/` pra dentro do git. Destruir a VM antes de confirmar que o export do bronze está no GCS.

## Fora do escopo da V1

- Faixas exclusivas (`faixa_onibus`): pesa o spatial join e o DQ (ADR 0010).
- Apache Beam/Dataflow: extra opcional (ADR 0008).
- Looker Studio: extra opcional.
- Map matching probabilístico (HMM, Valhalla): desproporcional pra V1 (ADR 0012).
- Coleta contínua ou mapa ao vivo no site: custo sem ganho (ADR 0015).
- Comparar vários dias: depende de novas coletas, vira V2.
