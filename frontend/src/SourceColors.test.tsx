// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as apiModule from './api';
import { AddSourceForm } from './components/AddSourceForm';
import type { FactoryState, Settings, Ticket } from './types/factory';
import {
  buildSourcesById,
  fallbackSourceColor,
  normalizeHexColor,
  pickUnusedSourceColor,
  resolveSourceColor,
  SOURCE_COLOR_PALETTE,
} from './utils/sourceColors';
import { buildUrlWithSources, readSourcesFromSearch } from './utils/sourceQueryParams';
import { ConfigurationView } from './views/configuration/ConfigurationView';
import { TicketsView } from './views/TicketsView';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
});

function makeTicket(overrides: Partial<Ticket> & { id: string; source_id: string; identifier: string; title: string }): Ticket {
  const { identifier, title, ...rest } = overrides;
  return {
    status: 'detected',
    run_id: null,
    eligible: true,
    issue: {
      identifier,
      title,
      description: null,
      state: 'open',
      labels: [],
      priority: null,
      url: null,
      board_url: null,
    },
    ...rest,
  };
}

describe('sourceColors utilities', () => {
  it('validates and normalizes #RRGGBB hex colors', () => {
    expect(normalizeHexColor('#2563EB')).toBe('#2563eb');
    expect(normalizeHexColor('  #059669  ')).toBe('#059669');
    expect(normalizeHexColor('#123')).toBeNull();
    expect(normalizeHexColor('2563eb')).toBeNull();
    expect(normalizeHexColor('red')).toBeNull();
    expect(normalizeHexColor('#zzzzzz')).toBeNull();
    expect(normalizeHexColor(null)).toBeNull();
    expect(normalizeHexColor('')).toBeNull();
  });

  it('produces a deterministic palette fallback based on source ID', () => {
    const first = fallbackSourceColor('payments-api');
    const second = fallbackSourceColor('payments-api');
    expect(first).toBe(second);
    expect(SOURCE_COLOR_PALETTE.map((c) => c.hex)).toContain(first);
  });

  it('resolves explicit color from sourcesById and falls back when missing or invalid', () => {
    const map = buildSourcesById([
      { id: 'gh-app', color: '#EA580C' },
      { id: 'gl-ops', color: null },
      { id: 'broken', color: 'not-hex' },
    ]);
    expect(resolveSourceColor('gh-app', map)).toBe('#ea580c');
    expect(resolveSourceColor('gl-ops', map)).toBe(fallbackSourceColor('gl-ops'));
    expect(resolveSourceColor('broken', map)).toBe(fallbackSourceColor('broken'));
    expect(resolveSourceColor('unknown', map)).toBe(fallbackSourceColor('unknown'));
  });

  it('picks the first unused palette color and avoids fallback collisions', () => {
    expect(pickUnusedSourceColor([])).toBe(SOURCE_COLOR_PALETTE[0].hex);
    expect(
      pickUnusedSourceColor([
        { id: 's1', color: SOURCE_COLOR_PALETTE[0].hex },
        { id: 's2', color: SOURCE_COLOR_PALETTE[1].hex },
      ])
    ).toBe(SOURCE_COLOR_PALETTE[2].hex);

    // Also avoids the deterministic fallback color of an existing uncolored source.
    const uncoloredId = 'legacy-board';
    const fallback = fallbackSourceColor(uncoloredId);
    const chosen = pickUnusedSourceColor([{ id: uncoloredId, color: null }]);
    expect(chosen).not.toBe(fallback);

    // When all palette colors are taken, cycles deterministically.
    const allUsed = SOURCE_COLOR_PALETTE.map((c, idx) => ({ id: `s${idx}`, color: c.hex }));
    expect(pickUnusedSourceColor(allUsed)).toBe(SOURCE_COLOR_PALETTE[0].hex);
  });
});

describe('sourceQueryParams utilities', () => {
  it('parses and builds source query params while preserving hash and unrelated params', () => {
    expect(readSourcesFromSearch('?sources=alpha,beta')).toEqual(['alpha', 'beta']);
    expect(readSourcesFromSearch('?source=alpha&source=beta&source=alpha')).toEqual(['alpha', 'beta']);
    expect(readSourcesFromSearch('?source_id=gamma')).toEqual(['gamma']);
    expect(readSourcesFromSearch('')).toEqual([]);

    expect(buildUrlWithSources('/', '?foo=1', '#/tickets/t1', ['alpha', 'beta'])).toBe(
      '/?foo=1&sources=alpha%2Cbeta#/tickets/t1'
    );
    expect(buildUrlWithSources('/', '?foo=1&sources=alpha', '#/tickets', [])).toBe('/?foo=1#/tickets');
  });
});

describe('source color configuration', () => {
  it('pre-selects an unused color in AddSourceForm, previews live changes and validates custom hex', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiModule, 'api').mockResolvedValue({ name: 'github-new-app', exists: false });
    render(
      <AddSourceForm
        existingSources={[{ id: 'existing', color: SOURCE_COLOR_PALETTE[0].hex }]}
        onCreated={vi.fn()}
        onCancel={vi.fn()}
      />
    );

    const hexInput = screen.getByLabelText('Code couleur hexadécimal') as HTMLInputElement;
    expect(hexInput.value).toBe(SOURCE_COLOR_PALETTE[1].hex);

    // Invalid hex displays an inline error without breaking the live preview.
    await user.clear(hexInput);
    await user.type(hexInput, '#xyz');
    expect(screen.getByRole('alert').textContent).toContain('#RRGGBB');

    // Selecting a palette swatch clears the error and updates the live badge preview.
    await user.click(screen.getByRole('button', { name: /Couleur Violet/ }));
    expect(hexInput.value).toBe('#9333ea');
    expect(screen.queryByRole('alert')).toBeNull();
    const preview = screen.getByLabelText('Aperçu du badge de source');
    expect(preview.querySelector('[data-source-color="#9333ea"]')).toBeTruthy();

    // Free color picker input updates color immediately.
    fireEvent.change(screen.getByLabelText('Couleur libre'), { target: { value: '#123456' } });
    expect(hexInput.value).toBe('#123456');
    expect(preview.querySelector('[data-source-color="#123456"]')).toBeTruthy();
  });

  it('edits an existing source color in Configuration via PATCH /sources/{id}', async () => {
    const settings: Settings = {
      execution_mode: 'local',
      sources: [
        { id: 'source-ci', source_config: '/data/workflows/source-ci.md', repository: '/w/source-ci', base_ref: 'dev', profile: 'claude', color: null },
      ],
      profiles: [],
    };
    const state: FactoryState = {
      demo: false,
      execution_mode: 'local',
      counts: { running: 0, retrying: 0 },
      last_error: null,
      sources: [
        { id: 'source-ci', kind: 'github', remote: 'octo/ci', repository: '/w/source-ci', color: null, user: null, error: null },
      ],
    };
    const saved = vi.fn();
    const api = vi.spyOn(apiModule, 'api').mockImplementation(async (path: string, method?: string, body?: unknown) => {
      if (path === '/settings') return settings;
      if (path === '/secrets') return [];
      if (path === '/sources/source-ci' && method === 'PATCH') {
        const nextColor = (body as { color: string | null }).color;
        return { ...settings, sources: [{ ...settings.sources[0], color: nextColor }] };
      }
      return undefined;
    });

    const user = userEvent.setup();
    render(<ConfigurationView state={state} tickets={[]} onSaved={saved} onRefresh={() => {}} isRefreshing={false} />);
    const card = await screen.findByRole('listitem', { name: 'source-ci' });
    await user.click(within(card).getByRole('button', { name: /Modifier la couleur/ }));

    const form = screen.getByRole('form', { name: 'Modifier la couleur de source-ci' });
    await user.click(within(form).getByRole('button', { name: /Couleur Orange/ }));
    await user.click(within(form).getByRole('button', { name: 'Enregistrer la couleur' }));

    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(api).toHaveBeenCalledWith('/sources/source-ci', 'PATCH', { color: '#ea580c' });
    expect(await screen.findByText(/Couleur de source-ci mise à jour \(#ea580c\)/)).toBeTruthy();
  });
});

describe('ticket source colors and multi-select filter', () => {
  const baseProps = {
    runs: {},
    runTicks: {},
    globalExecutionMode: 'local',
    onRefresh: () => {},
    isRefreshing: false,
    busy: false,
    onDecision: vi.fn(async () => true),
    onGoToConfiguration: () => {},
    onSelectTicket: vi.fn(),
  };

  it('resolves colors dynamically from sources and updates immediately when a source color changes', () => {
    const t1 = makeTicket({ id: 't1', source_id: 'alpha', identifier: 'ALP-1', title: 'Alpha task' });
    const t2 = makeTicket({ id: 't2', source_id: 'beta', identifier: 'BET-1', title: 'Beta task' });
    const sourcesInitial: FactoryState['sources'] = [
      { id: 'alpha', kind: 'github', repository: '/repo/a', color: '#2563eb', user: null, error: null },
      { id: 'beta', kind: 'gitlab', repository: '/repo/b', color: null, user: null, error: null },
    ];

    const { rerender, container } = render(
      <TicketsView {...baseProps} tickets={[t1, t2]} sources={sourcesInitial} />
    );

    const alphaRow = container.querySelector('[data-ticket-id="t1"]');
    const betaRow = container.querySelector('[data-ticket-id="t2"]');
    expect(alphaRow?.getAttribute('data-source-color')).toBe('#2563eb');
    expect(betaRow?.getAttribute('data-source-color')).toBe(fallbackSourceColor('beta'));

    // Changing alpha's color propagates immediately without modifying tickets.
    const sourcesUpdated: FactoryState['sources'] = [
      { ...sourcesInitial[0], color: '#dc2626' },
      sourcesInitial[1],
    ];
    rerender(<TicketsView {...baseProps} tickets={[t1, t2]} sources={sourcesUpdated} />);
    expect(container.querySelector('[data-ticket-id="t1"]')?.getAttribute('data-source-color')).toBe('#dc2626');
  });

  it('toggles source filter by clicking a ticket source badge, supports multi-select pills and syncs URL', async () => {
    const user = userEvent.setup();
    const t1 = makeTicket({ id: 't1', source_id: 'alpha', identifier: 'ALP-1', title: 'Alpha task', status: 'detected' });
    const t2 = makeTicket({ id: 't2', source_id: 'beta', identifier: 'BET-1', title: 'Beta task', status: 'awaiting_review' });
    const t3 = makeTicket({ id: 't3', source_id: 'gamma', identifier: 'GAM-1', title: 'Gamma task', status: 'detected' });
    const sources: FactoryState['sources'] = [
      { id: 'alpha', kind: 'github', repository: '/repo/a', color: '#2563eb', user: null, error: null },
      { id: 'beta', kind: 'gitlab', repository: '/repo/b', color: '#059669', user: null, error: null },
      { id: 'gamma', kind: 'azure_devops', repository: '/repo/c', color: '#d97706', user: null, error: null },
    ];

    render(<TicketsView {...baseProps} tickets={[t1, t2, t3]} sources={sources} />);

    // Click the source badge directly on a ticket to toggle filter on alpha.
    await user.click(screen.getByRole('button', { name: 'Filtrer par source alpha' }));
    expect(window.location.search).toBe('?sources=alpha');
    expect(screen.getByRole('button', { name: /ALP-1/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /BET-1/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /GAM-1/ })).toBeNull();

    // Multi-select: add beta via the pills bar.
    const pillGroup = screen.getByRole('group', { name: 'Filtrer par source' });
    await user.click(within(pillGroup).getByRole('button', { name: /^beta/ }));
    expect(window.location.search).toBe('?sources=alpha%2Cbeta');
    expect(screen.getByRole('button', { name: /ALP-1/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /BET-1/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /GAM-1/ })).toBeNull();

    // Combine with status filter (AND).
    await user.click(screen.getByRole('button', { name: 'À revoir (1)' }));
    expect(screen.getByRole('button', { name: /BET-1/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /ALP-1/ })).toBeNull();

    // Clicking beta's badge removes beta -> alpha + À revoir yields explicit empty state.
    await user.click(screen.getByRole('button', { name: 'Filtrer par source beta' }));
    expect(screen.getByText('Aucun ticket dans ce filtre')).toBeTruthy();
    expect(screen.getByText(/source : alpha/)).toBeTruthy();

    // Reset button in empty state clears filters and URL query params.
    await user.click(screen.getByRole('button', { name: 'Réinitialiser les filtres' }));
    expect(window.location.search).toBe('');
    expect(screen.getByText('Tous (3)')).toBeTruthy();
  });

  it('restores selected sources from URL query parameters on mount', () => {
    window.history.replaceState(null, '', '/?sources=beta#/tickets');
    const t1 = makeTicket({ id: 't1', source_id: 'alpha', identifier: 'ALP-1', title: 'Alpha task' });
    const t2 = makeTicket({ id: 't2', source_id: 'beta', identifier: 'BET-1', title: 'Beta task' });
    const sources: FactoryState['sources'] = [
      { id: 'alpha', kind: 'github', color: '#2563eb', user: null, error: null },
      { id: 'beta', kind: 'gitlab', color: '#059669', user: null, error: null },
    ];

    render(<TicketsView {...baseProps} tickets={[t1, t2]} sources={sources} />);
    expect(screen.queryByRole('button', { name: /ALP-1/ })).toBeNull();
    expect(screen.getByRole('button', { name: /BET-1/ })).toBeTruthy();
  });

  it('renders a searchable multi-select dropdown when there are more than 6 sources', async () => {
    const user = userEvent.setup();
    const sources: FactoryState['sources'] = Array.from({ length: 8 }, (_, idx) => ({
      id: `svc-${idx + 1}`,
      kind: idx % 2 === 0 ? 'github' : 'gitlab',
      color: SOURCE_COLOR_PALETTE[idx].hex,
      user: null,
      error: null,
    }));
    const tickets = sources.map((source, idx) =>
      makeTicket({
        id: `t-${idx + 1}`,
        source_id: source.id,
        identifier: `SVC-${idx + 1}`,
        title: `Task for ${source.id}`,
      })
    );

    render(<TicketsView {...baseProps} tickets={tickets} sources={sources} />);

    // Should use dropdown button instead of pill group.
    expect(screen.queryByRole('group', { name: 'Filtrer par source' })).toBeNull();
    const trigger = screen.getByRole('button', { name: 'Filtrer par source' });
    await user.click(trigger);

    const search = screen.getByRole('searchbox', { name: 'Rechercher une source' });
    await user.type(search, 'svc-7');
    const listbox = screen.getByRole('listbox', { name: 'Sources disponibles' });
    const options = within(listbox).getAllByRole('option');
    expect(options).toHaveLength(1);
    await user.click(options[0]);

    expect(window.location.search).toBe('?sources=svc-7');
    expect(screen.getByRole('button', { name: /SVC-7/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /SVC-1/ })).toBeNull();
  });
});
