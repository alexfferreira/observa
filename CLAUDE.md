# Observa: painel dos agentes do Claude Code

Painel web que mostra ao vivo o que os agentes do Claude Code fazem em vários projetos e o andamento
das fases de cada projeto. Uso pessoal do Alex, só na máquina dele (WSL). Não expor na internet.

## Como funciona

```
Claude Code ──(hooks)──► hook/observa_hook.py ──POST /api/events──► api/main.py (FastAPI + SQLite) ──SSE──► web/ (SvelteKit)
```

- Cada evento do Claude Code (prompt, ferramenta, subagente, permissão, fim de resposta, sessão)
  dispara o hook. O hook acrescenta o nome do projeto e, quando for o caso, o conteúdo do `fases.json`
  do projeto, e envia para a API.
- A API grava em SQLite, atualiza o estado de agentes e tarefas e repassa o evento ao navegador por SSE.
- O front é SvelteKit 2 com Svelte 5 (runes), gerado como arquivos estáticos e servido pela própria API.

## Arquivos

| Caminho | O que é |
| --- | --- |
| `api/main.py` | API inteira: banco, interpretação dos eventos, estado dos agentes, fases, SSE, entrega do front |
| `web/src/routes/+page.svelte` | Tela única: métricas, lateral de projetos e agentes, abas Atividade ao vivo e Fases |
| `web/src/lib/Mapa.svelte` | Aba Mapa: principal num orbe central e agentes em volta; a seta mostra o fluxo (ver Histórico de decisões) |
| `web/src/lib/util.js` | Cores por projeto, rótulos dos tipos de evento, formatação de hora |
| `web/src/app.css` | Variáveis de cor (claro/escuro) e classes de pílula |
| `hook/observa_hook.py` | Script do hook. Só biblioteca padrão. Nunca pode travar nem falhar o Claude |
| `hook/settings.exemplo.json` | Bloco `hooks` para o `~/.claude/settings.json` |
| `hook/fases.exemplo.json`, `hook/CLAUDE.trecho.md` | Modelo do plano de fases e instruções para os projetos monitorados |
| `scripts/simular.py` | Gera eventos falsos de 3 projetos (`--url`, `--rapido`) |
| `Dockerfile`, `docker-compose.yml` | Build em dois estágios (node → python) e serviço `observa` na porta 8787 |

## Modelo de dados (SQLite, `/data/observa.db` no container)

- `events`: um registro por evento (`project`, `session_id`, `agent`, `event`, `tool`, `summary`, `is_error`, `payload` cortado em 20 KB).
- `agents`: estado por (`project`, `session_id`, `agent`), com `parent` para a árvore e `status`.
- `tasks`: tarefas que o Claude cria na sessão (TodoWrite, TaskCreate, TaskUpdate).
- `fases`: último `fases.json` recebido de cada projeto.

Status de agente: `ativo`, `aguardando` (pede permissão), `sua_vez` (terminou e espera mensagem),
`segundo_plano` (terminou a resposta mas há `Monitor`/`Bash` em background ou subagente rodando), `concluido` (subagente terminou), `ocioso` (calculado: ativo sem evento há 10 min), `encerrado`.
"Aguardando você" = `aguardando` + `sua_vez` com atividade nas últimas `OBSERVA_ESPERA_HORAS` (12 h).
`segundo_plano` não conta como espera e entra em "Agentes rodando"; se o aviso de fim se perder, volta a
`sua_vez` após `OBSERVA_SEGUNDO_PLANO_HORAS` (3 h). As tarefas em background ficam em `agents.bg_tasks`
(JSON `{task_id: {ts, nome, tipo}}`, `bg_pendentes` = quantas; versões antigas guardavam só o número; `/api/projects/{p}/agentes` devolve `bg` por agente e a lateral mostra as tarefas sob o agente): entram no `PostToolUse` de `Monitor` (`tool_response.taskId`)
ou `Bash` com `run_in_background` (`backgroundTaskId`) e saem no prompt `<task-notification>` com o mesmo
`<task-id>` e `<status>` final **ou** `[Monitor expired after…]` (expiração não traz `<status>`). Evento
intermediário de Monitor não encerra. Sem id, entra/sai uma marca anônima (`?<ts>`).

Mudança de esquema: o banco é criado com `CREATE TABLE IF NOT EXISTS`. Coluna nova exige um
`ALTER TABLE` protegido (checar `PRAGMA table_info`) dentro de `db()`, nunca apagar o banco.

## Regras do hook (críticas, porque o hook roda em todas as sessões do Claude)

- Sai sempre com código 0 e não imprime nada. Erro de rede, JSON ou painel fora do ar é ignorado.
- Timeout de 2 s no envio. Nada pesado no hook.
- Só biblioteca padrão do Python (roda no WSL com `python3` e no Windows com `python`).
- Nome do projeto: `--project`/`OBSERVA_PROJECT` → campo `projeto` do `fases.json` → nome da raiz git.
- Lê `fases.json`, `.claude/fases.json` ou `docs/fases.json` em `SessionStart`, `Stop`, `SubagentStop`
  e quando um `Write`/`Edit` toca um `fases.json`.
- `tool_response` maior que 4 KB é resumido.

## Ambiente do Alex

- WSL, usuário `dev`. Repositório: `~/projetos/observa` (GitHub privado `alexfferreira/observa`, SSH).
- O painel roda em Docker no WSL e abre em `http://localhost:8787` (também pelo navegador do Windows).
- O container é o projeto compose `observa`, com o volume `observa_observa_dados`. Existe também uma
  cópia em `/opt/docker/observa`. Como as duas pastas se chamam `observa`, um `docker compose up`
  em qualquer uma delas substitui o mesmo container e mantém o mesmo volume. **Trabalhe e publique a
  partir de `~/projetos/observa`.** Depois de publicar, rode `git -C /opt/docker/observa pull` se a
  pasta ainda existir, para as duas não divergirem.
- Hook instalado no WSL: `~/.claude/hooks/observa_hook.py` e `~/.claude/settings.json` (cópia do
  exemplo). Também no Windows (usuário `alex.ferreira`, Python 3.13 em `C:\Programs\Python\Python313`):
  `C:\Users\alex.ferreira\.claude\hooks\observa_hook.py` e bloco `hooks` no `settings.json` de lá,
  com `python` no lugar de `python3` (acesso pelo WSL em `/mnt/c/Users/alex.ferreira/.claude/`).
  Ao mudar o hook ou o `settings.exemplo.json`, atualize as duas máquinas.
- Projeto monitorado com fases: `~/projetos/prisma` (`fases.json` na raiz; o orquestrador do Prisma
  atualiza o arquivo a cada tarefa).

## Ciclo de alteração (faça você mesmo, sem pedir ao Alex para copiar arquivos)

1. Altere o código.
2. **Teste numa instância separada**, para não sujar os dados reais:
   ```bash
   cd web && npm run build && cd ..
   cd api && OBSERVA_DB=/tmp/observa-dev.db OBSERVA_STATIC=../web/build uvicorn main:app --port 8788 &
   python3 scripts/simular.py --url http://localhost:8788 --rapido
   ```
   Confira as rotas com `curl localhost:8788/api/...`. Para eventos específicos, envie JSON pelo hook:
   `echo '{...}' | OBSERVA_URL=http://localhost:8788 OBSERVA_PROJECT=teste python3 hook/observa_hook.py`.
   Pare a instância de teste ao terminar (mate só o processo que você iniciou).
3. **Publique**: `docker compose up -d --build` em `~/projetos/observa`, depois
   `curl -s localhost:8787/api/health`.
4. **Se mexeu no hook**, teste o script com a instância de teste (passo 2) antes de copiar para
   `~/.claude/hooks/observa_hook.py`. Um hook quebrado afeta todas as sessões do Claude.
   Se mexeu no `hook/settings.exemplo.json`, mescle a mudança no `~/.claude/settings.json` sem apagar
   outras entradas e avise o Alex que o Claude Code precisa ser reiniciado.
5. Commit local em português (`git add -A && git commit -m "..."`). `git push` só com pedido do Alex.
6. Avise o Alex em uma ou duas frases o que mudou e se ele precisa recarregar a página (Ctrl+F5) ou
   reiniciar o Claude Code.

## Regras

- Nunca apague o volume do Docker (`down -v`) nem o banco de produção sem pedido explícito.
- Não rode `scripts/simular.py` contra a porta 8787: ele grava projetos falsos nos dados reais.
- Dependência nova (Python ou npm) só com justificativa e aprovação do Alex.
- Textos da interface, comentários e commits em português do Brasil.
- Front: Svelte 5 com runes (`$state`, `$derived`, `$props`), sem bibliotecas de UI. Cores sempre por
  variável de `app.css`, funcionando em claro e escuro.
- Atrás de Nginx, a rota `/api/stream` precisa de `proxy_buffering off`.

## Histórico de decisões

- SQLite em vez de Postgres, para subir sem dependências. Trocar para Postgres só se o Alex pedir.
- "Em segundo plano": um `Stop` com laço (`Monitor`) ou subagente rodando virava "sua vez" e gerava alerta
  falso. Agora vira `segundo_plano` (ver Modelo de dados). Limitação: tarefa em background que termina sem
  `<task-notification>` fica em segundo plano até a janela de 3 h. A primeira versão usava um contador cego e
  vazava +1 a cada Monitor que expirava; por isso a contagem passou a ser por id.
- Aba Mapa (`Mapa.svelte`): uma sessão por vez (seletor). Seta verde animada até o agente = delegou e ele trabalha;
  linha cinza até o principal = devolveu o relatório; luz azul até o principal = tarefa em segundo plano (vigia ou
  comando), avisa ao terminar; âmbar = pede permissão. Até 8 cartões; passando disso os menos importantes viram
  "+N agentes". Subagentes sem nome viram um cartão só. Tudo achatado sob o principal (não mostra netos). Cores só por
  variáveis de `app.css`. O palco tem tamanho fixo (1240×760) e é escalado para caber na largura.
  Toda ligação tem luz em movimento (cometas via `stroke-dashoffset`; mais rápida nas ativas, discreta nas concluídas).
  A linha leva só uma etiqueta curta com o verbo; a ação do agente fica numa faixa na base do cartão (`ultima` em
  `/api/projects/{p}/agentes`: último `PreToolUse` ou prompt, sem `SubagentHandback`, que é só a devolução do relatório);
  passar o mouse ou focar (teclado) no cartão ou no orbe abre um popup com detalhes.
  O movimento fica LIGADO por padrão e há um botão para desligar (salvo em `localStorage`): o Windows do Alex reporta
  `prefers-reduced-motion: reduce` e respeitar isso por padrão escondia a animação.
- Lateral de agentes: subagentes `subagente-<id>` do mesmo pai aparecem agrupados numa linha com contador.
- "Aguardando você" contava só `Notification`. Passou a contar `PermissionRequest` (permissão),
  `Stop` do agente principal (sua vez) e `Notification` com `idle_prompt` (sua vez). Card lista os
  projetos esperando; título da aba mostra o contador; botão de alertas do navegador.
- Fases: o progresso de cada fase é o percentual de tarefas `concluida` (canceladas não contam).

## Pendentes

- Confirmar numa sessão real do Windows que o projeto aparece no painel. Se não aparecer, trocar
  `$HOME` por `%USERPROFILE%` no comando do hook do Windows (depende do shell do Claude Code lá).
- Cores de projeto vêm de hash e podem repetir entre projetos.
