import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { AgentProfile, Settings } from '../../types/factory';
import { message } from './shared';

export function useSourcePrompts(settings: Settings | null, refreshing = false) {
  const [prompts, setPrompts] = useState<Record<string, string> | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (refreshing) return;
    if (!settings?.sources.length) {
      setPrompts({});
      setError('');
      return;
    }
    let active = true;
    setError('');
    setPrompts(null);
    api<Record<string, string>>('/workflow-prompts')
      .then(data => { if (active) setPrompts(data ?? {}); })
      .catch(e => { if (active) setError(message(e)); });
    return () => { active = false; };
  }, [settings, refreshing]);
  return { prompts, error };
}

export function SourcePrompt({ prompt, loading, profile, onOpen }: {
  prompt?: string;
  loading: boolean;
  profile?: AgentProfile;
  onOpen?: (id: string) => void;
}) {
  const [status, setStatus] = useState('');
  useEffect(() => setStatus(''), [prompt]);
  const copy = async () => {
    if (!prompt) return;
    try {
      await navigator.clipboard.writeText(prompt);
      setStatus('Copié');
    } catch {
      setStatus('Sélectionnez le texte pour le copier manuellement.');
    }
  };
  return (
    <div className="min-w-0 border-t border-light-outline-variant pt-gutter-md font-body text-body-md">
      <div className="flex flex-wrap items-center gap-gutter-sm">
        <h4 className="mr-auto font-title text-title-md">Prompt de la source</h4>
        {status && <span role="status" className="text-body-sm">{status}</span>}
        {prompt && <button type="button" onClick={copy} className="font-label text-label-lg text-light-primary hover:underline">Copier</button>}
      </div>
      {prompt ? (
        <pre tabIndex={0} className="my-gutter-sm max-h-60 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded bg-light-surface-container-low p-gutter-md font-mono text-mono-sm leading-5">{prompt}</pre>
      ) : <p className="my-gutter-sm text-light-on-surface-variant">{loading ? 'Chargement…' : 'Prompt indisponible. Vérifiez le fichier de la source.'}</p>}
      {profile && prompt && <div className="flex flex-wrap items-center justify-between gap-gutter-sm text-body-sm text-light-on-surface-variant">
        <span>En lancement direct, <strong>{profile.id}</strong> {!profile.prompt?.trim() ? 'utilise ce prompt.' :
          profile.inherit_prompt ? 'ajoute ses instructions après ce prompt.' : 'remplace ce prompt par ses propres instructions.'}</span>
        {onOpen && <button type="button" onClick={() => onOpen(profile.id)} className="font-label text-label-lg text-light-primary hover:underline">Voir le profil {profile.id} →</button>}
      </div>}
    </div>
  );
}
