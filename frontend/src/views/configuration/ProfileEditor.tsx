import { useState } from 'react';
import { technicalInput } from '../../components/AddSourceForm';
import type { AgentProfile, Settings, Ticket } from '../../types/factory';
import { PromptHelp } from './PromptHelp';
import { PromptPreview } from './PromptPreview';
import { useSourcePrompts } from './SourcePrompt';
import { FeedbackLine, secondaryButton } from './shared';

interface Props {
  settings: Settings | null;
  draft: Settings | null;
  tickets: Ticket[];
  refreshing?: boolean;
  canEdit: boolean;
  profileId?: string;
  onProfileSelect?: (id: string) => void;
  onEdit: (value: Settings) => void;
  onPromptChange: (id: string, prompt: string) => void;
}

function promptMode(profile: AgentProfile) {
  if (!profile.prompt?.trim()) return 'Source seule';
  return profile.inherit_prompt ? 'Source + profil' : 'Profil seul';
}

export function ProfileEditor({ settings, draft, tickets, refreshing, canEdit, profileId, onProfileSelect, onEdit, onPromptChange }: Props) {
  const { prompts, error } = useSourcePrompts(settings, refreshing);
  const [selection, setSelection] = useState('');
  if (!settings) return <p role="status">Chargement des profils…</p>;
  const profiles = settings.profiles;
  if (!profiles.length) return <p className="text-body-md">Aucun profil configuré.</p>;
  const drafts = Array.isArray(draft?.profiles) ? draft.profiles : [];
  const saved = profiles.find(p => p.id === (profileId || selection))
    ?? profiles.find(p => p.id === (settings.sources[0]?.profile || 'dcode')) ?? profiles[0];
  const pending = drafts.find(p => p?.id === saved.id);
  const profile = pending ?? saved;
  const disabled = !canEdit || !pending;
  const custom = Boolean(profile.prompt?.trim());
  const sources = settings.sources.filter(s => (s.profile || 'dcode') === profile.id
    || s.auto_launch_rules?.some(rule => rule.profile === profile.id)).map(s => s.id);
  const skills = Object.keys(draft?.skills ?? {});
  const patch = (change: Partial<AgentProfile>) => {
    if (draft) onEdit({ ...draft, profiles: drafts.map(p => p?.id === profile.id ? { ...p, ...change } : p) });
  };
  return (
    <section aria-label="Profils d’agents" className="@container min-w-0 overflow-hidden rounded-lg border border-light-outline-variant bg-light-surface-container-lowest">
      <div className="grid @2xl:grid-cols-[13rem_minmax(0,1fr)]">
        <div className="min-w-0 bg-light-surface-container-low border-b @2xl:border-b-0 @2xl:border-r border-light-outline-variant">
          <div className="flex items-center justify-between px-4 pt-4 pb-2">
            <h2 className="font-headline text-headline-md">Profils</h2>
            <span className="text-body-sm text-light-on-surface-variant">{profiles.length}</span>
          </div>
          <ul aria-label="Profils d'agents" className="grid grid-cols-2 @md:grid-cols-3 @2xl:grid-cols-1 gap-1 max-h-56 @2xl:max-h-[38rem] overflow-auto px-2 pb-2">
            {profiles.map(item => {
              const next = drafts.find(p => p?.id === item.id) ?? item;
              const selected = item.id === profile.id;
              const modified = JSON.stringify(next) !== JSON.stringify(item);
              return <li key={item.id} className="min-w-0">
                <button type="button" aria-pressed={selected} aria-label={modified ? item.id + ' · Modifié' : item.id} title={item.command.join(' ')}
                  onClick={() => (onProfileSelect ?? setSelection)(item.id)}
                  className={`w-full rounded-md text-left px-3 py-2.5 transition-colors ${selected
                    ? 'bg-light-secondary-container text-light-on-secondary-container'
                    : 'hover:bg-light-surface-container-high'}`}>
                  <span className="flex items-center gap-2 font-title text-title-md">
                    <span className="truncate">{item.id}</span>
                    {modified && <span aria-hidden="true" className="size-2 rounded-full bg-light-primary" />}
                  </span>
                  <span className="block truncate text-body-sm opacity-80">{promptMode(next)}</span>
                </button>
              </li>;
            })}
          </ul>
        </div>
        <div key={profile.id} className="min-w-0 p-4 @2xl:p-5 flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <h3 className="font-headline text-headline-lg break-all">{profile.id}</h3>
              <code className="block mt-1 font-mono text-mono-sm text-light-on-surface-variant break-all">{saved.command.join(' ')}</code>
            </div>
            <div className="text-body-sm text-light-on-surface-variant break-words">
              {sources.length ? <>Sources liées · <strong>{sources.join(', ')}</strong></> : 'Aucune source liée directement'}
            </div>
          </div>
          <div className="flex flex-col gap-2">
            <label htmlFor="agent-prompt" className="font-title text-title-md">Prompt du profil {profile.id}</label>
            <textarea id="agent-prompt" {...technicalInput} rows={8}
              className="w-full min-h-28 resize-y rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-3 font-mono text-mono-md leading-5 focus:border-light-primary focus:outline-light-primary"
              value={profile.prompt ?? ''} disabled={disabled}
              placeholder="Laissez vide pour utiliser les instructions de la source du ticket."
              onChange={e => onPromptChange(profile.id, e.target.value)} />
            {custom ? <div>
              <label className="flex items-center gap-2 font-body text-body-md">
                <input type="checkbox" className="size-4 accent-light-primary" checked={Boolean(profile.inherit_prompt)}
                  disabled={disabled} onChange={e => patch({ inherit_prompt: e.target.checked })} />
                Inclure les instructions de la source
              </label>
              <p className="mt-1 ml-6 text-body-sm text-light-on-surface-variant">
                Prompt personnalisé · {profile.inherit_prompt ? 'La source précède les consignes du profil.' : 'Ce texte remplace les consignes de la source.'}
              </p>
            </div> : sources.map(id => (
              <details key={id} className="text-body-md">
                <summary className="cursor-pointer text-light-primary">Voir le prompt par défaut de {id}</summary>
                {prompts && Object.hasOwn(prompts, id) ? <>
                  <pre className="my-2 max-h-60 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded bg-light-surface-container-low p-3 font-mono text-mono-sm leading-5">{prompts[id]}</pre>
                  <button type="button" className={secondaryButton} disabled={disabled}
                    onClick={() => onPromptChange(profile.id, prompts[id])}>Personnaliser à partir de ce texte</button>
                </> : <p>{prompts || error ? 'Aperçu indisponible. Vérifiez le fichier de la source.' : 'Chargement…'}</p>}
              </details>
            ))}
            {error && <FeedbackLine feedback={{ type: 'error', message: error }} />}
          </div>
          {draft && pending && <PromptPreview draft={draft} tickets={tickets} profileId={profile.id}
            sourceIds={[...new Set([...sources, ...settings.sources.map(s => s.id)])]} />}
          {skills.length > 0 && <fieldset className="min-w-0">
            <legend className="font-title text-title-md">Skills du profil</legend>
            <div className="mt-2 flex flex-wrap gap-3">
              {skills.map(id => <label key={id} className="flex items-center gap-2 text-body-md">
                <input type="checkbox" aria-label={`Skill ${id} · ${profile.id}`} className="accent-light-primary"
                  checked={profile.skills?.includes(id) ?? false} disabled={disabled}
                  onChange={e => patch({ skills: e.target.checked ? [...(profile.skills ?? []), id] : profile.skills?.filter(key => key !== id) })} />
                {id}
              </label>)}
            </div>
          </fieldset>}
          <PromptHelp />
        </div>
      </div>
    </section>
  );
}
