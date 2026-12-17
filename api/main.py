"""Observa — painel de observabilidade dos agentes do Claude Code.

Recebe os eventos enviados pelos hooks do Claude Code, guarda em SQLite,
repassa ao navegador via SSE e mantém o estado de agentes, tarefas e fases.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

DB_PATH = os.getenv("OBSERVA_DB", "/data/observa.db")
TOKEN = os.getenv("OBSERVA_TOKEN", "")
RETENTION_DAYS = int(os.getenv("OBSERVA_RETENCAO_DIAS", "30"))
STATIC_DIR = Path(os.getenv("OBSERVA_STATIC", Path(__file__).parent / "static"))
MAX_PAYLOAD = 20_000  # bytes de payload guardados por evento

ACTIVE_WINDOW = 10 * 60  # segundos sem evento até o agente ser considerado ocioso
# por quanto tempo uma sessão parada esperando você continua contando em "Aguardando você"
WAIT_WINDOW = int(os.getenv("OBSERVA_ESPERA_HORAS", "12")) * 3600
# tempo máximo em que "em segundo plano" é confiável (se o aviso de fim se perder, volta a "sua vez")
BG_WINDOW = int(os.getenv("OBSERVA_SEGUNDO_PLANO_HORAS", "3")) * 3600
RODANDO = ("ativo", "segundo_plano")
ESPERANDO = ("aguardando", "sua_vez")  # aguardando = pede permissão; sua_vez = terminou e espera sua mensagem

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None
_clients: set[asyncio.Queue] = set()


# --------------------------------------------------------------------------- banco

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    project TEXT NOT NULL,
    session_id TEXT,
    agent TEXT,
    event TEXT NOT NULL,
    tool TEXT,
    summary TEXT,
    is_error INTEGER DEFAULT 0,
    payload TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_project_ts ON events(project, ts);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);

CREATE TABLE IF NOT EXISTS agents (
    project TEXT NOT NULL,
    session_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    parent TEXT,
    description TEXT,
    status TEXT NOT NULL,
    started REAL NOT NULL,
    last_seen REAL NOT NULL,
    events INTEGER DEFAULT 0,
    PRIMARY KEY (project, session_id, agent)
);

CREATE TABLE IF NOT EXISTS tasks (
    project TEXT NOT NULL,
    session_id TEXT NOT NULL,
    key TEXT NOT NULL,
    subject TEXT,
    status TEXT,
    agent TEXT,
    position INTEGER DEFAULT 0,
    updated REAL NOT NULL,
    PRIMARY KEY (project, session_id, key)
);

CREATE TABLE IF NOT EXISTS fases (
    project TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    updated REAL NOT NULL
);
"""


def db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript(SCHEMA)
        cols = {r["name"] for r in _conn.execute("PRAGMA table_info(agents)")}
        if "bg_pendentes" not in cols:  # tarefas em segundo plano (Monitor, Bash em background) ainda rodando
            _conn.execute("ALTER TABLE agents ADD COLUMN bg_pendentes INTEGER DEFAULT 0")
        if "bg_tasks" not in cols:  # {task_id: início} das tarefas em segundo plano; bg_pendentes = quantas
            _conn.execute("ALTER TABLE agents ADD COLUMN bg_tasks TEXT")
        _conn.commit()
    return _conn


def q(sql: str, params: tuple = ()) -> list[dict]:
    with _lock:
        return [dict(r) for r in db().execute(sql, params).fetchall()]


def limpar_antigos() -> None:
    limite = time.time() - RETENTION_DAYS * 86400
    with _lock:
        db().execute("DELETE FROM events WHERE ts < ?", (limite,))
        db().execute("DELETE FROM agents WHERE last_seen < ?", (limite,))
        db().execute("DELETE FROM tasks WHERE updated < ?", (limite,))
        db().commit()


# --------------------------------------------------------------------- interpretação

def _short(text: Any, n: int = 160) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _file(inp: dict) -> str:
    p = inp.get("file_path") or inp.get("path") or inp.get("notebook_path") or ""
    return p.replace("\\", "/").split("/")[-1] if p else ""


def resumo_ferramenta(tool: str, inp: dict) -> str:
    if not isinstance(inp, dict):
        return tool
    if tool == "Bash":
        return f"Bash: {_short(inp.get('command'), 140)}"
    if tool in ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        return f"{tool} {_file(inp)}"
    if tool in ("Grep", "Glob"):
        return f"{tool} \"{_short(inp.get('pattern'), 80)}\""
    if tool in ("Task", "Agent"):
        tipo = inp.get("subagent_type") or "subagente"
        return f"Cria {tipo}: {_short(inp.get('description') or inp.get('prompt'), 100)}"
    if tool == "Monitor" and inp.get("description"):
        return f"Monitor: {_short(inp.get('description'), 120)}"
    if tool == "WebFetch":
        return f"WebFetch {_short(inp.get('url'), 120)}"
    if tool == "WebSearch":
        return f"WebSearch \"{_short(inp.get('query'), 100)}\""
    if tool == "TodoWrite":
        return f"Lista de tarefas ({len(inp.get('todos') or [])} itens)"
    if tool == "TaskCreate":
        return f"Nova tarefa: {_short(inp.get('subject'), 120)}"
    if tool == "TaskUpdate":
        st = inp.get("status") or ""
        return f"Tarefa #{inp.get('taskId', '?')} {st}".strip()
    if tool.startswith("mcp__"):
        partes = tool.split("__")
        return f"MCP {partes[1] if len(partes) > 1 else ''}: {partes[-1]}"
    return tool


def resumo(ev: str, p: dict) -> tuple[str, int]:
    tool = p.get("tool_name") or ""
    inp = p.get("tool_input") or {}
    if ev == "UserPromptSubmit":
        return _short(p.get("prompt"), 200), 0
    if ev == "PreToolUse":
        return resumo_ferramenta(tool, inp), 0
    if ev == "PostToolUse":
        resp = p.get("tool_response")
        err = 0
        if isinstance(resp, dict) and (resp.get("is_error") or resp.get("error")):
            err = 1
        return resumo_ferramenta(tool, inp) + (" — erro" if err else " — ok"), err
    if ev == "PostToolUseFailure":
        return resumo_ferramenta(tool, inp) + " — falhou", 1
    if ev == "Notification":
        return _short(p.get("message") or "Aguardando você", 200), 0
    if ev == "PermissionRequest":
        return "Pede permissão: " + resumo_ferramenta(tool, inp), 0
    if ev == "Stop":
        return "Terminou a resposta — sua vez", 0
    if ev == "SubagentStop":
        return f"{p.get('agent_type') or 'Subagente'} terminou", 0
    if ev == "SubagentStart":
        return f"{p.get('agent_type') or 'Subagente'} iniciou", 0
    if ev == "SessionStart":
        return f"Sessão iniciada ({p.get('source') or 'startup'})", 0
    if ev == "SessionEnd":
        return f"Sessão encerrada ({p.get('reason') or 'fim'})", 0
    if ev == "PreCompact":
        return "Compactando o contexto", 0
    return _short(json.dumps(p, ensure_ascii=False)[:200]), 0


def nome_agente(p: dict) -> str:
    return p.get("agent_type") or p.get("agent_name") or (
        f"subagente-{str(p['agent_id'])[:6]}" if p.get("agent_id") else "principal"
    )


def _status_notificacao(p: dict) -> str:
    """Notification vem tanto para pedido de permissão quanto para 'parado esperando você'."""
    tipo = (p.get("notification_type") or "").lower()
    msg = (p.get("message") or "").lower()
    if tipo == "idle_prompt" or "waiting for your input" in msg:
        return "sua_vez"
    return "aguardando"


def _status_efetivo(a: dict, now: float) -> str:
    """Status para exibir: 'segundo_plano' muito antigo volta a 'sua_vez' (o aviso de fim pode ter se perdido)."""
    if a["status"] == "segundo_plano" and now - a["last_seen"] > BG_WINDOW:
        return "sua_vez"
    return a["status"]


def _fim_bg(p: dict) -> str | None:
    """Prompt automático <task-notification> que informa o fim de uma tarefa em segundo plano.
    Devolve o task-id ('' se não vier) ou None se não for um fim (ex.: evento intermediário de um Monitor)."""
    txt = str(p.get("prompt") or "")
    if "<task-notification>" not in txt:
        return None
    terminou = re.search(r"<status>(completed|failed|killed|stopped|error)</status>", txt) \
        or "[Monitor expired after" in txt  # o Monitor também termina por expiração, sem <status>
    if not terminou:
        return None
    m = re.search(r"<task-id>([^<]+)</task-id>", txt)
    return m.group(1).strip() if m else ""


def _inicio_bg(ev: str, tool: str | None, p: dict) -> tuple[str, str, str] | None:
    """(id, nome, tipo) da tarefa em segundo plano iniciada por este evento (id '' se não der para saber), ou None."""
    if ev != "PostToolUse":
        return None
    inp, resp = p.get("tool_input") or {}, p.get("tool_response")
    resp = resp if isinstance(resp, dict) else {}
    if tool == "Monitor":
        return str(resp.get("taskId") or ""), _short(inp.get("description") or inp.get("command") or "Monitor", 100), "vigia"
    if tool == "Bash" and inp.get("run_in_background"):
        return str(resp.get("backgroundTaskId") or ""), _short(inp.get("description") or inp.get("command") or "comando", 100), "comando"
    return None


def _bg_ts(v) -> float:
    """Início da tarefa (as versões antigas guardavam só o número)."""
    return float(v["ts"] if isinstance(v, dict) else v)


def _bg_ler(c, project, sid, agent) -> dict:
    r = c.execute("SELECT bg_tasks FROM agents WHERE project=? AND session_id=? AND agent=?", (project, sid, agent)).fetchone()
    try:
        return json.loads(r["bg_tasks"]) if r and r["bg_tasks"] else {}
    except ValueError:
        return {}


def _bg_gravar(c, project, sid, agent, tarefas: dict, now: float) -> None:
    tarefas = {k: v for k, v in tarefas.items() if now - _bg_ts(v) < BG_WINDOW}  # descarta as que perderam o aviso de fim
    c.execute("UPDATE agents SET bg_tasks=?, bg_pendentes=? WHERE project=? AND session_id=? AND agent=?",
              (json.dumps(tarefas), len(tarefas), project, sid, agent))


def _bg_fim(c, project, sid, tid: str, now: float) -> None:
    """Remove a tarefa terminada (pelo id; sem id ou id desconhecido, remove uma sem id) do agente que a iniciou."""
    for r in c.execute("SELECT agent FROM agents WHERE project=? AND session_id=? AND bg_tasks IS NOT NULL", (project, sid)).fetchall():
        t = _bg_ler(c, project, sid, r["agent"])
        alvo = tid if tid in t else next((k for k in t if k.startswith("?")), None)
        if alvo is not None:
            t.pop(alvo, None)
            _bg_gravar(c, project, sid, r["agent"], t, now)
            return


def _trabalho_pendente(c, project, sid, now) -> bool:
    """Há tarefa em segundo plano ou subagente rodando nesta sessão?"""
    for r in c.execute("SELECT agent FROM agents WHERE project=? AND session_id=? AND bg_tasks IS NOT NULL", (project, sid)).fetchall():
        if any(now - _bg_ts(v) < BG_WINDOW for v in _bg_ler(c, project, sid, r["agent"]).values()):
            return True
    r = c.execute("SELECT COUNT(*) n FROM agents WHERE project=? AND session_id=? AND status='ativo' AND parent IS NOT NULL AND last_seen>?",
                  (project, sid, now - ACTIVE_WINDOW)).fetchone()
    return r["n"] > 0


def _upsert_agent(c, project, sid, agent, status, now, parent=None, desc=None):
    c.execute(
        """INSERT INTO agents(project, session_id, agent, parent, description, status, started, last_seen, events)
           VALUES (?,?,?,?,?,?,?,?,1)
           ON CONFLICT(project, session_id, agent) DO UPDATE SET
             status=excluded.status, last_seen=excluded.last_seen, events=agents.events+1,
             parent=COALESCE(agents.parent, excluded.parent),
             description=COALESCE(excluded.description, agents.description)""",
        (project, sid, agent, parent, desc, status, now, now),
    )


def _status_tarefa(s: str) -> str:
    s = (s or "").lower()
    if s in ("completed", "done", "concluida", "concluída"):
        return "concluida"
    if s in ("in_progress", "doing", "andamento", "em_andamento"):
        return "andamento"
    if s in ("deleted", "cancelled", "cancelada"):
        return "cancelada"
    return "pendente"


def _tarefas(c, project, sid, agent, ev, p, now):
    tool = p.get("tool_name")
    inp = p.get("tool_input") or {}
    if ev != "PostToolUse" or not isinstance(inp, dict):
        return
    if tool == "TodoWrite":
        c.execute("DELETE FROM tasks WHERE project=? AND session_id=? AND key LIKE 'todo:%'", (project, sid))
        for i, t in enumerate(inp.get("todos") or []):
            c.execute(
                "INSERT OR REPLACE INTO tasks VALUES (?,?,?,?,?,?,?,?)",
                (project, sid, f"todo:{i}", t.get("content"), _status_tarefa(t.get("status")), agent, i, now),
            )
    elif tool == "TaskCreate":
        resp = json.dumps(p.get("tool_response") or "", ensure_ascii=False)
        m = re.search(r"#(\d+)|\"id\"\s*:\s*\"?(\d+)", resp)
        key = f"task:{m.group(1) or m.group(2)}" if m else f"task:{inp.get('subject')}"
        pos = q_count(c, project, sid)
        c.execute(
            "INSERT OR REPLACE INTO tasks VALUES (?,?,?,?,?,?,?,?)",
            (project, sid, key, inp.get("subject"), "pendente", agent, pos, now),
        )
    elif tool == "TaskUpdate" and inp.get("taskId") is not None:
        key = f"task:{inp['taskId']}"
        sets, vals = ["updated=?", "agent=?"], [now, inp.get("owner") or agent]
        if inp.get("status"):
            sets.append("status=?")
            vals.append(_status_tarefa(inp["status"]))
        if inp.get("subject"):
            sets.append("subject=?")
            vals.append(inp["subject"])
        cur = c.execute(
            f"UPDATE tasks SET {', '.join(sets)} WHERE project=? AND session_id=? AND key=?",
            (*vals, project, sid, key),
        )
        if cur.rowcount == 0:
            c.execute(
                "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?)",
                (project, sid, key, inp.get("subject") or f"Tarefa #{inp['taskId']}",
                 _status_tarefa(inp.get("status")), agent, q_count(c, project, sid), now),
            )


def q_count(c, project, sid) -> int:
    return c.execute("SELECT COUNT(*) FROM tasks WHERE project=? AND session_id=?", (project, sid)).fetchone()[0]


def registrar(p: dict) -> dict:
    now = time.time()
    project = _short(p.get("project") or "sem-projeto", 80)
    sid = str(p.get("session_id") or "sem-sessao")
    ev = p.get("hook_event_name") or p.get("event") or "Desconhecido"
    agent = nome_agente(p)
    tool = p.get("tool_name")
    summary, err = resumo(ev, p)

    fases = p.pop("fases", None)
    bruto = json.dumps(p, ensure_ascii=False, default=str)
    if len(bruto) > MAX_PAYLOAD:
        bruto = bruto[:MAX_PAYLOAD] + "…(cortado)"

    with _lock:
        c = db()
        cur = c.execute(
            "INSERT INTO events(ts, project, session_id, agent, event, tool, summary, is_error, payload) VALUES (?,?,?,?,?,?,?,?,?)",
            (now, project, sid, agent, ev, tool, summary, err, bruto),
        )
        # estado dos agentes
        if ev == "SessionEnd":
            c.execute("UPDATE agents SET status='encerrado', last_seen=? WHERE project=? AND session_id=?", (now, project, sid))
        elif ev == "SubagentStop":
            _upsert_agent(c, project, sid, agent, "concluido", now, parent="principal")
        elif ev == "Stop":
            # terminou a resposta, mas se há laço/subagente rodando ele não espera você: está em segundo plano
            bg = agent == "principal" and _trabalho_pendente(c, project, sid, now)
            _upsert_agent(c, project, sid, agent, "segundo_plano" if bg else "sua_vez", now)
        elif ev == "PermissionRequest":
            _upsert_agent(c, project, sid, agent, "aguardando", now)
        elif ev == "Notification":
            st = _status_notificacao(p)
            if st == "sua_vez" and agent == "principal" and _trabalho_pendente(c, project, sid, now):
                st = "segundo_plano"
            _upsert_agent(c, project, sid, agent, st, now)
        else:
            _upsert_agent(c, project, sid, agent, "ativo", now, parent=None if agent == "principal" else "principal")
        # tarefas em segundo plano da sessão (Monitor, Bash em background), por id; na linha do agente que as iniciou
        novo_bg = _inicio_bg(ev, tool, p)
        if novo_bg is not None:
            t = _bg_ler(c, project, sid, agent)
            t[novo_bg[0] or f"?{now}"] = {"ts": now, "nome": novo_bg[1], "tipo": novo_bg[2]}
            _bg_gravar(c, project, sid, agent, t, now)
        elif ev == "UserPromptSubmit":
            fim = _fim_bg(p)
            if fim is not None:
                _bg_fim(c, project, sid, fim, now)
        # quem chama Task/Agent cria um filho
        if ev == "PreToolUse" and tool in ("Task", "Agent"):
            inp = p.get("tool_input") or {}
            filho = inp.get("subagent_type") or "subagente"
            _upsert_agent(c, project, sid, filho, "ativo", now, parent=agent,
                          desc=_short(inp.get("description"), 120))
        if ev == "PostToolUse" and tool in ("Task", "Agent"):
            filho = (p.get("tool_input") or {}).get("subagent_type") or "subagente"
            c.execute("UPDATE agents SET status='concluido', last_seen=? WHERE project=? AND session_id=? AND agent=?",
                      (now, project, sid, filho))
        _tarefas(c, project, sid, agent, ev, p, now)
        if isinstance(fases, dict):
            c.execute("INSERT OR REPLACE INTO fases VALUES (?,?,?)", (project, json.dumps(fases, ensure_ascii=False), now))
        c.commit()
        eid = cur.lastrowid

    return {
        "id": eid, "ts": now, "project": project, "session_id": sid, "agent": agent,
        "event": ev, "tool": tool, "summary": summary, "is_error": err,
        "fases_atualizadas": isinstance(fases, dict),
    }


# --------------------------------------------------------------------------- fases

def calcular_fases(data: dict) -> dict:
    fases = []
    total_t = feitas_t = 0
    for i, f in enumerate(data.get("fases") or []):
        tarefas = [
            {"titulo": t.get("titulo") or t.get("title") or "", "status": _status_tarefa(t.get("status")),
             "agente": t.get("agente") or t.get("agent") or ""}
            for t in (f.get("tarefas") or f.get("tasks") or [])
        ]
        validas = [t for t in tarefas if t["status"] != "cancelada"]
        feitas = sum(1 for t in validas if t["status"] == "concluida")
        st = _status_tarefa(f.get("status"))
        if validas:
            pct = round(100 * feitas / len(validas))
            if not f.get("status"):
                st = "concluida" if feitas == len(validas) else (
                    "andamento" if feitas or any(t["status"] == "andamento" for t in validas) else "pendente")
        else:
            pct = 100 if st == "concluida" else 0
        total_t += len(validas) or 1
        feitas_t += feitas if validas else (1 if st == "concluida" else 0)
        fases.append({"id": f.get("id", i + 1), "nome": f.get("nome") or f.get("name") or f"Fase {i+1}",
                      "descricao": f.get("descricao") or "", "status": st, "progresso": pct, "tarefas": tarefas})
    atual = next((f for f in fases if f["status"] == "andamento"), None) or next(
        (f for f in fases if f["status"] == "pendente"), None)
    return {
        "projeto": data.get("projeto"), "objetivo": data.get("objetivo") or "",
        "fases": fases, "progresso": round(100 * feitas_t / total_t) if total_t else 0,
        "fase_atual": atual["id"] if atual else None,
    }


# ------------------------------------------------------------------------------ SSE

async def broadcast(msg: dict) -> None:
    data = json.dumps(msg, ensure_ascii=False)
    for qu in list(_clients):
        try:
            qu.put_nowait(data)
        except asyncio.QueueFull:
            pass


async def _limpeza_periodica():
    while True:
        await asyncio.sleep(3600)
        await asyncio.to_thread(limpar_antigos)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db()
    limpar_antigos()
    task = asyncio.create_task(_limpeza_periodica())
    yield
    task.cancel()


app = FastAPI(title="Observa", lifespan=lifespan)


def _auth(request: Request) -> None:
    if TOKEN and request.headers.get("x-observa-token") != TOKEN:
        raise HTTPException(401, "token inválido")


@app.post("/api/events")
async def receber(request: Request):
    _auth(request)
    try:
        p = await request.json()
    except Exception:
        raise HTTPException(400, "JSON inválido")
    if not isinstance(p, dict):
        raise HTTPException(400, "esperado um objeto JSON")
    ev = await asyncio.to_thread(registrar, p)
    await broadcast({"tipo": "evento", **ev})
    return {"ok": True, "id": ev["id"]}


@app.put("/api/projects/{project}/fases")
async def gravar_fases(project: str, request: Request):
    _auth(request)
    data = await request.json()
    with _lock:
        db().execute("INSERT OR REPLACE INTO fases VALUES (?,?,?)", (project, json.dumps(data, ensure_ascii=False), time.time()))
        db().commit()
    await broadcast({"tipo": "fases", "project": project})
    return {"ok": True}


@app.get("/api/stream")
async def stream(request: Request):
    qu: asyncio.Queue = asyncio.Queue(maxsize=500)
    _clients.add(qu)

    async def gen():
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(qu.get(), timeout=15)
                    yield f"data: {data}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            _clients.discard(qu)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/resumo")
def resumo_geral():
    now = time.time()
    inicio_dia = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    ag = q("""SELECT status, last_seen FROM agents WHERE last_seen > ?""", (now - 86400,))
    for a in ag:
        a["status"] = _status_efetivo(a, now)
    esperando = q(
        f"""SELECT a.project, a.session_id, a.agent, a.status, a.last_seen,
                  (SELECT summary FROM events e WHERE e.project=a.project AND e.session_id=a.session_id
                   ORDER BY e.id DESC LIMIT 1) motivo
           FROM agents a WHERE a.status IN ({",".join("?" * (len(ESPERANDO) + 1))}) AND a.last_seen > ?
           ORDER BY a.status, a.last_seen""",
        (*ESPERANDO, "segundo_plano", now - WAIT_WINDOW))
    for e in esperando:
        e["status"] = _status_efetivo(e, now)
    esperando = [e for e in esperando if e["status"] in ESPERANDO]
    return {
        "projetos_ativos": q("SELECT COUNT(DISTINCT project) n FROM events WHERE ts > ?", (now - ACTIVE_WINDOW,))[0]["n"],
        "agentes_ativos": sum(1 for a in ag if a["status"] in RODANDO and now - a["last_seen"] < (BG_WINDOW if a["status"] == "segundo_plano" else ACTIVE_WINDOW)),
        "aguardando": len(esperando),
        "esperando": esperando,
        "eventos_hoje": q("SELECT COUNT(*) n FROM events WHERE ts >= ?", (inicio_dia,))[0]["n"],
        "erros_hoje": q("SELECT COUNT(*) n FROM events WHERE ts >= ? AND is_error=1", (inicio_dia,))[0]["n"],
    }


@app.get("/api/projects")
def projetos():
    now = time.time()
    rows = q("""SELECT project, MAX(ts) ultimo, COUNT(*) eventos FROM events GROUP BY project ORDER BY ultimo DESC""")
    fases = {r["project"]: r for r in q("SELECT project, data FROM fases")}
    for r in fases:
        if r not in {x["project"] for x in rows}:
            rows.append({"project": r, "ultimo": None, "eventos": 0})
    ag = q("SELECT project, status, last_seen FROM agents WHERE last_seen > ?", (now - 86400,))
    for a in ag:
        a["status"] = _status_efetivo(a, now)
    for r in rows:
        meus = [a for a in ag if a["project"] == r["project"]]
        r["agentes_ativos"] = sum(1 for a in meus if a["status"] in RODANDO and now - a["last_seen"] < (BG_WINDOW if a["status"] == "segundo_plano" else ACTIVE_WINDOW))
        r["aguardando"] = sum(1 for a in meus if a["status"] in ESPERANDO and now - a["last_seen"] < WAIT_WINDOW)
        r["permissao"] = sum(1 for a in meus if a["status"] == "aguardando" and now - a["last_seen"] < WAIT_WINDOW)
        r["ativo"] = bool(r["ultimo"] and now - r["ultimo"] < ACTIVE_WINDOW)
        f = fases.get(r["project"])
        r["progresso"] = calcular_fases(json.loads(f["data"]))["progresso"] if f else None
    return rows


@app.get("/api/events")
def eventos(project: str | None = None, limit: int = 150, before: int | None = None):
    limit = max(1, min(limit, 500))
    where, params = [], []
    if project:
        where.append("project = ?"); params.append(project)
    if before:
        where.append("id < ?"); params.append(before)
    sql = "SELECT id, ts, project, session_id, agent, event, tool, summary, is_error FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return q(sql + " ORDER BY id DESC LIMIT ?", (*params, limit))


@app.get("/api/events/{eid}")
def evento(eid: int):
    r = q("SELECT * FROM events WHERE id = ?", (eid,))
    if not r:
        raise HTTPException(404)
    r[0]["payload"] = json.loads(r[0]["payload"]) if r[0]["payload"] and not r[0]["payload"].endswith("(cortado)") else r[0]["payload"]
    return r[0]


@app.get("/api/projects/{project}/agentes")
def agentes(project: str, horas: int = 24):
    now = time.time()
    rows = q("""SELECT * FROM agents WHERE project=? AND last_seen > ? ORDER BY started""",
             (project, now - horas * 3600))
    # última ação de cada agente (ferramenta que ia usar ou prompt recebido), para mostrar o que ele está fazendo
    ult = {}
    for u in q("""SELECT e.session_id, e.agent, e.event, e.tool, e.summary, e.ts, e.is_error FROM events e
                  JOIN (SELECT session_id, agent, MAX(id) mid FROM events
                        WHERE project=? AND ts>? AND event IN ('PreToolUse','UserPromptSubmit')
                          AND COALESCE(tool,'') <> 'SubagentHandback'
                        GROUP BY session_id, agent) m ON e.id = m.mid""",
               (project, now - horas * 3600)):
        ult[(u["session_id"], u["agent"])] = {"evento": u["event"], "ferramenta": u["tool"], "resumo": u["summary"], "ts": u["ts"]}
    sessoes: dict[str, dict] = {}
    for a in rows:
        a["status"] = _status_efetivo(a, now)
        a["ultima"] = ult.get((a["session_id"], a["agent"]))
        try:
            bg = json.loads(a.pop("bg_tasks", None) or "{}")
        except ValueError:
            bg = {}
        a["bg"] = sorted(
            ({"id": k, "ts": _bg_ts(v), "nome": v.get("nome") if isinstance(v, dict) else None,
              "tipo": v.get("tipo") if isinstance(v, dict) else None}
             for k, v in bg.items() if now - _bg_ts(v) < BG_WINDOW), key=lambda x: x["ts"])
        if a["status"] == "ativo" and now - a["last_seen"] > ACTIVE_WINDOW:
            a["status"] = "ocioso"
        s = sessoes.setdefault(a["session_id"], {"session_id": a["session_id"], "inicio": a["started"],
                                                  "ultimo": a["last_seen"], "agentes": []})
        s["ultimo"] = max(s["ultimo"], a["last_seen"])
        s["agentes"].append(a)
    return sorted(sessoes.values(), key=lambda s: s["ultimo"], reverse=True)


@app.get("/api/projects/{project}/fases")
def fases(project: str):
    r = q("SELECT data, updated FROM fases WHERE project=?", (project,))
    if not r:
        return {"existe": False}
    return {"existe": True, "atualizado": r[0]["updated"], **calcular_fases(json.loads(r[0]["data"]))}


@app.get("/api/projects/{project}/tarefas")
def tarefas(project: str):
    """Tarefas criadas pelo Claude (TodoWrite / TaskCreate) na sessão mais recente que tem tarefas."""
    s = q("SELECT session_id, MAX(updated) u FROM tasks WHERE project=? GROUP BY session_id ORDER BY u DESC LIMIT 1", (project,))
    if not s:
        return {"session_id": None, "tarefas": []}
    rows = q("SELECT key, subject, status, agent, updated FROM tasks WHERE project=? AND session_id=? AND status!='cancelada' ORDER BY position",
             (project, s[0]["session_id"]))
    return {"session_id": s[0]["session_id"], "tarefas": rows}


@app.get("/api/health")
def health():
    return {"ok": True, "hora": datetime.now(timezone.utc).isoformat()}


# ------------------------------------------------------------------------ front-end

if STATIC_DIR.exists():
    app.mount("/_app", StaticFiles(directory=STATIC_DIR / "_app"), name="app")

    @app.get("/{path:path}")
    def spa(path: str):
        alvo = STATIC_DIR / path
        if path and alvo.is_file() and STATIC_DIR in alvo.resolve().parents:
            return FileResponse(alvo)
        return FileResponse(STATIC_DIR / "index.html")
