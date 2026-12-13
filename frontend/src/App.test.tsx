// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { activityEntries, Configuration, TicketDetail } from './App';
import * as apiModule from './api';
import { safeUrl, type Ticket } from './api';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const ticket: Ticket = { id: 'demo:1', source_id: 'demo', status: 'detected', run_id: null, eligible: true,
  issue: { identifier: 'DEMO-1', title: 'Une demande', description: '<script>danger()</script>',
    state: 'Ready', priority: 1, labels: [], url: 'https://board.example/ticket', board_url: null } };

describe('human decision surface', () => {
  it('only launches after an explicit click and renders descriptions as text', async () => {
    const act = vi.fn();
    render(<TicketDetail ticket={ticket} run={null} diff="" act={act} busy={false} />);
    expect(act).not.toHaveBeenCalled();
    expect(screen.getByText('<script>danger()</script>')).toBeTruthy();
    expect(document.querySelector('script')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Accepter et lancer/ }));
    expect(act).toHaveBeenCalledWith('approve');
  });
  it('prevents launch when the ticket is no longer eligible', () => {
    render(<TicketDetail ticket={{ ...ticket, eligible: false }} run={null} diff="" act={vi.fn()} busy={false} />);
    expect((screen.getByRole('button', { name: /Accepter et lancer/ }) as HTMLButtonElement).disabled).toBe(true);
  });
  it('requires a correction message and provides a separate review action', async () => {
    const act = vi.fn();
    render(<TicketDetail ticket={{ ...ticket, status: 'awaiting_review' }} run={{ execution_mode: 'local', final_message: 'Ready' }} diff="" act={act} busy={false} />);
    expect((screen.getByRole('button', { name: /Demander une correction/ }) as HTMLButtonElement).disabled).toBe(true);
    await userEvent.click(screen.getByRole('button', { name: /Valider localement/ }));
    expect(act).toHaveBeenCalledWith('review');
  });
  it('rejects executable URL protocols', () => {
    expect(safeUrl('javascript:alert(1)')).toBeUndefined();
    expect(safeUrl('file:///C:/Windows')).toBeUndefined();
    expect(safeUrl('https://board.example/ticket')).toBe('https://board.example/ticket');
  });
  it('starts fresh when a legacy Podman run is opened in local mode', async () => {
    const act = vi.fn();
    render(<TicketDetail ticket={{ ...ticket, status: 'failed' }} run={{ id: 'legacy' }} diff="" act={act} busy={false} executionMode="local" />);
    await userEvent.click(screen.getByRole('button', { name: /Nouveau lancement dans le mode actuel/ }));
    expect(act).toHaveBeenCalledWith('approve');
    expect(screen.getByText(/l’agent agit sur votre machine/)).toBeTruthy();
  });
  it('shows worktree metadata and keeps the branch visible after cleanup', async () => {
    render(<TicketDetail ticket={ticket} run={{ execution_mode: 'local', workspace_removed: true, artifacts: { branch: 'dark-factory/task' } }} diff="" act={vi.fn()} busy={false} />);
    await userEvent.click(screen.getByRole('tab', { name: 'résultat' }));
    expect(screen.getByText('Branche : dark-factory/task')).toBeTruthy();
    expect(screen.getByText(/Worktree nettoyé/)).toBeTruthy();
  });
  it('synchronizes the mode selector with JSON and saves the selected backend', async () => {
    const saved = vi.fn();
    const initial = { execution_mode: 'local', sources: [], profiles: [] };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (_path, method, body) =>
      method === 'PUT' ? body : initial);
    render(<Configuration onSaved={saved} />);
    const selector = await screen.findByRole('combobox', { name: 'Mode d’exécution' });
    await userEvent.selectOptions(selector, 'podman');
    const editor = screen.getByRole('textbox', { name: 'Configuration de l’application' }) as HTMLTextAreaElement;
    expect(JSON.parse(editor.value).execution_mode).toBe('podman');
    expect((screen.getByRole('button', { name: 'Lancer le diagnostic' }) as HTMLButtonElement).disabled).toBe(true);
    await userEvent.click(screen.getByRole('button', { name: 'Enregistrer la configuration' }));
    expect(api).toHaveBeenCalledWith('/settings', 'PUT', { ...initial, execution_mode: 'podman' });
    expect(saved).toHaveBeenCalled();
  });
  it('logs readable actions instead of one line per streamed word', () => {
    const at = '2026-12-12T11:12:25Z';
    const update = (data: any) => ({ at, event: 'agent_update', data });
    expect(activityEntries([
      { at, event: 'session_started' },
      update({ sessionUpdate: 'agent_message_chunk', content: { text: 'mot' } }),
      update({ sessionUpdate: 'tool_call', toolCallId: 't1', title: 'Terminal' }),
      update({ sessionUpdate: 'tool_call_update', toolCallId: 't1', title: 'python -m unittest' }),
      update({ sessionUpdate: 'tool_call_update', toolCallId: 't1' }),
      update({ sessionUpdate: 'tool_call_update', toolCallId: 't1', status: 'completed' }),
      { at, event: 'validation_completed', command: ['pytest', '-q'], exit_code: 1 },
    ]).map(entry => entry.label)).toEqual([
      'Agent démarré', 'Terminal', 'python -m unittest', '✓ python -m unittest', '✕ pytest -q',
    ]);
  });
});
