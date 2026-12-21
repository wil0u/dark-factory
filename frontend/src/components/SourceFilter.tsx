import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { Icon } from './Icon';
import { SourceBadge } from './SourceBadge';
import { sourceKindLabel } from '../utils/sourceColors';

export const SOURCE_PILL_THRESHOLD = 6;

export interface SourceFilterOption {
  id: string;
  label: string;
  kind?: string | null;
  color: string;
  count: number;
}

interface SourceFilterProps {
  sources: SourceFilterOption[];
  selected: string[];
  onToggle: (sourceId: string) => void;
  onClear: () => void;
}

export function SourceFilter({ sources, selected, onToggle, onClear }: SourceFilterProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const containerRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const selectedSet = useMemo(() => new Set(selected), [selected]);
  const useDropdown = sources.length > SOURCE_PILL_THRESHOLD;

  useEffect(() => {
    if (!open) return;
    searchRef.current?.focus();
    const onPointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const filteredOptions = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sources;
    return sources.filter(
      (source) =>
        source.id.toLowerCase().includes(q) ||
        source.label.toLowerCase().includes(q) ||
        sourceKindLabel(source.kind).toLowerCase().includes(q)
    );
  }, [sources, query]);

  if (sources.length === 0) return null;

  if (!useDropdown) {
    return (
      <div
        role="group"
        aria-label="Filtrer par source"
        className="flex flex-wrap items-center gap-gutter-xs"
      >
        <button
          type="button"
          aria-pressed={selected.length === 0}
          onClick={onClear}
          className={`inline-flex items-center gap-1.5 px-gutter-sm py-1 rounded-full border font-label text-label-md transition-colors duration-100 ${
            selected.length === 0
              ? 'bg-light-secondary-container text-light-on-secondary-container border-light-primary/40'
              : 'bg-light-surface-container-lowest text-light-on-surface-variant border-light-outline-variant hover:bg-light-surface-container'
          }`}
        >
          Toutes
        </button>
        {sources.map((source) => {
          const isSelected = selectedSet.has(source.id);
          return (
            <button
              key={source.id}
              type="button"
              data-source-id={source.id}
              data-source-color={source.color}
              style={{ '--source-color': source.color } as CSSProperties}
              aria-pressed={isSelected}
              title={source.label}
              onClick={() => onToggle(source.id)}
              className="source-filter-pill inline-flex items-center gap-1.5 max-w-full px-gutter-sm py-1 rounded-full border font-label text-label-md transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
            >
              <span
                aria-hidden="true"
                className="w-2.5 h-2.5 rounded-full shrink-0"
                style={{ backgroundColor: source.color }}
              />
              <span className="truncate max-w-[140px]">{source.id}</span>
              <span className="font-mono text-mono-xs opacity-75 tabular-nums">({source.count})</span>
            </button>
          );
        })}
      </div>
    );
  }

  const selectedOptions = sources.filter((source) => selectedSet.has(source.id));
  const summaryLabel =
    selected.length === 0
      ? `Toutes les sources (${sources.length})`
      : selected.length === 1
        ? selected[0]
        : `${selected.length} sources sélectionnées`;

  return (
    <div ref={containerRef} className="relative flex flex-col gap-gutter-xs">
      <div className="relative">
        <button
          type="button"
          aria-label="Filtrer par source"
          aria-haspopup="listbox"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className="w-full min-w-0 flex items-center justify-between gap-gutter-sm px-gutter-sm py-gutter-xs rounded border border-light-outline-variant bg-light-surface-container-lowest font-body text-body-md text-light-on-surface hover:bg-light-surface-container-low transition-colors duration-100"
        >
          <span className="flex items-center gap-1.5 min-w-0 truncate">
            {selectedOptions.length > 0 && (
              <span className="inline-flex items-center gap-1 shrink-0" aria-hidden="true">
                {selectedOptions.slice(0, 4).map((source) => (
                  <span
                    key={source.id}
                    className="w-2.5 h-2.5 rounded-full"
                    style={{ backgroundColor: source.color }}
                  />
                ))}
              </span>
            )}
            <span className="truncate">{summaryLabel}</span>
          </span>
          <Icon name="chevron_down" size={16} className={`shrink-0 text-light-on-surface-variant transition-transform duration-100 ${open ? 'rotate-180' : ''}`} />
        </button>

        {open && (
          <div className="absolute left-0 right-0 mt-1 z-30 rounded border border-light-outline-variant bg-light-surface-container-lowest shadow-md p-gutter-sm flex flex-col gap-gutter-sm">
            <div className="relative flex items-center">
              <Icon name="search" size={15} className="absolute left-2.5 text-light-on-surface-variant pointer-events-none" />
              <input
                ref={searchRef}
                type="search"
                aria-label="Rechercher une source"
                placeholder="Rechercher une source..."
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                className="w-full pl-8 pr-gutter-sm py-1 rounded border border-light-outline-variant bg-light-surface-container-low font-body text-body-sm text-light-on-surface focus:border-light-primary focus:outline-none"
              />
            </div>

            <div
              role="listbox"
              aria-label="Sources disponibles"
              aria-multiselectable="true"
              className="max-h-56 overflow-y-auto flex flex-col gap-0.5"
            >
              {filteredOptions.length === 0 ? (
                <p className="px-gutter-sm py-gutter-md text-center font-body text-body-sm text-light-on-surface-variant">
                  Aucune source correspondante
                </p>
              ) : (
                filteredOptions.map((source) => {
                  const isSelected = selectedSet.has(source.id);
                  return (
                    <button
                      key={source.id}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      onClick={() => onToggle(source.id)}
                      className={`w-full text-left px-gutter-sm py-1.5 rounded flex items-center justify-between gap-gutter-sm font-body text-body-sm transition-colors duration-100 ${
                        isSelected
                          ? 'bg-light-secondary-container/45 text-light-on-surface'
                          : 'text-light-on-surface hover:bg-light-surface-container-low'
                      }`}
                    >
                      <span className="flex items-center gap-gutter-sm min-w-0">
                        <span
                          aria-hidden="true"
                          className={`w-4 h-4 rounded border inline-flex items-center justify-center shrink-0 ${
                            isSelected
                              ? 'bg-light-primary border-light-primary text-light-on-primary'
                              : 'border-light-outline-variant bg-light-surface-container-lowest'
                          }`}
                        >
                          {isSelected && <Icon name="check" size={12} />}
                        </span>
                        <span
                          aria-hidden="true"
                          className="w-2.5 h-2.5 rounded-full shrink-0"
                          style={{ backgroundColor: source.color }}
                        />
                        <span className="truncate font-mono text-mono-xs">{source.id}</span>
                        <span className="truncate text-light-on-surface-variant">{sourceKindLabel(source.kind)}</span>
                      </span>
                      <span className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums shrink-0">
                        {source.count}
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            {selected.length > 0 && (
              <div className="pt-gutter-xs border-t border-light-outline-variant flex justify-end">
                <button
                  type="button"
                  onClick={() => {
                    onClear();
                    setQuery('');
                  }}
                  className="font-label text-label-sm text-light-primary hover:underline"
                >
                  Effacer la sélection
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {selectedOptions.length > 0 && (
        <div className="flex flex-wrap items-center gap-gutter-xs">
          {selectedOptions.map((source) => (
            <SourceBadge
              key={source.id}
              sourceId={source.id}
              kind={source.kind}
              color={source.color}
              tooltip={source.label}
              active
              onClick={() => onToggle(source.id)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
