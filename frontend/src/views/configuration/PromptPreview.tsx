import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { Settings, Ticket } from '../../types/factory';
import { message, secondaryButton } from './shared';

interface Preview {
  workflow?: string;
  step?: string;
  profile: string;
  parts: Partial<Record<'source' | 'profile' | 'step', string>>;
  deferred?: boolean;
}

interface Props {
  draft: Settings;
  tickets: Ticket[];
  sourceIds: string[];
  profileId?: string;
}

export function PromptPreview({ draft, tickets, sourceIds, profileId }: Props) {
  const [open, setOpen] = useState(false);
  const [selectedSource, setSource] = useState('');
  const [issueId, setIssue] = useState('');
  const [selection, setSelection] = useState('');
  const [result, setResult] = useState<Preview[] | null>(null);
  const [error, setError] = useState('');
  const source = sourceIds.includes(selectedSource) ? selectedSource : sourceIds[0];
  const options = tickets.filter(t => t.source_id === source && !t.assignment);
  const issue = options.find(t => t.id === issueId)?.id;
  const stepKey = (p: Preview) => p.workflow + ' · ' + p.step;
  const current = result?.find(p => stepKey(p) === selection) ?? result?.[0];

  useEffect(() => {
    if (!open || !source) return;
    let active = true;
    setError('');
    setResult(null);
    const timer = setTimeout(() => {
      api<Preview[]>('/prompt-preview', 'POST', {
        source_id: source, issue_id: issue, profile_id: profileId,
        draft: { profiles: draft.profiles, skills: draft.skills, workflows_yaml: profileId ? '' : draft.workflows_yaml },
      })
        .then(data => { if (active) setResult(data); })
        .catch(e => { if (active) setError(message(e)); });
    }, 200);
    return () => { active = false; clearTimeout(timer); };
  }, [open, source, issue, profileId, draft]);

  const labels = { source: 'Source · ' + source, profile: 'Profil · ' + current?.profile, step: 'Étape · ' + current?.step };
  const selectClass = 'block max-w-full rounded border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xs';
  return (
    <div className="min-w-0 font-body text-body-sm">
      <button type="button" className={secondaryButton} aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Masquer la prévisualisation' : 'Prévisualiser le prompt final'}
      </button>
      {open && <div className="mt-gutter-sm flex flex-col gap-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low p-gutter-md">
        {!source ? <p>Enregistrez une source pour prévisualiser le prompt.</p> : <>
          <div className="flex flex-wrap gap-gutter-md">
            <label className="min-w-0">Source
              <select className={selectClass} value={source} onChange={e => { setSource(e.target.value); setIssue(''); }}>
                {sourceIds.map(id => <option key={id}>{id}</option>)}
              </select>
            </label>
            <label className="min-w-0">Ticket
              <select className={selectClass} value={issue ?? ''} onChange={e => setIssue(e.target.value)}>
                <option value="">Sans ticket · Conserver les variables</option>
                {options.map(t => <option key={t.id} value={t.id}>{t.issue.identifier} · {t.issue.title}</option>)}
              </select>
            </label>
            {current?.workflow && <label className="min-w-0">Workflow et étape
              <select className={selectClass} value={stepKey(current)} onChange={e => setSelection(e.target.value)}>
                {result?.map(p => <option key={stepKey(p)}>{stepKey(p)}</option>)}
              </select>
            </label>}
          </div>
          {error ? <p role="alert" className="text-status-error-fg">{error}</p>
            : !result ? <p role="status">Préparation de l’aperçu…</p>
            : !current ? <p>Ajoutez une étape ACP pour prévisualiser son prompt.</p>
            : <>
              <p>Premier envoi avec les réglages en cours. Aucun agent ne sera lancé.</p>
              {issue && current.deferred && <p>L’étape dépend de données disponibles à l’exécution. Son texte conserve ses variables.</p>}
              {Object.entries(current.parts).map(([key, text]) => (
                <div key={key} className="min-w-0 border-l-2 border-light-primary pl-gutter-sm">
                  <strong className="text-light-primary">{labels[key as keyof typeof labels]}</strong>
                  <pre className="mt-gutter-xs max-h-80 overflow-auto whitespace-pre-wrap break-words font-mono text-mono-xs">{text}</pre>
                </div>
              ))}
            </>}
        </>}
      </div>}
    </div>
  );
}
