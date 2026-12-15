import type { ReactNode } from 'react';

interface MasterDetailProps {
  label: string;
  list: ReactNode;
  detail: ReactNode;
  /** An item was opened explicitly: small screens show it alone, with a way back to the list. */
  showDetail: boolean;
  onBack: () => void;
  backLabel: string;
}

/** List and detail side by side on large screens; one at a time on phones. */
export function MasterDetail({ label, list, detail, showDetail, onBack, backLabel }: MasterDetailProps) {
  return (
    <section aria-label={label} className="grid grid-cols-12 gap-gutter-lg items-start flex-1">
      <div className={`col-span-12 lg:col-span-5 ${showDetail ? 'hidden lg:block' : ''}`}>{list}</div>
      <div className={`col-span-12 lg:col-span-7 flex-col gap-gutter-sm ${showDetail ? 'flex' : 'hidden lg:flex'}`}>
        {showDetail && (
          <button
            type="button"
            onClick={onBack}
            className="lg:hidden self-start inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded font-label text-label-lg text-light-primary hover:bg-light-surface-container"
          >
            ← {backLabel}
          </button>
        )}
        {detail}
      </div>
    </section>
  );
}

export const listCardClass =
  'rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden';
