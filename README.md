# Observa — painel dos agentes do Claude Code

Painel web que mostra **ao vivo** o que os agentes do Claude Code estão fazendo em **vários projetos** e o **andamento das fases** de cada projeto.

```
Claude Code ──(hooks)──► observa_hook.py ──HTTP POST──► API (FastAPI + SQLite) ──SSE──► navegador
```

Cada passo do Claude (prompt, ferramenta usada, subagente criado, pedido de permissão, fim de tarefa) dispara um **hook**. O hook é um script que manda o evento para a API, e a API repassa ao navegador na hora.

## Estrutura

```
observa/
├── api/main.py                 API, banco SQLite, SSE e entrega do front
├── web/                        front-end SvelteKit (vira arquivos estáticos)
├── hook/
│   ├── observa_hook.py         script chamado pelo Claude Code (só biblioteca padrão)
│   ├── settings.exemplo.json   bloco "hooks" para o settings.json do Claude Code
│   ├── fases.exemplo.json      modelo do plano de fases
│   └── CLAUDE.trecho.md        instruções para o Claude manter o plano atualizado
├── scripts/simular.py          gera eventos falsos para testar o painel
├── Dockerfile
└── docker-compose.yml
```

## 1. Subir o painel

```bash
cp .env.exemplo .env        # opcional: defina OBSERVA_TOKEN
docker compose up -d --build
```

Abra `http://SEU-SERVIDOR:8787`.

**Teste sem o Claude** (de qualquer máquina com Python):

```bash
python3 scripts/simular.py --url http://SEU-SERVIDOR:8787
```

Aparecem 3 projetos falsos (`api_server`, `rag_guia`, `prisma`) com agentes, tarefas e fases. Para limpar depois, apague o volume: `docker compose down -v`.

## 2. Ligar o hook na máquina onde você usa o Claude Code

1. Copie `hook/observa_hook.py` para `~/.claude/hooks/observa_hook.py` (no Windows: `%USERPROFILE%\.claude\hooks\`).
2. Junte o bloco `"hooks"` de `hook/settings.exemplo.json` ao seu `~/.claude/settings.json`. Se já existir um bloco `hooks`, mescle as entradas.
3. Diga ao hook onde está o painel. Uma forma é pelo bloco `env` do mesmo `settings.json`:
   ```json
   "env": { "OBSERVA_URL": "http://SEU-SERVIDOR:8787", "OBSERVA_TOKEN": "" }
   ```
4. **Reinicie o Claude Code.** Ele só lê os hooks ao iniciar. Dentro dele, o comando `/hooks` mostra se os hooks foram carregados.

**No Windows:** se `python3` não existir, troque por `python` (ou `py`) no `command` de cada hook.

### Global ou por projeto?

| Onde configurar | Efeito |
|---|---|
| `~/.claude/settings.json` | **todas** as sessões do Claude Code nessa máquina aparecem no painel |
| `.claude/settings.json` dentro do repositório | só aquele projeto envia eventos |

### Nome do projeto no painel

Por ordem de prioridade:

1. `--project NOME` no comando do hook, ou a variável `OBSERVA_PROJECT`
2. o campo `"projeto"` do `fases.json`
3. o nome da pasta raiz do repositório git

## 3. Acompanhar as fases do projeto

1. Copie `hook/fases.exemplo.json` para a **raiz do repositório** com o nome `fases.json` e escreva o seu plano. Ele também é lido em `.claude/fases.json` ou `docs/fases.json`.
2. Cole o conteúdo de `hook/CLAUDE.trecho.md` no `CLAUDE.md` do projeto. Assim o Claude atualiza o status das tarefas enquanto trabalha.
3. O hook envia o plano ao painel no início da sessão, quando o Claude termina uma resposta e sempre que o `fases.json` é editado. Se você editar o arquivo na mão, ele aparece no painel na próxima interação do Claude.

O progresso de cada fase é a porcentagem de tarefas `concluida`. Tarefas `cancelada` não contam.

Formato:

```json
{
  "projeto": "api_server",
  "objetivo": "texto livre",
  "fases": [
    { "id": 1, "nome": "Estrutura", "tarefas": [
      { "titulo": "Dockerfile", "status": "concluida", "agente": "principal" }
    ]}
  ]
}
```

Status válidos: `pendente`, `andamento`, `concluida`, `cancelada`.

A aba **Fases** também mostra a **lista de tarefas que o próprio Claude cria** durante a sessão (TodoWrite/TaskCreate). Essa lista é a visão do momento. O `fases.json` é a visão do projeto inteiro.

## O que cada evento significa

| No painel | Evento do Claude Code | Quando |
|---|---|---|
| Prompt | `UserPromptSubmit` | você mandou uma instrução |
| Ferramenta | `PreToolUse` | o agente vai ler, editar, rodar comando etc. |
| Resultado | `PostToolUse` | a ferramenta terminou (vermelho = erro) |
| Subagente | `SubagentStart` / `SubagentStop` | um ajudante começou ou terminou |
| Permissão | `PermissionRequest` | o Claude pede permissão para usar uma ferramenta |
| Aguardando | `Notification` | aviso do Claude Code (permissão ou "esperando sua mensagem") |
| Sua vez | `Stop` | o agente terminou a resposta e espera a sua próxima mensagem |

O card **Aguardando você** soma as sessões pedindo permissão (amarelo) e as que terminaram e esperam a sua resposta (azul). Uma sessão sai da lista quando você responde ou quando passa `OBSERVA_ESPERA_HORAS` (padrão: 12) sem atividade. O botão **Ativar alertas do navegador** faz o painel avisar com notificação do sistema, e a aba mostra o número de esperas no título.
| Sessão | `SessionStart` / `SessionEnd` | abriu ou fechou o Claude Code |

Clique em qualquer linha da timeline para ver o JSON completo do evento.

## Segurança

O hook envia **conteúdo real**: comandos, caminhos de arquivos, prompts e trechos da saída das ferramentas (cortados em 4 KB por evento).

- Rode o painel **só na rede interna** e nunca exposto na internet.
- Use `OBSERVA_TOKEN` se houver mais gente na rede.
- O histórico é apagado depois de `OBSERVA_RETENCAO_DIAS` dias (padrão: 30).

## Problemas comuns

- **Nada aparece:** confira se o Claude Code foi reiniciado depois de editar o `settings.json` e se `OBSERVA_URL` responde com `curl http://SEU-SERVIDOR:8787/api/health`.
- **Erro sobre `SubagentStart` ou `PermissionRequest` ao abrir o Claude Code:** sua versão ainda não tem esse evento. Apague a entrada do `settings.json`. Os subagentes continuam aparecendo pela ferramenta `Task`.
- **Atrás de Nginx:** desligue o buffer na rota `/api/stream` (`proxy_buffering off;`) para o tempo real funcionar.
- O hook **nunca trava o Claude**. Se o painel estiver fora do ar, o evento é descartado em silêncio (timeout de 2 s).

## API

| Método | Rota | Uso |
|---|---|---|
| POST | `/api/events` | recebe um evento do hook |
| GET | `/api/stream` | SSE com os eventos ao vivo |
| GET | `/api/resumo` | números do topo |
| GET | `/api/projects` | projetos, agentes ativos e progresso |
| GET | `/api/events?project=&limit=` | histórico |
| GET | `/api/events/{id}` | evento completo |
| GET | `/api/projects/{p}/agentes` | sessões e árvore de agentes |
| GET | `/api/projects/{p}/fases` | plano de fases com progresso calculado |
| PUT | `/api/projects/{p}/fases` | grava o plano sem passar pelo hook |
| GET | `/api/projects/{p}/tarefas` | tarefas da sessão mais recente do Claude |

## Desenvolvimento

```bash
cd api && pip install -r requirements.txt && OBSERVA_DB=./dev.db uvicorn main:app --reload --port 8787
cd web && npm install && npm run dev   # http://localhost:5173 (proxy para a API)
```
