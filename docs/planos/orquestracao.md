# Como construir: sessão orquestradora

A construção é feita por uma sessão orquestradora que não escreve código. Ela despacha um subagente por tarefa, recebe o relatório, confere e marca o progresso.

## Ao começar uma sessão

1. Ler `CLAUDE.md`, `docs/pendencias.md` e as listas `docs/planos/tarefas-*.md`.
2. Se alguma tarefa da fila usa a API Olho Vivo, retestar o login antes (o token está no `.env`; nunca imprimir o valor).
3. Montar a fila: tarefas não marcadas cujas dependências já estão marcadas.

## Despacho

- Uma tarefa por subagente. O prompt traz: o id e o texto completo da tarefa, os caminhos do spec, do plano, do glossário e dos ADRs que ela toca, a verificação padrão, e a instrução de seguir TDD e o estilo do `SPEC-projeto`.
- O subagente não faz commit, não marca tarefa e não mexe em arquivo fora da lista da tarefa sem relatar.
- O relatório do subagente traz: arquivos alterados, comandos de verificação rodados com o resultado, critérios atendidos e não atendidos, e qualquer decisão que tomou sozinho.

## Paralelismo

- Os trilhos `coletor` e `referencia-gis` correm em paralelo desde o começo (R1 depende só da C1).
- Dentro da Fase 2 do coletor (C6 a C12), as tarefas compartilham `cli.py`, `loop.py` e `compose.yaml`. Em paralelo, cada uma roda com `isolation: "worktree"` e o orquestrador integra uma de cada vez, rodando a verificação depois de cada integração.
- Na `silver`, os trilhos e a ordem estão em `plano-silver.md`, na seção de paralelização.
- No `gold`, a ordem está em `plano-gold.md`. O G1 precisa do Romualdo, pra criar o projeto no GCP.
- Na dúvida sobre conflito de arquivos, serializar.

## Depois de cada tarefa

1. Rodar a verificação de novo na árvore principal (não confiar só no relatório).
2. Marcar `[x]` na tarefa e nos critérios em `tarefas-*.md`.
3. Commit da tarefa, com a mensagem citando o id (ex.: `feat(collector): C2 cliente da API`).
4. Atualizar `docs/pendencias.md` se a tarefa fechou ou abriu alguma pendência.

## Checkpoints

Em cada checkpoint das listas de tarefas, o orquestrador para, resume o que foi feito e espera a revisão do Romualdo antes de seguir.

## O que exige o Romualdo

Tudo que o `SPEC-projeto` lista em "perguntar antes": dependência nova fora da stack, gasto no GCP, mudança de CI, contrariar um ADR, coleta contra a API real. Decisão nova de arquitetura vira ADR antes de virar código.
