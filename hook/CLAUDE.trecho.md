## Plano de fases (painel Observa)

Este projeto acompanha o desenvolvimento no arquivo `fases.json`, na raiz do repositório.

- Antes de começar uma tarefa, leia `fases.json` para saber em que fase o projeto está.
- Ao começar uma tarefa do plano, mude o `status` dela para `"andamento"` e preencha `"agente"` com o seu nome (ou `"principal"`).
- Ao terminar, mude para `"concluida"`. Não marque como concluída se os testes falharem.
- Se surgir uma tarefa nova dentro da fase, acrescente-a com `"status": "pendente"`.
- Não apague tarefas; se uma deixar de fazer sentido, use `"status": "cancelada"`.
- Status válidos: `pendente`, `andamento`, `concluida`, `cancelada`.
- Mantenha o JSON válido (o painel lê este arquivo a cada alteração).
