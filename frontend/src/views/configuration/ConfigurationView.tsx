import { ThemePicker } from '../../components/Layout';
import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { api } from '../../api';
import { PageHeader } from '../../components/common';
import type { ExecutionMode, FactoryState, SavedSecret, Settings, Ticket } from '../../types/factory';
import { AdvancedSection } from './AdvancedSection';
import { AgentsSection } from './AgentsSection';
import { McpSection } from './McpSection';
import { SecretsSection } from './SecretsSection';
import { FeedbackLine, message, primaryButton, type Feedback } from './shared';
import { SourcesSection } from './SourcesSection';

const WorkflowsSection = lazy(() => import('./WorkflowsSection'));

export const CONFIGURATION_SECTIONS = [
  { id: 'sources', label: 'Sources' },
  { id: 'agents', label: 'Agents et exécution' },
  { id: 'workflows', label: 'Workflows' },
  { id: 'mcp', label: 'MCP' },
  { id: 'secrets', label: 'Secrets' },
  { id: 'preferences', label: 'Préférences' },
  { id: 'advanced', label: 'Avancé' },
] as const;

export type ConfigurationSection = (typeof CONFIGURATION_SECTIONS)[number]['id'];

const asSection = (value?: string): ConfigurationSection =>
  CONFIGURATION_SECTIONS.some((section) => section.id === value) ? (value as ConfigurationSection) : 'sources';

interface ConfigurationViewProps {
  /** The section opened by the route; defaults to Sources. */
  section?: string;
  onSectionChange?: (section: ConfigurationSection) => void;
  state: FactoryState | null;
  tickets?: Ticket[];
  onSaved: () => void;
  onRefresh: () => void;
  isRefreshing: boolean;
}

export function ConfigurationView({
  section,
  onSectionChange,
  state,
  tickets = [],
  onSaved,
  onRefresh,
  isRefreshing,
}: ConfigurationViewProps) {
  const [current, setCurrent] = useState<ConfigurationSection>(asSection(section));
  const [profileId, setProfileId] = useState('');
  const [settings, setSettings] = useState<Settings | null>(null);
  const [jsonDraft, setJsonDraft] = useState('');
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);
  const [savedSecrets, setSavedSecrets] = useState<SavedSecret[]>([]);

  useEffect(() => setCurrent(asSection(section)), [section]);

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
      .catch((e) => setFeedback({ type: 'error', message: `Lecture de la configuration impossible : ${message(e)}` }));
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

  const editDraft = (value: string) => {
    setJsonDraft(value);
    setFeedback(null);
  };

  const selectMode = (mode: ExecutionMode) => {
    if (parsedDraft) editDraft(JSON.stringify({ ...parsedDraft, execution_mode: mode }, null, 2));
  };

  const editPrompt = (id: string, prompt: string) => {
    if (!parsedDraft?.profiles) return;
    editDraft(JSON.stringify({
      ...parsedDraft,
      profiles: parsedDraft.profiles.map((profile) => profile?.id === id ? {
        ...profile, prompt: prompt || null,
        ...(!prompt.trim() && profile.inherit_prompt ? { inherit_prompt: false } : {}),
      } : profile),
    }, null, 2));
  };

  const handleSave = async () => {
    let value: unknown;
    try {
      value = JSON.parse(jsonDraft);
    } catch (e) {
      setFeedback({ type: 'error', message: `Erreur de syntaxe JSON : ${message(e)}` });
      return;
    }
    setSaving(true);
    try {
      show(await api<Settings>('/settings', 'PUT', value));
      setFeedback({ type: 'success', message: 'Configuration enregistrée.' });
      onSaved();
    } catch (e) {
      setFeedback({ type: 'error', message: message(e) });
    } finally {
      setSaving(false);
    }
  };

  const changeSection = (next: ConfigurationSection) => {
    setCurrent(next);
    onSectionChange?.(next);
  };

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-xl max-w-5xl">
      <PageHeader
        title="Configuration"
        onRefresh={onRefresh}
        isRefreshing={isRefreshing}
      />

      <div role="tablist" aria-label="Sections de la configuration" className="flex flex-wrap items-center gap-gutter-xs">
        {CONFIGURATION_SECTIONS.map((item) => {
          const selected = item.id === current;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              id={`config-tab-${item.id}`}
              aria-selected={selected}
              aria-controls="config-panel"
              onClick={() => changeSection(item.id)}
              className={`shrink-0 px-gutter-md py-gutter-xs rounded-sm font-label text-label-lg whitespace-nowrap transition-colors duration-100 ${
                selected
                  ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                  : 'text-light-on-surface-variant hover:bg-light-surface-container'
              }`}
            >
              {item.label}
            </button>
          );
        })}
      </div>

      {(dirty || feedback) && (
        <div className="sticky top-0 z-10 flex flex-col gap-gutter-sm">
          {dirty && (
            <div className="flex flex-wrap items-center justify-between gap-gutter-md px-gutter-md py-gutter-sm rounded border border-status-attention-fg bg-status-attention-bg">
              <span className="font-body text-body-sm text-status-attention-fg">Modifications non enregistrées</span>
              <div className="flex flex-wrap items-center gap-gutter-sm">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => editDraft(saved)}
                  className="font-label text-label-md text-light-on-surface-variant hover:text-light-on-surface"
                >
                  Annuler les modifications
                </button>
                <button type="button" onClick={handleSave} disabled={saving} className={primaryButton}>
                  {saving ? 'Enregistrement...' : 'Enregistrer la configuration'}
                </button>
              </div>
            </div>
          )}
          <FeedbackLine feedback={feedback} />
        </div>
      )}

      <div id="config-panel" role="tabpanel" aria-labelledby={`config-tab-${current}`} className="flex flex-col gap-gutter-xl">
        {current === 'preferences' && (
          <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-gutter-lg">
            <h2 className="font-headline text-headline-sm">Apparence</h2>
            <ThemePicker />
            <p className="font-body text-body-sm text-light-on-surface-variant">
              Le thème s’applique immédiatement à toute l’application. « Système » suit les réglages de votre appareil.
            </p>
          </section>
        )}
        {current === 'sources' && (
          <SourcesSection
            refreshing={isRefreshing}
            onOpenProfile={id => {
              setProfileId(id);
              changeSection('agents');
              document.getElementById('config-tab-agents')?.focus();
            }}
            settings={settings}
            dirty={dirty}
            state={state}
            tickets={tickets}
            savedSecrets={savedSecrets}
            onSettings={show}
            onSaved={onSaved}
            onSecretsChanged={loadSecrets}
          />
        )}
        {current === 'agents' && (
          <AgentsSection
            refreshing={isRefreshing}
            profileId={profileId}
            onProfileSelect={setProfileId}
            tickets={tickets}
            settings={settings}
            draft={parsedDraft}
            draftMode={draftMode}
            canEdit={Boolean(parsedDraft) && !saving}
            dirty={dirty}
            onModeSelect={selectMode}
            onPromptChange={editPrompt}
            onEdit={value => editDraft(JSON.stringify(value, null, 2))}
          />
        )}
        {current === 'workflows' && (
          <Suspense fallback={<p>Chargement de l’éditeur YAML…</p>}>
            <WorkflowsSection draft={parsedDraft} tickets={tickets} saving={saving}
              onChange={workflows_yaml => editDraft(JSON.stringify({ ...parsedDraft, workflows_yaml }, null, 2))} />
          </Suspense>
        )}
        {current === 'mcp' && (
          <McpSection
            draft={parsedDraft}
            savedSecrets={savedSecrets}
            onDraft={(value) => editDraft(JSON.stringify(value, null, 2))}
          />
        )}
        {current === 'secrets' && <SecretsSection savedSecrets={savedSecrets} onSecretsChanged={loadSecrets} />}
        {current === 'advanced' && <AdvancedSection draft={jsonDraft} disabled={!settings} onDraftChange={editDraft} />}
      </div>
    </main>
  );
}
