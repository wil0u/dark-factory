// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import * as apiModule from './api';
import { ResumeSessions } from './components/ticket/ResumeSessions';
import { SourcesSection } from './views/configuration/SourcesSection';
import type { FactoryState, Settings } from './types/factory';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('migrates historical tags, selects a configured profile, deletes and validates rules', async () => {
  const settings: Settings = {
    execution_mode: 'local', profiles: [{ id: 'claude', command: ['claude-agent-acp'] }, { id: 'reviewer', command: ['claude-agent-acp'] }],
    sources: [{ id: 'app', repository: '/repo', source_config: '/workflow', profile: 'claude', auto_approve_labels: ['legacy'] }],
  };
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async (_path, method, body) => method === 'PUT' ? body : {});
  const state = { sources: [{ id: 'app', forbidden_auto_launch_tags: ['ready'] }] } as FactoryState;
  const user = userEvent.setup();
  render(<SourcesSection settings={settings} dirty={false} state={state} tickets={[]} savedSecrets={[]}
    onSettings={() => {}} onSaved={() => {}} onSecretsChanged={() => {}} />);
  await user.click(screen.getByRole('button', { name: 'Modifier les tags de démarrage automatique pour app' }));
  expect(screen.getByText(/déjà tagués et éligibles/)).toBeTruthy();
  await user.selectOptions(screen.getByLabelText('Profil de la règle 1 pour app'), 'reviewer');
  await user.click(screen.getByRole('button', { name: '+ Ajouter une règle' }));
  await user.type(screen.getByLabelText('Tag de la règle 2 pour app'), 'READY');
  expect(screen.getByRole('alert').textContent).toContain('éligibilité');
  expect((screen.getByRole('button', { name: 'Enregistrer' }) as HTMLButtonElement).disabled).toBe(true);
  await user.click(screen.getAllByRole('button', { name: 'Supprimer' })[1]);
  await user.click(screen.getByRole('button', { name: 'Enregistrer' }));
  expect(api).toHaveBeenCalledWith('/settings', 'PUT', expect.objectContaining({
    sources: [expect.objectContaining({ auto_approve_labels: [], auto_launch_rules: [{ tag: 'legacy', profile: 'reviewer' }] })],
  }));
});

const available = [
  { run_id: 'latest', session_id: 'latest-id', date: '2026-12-20', status: 'failed', profile_id: 'claude', targets: ['zed', 'zed_terminal', 'claude_code', 'acp_id'], unavailable: null },
  { run_id: 'historical', session_id: 'original-exact-id', date: '2026-12-19', status: 'awaiting_review', profile_id: 'reviewer', targets: ['zed', 'zed_terminal', 'vscode', 'claude_code', 'acp_id'], unavailable: null },
];

it('hides empty histories and collapses the session controls by default', async () => {
  const api = vi.spyOn(apiModule, 'api').mockResolvedValue(available);
  const view = render(<ResumeSessions issueId="ticket" version="before" />);
  expect(await screen.findByRole('button', { name: 'Reprendre la session ACP', expanded: false })).toBeTruthy();
  expect(screen.queryByRole('combobox', { name: 'Session ACP' })).toBeNull();
  api.mockResolvedValue([]);
  view.rerender(<ResumeSessions issueId="ticket" version="after" />);
  expect(screen.queryByRole('region', { name: 'Reprendre la session ACP' })).toBeNull();
});

it('opens the selected historical session in VS Code without copying', async () => {
  const user = userEvent.setup();
  const clipboard = vi.spyOn(navigator.clipboard, 'writeText');
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async path => path.endsWith('/sessions') ? available : {
    session_id: 'original-exact-id', instructions: 'Ouverture demandée à VS Code.',
  });
  render(<ResumeSessions issueId="ticket" version="failed" />);
  await user.click(await screen.findByRole('button', { name: 'Reprendre la session ACP' }));
  await user.selectOptions(await screen.findByRole('combobox', { name: 'Session ACP' }), 'historical');
  await user.click(screen.getByRole('button', { name: 'Reprendre dans VS Code' }));
  expect(api).toHaveBeenLastCalledWith('/runs/historical/resume-session', 'POST', { target: 'vscode' });
  expect(screen.getByRole('status').textContent).toContain('Ouverture demandée à VS Code.');
  expect(clipboard).not.toHaveBeenCalled();
});

it('selects the latest available session and copies the exact historical Claude command', async () => {
  const user = userEvent.setup();
  const write = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path) => {
    if (path.endsWith('/sessions')) return available;
    return { session_id: 'original-exact-id', command: "Set-Location -LiteralPath 'C:\\work'\nclaude-agent-acp --cli --resume 'original-exact-id'" };
  });
  render(<ResumeSessions issueId="ticket" version="failed" />);
  await user.click(await screen.findByRole('button', { name: 'Reprendre la session ACP' }));
  const picker = await screen.findByRole('combobox', { name: 'Session ACP' });
  expect((picker as HTMLSelectElement).value).toBe('latest');
  await user.selectOptions(picker, 'historical');
  await user.click(screen.getByRole('button', { name: 'Copier la commande Claude Code' }));
  expect(api).toHaveBeenCalledWith('/runs/historical/resume-session', 'POST', { target: 'claude_code' });
  expect(write).toHaveBeenCalledWith(expect.stringContaining("--resume 'original-exact-id'"));
  expect(screen.getByRole('status').textContent).toContain('copiée');
  await user.click(screen.getByRole('button', { name: 'Copier l’identifiant ACP' }));
  expect(api).toHaveBeenLastCalledWith('/runs/historical/resume-session', 'POST', { target: 'acp_id' });
});

it('guides Zed import and reports unavailable histories without offering unsupported actions', async () => {
  const user = userEvent.setup();
  vi.spyOn(apiModule, 'api').mockImplementation(async path => path.endsWith('/sessions') ? available : {
    session_id: 'latest-id', title: 'Conversation', instructions: 'Thread History → Import Threads',
  });
  const view = render(<ResumeSessions issueId="ticket" version="1" />);
  await user.click(await screen.findByRole('button', { name: 'Reprendre la session ACP' }));
  await user.click(await screen.findByRole('button', { name: 'Reprendre dans Zed' }));
  expect(screen.getByRole('status').textContent).toContain('Thread History → Import Threads');
  vi.mocked(apiModule.api).mockResolvedValue([{ ...available[0], targets: ['acp_id'], unavailable: 'Agent incompatible avec session/list.' }]);
  view.rerender(<ResumeSessions issueId="ticket" version="2" />);
  expect(await screen.findByText('Agent incompatible avec session/list.')).toBeTruthy();
  const section = screen.getByRole('region', { name: 'Reprendre la session ACP' });
  expect(within(section).queryByRole('button', { name: 'Reprendre dans Zed' })).toBeNull();
  expect(within(section).queryByRole('button', { name: 'Zed + terminal de reprise' })).toBeNull();
  expect(within(section).getByRole('button', { name: 'Copier l’identifiant ACP' })).toBeTruthy();
});

it('opens Zed and a resume terminal for the selected session without copying or importing', async () => {
  const user = userEvent.setup();
  const clipboard = vi.spyOn(navigator.clipboard, 'writeText');
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async path => path.endsWith('/sessions') ? available : {
    session_id: 'original-exact-id', instructions: 'Zed et terminal de reprise ouverts.',
  });
  render(<ResumeSessions issueId="ticket" version="failed" />);
  await user.click(await screen.findByRole('button', { name: 'Reprendre la session ACP' }));
  await user.selectOptions(await screen.findByRole('combobox', { name: 'Session ACP' }), 'historical');
  await user.click(screen.getByRole('button', { name: 'Zed + terminal de reprise' }));
  expect(api).toHaveBeenLastCalledWith('/runs/historical/resume-session', 'POST', { target: 'zed_terminal' });
  expect(screen.getByRole('status').textContent).toContain('Zed et terminal de reprise ouverts.');
  expect(screen.getByRole('status').textContent).toContain('original-exact-id');
  expect(clipboard).not.toHaveBeenCalled();
});

it('reports a failed terminal launch and allows retrying', async () => {
  const user = userEvent.setup();
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async path => path.endsWith('/sessions') ? available : {});
  render(<ResumeSessions issueId="ticket" version="failed" />);
  await user.click(await screen.findByRole('button', { name: 'Reprendre la session ACP' }));
  const button = await screen.findByRole('button', { name: 'Zed + terminal de reprise' });
  api.mockRejectedValueOnce(new Error('Zed est ouvert, mais le terminal de reprise n’a pas pu démarrer.'));
  await user.click(button);
  expect(screen.getByRole('alert').textContent).toContain('le terminal de reprise');
  api.mockResolvedValueOnce({ session_id: 'latest-id', instructions: 'Zed et terminal de reprise ouverts.' });
  await user.click(button);
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.getByRole('status').textContent).toContain('Zed et terminal de reprise ouverts.');
});

it('assigns a workflow without replacing the source connection or direct agent', async () => {
  const settings: Settings = {
    execution_mode: 'local', profiles: [{ id: 'dev', command: ['dev'] }],
    sources: [{ id: 'app', repository: '/repo', source_config: '/workflow', profile: 'dev' }],
  };
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async (_path, method, body) => method === 'PUT' ? body : {});
  const state = { sources: [{ id: 'app' }], workflows: ['checks'] } as FactoryState;
  render(<SourcesSection settings={settings} dirty={false} state={state} tickets={[]} savedSecrets={[]}
    onSettings={() => {}} onSaved={() => {}} onSecretsChanged={() => {}} />);
  await userEvent.setup().selectOptions(screen.getByLabelText('Lancement par défaut pour app'), 'checks');
  expect(api).toHaveBeenCalledWith('/settings', 'PUT', {
    ...settings, sources: [{ ...settings.sources[0], default_workflow: 'checks' }],
  });
});
