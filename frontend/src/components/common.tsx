import { Icon } from './Icon';
import { LayoutControls, SidebarToggle } from './Layout';

export function RefreshButton({ onRefresh, isRefreshing }: { onRefresh: () => void; isRefreshing: boolean }) {
  return (
    <button
      type="button"
      onClick={onRefresh}
      disabled={isRefreshing}
      title={isRefreshing ? 'Actualisation…' : 'Actualiser'}
      aria-label="Actualiser"
      aria-busy={isRefreshing}
      className="inline-flex items-center justify-center p-gutter-sm rounded text-light-on-surface-variant hover:bg-light-surface-container disabled:opacity-60"
    >
      <Icon name="refresh" size={20} className={isRefreshing ? 'motion-safe:animate-spin' : ''} />
    </button>
  );
}

export function PageHeader({
  title,
  onRefresh,
  isRefreshing,
  actions,
}: {
  title: string;
  onRefresh: () => void;
  isRefreshing: boolean;
  actions?: React.ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-gutter-md">
      <div className="flex items-center gap-gutter-sm">
        <SidebarToggle />
        <h1 className="font-headline text-headline-md text-light-on-surface">{title}</h1>
      </div>
      <div className="flex flex-wrap items-center gap-gutter-sm">
        <LayoutControls />
        {actions}
        <RefreshButton onRefresh={onRefresh} isRefreshing={isRefreshing} />
      </div>
    </header>
  );
}

export function FilterButton({ selected, onClick, children }: { selected: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      className={`px-gutter-sm py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
        selected
          ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
          : 'text-light-on-surface-variant hover:bg-light-surface-container'
      }`}
    >
      {children}
    </button>
  );
}
