import { AppRoute } from '../types/factory';

interface SidebarProps {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute) => void;
  ticketCount: number;
  runningCount: number;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function Sidebar({
  activeRoute,
  onNavigate,
  ticketCount,
  runningCount,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const handleNav = (route: AppRoute) => {
    onNavigate(route);
    onCloseMobile();
  };

  const navContent = (
    <div className="flex flex-col justify-between h-full">
      <div className="flex flex-col gap-gutter-xl">
        {/* Logo */}
        <div className="flex items-center justify-between gap-gutter-md px-gutter-xs">
          <div className="flex items-center gap-gutter-md">
            <div className="w-8 h-8 rounded bg-light-primary text-light-on-primary flex items-center justify-center font-mono text-mono-sm font-medium shrink-0">
              df
            </div>
            <div className="flex flex-col">
              <span className="font-headline text-title-sm tracking-wide text-light-on-surface font-semibold whitespace-nowrap">
                DARK FACTORY
              </span>
              <span className="font-body text-body-sm text-light-on-surface-variant whitespace-nowrap">
                Votre atelier de code
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Fermer le menu"
            className="md:hidden p-1 rounded text-light-on-surface-variant hover:bg-light-surface-container"
          >
            <span className="material-symbols-outlined text-[20px]" aria-hidden="true">
              close
            </span>
          </button>
        </div>

        {/* Navigation principale */}
        <nav aria-label="Navigation principale" className="flex flex-col gap-gutter-xs">
          <button
            type="button"
            onClick={() => handleNav('tickets')}
            aria-current={activeRoute === 'tickets' ? 'page' : undefined}
            className={`w-full flex items-center justify-between px-gutter-md py-gutter-sm rounded font-label text-label-lg transition-colors duration-100 whitespace-nowrap ${
              activeRoute === 'tickets'
                ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                : 'text-light-on-surface-variant hover:bg-light-surface-container hover:text-light-on-surface'
            }`}
          >
            <span className="flex items-center gap-gutter-sm">
              <span
                className={`material-symbols-outlined text-[18px] ${
                  activeRoute === 'tickets' ? 'text-light-primary' : ''
                }`}
                aria-hidden="true"
              >
                inbox
              </span>
              <span>Mes tickets</span>
            </span>
            <span
              role="status"
              className="inline-flex items-center justify-center px-gutter-sm py-0.5 rounded-full bg-light-surface-container text-light-on-surface-variant font-label text-label-sm tabular-nums"
            >
              <span>{ticketCount}</span>
            </span>
          </button>

          <button
            type="button"
            onClick={() => handleNav('executions')}
            aria-current={activeRoute === 'executions' ? 'page' : undefined}
            className={`w-full flex items-center justify-between px-gutter-md py-gutter-sm rounded font-label text-label-lg transition-colors duration-100 whitespace-nowrap ${
              activeRoute === 'executions'
                ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                : 'text-light-on-surface-variant hover:bg-light-surface-container hover:text-light-on-surface'
            }`}
          >
            <span className="flex items-center gap-gutter-sm">
              <span
                className={`material-symbols-outlined text-[18px] ${
                  activeRoute === 'executions' ? 'text-light-primary' : ''
                }`}
                aria-hidden="true"
              >
                play_circle
              </span>
              <span>Exécutions</span>
            </span>
            {runningCount > 0 ? (
              <span
                role="status"
                className="inline-flex items-center justify-center gap-gutter-xs px-gutter-sm py-0.5 rounded-full bg-status-info-bg text-status-info-fg font-label text-label-sm tabular-nums"
              >
                <span
                  className="inline-block w-1.5 h-1.5 rounded-full bg-status-info-fg animate-pulse"
                  aria-hidden="true"
                />
                <span>{runningCount}</span>
              </span>
            ) : (
              <span
                role="status"
                className="inline-flex items-center justify-center px-gutter-sm py-0.5 rounded-full bg-light-surface-container text-light-on-surface-variant font-label text-label-sm tabular-nums"
              >
                <span>0</span>
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => handleNav('configuration')}
            aria-current={activeRoute === 'configuration' ? 'page' : undefined}
            className={`w-full flex items-center justify-between px-gutter-md py-gutter-sm rounded font-label text-label-lg transition-colors duration-100 whitespace-nowrap ${
              activeRoute === 'configuration'
                ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                : 'text-light-on-surface-variant hover:bg-light-surface-container hover:text-light-on-surface'
            }`}
          >
            <span className="flex items-center gap-gutter-sm">
              <span
                className={`material-symbols-outlined text-[18px] ${
                  activeRoute === 'configuration' ? 'text-light-primary' : ''
                }`}
                aria-hidden="true"
              >
                tune
              </span>
              <span>Configuration</span>
            </span>
          </button>
        </nav>
      </div>

      {/* Pied de barre latérale */}
      <div className="flex flex-col gap-gutter-sm pt-gutter-lg border-t border-light-outline-variant">
        <div className="flex items-center gap-gutter-sm px-gutter-xs">
          <span
            className="inline-block w-2 h-2 rounded-full bg-light-primary shrink-0"
            aria-hidden="true"
          />
          <span className="font-label text-label-md text-light-on-surface">
            Démonstration locale
          </span>
        </div>
        <p className="px-gutter-xs font-body text-body-sm text-light-on-surface-variant">
          Vous décidez ce qui démarre.
        </p>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop sidebar */}
      <aside className="hidden md:flex w-60 shrink-0 min-h-screen bg-light-surface-container-low border-r border-light-outline-variant flex-col justify-between p-gutter-lg">
        {navContent}
      </aside>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/30"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-50 w-64 max-w-full min-h-screen bg-light-surface-container-low border-r border-light-outline-variant flex flex-col justify-between p-gutter-lg">
            {navContent}
          </aside>
        </div>
      )}
    </>
  );
}
