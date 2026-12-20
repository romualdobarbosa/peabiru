# Tarefas: gold

Plano: `docs/planos/plano-gold.md`. Spec: `docs/spec/SPEC-gold.md`. Marque `[x]` ao concluir.

Verificação padrão de toda tarefa: `uv run pytest -m "not integration and not bigquery"` e `uv run pre-commit run -a`. A partir do G4, também `uv run --env-file .env dbt build --project-dir dbt` com as 10 linhas. Regra de domínio entra por TDD: no dbt, o unit test vem antes do modelo.

Nenhuma tarefa liga conta de cobrança no projeto do GCP.

## Fase 1: base

### - [x] G1: Prova do sandbox (S)

Antes, com o Romualdo: criar o projeto no GCP sem cartão, instalar o `gcloud` e rodar `gcloud auth application-default login`.

- [x] Um Parquet pequeno da máquina local, com uma coluna de geometria em WGS 84, vira tabela com `GEOGRAPHY`.
- [x] O dbt cria uma tabela a partir dela, e roda de novo por cima sem erro.
- [x] Um unit test do dbt passa no sandbox.
- [x] Está anotado como ver o armazenamento consumido e se um unit test ou uma tabela refeita gastam dele. (A vista `TABLE_STORAGE` só foi liberada depois da prova, ainda sem histórico, e a documentação não diz se tabela refeita gasta. Decidido em 2026-12-20: contar tudo que for gravado.)
- [x] O projeto não tem conta de cobrança ligada.
- [x] A suíte inteira do projeto passa depois do `uv add dbt-bigquery`.
- [x] Se algum item falhar, a tarefa para e o resultado volta pro Romualdo.

Arquivos: `pyproject.toml`, `uv.lock`, `.env.example`, `.gitignore`, `dbt/dbt_project.yml`, `dbt/profiles.yml` (sem segredo, lê o projeto do ambiente), `docs/evidencias/sandbox-<data>.md`. Depende de: nada.

### - [x] G2: Conta de conferência em DuckDB (M)

Calcula velocidade, passagens, intervalos e espera direto da silver, a partir do texto do spec.

- [x] Devolve os valores por linha-sentido e hora, e por corredor e hora, com as somas e as contagens.
- [x] Na amostra inteira, bate com os números de conferência do plano. A diferença na espera está explicada.
- [x] Os casos pequenos do spec têm teste: recuo, repetida, minuto 59, hora sem operação, linha cortada e traçado menor que 5 km.

Arquivos: `tests/gold/__init__.py`, `tests/gold/expected.py`, `tests/gold/test_expected.py`. Depende de: nada.

### - [x] G3: Carga (M)

- [x] `peabiru load <dir da silver>` cria as tabelas do contrato do plano. `--routes` carrega só as linhas pedidas.
- [x] As geometrias chegam em WGS 84, com longitude e latitude na ordem certa: um ponto de parada conhecido cai no lugar dele.
- [x] O `trip_key` é o mesmo com e sem `--routes`.
- [x] As duas metades de uma linha cortada têm intervalo planejado, e as horas vão de 0 a 23.
- [x] Para com mensagem clara em pasta `.rejected`, silver incompleta ou tamanho estimado acima de `LOAD_MAX_GB`, antes de mandar qualquer coisa.
- [x] Recarregar a mesma coleta troca as tabelas, sem duplicar linhas.
- [x] O tamanho medido com as 10 linhas foi comparado com a estimativa.

Arquivos: `src/peabiru/gold/__init__.py`, `src/peabiru/gold/load.py`, `src/peabiru/config.py`, `src/peabiru/cli.py`, `tests/gold/test_load.py`. Depende de: G1.

## Fase 2: indicadores

### - [x] G4: Velocidade (M)

- [x] O movimento é `ephemeral`, e as variáveis do spec estão em `dbt_project.yml`, com os nomes do spec em minúsculas.
- [x] `route_speed_hourly` e `corridor_speed_hourly` guardam distância, tempo, número de movimentos e quantos saíram por velocidade.
- [x] Unit tests: corte de 500 m, corte de 10% em traçado curto, movimento acima de 120 km/h, e movimento que entra ou sai do corredor.
- [x] Nas 10 linhas, bate com o G2, com diferença só de arredondamento.

Arquivos: `dbt/models/sources.yml`, `dbt/models/staging/`, `dbt/models/speed/`, `tests/gold/test_bigquery_speed.py`. Depende de: G2 e G3.

### - [x] G5: Passagem, intervalo e espera (M)

- [x] `stop_passages`: cada viagem passa no máximo uma vez em cada ponto, sempre entre as duas leituras que a geraram. As repetidas estão marcadas.
- [x] `headways`: nenhuma repetida entra, e o intervalo que atravessa uma hora sem operação está marcado.
- [x] `route_wait_hourly`: espera média, planejada, mediana, colados e buracos, com as somas.
- [x] Unit tests: recuo que não repete passagem, veículo repetido, passagem no minuto 59, hora sem operação, linha cortada, e uma espera média de resposta conhecida.
- [x] A taxa de repetidas acima de 2% faz o `dbt build` falhar.
- [x] Nas 10 linhas, bate com o G2.

Arquivos: `dbt/models/waiting/`, `dbt/tests/`, `tests/gold/test_bigquery_waiting.py`. Depende de: G4.

### Checkpoint 1

- [x] Revisão com o Romualdo: velocidade e espera das 5 duplas de linhas do ADR 0007, lado a lado.
- [x] O consumo dos 10 GiB até aqui.

### - [x] G6: Previsão × chegada (M)

- [x] A coleta `teste-previsoes-2026-12-18` foi exportada do banco `peabiru_teste_prev` (só leitura), passou pela silver e foi carregada.
- [x] Toda previsão tem uma passagem ou um motivo: ponto não encontrado na linha, ponto visitado duas vezes, depois do fim da coleta ou veículo que não passou.
- [x] O erro é positivo quando o ônibus chega depois do previsto, e a antecedência cai na faixa certa, inclusive nas bordas.
- [x] `prediction_accuracy` traz, por linha e faixa, o erro mediano, o erro absoluto mediano e quantas previsões ficaram sem passagem.
- [x] Coleta sem previsões gera as tabelas vazias.

Arquivos: `dbt/models/predictions/`, `tests/gold/test_bigquery_predictions.py`. Depende de: G5.

### - [x] G7: Replay e tabelas do mapa (S)

- [x] `replay_trips` tem uma linha por viagem, com os instantes crescentes e o mesmo número de instantes e de posições.
- [x] Leituras repetidas no mesmo lugar saem, mas a primeira e a última de cada parada ficam, pro ônibus não se arrastar enquanto está parado.
- [x] `route_directions` e `stops` têm `GEOGRAPHY` válida.

Atenção: o BigQuery altera alguns traçados na carga (`docs/evidencias/gold-carga-2026-12-20.md`). Medidas saem de `length_m` e `distance_along_m`, nunca da geometria.

Arquivos: `dbt/models/replay/`, `dbt/models/map/`. Depende de: G4.

## Fase 3: saída e prova

### - [x] G8: Exportação (S)

- [x] `peabiru export-gold <run_id>` grava todas as tabelas do spec em `data/gold/<run_id>/`, em Parquet, com um manifesto de contagens.
- [x] As contagens batem com as do BigQuery, e uma falha no meio não deixa uma pasta que pareça completa.
- [x] Rodar duas vezes sobre a mesma carga dá o mesmo conteúdo.

Arquivos: `src/peabiru/gold/export.py`, `src/peabiru/cli.py`, `tests/gold/test_export.py`. Depende de: G5, G6 e G7.

### - [x] G9: Amostra inteira e evidência (S)

- [x] A amostra de 2 h inteira foi carregada, o `dbt build` passou e os números batem com o G2.
- [x] GB carregados, bytes processados, tempo e o que sobra dos 10 GiB, com a projeção pras 24 h. Se não couber, vira pendência antes da coleta oficial.
- [x] Números e comandos em `docs/evidencias/gold-<data>.md`.

Arquivos: `docs/evidencias/gold-<data>.md`. Depende de: G8.

### Checkpoint final

- [x] Todos os critérios de sucesso do `SPEC-gold` marcados.
- [ ] Revisão com o Romualdo.
