import { useEffect, useState } from 'react';
import { api } from '../api';
import type { AgentModels } from '../types/factory';
import { Icon } from './Icon';

/** Models offered by the agent of a source: declared in its profile, or announced over ACP. */
export function useSourceModels(sourceId: string | undefined, profileId?: string) {
  const [value, setValue] = useState<AgentModels | null>(null);
  const [loading, setLoading] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    setValue(null);
    if (!sourceId && !profileId) return;
    let alive = true;
    setLoading(true);
    api<AgentModels>(`${profileId ? `/profiles/${encodeURIComponent(profileId)}` : `/sources/${encodeURIComponent(sourceId!)}`}/models${version ? '?refresh=true' : ''}`)
      .then((result) => alive && setValue(Array.isArray(result?.models) ? result : null))
      .catch(() => alive && setValue(null))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [sourceId, profileId, version]);

  return { value, loading, refresh: () => setVersion((v) => v + 1) };
}

/** Label of the empty choice: what the backend picks when no model is sent. */
export function defaultLabel(models: AgentModels, inherited?: string | null, inheritedFrom = 'l’exécution précédente') {
  if (inherited) return `Comme ${inheritedFrom} (${inherited})`;
  if (models.default_model) return `Par défaut du profil (${models.default_model})`;
  if (models.agent_default) return `Par défaut de l’agent (${models.agent_default})`;
  return 'Par défaut de l’agent';
}

export function ModelPicker({
  id,
  sourceId,
  profileId,
  value,
  onChange,
  inherited,
  inheritedFrom,
  label = 'Modèle',
  disabled,
}: {
  id: string;
  sourceId: string;
  profileId?: string;
  value: string;
  onChange: (model: string) => void;
  /** Model of the run a resume or a correction continues. */
  inherited?: string | null;
  /** What the inherited model comes from, for the empty choice's label. */
  inheritedFrom?: string;
  label?: string;
  disabled?: boolean;
}) {
  const { value: models, loading, refresh } = useSourceModels(sourceId, profileId);
  // An agent that cannot change models, or offers none we know of, gets no selector.
  if (!models || models.selection === 'none' || !models.models.length) return null;
  return (
    <div className="flex max-w-full min-w-0 items-center gap-gutter-xs">
      <label htmlFor={id} className="font-label text-label-sm text-light-on-surface-variant whitespace-nowrap">
        {label}
      </label>
      <select
        id={id}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="min-w-0 max-w-[16rem] rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-gutter-xs font-mono text-mono-xs text-light-on-surface focus:border-light-primary focus:outline-none disabled:opacity-60"
      >
        <option value="">{defaultLabel(models, inherited, inheritedFrom)}</option>
        {models.models.map((model) => (
          <option key={model.id} value={model.id}>
            {model.name === model.id ? model.id : `${model.name} (${model.id})`}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={refresh}
        disabled={loading}
        title="Redemander à l’agent la liste de ses modèles"
        aria-label="Actualiser la liste des modèles"
        className="inline-flex items-center justify-center p-gutter-xs rounded text-light-on-surface-variant hover:bg-light-surface-container disabled:opacity-45"
      >
        <Icon name="refresh" size={14} className={loading ? 'animate-spin' : ''} />
      </button>
    </div>
  );
}

export function WorkflowPicker({ workflows, value, onChange, disabled, label = 'Mode de lancement' }: {
  workflows?: string[];
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  label?: string;
}) {
  if (!workflows?.length) return null;
  return (
    <select aria-label={label} value={value} disabled={disabled}
      className="rounded border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xs"
      onChange={event => onChange(event.target.value)}>
      <option value="">Profil ACP de la source</option>
      {workflows.map(id => <option key={id} value={id}>Workflow · {id}</option>)}
    </select>
  );
}
