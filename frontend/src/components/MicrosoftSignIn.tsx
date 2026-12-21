import { useEffect, useRef, useState } from 'react';
import { api } from '../api';

interface Started {
  login_id: string;
  user_code: string;
  verification_uri: string;
  expires_in: number;
  interval: number;
}

type State =
  | { type: 'idle' }
  | { type: 'starting' }
  | { type: 'waiting'; login: Started }
  | { type: 'done' }
  | { type: 'error'; message: string };

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * Sign-in with the user's Microsoft 365 account (device code): the server keeps the device code
 * and saves the refresh token in the vault under `tokenName`; this page only shows the code to type.
 */
export function MicrosoftSignIn({
  tenant,
  clientId,
  tokenName,
  disabled,
  onSignedIn,
}: {
  tenant: string;
  clientId: string;
  tokenName: string;
  disabled: boolean;
  onSignedIn: () => void;
}) {
  const [state, setState] = useState<State>({ type: 'idle' });
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const poll = (login: Started, interval: number) => {
    timer.current = window.setTimeout(async () => {
      try {
        const { status } = await api<{ status: string }>(`/microsoft/login/${encodeURIComponent(login.login_id)}`, 'POST');
        if (status === 'done') {
          setState({ type: 'done' });
          onSignedIn();
        } else if (status === 'expired') setState({ type: 'error', message: 'Code expiré : relancez la connexion.' });
        else if (status === 'denied') setState({ type: 'error', message: 'Connexion refusée sur la page Microsoft.' });
        else poll(login, status === 'slow_down' ? interval + 5 : interval);
      } catch (e) {
        setState({ type: 'error', message: message(e) });
      }
    }, interval * 1000);
  };

  const start = async () => {
    window.clearTimeout(timer.current);
    setState({ type: 'starting' });
    try {
      const login = await api<Started>('/microsoft/login', 'POST', {
        tenant: tenant.trim() || 'organizations',
        client_id: clientId.trim(),
        token_name: tokenName.trim(),
      });
      setState({ type: 'waiting', login });
      window.open(login.verification_uri, '_blank', 'noopener');
      poll(login, login.interval);
    } catch (e) {
      setState({ type: 'error', message: message(e) });
    }
  };

  return (
    <div className="flex flex-col gap-gutter-xs">
      <button
        type="button"
        disabled={disabled || state.type === 'starting'}
        onClick={start}
        className="self-start inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-60"
      >
        {state.type === 'waiting' ? 'Recommencer la connexion' : 'Se connecter à Microsoft 365'}
      </button>
      {state.type === 'waiting' && (
        <span role="status" className="font-body text-body-sm text-light-on-surface">
          Sur{' '}
          <a href={state.login.verification_uri} target="_blank" rel="noreferrer" className="underline">
            {state.login.verification_uri}
          </a>
          , saisissez le code <span className="font-mono text-mono-sm font-semibold">{state.login.user_code}</span> puis
          connectez-vous. En attente…
        </span>
      )}
      {state.type === 'done' && (
        <span role="status" className="font-body text-body-sm text-status-success-fg">
          ✓ Connecté : le jeton est enregistré dans le coffre.
        </span>
      )}
      {state.type === 'error' && (
        <span role="alert" className="font-body text-body-sm text-status-error-fg">
          {state.message}
        </span>
      )}
    </div>
  );
}
