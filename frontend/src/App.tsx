import { useCallback, useEffect, useState } from 'react';
import { api, safeUrl, statusLabel, type Ticket } from './api';

function ExternalLink({ url, children }: { url?: string | null; children: React.ReactNode }) {
  const href = safeUrl(url);
  return href ? <a className="button secondary" href={href} target="_blank" rel="noreferrer noopener">{children} ↗</a> : null;
}

const eventLabel: Record<string, string> = {
  preparing_workspace: 'Préparation de l’espace de travail', session_started: 'Agent démarré',
  turn_completed: 'Tour de l’agent terminé', permission_allowed: 'Permission accordée',
  validation_completed: 'Validation exécutée', after_run: 'Hook after_run exécuté', hook_failed: 'Échec d’un hook',
  artifact_error: 'Export des changements impossible', run_finished: 'Exécution terminée',
};

/** Turns raw run events into readable log lines; streamed text and empty progress are left out. */
export function activityEntries(events: any[] = []): { at: string; label: string }[] {
  const titles: Record<string, string> = {};
  const entries: { at: string; label: string }[] = [];
  for (const event of events) {
    let label: string | null = eventLabel[event.event] || event.event;
    if (event.event === 'agent_update') {
      const data = event.data || {};
      const id = data.toolCallId;
      if (data.title && id) titles[id] = data.title;
      if (data.sessionUpdate === 'tool_call') label = data.title || 'Action de l’agent';
      else if (data.sessionUpdate === 'tool_call_update') {
        const name = titles[id] || 'Action';
        label = data.status === 'completed' ? `✓ ${name}` : data.status === 'failed' ? `✕ ${name}`
          : data.title || null;
      } else if (data.sessionUpdate === 'plan') label = 'Plan mis à jour';
      else label = null;
    } else if (event.event === 'validation_completed' && event.command) {
      label = `${event.exit_code === 0 ? '✓' : '✕'} ${[].concat(event.command).join(' ')}`;
    }
    if (label) entries.push({ at: event.at, label });
  }
  return entries;
}

export function TicketDetail({ ticket, run, diff, act, busy, executionMode = 'local' }: {
  ticket: Ticket; run: any; diff: string; act: (action: string, message?: string) => void; busy: boolean;
  executionMode?: string;
}) {
  const [correction, setCorrection] = useState('');
  const [tab, setTab] = useState('ticket');
  useEffect(() => { setTab('ticket'); setCorrection(''); }, [ticket.id]);
  const active = ['running', 'queued', 'retrying'].includes(ticket.status);
  const canApprove = ['detected', 'stale', 'ignored', 'failed', 'interrupted', 'reviewed'].includes(ticket.status);
  const freshRun = run && ((run.execution_mode || 'podman') !== executionMode || run.workspace_removed);
  return <section className="detail" aria-label="Détail du ticket">
    <div className="detail-top"><span className="mono">{ticket.issue.identifier}</span>
      <span className={`status ${ticket.status}`}>{statusLabel[ticket.status] || ticket.status}</span></div>
    <h2>{ticket.issue.title}</h2>
    <div className="metadata"><span>{ticket.source_id}</span><span>{ticket.issue.state}</span>
      {ticket.issue.priority && <span>Priorité {ticket.issue.priority}</span>}</div>
    <div className="external-links"><ExternalLink url={ticket.issue.url}>Ouvrir le ticket</ExternalLink>
      <ExternalLink url={ticket.issue.board_url}>Ouvrir le board</ExternalLink></div>
    {executionMode === 'local' && <p className="notice">Mode local : l’agent agit sur votre machine.
      Accepter la tâche autorise ses demandes ponctuelles de permission.</p>}
    {!ticket.eligible && <p className="notice">{ticket.routing_conflict ?
      'Ce ticket est associé à plusieurs dépôts ou workflows incompatibles.' :
      'Ce ticket ne remplit pas les conditions de lancement du workflow.'}</p>}
    <div className="tabs" role="tablist" aria-label="Contenu du ticket">
      {['ticket', 'résultat', 'diff', 'activité'].map(value => <button key={value} role="tab"
        aria-selected={tab === value} onClick={() => setTab(value)}>{value}</button>)}
    </div>
    <div className="detail-content" role="tabpanel">
      {tab === 'ticket' && <><h3>Demande</h3><p className="description">{ticket.issue.description || 'Aucune description.'}</p>
        <div className="labels">{ticket.issue.labels.map(label => <span key={label}>{label}</span>)}</div></>}
      {tab === 'résultat' && <><h3>Compte rendu de l’agent</h3><p className="description">
        {run?.final_message || 'Le compte rendu apparaîtra après l’exécution.'}</p>
        {run && <p className="muted">Mode : {run.execution_mode || 'podman'}</p>}
        {(run?.workspace?.branch || run?.artifacts?.branch) && <p className="mono">Branche : {run.workspace?.branch || run.artifacts.branch}</p>}
        {run?.workspace?.path && <p className="mono">Worktree : {run.workspace.path}</p>}
        {run?.workspace_removed && <p className="muted">Worktree nettoyé ; branche et exports conservés.</p>}
        {run?.validations?.map((check: any, i: number) => <div key={i} className="validation">
          <strong>{check.exit_code === 0 ? '✓' : '✕'} {check.command.join(' ')}</strong><pre>{check.output}</pre></div>)}
        {run?.artifacts && <p className="muted">Un résultat disponible reste à vérifier par un humain.</p>}</>}
      {tab === 'diff' && <><h3>Changements proposés</h3><pre className="diff">{diff || 'Aucun diff disponible.'}</pre>
        {run?.artifacts && <div className="external-links">
          <a className="button secondary" href={`/api/v1/runs/${run.id}/artifacts/changes.patch`} download>Exporter le patch</a>
          <a className="button secondary" href={`/api/v1/runs/${run.id}/artifacts/changes.bundle`} download>Exporter les commits</a>
        </div>}</>}
      {tab === 'activité' && <><h3>Journal de l’exécution</h3>{!run && <p className="muted">Aucune exécution.</p>}
        <ol className="activity">{run && activityEntries(run.events).map((entry, i) => <li key={i}>
          <time>{new Date(entry.at).toLocaleTimeString('fr-FR')}</time>
          <span>{entry.label}</span></li>)}</ol></>}
    </div>
    {run?.error && <p className="error" role="alert">{run.error.message}</p>}
    <div className="actions">
      {canApprove && <><button className="primary" disabled={busy || !ticket.eligible}
        onClick={() => act(!freshRun && ['interrupted', 'failed'].includes(ticket.status) ? 'resume' : 'approve')}>
          {freshRun ? 'Nouveau lancement dans le mode actuel' : ['interrupted', 'failed'].includes(ticket.status) ? 'Reprendre' : 'Accepter et lancer'} <span>→</span></button>
        <button className="secondary" disabled={busy} onClick={() => act('ignore')}>Ignorer</button></>}
      {active && <button className="secondary" disabled={busy} onClick={() => act('cancel')}>Annuler l’exécution</button>}
      {ticket.status === 'awaiting_review' && <><button className="primary" disabled={busy} onClick={() => act('review')}>
        Valider localement ✓</button><label className="correction">Correction souhaitée
          <textarea value={correction} onChange={event => setCorrection(event.target.value)} placeholder="Précisez les changements attendus…" />
        </label><button className="secondary" disabled={busy || !correction.trim()} onClick={() => act(freshRun ? 'approve' : 'correct', correction)}>
          {freshRun ? 'Nouveau lancement avec correction' : 'Demander une correction'}</button></>}
    </div>
  </section>;
}

export function App() {
  const [view, setView] = useState('tickets');
  const [items, setItems] = useState<Ticket[]>([]);
  const [state, setState] = useState<any>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [run, setRun] = useState<any>(null);
  const [diff, setDiff] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState('all');
  const load = useCallback(async () => {
    try { const [tickets, snapshot] = await Promise.all([api<Ticket[]>('/issues'), api('/state')]);
      setItems(tickets); setState(snapshot); setSelected(previous => previous || tickets[0]?.id || null);
    } catch (e) { setError(String(e)); }
  }, []);
  useEffect(() => { void load(); const events = new EventSource('/api/v1/events');
    let timer: ReturnType<typeof setTimeout> | null = null;
    events.onmessage = () => { if (!timer) timer = setTimeout(() => { timer = null; void load(); }, 350); };
    return () => { events.close(); if (timer) clearTimeout(timer); }; }, [load]);
  const ticket = items.find(item => item.id === selected);
  useEffect(() => {
    let alive = true;
    if (!ticket?.run_id) { setRun(null); setDiff(''); return; }
    Promise.all([api(`/runs/${ticket.run_id}`), api<{ text: string }>(`/runs/${ticket.run_id}/diff`)])
      .then(([value, patch]) => { if (alive) { setRun(value); setDiff(patch.text); } }).catch(e => setError(String(e)));
    return () => { alive = false; };
  }, [ticket]);
  async function act(action: string, message = '') {
    if (!ticket) return;
    setBusy(true); setError('');
    try { await api(`/issues/${encodeURIComponent(ticket.id)}/decision`, 'POST', { action, message }); await load(); }
    catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  const review = items.filter(item => item.status === 'awaiting_review').length;
  const filtered = items.filter(item => (view !== 'runs' || item.run_id) &&
    (filter === 'all' || (filter === 'review' ? item.status === 'awaiting_review' : ['detected', 'stale'].includes(item.status))));
  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><span className="brand-mark">df</span><span>DARK<br />FACTORY</span></div>
      <p className="sidebar-caption">VOTRE ATELIER DE CODE</p><nav aria-label="Navigation principale">
        <button className={view === 'tickets' ? 'selected' : ''} onClick={() => setView('tickets')}>◫ <span>Mes tickets</span><b>{items.length}</b></button>
        <button className={view === 'runs' ? 'selected' : ''} onClick={() => setView('runs')}>▷ <span>Exécutions</span>
          <b>{state?.counts.running || 0}</b></button>
        <button className={view === 'settings' ? 'selected' : ''} onClick={() => setView('settings')}>⚙ <span>Configuration</span></button>
      </nav><div className="sidebar-bottom"><span className="connection-dot" />{state?.demo ? 'Démonstration locale' : 'Espace personnel'}
        <p>Vous décidez ce qui démarre.</p></div></aside>
    <main className="workspace">
      {state?.demo && <div className="demo-banner">DÉMONSTRATION · Tickets simulés et agent déterministe · Aucun board ni modèle distant</div>}
      <header className="page-header"><div><p className="eyebrow">DU TICKET AU CHANGEMENT REVU</p>
        <h1>{view === 'settings' ? 'Votre environnement' : view === 'runs' ? 'Suivre le travail' : 'Le prochain changement commence ici.'}</h1>
        <p className="muted">{view === 'settings' ? 'Connectez vos boards, choisissez vos agents et votre mode d’exécution.' :
          'Examinez vos tickets. Lancez ceux qui sont prêts. Gardez la main sur le résultat.'}</p></div>
        {view !== 'settings' && <button className="secondary" onClick={async () => { try {
          await api('/refresh', 'POST'); await load(); } catch (e) { setError(String(e)); } }}>↻ Actualiser</button>}</header>
      {error && <div className="error global-error" role="alert">{error}<button onClick={() => setError('')}>Fermer</button></div>}
      {state?.sources.filter((source: any) => source.error).map((source: any) => <p className="notice" key={source.id}>
        {source.id} : {source.error.message}</p>)}
      {state?.last_error && <p className="notice">{state.last_error.message}</p>}
      {view === 'settings' ? <Configuration onSaved={load} /> : <>
        <section className="overview" aria-label="Résumé"><div><span className="overview-number">{items.filter(x => ['detected', 'stale'].includes(x.status)).length}</span>
          <span>tickets à examiner</span></div><div><span className="overview-number">{state?.counts.running || 0}</span><span>en cours</span></div>
          <div><span className="overview-number">{review}</span><span>résultats à revoir</span></div>
          <span className="approval-note">✓ Accord humain avant chaque lancement</span></section>
        <div className="workbench"><section className="ticket-list" aria-label="Liste des tickets"><div className="list-header">
          <h2>{view === 'runs' ? 'Exécutions' : 'Mes tickets'}</h2><select aria-label="Filtrer les tickets" value={filter}
            onChange={event => setFilter(event.target.value)}><option value="all">Tous</option><option value="new">À examiner</option>
            <option value="review">À revoir</option></select></div>
          {filtered.map(item => <button key={item.id} className={`ticket-row ${selected === item.id ? 'chosen' : ''}`}
            onClick={() => setSelected(item.id)}><div className="ticket-row-top"><span className="mono">{item.issue.identifier}</span>
              <span className={`status ${item.status}`}>{statusLabel[item.status] || item.status}</span></div>
            <h3>{item.issue.title}</h3><div className="ticket-row-bottom"><span>{item.source_id}</span><span>{item.issue.state}</span></div></button>)}
          {!filtered.length && <div className="empty"><h3>{items.length ? 'Aucun ticket dans cette vue' : 'Votre atelier est prêt'}</h3>
            <p>{items.length ? 'Choisissez un autre filtre.' : 'Ajoutez une source dans Configuration ou lancez le mode démonstration.'}</p>
            {!items.length && <button className="secondary" onClick={() => setView('settings')}>Configurer une source</button>}</div>}</section>
          {ticket ? <TicketDetail ticket={ticket} run={run} diff={diff} act={act} busy={busy} executionMode={state?.execution_mode} /> :
            <section className="detail empty"><p className="eyebrow">CHAQUE CHANGEMENT RESTE VOTRE CHOIX</p>
              <h2>Un ticket. Une branche dédiée.<br />Un résultat à examiner.</h2><p>Sélectionnez un ticket pour lire la demande et décider de son lancement.</p></section>}
        </div></>}
    </main></div>;
}

export function Configuration({ onSaved }: { onSaved: () => void }) {
  const [settings, setSettings] = useState<any>(null);
  const [text, setText] = useState('');
  const [message, setMessage] = useState('');
  const [secretName, setSecretName] = useState('');
  const [secretValue, setSecretValue] = useState('');
  const [doctor, setDoctor] = useState<any>(null);
  let edited: any = null;
  try { edited = JSON.parse(text); } catch { /* Keep invalid JSON editable. */ }
  useEffect(() => { api('/settings').then(value => { setSettings(value); setText(JSON.stringify(value, null, 2)); }); }, []);
  async function save() {
    try { const value = await api('/settings', 'PUT', JSON.parse(text)); setSettings(value); setText(JSON.stringify(value, null, 2)); setDoctor(null);
      setMessage('Configuration enregistrée.'); onSaved(); } catch (e) { setMessage(String(e)); }
  }
  return <section className="configuration"><div><h2>Sources et profils d’agents</h2>
    <p className="muted">Associez chaque fichier WORKFLOW.md à un dépôt local. Les secrets utilisent uniquement des références.</p>
    <label>Mode d’exécution<select value={edited?.execution_mode || 'local'} disabled={!edited} onChange={e => {
      setText(JSON.stringify({ ...edited, execution_mode: e.target.value }, null, 2)); setDoctor(null);
    }}><option value="local">Local — worktrees Git</option><option value="podman">Isolé — Podman</option></select></label>
    {(edited?.execution_mode || 'local') === 'local' && <p className="notice">L’agent s’exécute sur votre machine dans un worktree par tâche.
      Les demandes ponctuelles de permission sont autorisées après acceptation du ticket.</p>}
    <label>Configuration de l’application<textarea className="config-editor" value={text} onChange={e => setText(e.target.value)} spellCheck={false} /></label>
    <button className="primary" onClick={save}>Enregistrer la configuration</button>
    {settings?.sources.map((source: any) => <div className="source-check" key={source.id}><span>{source.id}</span>
      <button className="secondary" onClick={async () => { try { const result = await api(`/connections/${source.id}/boards`);
        setMessage(`${result.user.name || result.user.id} · ${result.boards.map((board: any) => `${board.name} (${board.id})`).join(', ')}`);
      } catch (e) { setMessage(String(e)); } }}>Vérifier la connexion et les boards</button></div>)}</div>
    <hr /><div><h2>Coffre de secrets</h2><p className="muted">Les valeurs sont enregistrées dans le coffre système et ne sont jamais relues par l’interface.</p>
      <div className="secret-fields"><label>Nom<input value={secretName} onChange={e => setSecretName(e.target.value)} placeholder="gitlab-personal" /></label>
      <label>Valeur<input type="password" autoComplete="off" value={secretValue} onChange={e => setSecretValue(e.target.value)} /></label></div>
      <button className="secondary" disabled={!secretName || !secretValue} onClick={async () => { try {
        await api('/secrets', 'POST', { name: secretName, value: secretValue }); setSecretValue('');
        setMessage(`Secret enregistré. Référence : keyring:${secretName}`); } catch (e) { setMessage(String(e)); } }}>Enregistrer le secret</button></div>
    <hr /><div><h2>Environnement d’exécution</h2><p className="muted">Diagnostic du mode enregistré : {settings?.execution_mode || 'local'}.</p>
      <button className="secondary" disabled={text !== JSON.stringify(settings, null, 2)} onClick={async () => { try { setDoctor(await api('/doctor', 'POST')); }
        catch (e) { setMessage(String(e)); } }}>Lancer le diagnostic</button>
      {doctor && <pre className={doctor.ready ? 'diagnostic' : 'error'}>{JSON.stringify(doctor, null, 2)}</pre>}
      {settings?.execution_mode === 'podman' ? <p className="muted">WSL 2 et Podman rootless sur Windows ; Podman rootless sous Linux.
        Préparation Windows : scripts/bootstrap-wsl.ps1. Images : scripts/build-images.sh.</p> :
        <p className="muted">Git et les commandes ACP des profils doivent être installés localement. Les hooks nécessitent Git Bash sous Windows, ou Bash sous Linux.</p>}</div>
    {message && <p role="status" className="notice">{message}</p>}
  </section>;
}
