#!/usr/bin/env python3
"""Simula sessões do Claude Code em 3 projetos para ver o painel funcionando.

Uso:  python3 scripts/simular.py [--url http://localhost:8787] [--rapido]
"""

import json
import random
import sys
import time
import urllib.request

URL = "http://localhost:8787"
if "--url" in sys.argv:
    URL = sys.argv[sys.argv.index("--url") + 1]
PAUSA = 0.15 if "--rapido" in sys.argv else 1.2


def _req(caminho: str, dados: dict, metodo: str = "POST") -> None:
    req = urllib.request.Request(URL.rstrip("/") + caminho, data=json.dumps(dados).encode(),
                                 headers={"Content-Type": "application/json"}, method=metodo)
    urllib.request.urlopen(req, timeout=3).read()


def enviar(ev: dict) -> None:
    _req("/api/events", ev)


def fases(projeto, objetivo, plano):
    return {"projeto": projeto, "objetivo": objetivo, "fases": [
        {"id": i + 1, "nome": nome, "tarefas": [{"titulo": t, "status": s, **({"agente": a} if a else {})} for t, s, a in tarefas]}
        for i, (nome, tarefas) in enumerate(plano)]}


PLANOS = {
    "api_server": fases("api_server", "API interna de contas e saldos", [
        ("Estrutura e Docker", [("Esqueleto FastAPI", "concluida", None), ("Dockerfile e compose", "concluida", None)]),
        ("Autenticação", [("Login com token", "concluida", None), ("Perfis de acesso", "concluida", None)]),
        ("Endpoints de contas", [("Modelo Conta + migração", "concluida", "principal"), ("GET /contas/{id}", "concluida", "principal"),
                                 ("Testes do /contas", "andamento", "escritor-testes"), ("POST /contas/{id}/bloqueio", "pendente", None),
                                 ("Documentação OpenAPI", "pendente", None)]),
        ("Relatórios", [("Extrato por período", "pendente", None), ("Exportar CSV", "pendente", None)]),
        ("Deploy em produção", [("Pipeline de deploy", "pendente", None)]),
    ]),
    "rag_guia": fases("rag_guia", "Assistente RAG de normas internas", [
        ("Ingestão", [("Leitor de PDF", "concluida", None), ("Chunking", "concluida", None)]),
        ("Busca", [("Embeddings novos", "andamento", "indexador"), ("Reranker", "pendente", None)]),
        ("Interface", [("Chat com fontes", "pendente", None)]),
    ]),
    "prisma": fases("prisma", "Relatórios self-service", [
        ("Construtor de consultas", [("Seleção de tabelas", "concluida", None), ("Filtros", "concluida", None), ("Agrupamentos", "andamento", "principal")]),
        ("Gráficos", [("Barras e linhas", "pendente", None), ("Exportação", "pendente", None)]),
        ("Chat de IA", [("Texto para SQL", "pendente", None)]),
    ]),
}

ROTEIRO = [
    ("api_server", "s-api-1", "principal", "SessionStart", {"source": "startup"}),
    ("api_server", "s-api-1", "principal", "UserPromptSubmit", {"prompt": "Crie os testes do endpoint /contas e revise o serviço de saldo"}),
    ("api_server", "s-api-1", "principal", "PostToolUse", {"tool_name": "TodoWrite", "tool_input": {"todos": [
        {"content": "Ler rotas de contas", "status": "completed"}, {"content": "Escrever testes", "status": "in_progress"},
        {"content": "Revisar serviço de saldo", "status": "in_progress"}, {"content": "Rodar suíte completa", "status": "pending"}]}}),
    ("api_server", "s-api-1", "principal", "PreToolUse", {"tool_name": "Task", "tool_input": {"subagent_type": "escritor-testes", "description": "Testes do /contas"}}),
    ("api_server", "s-api-1", "principal", "PreToolUse", {"tool_name": "Task", "tool_input": {"subagent_type": "revisor-backend", "description": "Revisar saldo.py"}}),
    ("rag_guia", "s-rag-1", "principal", "SessionStart", {"source": "resume"}),
    ("api_server", "s-api-1", "escritor-testes", "PreToolUse", {"tool_name": "Read", "tool_input": {"file_path": "app/routes/contas.py"}}),
    ("rag_guia", "s-rag-1", "principal", "PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "docker compose logs --tail 200 api"}}),
    ("api_server", "s-api-1", "revisor-backend", "PreToolUse", {"tool_name": "Read", "tool_input": {"file_path": "app/services/saldo.py"}}),
    ("rag_guia", "s-rag-1", "principal", "PostToolUse", {"tool_name": "Bash", "tool_input": {"command": "docker compose logs --tail 200 api"}, "tool_response": {"stdout": "ok"}}),
    ("api_server", "s-api-1", "escritor-testes", "PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": "tests/test_contas.py"}, "tool_response": {}}),
    ("prisma", "s-pri-1", "principal", "SessionStart", {"source": "startup"}),
    ("prisma", "s-pri-1", "principal", "UserPromptSubmit", {"prompt": "Implemente agrupamento por mês no construtor de consultas"}),
    ("rag_guia", "s-rag-1", "principal", "PreToolUse", {"tool_name": "Task", "tool_input": {"subagent_type": "indexador", "description": "Reindexar normas com o embedding novo"}}),
    ("prisma", "s-pri-1", "principal", "PreToolUse", {"tool_name": "Grep", "tool_input": {"pattern": "GROUP BY"}}),
    ("api_server", "s-api-1", "escritor-testes", "PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "pytest tests/test_contas.py -q"}}),
    ("rag_guia", "s-rag-1", "indexador", "PreToolUse", {"tool_name": "Read", "tool_input": {"file_path": "docs/normas/manual-credito.pdf"}}),
    ("api_server", "s-api-1", "escritor-testes", "PostToolUse", {"tool_name": "Bash", "tool_input": {"command": "pytest tests/test_contas.py -q"}, "tool_response": {"is_error": True, "stderr": "1 failed"}}),
    ("prisma", "s-pri-1", "principal", "PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "src/lib/sql/agrupar.ts"}, "tool_response": {}}),
    ("api_server", "s-api-1", "revisor-backend", "PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "app/services/saldo.py"}}),
    ("api_server", "s-api-1", "escritor-testes", "PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "tests/test_contas.py"}, "tool_response": {}}),
    ("rag_guia", "s-rag-1", "indexador", "PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "python indexar.py --modelo embedding_v2"}}),
    ("api_server", "s-api-1", "principal", "Notification", {"message": "Claude precisa da sua permissão para rodar a migração alembic"}),
    ("prisma", "s-pri-1", "principal", "PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "npm run check"}}),
    ("api_server", "s-api-1", "revisor-backend", "SubagentStop", {"agent_type": "revisor-backend"}),
    ("prisma", "s-pri-1", "principal", "Stop", {}),
]


def main():
    print(f"Enviando eventos para {URL} …")
    for proj, plano in PLANOS.items():
        _req(f"/api/projects/{proj}/fases", plano, "PUT")
    for proj, sid, agente, ev, extra in ROTEIRO:
        p = {"hook_event_name": ev, "session_id": sid, "project": proj, **extra}
        if agente != "principal":
            p["agent_type"] = agente
        enviar(p)
        print(f"  {proj:<11} {ev:<17} {agente}")
        time.sleep(PAUSA * random.uniform(0.6, 1.4))
    # a tarefa de testes avança no plano
    PLANOS["api_server"]["fases"][2]["tarefas"][2]["status"] = "concluida"
    PLANOS["api_server"]["fases"][2]["tarefas"][3]["status"] = "andamento"
    PLANOS["api_server"]["fases"][2]["tarefas"][3]["agente"] = "principal"
    enviar({"hook_event_name": "PostToolUse", "session_id": "s-api-1", "project": "api_server", "tool_name": "Edit",
            "tool_input": {"file_path": "fases.json"}, "tool_response": {}, "fases": PLANOS["api_server"]})
    print("Pronto. Abra o painel e selecione um projeto.")


if __name__ == "__main__":
    main()
