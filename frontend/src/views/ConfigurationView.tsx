import { useMemo, useState } from 'react';
import {
  DiagnosticCheck,
  ExecutionMode,
  FactoryConfig,
  SourceConnection,
} from '../types/factory';

interface ConfigurationViewProps {
  config: FactoryConfig;
  onChangeMode: (mode: ExecutionMode) => void;
  onSaveJson: (jsonText: string) => { ok: boolean; error?: string };
  onVerifySource: (sourceName: SourceConnection['name']) => void;
  onSaveSecret: (name: string, value: string) => void;
  onRunDiagnostics: () => void;
  isRunningDiagnostics: boolean;
  verifyingSource: SourceConnection['name'] | null;
  onRefresh: () => void;
  isRefreshing: boolean;
}

export function ConfigurationView({
  config,
  onChangeMode,
  onSaveJson,
  onVerifySource,
  onSaveSecret,
  onRunDiagnostics,
  isRunningDiagnostics,
  verifyingSource,
  onRefresh,
  isRefreshing,
}: ConfigurationViewProps) {
  const [jsonDraft, setJsonDraft] = useState(config.jsonText);
  const [jsonFeedback, setJsonFeedback] = useState<{
    type: 'success' | 'error';
    message: string;
  } | null>(null);

  const [secretName, setSecretName] = useState('gitlab-personal');
  const [secretValue, setSecretValue] = useState('glpat-xxxxxxxxxxxx');
  const [savedSecretRef, setSavedSecretRef] = useState('keyring:gitlab-personal');

  const handleModeClick = (mode: ExecutionMode) => {
    onChangeMode(mode);
    try {
      const parsed = JSON.parse(jsonDraft);
      parsed.executionMode = mode;
      setJsonDraft(JSON.stringify(parsed, null, 2));
    } catch {
      // Keep draft untouched if user is currently editing invalid JSON
    }
  };

  const lineCount = useMemo(() => {
    const count = jsonDraft.split('\n').length;
    return Math.max(12, count);
  }, [jsonDraft]);

  const handleSaveConfigClick = () => {
    const res = onSaveJson(jsonDraft);
    if (res.ok) {
      setJsonFeedback({
        type: 'success',
        message: 'Configuration enregistrée dans ~/.config/dark-factory/config.json',
      });
    } else {
      setJsonFeedback({
        type: 'error',
        message: res.error || 'JSON invalide.',
      });
    }
  };

  const handleSaveSecretClick = () => {
    const trimmed = secretName.trim() || 'secret';
    onSaveSecret(trimmed, secretValue);
    setSavedSecretRef(`keyring:${trimmed}`);
  };

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-xl max-w-5xl">
      {/* En-tête de page */}
      <header className="flex flex-wrap items-start justify-between gap-gutter-xl">
        <div className="flex flex-col gap-gutter-xs">
          <span className="font-mono text-mono-xs text-light-primary tracking-wider uppercase">
            PARAMÈTRES DE L&apos;ATELIER
          </span>
          <h1 className="font-headline text-headline-lg text-light-on-surface text-balance">
            Votre environnement
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant text-pretty">
            Connectez vos boards, choisissez vos agents et votre mode d&apos;exécution.
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={isRefreshing}
          className="shrink-0 inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
        >
          <span
            className={`material-symbols-outlined text-[16px] ${
              isRefreshing ? 'animate-spin' : ''
            }`}
            aria-hidden="true"
          >
            refresh
          </span>
          <span>{isRefreshing ? 'Actualisation...' : 'Actualiser'}</span>
        </button>
      </header>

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
            Définissez le mode d&apos;isolation de l&apos;agent et la configuration JSON de vos dépôts et boards.
          </p>
        </div>

        {/* Sélecteur Mode d'exécution */}
        <div className="flex flex-col gap-gutter-sm">
          <span className="font-label text-label-md text-light-on-surface">
            Mode d&apos;exécution
          </span>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-md">
            <button
              type="button"
              onClick={() => handleModeClick('local')}
              className={`text-left p-gutter-md rounded flex items-start gap-gutter-sm transition-colors duration-100 ${
                config.executionMode === 'local'
                  ? 'border-2 border-light-primary bg-light-secondary-container/25'
                  : 'border border-light-outline-variant bg-light-surface-container-lowest hover:bg-light-surface-container-low'
              }`}
            >
              <span
                className={`material-symbols-outlined text-[18px] mt-0.5 shrink-0 ${
                  config.executionMode === 'local'
                    ? 'text-light-primary'
                    : 'text-light-on-surface-variant'
                }`}
                aria-hidden="true"
              >
                {config.executionMode === 'local'
                  ? 'radio_button_checked'
                  : 'radio_button_unchecked'}
              </span>
              <div className="flex flex-col gap-gutter-xs">
                <span className="font-title text-title-sm text-light-on-surface">
                  Local — worktrees Git
                </span>
                <span className="font-body text-body-sm text-light-on-surface-variant">
                  L&apos;agent travaille directement dans un worktree dédié sur votre poste.
                </span>
              </div>
            </button>

            <button
              type="button"
              onClick={() => handleModeClick('podman')}
              className={`text-left p-gutter-md rounded flex items-start gap-gutter-sm transition-colors duration-100 ${
                config.executionMode === 'podman'
                  ? 'border-2 border-light-primary bg-light-secondary-container/25'
                  : 'border border-light-outline-variant bg-light-surface-container-lowest hover:bg-light-surface-container-low'
              }`}
            >
              <span
                className={`material-symbols-outlined text-[18px] mt-0.5 shrink-0 ${
                  config.executionMode === 'podman'
                    ? 'text-light-primary'
                    : 'text-light-on-surface-variant'
                }`}
                aria-hidden="true"
              >
                {config.executionMode === 'podman'
                  ? 'radio_button_checked'
                  : 'radio_button_unchecked'}
              </span>
              <div className="flex flex-col gap-gutter-xs">
                <span className="font-title text-title-sm text-light-on-surface">
                  Isolé — Podman
                </span>
                <span className="font-body text-body-sm text-light-on-surface-variant">
                  Exécution confinée dans un conteneur sans racine.
                </span>
              </div>
            </button>
          </div>

          {/* Avertissement en mode local */}
          {config.executionMode === 'local' && (
            <div
              role="region"
              aria-label="Avertissement mode local"
              className="flex items-start gap-gutter-sm px-gutter-md py-gutter-sm rounded bg-status-attention-bg text-status-attention-fg"
            >
              <span
                className="material-symbols-outlined text-[18px] mt-0.5 shrink-0"
                aria-hidden="true"
              >
                warning
              </span>
              <p className="font-body text-body-sm">
                En mode local, l&apos;agent exécute les commandes sur votre machine dans le worktree du ticket. Relisez toujours le diff avant validation.
              </p>
            </div>
          )}
        </div>

        {/* Éditeur JSON monospace avec numéros de ligne */}
        <div className="flex flex-col gap-gutter-sm">
          <div className="flex items-center justify-between gap-gutter-md">
            <label htmlFor="json-config-editor" className="font-label text-label-md text-light-on-surface">
              Configuration JSON
            </label>
            <span className="font-mono text-mono-xs text-light-on-surface-variant">
              ~/.config/dark-factory/config.json
            </span>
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
              value={jsonDraft}
              onChange={(e) => {
                setJsonDraft(e.target.value);
                if (jsonFeedback) setJsonFeedback(null);
              }}
              spellCheck={false}
              rows={lineCount}
              className="p-gutter-md text-light-on-surface bg-transparent leading-relaxed flex-1 resize-y font-mono text-mono-xs focus:outline-none overflow-x-auto whitespace-pre"
            />
          </div>

          {jsonFeedback && (
            <div
              role="status"
              className={`px-gutter-md py-gutter-sm rounded font-body text-body-sm flex items-center gap-gutter-sm ${
                jsonFeedback.type === 'success'
                  ? 'bg-status-success-bg text-status-success-fg'
                  : 'bg-status-error-bg text-status-error-fg'
              }`}
            >
              <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                {jsonFeedback.type === 'success' ? 'check_circle' : 'error'}
              </span>
              <span>{jsonFeedback.message}</span>
            </div>
          )}

          <div className="flex items-center justify-end">
            <button
              type="button"
              onClick={handleSaveConfigClick}
              className="inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100"
            >
              <span>Enregistrer la configuration</span>
            </button>
          </div>
        </div>

        {/* Vérification par source */}
        <div className="flex flex-col gap-gutter-sm pt-gutter-md border-t border-light-outline-variant">
          <h3 className="font-title text-title-sm text-light-on-surface">
            Sources connectées
          </h3>
          <div className="divide-y divide-light-outline-variant border border-light-outline-variant rounded">
            {config.sources.map((src) => {
              const isVerifying = verifyingSource === src.name;
              return (
                <div
                  key={src.name}
                  className="p-gutter-md flex flex-wrap items-center justify-between gap-gutter-md"
                >
                  <div className="flex flex-col gap-gutter-xs">
                    <span className="font-mono text-mono-sm text-light-on-surface font-medium">
                      {src.name}
                    </span>
                    {src.connected ? (
                      <span className="font-body text-body-sm text-status-success-fg">
                        Connecté en tant que{' '}
                        <span className="font-mono text-mono-xs">{src.identity}</span> · Boards :{' '}
                        <span className="font-mono text-mono-xs">
                          {src.boards?.join(', ')}
                        </span>
                      </span>
                    ) : (
                      <span className="font-body text-body-sm text-status-error-fg">
                        {src.errorMessage} (
                        <span className="font-mono text-mono-xs">{src.secretRef}</span>)
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    disabled={isVerifying}
                    onClick={() => onVerifySource(src.name)}
                    className="shrink-0 inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-60"
                  >
                    {isVerifying
                      ? 'Vérification...'
                      : 'Vérifier la connexion et les boards'}
                  </button>
                </div>
              );
            })}
          </div>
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
              value={secretName}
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
              value={secretValue}
              onChange={(e) => setSecretValue(e.target.value)}
              className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-sm font-mono text-mono-sm text-light-on-surface focus:border-light-primary focus:outline-none"
            />
          </div>
          <div className="col-span-12 sm:col-span-3 flex justify-end">
            <button
              type="button"
              onClick={handleSaveSecretClick}
              className="w-full inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100"
            >
              <span>Enregistrer le secret</span>
            </button>
          </div>
        </div>

        {/* Confirmation d'enregistrement */}
        <div
          role="status"
          className="px-gutter-md py-gutter-sm rounded bg-status-success-bg text-status-success-fg font-body text-body-sm flex items-center gap-gutter-sm"
        >
          <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
            check_circle
          </span>
          <span>
            Secret enregistré. Référence :{' '}
            <span className="font-mono text-mono-xs font-medium">{savedSecretRef}</span>
          </span>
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
              Vérifiez la disponibilité des outils locaux requis par les worktrees et les agents.
            </p>
          </div>
          <button
            type="button"
            disabled={isRunningDiagnostics}
            onClick={onRunDiagnostics}
            className="shrink-0 inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-60"
          >
            <span>
              {isRunningDiagnostics ? 'Diagnostic en cours...' : 'Lancer le diagnostic'}
            </span>
          </button>
        </div>

        <ul className="divide-y divide-light-outline-variant border border-light-outline-variant rounded">
          {config.diagnostics.map((item: DiagnosticCheck) => (
            <li
              key={item.id}
              className="px-gutter-md py-gutter-sm flex flex-wrap items-center justify-between gap-gutter-md"
            >
              <span
                className={`font-body text-body-md font-medium ${
                  item.ok ? 'text-status-success-fg' : 'text-status-error-fg'
                }`}
              >
                {item.ok ? '✓' : '✕'} {item.label}
              </span>
              <span
                className={
                  item.ok
                    ? 'font-mono text-mono-xs text-light-on-surface-variant'
                    : 'font-body text-body-sm text-light-on-surface-variant'
                }
              >
                {item.detail}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}
