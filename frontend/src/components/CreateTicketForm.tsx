import { useEffect, useRef, useState, type ReactNode } from 'react';
import { api } from '../api';
import type { CreatedTicket, FactoryState } from '../types/factory';
import { KIND_LABELS } from '../utils/ticketSources';
import { Icon } from './Icon';

type SourceState = FactoryState['sources'][number];

const inputClass =
  'w-full rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-sm font-body text-body-md text-light-on-surface focus:border-light-primary focus:outline-none';

const labelList = (value: string) =>
  value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);

/** Sources whose tracker accepts new tickets and that are currently connected. */
export function creatableSources(state: FactoryState | null) {
  return (state?.sources || []).filter((source) => source.can_create && !source.error);
}

function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-gutter-xs">
      <label htmlFor={id} className="font-label text-label-md text-light-on-surface">
        {label}
      </label>
      {children}
      {hint && <span className="font-body text-body-sm text-light-on-surface-variant">{hint}</span>}
    </div>
  );
}

/** "+ Nouveau ticket": writes on the tracker only when the operator submits. */
export function CreateTicketForm({
  sources,
  onCreated,
  onClose,
}: {
  sources: SourceState[];
  onCreated: (result: CreatedTicket) => void;
  onClose: () => void;
}) {
  const [sourceId, setSourceId] = useState(sources[0]?.id || '');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [labels, setLabels] = useState('');
  const [launch, setLaunch] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const titleRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    titleRef.current?.focus();
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && !busy && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);

  const source = sources.find((item) => item.id === sourceId);
  const autoLabels = [...new Set([
    ...(source?.auto_launch_rules ?? []).map(rule => rule.tag),
    ...(source?.auto_approve_labels ?? []),
  ])];
  const labelsHint = autoLabels.length
    ? `Optionnel, séparés par des virgules. Le label lançable de la source est ajouté s'il manque. Démarrage automatique actif pour : ${autoLabels.join(', ')}.`
    : "Optionnel, séparés par des virgules. Le label lançable de la source est ajouté s'il manque.";
  const ready = Boolean(source && title.trim()) && !busy;

  const submit = async () => {
    setBusy(true);
    setError('');
    try {
      const result = await api<CreatedTicket>(`/sources/${encodeURIComponent(sourceId)}/issues`, 'POST', {
        title: title.trim(),
        description,
        labels: labelList(labels),
        launch,
      });
      onCreated(result);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex items-end sm:items-center justify-center sm:p-gutter-lg">
      <div className="fixed inset-0 bg-black/30" aria-hidden="true" onClick={() => !busy && onClose()} />
      <form
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-ticket-title"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) void submit();
        }}
        className="relative w-full sm:max-w-xl max-h-[100dvh] overflow-y-auto rounded-t-md sm:rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-lg flex flex-col gap-gutter-lg shadow-sm"
      >
        <div className="flex items-center justify-between gap-gutter-md">
          <h2 id="new-ticket-title" className="font-headline text-headline-md text-light-on-surface">
            Nouveau ticket
          </h2>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Fermer" className="p-1 rounded hover:bg-light-surface-container-low">
            <Icon name="close" size={18} />
          </button>
        </div>

        {sources.length === 0 ? (
          <p className="font-body text-body-sm text-light-on-surface-variant">
            Aucune source connectée ne permet de créer des tickets. Ajoutez une source GitHub, GitLab ou Azure DevOps dans Configuration.
          </p>
        ) : (
          <>
            <Field id="new-ticket-source" label="Source" hint={source?.remote ? `Créé dans ${source.remote}, assigné à vous.` : 'Assigné à vous.'}>
              <select id="new-ticket-source" value={sourceId} onChange={(e) => setSourceId(e.target.value)} className={inputClass}>
                {sources.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.id} {item.kind ? `(${KIND_LABELS[item.kind] || item.kind})` : ''}
                  </option>
                ))}
              </select>
            </Field>
            <Field id="new-ticket-name" label="Titre">
              <input id="new-ticket-name" ref={titleRef} value={title} maxLength={255} onChange={(e) => setTitle(e.target.value)} className={inputClass} />
            </Field>
            <Field id="new-ticket-description" label="Description" hint="Markdown. C'est la consigne que recevra l'agent.">
              <textarea
                id="new-ticket-description"
                value={description}
                rows={8}
                maxLength={60000}
                onChange={(e) => setDescription(e.target.value)}
                className={`${inputClass} font-mono text-mono-sm resize-y`}
              />
            </Field>
            <Field
              id="new-ticket-labels"
              label="Labels"
              hint={labelsHint}
            >
              <input
                id="new-ticket-labels"
                value={labels}
                autoCapitalize="off"
                autoCorrect="off"
                spellCheck={false}
                onChange={(e) => setLabels(e.target.value)}
                className={inputClass}
              />
            </Field>
            <label className="flex items-start gap-gutter-sm font-body text-body-md text-light-on-surface">
              <input type="checkbox" checked={launch} onChange={(e) => setLaunch(e.target.checked)} className="mt-1" />
              <span>
                Lancer directement
                <span className="block font-body text-body-sm text-light-on-surface-variant">
                  Cocher vaut accord pour ce ticket : l'agent démarre dès sa création.
                </span>
              </span>
            </label>
          </>
        )}

        {error && (
          <div role="alert" className="px-gutter-md py-gutter-sm rounded flex items-center gap-gutter-sm bg-status-error-bg text-status-error-fg font-body text-body-sm break-words">
            <Icon name="error" size={16} />
            <span className="min-w-0">{error}</span>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-end gap-gutter-sm">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg hover:bg-light-surface-container-low"
          >
            Annuler
          </button>
          <button
            type="submit"
            disabled={!ready}
            className="inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-45"
          >
            {busy ? 'Création...' : launch ? 'Créer et lancer' : 'Créer le ticket'}
          </button>
        </div>
      </form>
    </div>
  );
}
