import { useEffect, useState } from 'react';
import { api, safeUrl } from '../../api';
import type { PullRequest, Run } from '../../types/factory';
import { Icon } from '../Icon';
import { primaryButton, secondaryButton } from './buttons';

/** Publishing is the operator's act: two clicks, and only for a GitHub ticket's local worktree. */
export function PullRequestAction({ run, onPublished }: { run: Run; onPublished?: () => void }) {
  const [published, setPublished] = useState<PullRequest | null>(run.pull_request ?? null);
  const [confirming, setConfirming] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setPublished(run.pull_request ?? null);
    setConfirming(false);
    setError('');
  }, [run.id, run.pull_request?.head_sha]);

  const publish = async () => {
    setPublishing(true);
    setError('');
    try {
      const result = await api<Run>(`/runs/${run.id}/pull-request`, 'POST');
      setPublished(result.pull_request ?? null);
      setConfirming(false);
      onPublished?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPublishing(false);
    }
  };

  const link = published ? safeUrl(published.url) : undefined;
  const branch = run.workspace?.branch;
  return (
    <div className="flex flex-col gap-gutter-sm p-gutter-md rounded border border-light-outline-variant bg-light-surface-container-low">
      <div className="flex flex-wrap items-center justify-between gap-gutter-md">
        <div className="flex flex-col gap-gutter-xs min-w-0">
          <span className="font-title text-title-sm text-light-on-surface">Pull request GitHub</span>
          {published ? (
            <span className="font-body text-body-sm text-light-on-surface-variant">
              {link ? (
                <a href={link} target="_blank" rel="noreferrer" className="text-light-primary underline inline-flex items-center gap-gutter-xs">
                  PR #{published.number} <Icon name="open_in_new" size={14} />
                </a>
              ) : (
                <>PR #{published.number}</>
              )}{' '}
              vers <span className="font-mono text-mono-xs">{published.base}</span>. Après une correction, mettez-la à jour.
            </span>
          ) : (
            <span className="font-body text-body-sm text-light-on-surface-variant">
              Publie la branche <span className="font-mono text-mono-xs break-all">{branch}</span> sur GitHub et ouvre une PR
              liée au ticket. Relisez le diff avant.
            </span>
          )}
        </div>
        {confirming ? (
          <div className="flex items-center gap-gutter-sm shrink-0">
            <button type="button" disabled={publishing} onClick={publish} className={primaryButton}>
              {publishing ? 'Publication...' : published ? 'Confirmer la mise à jour' : 'Confirmer la publication'}
            </button>
            <button
              type="button"
              disabled={publishing}
              onClick={() => setConfirming(false)}
              className="font-label text-label-md text-light-on-surface-variant hover:text-light-on-surface"
            >
              Annuler
            </button>
          </div>
        ) : (
          <button type="button" onClick={() => setConfirming(true)} className={secondaryButton}>
            {published ? 'Mettre à jour la PR' : 'Créer la PR'}
          </button>
        )}
      </div>
      {error && (
        <div role="alert" className="px-gutter-md py-gutter-sm rounded flex items-center gap-gutter-sm bg-status-error-bg text-status-error-fg font-body text-body-sm break-words">
          <Icon name="error" size={16} />
          <span className="min-w-0">{error}</span>
        </div>
      )}
    </div>
  );
}
