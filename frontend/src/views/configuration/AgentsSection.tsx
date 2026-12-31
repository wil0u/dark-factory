import { ProfileEditor } from './ProfileEditor';
import { useEffect, useState } from 'react';
import { api } from '../../api';
import { inputClass, technicalInput } from '../../components/AddSourceForm';
import { Icon } from '../../components/Icon';
import { AuthenticationHelp } from '../../components/AgentError';
import type { AgentAuthentication, ExecutionMode, Settings, Ticket } from '../../types/factory';
import { FeedbackLine, ModeCard, Section, message, secondaryButton } from './shared';

interface DoctorResult {
  ready: boolean;
  execution_mode?: string;
  authentication_verified?: boolean;
  checks?: { name: string; ready: boolean; command?: string[]; optional?: boolean; kind?: string; detail?: string; message?: string; authentication?: AgentAuthentication }[];
  error?: { message: string };
  [key: string]: unknown;
}

const optionalHint = (item: { kind?: string; detail?: string }) =>
  item.kind !== 'mcp'
    ? ' (profil non utilisé par une source)'
    : item.detail === 'agent_ignores_mcp'
      ? " (l'agent ne transmet pas les serveurs MCP)"
      : ' (introuvable : écarté des sessions)';

interface AgentsSectionProps {
  tickets?: Ticket[];
  refreshing?: boolean;
  profileId?: string;
  onProfileSelect?: (id: string) => void;
  settings: Settings | null;
  draft: Settings | null;
  /** The mode chosen in the pending draft, saved with the rest of the configuration. */
  draftMode: string;
  canEdit: boolean;
  dirty: boolean;
  onModeSelect: (mode: ExecutionMode) => void;
  onEdit: (value: Settings) => void;
  onPromptChange: (profileId: string, prompt: string) => void;
}

export function AgentsSection({ profileId, onProfileSelect, refreshing, tickets = [], settings, draft, draftMode, canEdit, dirty, onModeSelect, onPromptChange, onEdit }: AgentsSectionProps) {
  const [skill, setSkill] = useState('');
  const [path, setPath] = useState('');
  const catalog = draft?.skills ?? {};
  const [doctor, setDoctor] = useState<DoctorResult | null>(null);
  const [doctorError, setDoctorError] = useState('');
  const [runningDoctor, setRunningDoctor] = useState(false);
  const draftProfiles = Array.isArray(draft?.profiles) ? draft.profiles : [];

  // A diagnostic describes the saved configuration only.
  useEffect(() => setDoctor(null), [settings]);

  const runDoctor = async () => {
    setRunningDoctor(true);
    setDoctorError('');
    try {
      setDoctor(await api<DoctorResult>('/doctor', 'POST'));
    } catch (e) {
      setDoctorError(message(e));
    } finally {
      setRunningDoctor(false);
    }
  };

  const usedBy = (profileId: string) =>
    (settings?.sources ?? []).filter((source) => (source.profile || 'dcode') === profileId).map((source) => source.id);

  const connectionChecked = (value: AgentAuthentication) => setDoctor((current) => {
    if (!current?.checks) return current;
    const checks = current.checks.map((item) => item.authentication?.profile_id === value.profile_id ? {
      ...item,
      ready: value.status === 'authenticated',
      optional: value.status === 'unknown' || (!!settings?.sources.length && !usedBy(value.profile_id).length),
      message: value.message,
      authentication: value,
    } : item);
    return {
      ...current,
      checks,
      ready: checks.every((item) => item.optional || item.ready),
      authentication_verified: checks.filter((item) => item.authentication && (
        !settings?.sources.length || usedBy(item.authentication.profile_id).length
      )).every((item) => item.ready),
    };
  });

  return (
    <>
      <ProfileEditor settings={settings} draft={draft} tickets={tickets} refreshing={refreshing}
        canEdit={canEdit} profileId={profileId} onProfileSelect={onProfileSelect}
        onPromptChange={onPromptChange} onEdit={onEdit} />

      <Section id="sec-mode" title="Exécution" description="Ce mode s’applique aux prochains lancements de tous les profils."
        aside={
          <button type="button" disabled={runningDoctor || dirty || !settings} onClick={runDoctor} className={`shrink-0 ${secondaryButton}`}>
            {runningDoctor ? 'Diagnostic en cours...' : 'Lancer le diagnostic'}
          </button>
        }
      >
        <div role="radiogroup" aria-labelledby="sec-mode" className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <ModeCard mode="local" current={draftMode} disabled={!canEdit} title="Local — worktrees Git"
            description="Un dossier Git dédié par tâche sur ce poste." onSelect={onModeSelect} />
          <ModeCard mode="podman" current={draftMode} disabled={!canEdit} title="Isolé — Podman"
            description="Un conteneur sans privilèges par tâche." onSelect={onModeSelect} />
        </div>
        {draftMode === 'local' && (
          <div className="flex items-start gap-2 text-light-on-surface-variant text-body-sm">
            <Icon name="warning" size={16} className="mt-0.5 text-status-attention-fg" />
            <p>En local, les demandes ponctuelles de permission sont accordées automatiquement après acceptation du ticket.</p>
          </div>
        )}
        {dirty && <p className="text-body-sm">Enregistrez la configuration avant de lancer le diagnostic.</p>}
        {doctorError && <FeedbackLine feedback={{ type: 'error', message: doctorError }} />}

        {doctor && (
          <div className="flex flex-col gap-gutter-sm">
            <FeedbackLine
              feedback={
                doctor.ready
                  ? { type: 'success', message: doctor.authentication_verified === false
                    ? 'Prérequis disponibles ; certaines connexions restent à vérifier.'
                    : 'Environnement prêt.' }
                  : { type: 'error', message: doctor.error?.message || 'Environnement incomplet : voir les vérifications ci-dessous.' }
              }
            />
            {doctor.checks ? (
              <ul className="divide-y divide-light-outline-variant border border-light-outline-variant rounded">
                {doctor.checks.map((item) => (
                  <li key={item.name} className="px-gutter-md py-gutter-sm flex flex-wrap items-center justify-between gap-gutter-md">
                    <span
                      className={`font-body text-body-md font-medium ${
                        item.ready ? 'text-status-success-fg' : item.optional ? 'text-light-on-surface-variant' : 'text-status-error-fg'
                      }`}
                    >
                      {item.ready ? '✓' : item.optional ? '–' : '✕'} {item.name}
                      {item.optional && !item.ready && !item.message && optionalHint(item)}
                    </span>
                    {item.message && !item.authentication && (
                      <span className="font-body text-body-sm text-light-on-surface-variant break-words">{item.message}</span>
                    )}
                    {item.authentication && (
                      <div className="w-full">
                        {item.authentication.status === 'authenticated' ? (
                          <span className="font-body text-body-sm">{item.message}</span>
                        ) : (
                          <AuthenticationHelp profileId={item.authentication.profile_id} initial={item.authentication} onChecked={connectionChecked} />
                        )}
                      </div>
                    )}
                    {item.command && (
                      <span className="font-mono text-mono-xs text-light-on-surface-variant break-all">{item.command.join(' ')}</span>
                    )}
                  </li>
                ))}
              </ul>
            ) : typeof doctor.message === 'string' ? (
              <p className="font-body text-body-sm text-light-on-surface-variant">{doctor.message}</p>
            ) : (
              <pre className="p-gutter-md rounded border border-light-outline-variant bg-light-surface-container-low font-mono text-mono-xs whitespace-pre-wrap break-all">
                {JSON.stringify(doctor, null, 2)}
              </pre>
            )}
          </div>
        )}

        <details className="text-body-sm text-light-on-surface-variant">
          <summary className="cursor-pointer text-light-primary">Prérequis du mode {draftMode === 'podman' ? 'Podman' : 'local'}</summary>
          <p className="mt-2">{draftMode === 'podman'
            ? 'Sous Windows, installez WSL 2 et Podman avec scripts/bootstrap-wsl.ps1. Sous Linux, utilisez Podman sans privilèges. Préparez les images avec scripts/build-images.sh.'
            : 'Installez Git et les commandes ACP des profils sur votre poste. Les hooks utilisent Git Bash sous Windows et Bash sous Linux.'}</p>
        </details>
      </Section>

      <details className="rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-5">
        <summary className="cursor-pointer font-headline text-headline-md">Skills locaux · {Object.keys(catalog).length}</summary>
        <div className="mt-3 flex flex-col gap-3 text-body-md">
          <p className="text-light-on-surface-variant">Ajoutez les dossiers contenant SKILL.md, puis sélectionnez les skills dans chaque profil.</p>
          {Object.entries(catalog).map(([id, directory]) => (
            <div className="flex items-center justify-between gap-2" key={id}>
              <code className="break-all">{id} · {directory}</code>
              <button disabled={!canEdit || !draft || draftProfiles.some(p => p.skills?.includes(id))} className={secondaryButton}
                onClick={() => draft && onEdit({ ...draft, skills: Object.fromEntries(Object.entries(catalog).filter(([key]) => key !== id)) })}>
                Retirer {id}
              </button>
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <input disabled={!canEdit} className={inputClass} aria-label="Identifiant du skill" placeholder="spec-plan" value={skill} onChange={e => setSkill(e.target.value)} />
            <input disabled={!canEdit} className={inputClass + ' flex-1 min-w-40'} {...technicalInput} aria-label="Dossier du skill" placeholder="Chemin absolu" value={path} onChange={e => setPath(e.target.value)} />
            <button className={secondaryButton} disabled={!canEdit || !/^[\w-]+$/.test(skill) || skill.startsWith('-') || skill in catalog || !path.trim()}
              onClick={() => {
                if (draft) onEdit({ ...draft, skills: { ...catalog, [skill]: path.trim() } });
                setSkill(''); setPath('');
              }}>Ajouter le skill</button>
          </div>
        </div>
      </details>
    </>
  );
}
