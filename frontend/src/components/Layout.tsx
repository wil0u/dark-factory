import { createContext, useContext, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { api } from '../api';
import type { AppRoute, Layout } from '../types/factory';
import { Icon } from './Icon';

type Mode = 'list' | 'split' | 'detail';
interface Display {
  view: AppRoute;
  layout: Layout;
  save: (change: Layout) => void;
  mode: Mode;
  setMode: (mode: Mode) => void;
}

const LayoutContext = createContext<Display>({
  view: 'tickets', layout: {}, save: () => {}, mode: 'split', setMode: () => {},
});
export const useLayout = () => useContext(LayoutContext);

export function useOpenItem(select: (id: string) => void) {
  const { mode, setMode } = useLayout();
  return (id: string) => {
    if (mode === 'list') setMode('detail');
    select(id);
  };
}

export function LayoutProvider({ view, saved, onError, children }: {
  view: AppRoute;
  saved?: Layout;
  onError: (message: string) => void;
  children: ReactNode;
}) {
  const [changes, setChanges] = useState<Layout>({});
  const [panels, setPanels] = useState<Partial<Record<AppRoute, Mode>>>({});
  const queue = useRef(Promise.resolve());
  const layout = { ...saved, ...changes };
  useLayoutEffect(() => {
    const root = document.documentElement;
    const system = window.matchMedia?.('(prefers-color-scheme: dark)');
    const automatic = !layout.theme || layout.theme === 'system';
    const apply = () => {
      root.dataset.theme = automatic ? (system?.matches ? 'dark' : 'light') : layout.theme;
    };
    apply();
    if (automatic) system?.addEventListener('change', apply);
    return () => {
      system?.removeEventListener('change', apply);
      delete root.dataset.theme;
    };
  }, [layout.theme]);
  function save(change: Layout) {
    setChanges((prev) => ({ ...prev, ...change }));
    // Keep rapid keyboard changes in order, even during a refresh of /state.
    queue.current = queue.current
      .then(() => api<void>('/layout', 'PATCH', change))
      .catch(() => onError('Impossible de mémoriser cet affichage. Il reste actif pour cette session.'));
  }
  return (
    <LayoutContext.Provider value={{
      view, layout, save,
      mode: panels[view] ?? 'split',
      setMode: (mode) => setPanels((prev) => ({ ...prev, [view]: mode })),
    }}>
      {children}
    </LayoutContext.Provider>
  );
}

const modes = [
  ['list', 'Liste seule', 'panel_left'],
  ['split', 'Vue partagée', 'panel_split'],
  ['detail', 'Détail seul', 'panel_right'],
] as const;

export function LayoutControls() {
  const { mode, setMode, view } = useLayout();
  if (view === 'configuration') return null;
  return (
    <div role="group" aria-label="Disposition" className="hidden lg:flex items-center p-0.5 border border-light-outline-variant rounded bg-light-surface-container-lowest">
      {modes.map(([value, label, icon]) => (
        <button
          key={value}
          id={value === 'split' ? 'split-view' : undefined}
          type="button"
          title={label}
          aria-label={label}
          aria-pressed={mode === value}
          onClick={() => setMode(value)}
          className="p-1.5 rounded-sm text-light-on-surface-variant hover:bg-light-surface-container aria-pressed:bg-light-secondary-container aria-pressed:text-light-primary"
        >
          <Icon name={icon} />
        </button>
      ))}
    </div>
  );
}

export function ThemePicker() {
  const { layout, save } = useLayout();
  return (
    <label className="inline-flex items-center gap-gutter-xs text-light-on-surface-variant font-label text-label-lg">
      Thème
      <select
        value={layout.theme ?? 'system'}
        onChange={(event) => save({ theme: event.target.value as Layout['theme'] })}
        className="px-gutter-sm py-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-lowest text-light-on-surface"
      >
        <option value="system">Système</option>
        <option value="light">Clair</option>
        <option value="dark">Sombre</option>
      </select>
    </label>
  );
}

export function SidebarToggle() {
  const { layout, save } = useLayout();
  const label = layout.sidebar_closed ? 'Afficher le menu' : 'Masquer le menu';
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      aria-expanded={!layout.sidebar_closed}
      aria-controls="navigation"
      onClick={() => save({ sidebar_closed: !layout.sidebar_closed })}
      className="hidden md:inline-flex items-center p-gutter-sm rounded hover:bg-light-surface-container text-light-on-surface-variant"
    >
      <Icon name="menu" size={20} />
    </button>
  );
}
