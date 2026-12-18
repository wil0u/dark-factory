import { useEffect, useId, useRef, useState, type PointerEvent, type ReactNode } from 'react';
import { useLayout } from './Layout';

interface MasterDetailProps {
  label: string;
  list: ReactNode;
  detail: ReactNode;
  /** An item was opened explicitly: small screens show it alone, with a way back to the list. */
  showDetail: boolean;
  onBack: () => void;
  backLabel: string;
}

const dividerWidth = 20;

/** Avoid squeezing the list or detail into an unreadable column on small desktop windows. */
function limits(width: number) {
  if (width < 640) return { min: 25, max: 70 };
  const minList = Math.ceil(260 / width * 100);
  const minDetail = Math.ceil(360 / width * 100);
  return { min: Math.max(25, minList), max: Math.min(70, 100 - minDetail) };
}

/** List and detail side by side on large screens; one at a time on phones. */
export function MasterDetail({ label, list, detail, showDetail, onBack, backLabel }: MasterDetailProps) {
  const { view, layout, save, mode, setMode } = useLayout();
  const container = useRef<HTMLElement>(null);
  const listId = useId();
  const [width, setWidth] = useState(0);
  const [drag, setDrag] = useState<number | null>(null);
  const { min, max } = limits(width);
  const clamp = (n: number) => Math.min(max, Math.max(min, Math.round(n)));
  const ratio = clamp(drag ?? (view === 'configuration' ? undefined : layout[view]) ?? 42);
  const split = mode === 'split';

  useEffect(() => {
    if (!container.current || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width - dividerWidth));
    observer.observe(container.current);
    return () => observer.disconnect();
  }, []);

  function pointerRatio(event: PointerEvent) {
    const rect = container.current!.getBoundingClientRect();
    return clamp(100 * (event.clientX - rect.left - dividerWidth / 2) / (rect.width - dividerWidth));
  }

  return (
    <section
      ref={container}
      aria-label={label}
      className={`min-w-0 items-start flex-1 ${split ? 'lg:grid' : ''} ${drag !== null ? 'select-none' : ''}`}
      style={{ gridTemplateColumns: `minmax(0, ${ratio}fr) ${dividerWidth}px minmax(0, ${100 - ratio}fr)` }}
    >
      <div id={listId} className={`min-w-0 ${showDetail ? 'hidden' : ''} ${mode === 'detail' ? 'lg:hidden' : 'lg:block'}`}>{list}</div>
      {split && (
        <div
          role="separator"
          tabIndex={0}
          aria-label="Largeur de la liste"
          aria-controls={listId}
          aria-orientation="vertical"
          aria-valuemin={min}
          aria-valuemax={max}
          aria-valuenow={ratio}
          aria-valuetext={`${ratio} %`}
          title="Redimensionner la liste (flèches gauche et droite)"
          className="group hidden lg:flex justify-center self-stretch cursor-col-resize touch-none rounded focus-visible:outline-2 focus-visible:outline-light-primary"
          onPointerDown={(event) => {
            if (event.button !== 0 || !event.isPrimary) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            setDrag(ratio);
          }}
          onPointerMove={(event) => {
            if (event.currentTarget.hasPointerCapture(event.pointerId)) setDrag(pointerRatio(event));
          }}
          onPointerUp={(event) => {
            if (event.currentTarget.hasPointerCapture(event.pointerId)) {
              save({ [view]: pointerRatio(event) });
              setDrag(null);
            }
          }}
          onLostPointerCapture={() => setDrag(null)}
          onKeyDown={(event) => {
            const values: Record<string, number> = { ArrowLeft: ratio - 2, ArrowRight: ratio + 2, Home: min, End: max };
            if (event.key === 'Enter') {
              event.preventDefault();
              // Keep a keyboard path back when the separator itself disappears.
              document.getElementById('split-view')?.focus();
              setMode('detail');
            } else if (Object.hasOwn(values, event.key)) {
              event.preventDefault();
              save({ [view]: clamp(values[event.key]) });
            }
          }}
        >
          <span className="sticky top-1/3 mt-16 h-12 w-1 rounded-full bg-light-outline-variant group-hover:bg-light-primary group-focus:bg-light-primary" />
        </div>
      )}
      <div className={`@container min-w-0 flex-col gap-gutter-sm ${showDetail ? 'flex' : 'hidden'} ${mode === 'list' ? 'lg:hidden' : 'lg:flex'}`}>
        {showDetail && (
          <button
            type="button"
            onClick={onBack}
            className="lg:hidden self-start inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded font-label text-label-lg text-light-primary hover:bg-light-surface-container"
          >
            <span aria-hidden="true">←</span> {backLabel}
          </button>
        )}
        {detail}
      </div>
    </section>
  );
}

export const listCardClass =
  'rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden';
