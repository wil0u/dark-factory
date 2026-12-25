import { useState } from 'react';
import { api } from '../../api';
import type { Run, WorktreeTarget } from '../../types/factory';
import { Icon } from '../Icon';
import { secondaryButton } from './buttons';

const labels: Record<WorktreeTarget, string> = {
  folder: 'Ouvrir le worktree',
  vscode: 'VS Code',
  zed: 'Zed',
};

export function WorktreeActions({ run, onRefreshed }: { run: Run; onRefreshed?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const path = run.workspace?.path;
  if (run.execution_mode !== 'local' || !path || run.workspace_removed || !run.worktree_targets) return null;

  async function perform(target: WorktreeTarget | 'copy' | 'refresh') {
    if (!path) return;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      if (target === 'refresh') {
        const { changed } = await api<{ changed: boolean }>(`/runs/${run.id}/refresh-worktree`, 'POST');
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
      setBusy(false);
    }
  }

  return (
    <div role="group" aria-label="Worktree local" className="flex flex-wrap items-center gap-gutter-sm">
      {run.worktree_targets.map(target => (
        <button
          key={target}
          type="button"
          className={secondaryButton}
          disabled={busy}
          aria-label={target === 'folder' ? labels.folder : `Ouvrir le worktree dans ${labels[target]}`}
          onClick={() => void perform(target)}
        >
          {target === 'folder' && <Icon name="folder" size={16} />}
          {labels[target]}
        </button>
      ))}
      <button type="button" className={secondaryButton} disabled={busy} onClick={() => void perform('copy')}>
        Copier le chemin
      </button>
      {onRefreshed && ['awaiting_review', 'completed', 'failed', 'interrupted'].includes(run.status) && (
        <button type="button" className={secondaryButton} disabled={busy} onClick={() => void perform('refresh')}>
          Actualiser le diff
        </button>
      )}
      {message && <span role="status" className="font-body text-body-sm text-light-primary">{message}</span>}
      {error && <span role="alert" className="font-body text-body-sm text-light-error break-all">{error}</span>}
    </div>
  );
}
