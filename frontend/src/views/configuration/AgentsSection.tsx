import { PromptHelp } from './PromptHelp';
import { useEffect, useState } from 'react';
import { api } from '../../api';
import { Field, inputClass, technicalInput } from '../../components/AddSourceForm';
import { Icon } from '../../components/Icon';
import { AuthenticationHelp } from '../../components/AgentError';
import type { AgentAuthentication, ExecutionMode, Settings } from '../../types/factory';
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

export function AgentsSection({ settings, draft, draftMode, canEdit, dirty, onModeSelect, onPromptChange, onEdit }: AgentsSectionProps) {
  const [skill, setSkill] = useState('');
  const [path, setPath] = useState('');
  const catalog = draft?.skills ?? {};
  const [doctor, setDoctor] = useState<DoctorResult | null>(null);
  const [doctorError, setDoctorError] = useState('');
  const [runningDoctor, setRunningDoctor] = useState(false);
  const [workflowPrompts, setWorkflowPrompts] = useState<Record<string, string>>({});
  const [promptError, setPromptError] = useState('');
  const draftProfiles = Array.isArray(draft?.profiles) ? draft.profiles : [];

  // A diagnostic describes the saved configuration only.
  useEffect(() => setDoctor(null), [settings]);

  useEffect(() => {
    if (!settings) return;
    let active = true;
    setPromptError('');
    setWorkflowPrompts({});
    api<Record<string, string>>('/workflow-prompts')
      .then((prompts) => { if (active) setWorkflowPrompts(prompts); })
      .catch((e) => { if (active) setPromptError(message(e)); });
    return () => { active = false; };
  }, [settings]);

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
      <Section id="sec-mode" title="Mode d'exécution" description="Où les agents travaillent. Le changement s'applique aux prochains lancements.">
        <div className="flex flex-col gap-gutter-sm">
          <div role="radiogroup" aria-labelledby="sec-mode" className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-md">
            <ModeCard
              mode="local"
              current={draftMode}
              disabled={!canEdit}
              title="Local — worktrees Git"
              description="L'agent travaille directement dans un worktree dédié sur votre poste."
              onSelect={onModeSelect}
            />
            <ModeCard
              mode="podman"
              current={draftMode}
              disabled={!canEdit}
              title="Isolé — Podman"
              description="Exécution confinée dans un conteneur sans racine."
              onSelect={onModeSelect}
            />
          </div>

          {draftMode === 'local' && (
            <div className="flex items-start gap-gutter-sm px-gutter-md py-gutter-sm rounded bg-status-attention-bg text-status-attention-fg">
              <Icon name="warning" className="mt-0.5" />
              <p className="font-body text-body-sm">
                L&apos;agent s&apos;exécute sur votre machine dans un worktree par tâche. Les demandes ponctuelles de permission
                sont autorisées après acceptation du ticket. Relisez toujours le diff avant validation.
              </p>
            </div>
          )}
        </div>
      </Section>

      <Section id="sec-skills" title="Skills locaux" description="Dossiers contenant SKILL.md. Vérifiez la découverte avec votre adaptateur Codex ACP ou Claude ACP.">
        {Object.entries(catalog).map(([id, directory]) => (
          <div className="flex items-center gap-gutter-sm" key={id}>
            <code className="break-all">{id} · {directory}</code>
            <button disabled={!canEdit || !draft || draftProfiles.some(p => p.skills?.includes(id))} className={secondaryButton}
              onClick={() => draft && onEdit({ ...draft, skills: Object.fromEntries(Object.entries(catalog).filter(([key]) => key !== id)) })}>
              Retirer {id}
            </button>
          </div>
        ))}
        <div className="flex flex-wrap gap-gutter-sm">
          <input disabled={!canEdit} className={inputClass} aria-label="Identifiant du skill" placeholder="spec-plan" value={skill} onChange={e => setSkill(e.target.value)} />
          <input disabled={!canEdit} className={inputClass} {...technicalInput} aria-label="Dossier du skill" placeholder="Chemin absolu" value={path} onChange={e => setPath(e.target.value)} />
          <button className={secondaryButton} disabled={!canEdit || !/^[\w-]+$/.test(skill) || skill.startsWith('-') || skill in catalog || !path.trim()}
            onClick={() => {
              if (draft) onEdit({ ...draft, skills: { ...catalog, [skill]: path.trim() } });
              setSkill(''); setPath('');
            }}>Ajouter le skill</button>
        </div>
      </Section>
      <Section
        id="sec-profiles"
        title="Profils d'agents"
        description="Le profil choisit l’agent. Pour un lancement direct, laissez son prompt vide pour suivre les consignes du projet dont vient le ticket."
      >
        <PromptHelp />
        {promptError && <FeedbackLine feedback={{ type: 'error', message: promptError }} />}
        {!settings?.profiles.length ? (
          <p className="font-body text-body-sm text-light-on-surface-variant">Aucun profil configuré.</p>
        ) : (
          <ul aria-label="Profils d'agents" className="divide-y divide-light-outline-variant border border-light-outline-variant rounded">
            {settings.profiles.map((profile) => {
              const sources = settings.sources.filter((source) =>
                (source.profile || 'dcode') === profile.id ||
                source.auto_launch_rules?.some((rule) => rule.profile === profile.id)
              ).map((source) => source.id);
              const draftProfile = draftProfiles.find((item) => item?.id === profile.id);
              const prompt = (draftProfile ?? profile).prompt ?? '';
              const custom = Boolean(prompt.trim());
              const canEditPrompt = canEdit && Boolean(draftProfile);
              const promptId = `profile-prompt-${profile.id}`;
              return (
                <li key={profile.id} className="px-gutter-md py-gutter-sm flex flex-col gap-gutter-xs">
                  {Object.keys(catalog).map(id => (
                    <label key={id} className="flex gap-gutter-xs items-center text-body-sm">
                      <input type="checkbox" disabled={!canEditPrompt} checked={draftProfile?.skills?.includes(id) ?? false}
                        onChange={e => draft && onEdit({ ...draft, profiles: draftProfiles.map(p => p.id !== profile.id ? p : {
                          ...p, skills: e.target.checked ? [...(p.skills ?? []), id] : p.skills?.filter(key => key !== id)
                        }) })} />
                      Skill {id} · {profile.id}
                    </label>
                  ))}
                  <div className="flex flex-wrap items-center justify-between gap-gutter-md">
                    <span className="font-mono text-mono-sm text-light-on-surface font-medium">{profile.id}</span>
                    <span className="font-body text-body-sm text-light-on-surface-variant">
                      {sources.length ? `Utilisé par : ${sources.join(', ')}` : 'Utilisé par aucune source'}
                    </span>
                  </div>
                  <span className="font-mono text-mono-xs text-light-on-surface-variant break-all">{profile.command.join(' ')}</span>
                  <Field
                    id={promptId}
                    label={`Prompt du profil ${profile.id}`}
                    hint={custom
                      ? 'Prompt personnalisé · Ce texte remplace les consignes de la source.'
                      : sources.length
                        ? 'Par défaut · Le ticket détermine quelle source fournit le prompt.'
                        : 'Par défaut · Aucun projet associé. Le prompt dépendra de la source du ticket.'}
                  >
                    <textarea
                      id={promptId}
                      {...technicalInput}
                      rows={4}
                      className={inputClass}
                      placeholder="Facultatif · Écrivez ici pour remplacer le prompt par défaut"
                      value={prompt}
                      disabled={!canEditPrompt}
                      onChange={(e) => onPromptChange(profile.id, e.target.value)}
                    />
                  </Field>
                  {!custom && sources.map((sourceId) => (
                    <details key={sourceId} className="font-body text-body-sm">
                      <summary className="cursor-pointer">Voir le prompt par défaut de {sourceId}</summary>
                      {Object.hasOwn(workflowPrompts, sourceId) ? (
                        <>
                          <pre className="my-gutter-xs whitespace-pre-wrap break-words font-mono text-mono-xs">{workflowPrompts[sourceId]}</pre>
                          <button
                            type="button"
                            disabled={!canEditPrompt}
                            onClick={() => onPromptChange(profile.id, workflowPrompts[sourceId])}
                            className={secondaryButton}
                          >
                            Personnaliser à partir de ce texte
                          </button>
                        </>
                      ) : <p>Aperçu indisponible. Vérifiez le fichier de la source dans Configuration → Sources.</p>}
                    </details>
                  ))}
                </li>
              );
            })}
          </ul>
        )}
      </Section>

      <Section
        id="sec-env"
        title="Environnement d'exécution"
        description={`Diagnostic du mode enregistré : ${settings?.execution_mode === 'podman' ? 'Isolé — Podman' : 'Local — worktrees Git'}.${
          dirty ? ' Enregistrez la configuration avant de lancer le diagnostic.' : ''
        }`}
        aside={
          <button type="button" disabled={runningDoctor || dirty || !settings} onClick={runDoctor} className={`shrink-0 ${secondaryButton}`}>
            {runningDoctor ? 'Diagnostic en cours...' : 'Lancer le diagnostic'}
          </button>
        }
      >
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

        <p className="font-body text-body-sm text-light-on-surface-variant">
          {settings?.execution_mode === 'podman'
            ? 'WSL 2 et Podman rootless sur Windows ; Podman rootless sous Linux. Préparation Windows : scripts/bootstrap-wsl.ps1. Images : scripts/build-images.sh.'
            : 'Git et les commandes ACP des profils doivent être installés localement. Les hooks nécessitent Git Bash sous Windows, ou Bash sous Linux.'}
        </p>
      </Section>
    </>
  );
}
