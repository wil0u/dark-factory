import { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import type { Run, WorktreeTarget } from '../../types/factory';
import { Icon } from '../Icon';
import { secondaryButton } from './buttons';

const labels: Record<WorktreeTarget, string> = {
  folder: 'Ouvrir le dossier',
  vscode: 'Ouvrir dans VS Code',
  zed: 'Ouvrir dans Zed',
};

export function WorktreeActions({ run, onRefreshed }: { run: Run; onRefreshed?: () => void }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const path = run.workspace?.path;
  const available = run.execution_mode === 'local' && path && !run.workspace_removed && run.worktree_targets;
  const reviewable = !!available && !!onRefreshed && ['awaiting_review', 'completed', 'failed', 'interrupted'].includes(run.status);
  const [stale, setStale] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    if (!reviewable || refreshing) return;
    let active = true;
    let pending = false;
    async function check() {
      if (pending || document.hidden) return;
      pending = true;
      try {
        const status = await api<{ stale: boolean }>(`/runs/${run.id}/worktree-status`);
        if (active) setStale(status.stale);
      } catch {
        // A background check must leave the manual actions available.
      } finally {
        pending = false;
      }
    }
    void check();
    window.addEventListener('focus', check);
    document.addEventListener('visibilitychange', check);
    return () => {
      active = false;
      window.removeEventListener('focus', check);
      document.removeEventListener('visibilitychange', check);
    };
  }, [run.id, run.worktree_refreshed_at, reviewable, refreshing]);

  useEffect(() => {
    if (!open) return;
    function closeOutside(event: PointerEvent) {
      if (!menu.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, [open]);

  if (!available) return null;

  async function perform(target: WorktreeTarget | 'copy' | 'refresh') {
    if (!path) return;
    if (open) {
      setOpen(false);
      trigger.current?.focus();
    }
    setBusy(true);
    setMessage('');
    setError('');
    try {
      if (target === 'refresh') {
        setRefreshing(true);
        const { changed } = await api<{ changed: boolean }>(`/runs/${run.id}/refresh-worktree`, 'POST');
        setStale(false);
        setMessage(changed ? 'Diff actualisé. Relisez les changements.' : 'Diff déjà à jour.');
        onRefreshed?.();
      } else if (target === 'copy') {
        await navigator.clipboard.writeText(path);
        setMessage('Chemin copié');
      } else {
        await api(`/runs/${run.id}/open-worktree`, 'POST', { target });
      }
    } catch (e) {
      setError(target === 'copy' ? `Copie impossible. Chemin du worktree : ${path}`
        : e instanceof Error ? e.message : 'Ouverture impossible.');
    } finally {
      setRefreshing(false);
      setBusy(false);
    }
  }

  return (
    <div role="group" aria-label="Worktree local" className="flex flex-wrap items-center gap-gutter-sm">
      <div
        ref={menu}
        className="relative"
        onBlur={event => {
          if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
        }}
        onKeyDown={event => {
          if (event.key === 'Escape' && open) {
            setOpen(false);
            trigger.current?.focus();
          }
        }}
      >
        <button
          type="button"
          className={secondaryButton}
          ref={trigger}
          aria-expanded={open}
          disabled={busy}
          onClick={() => setOpen(value => !value)}
        >
          <Icon name="folder" size={16} />
          Ouvrir le worktree
          <Icon name="chevron_down" size={16} />
        </button>
        {open && (
          <div className="absolute left-0 top-full z-20 mt-1 w-max min-w-full rounded border border-light-outline-variant bg-light-surface-container-lowest p-1 shadow-md">
            {[...available, 'copy' as const].map(target => (
              <button
                key={target}
                type="button"
                className="block w-full text-left rounded px-gutter-md py-gutter-sm font-label text-label-lg hover:bg-light-surface-container focus-visible:bg-light-surface-container"
                onClick={() => void perform(target)}
              >
                {target === 'copy' ? 'Copier le chemin' : labels[target]}
              </button>
            ))}
          </div>
        )}
      </div>
      {reviewable && (
        <div className={stale ? 'flex w-full flex-wrap items-center justify-between gap-gutter-sm rounded bg-status-warning-bg text-status-warning-fg p-gutter-sm' : undefined}>
          {stale && <span role="status">Le worktree a été modifié</span>}
          <button type="button" className={secondaryButton} disabled={busy} onClick={() => void perform('refresh')}>
            Actualiser le diff
          </button>
        </div>
      )}
      {message && <span role="status" className="font-body text-body-sm text-light-primary">{message}</span>}
      {error && <span role="alert" className="font-body text-body-sm text-light-error break-all">{error}</span>}
    </div>
  );
}
