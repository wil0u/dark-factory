import { SourceConnection } from '../types/factory';

interface DemoBannerProps {
  sources: SourceConnection[];
  onOpenMobileMenu: () => void;
  onGoToConfiguration: () => void;
}

export function DemoBanner({
  sources,
  onOpenMobileMenu,
  onGoToConfiguration,
}: DemoBannerProps) {
  const failingSource = sources.find((s) => !s.connected);

  return (
    <div className="bg-light-surface-container border-b border-light-outline-variant px-page-margin py-gutter-sm flex flex-wrap items-center justify-between gap-gutter-md">
      <div className="flex items-center gap-gutter-sm min-w-0">
        <button
          type="button"
          onClick={onOpenMobileMenu}
          aria-label="Ouvrir le menu"
          className="md:hidden inline-flex items-center justify-center p-1 rounded text-light-on-surface hover:bg-light-surface-container-high"
        >
          <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
            menu
          </span>
        </button>
        <span
          className="material-symbols-outlined text-[16px] text-light-primary shrink-0"
          aria-hidden="true"
        >
          science
        </span>
        <span className="font-mono text-mono-xs text-light-on-surface tracking-wide truncate">
          DÉMONSTRATION · Tickets simulés et agent déterministe
        </span>
      </div>

      {failingSource && (
        <button
          type="button"
          onClick={onGoToConfiguration}
          className="flex items-center gap-gutter-xs px-gutter-sm py-0.5 rounded-sm bg-status-attention-bg text-status-attention-fg hover:opacity-90 transition-opacity"
          title="Ouvrir Configuration pour renouveler le jeton"
        >
          <span className="material-symbols-outlined text-[14px]" aria-hidden="true">
            warning
          </span>
          <span className="font-body text-body-sm">
            <span className="font-mono text-mono-xs">{failingSource.name}</span> : jeton expiré
          </span>
        </button>
      )}
    </div>
  );
}
