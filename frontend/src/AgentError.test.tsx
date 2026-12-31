// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import * as apiModule from './api';
import { AgentError, AuthenticationHelp } from './components/AgentError';
import { AgentsSection } from './views/configuration/AgentsSection';
import type { AgentAuthentication, Settings } from './types/factory';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const required: AgentAuthentication = {
  profile_id: 'claude', status: 'required', checked_at: '2026-12-18T10:00:00Z',
  message: 'Claude n’est pas connecté.', shell: 'PowerShell',
  login_command: "& 'C:\\Program Files\\nodejs\\node.exe' 'adapter.js' '--cli' 'auth' 'login'",
};
const connected: AgentAuthentication = {
  ...required, status: 'authenticated', message: 'Connexion Claude disponible. Vous pouvez relancer votre tâche.',
};

it('guides a logged-out user, copies the exact command and rechecks without relaunching work', async () => {
  const user = userEvent.setup();
  const copy = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
  const call = vi.spyOn(apiModule, 'api').mockResolvedValueOnce(required).mockResolvedValueOnce(connected);
  render(<AgentError sourceId="source/app" error={{ code: 'agent_auth_required', message: 'English upstream error' }} />);
  expect(screen.queryByText('English upstream error')).toBeNull();
  expect(await screen.findByText('Claude n’est pas connecté.')).toBeTruthy();
  expect(screen.getByText(required.login_command!)).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Copier la commande de connexion' }));
  expect(copy).toHaveBeenCalledWith(required.login_command);
  await user.click(screen.getByRole('button', { name: 'Vérifier la connexion' }));
  expect(await screen.findByText(connected.message)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Copier la commande de connexion' })).toBeNull();
  expect(call.mock.calls).toEqual([
    ['/sources/source%2Fapp/authentication'], ['/sources/source%2Fapp/authentication'],
  ]);
});

it('keeps the command available when clipboard access fails', async () => {
  const user = userEvent.setup();
  vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'));
  render(<AuthenticationHelp profileId="claude" initial={required} />);
  await user.click(screen.getByRole('button', { name: 'Copier la commande de connexion' }));
  expect(await screen.findByText(/Copie indisponible/)).toBeTruthy();
  expect(screen.getByText(required.login_command!)).toBeTruthy();
});

it('does not present an unavailable check as a successful connection', async () => {
  vi.spyOn(apiModule, 'api').mockRejectedValue(new Error('offline'));
  render(<AgentError sourceId="source" error={{ code: 'agent_auth_required', message: 'auth' }} />);
  expect(await screen.findByText(/Vérification indisponible/)).toBeTruthy();
  expect(screen.queryByText(connected.message)).toBeNull();
  expect(screen.queryByRole('button', { name: 'Copier la commande de connexion' })).toBeNull();
});

it('preserves other errors without probing authentication', () => {
  const call = vi.spyOn(apiModule, 'api');
  render(<AgentError sourceId="source" error={{ code: 'hook_failed', message: 'Validation en échec' }} />);
  expect(screen.getByRole('alert').textContent).toBe('Validation en échec');
  expect(call).not.toHaveBeenCalled();
});

const settings: Settings = {
  execution_mode: 'local', sources: [{ id: 's', source_config: '/w', repository: '/repo', profile: 'claude' }],
  profiles: [{ id: 'claude', command: ['claude-agent-acp'] }],
};

it('doctor reports missing authentication and updates its summary after reconnecting', async () => {
  const user = userEvent.setup();
  vi.spyOn(apiModule, 'api').mockResolvedValueOnce({}).mockResolvedValueOnce({
    ready: false, authentication_verified: false,
    checks: [{ name: 'claude', ready: true }, {
      name: 'claude · connexion', kind: 'authentication', ready: false, optional: false,
      message: required.message, authentication: required,
    }],
  }).mockResolvedValueOnce(connected);
  render(<AgentsSection onEdit={() => {}} settings={settings} draft={settings} draftMode="local" canEdit dirty={false} onModeSelect={() => {}} onPromptChange={() => {}} />);
  await user.click(screen.getByRole('button', { name: 'Lancer le diagnostic' }));
  expect(await screen.findByText(/Environnement incomplet/)).toBeTruthy();
  expect(screen.getByText(required.message)).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Vérifier la connexion' }));
  await waitFor(() => expect(screen.getByText('Environnement prêt.')).toBeTruthy());
  expect(screen.queryByText(/Environnement incomplet/)).toBeNull();
});

it('doctor labels unsupported authentication checks as unverified', async () => {
  const user = userEvent.setup();
  vi.spyOn(apiModule, 'api').mockResolvedValueOnce({}).mockResolvedValue({
    ready: true, authentication_verified: false,
    checks: [{ name: 'dcode · connexion', kind: 'authentication', ready: false, optional: true,
      authentication: { ...required, profile_id: 'dcode', status: 'unknown', login_command: null,
        message: 'Connexion non vérifiée.' } }],
  });
  render(<AgentsSection onEdit={() => {}} settings={settings} draft={settings} draftMode="local" canEdit dirty={false} onModeSelect={() => {}} onPromptChange={() => {}} />);
  await user.click(screen.getByRole('button', { name: 'Lancer le diagnostic' }));
  expect(await screen.findByText(/certaines connexions restent à vérifier/)).toBeTruthy();
  expect(screen.queryByText('Environnement prêt.')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Copier la commande de connexion' })).toBeNull();
});
