<script>
  import { ha } from '$lib/util.js';

  // Mapa mental da sessão: o agente principal no centro (orbe), os demais em volta.
  // A seta mostra o fluxo: para o agente = delegou e ele trabalha; para o principal = devolveu / avisa ao terminar.
  let { sessoes = [], projeto = '', agora = Date.now() } = $props();

  const W = 1240, H = 760;
  const CX = W / 2, CY = H / 2 - 6, RX = 470, RY = 262, RO = 116;
  const NW = 260, NH = 96, MAX = 8;

  let sel = $state('');
  let larg = $state(W);

  const sessao = $derived(sessoes.find((s) => s.session_id === sel) ?? sessoes[0]);
  const escala = $derived(Math.min(1, larg / W));

  const VAR = { ok: '--ok', and: '--andamento', alerta: '--alerta', mudo: '--text-2' };
  const v = (tom) => `var(${VAR[tom]})`;
  const curto = (t, n) => (t && t.length > n ? t.slice(0, n - 1) + '…' : t || '');
  const ativo = (a) => a.status === 'ativo' || a.status === 'segundo_plano';

  function estado(a) {
    switch (a.status) {
      case 'ativo': return { tom: 'ok', texto: 'ativo', fluxo: 'out', anim: true, prio: 1 };
      case 'segundo_plano': return { tom: 'ok', texto: 'segundo plano', fluxo: 'out', anim: true, prio: 1 };
      case 'aguardando': return { tom: 'alerta', texto: 'pede permissão', fluxo: 'out', anim: false, prio: 0 };
      case 'sua_vez': return { tom: 'and', texto: 'sua vez', fluxo: 'in', anim: false, prio: 1 };
      case 'ocioso': return { tom: 'mudo', texto: 'ocioso', fluxo: 'out', anim: false, prio: 2 };
      case 'concluido': return { tom: 'mudo', texto: 'concluído', fluxo: 'in', anim: false, prio: 2 };
      default: return { tom: 'mudo', texto: 'encerrado', fluxo: 'in', anim: false, prio: 2 };
    }
  }

  function icone(nome) {
    const n = (nome || '').toLowerCase();
    if (/rev|review|audit/.test(n)) return 'check';
    if (/test|qa|valid/.test(n)) return 'flask';
    if (/dev|code|escrit|impl|engenh|builder/.test(n)) return 'code';
    if (/pesq|search|explor|research|busca/.test(n)) return 'busca';
    return 'cpu';
  }

  function rotuloAgente(a, e) {
    if (a.status === 'aguardando') return 'aguardando você';
    if (a.status === 'sua_vez') return 'esperando você';
    if (a.status === 'ocioso') return 'sem atividade';
    if (e.fluxo === 'out') return a.description ? `delegou · ${curto(a.description, 24)}` : 'delegou tarefa';
    return 'relatório devolvido';
  }

  // lista de nós em volta do principal (ordem estável: quem apareceu primeiro mantém o lugar)
  function montarNos(s) {
    if (!s) return [];
    const todos = s.agentes.filter((a) => a.agent !== 'principal');
    const nomeados = todos.filter((a) => !/^subagente-/.test(a.agent));
    const semNome = todos.filter((a) => /^subagente-/.test(a.agent));
    const nos = nomeados.map((a) => {
      const e = estado(a);
      return { key: a.agent, nome: a.agent, desc: a.description || '', icone: icone(a.agent), ...e,
        rotulo: rotuloAgente(a, e), quando: a.last_seen, ordem: a.started };
    });
    if (semNome.length) {
      const n = semNome.length;
      const aguard = semNome.filter((a) => a.status === 'aguardando').length;
      const trab = semNome.filter(ativo).length;
      const e = aguard ? { tom: 'alerta', texto: `${aguard} aguardando`, fluxo: 'out', anim: false, prio: 0 }
        : trab ? { tom: 'ok', texto: `${trab} ativo${trab > 1 ? 's' : ''}`, fluxo: 'out', anim: true, prio: 1 }
        : { tom: 'mudo', texto: `${n} concluído${n > 1 ? 's' : ''}`, fluxo: 'in', anim: false, prio: 2 };
      nos.push({ key: 'grupo', nome: 'subagentes sem nome', desc: `${n} no total`, icone: 'camadas', ...e,
        rotulo: aguard ? 'aguardando você' : trab ? `${trab} trabalhando` : `${n} relatórios`,
        quando: Math.max(...semNome.map((a) => a.last_seen)), ordem: Math.min(...semNome.map((a) => a.started)) });
    }
    for (const a of s.agentes) {
      for (const t of a.bg || []) {
        const cmd = t.tipo === 'comando';
        nos.push({ key: `bg:${t.id}${t.ts}`, nome: cmd ? 'comando' : 'vigia', desc: t.nome || (cmd ? 'comando em segundo plano' : 'vigia em segundo plano'),
          icone: cmd ? 'term' : 'olho', tom: 'and', texto: 'segundo plano', fluxo: 'in', anim: true, prio: 1,
          rotulo: 'avisa ao terminar', quando: t.ts, ordem: t.ts });
      }
    }
    nos.sort((a, b) => a.ordem - b.ordem);
    if (nos.length <= MAX) return nos;
    // muitos nós: mantém os importantes e recolhe o resto em "+N"
    const escolhidos = new Set([...nos].sort((a, b) => a.prio - b.prio || b.quando - a.quando).slice(0, MAX - 1).map((n) => n.key));
    const vis = nos.filter((n) => escolhidos.has(n.key));
    const resto = nos.length - vis.length;
    vis.push({ key: 'mais', nome: `+${resto} agentes`, desc: 'recolhidos (mais antigos)', icone: 'camadas', tom: 'mudo',
      texto: 'concluídos', fluxo: 'in', anim: false, prio: 2, rotulo: `+${resto} relatórios`, quando: 0, ordem: Infinity });
    return vis;
  }

  const unit = (dx, dy) => { const n = Math.hypot(dx, dy) || 1; return [dx / n, dy / n]; };

  function posicionar(nos) {
    const N = nos.length;
    return nos.map((n, i) => {
      const ang = (N === 1 ? 0 : -90 - 180 / N + (i * 360) / N) * (Math.PI / 180);
      const c = Math.cos(ang), s = Math.sin(ang);
      const nx = CX + RX * c, ny = CY + RY * s;
      const [ax, ay] = c > 0.7 ? [nx - NW / 2, ny] : c < -0.7 ? [nx + NW / 2, ny] : s < 0 ? [nx, ny + NH / 2] : [nx, ny - NH / 2];
      const [ux, uy] = unit(ax - CX, ay - CY);
      const o = [CX + RO * ux, CY + RO * uy];       // ponto na borda do orbe
      const ch = Math.hypot(ax - o[0], ay - o[1]);
      const bow = 0.16 * ch * (i % 2 ? -1 : 1);
      const m = [(o[0] + ax) / 2 - uy * bow, (o[1] + ay) / 2 + ux * bow];
      // sentido do fluxo: out = do orbe para o cartão; in = do cartão para o orbe
      const p0 = n.fluxo === 'out' ? o : [ax, ay];
      const p1 = n.fluxo === 'out' ? [ax, ay] : o;
      const [tx, ty] = unit(p1[0] - m[0], p1[1] - m[1]);
      const tip = [p1[0] - tx, p1[1] - ty];          // 1px antes da borda
      const fim = [tip[0] - 4 * tx, tip[1] - 4 * ty]; // o traço para 4px antes da ponta (a seta ocupa o resto)
      const d = `M ${p0[0].toFixed(1)} ${p0[1].toFixed(1)} Q ${m[0].toFixed(1)} ${m[1].toFixed(1)} ${fim[0].toFixed(1)} ${fim[1].toFixed(1)}`;
      const t = 0.5;
      const mid = [(1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * m[0] + t * t * p1[0], (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * m[1] + t * t * p1[1]];
      return { ...n, x: nx - NW / 2, y: ny - NH / 2, d, mid };
    });
  }

  const principal = $derived(sessao?.agentes.find((a) => a.agent === 'principal'));
  const nos = $derived(posicionar(montarNos(sessao)));
  const stPrincipal = $derived.by(() => {
    const s = principal?.status || 'encerrado';
    const m = {
      ativo: ['ok', 'ativo'], segundo_plano: ['ok', 'em segundo plano'], aguardando: ['alerta', 'pede permissão'],
      sua_vez: ['and', 'sua vez'], ocioso: ['mudo', 'ocioso'], encerrado: ['mudo', 'encerrado'], concluido: ['mudo', 'concluído']
    };
    const [tom, texto] = m[s] || ['mudo', s];
    return { tom, texto };
  });
  const nBg = $derived((sessao?.agentes || []).reduce((n, a) => n + (a.bg?.length || 0), 0));
  const cont = $derived.by(() => {
    const ag = sessao?.agentes || [];
    return {
      rodando: ag.filter(ativo).length,
      esperando: ag.filter((a) => a.status === 'aguardando' || a.status === 'sua_vez').length,
      concluidos: ag.filter((a) => a.agent !== 'principal' && (a.status === 'concluido' || a.status === 'encerrado')).length
    };
  });

  const ICONES = {
    code: '<path d="M8 8l-4 4 4 4M16 8l4 4-4 4M14 5l-4 14"/>',
    check: '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
    flask: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/>',
    camadas: '<path d="M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5"/>',
    olho: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    term: '<path d="M4 5h16v14H4zM8 10l3 2-3 2M13 15h4"/>',
    busca: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>'
  };
</script>

{#if !sessao}
  <p class="vazio muted">Sem agentes nas últimas 24 h neste projeto.</p>
{:else}
  <div class="mapa">
    <div class="topo">
      <div class="marca-mapa">
        <span class="ponto"></span>
        <span class="cap">{projeto || 'projeto'}</span>
        {#if sessoes.length > 1}
          <select value={sessao.session_id} onchange={(e) => (sel = e.currentTarget.value)} aria-label="Sessão">
            {#each sessoes.slice(0, 8) as s (s.session_id)}
              <option value={s.session_id}>sessão {s.session_id.slice(0, 8)} · {ha(s.ultimo)}</option>
            {/each}
          </select>
        {:else}
          <span class="muted">sessão {sessao.session_id.slice(0, 8)} · {ha(sessao.ultimo)}</span>
        {/if}
      </div>
      <div class="stats">
        <span class="stat"><b style="color: var(--ok)">{cont.rodando}</b> rodando</span>
        <span class="stat"><b style="color: {cont.esperando ? 'var(--andamento)' : 'var(--text)'}">{cont.esperando}</b> aguardando você</span>
        <span class="stat"><b class="muted">{cont.concluidos}</b> concluídos</span>
        {#if nBg}<span class="stat"><b style="color: var(--andamento)">{nBg}</b> em segundo plano</span>{/if}
      </div>
    </div>

    <div class="palco-ext" bind:clientWidth={larg} style="height: {H * escala}px">
      <div class="palco" style="width: {W}px; height: {H}px; transform: scale({escala})">
        <div class="grade"></div>
        <svg class="orbitas" aria-hidden="true" width={W} height={H} viewBox="0 0 {W} {H}">
          <ellipse cx={CX} cy={CY} rx={RX} ry={RY}></ellipse>
          <ellipse cx={CX} cy={CY} rx={RX * 0.6} ry={RY * 0.6}></ellipse>
        </svg>

        <svg class="ligacoes" aria-hidden="true" width={W} height={H} viewBox="0 0 {W} {H}">
          <defs>
            {#each Object.keys(VAR) as tom}
              <marker id="seta-{tom}" orient="auto" markerWidth="5" markerHeight="5" refX="2" refY="2" overflow="visible">
                <path d="M0 0 L4 2 L0 4 Z" style="fill: {v(tom)}; stroke: none" />
              </marker>
            {/each}
          </defs>
          {#each nos as n (n.key)}
            <g class:fl={n.anim} style="--cor: {v(n.tom)}">
              <path class="base" class:anim={n.anim} d={n.d} marker-end="url(#seta-{n.tom})" />
              {#if n.anim}<path class="pts" d={n.d} />{/if}
            </g>
          {/each}
        </svg>

        <div class="orbe-ext" style="left: {CX - 116}px; top: {CY - 116}px; --cor: {v(stPrincipal.tom)}">
          <span class="anel"></span><span class="anel a2"></span>
          <div class="orbe">
            <span class="cap" style="color: var(--cor)">PRINCIPAL</span>
            <b class="nome-orbe">{projeto || 'principal'}</b>
            <span class="muted sm">sessão {sessao.session_id.slice(0, 8)}</span>
            <span class="chip-st">{stPrincipal.texto}</span>
            {#if nBg}<span class="muted sm">{nBg} tarefa{nBg > 1 ? 's' : ''} rodando</span>{/if}
          </div>
        </div>

        {#each nos as n (n.key)}
          <div class="rot" style="left: {n.mid[0]}px; top: {n.mid[1]}px; --cor: {v(n.tom)}" title={n.rotulo}>
            <span class="pt"></span><span class="rot-t">{n.rotulo}</span>
          </div>
        {/each}

        {#each nos as n (n.key)}
          <div class="no" style="left: {n.x}px; top: {n.y}px; width: {NW}px; height: {NH}px; --cor: {v(n.tom)}" title={n.desc || n.nome}>
            <svg class="ic" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{@html ICONES[n.icone]}</svg>
            <span class="txt">
              <b class="nome">{n.nome}</b>
              <span class="desc">{n.desc || '—'}</span>
              <span class="est"><span class="pt"></span>{n.texto}{#if n.quando}<span class="muted">&nbsp;· {ha(n.quando)}</span>{/if}</span>
            </span>
          </div>
        {/each}

        {#if !nos.length}
          <div class="vazio-mapa muted">Nenhum subagente nesta sessão ainda.</div>
        {/if}
      </div>
    </div>

    <div class="legenda muted">
      <span><i class="amostra out"></i>Luz até o agente: o principal delegou e ele trabalha</span>
      <span><i class="amostra in"></i>Linha até o principal: o agente devolveu o relatório</span>
      <span><i class="amostra bg"></i>Luz até o principal: tarefa em segundo plano, avisa ao terminar</span>
    </div>
  </div>
{/if}

<style>
  .mapa { padding: 12px 14px 14px; --glass: color-mix(in srgb, var(--surface) 78%, transparent); }
  .vazio { font-size: 12px; padding: 16px; }
  .topo { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 16px; margin-bottom: 10px; }
  .marca-mapa { display: flex; align-items: center; gap: 10px; font-size: 13px; }
  .ponto { width: 9px; height: 9px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 12px var(--ok); }
  .cap { font-size: 11.5px; letter-spacing: 0.14em; text-transform: uppercase; font-weight: 600; color: var(--ok); }
  select { font: inherit; color: inherit; background: var(--surface-2); border: 1px solid var(--border-strong); border-radius: 8px; padding: 4px 8px; }
  .stats { display: flex; gap: 8px; flex-wrap: wrap; }
  .stat { font-size: 12.5px; color: var(--text-2); background: var(--glass); border: 1px solid var(--border); border-radius: 12px; padding: 6px 12px; white-space: nowrap; }
  .stat b { font-size: 16px; margin-right: 3px; }

  .palco-ext { position: relative; width: 100%; overflow: hidden; border-radius: 16px; border: 1px solid var(--border); }
  .palco {
    position: absolute; left: 0; top: 0; transform-origin: 0 0; overflow: hidden;
    background: radial-gradient(64% 58% at 50% 50%, color-mix(in srgb, var(--ok) 15%, var(--bg)) 0%, var(--bg) 72%);
  }
  .grade {
    position: absolute; inset: 0; background-image: radial-gradient(color-mix(in srgb, var(--text) 14%, transparent) 1px, transparent 1px);
    background-size: 30px 30px; -webkit-mask-image: radial-gradient(ellipse at center, #000 15%, transparent 72%); mask-image: radial-gradient(ellipse at center, #000 15%, transparent 72%);
  }
  .orbitas { position: absolute; left: 0; top: 0; fill: none; stroke: color-mix(in srgb, var(--text) 12%, transparent); stroke-width: 1; stroke-dasharray: 3 8; }
  .ligacoes { position: absolute; left: 0; top: 0; fill: none; overflow: visible; }
  .ligacoes g { stroke: var(--cor); stroke-linecap: round; }
  .base { stroke-width: 2; opacity: 0.7; }
  .base.anim { opacity: 0.5; }
  .fl { filter: drop-shadow(0 0 5px color-mix(in srgb, var(--cor) 70%, transparent)); }
  .pts { stroke-width: 3.5; stroke-dasharray: 0.1 14; animation: fluxo 1.1s linear infinite; }
  @keyframes fluxo { to { stroke-dashoffset: -14.1; } }

  .orbe-ext { position: absolute; width: 232px; height: 232px; }
  .anel { position: absolute; inset: 0; border-radius: 50%; border: 1px solid var(--cor); opacity: 0.35; animation: pulso 3.2s ease-out infinite; }
  .anel.a2 { animation-delay: 1.6s; }
  @keyframes pulso { from { transform: scale(1); opacity: 0.35; } to { transform: scale(1.55); opacity: 0; } }
  .orbe {
    position: absolute; inset: 0; border-radius: 50%; padding: 22px; box-sizing: border-box;
    display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 2px;
    background: radial-gradient(circle at 35% 25%, color-mix(in srgb, var(--cor) 22%, var(--surface)) 0%, var(--surface) 62%, var(--bg) 100%);
    border: 2px solid color-mix(in srgb, var(--cor) 65%, transparent);
    box-shadow: 0 0 0 10px color-mix(in srgb, var(--cor) 8%, transparent), 0 0 80px color-mix(in srgb, var(--cor) 38%, transparent), inset 0 0 36px color-mix(in srgb, var(--cor) 16%, transparent);
  }
  .nome-orbe { font-size: 26px; line-height: 34px; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sm { font-size: 12px; }
  .chip-st {
    margin-top: 8px; padding: 3px 12px; border-radius: 12px; font-size: 12px; line-height: 18px;
    color: var(--cor); background: color-mix(in srgb, var(--cor) 14%, transparent); border: 1px solid color-mix(in srgb, var(--cor) 45%, transparent);
  }

  .no {
    position: absolute; box-sizing: border-box; padding: 14px; display: flex; align-items: center; gap: 12px; border-radius: 20px;
    background: linear-gradient(145deg, color-mix(in srgb, var(--surface) 88%, transparent), color-mix(in srgb, var(--surface) 50%, transparent));
    border: 1px solid var(--border-strong); backdrop-filter: blur(12px);
    box-shadow: 0 14px 38px rgba(0, 0, 0, 0.28), inset 0 1px 0 color-mix(in srgb, var(--text) 12%, transparent);
  }
  .ic {
    flex: none; width: 42px; height: 42px; padding: 10px; box-sizing: border-box; border-radius: 13px; color: var(--cor);
    background: color-mix(in srgb, var(--cor) 14%, transparent); border: 1px solid color-mix(in srgb, var(--cor) 32%, transparent);
  }
  .txt { display: flex; flex-direction: column; min-width: 0; }
  .nome { font-size: 15px; line-height: 21px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .desc { font-size: 12px; line-height: 17px; color: var(--text-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .est { font-size: 12px; line-height: 20px; color: var(--cor); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pt { display: inline-block; width: 7px; height: 7px; margin-right: 6px; border-radius: 50%; background: var(--cor); box-shadow: 0 0 8px var(--cor); }

  .rot {
    position: absolute; transform: translate(-50%, -50%); max-width: 210px; display: flex; align-items: center; gap: 0;
    padding: 4px 11px; border-radius: 14px; font-size: 12px; line-height: 16px; white-space: nowrap;
    background: color-mix(in srgb, var(--bg) 88%, transparent); border: 1px solid color-mix(in srgb, var(--cor) 45%, transparent);
  }
  .rot-t { overflow: hidden; text-overflow: ellipsis; }
  .vazio-mapa { position: absolute; left: 0; right: 0; top: 76%; text-align: center; font-size: 13px; }

  .legenda { display: flex; flex-wrap: wrap; gap: 6px 22px; margin-top: 10px; font-size: 12px; }
  .amostra { display: inline-block; width: 34px; height: 0; border-top: 2px solid; margin-right: 8px; vertical-align: middle; }
  .amostra.out { border-color: var(--ok); border-top-style: dotted; border-top-width: 3px; }
  .amostra.in { border-color: var(--text-2); }
  .amostra.bg { border-color: var(--andamento); border-top-style: dotted; border-top-width: 3px; }

  @media (prefers-reduced-motion: reduce) {
    .pts, .anel { animation: none; }
  }
</style>
