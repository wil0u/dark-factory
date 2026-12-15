import { Icon } from './Icon';

export function RefreshButton({ onRefresh, isRefreshing }: { onRefresh: () => void; isRefreshing: boolean }) {
  return (
    <button
      type="button"
      onClick={onRefresh}
      disabled={isRefreshing}
      className="shrink-0 inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary disabled:opacity-60"
    >
      <Icon name="refresh" size={16} className={isRefreshing ? 'animate-spin' : ''} />
      <span>{isRefreshing ? 'Actualisation...' : 'Actualiser'}</span>
    </button>
  );
}

export function PageHeader({
  eyebrow,
  title,
  subtitle,
  onRefresh,
  isRefreshing,
  actions,
}: {
  eyebrow: string;
  title: string;
  subtitle: string;
  onRefresh: () => void;
  isRefreshing: boolean;
  actions?: React.ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-gutter-xl">
      <div className="flex flex-col gap-gutter-xs">
        <span className="font-mono text-mono-xs text-light-primary tracking-wider uppercase">{eyebrow}</span>
        <h1 className="font-headline text-headline-lg text-light-on-surface text-balance">{title}</h1>
        <p className="font-body text-body-md text-light-on-surface-variant text-pretty">{subtitle}</p>
      </div>
      <div className="flex flex-wrap items-center gap-gutter-sm">
        {actions}
        <RefreshButton onRefresh={onRefresh} isRefreshing={isRefreshing} />
      </div>
    </header>
  );
}

export function Indicator({ dotClass, pulse = false, children }: { dotClass: string; pulse?: boolean; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-gutter-sm">
      <span className={`inline-block w-2 h-2 rounded-full ${dotClass} ${pulse ? 'animate-pulse' : ''}`} aria-hidden="true" />
      <span className="font-label text-label-lg text-light-on-surface tabular-nums">{children}</span>
    </div>
  );
}

export function IndicatorRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <section
      aria-label={label}
      className="flex flex-wrap items-center justify-between gap-gutter-md px-gutter-lg py-gutter-md rounded-md bg-light-surface-container-lowest border border-light-outline-variant"
    >
      <div className="flex flex-wrap items-center gap-gutter-xl">{children}</div>
      <div className="flex items-center gap-gutter-xs text-light-primary font-label text-label-md">
        <Icon name="check" size={16} />
        <span>Accord humain avant chaque lancement</span>
      </div>
    </section>
  );
}

export function FilterButton({ selected, onClick, children }: { selected: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      className={`px-gutter-md py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
        selected
          ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
          : 'text-light-on-surface-variant hover:bg-light-surface-container'
      }`}
    >
      {children}
    </button>
  );
}

export function plural(count: number, one: string, many: string) {
  return `${count} ${count > 1 ? many : one}`;
}
