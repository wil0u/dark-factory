import type { ReactNode } from 'react';
import { safeUrl } from '../../api';
import type { Run } from '../../types/factory';
import { Icon } from '../Icon';

export function ExternalLink({ url, children }: { url?: string | null; children: ReactNode }) {
  const href = safeUrl(url);
  if (!href) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
    >
      <span>{children}</span>
      <Icon name="open_in_new" size={14} />
    </a>
  );
}

export function ExportLinks({ run, compact = false }: { run: Run; compact?: boolean }) {
  const size = compact ? 'py-gutter-xs text-label-md' : 'py-gutter-sm text-label-md';
  const className = `inline-flex items-center justify-center px-gutter-md ${size} rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100`;
  return (
    <div className="flex flex-wrap items-center gap-gutter-sm">
      <a
        className={className}
        href={`/api/v1/runs/${run.id}/artifacts/changes.patch`}
        download
        title="Toutes les modifications de la tâche, commitées ou non, à appliquer avec git apply"
      >
        Exporter le patch
      </a>
      <a
        className={className}
        href={`/api/v1/runs/${run.id}/artifacts/changes.bundle`}
        download
        title="Les commits de la branche de tâche, à récupérer avec git fetch"
      >
        Exporter les commits
      </a>
    </div>
  );
}
