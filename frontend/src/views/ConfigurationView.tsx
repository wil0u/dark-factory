import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { AddSourceForm, BUILTIN_AGENTS, technicalInput, type BuiltInAgentId } from '../components/AddSourceForm';
import { Icon } from '../components/Icon';
import { useSourceModels } from '../components/ModelPicker';
import { PageHeader } from '../components/common';
import type { ExecutionMode, FactoryState, SavedSecret, Settings, Ticket } from '../types/factory';

interface ConfigurationViewProps {
  state: FactoryState | null;
  tickets?: Ticket[];
  onSaved: () => void;
  onRefresh: () => void;
  isRefreshing: boolean;
}

type Feedback = { type: 'success' | 'error'; message: string } | null;

type Verification =
  | { status: 'checking' }
  | { status: 'ok'; identity: string; boards: string[] }
  | { status: 'error'; message: string };

interface DoctorResult {
  ready: boolean;
  execution_mode?: string;
  checks?: { name: string; ready: boolean; command?: string[]; optional?: boolean; message?: string }[];
  error?: { message: string };
  [key: string]: unknown;
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const KIND_LABELS: Record<string, string> = { github: 'GitHub', gitlab: 'GitLab', azure_devops: 'Azure DevOps', demo: 'Démo' };

function FeedbackLine({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null;
  return (
    <div
      role="status"
      className={`px-gutter-md py-gutter-sm rounded font-body text-body-sm flex items-center gap-gutter-sm break-words ${
        feedback.type === 'success' ? 'bg-status-success-bg text-status-success-fg' : 'bg-status-error-bg text-status-error-fg'
      }`}
    >
      <Icon name={feedback.type === 'success' ? 'check_circle' : 'error'} size={16} />
      <span className="min-w-0">{feedback.message}</span>
    </div>
  );
}

function ModeCard({ mode, current, disabled, title, description, onSelect }: {
  mode: ExecutionMode;
  current: string;
  disabled: boolean;
  title: string;
  description: string;
  onSelect: (mode: ExecutionMode) => void;
}) {
  const selected = current === mode;
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      disabled={disabled}
      onClick={() => onSelect(mode)}
      className={`text-left p-gutter-md rounded flex items-start gap-gutter-sm transition-colors duration-100 disabled:opacity-60 ${
        selected
          ? 'border-2 border-light-primary bg-light-secondary-container/25'
          : 'border border-light-outline-variant bg-light-surface-container-lowest hover:bg-light-surface-container-low'
      }`}
    >
      <Icon
        name={selected ? 'radio_button_checked' : 'radio_button_unchecked'}
        className={`mt-0.5 ${selected ? 'text-light-primary' : 'text-light-on-surface-variant'}`}
      />
      <div className="flex flex-col gap-gutter-xs">
        <span className="font-title text-title-sm text-light-on-surface">{title}</span>
        <span className="font-body text-body-sm text-light-on-surface-variant">{description}</span>
      </div>
    </button>
  );
}

export function ConfigurationView({ state, tickets = [], onSaved, onRefresh, isRefreshing }: ConfigurationViewProps) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [jsonDraft, setJsonDraft] = useState('');
  const [jsonFeedback, setJsonFeedback] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);
  const [verifications, setVerifications] = useState<Record<string, Verification>>({});
  const [secretName, setSecretName] = useState('');
  const [secretValue, setSecretValue] = useState('');
  const [secretFeedback, setSecretFeedback] = useState<Feedback>(null);
  const [doctor, setDoctor] = useState<DoctorResult | null>(null);
  const [doctorError, setDoctorError] = useState('');
  const [runningDoctor, setRunningDoctor] = useState(false);
  const [adding, setAdding] = useState(false);
  const [savedSecrets, setSavedSecrets] = useState<SavedSecret[]>([]);
  const [removing, setRemoving] = useState<string | null>(null);
  const [updatingAgent, setUpdatingAgent] = useState<string | null>(null);
  const [sourcesFeedback, setSourcesFeedback] = useState<Feedback>(null);
  const [addFeedback, setAddFeedback] = useState<Feedback>(null);

  const show = (value: Settings) => {
    setSettings(value);
    setJsonDraft(JSON.stringify(value, null, 2));
  };

  const loadSecrets = () => {
    api<SavedSecret[]>('/secrets')
      .then((value) => setSavedSecrets(Array.isArray(value) ? value : []))
      .catch(() => setSavedSecrets([]));
  };

  useEffect(loadSecrets, [state?.sources.length]);

  useEffect(() => {
    api<Settings>('/settings')
      .then(show)
      .catch((e) => setJsonFeedback({ type: 'error', message: `Lecture de la configuration impossible : ${message(e)}` }));
  }, []);

  const parsedDraft = useMemo(() => {
    try {
      return JSON.parse(jsonDraft) as Settings;
    } catch {
      return null;
    }
  }, [jsonDraft]);
  const saved = settings ? JSON.stringify(settings, null, 2) : '';
  const dirty = Boolean(settings) && jsonDraft !== saved;
  const draftMode = parsedDraft?.execution_mode || settings?.execution_mode || 'local';
  const lineCount = Math.max(12, jsonDraft.split('\n').length);

  const handleModeClick = (mode: ExecutionMode) => {
    if (!parsedDraft) return;
    setJsonDraft(JSON.stringify({ ...parsedDraft, execution_mode: mode }, null, 2));
    setJsonFeedback(null);
  };

  const handleSave = async () => {
    let value: unknown;
    try {
      value = JSON.parse(jsonDraft);
    } catch (e) {
      setJsonFeedback({ type: 'error', message: `Erreur de syntaxe JSON : ${message(e)}` });
      return;
    }
    setSaving(true);
    try {
      show(await api<Settings>('/settings', 'PUT', value));
      setDoctor(null);
      setVerifications({});
      setJsonFeedback({ type: 'success', message: 'Configuration enregistrée.' });
      onSaved();
    } catch (e) {
      setJsonFeedback({ type: 'error', message: message(e) });
    } finally {
      setSaving(false);
    }
  };

  const verify = async (sourceId: string) => {
    setVerifications((prev) => ({ ...prev, [sourceId]: { status: 'checking' } }));
    try {
      const result = await api<{ user: { id: string; name?: string | null }; boards: { id: string; name: string }[] }>(
        `/connections/${encodeURIComponent(sourceId)}/boards`
      );
      setVerifications((prev) => ({
        ...prev,
        [sourceId]: {
          status: 'ok',
          identity: result.user.name || result.user.id,
          boards: result.boards.map((board) => board.name || board.id),
        },
      }));
    } catch (e) {
      setVerifications((prev) => ({ ...prev, [sourceId]: { status: 'error', message: message(e) } }));
    }
  };

  const saveSecret = async () => {
    const name = secretName.trim();
    try {
      await api('/secrets', 'POST', { name, value: secretValue });
      setSecretValue('');
      setSecretFeedback({ type: 'success', message: `Secret enregistré. Référence : keyring:${name}` });
      loadSecrets();
    } catch (e) {
      setSecretFeedback({ type: 'error', message: message(e) });
    }
  };

  const changeSourceAgent = async (sourceId: string, nextProfile: string) => {
    if (!settings) return;
    setSourcesFeedback(null);
    setUpdatingAgent(sourceId);
    try {
      const profiles = [...settings.profiles];
      if (!profiles.some((profile) => profile.id === nextProfile) && nextProfile in BUILTIN_AGENTS) {
        profiles.push(BUILTIN_AGENTS[nextProfile as BuiltInAgentId].profile);
      }
      const sources = settings.sources.map((source) =>
        source.id === sourceId ? { ...source, profile: nextProfile } : source
      );
      show(await api<Settings>('/settings', 'PUT', { ...settings, sources, profiles }));
      setDoctor(null);
      setSourcesFeedback({ type: 'success', message: `Agent de ${sourceId} changé pour ${nextProfile}.` });
      onSaved();
    } catch (e) {
      setSourcesFeedback({ type: 'error', message: message(e) });
    } finally {
      setUpdatingAgent(null);
    }
  };

  const agentOptions = (current: string) => {
    const items: { id: string; label: string }[] = (Object.keys(BUILTIN_AGENTS) as BuiltInAgentId[]).map((id) => ({
      id,
      label: BUILTIN_AGENTS[id].label,
    }));
    const seen = new Set(items.map((item) => item.id));
    for (const profile of settings?.profiles ?? []) {
      if (!seen.has(profile.id)) {
        items.push({ id: profile.id, label: profile.id });
        seen.add(profile.id);
      }
    }
    if (current && !seen.has(current)) {
      items.push({ id: current, label: current });
    }
    return items;
  };

  /** The default model belongs to the agent profile, shared by every source that uses it. */
  const changeDefaultModel = async (profileId: string, model: string) => {
    if (!settings) return;
    setSourcesFeedback(null);
    try {
      const profiles = settings.profiles.map((profile) =>
        profile.id === profileId ? { ...profile, default_model: model || null } : profile
      );
      show(await api<Settings>('/settings', 'PUT', { ...settings, profiles }));
      setSourcesFeedback({
        type: 'success',
        message: model ? `Modèle par défaut de ${profileId} : ${model}.` : `${profileId} utilise son propre modèle par défaut.`,
      });
      onSaved();
    } catch (e) {
      setSourcesFeedback({ type: 'error', message: message(e) });
    }
  };

  const removeSource = async (sourceId: string) => {
    if (!settings) return;
    setSourcesFeedback(null);
    try {
      show(
        await api<Settings>('/settings', 'PUT', {
          ...settings,
          sources: settings.sources.filter((source) => source.id !== sourceId),
        })
      );
      setVerifications({});
      setDoctor(null);
      setSourcesFeedback({ type: 'success', message: `Source ${sourceId} retirée. Ses tickets et résultats restent consultables.` });
      onSaved();
    } catch (e) {
      setSourcesFeedback({ type: 'error', message: message(e) });
    } finally {
      setRemoving(null);
    }
  };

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

  const sourceErrors = Object.fromEntries((state?.sources ?? []).map((source) => [source.id, source]));

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-xl max-w-5xl">
      <PageHeader
        eyebrow="PARAMÈTRES DE L'ATELIER"
        title="Votre environnement"
        subtitle="Connectez vos boards, choisissez vos agents et votre mode d'exécution."
        onRefresh={onRefresh}
        isRefreshing={isRefreshing}
      />

      {/* Section 1 : Sources et profils d'agents */}
      <section
        aria-labelledby="sec-sources"
        className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col gap-gutter-lg"
      >
        <div className="flex flex-col gap-gutter-xs">
          <h2 id="sec-sources" className="font-headline text-headline-md text-light-on-surface">
            Sources et profils d&apos;agents
          </h2>
          <p className="font-body text-body-sm text-light-on-surface-variant">
            Ajoutez une source avec le formulaire : l&apos;application écrit son WORKFLOW.md. Le JSON reste disponible pour
            les réglages avancés ; les secrets n&apos;y figurent que par référence.
          </p>
        </div>

        <div className="flex flex-col gap-gutter-sm">
          <span id="mode-label" className="font-label text-label-md text-light-on-surface">
            Mode d&apos;exécution
          </span>
          <div role="radiogroup" aria-labelledby="mode-label" className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-md">
            <ModeCard
              mode="local"
              current={draftMode}
              disabled={!parsedDraft}
              title="Local — worktrees Git"
              description="L'agent travaille directement dans un worktree dédié sur votre poste."
              onSelect={handleModeClick}
            />
            <ModeCard
              mode="podman"
              current={draftMode}
              disabled={!parsedDraft}
              title="Isolé — Podman"
              description="Exécution confinée dans un conteneur sans racine."
              onSelect={handleModeClick}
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

        {adding ? (
          <AddSourceForm
            onCancel={() => setAdding(false)}
            onCreated={(value) => {
              show(value);
              setAdding(false);
              setDoctor(null);
              setVerifications({});
              const added = value.sources[value.sources.length - 1];
              setAddFeedback({ type: 'success', message: `Source ${added?.id ?? ''} ajoutée.` });
              loadSecrets();
              onSaved();
            }}
          />
        ) : (
          <div className="flex flex-col gap-gutter-sm">
            <FeedbackLine feedback={addFeedback} />
            <div>
              <button
                type="button"
                disabled={!settings || dirty}
                onClick={() => {
                  setAddFeedback(null);
                  setAdding(true);
                }}
                className="inline-flex items-center justify-center gap-gutter-xs px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-45"
              >
                <Icon name="add" size={18} />
                Ajouter une source
              </button>
              {dirty && (
                <span className="ml-gutter-md font-body text-body-sm text-light-on-surface-variant">
                  Enregistrez ou annulez d&apos;abord les modifications du JSON.
                </span>
              )}
            </div>
          </div>
        )}

        <div className="flex flex-col gap-gutter-sm">
          <div className="flex items-center justify-between gap-gutter-md">
            <label htmlFor="json-config-editor" className="font-label text-label-md text-light-on-surface">
              Configuration de l&apos;application
            </label>
            {dirty && <span className="font-body text-body-sm text-status-attention-fg">Modifications non enregistrées</span>}
          </div>
          <div className="rounded border border-light-outline-variant bg-light-surface-container-low overflow-hidden flex font-mono text-mono-xs">
            <div
              aria-hidden="true"
              className="select-none px-gutter-md py-gutter-md bg-light-surface-container text-light-on-surface-variant text-right tabular-nums border-r border-light-outline-variant leading-relaxed"
            >
              {Array.from({ length: lineCount }, (_, idx) => (
                <div key={idx}>{idx + 1}</div>
              ))}
            </div>
            <textarea
              id="json-config-editor"
              {...technicalInput}
              value={jsonDraft}
              onChange={(e) => {
                setJsonDraft(e.target.value);
                setJsonFeedback(null);
              }}
              disabled={!settings}
              spellCheck={false}
              rows={lineCount}
              className="p-gutter-md text-light-on-surface bg-transparent leading-relaxed flex-1 resize-y font-mono text-mono-xs focus:outline-none overflow-x-auto whitespace-pre"
            />
          </div>

          <FeedbackLine feedback={jsonFeedback} />

          <div className="flex items-center justify-end">
            <button
              type="button"
              onClick={handleSave}
              disabled={!settings || saving}
              className="inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-45"
            >
              {saving ? 'Enregistrement...' : 'Enregistrer la configuration'}
            </button>
          </div>
        </div>

        <div className="flex flex-col gap-gutter-sm pt-gutter-md border-t border-light-outline-variant">
          <h3 className="font-title text-title-sm text-light-on-surface">Sources connectées</h3>
          <FeedbackLine feedback={sourcesFeedback} />
          {!settings?.sources.length ? (
            <p className="font-body text-body-sm text-light-on-surface-variant">
              Aucune source configurée. Utilisez « Ajouter une source ».
            </p>
          ) : (
            <ul aria-label="Sources connectées" className="divide-y divide-light-outline-variant border border-light-outline-variant rounded">
              {settings.sources.map((source) => {
                const check = verifications[source.id];
                const reported = sourceErrors[source.id];
                const own = tickets.filter((ticket) => ticket.source_id === source.id);
                const launchable = own.filter((ticket) => ticket.eligible).length;
                const kind = reported?.kind ? KIND_LABELS[reported.kind] || reported.kind : null;
                return (
                  <li key={source.id} aria-label={source.id} className="p-gutter-md flex flex-col gap-gutter-sm">
                    <div className="flex flex-wrap items-start justify-between gap-gutter-md">
                      <div className="flex flex-col gap-gutter-xs min-w-0">
                        <div className="flex flex-wrap items-center gap-gutter-sm">
                          <span className="font-mono text-mono-sm text-light-on-surface font-medium">{source.id}</span>
                          {kind && (
                            <span className="px-gutter-sm rounded bg-light-secondary-container/40 font-label text-label-sm text-light-on-surface">
                              {kind}
                            </span>
                          )}
                          {reported?.remote && (
                            <span className="font-mono text-mono-xs text-light-on-surface break-all">{reported.remote}</span>
                          )}
                        </div>
                        <dl className="grid grid-cols-[auto_1fr] gap-x-gutter-md gap-y-0.5 font-body text-body-sm text-light-on-surface-variant">
                          <dt>Dossier local</dt>
                          <dd className="font-mono text-mono-xs break-all">{source.repository}</dd>
                          <dt>Branche de base</dt>
                          <dd className="font-mono text-mono-xs">{source.base_ref || 'HEAD'}</dd>
                          <dt>
                            <label htmlFor={`source-agent-${source.id}`}>Agent</label>
                          </dt>
                          <dd>
                            <select
                              id={`source-agent-${source.id}`}
                              aria-label={`Agent pour ${source.id}`}
                              value={source.profile || 'dcode'}
                              disabled={dirty || updatingAgent === source.id}
                              title={dirty ? "Enregistrez ou annulez d'abord les modifications du JSON." : undefined}
                              onChange={(e) => changeSourceAgent(source.id, e.target.value)}
                              className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-0.5 font-mono text-mono-xs text-light-on-surface focus:border-light-primary focus:outline-none disabled:opacity-60"
                            >
                              {agentOptions(source.profile || 'dcode').map((option) => (
                                <option key={option.id} value={option.id}>
                                  {option.label}
                                </option>
                              ))}
                            </select>
                          </dd>
                          <dt>Tickets</dt>
                          <dd>
                            {own.length} suivi{own.length > 1 ? 's' : ''}, dont {launchable} lançable{launchable > 1 ? 's' : ''}
                          </dd>
                          <dt>Token</dt>
                          <dd>
                            {(() => {
                              const ref = reported?.secret;
                              if (!ref) return '—';
                              const name = ref.startsWith('keyring:') ? ref.slice('keyring:'.length) : null;
                              const saved = name ? savedSecrets.find((item) => item.name === name) : undefined;
                              return (
                                <>
                                  <span className="font-mono text-mono-xs">{name ?? ref}</span>
                                  {saved && (saved.exists ? ' ✓ dans le coffre' : ' ✕ absent du coffre')}
                                </>
                              );
                            })()}
                          </dd>
                          <DefaultModel
                            sourceId={source.id}
                            current={settings.profiles.find((p) => p.id === (source.profile || 'dcode'))?.default_model ?? ''}
                            disabled={dirty}
                            onChange={(model) => changeDefaultModel(source.profile || 'dcode', model)}
                          />
                          <dt>Workflow</dt>
                          <dd className="font-mono text-mono-xs break-all">{source.workflow}</dd>
                        </dl>
                        {check?.status === 'ok' ? (
                          <span className="font-body text-body-sm text-status-success-fg">
                            Connecté en tant que <span className="font-mono text-mono-xs">{check.identity}</span>
                            {check.boards.length > 0 && (
                              <>
                                {' '}· Boards : <span className="font-mono text-mono-xs">{check.boards.join(', ')}</span>
                              </>
                            )}
                          </span>
                        ) : check?.status === 'error' ? (
                          <span className="font-body text-body-sm text-status-error-fg break-words">{check.message}</span>
                        ) : reported?.error ? (
                          <span className="font-body text-body-sm text-status-error-fg break-words">{reported.error.message}</span>
                        ) : reported?.user ? (
                          <span className="font-body text-body-sm text-status-success-fg">
                            Connecté en tant que <span className="font-mono text-mono-xs">{reported.user.name || reported.user.id}</span>
                          </span>
                        ) : (
                          <span className="font-body text-body-sm text-light-on-surface-variant">Connexion pas encore établie.</span>
                        )}
                      </div>
                      <div className="shrink-0 flex flex-wrap items-center gap-gutter-sm">
                        <button
                          type="button"
                          disabled={check?.status === 'checking'}
                          onClick={() => verify(source.id)}
                          className="inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-60"
                        >
                          {check?.status === 'checking' ? 'Vérification...' : 'Vérifier la connexion'}
                        </button>
                        {removing === source.id ? (
                          <>
                            <button
                              type="button"
                              disabled={dirty}
                              onClick={() => removeSource(source.id)}
                              className="inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded bg-status-error-bg text-status-error-fg border border-status-error-fg font-label text-label-md whitespace-nowrap disabled:opacity-60"
                            >
                              Confirmer le retrait
                            </button>
                            <button
                              type="button"
                              onClick={() => setRemoving(null)}
                              className="font-label text-label-md text-light-on-surface-variant hover:text-light-on-surface"
                            >
                              Annuler
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            disabled={dirty}
                            title={dirty ? "Enregistrez ou annulez d'abord les modifications du JSON." : undefined}
                            onClick={() => setRemoving(source.id)}
                            className="inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded text-status-error-fg font-label text-label-md whitespace-nowrap hover:bg-status-error-bg transition-colors duration-100 disabled:opacity-60"
                          >
                            Retirer
                          </button>
                        )}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>

      {/* Section 2 : Coffre de secrets */}
      <section
        aria-labelledby="sec-secrets"
        className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col gap-gutter-lg"
      >
        <div className="flex flex-col gap-gutter-xs">
          <h2 id="sec-secrets" className="font-headline text-headline-md text-light-on-surface">
            Coffre de secrets
          </h2>
          <p className="font-body text-body-sm text-light-on-surface-variant">
            Les valeurs sont enregistrées dans le coffre système et ne sont jamais relues par l&apos;interface.
          </p>
        </div>

        <div className="grid grid-cols-12 gap-gutter-md items-end">
          <div className="col-span-12 sm:col-span-4 flex flex-col gap-gutter-xs">
            <label htmlFor="secret-name" className="font-label text-label-md text-light-on-surface">
              Nom
            </label>
            <input
              id="secret-name"
              type="text"
              {...technicalInput}
              value={secretName}
              placeholder="gitlab-personal"
              onChange={(e) => setSecretName(e.target.value)}
              className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-sm font-mono text-mono-sm text-light-on-surface focus:border-light-primary focus:outline-none"
            />
          </div>
          <div className="col-span-12 sm:col-span-5 flex flex-col gap-gutter-xs">
            <label htmlFor="secret-value" className="font-label text-label-md text-light-on-surface">
              Valeur
            </label>
            <input
              id="secret-value"
              type="password"
              autoComplete="off"
              value={secretValue}
              onChange={(e) => setSecretValue(e.target.value)}
              className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-sm font-mono text-mono-sm text-light-on-surface focus:border-light-primary focus:outline-none"
            />
          </div>
          <div className="col-span-12 sm:col-span-3 flex justify-end">
            <button
              type="button"
              onClick={saveSecret}
              disabled={!secretName.trim() || !secretValue}
              className="w-full inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-45"
            >
              Enregistrer le secret
            </button>
          </div>
        </div>

        <FeedbackLine feedback={secretFeedback} />

        <div className="flex flex-col gap-gutter-sm">
          <h3 className="font-title text-title-sm text-light-on-surface">Secrets enregistrés</h3>
          {savedSecrets.length === 0 ? (
            <p className="font-body text-body-sm text-light-on-surface-variant">
              Aucun secret connu. Ceux enregistrés ici ou par « Ajouter une source » apparaissent dans cette liste.
            </p>
          ) : (
            <ul aria-label="Secrets enregistrés" className="divide-y divide-light-outline-variant border border-light-outline-variant rounded">
              {savedSecrets.map((item) => (
                <li key={item.name} className="px-gutter-md py-gutter-sm flex flex-wrap items-center justify-between gap-gutter-md">
                  <span className={`font-mono text-mono-sm ${item.exists ? 'text-light-on-surface' : 'text-status-error-fg'}`}>
                    {item.exists ? '✓' : '✕'} {item.name}
                    {!item.exists && ' (absent du coffre)'}
                  </span>
                  <span className="font-body text-body-sm text-light-on-surface-variant">
                    {item.sources.length ? `Utilisé par : ${item.sources.join(', ')}` : 'Utilisé par aucune source'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      {/* Section 3 : Environnement d'exécution */}
      <section
        aria-labelledby="sec-env"
        className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col gap-gutter-lg"
      >
        <div className="flex flex-wrap items-start justify-between gap-gutter-md">
          <div className="flex flex-col gap-gutter-xs">
            <h2 id="sec-env" className="font-headline text-headline-md text-light-on-surface">
              Environnement d&apos;exécution
            </h2>
            <p className="font-body text-body-sm text-light-on-surface-variant">
              Diagnostic du mode enregistré : {settings?.execution_mode === 'podman' ? 'Isolé — Podman' : 'Local — worktrees Git'}.
              {dirty && ' Enregistrez la configuration avant de lancer le diagnostic.'}
            </p>
          </div>
          <button
            type="button"
            disabled={runningDoctor || dirty || !settings}
            onClick={runDoctor}
            className="shrink-0 inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-60"
          >
            {runningDoctor ? 'Diagnostic en cours...' : 'Lancer le diagnostic'}
          </button>
        </div>

        {doctorError && <FeedbackLine feedback={{ type: 'error', message: doctorError }} />}

        {doctor && (
          <div className="flex flex-col gap-gutter-sm">
            <FeedbackLine
              feedback={
                doctor.ready
                  ? { type: 'success', message: 'Environnement prêt.' }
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
                      {item.optional && !item.ready && !item.message && ' (profil non utilisé par une source)'}
                    </span>
                    {item.message && (
                      <span className="font-body text-body-sm text-light-on-surface-variant break-words">{item.message}</span>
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
      </section>
    </main>
  );
}

/** Row of a source card: the model its agent starts with when none is chosen at launch. */
function DefaultModel({
  sourceId,
  current,
  disabled,
  onChange,
}: {
  sourceId: string;
  current: string;
  disabled: boolean;
  onChange: (model: string) => void;
}) {
  const { value: models } = useSourceModels(sourceId);
  if (!models || models.selection === 'none' || (!models.models.length && !current)) return null;
  const ids = models.models.map((model) => model.id);
  return (
    <>
      <dt>
        <label htmlFor={`default-model-${sourceId}`}>Modèle par défaut</label>
      </dt>
      <dd>
        <select
          id={`default-model-${sourceId}`}
          value={current}
          disabled={disabled}
          title={disabled ? "Enregistrez ou annulez d'abord les modifications du JSON." : undefined}
          onChange={(e) => onChange(e.target.value)}
          className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-0.5 font-mono text-mono-xs text-light-on-surface focus:border-light-primary focus:outline-none disabled:opacity-60"
        >
          <option value="">{models.agent_default ? `Celui de l’agent (${models.agent_default})` : 'Celui de l’agent'}</option>
          {current && !ids.includes(current) && <option value={current}>{current}</option>}
          {models.models.map((model) => (
            <option key={model.id} value={model.id}>
              {model.name === model.id ? model.id : `${model.name} (${model.id})`}
            </option>
          ))}
        </select>
      </dd>
    </>
  );
}
