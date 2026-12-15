import { useState } from 'react';
import { api } from '../../api';
import { technicalInput } from '../../components/AddSourceForm';
import type { SavedSecret } from '../../types/factory';
import { FeedbackLine, Section, message, type Feedback } from './shared';

export function SecretsSection({ savedSecrets, onSecretsChanged }: { savedSecrets: SavedSecret[]; onSecretsChanged: () => void }) {
  const [secretName, setSecretName] = useState('');
  const [secretValue, setSecretValue] = useState('');
  const [secretFeedback, setSecretFeedback] = useState<Feedback>(null);

  const saveSecret = async () => {
    const name = secretName.trim();
    try {
      await api('/secrets', 'POST', { name, value: secretValue });
      setSecretValue('');
      setSecretFeedback({ type: 'success', message: `Secret enregistré. Référence : keyring:${name}` });
      onSecretsChanged();
    } catch (e) {
      setSecretFeedback({ type: 'error', message: message(e) });
    }
  };

  return (
    <Section
      id="sec-secrets"
      title="Coffre de secrets"
      description="Les valeurs sont enregistrées dans le coffre système et ne sont jamais relues par l'interface."
    >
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
    </Section>
  );
}
