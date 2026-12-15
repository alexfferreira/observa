const PALETA = ['#1D9E75', '#7F77DD', '#D85A30', '#378ADD', '#D4537E', '#BA7517', '#639922', '#0F6E56'];

export function corProjeto(nome) {
  let h = 0;
  for (const c of nome || '') h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return PALETA[h % PALETA.length];
}

export const TIPOS = {
  UserPromptSubmit: { rotulo: 'Prompt', classe: 'neutro' },
  PreToolUse: { rotulo: 'Ferramenta', classe: 'azul' },
  PostToolUse: { rotulo: 'Resultado', classe: 'verde' },
  PostToolUseFailure: { rotulo: 'Falha', classe: 'vermelho' },
  SubagentStart: { rotulo: 'Subagente', classe: 'roxo' },
  SubagentStop: { rotulo: 'Sub. fim', classe: 'roxo' },
  PermissionRequest: { rotulo: 'Permissão', classe: 'amarelo' },
  Notification: { rotulo: 'Aguardando', classe: 'amarelo' },
  Stop: { rotulo: 'Sua vez', classe: 'cinza' },
  SessionStart: { rotulo: 'Sessão', classe: 'cinza' },
  SessionEnd: { rotulo: 'Fim sessão', classe: 'cinza' },
  PreCompact: { rotulo: 'Compacta', classe: 'cinza' }
};

export function tipo(ev) {
  return TIPOS[ev] || { rotulo: ev, classe: 'cinza' };
}

export function hora(ts) {
  return new Date(ts * 1000).toLocaleTimeString('pt-BR', { hour12: false });
}

export function ha(ts) {
  if (!ts) return '—';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'agora';
  if (s < 3600) return `há ${Math.floor(s / 60)} min`;
  if (s < 86400) return `há ${Math.floor(s / 3600)} h`;
  return `há ${Math.floor(s / 86400)} d`;
}

export async function api(caminho) {
  const r = await fetch(caminho);
  if (!r.ok) throw new Error(`${r.status} em ${caminho}`);
  return r.json();
}
