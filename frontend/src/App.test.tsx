// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as apiModule from './api';
import { safeUrl } from './api';
import { TicketDetailPanel } from './components/TicketDetailPanel';
import { LayoutProvider } from './components/Layout';
import { MobileNav, Sidebar } from './components/Sidebar';
import { TicketPlanRow } from './components/ticket/TicketPlanRow';
import type { Run, Ticket } from './types/factory';
import { activityEntries, agentPlan, parseUnifiedDiff } from './utils/formatters';
import { githubRepository, sourceId } from './components/AddSourceForm';
import { ConfigurationView } from './views/configuration/ConfigurationView';
import { ExecutionsView } from './views/ExecutionsView';
import { TicketsView } from './views/TicketsView';
import { parseRoute, routeHref } from './router';
import { PlanDetailPanel, type PlanHandlers } from './components/plan/PlanDetailPanel';
import type { Plan } from './types/factory';
import type { SessionUpdate } from '@agentclientprotocol/sdk';
import { lineDiff } from './utils/lineDiff';
import { Markdown } from './utils/markdown';
import { CreateTicketForm, creatableSources } from './components/CreateTicketForm';
import { ActivityLog, AgentPlanSteps, ResultTab } from './components/ticket/tabs';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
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
  const result = render(
    <TicketDetailPanel
      ticket={ticket}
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

describe('local worktree', () => {
  const local: Run = {
    ...run, workspace: { key: 'task', path: '/repository with spaces/task' },
    worktree_targets: ['folder', 'vscode'],
  };
  const selected = { ...ticket, run_id: local.id, status: 'awaiting_review' as const };

  it.each(['tickets', 'executions'] as const)('opens a detected target from %s with only the run ID and target', async variant => {
    const user = userEvent.setup();
    const request = serveRun(local);
    renderPanel({ variant, ticket: selected });
    await user.click(await screen.findByRole('button', { name: 'Ouvrir le worktree' }));
    await user.click(screen.getByRole('button', { name: 'Ouvrir le dossier' }));
    expect(request).toHaveBeenLastCalledWith('/runs/run1/open-worktree', 'POST', { target: 'folder' });
    await user.click(screen.getByRole('button', { name: 'Ouvrir le worktree' }));
    expect(screen.queryByRole('button', { name: /Zed/ })).toBeNull();
    request.mockRejectedValueOnce(new Error('Worktree introuvable'));
    await user.click(screen.getByRole('button', { name: /dans VS Code/ }));
    expect(request).toHaveBeenLastCalledWith('/runs/run1/open-worktree', 'POST', { target: 'vscode' });
    expect(await screen.findByText('Worktree introuvable')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Ouvrir le worktree' }));
    await user.click(screen.getByRole('button', { name: 'Copier le chemin' }));
    expect(await navigator.clipboard.readText()).toBe(local.workspace!.path);
    expect(screen.getByText('Chemin copié')).toBeTruthy();
  });

  it('checks on selection and foreground without exporting or blocking actions', async () => {
    let stale = true;
    const request = vi.spyOn(apiModule, 'api').mockImplementation(async path =>
      path.endsWith('/worktree-status') ? { stale } : path.endsWith('/diff') ? { text: '' } : local
    );
    const panel = renderPanel({ ticket: selected });
    const warning = 'Le worktree a été modifié';
    expect(await screen.findByText(warning)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Actualiser le diff' })).toBeTruthy();
    stale = false;
    fireEvent.focus(window);
    await waitFor(() => expect(screen.queryByText(warning)).toBeNull());
    stale = true;
    fireEvent(document, new Event('visibilitychange'));
    expect(await screen.findByText(warning)).toBeTruthy();
    expect(request.mock.calls.filter(([url]) => url.endsWith('/worktree-status'))).toHaveLength(3);
    expect(request.mock.calls.some(([url]) => url.endsWith('/refresh-worktree'))).toBe(false);
    panel.unmount();
    request.mockClear();
    fireEvent.focus(window);
    expect(request).not.toHaveBeenCalled();
  });

  it('closes the worktree choices with Escape without launching an action', async () => {
    const user = userEvent.setup();
    const api = serveRun(local);
    renderPanel({ ticket: selected });
    const trigger = await screen.findByRole('button', { name: 'Ouvrir le worktree' });
    await user.click(trigger);
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Ouvrir le dossier' }));
    await user.keyboard('{Escape}');
    expect(document.activeElement).toBe(trigger);
    expect(screen.queryByRole('button', { name: 'Ouvrir le dossier' })).toBeNull();
    expect(api.mock.calls.some(([path]) => path.endsWith('/open-worktree'))).toBe(false);
  });

  it('keeps the worktree usable while a check is pending and after a failure', async () => {
    let fail!: (reason: Error) => void;
    const pending = new Promise((_, reject) => { fail = reject; });
    const request = vi.spyOn(apiModule, 'api').mockImplementation(async path =>
      path.endsWith('/worktree-status') ? pending : path.endsWith('/diff') ? { text: '' } : local
    );
    renderPanel({ ticket: selected });
    await userEvent.click(await screen.findByRole('button', { name: 'Ouvrir le worktree' }));
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir le dossier' }));
    expect(request).toHaveBeenCalledWith('/runs/run1/open-worktree', 'POST', { target: 'folder' });
    fail(new Error('Worktree indisponible'));
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir le worktree' }));
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir dans VS Code' }));
    expect(request).toHaveBeenCalledWith('/runs/run1/open-worktree', 'POST', { target: 'vscode' });
    expect(screen.queryByText('Worktree indisponible')).toBeNull();
    expect(screen.queryByText('Le worktree a été modifié')).toBeNull();
  });

  it('reloads a worktree diff and warns that the previous validations are historical', async () => {
    let refreshed = false;
    const request = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) => {
      if (path.endsWith('/worktree-status')) return { stale: !refreshed };
      if (path.endsWith('/refresh-worktree')) {
        refreshed = true;
        return { changed: true };
      }
      if (path.endsWith('/diff')) return {
        text: refreshed ? 'diff --git a/file b/file\n--- a/file\n+++ b/file\n@@ -0,0 +1 @@\n+manual edit\n' : '',
        truncated: false,
      };
      return { ...local, worktree_refreshed_at: refreshed ? '2026-12-12T12:00:00Z' : undefined };
    });
    renderPanel({ ticket: selected });
    await userEvent.click(await screen.findByRole('button', { name: 'Actualiser le diff' }));
    expect(request).toHaveBeenCalledWith('/runs/run1/refresh-worktree', 'POST');
    expect(screen.getByRole('tab', { name: 'Diff', selected: true })).toBeTruthy();
    expect(await screen.findByText(/manual edit/)).toBeTruthy();
    expect(screen.queryByText('Le worktree a été modifié')).toBeNull();
    expect(await screen.findByText(/concernent la version initiale/)).toBeTruthy();
  });

  it.each([{ workspace_removed: true }, { workspace: null }, { execution_mode: 'podman' }, { execution_mode: 'demo' }])(
    'hides local actions for %o', async override => {
      serveRun({ ...local, ...override });
      renderPanel({ ticket: selected });
      expect(await screen.findByText('Prêt')).toBeTruthy();
      expect(screen.queryByRole('group', { name: 'Worktree local' })).toBeNull();
    },
  );
});

describe('human decision surface', () => {
  it('shows a plan handoff without misreporting its rejection as a failed tool', () => {
    const failed = (toolCallId: string): SessionUpdate => ({
      sessionUpdate: 'tool_call_update', toolCallId, status: 'failed',
    });
    const entries = activityEntries([
      { at: '', event: 'plan_submitted', tool_call_id: 'exit' },
      { at: '', event: 'agent_update', data: failed('exit') },
      { at: '', event: 'agent_update', data: failed('another') },
    ]);
    expect(entries.map(entry => entry.text)).toEqual(['Plan reçu, en attente de validation', '✕ Action']);
  });

  it('only launches after an explicit click and renders descriptions as text', async () => {
    const { onDecision } = renderPanel();
    expect(onDecision).not.toHaveBeenCalled();
    expect(screen.getByText('<script>danger()</script>')).toBeTruthy();
    expect(document.querySelector('script')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Accepter et lancer/ }));
    expect(onDecision).toHaveBeenCalledWith(ticket, 'approve', undefined);
  });

  it('preselects the source workflow and allows an explicit direct launch', async () => {
    const panel = renderPanel({ workflows: ['development'], defaultWorkflow: 'development' });
    const picker = screen.getByLabelText('Mode de lancement') as HTMLSelectElement;
    expect(picker.value).toBe('development');
    await userEvent.selectOptions(picker, '');
    await userEvent.click(screen.getByRole('button', { name: /Accepter et lancer/ }));
    expect(panel.onDecision).toHaveBeenCalledWith(ticket, 'approve', undefined, undefined, '');
  });

  it('launches a named workflow and shows step details in the execution panel', async () => {
    const panel = renderPanel({ workflows: ['development'] });
    await userEvent.selectOptions(screen.getByLabelText('Mode de lancement'), 'development');
    await userEvent.click(screen.getByRole('button', { name: /Accepter et lancer/ }));
    expect(panel.onDecision).toHaveBeenCalledWith(ticket, 'approve', undefined, undefined, 'development');
    panel.unmount();
    const flow = { ...run, workflow_id: 'development', steps: [
      { step_id: 'tests', type: 'python', status: 'completed', inputs: {}, result: { passed: false }, logs: [] },
    ] };
    serveRun(flow);
    renderPanel({ ticket: { ...ticket, run_id: flow.id, status: 'awaiting_review' }, runSummary: flow });
    await userEvent.click(screen.getByRole('tab', { name: 'Activité' }));
    await userEvent.click(screen.getByText('tests'));
    expect(screen.getByText(/"passed": false/)).toBeTruthy();
  });

  it('prevents launch when the ticket is no longer eligible', () => {
    renderPanel({ ticket: { ...ticket, eligible: false } });
    expect((screen.getByRole('button', { name: /Accepter et lancer/ }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/ne remplit pas les conditions/)).toBeTruthy();
  });

  it('renders structured Azure descriptions and keeps links to HTTP(S) only', async () => {
    const description = '<div><h4>Objectif</h4><p>Un <strong>exemple</strong> &amp; du code<br></p>' +
      '<ul><li>Fichier<ol><li><code>tests.py</code></li></ol></li></ul>' +
      '<table><tr><th>État</th><td>OK</td></tr></table><pre>x &lt; 2</pre>' +
      '<a href="https://example.com/doc">Documentation</a></div>';
    renderPanel({ sourceKind: 'azure_devops', ticket: { ...ticket, issue: { ...ticket.issue, description } } });
    expect(await screen.findByRole('heading', { name: 'Objectif' })).toBeTruthy();
    expect(screen.getByText('exemple').tagName).toBe('STRONG');
    expect(screen.getByText('tests.py').closest('ul li ol li code')).toBeTruthy();
    expect(screen.getByRole('cell', { name: 'OK' })).toBeTruthy();
    expect(screen.getByText('x < 2').tagName).toBe('PRE');
    expect(screen.getByRole('link', { name: 'Documentation' }).getAttribute('rel')).toContain('noopener');
  });

  it('never mounts untrusted Azure markup, handlers, styles or embedded resources', async () => {
    const description = '<script>alert(1)</script><style>body{display:none}</style><img src="/leak">' +
      '<iframe src="/leak"></iframe><svg onload="bad()"><script>bad()</script></svg>' +
      '<p id="bad" style="color:red" onclick="bad()">Texte</p>' +
      '<a href="jav&#x61;script:bad()">danger</a><a href="data:text/html,test">données</a>';
    renderPanel({ sourceKind: 'azure_devops', ticket: { ...ticket, issue: { ...ticket.issue, description } } });
    await screen.findByText('Texte');
    const panel = screen.getByRole('tabpanel', { name: 'Ticket' });
    expect(panel.querySelector('a,script,style,svg,img,iframe,[onclick],[style],#bad')).toBeNull();
    expect(panel.textContent).toContain('Texte');
    expect(panel.textContent).toContain('danger');
    expect(panel.textContent).not.toContain('bad()');
  });

  it('requires a correction message and provides a separate review action', async () => {
    serveRun(run);
    const reviewing = { ...ticket, status: 'awaiting_review', run_id: 'run1' };
    const { onDecision } = renderPanel({ ticket: reviewing, runSummary: run });
    expect(screen.queryByLabelText('Correction souhaitée')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Corriger' }));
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
    renderPanel({ ticket: reviewing, runSummary: run });
    expect(await screen.findByText('dark-factory/task')).toBeTruthy();
    expect(screen.getByText(/Worktree nettoyé/)).toBeTruthy();
    expect(api).toHaveBeenCalledWith('/runs/run1');
    expect(api).toHaveBeenCalledWith('/runs/run1/diff');
    await userEvent.click(screen.getByRole('tab', { name: 'Diff' }));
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
    await userEvent.click(screen.getByRole('button', { name: 'Corriger' }));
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
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    await user.click(screen.getByRole('tab', { name: 'Avancé' }));
    const editor = () => screen.getByRole('textbox', { name: /Configuration de l'application/ }) as HTMLTextAreaElement;
    await waitFor(() => expect(editor().value).toContain('"execution_mode": "local"'));
    expect(screen.queryByRole('button', { name: 'Enregistrer la configuration' })).toBeNull();

    await user.click(screen.getByRole('tab', { name: 'Agents et exécution' }));
    await user.click(screen.getByRole('radio', { name: /Isolé — Podman/ }));
    expect((screen.getByRole('button', { name: 'Lancer le diagnostic' }) as HTMLButtonElement).disabled).toBe(true);
    // The pending change follows the operator across sections until saved.
    await user.click(screen.getByRole('tab', { name: 'Avancé' }));
    expect(JSON.parse(editor().value).execution_mode).toBe('podman');
    expect(screen.getByText('Modifications non enregistrées')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Enregistrer la configuration' }));
    expect(api).toHaveBeenCalledWith('/settings', 'PUT', { ...initial, execution_mode: 'podman' });
    expect(saved).toHaveBeenCalled();
  });

  it('only confirms a secret once the backend stored it', async () => {
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) =>
      path === '/settings' ? { execution_mode: 'local', sources: [], profiles: [] } : undefined
    );
    render(<ConfigurationView section="secrets" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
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
    const update = (data: SessionUpdate) => ({ at, event: 'agent_update', data });
    expect(
      activityEntries([
        { at, event: 'session_started' },
        update({ sessionUpdate: 'agent_message_chunk', content: { type: 'text', text: 'mot' } }),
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

  it('shows what each agent action touched, and its own plan of work', () => {
    const at = '2026-12-12T11:12:25Z';
    const update = (data: SessionUpdate) => ({ at, event: 'agent_update', data });
    const events = [
      update({ sessionUpdate: 'tool_call', toolCallId: 'r', title: 'README.md', kind: 'read', locations: [{ path: 'README.md', line: 12 }] }),
      update({
        sessionUpdate: 'tool_call',
        toolCallId: 'e',
        title: 'Modifier greet.py',
        kind: 'edit',
        content: [{ type: 'diff', path: 'greet.py', oldText: 'a', newText: 'a\nb\nc' }],
      }),
      update({ sessionUpdate: 'tool_call_update', toolCallId: 'e', status: 'completed' }),
      update({
        sessionUpdate: 'plan',
        entries: [
          { content: 'Lire le code', priority: 'high', status: 'completed' },
          { content: 'Écrire greet', priority: 'high', status: 'in_progress' },
        ],
      }),
      update({
        sessionUpdate: 'plan',
        entries: [
          { content: 'Lire le code', priority: 'high', status: 'completed' },
          { content: 'Écrire greet', priority: 'high', status: 'completed' },
          { content: 'Tester', priority: 'medium', status: 'pending' },
        ],
      }),
    ];
    expect(activityEntries(events).map(({ text, detail }) => [text, detail])).toEqual([
      ['Lecture · README.md', 'README.md:12'],
      ['Modification · Modifier greet.py', 'greet.py (+3 −1)'],
      ['✓ Modifier greet.py', undefined],
      ['Plan de l’agent : 1/2 étape(s) terminée(s)', undefined],
      ['Plan de l’agent : 2/3 étape(s) terminée(s)', undefined],
    ]);
    // Each plan update replaces the list: only the latest one is shown.
    const steps = agentPlan(events);
    expect(steps.map((step) => step.status)).toEqual(['completed', 'completed', 'pending']);

    render(
      <>
        <AgentPlanSteps steps={steps} />
        <ActivityLog entries={activityEntries(events)} />
      </>
    );
    expect(screen.getByRole('region', { name: 'Étapes de l’agent' }).textContent).toContain('2/3');
    expect(screen.getByLabelText('Tester (à faire)')).toBeTruthy();
    expect(screen.getByText('greet.py (+3 −1)')).toBeTruthy();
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

describe('add source form', () => {
  const empty = { execution_mode: 'local', sources: [], profiles: [] };

  it('normalizes GitHub repositories and source names', () => {
    expect(githubRepository('https://github.com/sourceopendata/source-ci.git')).toBe('sourceopendata/source-ci');
    expect(githubRepository('git@github.com:octo/app.git')).toBe('octo/app');
    expect(githubRepository(' octo/app/ ')).toBe('octo/app');
    expect(sourceId('octo/Mon App!')).toBe('Mon-App');
  });

  it('checks the connection, then adds the source without exposing the token', async () => {
    const created = {
      ...empty,
      sources: [{ id: 'source-ci', source_config: '/data/workflows/source-ci.md', repository: '/w/source-ci', profile: 'claude' }],
      profiles: [{ id: 'claude', command: ['claude-agent-acp'] }],
    };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) => {
      if (path === '/settings') return empty;
      if (path === '/sources/check')
        return { user: { id: '9', name: 'ada' }, boards: [{ id: '77', name: 'octo/app (issues)' }], issues: 3, dispatchable: 1 };
      if (path === '/sources') return created;
      if (path === '/secrets/github-source-ci') return { name: 'github-source-ci', exists: false };
      if (path === '/secrets') return [];
      return undefined;
    });
    const saved = vi.fn();
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    await user.click(await screen.findByRole('button', { name: /Ajouter une source/ }));
    const add = screen.getByRole('button', { name: 'Ajouter la source' });
    expect((add as HTMLButtonElement).disabled).toBe(true);

    await user.type(screen.getByLabelText('Dépôt GitHub'), 'https://github.com/sourceopendata/source-ci');
    expect(screen.getByLabelText('Nom de la source')).toHaveProperty('value', 'source-ci');
    await user.type(screen.getByLabelText('Dossier local du dépôt'), '/w/source-ci');
    const base = screen.getByLabelText('Branche de base');
    await user.clear(base);
    await user.type(base, 'dev');
    await user.type(screen.getByLabelText('Token'), 'secret-value');

    await user.click(screen.getByRole('button', { name: 'Vérifier la connexion' }));
    expect(await screen.findByText(/3 tickets actifs, dont 1 lançable/)).toBeTruthy();
    const body = {
      id: 'source-ci',
      kind: 'github',
      repository: '/w/source-ci',
      base_ref: 'dev',
      agent: 'claude',
      token_name: 'github-source-ci',
      token: 'secret-value',
      provider: { repository: 'sourceopendata/source-ci' },
      active_states: [],
      terminal_states: [],
      active_filter: [],
      color: '#2563eb',
      auto_approve_labels: [],
    };
    expect(api).toHaveBeenCalledWith('/sources/check', 'POST', body);

    await user.click(add);
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(api).toHaveBeenCalledWith('/sources', 'POST', body);
    expect(await screen.findByText('Source source-ci ajoutée.')).toBeTruthy();
    expect(screen.getByText('/w/source-ci')).toBeTruthy();
    expect(screen.queryByLabelText('Token')).toBeNull();
  });

  it('shows backend errors and keeps the form open', async () => {
    vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) => {
      if (path === '/settings') return empty;
      throw new Error('Local repository not found: /nope');
    });
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    await user.click(await screen.findByRole('button', { name: /Ajouter une source/ }));
    await user.type(screen.getByLabelText('Dépôt GitHub'), 'octo/app');
    await user.type(screen.getByLabelText('Dossier local du dépôt'), '/nope');
    await user.type(screen.getByLabelText('Token'), 'secret-value');
    await user.click(screen.getByRole('button', { name: 'Ajouter la source' }));
    expect(await screen.findByText('Local repository not found: /nope')).toBeTruthy();
    expect(screen.getByRole('form', { name: 'Ajouter une source' })).toBeTruthy();
  });
});

describe('connected sources', () => {
  const settings = {
    execution_mode: 'local',
    sources: [
      { id: 'source-ci', source_config: '/data/workflows/source-ci.md', repository: '/w/source-ci', base_ref: 'dev', profile: 'claude' },
      { id: 'other', source_config: '/w/other/WORKFLOW.md', repository: '/w/other' },
    ],
    profiles: [],
  };
  const state = {
    demo: false,
    execution_mode: 'local',
    counts: { running: 0, retrying: 0 },
    last_error: null,
    sources: [
      { id: 'source-ci', user: { id: '9', name: 'ada' }, error: null, kind: 'github', remote: 'sourceopendata/source-ci', secret: 'keyring:github-source-ci' },
      { id: 'other', user: null, error: { code: 'x', message: 'Workflow introuvable', retryable: false }, kind: null, remote: null },
    ],
  };
  const tickets = [
    { ...ticket, id: 'a', source_id: 'source-ci', eligible: true },
    { ...ticket, id: 'b', source_id: 'source-ci', eligible: false },
    { ...ticket, id: 'c', source_id: 'other', eligible: true },
  ];

  it('shows what each source points at, its tickets and its status', async () => {
    vi.spyOn(apiModule, 'api').mockImplementation(async () => settings);
    render(<ConfigurationView state={state} tickets={tickets} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    const card = await screen.findByRole('listitem', { name: 'source-ci' });
    expect(card.textContent).toContain('GitHub');
    expect(card.textContent).toContain('sourceopendata/source-ci');
    expect(card.textContent).toContain('/w/source-ci');
    expect(card.textContent).toContain('dev');
    expect(card.textContent).toContain('claude');
    expect(card.textContent).toContain('2 suivis, dont 1 lançable');
    expect(card.textContent).toContain('Connecté en tant que ada');
    expect(card.textContent).toContain('github-source-ci');
    expect(card.textContent).not.toContain('keyring:');
    const other = screen.getByRole('listitem', { name: 'other' });
    expect(other.textContent).toContain('Workflow introuvable');
    expect(other.textContent).toContain('1 suivi, dont 1 lançable');
  });

  it('switches a connected source agent and adds the built-in profile if missing', async () => {
    const saved = vi.fn();
    const api = vi
      .spyOn(apiModule, 'api')
      .mockImplementation(async (_path: string, method?: string, body?: unknown) => (method === 'PUT' ? body : settings));
    const user = userEvent.setup();
    render(<ConfigurationView state={state} tickets={tickets} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    const card = await screen.findByRole('listitem', { name: 'source-ci' });
    const select = within(card).getByLabelText('Agent pour source-ci') as HTMLSelectElement;
    expect(select.value).toBe('claude');
    await user.selectOptions(select, 'antigravity');
    expect(api).toHaveBeenCalledWith(
      '/settings',
      'PUT',
      expect.objectContaining({
        sources: [
          expect.objectContaining({ id: 'source-ci', profile: 'antigravity' }),
          settings.sources[1],
        ],
        profiles: [expect.objectContaining({ id: 'antigravity', command: ['agy', 'acp'] })],
      })
    );
    expect(await screen.findByText(/Agent de source-ci changé pour antigravity/)).toBeTruthy();
    expect(saved).toHaveBeenCalled();
  });

  it('sets the default model of a source agent', async () => {
    const saved = vi.fn();
    const withProfile = { ...settings, profiles: [{ id: 'claude', command: ['claude-agent-acp'] }] };
    const models = {
      profile_id: 'claude',
      default_model: null,
      models: [{ id: 'opus', name: 'Opus', declared: false, announced: true }],
      selection: 'acp',
      agent_default: 'sonnet',
      discovered_at: null,
      error: null,
    };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string, method?: string, body?: unknown) =>
      path.includes('/models') ? models : method === 'PUT' ? body : withProfile
    );
    render(<ConfigurationView state={state} tickets={tickets} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    const card = await screen.findByRole('listitem', { name: 'source-ci' });
    const select = (await within(card).findByLabelText('Modèle par défaut')) as HTMLSelectElement;
    expect(select.options[0].textContent).toBe('Celui de l’agent (sonnet)');
    await userEvent.selectOptions(select, 'opus');
    expect(api).toHaveBeenCalledWith(
      '/settings',
      'PUT',
      expect.objectContaining({ profiles: [expect.objectContaining({ id: 'claude', default_model: 'opus' })] })
    );
    expect(saved).toHaveBeenCalled();
  });

  it('removes a source only after confirmation', async () => {
    const saved = vi.fn();
    const api = vi
      .spyOn(apiModule, 'api')
      .mockImplementation(async (_path: string, method?: string, body?: unknown) => (method === 'PUT' ? body : settings));
    const user = userEvent.setup();
    render(<ConfigurationView state={state} tickets={tickets} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    const card = await screen.findByRole('listitem', { name: 'other' });
    await user.click(within(card).getByRole('button', { name: 'Retirer' }));
    expect(api).not.toHaveBeenCalledWith('/settings', 'PUT', expect.anything());
    await user.click(within(card).getByRole('button', { name: 'Confirmer le retrait' }));
    expect(api).toHaveBeenCalledWith('/settings', 'PUT', { ...settings, sources: [settings.sources[0]] });
    expect(await screen.findByText(/Source other retirée/)).toBeTruthy();
    expect(screen.queryByRole('listitem', { name: 'other' })).toBeNull();
    expect(saved).toHaveBeenCalled();
  });
});

describe('secrets per source', () => {
  it('names the secret after the source and reuses a saved one without retyping it', async () => {
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) => {
      if (path === '/settings') return { execution_mode: 'local', sources: [], profiles: [] };
      if (path === '/secrets') return [{ name: 'github-app', exists: true, sources: [] }];
      if (path.startsWith('/secrets/')) return { name: path.slice(9), exists: path === '/secrets/github-app' };
      return undefined;
    });
    const user = userEvent.setup();
    render(<ConfigurationView section="secrets" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    const list = await screen.findByRole('list', { name: 'Secrets enregistrés' });
    expect(list.textContent).toContain('github-app');
    expect(list.textContent).toContain('Utilisé par aucune source');

    await user.click(screen.getByRole('tab', { name: 'Sources' }));
    await user.click(screen.getByRole('button', { name: /Ajouter une source/ }));
    await user.type(screen.getByLabelText('Dépôt GitHub'), 'octo/other');
    await user.type(screen.getByLabelText('Dossier local du dépôt'), '/w/other');
    expect((screen.getByLabelText('Nom du secret') as HTMLInputElement).value).toBe('github-other');
    expect(await screen.findByText(/Nouveau secret/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Ajouter la source' }) as HTMLButtonElement).disabled).toBe(true);

    const name = screen.getByLabelText('Nom du secret');
    await user.clear(name);
    await user.type(name, 'github-app');
    expect(await screen.findByText(/Déjà enregistré dans le coffre/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Ajouter la source' }) as HTMLButtonElement).disabled).toBe(false);
    expect(api).not.toHaveBeenCalledWith('/sources', 'POST', expect.anything());
  });
});

describe('Microsoft 365 sources', () => {
  it('signs in with the account, then sends the Excel table and its columns', async () => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    // The vault answers after the sign-in: its late "absent" must not undo the sign-in.
    let lateChecks = 0;
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string, method?: string) => {
      if (path === '/settings') return { execution_mode: 'local', sources: [], profiles: [] };
      if (path.startsWith('/secrets/')) {
        await new Promise((resolve) => setTimeout(resolve, 300));
        if (path === '/secrets/m365-tickets') lateChecks += 1;
        return { name: path.slice(9), exists: false };
      }
      if (path === '/microsoft/login')
        return { login_id: 'L1', user_code: 'ABCD-EFGH', verification_uri: 'https://microsoft.com/devicelogin', expires_in: 900, interval: 0 };
      if (path === '/microsoft/login/L1') return { status: 'done' };
      if (path === '/sources' && method === 'POST') return { execution_mode: 'local', sources: [], profiles: [] };
      return [];
    });
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    await user.click(await screen.findByRole('button', { name: /Ajouter une source/ }));
    await user.selectOptions(screen.getByLabelText('Type de source'), 'm365_excel');
    const signIn = screen.getByRole('button', { name: 'Se connecter à Microsoft 365' }) as HTMLButtonElement;
    expect(signIn.disabled).toBe(true); // No application ID yet.

    await user.type(screen.getByLabelText("ID d'application (client)"), '11111111-2222-3333-4444-555555555555');
    await user.type(screen.getByLabelText('Fichier Excel'), 'Backlog/tickets.xlsx');
    await user.type(screen.getByLabelText('Tableau'), 'Tickets');
    await user.type(screen.getByLabelText('Colonne tags'), 'Tags');
    await user.type(screen.getByLabelText('États actifs'), 'À faire');
    await user.type(screen.getByLabelText('États terminaux'), 'Terminé');
    await user.type(screen.getByLabelText('Dossier local du dépôt'), '/w/app');
    expect((screen.getByLabelText('Nom du secret') as HTMLInputElement).value).toBe('m365-tickets');
    expect((screen.getByRole('button', { name: 'Ajouter la source' }) as HTMLButtonElement).disabled).toBe(true);

    await user.click(signIn);
    expect(open).toHaveBeenCalledWith('https://microsoft.com/devicelogin', '_blank', 'noopener');
    expect(api).toHaveBeenCalledWith('/microsoft/login', 'POST', {
      tenant: 'organizations',
      client_id: '11111111-2222-3333-4444-555555555555',
      token_name: 'm365-tickets',
    });
    expect(await screen.findByText(/Connecté : le jeton est enregistré/)).toBeTruthy();
    await waitFor(() => expect(lateChecks).toBeGreaterThan(0), { timeout: 2000 });
    expect(await screen.findByText(/Déjà enregistré dans le coffre/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Ajouter la source' }) as HTMLButtonElement).disabled).toBe(false);

    await user.click(screen.getByRole('button', { name: 'Ajouter la source' }));
    expect(api).toHaveBeenCalledWith(
      '/sources',
      'POST',
      expect.objectContaining({
        kind: 'm365_excel',
        token_name: 'm365-tickets',
        token: null,
        active_states: ['À faire'],
        terminal_states: ['Terminé'],
        provider: {
          tenant: 'organizations',
          client_id: '11111111-2222-3333-4444-555555555555',
          file: 'Backlog/tickets.xlsx',
          table: 'Tickets',
          id_column: 'ID',
          title_column: 'Titre',
          state_column: 'Statut',
          description_column: 'Description',
          labels_column: 'Tags',
        },
      })
    );
  });
});

describe('local Excel file source', () => {
  const preview = {
    file: 'tickets.xlsx',
    modified: '2026-12-21T10:00:00Z',
    tables: [{ name: 'Backlog', sheet: 'Suivi' }],
    sheets: ['Suivi', 'Notes'],
    area: { kind: 'table', name: 'Backlog' },
    header_row: 1,
    top_rows: [] as string[][],
    header: ['Intitulé', 'État', 'Responsable'],
    rows: [
      ['Ajouter l\u2019export', 'À faire', 'Ada'],
      ['Mettre à jour le logo', 'Terminé', 'Bob'],
    ],
    total_rows: 2,
    columns: { id: null, title: 'Intitulé', state: 'État', description: null, labels: null, assignee: 'Responsable' },
    distinct: { État: ['À faire', 'Terminé'], Responsable: ['Ada', 'Bob'] },
    terminal_values: ['Terminé'],
    recommendations: [
      { code: 'add_id', message: "Aucune colonne d'identifiant : ajoutez une colonne ID.", add: { role: 'id', name: 'ID' } },
    ],
  };

  it('takes the column names from the header row chosen in a sheet', async () => {
    const top_rows = [['Planning 2026'], ['ID', 'Titre', 'Statut']];
    const sheet = { ...preview, tables: [], area: { kind: 'sheet', name: 'Suivi' }, top_rows, distinct: {}, recommendations: [] };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string, _method?: string, body?: unknown) => {
      if (path === '/settings') return { execution_mode: 'local', sources: [], profiles: [] };
      if (path !== '/sources/excel/preview') return [];
      const chosen = (body as { header_row?: number }).header_row === 2;
      return {
        ...sheet,
        header_row: chosen ? 2 : 1,
        header: chosen ? top_rows[1] : ['Planning 2026'],
        columns: chosen ? { ...preview.columns, id: 'ID', title: 'Titre', state: 'Statut', assignee: null } : {},
      };
    });
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    await user.click(await screen.findByRole('button', { name: /Ajouter une source/ }));
    await user.selectOptions(screen.getByLabelText('Type de source'), 'excel_file');
    fireEvent.change(screen.getByLabelText('Fichier Excel sur ce poste'), { target: { value: '/x/plan.xlsx' } });

    await user.selectOptions(await screen.findByLabelText('Ligne des en-têtes'), '2');
    expect(await screen.findByLabelText('Rôle de la colonne Statut')).toBeTruthy();
    expect((screen.getByLabelText('Colonne état') as HTMLInputElement).value).toBe('Statut');
    expect(api).toHaveBeenCalledWith('/sources/excel/preview', 'POST', { path: '/x/plan.xlsx', table: '', header_row: 2 });
  });

  it('opens the file, suggests the columns, says what is missing and adds the ID column on confirmation', async () => {
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string, method?: string, body?: unknown) => {
      if (path === '/settings') return { execution_mode: 'local', sources: [], profiles: [] };
      if (path === '/sources/excel/preview') return preview;
      if (path === '/sources/excel/columns')
        return {
          added: ['ID'],
          rows: 2,
          backup: '/data/excel-backups/tickets-1.xlsx',
          preview: { ...preview, header: [...preview.header, 'ID'], columns: { ...preview.columns, id: 'ID' }, recommendations: [] },
        };
      if (path === '/sources/excel/agent')
        return {
          columns: { id: null, title: 'Intitulé', state: 'État', description: null, labels: null, assignee: null },
          active_states: ['À faire'],
          terminal_states: ['Terminé'],
          new_columns: [{ name: 'Tags', role: 'labels', reason: 'Pour choisir les lignes confiées à l\u2019agent' }],
          notes: 'Le fichier est presque prêt.',
        };
      if (path === '/sources' && method === 'POST') return { execution_mode: 'local', sources: [], profiles: [], body };
      return [];
    });
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    await user.click(await screen.findByRole('button', { name: /Ajouter une source/ }));
    await user.selectOptions(screen.getByLabelText('Type de source'), 'excel_file');
    expect(screen.queryByLabelText('Nom du secret')).toBeNull();
    expect(screen.getByRole('note', { name: 'Informations manquantes' }).textContent).toContain('le chemin complet du fichier .xlsx');

    // Windows "Copy as path" wraps the path in quotes.
    fireEvent.change(screen.getByLabelText('Fichier Excel sur ce poste'), {
      target: { value: '"C:\\Users\\ada\\OneDrive - Contoso\\Backlog\\tickets.xlsx"' },
    });
    expect(await screen.findByText(/Aperçu de tickets.xlsx · 2 lignes/)).toBeTruthy();
    // Suggested columns and status values; no ID column in this file.
    expect((screen.getByLabelText('Colonne titre') as HTMLInputElement).value).toBe('Intitulé');
    expect((screen.getByLabelText('Colonne état') as HTMLInputElement).value).toBe('État');
    expect((screen.getByLabelText('Colonne ID') as HTMLInputElement).value).toBe('');
    expect((screen.getByLabelText('États actifs') as HTMLInputElement).value).toBe('À faire');
    expect((screen.getByLabelText('États terminaux') as HTMLInputElement).value).toBe('Terminé');
    const missing = () => screen.getByRole('note', { name: 'Informations manquantes' }).textContent;
    expect(missing()).toContain('la colonne ID');
    expect(missing()).toContain('votre nom ou e-mail dans la colonne responsable');

    // A status chip cycles: active -> terminal.
    await user.click(screen.getByRole('button', { name: 'À faire : active' }));
    expect((screen.getByLabelText('États terminaux') as HTMLInputElement).value).toBe('Terminé, À faire');
    await user.click(screen.getByRole('button', { name: 'À faire : terminale' }));
    await user.click(screen.getByRole('button', { name: 'À faire : ignorée' }));
    expect((screen.getByLabelText('États actifs') as HTMLInputElement).value).toBe('À faire');

    // The responsible column is not needed here.
    await user.selectOptions(screen.getByLabelText('Rôle de la colonne Responsable'), '');
    expect((screen.getByLabelText('Colonne responsable') as HTMLInputElement).value).toBe('');

    // Adding the ID column asks for confirmation first.
    await user.click(screen.getByRole('button', { name: 'Ajouter au fichier' }));
    expect(api).not.toHaveBeenCalledWith('/sources/excel/columns', 'POST', expect.anything());
    await user.click(screen.getByRole('button', { name: "Confirmer l'ajout" }));
    expect(api).toHaveBeenCalledWith('/sources/excel/columns', 'POST', {
      path: 'C:\\Users\\ada\\OneDrive - Contoso\\Backlog\\tickets.xlsx',
      table: '',
      add: [{ role: 'id', name: 'ID' }],
    });
    expect(await screen.findByText(/Colonne « ID » ajoutée sur 2 ligne/)).toBeTruthy();
    expect((screen.getByLabelText('Colonne ID') as HTMLInputElement).value).toBe('ID');

    // The agent's advice is shown, then applied on request.
    await user.click(screen.getByRole('button', { name: "Demander à l'agent" }));
    expect(await screen.findByText('Le fichier est presque prêt.')).toBeTruthy();
    expect(api).toHaveBeenCalledWith('/sources/excel/agent', 'POST', expect.objectContaining({ agent: 'claude' }));
    await user.click(screen.getByRole('button', { name: 'Appliquer les suggestions' }));

    await user.type(screen.getByLabelText('Dossier local du dépôt'), '/w/app');
    expect(screen.queryByRole('note', { name: 'Informations manquantes' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Ajouter la source' }));
    expect(api).toHaveBeenCalledWith(
      '/sources',
      'POST',
      expect.objectContaining({
        kind: 'excel_file',
        token_name: null,
        active_states: ['À faire'],
        terminal_states: ['Terminé'],
        provider: {
          path: 'C:\\Users\\ada\\OneDrive - Contoso\\Backlog\\tickets.xlsx',
          id_column: 'ID',
          title_column: 'Intitulé',
          state_column: 'État',
        },
      })
    );
  });
});

describe('technical inputs', () => {
  it('are never capitalized or corrected by the system', async () => {
    vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) =>
      path === '/settings' ? { execution_mode: 'local', sources: [], profiles: [] } : []
    );
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    const expectTechnical = (label: string) => {
      const input = screen.getByLabelText(label);
      expect(input.getAttribute('autocapitalize')).toBe('off');
      expect(input.getAttribute('autocorrect')).toBe('off');
      expect(input.getAttribute('spellcheck')).toBe('false');
    };
    await user.click(await screen.findByRole('button', { name: /Ajouter une source/ }));
    ['Branche de base', 'Nom du secret', 'Dépôt GitHub', 'Dossier local du dépôt'].forEach(expectTechnical);
    await user.click(screen.getByRole('tab', { name: 'Secrets' }));
    expectTechnical('Nom');
  });
});

describe('pull request publication', () => {
  const ghTicket: Ticket = { ...ticket, id: 'gh:x:77:4', status: 'awaiting_review', run_id: 'run1' };
  const localRun: Run = {
    ...run,
    issue_id: 'gh:x:77:4',
    workspace: { key: 'k', path: '/w/tree', branch: 'dark-factory/ns/k' },
  };

  it('publishes only after confirmation, then offers to update the pull request', async () => {
    const pr = {
      url: 'https://github.com/octo/app/pull/12',
      number: 12,
      branch: 'dark-factory/ns/k',
      base: 'dev',
      head_sha: 'abc',
      published_at: '2026-12-15T10:00:00Z',
    };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string, method?: string) => {
      if (path === '/runs/run1/pull-request' && method === 'POST') return { ...localRun, pull_request: pr };
      if (path.endsWith('/diff')) return { text: '', truncated: false };
      return { ...localRun, events: [] };
    });
    const user = userEvent.setup();
    renderPanel({ ticket: ghTicket, runSummary: localRun });
    await user.click(await screen.findByRole('button', { name: 'Créer la PR' }));
    expect(api).not.toHaveBeenCalledWith('/runs/run1/pull-request', 'POST');
    await user.click(screen.getByRole('button', { name: 'Confirmer la publication' }));
    expect(api).toHaveBeenCalledWith('/runs/run1/pull-request', 'POST');
    const link = await screen.findByRole('link', { name: /PR #12/ });
    expect(link.getAttribute('href')).toBe(pr.url);
    expect(screen.getByRole('button', { name: 'Mettre à jour la PR' })).toBeTruthy();
  });

  it('shows the refusal reason and is absent for other sources or cleaned worktrees', async () => {
    let served: Run = localRun;
    vi.spyOn(apiModule, 'api').mockImplementation(async (path: string, method?: string) => {
      if (method === 'POST') throw new Error('Push refused: the token needs Contents read and write on this repository');
      if (path.endsWith('/diff')) return { text: '', truncated: false };
      return { ...served, events: [] };
    });
    const user = userEvent.setup();
    const { unmount } = renderPanel({ ticket: ghTicket, runSummary: localRun });
    await user.click(await screen.findByRole('button', { name: 'Créer la PR' }));
    await user.click(screen.getByRole('button', { name: 'Confirmer la publication' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Contents read and write');
    unmount();

    renderPanel({ ticket: { ...ghTicket, id: 'gl:x:7:4' }, runSummary: localRun });
    await screen.findByText('DEMO-1');
    expect(screen.queryByRole('button', { name: 'Créer la PR' })).toBeNull();
    cleanup();
    served = { ...localRun, workspace_removed: true };
    renderPanel({ ticket: ghTicket, runSummary: served });
    await screen.findByText('DEMO-1');
    expect(screen.queryByRole('button', { name: 'Créer la PR' })).toBeNull();
  });
});

describe('validated status', () => {
  it('says whether the validated result is published', async () => {
    const reviewed: Ticket = { ...ticket, id: 'gh:x:77:4', status: 'reviewed', run_id: 'run1' };
    const pr = { url: 'https://github.com/o/a/pull/8', number: 8, branch: 'b', base: 'dev', head_sha: 'a', published_at: 'x' };
    let served: Run = { ...run, pull_request: pr };
    vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) =>
      path.endsWith('/diff') ? { text: '', truncated: false } : { ...served, events: [] }
    );
    const { unmount } = renderPanel({ ticket: reviewed, runSummary: served });
    expect(await screen.findByText(/Résultat validé — PR #8 ouverte vers/)).toBeTruthy();
    unmount();
    served = { ...run };
    renderPanel({ ticket: reviewed, runSummary: served });
    expect(await screen.findByText('Résultat validé — branche locale, pas encore publiée')).toBeTruthy();
  });
});

describe('routes', () => {
  it('parses screens and selections, and leaves the bootstrap token link alone', () => {
    expect(parseRoute('')).toEqual({ view: 'tickets' });
    expect(parseRoute('#token=abc')).toEqual({ view: 'tickets' });
    expect(parseRoute('#/nowhere')).toEqual({ view: 'tickets' });
    expect(parseRoute('#/configuration/secrets')).toEqual({ view: 'configuration', param: 'secrets' });
    const id = 'gh:octo/app:77:4';
    expect(routeHref({ view: 'tickets', param: id })).toBe('#/tickets/gh%3Aocto%2Fapp%3A77%3A4');
    expect(parseRoute(routeHref({ view: 'executions', param: id }))).toEqual({ view: 'executions', param: id });
    expect(parseRoute('#/tickets/%E0%A4%A')).toEqual({ view: 'tickets', param: undefined });
  });
});

describe('ticket list and detail', () => {
  const second: Ticket = { ...ticket, id: 'demo:2', issue: { ...ticket.issue, identifier: 'DEMO-2', title: 'Une autre demande' } };
  const props = {
    tickets: [ticket, second],
    runs: {},
    runTicks: {},
    globalExecutionMode: 'local',
    onRefresh: () => {},
    isRefreshing: false,
    busy: false,
    onDecision: vi.fn(async () => true),
    onGoToConfiguration: () => {},
  };

  it('chooses a tab per ticket and respects a manual selection across live updates', async () => {
    serveRun(run);
    const user = userEvent.setup();
    const running = { ...second, status: 'running', run_id: run.id };
    const options = { ...props, tickets: [ticket, running], onSelectTicket: vi.fn() };
    const view = render(<TicketsView {...options} />);
    expect(screen.getAllByRole('tab')).toHaveLength(1);
    expect(screen.queryByRole('combobox', { name: 'Thème' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'En cours (1)' }));
    expect(screen.getByRole('tab', { name: 'Activité', selected: true })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Tous (2)' }));
    view.rerender(<TicketsView {...options} selectedTicketId={second.id} />);
    await user.click(screen.getByRole('tab', { name: 'Diff' }));
    const updated = { ...options, tickets: [ticket, { ...running, status: 'awaiting_review' }] };
    view.rerender(<TicketsView {...updated} selectedTicketId={second.id} runTicks={{ run1: 2 }} />);
    expect(screen.getByRole('tab', { name: 'Diff', selected: true })).toBeTruthy();
    view.rerender(<TicketsView {...updated} selectedTicketId={ticket.id} />);
    view.rerender(<TicketsView {...updated} selectedTicketId={second.id} />);
    expect(screen.getByRole('tab', { name: 'Résultat', selected: true })).toBeTruthy();
  });

  it('filters executions and drops a selection outside the new filter', async () => {
    serveRun(run);
    const user = userEvent.setup();
    const onSelectTicket = vi.fn();
    const tickets = [{ ...ticket, run_id: 'run1', status: 'reviewed' }, { ...second, run_id: 'run2', status: 'interrupted' }];
    render(<ExecutionsView {...props} tickets={tickets} selectedTicketId={ticket.id} onSelectTicket={onSelectTicket} />);
    await user.click(screen.getByRole('button', { name: 'Échecs (1)' }));
    expect(onSelectTicket).toHaveBeenCalledWith(null);
    expect(screen.getByRole('heading', { name: second.issue.title })).toBeTruthy();
    expect(screen.getByRole('tab', { name: 'Activité', selected: true })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Validées (1)' }));
    expect(screen.getByRole('heading', { name: ticket.issue.title })).toBeTruthy();
    expect(screen.getByRole('tab', { name: 'Résultat', selected: true })).toBeTruthy();
  });

  it('reveals an execution restored by browser Back outside the active status filter', async () => {
    serveRun(run);
    const user = userEvent.setup();
    const onSelectTicket = vi.fn();
    const tickets = [
      { ...second, run_id: 'run2', status: 'running' },
      { ...ticket, run_id: run.id, status: 'awaiting_review' },
    ];
    const options = { ...props, tickets, onSelectTicket };
    const view = render(<ExecutionsView {...options} selectedTicketId={ticket.id} />);
    await user.click(screen.getByRole('button', { name: 'En cours (1)' }));
    expect(onSelectTicket).toHaveBeenCalledWith(null);
    view.rerender(<ExecutionsView {...options} />);
    expect(screen.getByRole('button', { name: 'En cours (1)', pressed: true })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Toutes les exécutions/ })).toBeNull();

    view.rerender(<ExecutionsView {...options} selectedTicketId={ticket.id} />);
    expect(screen.getByRole('button', { name: 'Toutes (2)', pressed: true })).toBeTruthy();
    expect(screen.getByRole('heading', { name: ticket.issue.title })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Toutes les exécutions/ })).toBeTruthy();
    expect(onSelectTicket).toHaveBeenCalledTimes(1);
  });

  it('opens the ticket of the route and goes back to the list', async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(<TicketsView {...props} onSelectTicket={onSelect} />);
    // Without a selection, large screens still preview the first ticket and nothing offers a way back.
    expect(screen.getByRole('heading', { name: 'Une demande' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Tous les tickets/ })).toBeNull();

    await user.click(screen.getByRole('button', { name: /DEMO-2/ }));
    expect(onSelect).toHaveBeenCalledWith('demo:2');
    rerender(<TicketsView {...props} selectedTicketId="demo:2" onSelectTicket={onSelect} />);
    expect(screen.getByRole('heading', { name: 'Une autre demande' })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /Tous les tickets/ }));
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it('combines source, repository and status without matching different routes of the same ticket', async () => {
    const sources = [
      { id: 'demo', kind: 'github', repository: '/one/app', user: null, error: null },
      { id: 'team', kind: 'azure_devops', repository: 'C:\\two\\app', user: null, error: null },
      { id: 'ops', kind: 'gitlab', repository: '/one/app', user: null, error: null },
    ];
    const shared = { ...second, source_ids: ['demo', 'team'], status: 'awaiting_review', routing_conflict: true, eligible: false };
    const other = { ...ticket, id: '3', source_id: 'ops', status: 'running' };
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<TicketsView {...props} tickets={[ticket, shared, other]} sources={sources} selectedTicketId={ticket.id} onSelectTicket={onSelect} />);
    const sourceFilter = screen.getByRole('group', { name: 'Filtrer par source' });
    expect(screen.queryByRole('combobox', { name: 'Dépôt' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Filtres' }));
    const repo = screen.getByRole('combobox', { name: 'Dépôt' });
    expect(within(repo).getAllByRole('option')).toHaveLength(3);
    expect(within(repo).getByRole('option', { name: '/one/app' })).toBeTruthy();
    expect(within(repo).getByRole('option', { name: 'C:\\two\\app' })).toBeTruthy();
    await user.click(within(sourceFilter).getByRole('button', { name: /^team/ }));
    expect(onSelect).toHaveBeenCalledWith(null);
    expect(screen.getByRole('button', { name: /DEMO-2.*Azure DevOps · team/ })).toBeTruthy();
    expect(screen.getByText('Tous (1)')).toBeTruthy();
    expect(screen.getByText('À examiner (0)')).toBeTruthy();
    expect(screen.getByText('En cours (0)')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'À revoir (1)' }));
    await user.selectOptions(repo, '/one/app');
    await user.click(screen.getByRole('button', { name: 'Filtres (1)' }));
    expect(screen.getByText('Aucun ticket dans ce filtre')).toBeTruthy();
    expect(screen.getByText('Aucun élément sélectionné')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Réinitialiser' }));
    expect(screen.getByText('Tous (3)')).toBeTruthy();
    expect(screen.getByText('En cours (1)')).toBeTruthy();
  });

  it('opts into board previews, keeps personal counts and assigns only free tickets', async () => {
    const free: Ticket = { ...second, source_ids: ['demo'], assignment: 'unassigned', eligible: false };
    const taken: Ticket = { ...free, id: 'demo:3', assignment: 'other', issue: { ...free.issue, identifier: 'DEMO-3' } };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path) =>
      path === '/board/others' ? [free, taken] : second
    );
    const user = userEvent.setup();
    const onAssigned = vi.fn(async () => {});
    const onSelectTicket = vi.fn();
    const options = { ...props, tickets: [ticket], onSelectTicket, onAssigned };
    const { rerender } = render(<TicketsView {...options} />);
    await user.click(screen.getByRole('button', { name: 'Filtres' }));
    const toggle = screen.getByRole('checkbox', { name: /Inclure les tickets/ });
    expect(api).not.toHaveBeenCalledWith('/board/others');
    expect(screen.getByText('Tous (1)')).toBeTruthy();
    await user.click(toggle);
    expect(await screen.findByText('Tous (3)')).toBeTruthy();
    expect(screen.getByText('À examiner (1)')).toBeTruthy();
    rerender(<TicketsView {...options} selectedTicketId={taken.id} />);
    expect(screen.queryByRole('button', { name: 'M’attribuer' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Accepter et lancer/ })).toBeNull();
    rerender(<TicketsView {...options} selectedTicketId={free.id} />);
    await user.click(screen.getByRole('button', { name: 'M’attribuer' }));
    expect(api).toHaveBeenCalledWith('/sources/demo/issues/demo%3A2/assign', 'POST');
    expect(onAssigned).toHaveBeenCalledWith(second);
    await user.click(toggle);
    expect(onSelectTicket).toHaveBeenCalledWith(null);
    expect(screen.getByText('Tous (1)')).toBeTruthy();
  });

  it('displays missing and new trackers even without a repository', async () => {
    const sources = [{ id: 'demo', kind: 'future', user: null, error: null }];
    const options = { ...props, tickets: [ticket, { ...second, source_id: 'old' }], sources, onSelectTicket: vi.fn() };
    const { rerender } = render(<TicketsView {...options} />);
    expect(screen.getByRole('button', { name: /DEMO-1.*future · demo/ })).toBeTruthy();
    await userEvent.click(within(screen.getByRole('group', { name: 'Filtrer par source' })).getByRole('button', { name: /^old/ }));
    expect(screen.getByRole('button', { name: /DEMO-2.*Source inconnue · old/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /DEMO-1/ })).toBeNull();
    rerender(<TicketsView {...options} selectedTicketId={ticket.id} />);
    expect(screen.getByRole('heading', { name: 'Une demande' })).toBeTruthy();
  });

  it('restores the saved theme, follows system changes on request and persists overrides', async () => {
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async path =>
      path === '/settings' ? { sources: [], profiles: [], execution_mode: 'local' } : []
    );
    const system = Object.assign(new EventTarget(), { matches: false });
    vi.stubGlobal('matchMedia', () => system);
    try {
      const { unmount } = render(
        <LayoutProvider view="configuration" saved={{ theme: 'dark' }} onError={vi.fn()}>
          <ConfigurationView state={null} onSaved={vi.fn()} onRefresh={vi.fn()} isRefreshing={false} />
        </LayoutProvider>
      );
      expect(screen.queryByRole('combobox', { name: 'Thème' })).toBeNull();
      await userEvent.click(screen.getByRole('tab', { name: 'Préférences' }));
      const picker = screen.getByRole('combobox', { name: 'Thème' });
      const theme = () => document.documentElement.dataset.theme;
      expect(theme()).toBe('dark');
      await userEvent.selectOptions(picker, 'system');
      expect(theme()).toBe('light');
      system.matches = true;
      system.dispatchEvent(new Event('change'));
      expect(theme()).toBe('dark');
      await userEvent.selectOptions(picker, 'light');
      expect(api).toHaveBeenLastCalledWith('/layout', 'PATCH', { theme: 'light' });
      system.dispatchEvent(new Event('change'));
      expect(theme()).toBe('light');
      unmount();
      expect(theme()).toBeUndefined();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('restores the list width after maximizing either panel and keeps the selected item reachable', async () => {
    const api = vi.spyOn(apiModule, 'api').mockResolvedValue({});
    const user = userEvent.setup();
    const select = vi.fn();
    render(
      <LayoutProvider view="tickets" saved={{ tickets: 38, plans: 60, sidebar_closed: true }} onError={vi.fn()}>
        <TicketsView {...props} onSelectTicket={select} />
      </LayoutProvider>
    );
    const separator = () => screen.getByRole('separator');
    const button = (name: string) => screen.getByRole('button', { name });
    expect(separator().getAttribute('aria-valuenow')).toBe('38');
    await user.click(button('Afficher le menu'));
    expect(button('Masquer le menu').getAttribute('aria-expanded')).toBe('true');
    expect(api).toHaveBeenCalledWith('/layout', 'PATCH', { sidebar_closed: false });
    separator().focus();
    await user.keyboard('{ArrowRight}{Enter}');
    expect(button('Détail seul').getAttribute('aria-pressed')).toBe('true');
    expect(document.activeElement).toBe(button('Vue partagée'));
    await user.keyboard('{Enter}');
    expect(separator().getAttribute('aria-valuenow')).toBe('40');
    expect(api).toHaveBeenCalledWith('/layout', 'PATCH', { tickets: 40 });
    await user.click(button('Liste seule'));
    expect(screen.queryByRole('separator')).toBeNull();
    await user.click(screen.getByRole('button', { name: /DEMO-2/ }));
    expect(select).toHaveBeenCalledWith('demo:2');
    expect(button('Détail seul').getAttribute('aria-pressed')).toBe('true');
    await user.click(button('Vue partagée'));
    expect(separator().getAttribute('aria-valuenow')).toBe('40');
  });

  it('limits pointer resizing and only saves the final position', async () => {
    const api = vi.spyOn(apiModule, 'api').mockResolvedValue({});
    render(
      <LayoutProvider view="tickets" onError={vi.fn()}>
        <TicketsView {...props} onSelectTicket={vi.fn()} />
      </LayoutProvider>
    );
    const separator = screen.getByRole('separator');
    const container = screen.getByRole('region', { name: 'Espace de revue des tickets' });
    vi.spyOn(container, 'getBoundingClientRect').mockReturnValue(new DOMRect(100, 0, 1020, 500));
    separator.setPointerCapture = vi.fn();
    separator.hasPointerCapture = () => true;
    fireEvent.pointerDown(separator, { pointerId: 1, isPrimary: true, button: 0 });
    expect(separator.setPointerCapture).toHaveBeenCalledWith(1);
    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 1200 });
    expect(separator.getAttribute('aria-valuenow')).toBe('70');
    expect(api).not.toHaveBeenCalledWith('/layout', 'PATCH', expect.anything());
    fireEvent.pointerUp(separator, { pointerId: 1, clientX: 610 });
    expect(separator.getAttribute('aria-valuenow')).toBe('50');
    await waitFor(() => expect(api).toHaveBeenCalledWith('/layout', 'PATCH', { tickets: 50 }));
  });
});

describe('unsaved configuration', () => {
  it('copies workflow examples using the saved profile without changing the draft', async () => {
    vi.spyOn(apiModule, 'api').mockImplementation(async path => path === '/settings'
      ? { profiles: [{ id: 'dev' }], sources: [], workflows_yaml: '# brouillon' }
      : []);
    const user = userEvent.setup();
    render(<ConfigurationView section="workflows" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    const editor = await screen.findByDisplayValue<HTMLTextAreaElement>('# brouillon');
    await user.click(screen.getByText(/Aide aux workflows/));
    await user.click(screen.getByRole('button', { name: /Copier.*Transmettre le plan/ }));
    const text = await navigator.clipboard.readText();
    expect(text).toContain('profile: "dev"');
    expect(text).toContain('{{ results.plan }}');
    expect(text).toContain('function: run_tests');
    expect(text).toContain('depends_on: [implementation]');
    expect(text).toContain('revue_qualite:');
    expect(text).toContain('{{ results.tests.checks | json }}');
    expect(text).not.toContain('outputs:');
    await user.click(screen.getByText(/Séparer les actions/));
    await user.click(screen.getByRole('button', { name: /Copier.*Plan avec sorties structurées/ }));
    const structured = await navigator.clipboard.readText();
    expect(structured).toContain('risques: list[string]');
    expect(structured).toContain('{{ results.plan.actions }}');
    expect(editor.value).toBe('# brouillon');
  });

  it('selects a permanent skill from the local catalog', async () => {
    const initial = { skills: { guide: '/tmp/guide' }, sources: [], profiles: [{ id: 'codex', command: ['codex-acp'] }] };
    vi.spyOn(apiModule, 'api').mockImplementation(async path => path === '/settings' ? initial : {});
    const user = userEvent.setup();
    render(<ConfigurationView section="agents" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    const toggle = await screen.findByLabelText('Skill guide · codex') as HTMLInputElement;
    await user.click(toggle);
    expect(toggle.checked).toBe(true);
    expect((screen.getByText('Retirer guide') as HTMLButtonElement).disabled).toBe(true);
  });

  it('uses the source prompt as a starting point for a profile override', async () => {
    const initial = {
      execution_mode: 'local',
      sources: [{ id: 'app', profile: 'dcode' }],
      profiles: [{ id: 'dcode', command: ['dcode', '--acp'] }, { id: 'other', command: ['other'] }],
    };
    const inherited = 'Implement {{ issue.identifier }}. Do not modify tickets.';
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path, method, body) => {
      if (path === '/workflow-prompts') return { app: inherited };
      if (path === '/settings') return method === 'PUT' ? body : initial;
      return [];
    });
    const user = userEvent.setup();
    render(<ConfigurationView section="agents" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    const editor = await screen.findByRole<HTMLTextAreaElement>('textbox', { name: 'Prompt du profil dcode' });
    expect(editor.value).toBe('');
    await user.click(screen.getByText(/Aide aux prompts/));
    expect(screen.getByText('You are working on {{ issue.identifier }}: {{ issue.title }}')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /Copier.*Exemple de prompt/ }));
    expect(await navigator.clipboard.readText()).toContain('{{ issue.description }}');
    expect(editor.value).toBe('');
    await user.click(screen.getByText('Voir le prompt par défaut de app'));
    await user.click(await screen.findByRole('button', { name: 'Personnaliser à partir de ce texte' }));
    expect(editor.value).toBe(inherited);
    expect(screen.queryByText('Voir le prompt par défaut de app')).toBeNull();
    expect(screen.getByText(/Prompt personnalisé ·/)).toBeTruthy();

    const customized = 'Implement {{ issue.identifier }}. Update the ticket via MCP.';
    fireEvent.change(editor, { target: { value: customized } });
    await user.click(screen.getByRole('button', { name: 'Enregistrer la configuration' }));
    await screen.findByText('Configuration enregistrée.');
    expect(api).toHaveBeenCalledWith('/settings', 'PUT', {
      ...initial,
      profiles: [{ ...initial.profiles[0], prompt: customized }, initial.profiles[1]],
    });

    await user.clear(editor);
    expect(screen.getByText('Voir le prompt par défaut de app')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Enregistrer la configuration' }));
    expect(api).toHaveBeenCalledWith('/settings', 'PUT', {
      ...initial,
      profiles: [{ ...initial.profiles[0], prompt: null }, initial.profiles[1]],
    });
  });

  it('can be discarded from any section', async () => {
    const initial = { execution_mode: 'local', sources: [], profiles: [{ id: 'dcode', command: ['dcode', '--acp'] }] };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) => (path === '/settings' ? initial : []));
    const user = userEvent.setup();
    render(<ConfigurationView section="agents" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    const profiles = await screen.findByRole('list', { name: "Profils d'agents" });
    expect(within(profiles).getByRole('button', { name: 'dcode' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByText('dcode --acp')).toBeTruthy();
    await user.click(screen.getByRole('radio', { name: /Isolé — Podman/ }));
    await user.click(screen.getByRole('button', { name: 'Annuler les modifications' }));
    expect(screen.queryByText('Modifications non enregistrées')).toBeNull();
    expect(screen.getByRole('radio', { name: /Local — worktrees Git/ }).getAttribute('aria-checked')).toBe('true');
    expect(api).not.toHaveBeenCalledWith('/settings', 'PUT', expect.anything());
  });
});

const plan: Plan = {
  id: 'plan1',
  issue_id: 'demo:1',
  source_id: 'demo',
  identifier: 'DEMO-1',
  title: 'Une demande',
  status: 'draft',
  versions: [
    { number: 1, content: '## Étapes\n\n1. Lire', author: 'agent', comment: '', created_at: '2026-12-15T10:00:00Z' },
    { number: 2, content: '## Étapes\n\n1. Lire\n2. Tester', author: 'agent', comment: 'Ajoute les tests', created_at: '2026-12-15T10:05:00Z' },
  ],
  validated_version: null,
  validated_at: null,
  generation: null,
  error: null,
  created_at: '2026-12-15T10:00:00Z',
  updated_at: '2026-12-15T10:05:00Z',
};

function planHandlers(): PlanHandlers { return {open: vi.fn()}; }
describe('plans', () => {
  it('keeps historical plans accessible from tickets and out of both navigation menus', async () => {
    const handlers = planHandlers();
    const nav = { activeRoute: 'tickets' as const, onNavigate: vi.fn(), runningCount: 0 };
    render(
      <>
        <Sidebar {...nav} ticketCount={1} demo={false} />
        <MobileNav {...nav} />
        <TicketPlanRow ticket={ticket} plans={[plan]} handlers={handlers} />
      </>
    );
    for (const name of ['Navigation principale', 'Navigation mobile']) {
      const menu = within(screen.getByRole('navigation', { name }));
      expect(menu.queryByRole('button', { name: /^Plans\b/ })).toBeNull();
      expect(menu.getByRole('button', { name: /Exécutions/ })).toBeTruthy();
    }
    await userEvent.click(screen.getByRole('button', { name: 'Voir le plan historique' }));
    expect(handlers.open).toHaveBeenCalledWith(plan.id);
  });

  it('renders Markdown as elements, never as HTML or executable links', () => {
    render(<Markdown text={'# Titre\n\n- [x] **fait** <img src=x onerror=alert(1)>\n- `code`\n\n[lien](javascript:alert(1)) [doc](https://example.com)\n\n```\n<script>x()</script>\n```'} />);
    expect(screen.getByRole('heading', { name: 'Titre' })).toBeTruthy();
    expect(screen.getByText('fait').tagName).toBe('STRONG');
    expect(document.querySelector('img, script')).toBeNull();
    expect(screen.getByText('<script>x()</script>')).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'lien' })).toBeNull();
    expect(screen.getByRole('link', { name: 'doc' }).getAttribute('href')).toBe('https://example.com/');
  });

  it('renders the agent report as Markdown in the result tab', () => {
    render(<ResultTab run={{ ...run, final_message: '## Résumé\n\n- **greet** ajouté\n- tests verts' }} mode="local" />);
    expect(screen.getByRole('heading', { name: 'Résumé' })).toBeTruthy();
    expect(screen.getByText('greet').tagName).toBe('STRONG');
    expect(screen.queryByText(/## Résumé/)).toBeNull();
  });

  it('diffs two versions line by line', () => {
    expect(lineDiff('a\nb\nc', 'a\nB\nc').map((l) => l.content)).toEqual([' a', '-b', '+B', ' c']);
    expect(lineDiff('', 'a')).toEqual([{ type: 'add', content: '+a' }]);
  });

  it('keeps older versions read-only', async () => {
    vi.spyOn(apiModule, 'api').mockResolvedValue({events: []});
    render(<PlanDetailPanel plan={plan} ticket={ticket} busy={false} handlers={planHandlers()} onOpenTicket={() => {}} />);
    expect(screen.queryByText("Modifier")).toBeNull();
    await userEvent.click(screen.getByText("Historique"));
    expect(screen.getByText(/Version 1 ·/)).toBeTruthy();
  });
  it('has its own route', () => {
    expect(parseRoute('#/plans/plan1')).toEqual({ view: 'plans', param: 'plan1' });
  });

});

describe('MCP configuration', () => {
  const initial = {
    execution_mode: 'local',
    sources: [],
    profiles: [
      { id: 'claude', command: ['claude-agent-acp'] },
      { id: 'pi', command: ['pi-acp'], mcp_servers: [{ name: 'docs', command: 'docs-mcp' }] },
    ],
  };

  it('adds a server to a profile with secret references, then saves it with the configuration', async () => {
    const api = vi
      .spyOn(apiModule, 'api')
      .mockImplementation(async (path: string, method?: string, body?: unknown) =>
        method === 'PUT' ? body : path === '/settings' ? initial : [],
      );
    const user = userEvent.setup();
    render(<ConfigurationView section="mcp" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    await screen.findByRole('list', { name: 'Serveurs MCP par profil' });
    // The pi adapter does not forward MCP servers: the operator is warned.
    expect(screen.getByRole('alert').textContent).toContain('ne transmet pas les serveurs MCP');

    await user.type(screen.getByLabelText('Nom'), 'sentry');
    await user.type(screen.getByLabelText('Commande'), 'npx');
    await user.type(screen.getByLabelText('Arguments'), '-y{Enter}@sentry/mcp-server');
    await user.type(screen.getByLabelText('Variables secrètes'), 'SENTRY_TOKEN=ghp_literal');
    await user.click(screen.getByRole('button', { name: 'Ajouter au profil claude' }));
    expect(screen.getByRole('status').textContent).toContain('jamais la valeur elle-même');

    await user.clear(screen.getByLabelText('Variables secrètes'));
    await user.type(screen.getByLabelText('Variables secrètes'), 'SENTRY_TOKEN=keyring:sentry');
    await user.click(screen.getByRole('button', { name: 'Ajouter au profil claude' }));
    expect(within(screen.getByRole('list', { name: 'Serveurs MCP de claude' })).getByText('sentry')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: 'Retirer docs du profil pi' }));
    await user.click(screen.getByRole('button', { name: 'Enregistrer la configuration' }));
    expect(api).toHaveBeenCalledWith('/settings', 'PUT', {
      ...initial,
      profiles: [
        {
          id: 'claude',
          command: ['claude-agent-acp'],
          mcp_servers: [
            { name: 'sentry', command: 'npx', args: ['-y', '@sentry/mcp-server'], env: {}, secret_env: { SENTRY_TOKEN: 'keyring:sentry' } },
          ],
        },
        { id: 'pi', command: ['pi-acp'], mcp_servers: [] },
      ],
    });
  });

  it('reports servers used or left out of a session in the activity', () => {
    const entries = activityEntries([
      { at: '2026-01-01T00:00:00Z', event: 'session_started', mcp_servers: ['docs'] },
      {
        at: '2026-01-01T00:00:01Z',
        event: 'mcp_servers_skipped',
        servers: [{ name: 'grafana', reason: 'command_not_found' }],
      },
    ]);
    expect(entries.map((entry) => entry.text)).toEqual([
      'Agent démarré avec les serveurs MCP : docs',
      'Serveurs MCP non utilisés : grafana (commande introuvable)',
    ]);
    expect(entries[1].tone).toBe('error');
  });
});

describe('model choice', () => {
  const models = {
    profile_id: 'dcode',
    default_model: null,
    models: [
      { id: 'demo-standard', name: 'Démo standard', declared: false, announced: true },
      { id: 'demo-rapide', name: 'Démo rapide', declared: false, announced: true },
    ],
    selection: 'acp',
    agent_default: 'demo-standard',
    discovered_at: null,
    error: null,
  };

  function serveModels(value: unknown = models, extra: (path: string) => unknown = () => ({})) {
    return vi
      .spyOn(apiModule, 'api')
      .mockImplementation(async (path: string) => (path.includes('/models') ? value : extra(path)));
  }

  it('launches with the chosen model, or lets the backend pick the default', async () => {
    const api = serveModels();
    const { onDecision } = renderPanel();
    const select = (await screen.findByLabelText('Modèle')) as HTMLSelectElement;
    expect(api).toHaveBeenCalledWith('/sources/demo/models');
    expect(select.options[0].textContent).toBe('Par défaut de l’agent (demo-standard)');
    await userEvent.click(screen.getByRole('button', { name: /Accepter et lancer/ }));
    expect(onDecision).toHaveBeenLastCalledWith(ticket, 'approve', undefined);
    await userEvent.selectOptions(select, 'demo-rapide');
    await userEvent.click(screen.getByRole('button', { name: /Accepter et lancer/ }));
    expect(onDecision).toHaveBeenLastCalledWith(ticket, 'approve', undefined, 'demo-rapide');
  });

  it('asks the agent again for its models on refresh', async () => {
    const api = serveModels();
    renderPanel();
    await screen.findByLabelText('Modèle');
    await userEvent.click(screen.getByRole('button', { name: 'Actualiser la liste des modèles' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('/sources/demo/models?refresh=true'));
  });

  it('offers the previous model by default for a correction', async () => {
    const previous = { ...run, model: 'demo-rapide' };
    serveModels(models, (path) => (path.endsWith('/diff') ? { text: '', truncated: false } : { ...previous, events: [] }));
    const reviewing = { ...ticket, status: 'awaiting_review', run_id: 'run1' };
    const { onDecision } = renderPanel({ ticket: reviewing, runSummary: previous });
    await userEvent.click(screen.getByRole('button', { name: 'Corriger' }));
    const select = (await screen.findByLabelText('Modèle')) as HTMLSelectElement;
    expect(select.options[0].textContent).toBe('Comme l’exécution précédente (demo-rapide)');
    await userEvent.type(screen.getByLabelText('Correction souhaitée'), 'Plus court');
    await userEvent.selectOptions(select, 'demo-standard');
    await userEvent.click(screen.getByRole('button', { name: /Demander une correction/ }));
    expect(onDecision).toHaveBeenCalledWith(reviewing, 'correct', 'Plus court', 'demo-standard');
  });

  it('hides the selector when the agent cannot change models', async () => {
    const api = serveModels({ ...models, selection: 'none', models: [] });
    renderPanel();
    await waitFor(() => expect(api).toHaveBeenCalled());
    expect(screen.queryByLabelText('Modèle')).toBeNull();
  });
});

describe('agent connection recovery', () => {
  const error = { code: 'agent_auth_required', message: 'Upstream authentication error' };
  const connection = {
    profile_id: 'claude', status: 'required', message: 'Claude n’est pas connecté.',
    checked_at: '2026-12-18T10:00:00Z', login_command: 'claude-agent-acp --cli auth login', shell: 'PowerShell',
  };

  it('offers connection help in a failed ticket without resuming automatically', async () => {
    const failed = { ...run, status: 'failed', error };
    vi.spyOn(apiModule, 'api').mockImplementation(async (path) =>
      path.endsWith('/authentication') ? connection : { ...failed, events: [] }
    );
    const { onDecision } = renderPanel({
      ticket: { ...ticket, status: 'failed', run_id: run.id }, runSummary: failed,
    });
    expect(await screen.findByText(connection.login_command)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Vérifier la connexion' })).toBeTruthy();
    expect(onDecision).not.toHaveBeenCalled();
  });

  it('offers the same help in a failed plan without generating another plan automatically', async () => {
    const failed = { ...plan, status: 'failed', error, versions: [] };
    vi.spyOn(apiModule, 'api').mockImplementation(async (path) =>
      path.endsWith('/authentication') ? connection : failed
    );
    const handlers = planHandlers();
    render(<PlanDetailPanel plan={failed} ticket={ticket} busy={false} handlers={handlers} onOpenTicket={() => {}} />);
    expect(await screen.findByText(connection.login_command)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Vérifier la connexion' })).toBeTruthy();
  });
});

describe('new ticket', () => {
  const sources = [
    { id: 'app', user: { id: '9' }, error: null, kind: 'github', remote: 'octo/app', secret: null, can_create: true },
  ];

  it('creates the ticket only on submit, with the source, Markdown and labels', async () => {
    const created = { ticket: { ...ticket, id: 'gh:x:77:12' }, run: null, warning: null };
    const call = vi.spyOn(apiModule, 'api').mockResolvedValue(created);
    const onCreated = vi.fn();
    render(<CreateTicketForm sources={sources} onCreated={onCreated} onClose={() => {}} />);
    const submit = screen.getByRole('button', { name: 'Créer le ticket' }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    await userEvent.type(screen.getByLabelText('Titre'), 'Nouvelle tâche');
    await userEvent.type(screen.getByLabelText('Description'), '# Détail');
    await userEvent.type(screen.getByLabelText('Labels'), 'bug, ui');
    expect(call).not.toHaveBeenCalled();
    await userEvent.click(screen.getByLabelText(/Lancer directement/));
    await userEvent.click(screen.getByRole('button', { name: 'Créer et lancer' }));
    expect(call).toHaveBeenCalledWith('/sources/app/issues', 'POST', {
      title: 'Nouvelle tâche',
      description: '# Détail',
      labels: ['bug', 'ui'],
      launch: true,
    });
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(created));
  });

  it('keeps the form open on a refusal and lists only sources that can create', async () => {
    vi.spyOn(apiModule, 'api').mockRejectedValue(new Error('The GitHub token cannot create issues'));
    render(<CreateTicketForm sources={sources} onCreated={vi.fn()} onClose={() => {}} />);
    await userEvent.type(screen.getByLabelText('Titre'), 'Tâche');
    await userEvent.click(screen.getByRole('button', { name: 'Créer le ticket' }));
    expect((await screen.findByRole('alert')).textContent).toContain('cannot create issues');
    expect(
      creatableSources({
        demo: false,
        execution_mode: 'local',
        counts: { running: 0, retrying: 0 },
        last_error: null,
        sources: [...sources, { ...sources[0], id: 'broken', error: { message: 'x' } }, { ...sources[0], id: 'ro', can_create: false }],
      }).map((s) => s.id)
    ).toEqual(['app']);
  });
});

describe('auto-approve labels', () => {
  const settings = {
    execution_mode: 'local',
    sources: [
      {
        id: 'source-ci',
        source_config: '/data/workflows/source-ci.md',
        repository: '/w/source-ci',
        base_ref: 'dev',
        profile: 'claude',
        auto_approve_labels: [],
      },
    ],
    profiles: [],
  };
  const state = {
    demo: false,
    execution_mode: 'local',
    counts: { running: 0, retrying: 0 },
    last_error: null,
    sources: [
      {
        id: 'source-ci',
        user: { id: '9', name: 'ada' },
        error: null,
        kind: 'github',
        remote: 'sourceopendata/source-ci',
        secret: 'keyring:github-source-ci',
        can_create: true,
        auto_approve_labels: ['agent-ready'],
      },
    ],
  };

  it('sends a configured profile and auto_approve_labels from AddSourceForm', async () => {
    const empty = { execution_mode: 'local', sources: [], profiles: [
      { id: 'codex', command: ['codex-acp'] }, { id: 'claude', command: ['custom-claude'] },
    ] };
    const created = {
      ...empty,
      sources: [{ id: 'source-ci', source_config: '/w.md', repository: '/w/source-ci', auto_approve_labels: ['agent-ready'] }],
    };
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string) => {
      if (path === '/settings') return empty;
      if (path === '/sources') return created;
      if (path === '/secrets/github-source-ci') return { name: 'github-source-ci', exists: false };
      if (path === '/secrets') return [];
      return undefined;
    });
    const user = userEvent.setup();
    render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
    await user.click(await screen.findByRole('button', { name: /Ajouter une source/ }));
    await user.type(screen.getByLabelText('Dépôt GitHub'), 'sourceopendata/source-ci');
    const agent = screen.getByLabelText('Agent');
    expect(agent.querySelectorAll('option[value="claude"]')).toHaveLength(1);
    await user.selectOptions(agent, 'codex');
    await user.type(screen.getByLabelText('Tags de démarrage automatique'), 'agent-ready, auto-fix');
    await user.type(screen.getByLabelText('Dossier local du dépôt'), '/w/source-ci');
    await user.type(screen.getByLabelText('Token'), 'secret-value');
    await user.click(screen.getByRole('button', { name: 'Ajouter la source' }));
    expect(api).toHaveBeenCalledWith(
      '/sources',
      'POST',
      expect.objectContaining({ agent: 'codex', auto_approve_labels: ['agent-ready', 'auto-fix'] })
    );
  });

  it('edits and saves automatic launch rules on a connected source', async () => {
    const saved = vi.fn();
    const api = vi
      .spyOn(apiModule, 'api')
      .mockImplementation(async (_path: string, method?: string, body?: unknown) => (method === 'PUT' ? body : settings));
    const user = userEvent.setup();
    render(<ConfigurationView state={state} tickets={[]} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    const card = await screen.findByRole('listitem', { name: 'source-ci' });
    expect(card.textContent).toContain('Manuel uniquement');

    await user.click(within(card).getByRole('button', { name: 'Modifier les tags de démarrage automatique pour source-ci' }));
    await user.click(within(card).getByRole('button', { name: '+ Ajouter une règle' }));
    await user.type(within(card).getByLabelText('Tag de la règle 1 pour source-ci'), 'agent-ready');
    await user.click(within(card).getByRole('button', { name: '+ Ajouter une règle' }));
    await user.type(within(card).getByLabelText('Tag de la règle 2 pour source-ci'), 'quick-fix');
    await user.click(within(card).getByRole('button', { name: 'Enregistrer' }));

    expect(api).toHaveBeenCalledWith(
      '/settings',
      'PUT',
      expect.objectContaining({
        sources: [expect.objectContaining({ id: 'source-ci', auto_approve_labels: [], auto_launch_rules: [{ tag: 'agent-ready', profile: null }, { tag: 'quick-fix', profile: null }] })],
      })
    );
    expect(await screen.findByText(/Tags de démarrage automatique de source-ci : agent-ready, quick-fix/)).toBeTruthy();
    expect(card.textContent).toContain('permissions ACP accordées en mode local');
    expect(saved).toHaveBeenCalled();
  });

  it('formats auto_approved activity and displays automatic trigger in ResultTab and CreateTicketForm', () => {
    const entries = activityEntries([
      { at: '2026-01-01T00:00:00Z', event: 'auto_approved', label: 'agent-ready' },
    ]);
    expect(entries).toEqual([
      { at: '2026-01-01T00:00:00Z', text: 'Démarrage automatique (tag « agent-ready »)', tone: 'info' },
    ]);

    const { unmount } = render(<ActivityLog entries={entries} />);
    expect(screen.getByText('Démarrage automatique (tag « agent-ready »)')).toBeTruthy();
    unmount();

    const { unmount: unmountResult } = render(
      <ResultTab run={{ ...run, trigger: 'auto', trigger_label: 'agent-ready' }} mode="local" />
    );
    expect(screen.getByText('Déclenchement :')).toBeTruthy();
    expect(screen.getByText('Automatique (tag « agent-ready »)')).toBeTruthy();
    unmountResult();

    render(<CreateTicketForm sources={state.sources} onCreated={vi.fn()} onClose={() => {}} />);
    expect(screen.getByText(/Démarrage automatique actif pour : agent-ready/)).toBeTruthy();
  });
});

it('opens, expands and closes a Markdown snapshot', async () => {
  const { Documents } = await import('./components/ticket/Documents');
  vi.spyOn(apiModule, 'api').mockResolvedValue({ files: { 'guide.md': btoa('# Guide') } });
  render(<Documents runId="r" items={[{ id: 'key', label: 'Plan', entrypoint: 'guide.md' }]} />);
  fireEvent.click(screen.getByText('Ouvrir'));
  expect(await screen.findByRole('heading', { name: 'Guide' })).toBeTruthy();
  fireEvent.click(screen.getByText('Agrandir'));
  expect(screen.getByText('Réduire')).toBeTruthy();
  expect(screen.getByText('Télécharger').getAttribute('href')).toBe('/api/v1/runs/r/documents/key?download=true');
  fireEvent.click(screen.getByText('Retour'));
  expect(screen.queryByText('Guide')).toBeNull();
});

it('limits HTML to internal anchors and bundled resources', async () => {
  const { report } = await import('./components/ticket/report');
  const html = await report({
    'index.html': btoa('<meta http-equiv=refresh content="0;url=/api/v1"><script>fetch("/api/v1")</script><form action="/api/v1"></form><img src="/api/v1" onerror="alert(1)"><a target="_top" href="next.html#here">go</a><a href="/api/v1">bad</a>'),
    'next.html': btoa('<p id="here">text</p>'),
  }, 'index.html');
  expect(html).toContain('href="#target0"');
  expect(html).toContain("default-src 'none'");
  expect(html).not.toMatch(/api\/v1|<script|<form|onerror|_top/);
});

it('binds a single operator decision to the current approval and hides interrupted actions', async () => {
  const { PendingApproval } = await import('./components/ticket/WorkflowSteps');
  const step = {
    step_id: 'check', type: 'approval', approval_id: 'current', status: 'waiting_approval', title: 'Risques',
    prompt: '# Lire avant accord', inputs: {}, result: null, logs: [], artifacts: [{ label: 'Dossier', id: 'key', entrypoint: 'a.md' }],
  };
  const current = { ...run, id: 'active', status: 'running', steps: [step] };
  const api = vi.spyOn(apiModule, 'api').mockResolvedValue({});
  const reload = vi.fn();
  const view = render(<PendingApproval run={current} reload={reload} />);
  expect(screen.getByRole('heading', { name: 'Lire avant accord' })).toBeTruthy();
  expect(screen.getByText('Dossier')).toBeTruthy();
  expect((screen.getByText('Refuser') as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'à revoir' } });
  fireEvent.click(screen.getByText('Refuser'));
  fireEvent.click(screen.getByText('Approuver l’étape'));
  await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  expect(api).toHaveBeenCalledOnce();
  expect(api).toHaveBeenCalledWith('/runs/active/steps/check/decision', 'POST',
    { action: 'reject', comment: 'à revoir', approval_id: 'current' });
  view.rerender(<PendingApproval run={{ ...current, status: 'interrupted' }} reload={reload} />);
  expect(screen.queryByText('Approuver l’étape')).toBeNull();
});

it('previews profile inheritance from the draft, switches ticket and saves the option', async () => {
  const initial = {
    sources: [{ id: 'demo', profile: 'codex' }, { id: 'other' }],
    profiles: [{ id: 'codex', command: ['codex-acp'], prompt: 'Relire' }],
  };
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path, method, body) => {
    if (path === '/settings') return method === 'PUT' ? body : initial;
    if (path === '/prompt-preview') {
      const request = body as { issue_id?: string; source_id: string };
      return [{ profile: 'codex', parts: { source: request.issue_id ? 'Une demande' : request.source_id, profile: 'Relire' } }];
    }
    return [];
  });
  const user = userEvent.setup();
  render(<ConfigurationView section="agents" tickets={[ticket]} state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
  const checkbox = await screen.findByRole<HTMLInputElement>('checkbox', { name: 'Inclure les instructions de la source' });
  expect(checkbox.checked).toBe(false);
  await user.click(checkbox);
  await user.click(screen.getByRole('button', { name: 'Prévisualiser le prompt final' }));
  expect(await screen.findByText('Profil · codex')).toBeTruthy();
  expect(api).toHaveBeenCalledWith('/prompt-preview', 'POST', expect.objectContaining({
    source_id: 'demo', profile_id: 'codex',
    draft: expect.objectContaining({ profiles: [{ ...initial.profiles[0], inherit_prompt: true }] }),
  }));
  await user.selectOptions(screen.getByRole('combobox', { name: 'Ticket' }), ticket.id);
  expect(await screen.findByText('Une demande')).toBeTruthy();
  await user.selectOptions(screen.getByRole('combobox', { name: 'Source' }), 'other');
  expect(await screen.findByText('Source · other')).toBeTruthy();
  expect(screen.queryByText('Une demande')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Enregistrer la configuration' }));
  expect(api).toHaveBeenCalledWith('/settings', 'PUT', {
    ...initial, profiles: [{ ...initial.profiles[0], inherit_prompt: true }],
  });
});

it('previews each workflow step without launching the workflow', async () => {
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async path => {
    if (path === '/settings') return { sources: [{ id: 'demo' }], profiles: [], workflows_yaml: '' };
    if (path === '/prompt-preview') return [
      { workflow: 'dev', step: 'plan', profile: 'codex', parts: { step: 'Planifier' } },
      { workflow: 'dev', step: 'code', profile: 'codex', parts: { source: 'Projet', step: '{{ results.plan }}' }, deferred: true },
    ];
    return [];
  });
  const user = userEvent.setup();
  render(<ConfigurationView section="workflows" tickets={[ticket]} state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
  const preview = await screen.findByRole('button', { name: 'Prévisualiser le prompt final' });
  fireEvent.change(screen.getByLabelText('Workflows YAML'), { target: { value: 'id: dev' } });
  await user.click(preview);
  await user.selectOptions(screen.getByRole('combobox', { name: 'Ticket' }), ticket.id);
  const steps = await screen.findByRole('combobox', { name: 'Workflow et étape' });
  expect(api).toHaveBeenCalledWith('/prompt-preview', 'POST', expect.objectContaining({
    draft: expect.objectContaining({ workflows_yaml: 'id: dev' }),
  }));
  await user.selectOptions(steps, 'dev · code');
  expect(screen.getByText('Source · demo')).toBeTruthy();
  expect(screen.getByText(/L’étape dépend/)).toBeTruthy();
  expect(screen.getByText('Étape · code')).toBeTruthy();
});

it('shows each source prompt even with a custom profile and opens that profile without losing edits', async () => {
  const initial = {
    sources: [{ id: 'alpha', profile: 'first' }, { id: 'beta', profile: 'other' }],
    profiles: [
      { id: 'first', command: ['agent'] },
      { id: 'other', command: ['agent'], prompt: 'Revue' },
    ],
  };
  const prompts = { alpha: 'Code {{ issue.title }}', beta: 'Projet beta' };
  const api = vi.spyOn(apiModule, 'api').mockImplementation(async path => {
    if (path === '/workflow-prompts') return prompts;
    if (path === '/settings') return initial;
    return [];
  });
  const user = userEvent.setup();
  render(<ConfigurationView state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
  const beta = within(await screen.findByRole('listitem', { name: 'beta' }));
  expect(await beta.findByText(prompts.beta)).toBeTruthy();
  expect(beta.queryByText(prompts.alpha)).toBeNull();
  expect(beta.getByText(/remplace ce prompt/)).toBeTruthy();
  await user.click(beta.getByRole('button', { name: 'Copier' }));
  expect(await navigator.clipboard.readText()).toBe(prompts.beta);
  await user.click(beta.getByRole('button', { name: 'Voir le profil other →' }));
  const editor = await screen.findByLabelText('Prompt du profil other');
  expect(screen.queryByLabelText('Prompt du profil first')).toBeNull();
  await user.type(editor, ' qualité');
  await user.click(screen.getByRole('button', { name: 'first' }));
  expect(screen.getByLabelText('Prompt du profil first')).toHaveProperty('value', '');
  await user.click(screen.getByRole('button', { name: 'other · Modifié' }));
  expect(screen.getByLabelText('Prompt du profil other')).toHaveProperty('value', 'Revue qualité');
  expect(api).not.toHaveBeenCalledWith('/settings', 'PUT', expect.anything());
});

it('navigates the YAML outline and appends an example without rewriting existing workflows', async () => {
  const original = '# conserver\nid: livraison\nsteps:\n  bilan: {type: command, command: [ls]}';
  vi.spyOn(apiModule, 'api').mockImplementation(async path => path === '/settings'
    ? { profiles: [{ id: 'dev' }], sources: [], workflows_yaml: original } : []);
  const user = userEvent.setup();
  render(<ConfigurationView section="workflows" state={null} onSaved={() => {}} onRefresh={() => {}} isRefreshing={false} />);
  const editor = await screen.findByDisplayValue<HTMLTextAreaElement>(/conserver id: livraison/);
  await user.click(await screen.findByRole('button', { name: /bilan/ }));
  expect(editor.value.slice(editor.selectionStart, editor.selectionEnd)).toBe('bilan');
  await user.click(screen.getByRole('button', { name: /Ajouter un exemple/ }));
  expect(editor.value).toContain(original + '\n---\nid: livraison-2');
  expect(await screen.findByText('Après implementation')).toBeTruthy();
  fireEvent.change(editor, { target: { value: 'id: [broken' } });
  expect(await screen.findByText(/YAML|sequence/i, { selector: 'pre[role="status"]' })).toBeTruthy();
});
