// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as apiModule from './api';
import { safeUrl } from './api';
import { TicketDetailPanel } from './components/TicketDetailPanel';
import type { DetailTab, Run, Ticket } from './types/factory';
import { activityEntries, parseUnifiedDiff } from './utils/formatters';
import { ConfigurationView } from './views/ConfigurationView';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const ticket: Ticket = {
  id: 'demo:1',
  source_id: 'demo',
  status: 'detected',
  run_id: null,
  eligible: true,
  issue: {
    identifier: 'DEMO-1',
    title: 'Une demande',
    description: '<script>danger()</script>',
    state: 'Ready',
    priority: 1,
    labels: [],
    url: 'https://board.example/ticket',
    board_url: null,
  },
};

const run: Run = {
  id: 'run1',
  issue_id: 'demo:1',
  source_id: 'demo',
  execution_mode: 'local',
  status: 'awaiting_review',
  attempt: 0,
  approved_at: null,
  started_at: '2026-12-12T11:00:00Z',
  finished_at: '2026-12-12T11:02:05Z',
  error: null,
  final_message: 'Prêt',
  validations: [],
  artifacts: null,
  workspace: null,
};

function renderPanel(props: Partial<Parameters<typeof TicketDetailPanel>[0]> = {}) {
  const onDecision = vi.fn(async () => true);
  let tab: DetailTab = 'ticket';
  const result = render(
    <TicketDetailPanel
      ticket={ticket}
      activeTab={tab}
      onTabChange={(value) => (tab = value)}
      globalExecutionMode="local"
      variant="tickets"
      busy={false}
      onDecision={onDecision}
      {...props}
    />
  );
  return { onDecision, ...result };
}

/** Serves a run and its diff to the panel, as the backend does. */
function serveRun(value: Run, diff = '') {
  return vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) =>
    path.endsWith('/diff') ? { text: diff, truncated: false } : { ...value, events: [] }
  );
}

describe('human decision surface', () => {
  it('only launches after an explicit click and renders descriptions as text', async () => {
    const { onDecision } = renderPanel();
    expect(onDecision).not.toHaveBeenCalled();
    expect(screen.getByText('<script>danger()</script>')).toBeTruthy();
    expect(document.querySelector('script')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Accepter et lancer/ }));
    expect(onDecision).toHaveBeenCalledWith(ticket, 'approve', undefined);
  });

  it('prevents launch when the ticket is no longer eligible', () => {
    renderPanel({ ticket: { ...ticket, eligible: false } });
    expect((screen.getByRole('button', { name: /Accepter et lancer/ }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/ne remplit pas les conditions/)).toBeTruthy();
  });

  it('requires a correction message and provides a separate review action', async () => {
    serveRun(run);
    const reviewing = { ...ticket, status: 'awaiting_review', run_id: 'run1' };
    const { onDecision } = renderPanel({ ticket: reviewing, runSummary: run });
    const correct = screen.getByRole('button', { name: /Demander une correction/ }) as HTMLButtonElement;
    expect(correct.disabled).toBe(true);
    await userEvent.type(screen.getByLabelText('Correction souhaitée'), 'Ajoute un test');
    await userEvent.click(correct);
    expect(onDecision).toHaveBeenCalledWith(reviewing, 'correct', 'Ajoute un test');
    await userEvent.click(screen.getByRole('button', { name: /Valider localement/ }));
    expect(onDecision).toHaveBeenCalledWith(reviewing, 'review', undefined);
  });

  it('starts fresh when a run from another mode is opened', async () => {
    const legacy = { ...run, status: 'failed', execution_mode: undefined };
    serveRun(legacy);
    const failed = { ...ticket, status: 'failed', run_id: 'run1' };
    const { onDecision } = renderPanel({ ticket: failed, runSummary: legacy });
    await userEvent.click(screen.getByRole('button', { name: /Nouveau lancement/ }));
    expect(onDecision).toHaveBeenCalledWith(failed, 'approve', undefined);
  });

  it('resumes a failed run of the current mode and cancels an active one', async () => {
    serveRun({ ...run, status: 'failed' });
    const failed = { ...ticket, status: 'failed', run_id: 'run1' };
    const first = renderPanel({ ticket: failed, runSummary: { ...run, status: 'failed' } });
    await userEvent.click(screen.getByRole('button', { name: /Reprendre/ }));
    expect(first.onDecision).toHaveBeenCalledWith(failed, 'resume', undefined);
    first.unmount();

    const running = { ...ticket, status: 'running', run_id: 'run1' };
    const second = renderPanel({ ticket: running, runSummary: { ...run, status: 'running' } });
    await userEvent.click(screen.getByRole('button', { name: /Annuler l'exécution/ }));
    expect(second.onDecision).toHaveBeenCalledWith(running, 'cancel', undefined);
  });

  it('loads the run and shows its branch, report and changed files', async () => {
    const api = serveRun(
      { ...run, workspace_removed: true, artifacts: { branch: 'dark-factory/task' } },
      'diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new\n'
    );
    const reviewing = { ...ticket, status: 'awaiting_review', run_id: 'run1' };
    const { rerender } = renderPanel({ ticket: reviewing, runSummary: run, activeTab: 'resultat' });
    expect(await screen.findByText('dark-factory/task')).toBeTruthy();
    expect(screen.getByText(/Worktree nettoyé/)).toBeTruthy();
    expect(api).toHaveBeenCalledWith('/runs/run1');
    expect(api).toHaveBeenCalledWith('/runs/run1/diff');
    rerender(
      <TicketDetailPanel
        ticket={reviewing}
        runSummary={run}
        activeTab="diff"
        onTabChange={() => {}}
        globalExecutionMode="local"
        variant="tickets"
        busy={false}
        onDecision={vi.fn()}
      />
    );
    expect(screen.getByText('+1 -1')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Exporter le patch' }).getAttribute('href')).toBe(
      '/api/v1/runs/run1/artifacts/changes.patch'
    );
  });

  it('never relaunches a validated result from scratch, only corrects it (#12)', async () => {
    serveRun({ ...run, status: 'awaiting_review' });
    const reviewed = { ...ticket, status: 'reviewed', run_id: 'run1' };
    const { onDecision } = renderPanel({ ticket: reviewed, runSummary: run });
    expect(screen.queryByRole('button', { name: /Accepter et lancer|Nouveau lancement/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Valider localement/ })).toBeNull();
    await userEvent.type(screen.getByLabelText('Correction souhaitée'), 'Renomme la fonction');
    await userEvent.click(screen.getByRole('button', { name: /Demander une correction/ }));
    expect(onDecision).toHaveBeenCalledWith(reviewed, 'correct', 'Renomme la fonction');
  });

  it('rejects executable URL protocols', () => {
    expect(safeUrl('javascript:alert(1)')).toBeUndefined();
    expect(safeUrl('file:///C:/Windows')).toBeUndefined();
    expect(safeUrl('https://board.example/ticket')).toBe('https://board.example/ticket');
  });
});

describe('configuration', () => {
  it('synchronizes the mode selector with JSON and saves the selected backend', async () => {
    const saved = vi.fn();
    const initial = { execution_mode: 'local', sources: [], profiles: [] };
    const api = vi
      .spyOn(apiModule, 'api')
      .mockImplementation(async (_path: string, method?: string, body?: unknown) => (method === 'PUT' ? body : initial));
    render(<ConfigurationView state={null} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    const editor = (await screen.findByRole('textbox', { name: /Configuration de l'application/ })) as HTMLTextAreaElement;
    await waitFor(() => expect(editor.value).toContain('"execution_mode": "local"'));
    await userEvent.click(screen.getByRole('radio', { name: /Isolé — Podman/ }));
    expect(JSON.parse(editor.value).execution_mode).toBe('podman');
    expect((screen.getByRole('button', { name: 'Lancer le diagnostic' }) as HTMLButtonElement).disabled).toBe(true);
    await userEvent.click(screen.getByRole('button', { name: 'Enregistrer la configuration' }));
    expect(api).toHaveBeenCalledWith('/settings', 'PUT', { ...initial, execution_mode: 'podman' });
    expect(saved).toHaveBeenCalled();
  });

  it('only confirms a secret once the backend stored it', async () => {
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) =>
      path === '/settings' ? { execution_mode: 'local', sources: [], profiles: [] } : undefined
    );
    render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    expect(screen.queryByText(/Secret enregistré/)).toBeNull();
    await userEvent.type(screen.getByLabelText('Nom'), 'gitlab');
    await userEvent.type(screen.getByLabelText('Valeur'), 's3cret');
    await userEvent.click(screen.getByRole('button', { name: 'Enregistrer le secret' }));
    expect(api).toHaveBeenCalledWith('/secrets', 'POST', { name: 'gitlab', value: 's3cret' });
    expect(await screen.findByText(/keyring:gitlab/)).toBeTruthy();
    expect((screen.getByLabelText('Valeur') as HTMLInputElement).value).toBe('');
  });
});

describe('formatting run data', () => {
  it('logs readable actions instead of one line per streamed word', () => {
    const at = '2026-12-12T11:12:25Z';
    const update = (data: Record<string, unknown>) => ({ at, event: 'agent_update', data });
    expect(
      activityEntries([
        { at, event: 'session_started' },
        update({ sessionUpdate: 'agent_message_chunk', content: { text: 'mot' } }),
        update({ sessionUpdate: 'tool_call', toolCallId: 't1', title: 'Terminal' }),
        update({ sessionUpdate: 'tool_call_update', toolCallId: 't1', title: 'python -m unittest' }),
        update({ sessionUpdate: 'tool_call_update', toolCallId: 't1' }),
        update({ sessionUpdate: 'tool_call_update', toolCallId: 't1', status: 'completed' }),
        { at, event: 'validation_completed', command: ['pytest', '-q'], exit_code: 1 },
      ]).map((entry) => [entry.text, entry.tone])
    ).toEqual([
      ['Agent démarré', 'default'],
      ['Terminal', 'info'],
      ['python -m unittest', 'default'],
      ['✓ python -m unittest', 'success'],
      ['✕ pytest -q', 'error'],
    ]);
  });

  it('splits a format-patch export into files', () => {
    const patch = [
      'From abc Mon Sep 17 00:00:00 2001',
      'Subject: [PATCH] change',
      '---',
      ' a.txt | 2 +-',
      '',
      'diff --git a/a.txt b/a.txt',
      'index 1..2 100644',
      '--- a/a.txt',
      '+++ b/a.txt',
      '@@ -1,2 +1,2 @@',
      ' keep',
      '-old',
      '+new',
      'diff --git a/new.txt b/new.txt',
      'new file mode 100644',
      '--- /dev/null',
      '+++ b/new.txt',
      '@@ -0,0 +1 @@',
      '+hello',
      '-- ',
      '2.47.0',
    ].join('\n');
    const files = parseUnifiedDiff(patch);
    expect(files.map((f) => [f.path, f.additions, f.deletions])).toEqual([
      ['a.txt', 1, 1],
      ['new.txt', 1, 0],
    ]);
    expect(files[0].lines.map((l) => l.type)).toEqual(['hunk', 'context', 'del', 'add']);
  });
});
