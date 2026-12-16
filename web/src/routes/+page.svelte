<script>
  import { onMount } from 'svelte';
  import { api, corProjeto, tipo, hora, ha, TIPOS } from '$lib/util.js';
  import Mapa from '$lib/Mapa.svelte';

  let projetos = $state([]);
  let resumo = $state({ projetos_ativos: 0, agentes_ativos: 0, aguardando: 0, esperando: [], eventos_hoje: 0, erros_hoje: 0 });
  let alertas = $state(typeof Notification !== 'undefined' && Notification.permission === 'granted');
  let jaAvisados = new Set();
  let eventos = $state([]);
  let selecionado = $state('');
  let aba = $state('atividade');
  let sessoes = $state([]);
  let fases = $state({ existe: false });
  let tarefas = $state({ tarefas: [] });
  let pausado = $state(false);
  let pendentes = $state([]);
  let conexao = $state('conectando');
  let ocultos = $state(new Set());
  let aberto = $state(null);
  let detalhe = $state(null);
  let faseAberta = $state(null);
  let agora = $state(Date.now());
  let novos = $state(new Set());

  const visiveis = $derived(eventos.filter((e) => !ocultos.has(e.event)));
  const projAtual = $derived(projetos.find((p) => p.project === selecionado));

  async function carregarGeral() {
    [projetos, resumo] = await Promise.all([api('/api/projects'), api('/api/resumo')]);
    avisar(resumo.esperando || []);
  }

  function avisar(lista) {
    document.title = lista.length ? `(${lista.length}) Observa` : 'Observa · agentes Claude Code';
    const atuais = new Set(lista.map((e) => `${e.session_id}|${e.agent}|${e.status}|${Math.floor(e.last_seen)}`));
    for (const e of lista) {
      const k = `${e.session_id}|${e.agent}|${e.status}|${Math.floor(e.last_seen)}`;
      if (jaAvisados.has(k)) continue;
      jaAvisados.add(k);
      if (alertas && primeiraCarga === false) {
        new Notification(`${e.project}: ${e.status === 'aguardando' ? 'pede permissão' : 'sua vez'}`, { body: e.motivo || '', tag: e.session_id });
      }
    }
    for (const k of [...jaAvisados]) if (!atuais.has(k)) jaAvisados.delete(k);
    primeiraCarga = false;
  }
  let primeiraCarga = true;

  async function ativarAlertas() {
    if (typeof Notification === 'undefined') return;
    alertas = (await Notification.requestPermission()) === 'granted';
  }

  async function carregarEventos() {
    const qs = selecionado ? `?project=${encodeURIComponent(selecionado)}&limit=150` : '?limit=150';
    eventos = await api('/api/events' + qs);
    pendentes = [];
  }

  async function carregarProjeto() {
    if (!selecionado) return;
    const p = encodeURIComponent(selecionado);
    [sessoes, fases, tarefas] = await Promise.all([
      api(`/api/projects/${p}/agentes`),
      api(`/api/projects/${p}/fases`),
      api(`/api/projects/${p}/tarefas`)
    ]);
    if (fases.existe && faseAberta === null) faseAberta = fases.fase_atual;
  }

  async function selecionar(p) {
    selecionado = p;
    aberto = null;
    faseAberta = null;
    if (!p) aba = 'atividade';
    await Promise.all([carregarEventos(), carregarProjeto()]);
  }

  async function abrir(ev) {
    if (aberto === ev.id) { aberto = null; return; }
    aberto = ev.id;
    detalhe = null;
    detalhe = await api(`/api/events/${ev.id}`);
  }

  function alternarTipo(t) {
    const s = new Set(ocultos);
    s.has(t) ? s.delete(t) : s.add(t);
    ocultos = s;
  }

  function alternarPausa() {
    pausado = !pausado;
    if (!pausado && pendentes.length) {
      eventos = [...pendentes, ...eventos].slice(0, 300);
      pendentes = [];
    }
  }

  let tGeral, tProj;
  function agendar(fn, qual) {
    if (qual === 'g') { clearTimeout(tGeral); tGeral = setTimeout(fn, 600); }
    else { clearTimeout(tProj); tProj = setTimeout(fn, 600); }
  }

  function conectar() {
    const es = new EventSource('/api/stream');
    es.onopen = () => (conexao = 'conectado');
    es.onerror = () => (conexao = 'reconectando');
    es.onmessage = (m) => {
      const msg = JSON.parse(m.data);
      if (msg.tipo === 'evento') {
        if (!selecionado || msg.project === selecionado) {
          if (pausado) pendentes = [msg, ...pendentes];
          else {
            eventos = [msg, ...eventos].slice(0, 300);
            novos = new Set([...novos, msg.id]);
            setTimeout(() => { const s = new Set(novos); s.delete(msg.id); novos = s; }, 1500);
          }
        }
        agendar(carregarGeral, 'g');
        if (msg.project === selecionado) agendar(carregarProjeto, 'p');
      } else if (msg.tipo === 'fases' && msg.project === selecionado) {
        agendar(carregarProjeto, 'p');
      }
    };
  }

  onMount(() => {
    carregarGeral();
    carregarEventos();
    conectar();
    const t = setInterval(() => { agora = Date.now(); carregarGeral(); }, 30000);
    return () => clearInterval(t);
  });

  function iconeStatus(s) {
    return { concluida: '✓', andamento: '●', pendente: '○', cancelada: '–' }[s] || '○';
  }
  function corStatusAgente(s) {
    return { ativo: 'var(--ok)', segundo_plano: 'var(--ok)', aguardando: 'var(--alerta)', sua_vez: 'var(--andamento)', parado: 'var(--text-2)', concluido: 'var(--text-2)', ocioso: 'var(--text-2)', encerrado: 'var(--text-2)' }[s] || 'var(--text-2)';
  }
  const semNome = (a) => /^subagente-/.test(a.agent);
  const ROTULO_STATUS = { ativo: ['ativo', 'ativos'], segundo_plano: ['em segundo plano', 'em segundo plano'], aguardando: ['aguardando', 'aguardando'], sua_vez: ['sua vez', 'sua vez'], concluido: ['concluído', 'concluídos'], ocioso: ['ocioso', 'ociosos'], encerrado: ['encerrado', 'encerrados'] };
  // junta os subagentes sem tipo de um mesmo pai numa linha só, com contador e resumo de status
  function agrupar(agentes) {
    const grupos = {};
    const out = [];
    for (const a of agentes) {
      if (!semNome(a)) { out.push(a); continue; }
      const k = a.parent || '';
      if (!grupos[k]) {
        grupos[k] = { agent: `sem-nome@${k}`, parent: a.parent, grupo: true, itens: [], status: 'encerrado', description: '' };
        out.push(grupos[k]);
      }
      grupos[k].itens.push(a);
    }
    for (const g of Object.values(grupos)) {
      const cont = {};
      for (const i of g.itens) cont[i.status] = (cont[i.status] || 0) + 1;
      // cor do grupo: o status mais "vivo" entre os membros
      g.status = ['aguardando', 'ativo', 'segundo_plano', 'sua_vez', 'ocioso', 'concluido', 'encerrado'].find((x) => cont[x]) || 'encerrado';
      g.agent = `subagentes sem nome (${g.itens.length})`;
      g.chave = `sem-nome@${g.parent || ''}`;
      g.resumo = Object.entries(cont).map(([st, n]) => `${n} ${(ROTULO_STATUS[st] || [st, st])[n === 1 ? 0 : 1]}`).join(' · ');
      g.description = g.itens.map((i) => i.agent).join(', ');
    }
    return out;
  }
  function arvore(lista) {
    const agentes = agrupar(lista);
    const id = (a) => a.chave || a.agent;
    const porPai = {};
    for (const a of agentes) (porPai[a.parent || ''] ||= []).push(a);
    const out = [];
    const visitar = (pai, nivel) => {
      for (const a of porPai[pai] || []) {
        if (out.some((x) => id(x) === id(a))) continue;
        out.push({ ...a, nivel });
        if (!a.grupo) visitar(a.agent, nivel + 1);
      }
    };
    visitar('', 0);
    for (const a of agentes) if (!out.some((x) => id(x) === id(a))) out.push({ ...a, nivel: 1 });
    return out;
  }
</script>

<div class="app">
  <header>
    <div class="marca">
      <span class="logo"></span>
      <strong>Observa</strong>
      <span class="muted">agentes do Claude Code</span>
    </div>
    <div class="direita">
      {#if !alertas}<button class="btn-alerta" onclick={ativarAlertas}>Ativar alertas do navegador</button>{/if}
      <span class="conexao" class:on={conexao === 'conectado'}>
        <span class="dot"></span>{conexao}
      </span>
    </div>
  </header>

  <section class="metricas">
    <div class="metrica"><span class="muted">Projetos ativos</span><b>{resumo.projetos_ativos}</b></div>
    <div class="metrica"><span class="muted">Agentes rodando</span><b>{resumo.agentes_ativos}</b></div>
    <div class="metrica"><span class="muted">Eventos hoje</span><b>{resumo.eventos_hoje.toLocaleString('pt-BR')}</b></div>
    <div class="metrica" class:alerta={resumo.aguardando > 0}>
      <span class="muted">Aguardando você</span><b>{resumo.aguardando}</b>
      {#each (resumo.esperando || []).slice(0, 3) as e (e.session_id + e.agent)}
        <button class="espera" onclick={() => selecionar(e.project)} title={e.motivo || ''}>
          <span class="dot" style="background:{e.status === 'aguardando' ? 'var(--alerta)' : 'var(--andamento)'}"></span>
          {e.project} · {e.status === 'aguardando' ? 'permissão' : 'sua vez'} · {ha(e.last_seen)}
        </button>
      {/each}
    </div>
    <div class="metrica" class:erro={resumo.erros_hoje > 0}>
      <span class="muted">Erros hoje</span><b>{resumo.erros_hoje}</b>
    </div>
  </section>

  <div class="corpo">
    <aside class="card">
      <div class="titulo-lateral muted">Projetos</div>
      <button class="proj" class:sel={selecionado === ''} onclick={() => selecionar('')}>
        <span class="dot" style="background: var(--text-2)"></span>
        <span class="nome">Todos</span>
      </button>
      {#each projetos as p (p.project)}
        <button class="proj" class:sel={selecionado === p.project} onclick={() => selecionar(p.project)}>
          <span class="dot" style="background:{corProjeto(p.project)}; opacity:{p.ativo ? 1 : 0.35}"></span>
          <span class="nome">{p.project}</span>
          {#if p.permissao}<span class="pill amarelo" title="Pedindo permissão">permissão</span>
          {:else if p.aguardando}<span class="pill azul" title="Terminou e espera sua mensagem">sua vez</span>{/if}
          {#if p.agentes_ativos}<span class="cont">{p.agentes_ativos}</span>{/if}
        </button>
        {#if p.progresso !== null}
          <div class="mini-barra"><div style="width:{p.progresso}%; background:{corProjeto(p.project)}"></div></div>
        {/if}
      {:else}
        <p class="vazio muted">Nenhum evento ainda. Ligue o hook e abra o Claude Code.</p>
      {/each}

      {#if selecionado}
        <div class="titulo-lateral muted sep">Agentes · últimas 24 h</div>
        {#each sessoes.slice(0, 4) as s (s.session_id)}
          <div class="sessao">
            <div class="muted sessao-id">sessão {s.session_id.slice(0, 8)} · {ha(s.ultimo)}</div>
            {#each arvore(s.agentes) as a (a.chave || a.agent)}
              <div class="agente" style="padding-left:{a.nivel * 14}px" title={a.description || ''}>
                {#if a.nivel}<span class="muted">└</span>{/if}
                <span class="dot" style="background:{corStatusAgente(a.status)}"></span>
                <span class="nome">{a.agent}</span>
                <span class="st" style="color:{corStatusAgente(a.status)}">{a.grupo ? a.resumo : a.status === 'sua_vez' ? 'sua vez' : a.status === 'segundo_plano' ? 'em segundo plano' : a.status}</span>
              </div>
              {#each a.bg || [] as t (t.id + t.ts)}
                <div class="agente tarefa-bg" style="padding-left:{(a.nivel + 1) * 14}px" title={t.nome || ''}>
                  <span class="muted">└</span>
                  <span class="muted">{t.tipo === 'comando' ? '⚙' : '◔'}</span>
                  <span class="nome">{t.nome || (t.tipo === 'comando' ? 'comando em segundo plano' : 'vigia em segundo plano')}</span>
                  <span class="st muted">{ha(t.ts)}</span>
                </div>
              {/each}
            {/each}
          </div>
        {:else}
          <p class="vazio muted">Sem agentes nas últimas 24 h.</p>
        {/each}
      {/if}
    </aside>

    <main class="card">
      <div class="barra">
        <div class="abas">
          <button class:ativa={aba === 'atividade'} onclick={() => (aba = 'atividade')}>Atividade ao vivo</button>
          <button class:ativa={aba === 'mapa'} disabled={!selecionado} title={selecionado ? '' : 'Selecione um projeto'} onclick={() => (aba = 'mapa')}>Mapa</button>
          <button class:ativa={aba === 'fases'} disabled={!selecionado} title={selecionado ? '' : 'Selecione um projeto'} onclick={() => (aba = 'fases')}>
            Fases{#if projAtual?.progresso != null}&nbsp;<span class="muted">{projAtual.progresso}%</span>{/if}
          </button>
        </div>
        {#if aba === 'atividade'}
          <button class="pausa" onclick={alternarPausa}>
            {pausado ? `Retomar${pendentes.length ? ` (${pendentes.length} novos)` : ''}` : 'Pausar'}
          </button>
        {/if}
      </div>

      {#if aba === 'atividade'}
        <div class="filtros">
          {#each Object.entries(TIPOS).filter(([k]) => !['SessionEnd', 'PreCompact', 'SubagentStop'].includes(k)) as [k, t]}
            <button class="pill {t.classe}" class:desligado={ocultos.has(k)} onclick={() => alternarTipo(k)}>{t.rotulo}</button>
          {/each}
        </div>
        <div class="linha cab muted">
          <span>Hora</span><span>Projeto</span><span>Evento</span><span>Agente · detalhe</span>
        </div>
        <div class="lista">
          {#each visiveis as e (e.id)}
            <button class="linha" class:novo={novos.has(e.id)} class:erro-linha={e.is_error} onclick={() => abrir(e)}>
              <span class="h">{hora(e.ts)}</span>
              <span><span class="pill" style="background:{corProjeto(e.project)}22; color:{corProjeto(e.project)}">{e.project}</span></span>
              <span><span class="pill {e.is_error ? 'vermelho' : tipo(e.event).classe}">{tipo(e.event).rotulo}</span></span>
              <span class="det"><span class="muted">{e.agent} ·</span> {e.summary}</span>
            </button>
            {#if aberto === e.id}
              <div class="payload">
                {#if detalhe}
                  <div class="muted">sessão {detalhe.session_id} · {new Date(detalhe.ts * 1000).toLocaleString('pt-BR')}</div>
                  <pre>{JSON.stringify(detalhe.payload, null, 2)}</pre>
                {:else}
                  <span class="muted">Carregando…</span>
                {/if}
              </div>
            {/if}
          {:else}
            <p class="vazio muted">Aguardando eventos…</p>
          {/each}
        </div>
      {:else if aba === 'mapa'}
        <Mapa {sessoes} projeto={selecionado} {agora} />
      {:else}
        <div class="fases">
          {#if !fases.existe}
            <div class="sem-plano">
              <p><b>Este projeto ainda não tem plano de fases.</b></p>
              <p class="muted">Crie um <code>fases.json</code> na raiz do repositório (veja <code>hook/fases.exemplo.json</code>). O painel atualiza sozinho quando o Claude edita o arquivo.</p>
            </div>
          {:else}
            <div class="topo-fases">
              <div>
                {#if fases.objetivo}<div class="muted">{fases.objetivo}</div>{/if}
                <div class="muted pequeno">plano atualizado {ha(fases.atualizado)}</div>
              </div>
              <div class="total"><b>{fases.progresso}%</b><span class="muted">concluído</span></div>
            </div>
            {#each fases.fases as f (f.id)}
              <button class="fase" onclick={() => (faseAberta = faseAberta === f.id ? null : f.id)}>
                <span class="muted fn">Fase {f.id}</span>
                <span class="fnome">{f.nome}</span>
                <div class="barra-p"><div class={f.status} style="width:{f.progresso}%"></div></div>
                <span class="pct">{f.progresso}%</span>
                <span class="fst {f.status}">{{ concluida: 'concluída', andamento: 'em andamento', pendente: 'não iniciada', cancelada: 'cancelada' }[f.status]}</span>
              </button>
              {#if faseAberta === f.id}
                <div class="tarefas">
                  {#if f.descricao}<div class="muted pequeno">{f.descricao}</div>{/if}
                  {#each f.tarefas as t}
                    <div class="tarefa {t.status}">
                      <span class="ic">{iconeStatus(t.status)}</span>
                      <span class="tt">{t.titulo}</span>
                      {#if t.agente}<span class="pill roxo">{t.agente}</span>{/if}
                    </div>
                  {:else}
                    <div class="muted pequeno">Sem tarefas cadastradas.</div>
                  {/each}
                </div>
              {/if}
            {/each}
          {/if}

          <div class="sessao-tarefas">
            <div class="sub">Tarefas da sessão atual do Claude</div>
            <div class="muted pequeno">Lista que o próprio Claude monta enquanto trabalha (visão do momento, não do projeto).</div>
            {#each tarefas.tarefas as t (t.key)}
              <div class="tarefa {t.status}">
                <span class="ic">{iconeStatus(t.status)}</span>
                <span class="tt">{t.subject}</span>
                {#if t.agent && t.agent !== 'principal'}<span class="pill roxo">{t.agent}</span>{/if}
              </div>
            {:else}
              <div class="muted pequeno vazio">O Claude ainda não criou uma lista de tarefas neste projeto.</div>
            {/each}
          </div>
        </div>
      {/if}
    </main>
  </div>
</div>

<style>
  .app { max-width: 1400px; margin: 0 auto; padding: 16px 20px 28px; }
  header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
  .direita { display: flex; align-items: center; gap: 12px; }
  .btn-alerta { font-size: 12px; padding: 3px 10px; }
  .espera { border: 0; padding: 2px 0; font-size: 11.5px; text-align: left; display: flex; align-items: center; gap: 6px; color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
  .espera:hover { background: transparent; color: var(--text); }
  .marca { display: flex; align-items: center; gap: 10px; font-size: 15px; }
  .logo { width: 18px; height: 18px; border-radius: 50%; border: 5px solid #1d9e75; }
  .conexao { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--alerta); }
  .conexao .dot { background: var(--alerta); }
  .conexao.on { color: var(--ok); }
  .conexao.on .dot { background: var(--ok); animation: pulso 2s infinite; }
  @keyframes pulso { 50% { opacity: 0.35; } }

  .metricas { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }
  .metrica { background: var(--surface-2); border-radius: 10px; padding: 10px 14px; display: flex; flex-direction: column; gap: 2px; font-size: 12px; }
  .metrica b { font-size: 22px; font-weight: 500; }
  .metrica.alerta b { color: var(--alerta); }
  .metrica.erro b { color: var(--erro); }

  .corpo { display: grid; grid-template-columns: 250px minmax(0, 1fr); gap: 14px; align-items: start; }
  aside { padding: 10px; position: sticky; top: 12px; max-height: calc(100vh - 24px); overflow: auto; }
  .titulo-lateral { font-size: 12px; padding: 4px 8px 6px; }
  .titulo-lateral.sep { border-top: 1px solid var(--border); margin-top: 10px; padding-top: 12px; }
  .proj { display: flex; align-items: center; gap: 8px; width: 100%; border: 0; text-align: left; padding: 7px 8px; font-size: 13px; }
  .proj.sel { background: var(--sel); }
  .proj .nome { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .cont { font-size: 11px; color: var(--text-2); }
  .mini-barra { height: 3px; margin: -2px 8px 4px 24px; background: var(--surface-2); border-radius: 2px; }
  .mini-barra div { height: 3px; border-radius: 2px; }
  .sessao { margin-bottom: 10px; }
  .sessao-id { font-size: 11px; padding: 2px 8px; }
  .agente { display: flex; align-items: center; gap: 6px; font-size: 12.5px; padding: 3px 8px; }
  .agente .nome { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .agente .st { font-size: 11px; }
  .tarefa-bg { font-size: 12px; opacity: 0.85; }
  .vazio { font-size: 12px; padding: 8px; }

  main { overflow: hidden; min-height: 70vh; }
  .barra { display: flex; align-items: center; justify-content: space-between; padding: 8px 12px; border-bottom: 1px solid var(--border); }
  .abas { display: flex; gap: 4px; }
  .abas button { border: 0; padding: 6px 12px; }
  .abas button.ativa { background: var(--sel); }
  .abas button:disabled { opacity: 0.4; cursor: default; }
  .pausa { font-size: 12px; }
  .filtros { display: flex; flex-wrap: wrap; gap: 6px; padding: 10px 12px; border-bottom: 1px solid var(--border); }
  .filtros .pill { border: 0; cursor: pointer; }
  .filtros .desligado { opacity: 0.3; text-decoration: line-through; }

  .linha {
    display: grid; grid-template-columns: 70px 130px 100px minmax(0, 1fr); gap: 10px; align-items: center;
    width: 100%; text-align: left; border: 0; border-bottom: 1px solid var(--border); border-radius: 0;
    padding: 7px 12px; font-size: 12.5px;
  }
  .linha.cab { font-size: 11px; cursor: default; }
  .linha .h { font-family: var(--mono); font-size: 11.5px; color: var(--text-2); }
  .linha .det { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .linha.novo { animation: entra 1.5s ease-out; }
  .linha.erro-linha .det { color: var(--vermelho-tx); }
  @keyframes entra { from { background: var(--azul-bg); } to { background: transparent; } }
  .lista { max-height: calc(100vh - 290px); overflow: auto; }
  .payload { background: var(--surface-2); padding: 10px 14px; font-size: 12px; border-bottom: 1px solid var(--border); }
  .payload pre { font-family: var(--mono); font-size: 11.5px; white-space: pre-wrap; word-break: break-word; max-height: 360px; overflow: auto; margin: 6px 0 0; }

  .fases { padding: 14px 16px; }
  .sem-plano { padding: 18px; background: var(--surface-2); border-radius: 10px; margin-bottom: 16px; }
  .sem-plano p { margin: 4px 0; }
  .topo-fases { display: flex; justify-content: space-between; align-items: end; margin-bottom: 12px; }
  .total { display: flex; flex-direction: column; align-items: end; }
  .total b { font-size: 26px; font-weight: 500; }
  .pequeno { font-size: 12px; }
  .fase {
    display: grid; grid-template-columns: 60px 190px minmax(0, 1fr) 44px 110px; gap: 12px; align-items: center;
    width: 100%; text-align: left; border: 0; border-radius: 8px; padding: 9px 8px;
  }
  .fn { font-size: 12px; }
  .barra-p { height: 7px; background: var(--surface-2); border-radius: 4px; }
  .barra-p div { height: 7px; border-radius: 4px; transition: width 0.6s; }
  .barra-p .concluida { background: var(--ok); }
  .barra-p .andamento { background: var(--andamento); }
  .pct { text-align: right; font-size: 13px; }
  .fst { font-size: 12px; }
  .fst.concluida { color: var(--ok); }
  .fst.andamento { color: var(--andamento); }
  .fst.pendente, .fst.cancelada { color: var(--text-2); }
  .tarefas { margin: 0 8px 10px 80px; padding: 6px 12px; border-left: 2px solid var(--border-strong); }
  .tarefa { display: flex; align-items: center; gap: 8px; padding: 5px 0; font-size: 13px; }
  .tarefa .ic { width: 16px; text-align: center; }
  .tarefa.concluida .ic { color: var(--ok); }
  .tarefa.concluida .tt { color: var(--text-2); text-decoration: line-through; }
  .tarefa.andamento .ic { color: var(--andamento); }
  .tarefa.pendente .ic { color: var(--text-2); }
  .tarefa .pill { margin-left: auto; }
  .sessao-tarefas { margin-top: 22px; padding-top: 14px; border-top: 1px solid var(--border); }
  .sub { font-weight: 500; margin-bottom: 2px; }
  code { font-family: var(--mono); font-size: 12px; background: var(--surface); padding: 1px 5px; border-radius: 4px; }

  @media (max-width: 900px) {
    .metricas { grid-template-columns: repeat(2, 1fr); }
    .corpo { grid-template-columns: 1fr; }
    aside { position: static; max-height: none; }
    .linha { grid-template-columns: 62px 96px minmax(0, 1fr); }
    .linha > :nth-child(3) { display: none; }
    .fase { grid-template-columns: 1fr 50px; }
    .fase .fn, .fase .fst, .fase .barra-p { display: none; }
  }
</style>
