#!/usr/bin/env python3
"""Hook do Claude Code que envia cada evento para o painel Observa.

Só usa a biblioteca padrão do Python. Nunca bloqueia o Claude:
qualquer erro (painel fora do ar, rede, JSON) é ignorado em silêncio.

Variáveis de ambiente (opcionais):
  OBSERVA_URL      endereço do painel (padrão http://localhost:8787)
  OBSERVA_TOKEN    token, se o painel exigir
  OBSERVA_PROJECT  força o nome do projeto

Argumentos (opcionais):
  --project NOME   mesmo que OBSERVA_PROJECT
"""

import json
import os
import sys
import urllib.request
from pathlib import Path

ARQUIVOS_FASES = ("fases.json", ".claude/fases.json", "docs/fases.json")
EVENTOS_QUE_LEEM_FASES = {"SessionStart", "Stop", "SubagentStop"}
MAX_RESPOSTA = 4000


def raiz_do_projeto(cwd: Path) -> Path:
    for p in (cwd, *cwd.parents):
        if (p / ".git").exists():
            return p
    return cwd


def ler_fases(raiz: Path):
    for nome in ARQUIVOS_FASES:
        arq = raiz / nome
        if arq.is_file():
            try:
                return json.loads(arq.read_text(encoding="utf-8"))
            except Exception:
                return None
    return None


def mexeu_em_fases(evento: dict) -> bool:
    if evento.get("hook_event_name") != "PostToolUse":
        return False
    if evento.get("tool_name") not in ("Write", "Edit", "MultiEdit"):
        return False
    caminho = str((evento.get("tool_input") or {}).get("file_path") or "").replace("\\", "/")
    return caminho.endswith("fases.json")


def main() -> None:
    try:
        evento = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return

    args = sys.argv[1:]
    projeto = os.getenv("OBSERVA_PROJECT")
    if "--project" in args and args.index("--project") + 1 < len(args):
        projeto = args[args.index("--project") + 1]

    cwd = Path(evento.get("cwd") or os.getcwd())
    raiz = raiz_do_projeto(cwd)

    fases = None
    if evento.get("hook_event_name") in EVENTOS_QUE_LEEM_FASES or mexeu_em_fases(evento):
        fases = ler_fases(raiz)

    if not projeto and isinstance(fases, dict) and fases.get("projeto"):
        projeto = fases["projeto"]
    if not projeto:
        f = ler_fases(raiz)
        projeto = f.get("projeto") if isinstance(f, dict) and f.get("projeto") else raiz.name

    evento["project"] = projeto
    if fases is not None:
        evento["fases"] = fases

    # a resposta das ferramentas pode ser enorme (conteúdo de arquivos, saída de comandos)
    resp = evento.get("tool_response")
    if resp is not None:
        texto = json.dumps(resp, ensure_ascii=False, default=str)
        if len(texto) > MAX_RESPOSTA:
            evento["tool_response"] = {"resumo": texto[:MAX_RESPOSTA] + "…(cortado)",
                                       "is_error": bool(isinstance(resp, dict) and resp.get("is_error"))}

    url = os.getenv("OBSERVA_URL", "http://localhost:8787").rstrip("/") + "/api/events"
    req = urllib.request.Request(
        url,
        data=json.dumps(evento, ensure_ascii=False, default=str).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Observa-Token": os.getenv("OBSERVA_TOKEN", "")},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
