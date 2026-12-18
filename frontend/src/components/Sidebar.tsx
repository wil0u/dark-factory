import type { AppRoute } from '../types/factory';
import { Icon, type IconName } from './Icon';
import { useLayout } from './Layout';

interface NavigationProps {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute) => void;
  ticketCount: number;
  /** Plans the operator has to read: drafts. */
  planCount: number;
  runningCount: number;
  demo: boolean;
}

interface NavItem {
  route: AppRoute;
  label: string;
  /** Shorter label for the phone tab bar. */
  short: string;
  icon: IconName;
}

export const NAV_ITEMS: NavItem[] = [
  { route: 'tickets', label: 'Mes tickets', short: 'Tickets', icon: 'inbox' },
  { route: 'plans', label: 'Plans', short: 'Plans', icon: 'description' },
  { route: 'executions', label: 'Exécutions', short: 'Exécutions', icon: 'play_circle' },
  { route: 'configuration', label: 'Configuration', short: 'Réglages', icon: 'tune' },
];

const neutralCount =
  'inline-flex items-center justify-center px-gutter-sm py-0.5 rounded-full bg-light-surface-container text-light-on-surface-variant font-label text-label-sm tabular-nums';

function Count({ route, ticketCount, planCount, runningCount }: Pick<NavigationProps, 'ticketCount' | 'planCount' | 'runningCount'> & { route: AppRoute }) {
  if (route === 'tickets') return <span className={neutralCount}>{ticketCount}</span>;
  if (route === 'plans') return <span className={neutralCount} title="Brouillons à relire">{planCount}</span>;
  if (route !== 'executions') return null;
  if (!runningCount) return <span className={neutralCount}>0</span>;
  return (
    <span className="inline-flex items-center justify-center gap-gutter-xs px-gutter-sm py-0.5 rounded-full bg-status-info-bg text-status-info-fg font-label text-label-sm tabular-nums">
      <span className="inline-block w-1.5 h-1.5 rounded-full bg-status-info-fg animate-pulse" aria-hidden="true" />
      <span>{runningCount}</span>
    </span>
  );
}

/** Side bar on large screens. */
export function Sidebar({ activeRoute, onNavigate, ticketCount, planCount, runningCount, demo }: NavigationProps) {
  const { layout } = useLayout();
  return (
    <aside id="navigation" className={`hidden ${layout.sidebar_closed ? '' : 'md:flex'} w-60 shrink-0 min-h-screen bg-light-surface-container-low border-r border-light-outline-variant flex-col justify-between p-gutter-lg`}>
      <div className="flex flex-col gap-gutter-xl">
        <div className="flex items-center gap-gutter-md px-gutter-xs">
          <div className="w-8 h-8 rounded bg-light-primary text-light-on-primary flex items-center justify-center font-mono text-mono-sm font-medium shrink-0">
            df
          </div>
          <div className="flex flex-col">
            <span className="font-headline text-title-sm tracking-wide text-light-on-surface font-semibold whitespace-nowrap">
              DARK FACTORY
            </span>
            <span className="font-body text-body-sm text-light-on-surface-variant whitespace-nowrap">Votre atelier de code</span>
          </div>
        </div>

        <nav aria-label="Navigation principale" className="flex flex-col gap-gutter-xs">
          {NAV_ITEMS.map((item) => {
            const active = activeRoute === item.route;
            return (
              <button
                key={item.route}
                type="button"
                onClick={() => onNavigate(item.route)}
                aria-current={active ? 'page' : undefined}
                className={`w-full flex items-center justify-between px-gutter-md py-gutter-sm rounded font-label text-label-lg transition-colors duration-100 whitespace-nowrap ${
                  active
                    ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                    : 'text-light-on-surface-variant hover:bg-light-surface-container hover:text-light-on-surface'
                }`}
              >
                <span className="flex items-center gap-gutter-sm">
                  <Icon name={item.icon} className={active ? 'text-light-primary' : ''} />
                  <span>{item.label}</span>
                </span>
                <Count route={item.route} ticketCount={ticketCount} planCount={planCount} runningCount={runningCount} />
              </button>
            );
          })}
        </nav>
      </div>

      <div className="flex flex-col gap-gutter-sm pt-gutter-lg border-t border-light-outline-variant">
        <div className="flex items-center gap-gutter-sm px-gutter-xs">
          <span className="inline-block w-2 h-2 rounded-full bg-light-primary shrink-0" aria-hidden="true" />
          <span className="font-label text-label-md text-light-on-surface">{demo ? 'Démonstration locale' : 'Espace personnel'}</span>
        </div>
        <p className="px-gutter-xs font-body text-body-sm text-light-on-surface-variant">Vous décidez ce qui démarre.</p>
      </div>
    </aside>
  );
}

/** Tab bar at the bottom of the screen on phones. */
export function MobileNav({ activeRoute, onNavigate, runningCount }: Pick<NavigationProps, 'activeRoute' | 'onNavigate' | 'runningCount'>) {
  return (
    <nav
      aria-label="Navigation mobile"
      className="md:hidden fixed bottom-0 inset-x-0 z-40 bg-light-surface-container-low border-t border-light-outline-variant flex pb-[env(safe-area-inset-bottom)]"
    >
      {NAV_ITEMS.map((item) => {
        const active = activeRoute === item.route;
        return (
          <button
            key={item.route}
            type="button"
            onClick={() => onNavigate(item.route)}
            aria-current={active ? 'page' : undefined}
            className={`relative flex-1 flex flex-col items-center gap-0.5 pt-gutter-sm pb-gutter-xs font-label text-label-sm ${
              active ? 'text-light-primary' : 'text-light-on-surface-variant'
            }`}
          >
            <Icon name={item.icon} size={22} />
            <span>{item.short}</span>
            {item.route === 'executions' && runningCount > 0 && (
              <span
                className="absolute top-1 left-1/2 ml-2 min-w-4 h-4 px-1 rounded-full bg-status-info-fg text-light-on-primary text-[10px] leading-4 tabular-nums"
                aria-label={`${runningCount} en cours`}
              >
                {runningCount}
              </span>
            )}
          </button>
        );
      })}
    </nav>
  );
}
