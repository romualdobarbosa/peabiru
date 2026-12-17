# Peabiru

Ônibus de São Paulo num mapa: coleta de 24 h da API Olho Vivo (SPTrans), medallion com GIS até o gold no BigQuery, e um site estático com o replay do dia. Projeto de portfólio de Engenharia de Dados.

## Onde está cada coisa

- `docs/`: toda a documentação do projeto. Comece por `docs/README.md`, que explica a organização.
- `docs/planos/orquestracao.md`: como a construção acontece (sessão orquestradora despachando subagentes por tarefa). Siga ao construir.
- `docs/pendencias.md`: o que falta decidir e planejar. Ao concluir um item, marque `[x]` com a data no mesmo commit. Item novo que surgir entra na lista.
- `docs/GLOSSARY.md`: vocabulário do domínio. Use esses termos em docs e os nomes em inglês dele no código.
- `docs/adr/`: decisões já tomadas. Leia antes de propor algo que contrarie uma delas.
- `docs/spec/capability-map.md`: módulos, dependências e ordem de construção. É o índice do que existe.
- `tests/`: testes (pytest).
- `referencias/`: imagens de referência visual pra UI. Fora do git, não versionar nem copiar pra outro lugar.

Markdown novo vai em `docs/`, na subpasta certa. Nada de spec, plano ou ADR solto na raiz.

## Ambiente

Python 3.12 gerenciado pelo uv, em `.venv` local. Nunca usar o Python do sistema nem `pip` direto.

```
uv sync                       # instala tudo
uv add <pacote>               # dependência do projeto
uv add --dev <pacote>         # dependência de desenvolvimento
uv run pytest                 # testes
uv run pytest --cov           # testes com cobertura
uv run ruff check --fix .     # lint
uv run ruff format .          # formatação
uv run pre-commit run -a      # todos os hooks
```

O 3.12 foi escolhido por ser a versão mais nova suportada com folga por toda a stack prevista (Apache Beam, dbt, GeoPandas, pyproj). Só subir depois de conferir a compatibilidade de todas.

## Regras

- Segredos só no `.env` (fora do git). O `.env.example` lista as variáveis, sem valores.
- Nada de afirmar o que não foi feito. Em texto: "rodou X horas numa VM no GCP", nunca "em produção". Todo número no README precisa de origem registrada em `docs/evidencias/`.
- "Olho Vivo" é produto da SPTrans: pode citar como fonte, não como nome do projeto.
- Texto público (README, textos do site) passa pela skill `voz-romualdo`.
- Decisão de arquitetura vira ADR em `docs/adr/`.
- Idiomas: código, tabelas, README e ADRs em inglês; spec e planos em português.
