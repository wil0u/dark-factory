import type { FactoryState } from '../types/factory';
import { Icon } from './Icon';

interface StatusBannerProps {
  state: FactoryState | null;
  onGoToConfiguration: () => void;
}

/** Top bar: demo notice and the problems the backend reports (sources, orchestrator). */
export function StatusBanner({ state, onGoToConfiguration }: StatusBannerProps) {
  const problems = [
    ...(state?.sources ?? [])
      .filter((source) => source.error)
      .map((source) => ({ key: source.id, label: source.id, message: source.error!.message })),
    ...(state?.last_error ? [{ key: '_last', label: 'orchestrateur', message: state.last_error.message }] : []),
  ];
  if (!state?.demo && problems.length === 0) return null;

  return (
    <div
      className="flex bg-light-surface-container border-b border-light-outline-variant px-page-margin py-gutter-sm flex-wrap items-center justify-between gap-gutter-md"
    >
      <div className="flex items-center gap-gutter-sm min-w-0">
        {state?.demo && (
          <>
            <Icon name="info" size={16} className="text-light-primary" />
            <span className="font-mono text-mono-xs text-light-on-surface tracking-wide truncate">
              DÉMONSTRATION · Tickets simulés et agent déterministe · Aucun board ni modèle distant
            </span>
          </>
        )}
      </div>

      {problems.length > 0 && (
        <div className="flex flex-wrap items-center gap-gutter-xs">
          {problems.map((problem) => (
            <button
              key={problem.key}
              type="button"
              onClick={onGoToConfiguration}
              className="flex items-center gap-gutter-xs px-gutter-sm py-0.5 rounded-sm bg-status-attention-bg text-status-attention-fg hover:opacity-90 transition-opacity text-left"
              title="Ouvrir la configuration"
            >
              <Icon name="warning" size={14} />
              <span className="font-body text-body-sm">
                <span className="font-mono text-mono-xs">{problem.label}</span> : {problem.message}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
