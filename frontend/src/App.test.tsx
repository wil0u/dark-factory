// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TicketDetail } from './App';
import { safeUrl, type Ticket } from './api';

afterEach(cleanup);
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
    render(<TicketDetail ticket={{ ...ticket, status: 'awaiting_review' }} run={{ final_message: 'Ready' }} diff="" act={act} busy={false} />);
    expect((screen.getByRole('button', { name: /Demander une correction/ }) as HTMLButtonElement).disabled).toBe(true);
    await userEvent.click(screen.getByRole('button', { name: /Valider localement/ }));
    expect(act).toHaveBeenCalledWith('review');
  });
  it('rejects executable URL protocols', () => {
    expect(safeUrl('javascript:alert(1)')).toBeUndefined();
    expect(safeUrl('file:///C:/Windows')).toBeUndefined();
    expect(safeUrl('https://board.example/ticket')).toBe('https://board.example/ticket');
  });
});
