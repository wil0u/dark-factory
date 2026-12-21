import { useEffect, useState } from 'react';
import { api } from '../api';
import type { AgentAuthentication, PublicError } from '../types/factory';
import { secondaryButton } from './ticket/buttons';

/** Read-only checks; the user keeps control of the external agent's login. */
export function AuthenticationHelp({ sourceId, profileId, initial, onChecked }: {
  sourceId?: string;
  profileId?: string;
  initial?: AgentAuthentication;
  onChecked?: (value: AgentAuthentication) => void;
}) {
  const [connection, setConnection] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState('');
  const path = sourceId && !profileId
    ? `/sources/${encodeURIComponent(sourceId)}/authentication`
    : `/profiles/${encodeURIComponent(profileId ?? '')}/authentication`;

  useEffect(() => {
    let alive = true;
    setConnection(initial);
    setFeedback('');
    if (initial) { setBusy(false); return; }
    setBusy(true);
    api<AgentAuthentication>(path)
      .then((value) => { if (alive) setConnection(value); })
      .catch(() => { if (alive) setFeedback('Vérification indisponible. Consultez Configuration › Agents.'); })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [path, initial]);

  const check = async () => {
    setBusy(true);
    setFeedback('');
    try {
      const value = await api<AgentAuthentication>(path);
      setConnection(value);
      onChecked?.(value);
    } catch {
      setFeedback('Vérification indisponible. Consultez Configuration › Agents.');
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(connection!.login_command!);
      setFeedback('Commande copiée. Collez-la dans votre terminal.');
    } catch {
      setFeedback('Copie indisponible : sélectionnez et copiez la commande affichée.');
    }
  };

  return (
    <div className="flex flex-col gap-gutter-sm font-body text-body-sm">
      {connection && (
        <p className={connection.status === 'authenticated' ? 'text-status-success-fg' : ''}>
          {connection.message}
        </p>
      )}
      {connection?.login_command && connection.status !== 'authenticated' && (
        <>
          <p>Dans {connection.shell}, exécutez cette commande et terminez la connexion dans le navigateur :</p>
          <pre className="p-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low text-light-on-surface font-mono text-mono-xs whitespace-pre-wrap break-all select-text">
            {connection.login_command}
          </pre>
          <p>Revenez ensuite vérifier la connexion, puis relancez le ticket ou le plan.</p>
        </>
      )}
      <div className="flex flex-wrap gap-gutter-sm">
        {connection?.login_command && connection.status !== 'authenticated' && (
          <button type="button" className={secondaryButton} onClick={copy}>Copier la commande de connexion</button>
        )}
        <button type="button" className={secondaryButton} disabled={busy} onClick={check}>
          {busy ? 'Vérification en cours…' : 'Vérifier la connexion'}
        </button>
      </div>
      <p role="status" aria-live="polite">{feedback || (busy ? 'Vérification de la connexion de l’agent…' : '')}</p>
    </div>
  );
}

export function AgentError({ error, sourceId, profileId }: { error: PublicError; sourceId: string; profileId?: string }) {
  const auth = error.code === 'agent_auth_required';
  return (
    <div role="alert" className="p-gutter-md rounded bg-light-error-container text-light-on-error-container font-body text-body-sm break-words flex flex-col gap-gutter-sm">
      <p>{auth ? 'L’agent demande une authentification. Vérifiez sa connexion avant de relancer.' : error.message}</p>
      {auth && <AuthenticationHelp key={profileId || sourceId} sourceId={sourceId} profileId={profileId} />}
    </div>
  );
}
