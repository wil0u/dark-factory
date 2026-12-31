import { SourcePrompt, useSourcePrompts } from './SourcePrompt';
import { useEffect, useMemo, useState, type CSSProperties } from 'react';
import { api } from '../../api';
import { AddSourceForm, agentOptions, BUILTIN_AGENTS, technicalInput, type BuiltInAgentId } from '../../components/AddSourceForm';
import { Icon } from '../../components/Icon';
import { WorkflowPicker, useSourceModels } from '../../components/ModelPicker';
import { SourceBadge } from '../../components/SourceBadge';
import { SourceColorPicker } from '../../components/SourceColorPicker';
import type { AutoLaunchRule, FactoryState, SavedSecret, Settings, Ticket } from '../../types/factory';
import { buildSourcesById, normalizeHexColor, resolveSourceColor } from '../../utils/sourceColors';
import { DIRTY_HINT, FeedbackLine, KIND_LABELS, Section, message, type Feedback } from './shared';

type Verification =
  | { status: 'checking' }
  | { status: 'ok'; identity: string; boards: string[] }
  | { status: 'error'; message: string };

interface SourcesSectionProps {
  onOpenProfile?: (id: string) => void;
  refreshing?: boolean;
  settings: Settings | null;
  /** Unsaved edits exist: changes made here would silently drop them. */
  dirty: boolean;
  state: FactoryState | null;
  tickets: Ticket[];
  savedSecrets: SavedSecret[];
  /** Shows settings the backend just saved. */
  onSettings: (value: Settings) => void;
  onSaved: () => void;
  onSecretsChanged: () => void;
}

export function SourcesSection({ onOpenProfile, refreshing, settings, dirty, state, tickets, savedSecrets, onSettings, onSaved, onSecretsChanged }: SourcesSectionProps) {
  const [verifications, setVerifications] = useState<Record<string, Verification>>({});
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);
  const [updatingAgent, setUpdatingAgent] = useState<string | null>(null);
  const [editingColorId, setEditingColorId] = useState<string | null>(null);
  const [draftColor, setDraftColor] = useState<string>('');
  const [savingColorId, setSavingColorId] = useState<string | null>(null);
  const [updatingAutoLabels, setUpdatingAutoLabels] = useState<string | null>(null);
  const [sourcesFeedback, setSourcesFeedback] = useState<Feedback>(null);
  const [addFeedback, setAddFeedback] = useState<Feedback>(null);
  const show = onSettings;
  const { prompts, error: promptError } = useSourcePrompts(settings, refreshing);

  // A saved change makes earlier connection checks meaningless.
  useEffect(() => setVerifications({}), [settings]);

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

  const changeSourceLaunch = async (sourceId: string, nextProfile: string, workflow?: string) => {
    if (!settings) return;
    setSourcesFeedback(null);
    setUpdatingAgent(sourceId);
    try {
      const profiles = [...settings.profiles];
      if (!profiles.some((profile) => profile.id === nextProfile) && nextProfile in BUILTIN_AGENTS) {
        profiles.push(BUILTIN_AGENTS[nextProfile as BuiltInAgentId].profile);
      }
      const sources = settings.sources.map((source) =>
        source.id === sourceId
          ? { ...source, profile: nextProfile, ...(workflow !== undefined && { default_workflow: workflow || null }) }
          : source
      );
      show(await api<Settings>('/settings', 'PUT', { ...settings, sources, profiles }));
      setSourcesFeedback({ type: 'success', message: workflow === undefined
        ? `Agent de ${sourceId} changé pour ${nextProfile}.`
        : `Lancement de ${sourceId} par défaut avec ${workflow || nextProfile}.` });
      onSaved();
    } catch (e) {
      setSourcesFeedback({ type: 'error', message: message(e) });
    } finally {
      setUpdatingAgent(null);
    }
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

  const saveSourceColor = async (sourceId: string, color: string | null) => {
    if (!settings) return;
    setSourcesFeedback(null);
    setSavingColorId(sourceId);
    try {
      const updated = await api<Settings>(`/sources/${encodeURIComponent(sourceId)}`, 'PATCH', { color });
      show(updated);
      setEditingColorId(null);
      setSourcesFeedback({
        type: 'success',
        message: color ? `Couleur de ${sourceId} mise à jour (${color}).` : `Couleur de ${sourceId} réinitialisée.`,
      });
      onSaved();
    } catch (e) {
      setSourcesFeedback({ type: 'error', message: message(e) });
    } finally {
      setSavingColorId(null);
    }
  };

  const changeAutoApproveLabels = async (sourceId: string, nextRules: AutoLaunchRule[]): Promise<boolean> => {
    if (!settings) return false;
    setSourcesFeedback(null);
    setUpdatingAutoLabels(sourceId);
    try {
      const sources = settings.sources.map((source) =>
        source.id === sourceId ? { ...source, auto_approve_labels: [], auto_launch_rules: nextRules } : source
      );
      const saved = await api<Settings>('/settings', 'PUT', { ...settings, sources });
      show(saved);
      const updated = saved.sources.find((source) => source.id === sourceId)?.auto_launch_rules ?? [];
      setSourcesFeedback({
        type: 'success',
        message: updated.length
          ? `Tags de démarrage automatique de ${sourceId} : ${updated.map(rule => rule.tag).join(', ')}.`
          : `Démarrage automatique désactivé pour ${sourceId} (manuel uniquement).`,
      });
      onSaved();
      return true;
    } catch (e) {
      setSourcesFeedback({ type: 'error', message: message(e) });
      return false;
    } finally {
      setUpdatingAutoLabels(null);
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
      setSourcesFeedback({ type: 'success', message: `Source ${sourceId} retirée. Ses tickets et résultats restent consultables.` });
      onSaved();
    } catch (e) {
      setSourcesFeedback({ type: 'error', message: message(e) });
    } finally {
      setRemoving(null);
    }
  };

  const sourceErrors = Object.fromEntries((state?.sources ?? []).map((source) => [source.id, source]));
  const sourcesById = useMemo(() => buildSourcesById(settings?.sources), [settings?.sources]);

  return (
    <Section
      id="sec-sources"
      title="Sources"
      description="Reliez un tableau de tickets à un dépôt et choisissez un agent ou un workflow par défaut."
    >
      {adding ? (
        <AddSourceForm
          workflows={state?.workflows}
          existingSources={settings?.sources}
          profiles={settings?.profiles}
          onCancel={() => setAdding(false)}
          onCreated={(value) => {
            show(value);
            setAdding(false);
            const added = value.sources[value.sources.length - 1];
            setAddFeedback({ type: 'success', message: `Source ${added?.id ?? ''} ajoutée.` });
            onSecretsChanged();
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
                {DIRTY_HINT}
              </span>
            )}
          </div>
        </div>
      )}

      <div className="flex flex-col gap-gutter-sm pt-gutter-md border-t border-light-outline-variant">
        <h3 className="font-title text-title-sm text-light-on-surface">Sources connectées</h3>
        <FeedbackLine feedback={sourcesFeedback} />
        {promptError && <FeedbackLine feedback={{ type: 'error', message: promptError }} />}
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
              const resolvedColor = resolveSourceColor(source.id, sourcesById);
              const hasExplicitColor = Boolean(normalizeHexColor(source.color));
              const editingColor = editingColorId === source.id;
              return (
                <li
                  key={source.id}
                  aria-label={source.id}
                  style={{ '--source-color': resolvedColor } as CSSProperties}
                  className="ticket-source-accent p-gutter-md flex flex-col gap-gutter-sm"
                >
                  <div className="flex flex-wrap items-start justify-between gap-gutter-md">
                    <div className="flex flex-col gap-gutter-xs min-w-0">
                      <div className="flex flex-wrap items-center gap-gutter-sm">
                        <SourceBadge
                          sourceId={source.id}
                          kind={reported?.kind}
                          color={resolvedColor}
                          tooltip={reported?.remote ? `${kind || 'Source'} · ${source.id} · ${reported.remote}` : undefined}
                        />
                        {kind && (
                          <span className="px-gutter-sm rounded bg-light-secondary-container/40 font-label text-label-sm text-light-on-surface">
                            {kind}
                          </span>
                        )}
                        {reported?.remote && (
                          <span className="font-mono text-mono-xs text-light-on-surface break-all">{reported.remote}</span>
                        )}
                      </div>
                      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-gutter-lg gap-y-1 [&_select]:max-w-full [&_dd]:min-w-0 [&_dd]:[overflow-wrap:anywhere] font-body text-body-sm text-light-on-surface-variant">
                        <dt>Couleur</dt>
                        <dd className="flex flex-wrap items-center gap-gutter-sm">
                          <span className="inline-flex items-center gap-1.5 font-mono text-mono-xs text-light-on-surface">
                            <span
                              aria-hidden="true"
                              className="w-3 h-3 rounded-full border border-light-outline-variant shrink-0"
                              style={{ backgroundColor: resolvedColor }}
                            />
                            {resolvedColor}
                            {!hasExplicitColor && (
                              <span className="font-body text-body-sm text-light-on-surface-variant">(automatique)</span>
                            )}
                          </span>
                          <button
                            type="button"
                            disabled={dirty || savingColorId === source.id}
                            title={dirty ? DIRTY_HINT : undefined}
                            onClick={() => {
                              if (editingColor) {
                                setEditingColorId(null);
                              } else {
                                setEditingColorId(source.id);
                                setDraftColor(resolvedColor);
                              }
                            }}
                            className="inline-flex items-center gap-1 font-label text-label-sm text-light-primary hover:underline disabled:opacity-50"
                          >
                            <Icon name="palette" size={14} />
                            {editingColor ? 'Fermer' : 'Modifier la couleur'}
                          </button>
                        </dd>
                        <dt>Dossier local</dt>
                        <dd className="font-mono text-mono-xs break-all">{source.repository}</dd>
                        <dt>Branche de base</dt>
                        <dd className="font-mono text-mono-xs">{source.base_ref || 'HEAD'}</dd>
                        <dt>Lancement par défaut</dt>
                        <dd>
                          {state?.workflows?.length ? <WorkflowPicker workflows={state.workflows}
                            label={`Lancement par défaut pour ${source.id}`}
                            value={source.default_workflow || ''}
                            disabled={dirty || updatingAgent === source.id}
                            onChange={id => changeSourceLaunch(source.id, source.profile || 'dcode', id)} />
                            : 'Agent direct · Enregistrez un workflow dans l’onglet Workflows pour le sélectionner ici.'}
                          {source.default_workflow && <p className="mt-gutter-xs text-light-on-surface-variant">
                            Le workflow définit ses étapes et leurs profils. Les règles sans cible suivent ce choix.
                          </p>}
                        </dd>
                        <dt>
                          <label htmlFor={`source-agent-${source.id}`}>{source.default_workflow ? 'Agent en mode direct' : 'Agent'}</label>
                        </dt>
                        <dd>
                          <select
                            id={`source-agent-${source.id}`}
                            aria-label={`Agent pour ${source.id}`}
                            value={source.profile || 'dcode'}
                            disabled={dirty || updatingAgent === source.id}
                            title={dirty ? DIRTY_HINT : undefined}
                            onChange={(e) => changeSourceLaunch(source.id, e.target.value)}
                            className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-0.5 font-mono text-mono-xs text-light-on-surface focus:border-light-primary focus:outline-none disabled:opacity-60"
                          >
                            {agentOptions(settings.profiles, source.profile || 'dcode').map((option) => (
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
                        <AutoApproveLabelsRow
                          sourceId={source.id}
                          rules={[
                            ...(source.auto_launch_rules ?? []),
                            ...(source.auto_approve_labels ?? []).filter(tag => !(source.auto_launch_rules ?? []).some(rule => rule.tag === tag))
                              .map(tag => ({ tag, profile: null })),
                          ]}
                          profiles={[...settings.profiles.map(profile => profile.id), ...(state?.workflows || []).map(id => "workflow:" + id)]}
                          forbidden={reported?.forbidden_auto_launch_tags ?? []}
                          disabled={dirty || updatingAutoLabels === source.id}
                          saving={updatingAutoLabels === source.id}
                          onSave={(rules) => changeAutoApproveLabels(source.id, rules)}
                        />
                        <dt>Configuration de la source</dt>
                        <dd className="font-mono text-mono-xs break-all">{source.source_config}</dd>
                      </dl>
                      {reported?.automation_error && <p role="alert" className="text-status-error-fg">{reported.automation_error.message}</p>}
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
                    <div className="max-w-full flex flex-wrap items-center gap-gutter-sm">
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
                          title={dirty ? DIRTY_HINT : undefined}
                          onClick={() => setRemoving(source.id)}
                          className="inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded text-status-error-fg font-label text-label-md whitespace-nowrap hover:bg-status-error-bg transition-colors duration-100 disabled:opacity-60"
                        >
                          Retirer
                        </button>
                      )}
                    </div>
                  </div>
                  <SourcePrompt
                    prompt={prompts && Object.hasOwn(prompts, source.id) ? prompts[source.id] : undefined}
                    loading={!prompts && !promptError}
                    profile={settings.profiles.find(p => p.id === (source.profile || 'dcode'))}
                    onOpen={onOpenProfile}
                  />
                  {editingColor && (
                    <form
                      aria-label={`Modifier la couleur de ${source.id}`}
                      onSubmit={(event) => {
                        event.preventDefault();
                        void saveSourceColor(source.id, draftColor);
                      }}
                      className="rounded border border-light-outline-variant bg-light-surface-container-low p-gutter-md flex flex-col gap-gutter-md"
                    >
                      <SourceColorPicker
                        idPrefix={`edit-source-color-${source.id}`}
                        value={draftColor}
                        onChange={setDraftColor}
                        previewLabel={source.id}
                        previewKind={reported?.kind}
                        disabled={savingColorId === source.id}
                      />
                      <div className="flex flex-wrap items-center justify-end gap-gutter-sm">
                        {hasExplicitColor && (
                          <button
                            type="button"
                            disabled={savingColorId === source.id}
                            onClick={() => void saveSourceColor(source.id, null)}
                            className="mr-auto font-label text-label-md text-light-on-surface-variant hover:text-light-on-surface disabled:opacity-50"
                          >
                            Couleur automatique
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setEditingColorId(null)}
                          className="font-label text-label-md text-light-on-surface-variant hover:text-light-on-surface"
                        >
                          Annuler
                        </button>
                        <button
                          type="submit"
                          disabled={savingColorId === source.id}
                          className="inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded bg-light-primary text-light-on-primary font-label text-label-md whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-60"
                        >
                          {savingColorId === source.id ? 'Enregistrement...' : 'Enregistrer la couleur'}
                        </button>
                      </div>
                    </form>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </Section>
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
          title={disabled ? DIRTY_HINT : undefined}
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

/** Migrates historical labels to explicit per-source profile rules when saved. */
function AutoApproveLabelsRow({ sourceId, rules, profiles, forbidden, disabled, saving, onSave }: {
  sourceId: string;
  rules: AutoLaunchRule[];
  profiles: string[];
  forbidden: string[];
  disabled: boolean;
  saving: boolean;
  onSave: (rules: AutoLaunchRule[]) => Promise<boolean>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<AutoLaunchRule[]>(rules);
  const serialized = JSON.stringify(rules);
  useEffect(() => {
    if (!editing) setDraft(JSON.parse(serialized));
  }, [editing, serialized]);
  const tags = draft.map(rule => rule.tag.trim().toLowerCase());
  const error = tags.some(tag => !tag || tag.length > 100 || /[,\*]/.test(tag))
    ? 'Chaque règle nécessite un tag exact, sans virgule ni joker (100 caractères maximum).'
    : new Set(tags).size !== tags.length ? 'Chaque tag ne peut apparaître qu’une fois.'
    : tags.some(tag => forbidden.includes(tag)) ? 'Un tag ajouté automatiquement ou nécessaire à l’éligibilité ne peut pas déclencher une exécution.'
    : draft.some(rule => rule.profile && !profiles.includes(rule.profile)) ? 'L’agent ou le workflow sélectionné est indisponible.' : '';
  const update = (index: number, patch: Partial<AutoLaunchRule>) => setDraft(prev => prev.map((rule, i) => i === index ? { ...rule, ...patch } : rule));
  return <>
    <dt>Démarrage auto</dt>
    <dd className="flex flex-col gap-gutter-sm">
      {editing ? <>
        <p>Les tickets déjà tagués et éligibles pourront démarrer immédiatement après l’enregistrement.
          En mode local, les permissions ACP ponctuelles sont accordées automatiquement.</p>
        {draft.map((rule, index) => <div key={index} className="flex flex-wrap gap-gutter-xs items-center">
          <input {...technicalInput} aria-label={`Tag de la règle ${index + 1} pour ${sourceId}`} value={rule.tag} disabled={saving}
            onChange={e => update(index, { tag: e.target.value })}
            className="rounded border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xs font-mono text-mono-xs" />
          <select aria-label={`Profil de la règle ${index + 1} pour ${sourceId}`} value={rule.profile || ''} disabled={saving}
            onChange={e => update(index, { profile: e.target.value || null })}
            className="rounded border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xs">
            <option value="">Lancement par défaut de la source</option>
            {rule.profile && !profiles.includes(rule.profile) && <option value={rule.profile}>{rule.profile} (indisponible)</option>}
            {profiles.map(profile => <option key={profile} value={profile}>{profile}</option>)}
          </select>
          <button type="button" disabled={saving} onClick={() => setDraft(prev => prev.filter((_, i) => i !== index))}>Supprimer</button>
        </div>)}
        <button type="button" disabled={saving || draft.length >= 20} className="text-light-primary text-left"
          onClick={() => setDraft(prev => [...prev, { tag: '', profile: null }])}>+ Ajouter une règle</button>
        {error && <p role="alert" className="text-status-error-fg">{error}</p>}
        <div className="flex gap-gutter-sm">
          <button type="button" disabled={saving || Boolean(error)} className="text-light-primary"
            onClick={async () => { if (await onSave(draft.map((rule, index) => ({ ...rule, tag: tags[index] })))) setEditing(false); }}>
            {saving ? 'Enregistrement…' : 'Enregistrer'}</button>
          <button type="button" disabled={saving} onClick={() => setEditing(false)}>Annuler</button>
        </div>
      </> : <>
        {rules.length ? rules.map(rule => <p key={rule.tag}><code>{rule.tag}</code> → {rule.profile || 'Lancement par défaut de la source'}</p>) : <span>Manuel uniquement</span>}
        {rules.length > 0 && <p>Tickets assignés à vous uniquement ; permissions ACP accordées en mode local.</p>}
        <button type="button" disabled={disabled} title={disabled ? DIRTY_HINT : undefined}
          aria-label={`Modifier les tags de démarrage automatique pour ${sourceId}`} className="text-light-primary text-left"
          onClick={() => setEditing(true)}>Modifier</button>
      </>}
    </dd>
  </>;
}
