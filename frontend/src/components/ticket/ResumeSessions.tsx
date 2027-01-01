import { Icon } from '../Icon';
import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { AcpSession } from '../../types/factory';
import { statusLabel } from '../../utils/formatters';
import { secondaryButton } from './buttons';

const sessionKey = (s: AcpSession) => s.step_id ? `${s.run_id}/${s.step_id}` : s.run_id;

export function ResumeSessions({ issueId, version }: { issueId: string; version: string }) {
  const [expanded, setExpanded] = useState(false);
  const [sessions, setSessions] = useState<AcpSession[]>([]);
  const [selected, setSelected] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState('');
  const [command, setCommand] = useState('');
  useEffect(() => {
    let alive = true;
    setSessions([]);
    setSelected('');
    setFeedback('');
    setError('');
    setCommand('');
    api<AcpSession[]>(`/issues/${encodeURIComponent(issueId)}/sessions`)
      .then(items => {
        if (!alive || !Array.isArray(items)) return;
        setSessions(items);
        if (items.length) setSelected(sessionKey(items.find(s => !s.unavailable) || items[0]));
      })
      .catch(e => alive && setError(e.message));
    return () => { alive = false; };
  }, [issueId, version]);
  const session = sessions.find(s => sessionKey(s) === selected);
  async function perform(target: AcpSession['targets'][number]) {
    if (!session) return;
    setBusy(true);
    setError('');
    setFeedback('');
    setCommand('');
    try {
      const result = await api<{ session_id: string; title?: string; date?: string; command?: string; instructions?: string }>(
        `/runs/${session.run_id}/resume-session`, 'POST', { target, step_id: session.step_id });
      if (target === 'zed' || target === 'zed_terminal' || target === 'vscode') {
        setFeedback([result.title, result.session_id, result.date, result.instructions].filter(Boolean).join(' · '));
      } else {
        const text = result.command || result.session_id;
        setCommand(text);
        await navigator.clipboard.writeText(text);
        setFeedback(target === 'acp_id' ? 'Identifiant ACP copié.' : 'Commande Claude Code copiée.');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Reprise indisponible.');
    } finally { setBusy(false); }
  }
  if (!session) return error ? <p role="alert">{error}</p> : null;
  return (
    <section aria-label="Reprendre la session ACP" className="font-body text-body-sm">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded(open => !open)}
        className="flex items-center gap-gutter-xs font-label text-label-lg text-light-primary hover:underline"
      >
        <Icon name="chevron_down" className={expanded ? 'rotate-180' : ''} />
        Reprendre la session ACP
      </button>
      {expanded && <div className="flex flex-col gap-gutter-sm mt-gutter-sm">
        <label>Exécution · Agent · Résultat
          <select aria-label="Session ACP" className="block max-w-full mt-gutter-xs rounded border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xs"
            value={selected} disabled={busy} onChange={e => { setSelected(e.target.value); setFeedback(''); setError(''); setCommand(''); }}>
            {sessions.map(s => <option key={sessionKey(s)} value={sessionKey(s)}>
              {new Date(s.date).toLocaleString('fr-FR')} · {s.step_id && s.step_id + ' · '}{s.agent?.title || s.agent?.name || s.profile_id || 'Agent inconnu'} · {statusLabel[s.status] || s.status}
            </option>)}
          </select>
        </label>
        <p className="font-mono text-mono-xs break-all">{session.session_id}</p>
        {session.unavailable && <p>{session.unavailable}</p>}
        <div className="flex flex-wrap gap-gutter-sm">
          {session.targets.includes('zed_terminal') && <button className={secondaryButton} disabled={busy} onClick={() => void perform('zed_terminal')}>Zed + terminal de reprise</button>}
          {session.targets.includes('vscode') && <button className={secondaryButton} disabled={busy} onClick={() => void perform('vscode')}>Reprendre dans VS Code</button>}
          {session.targets.includes('zed') && <button className={secondaryButton} disabled={busy} onClick={() => void perform('zed')}>Reprendre dans Zed</button>}
          {session.targets.includes('claude_code') && <button className={secondaryButton} disabled={busy} onClick={() => void perform('claude_code')}>Copier la commande Claude Code</button>}
          <button className={secondaryButton} disabled={busy} onClick={() => void perform('acp_id')}>Copier l’identifiant ACP</button>
        </div>
        {command && <pre className="whitespace-pre-wrap break-all select-text">{command}</pre>}
        {feedback && <p role="status">{feedback}</p>}
      </div>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
