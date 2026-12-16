import type { ReactNode } from 'react';
import { Icon } from '../../components/Icon';
import type { ExecutionMode } from '../../types/factory';

export type Feedback = { type: 'success' | 'error'; message: string } | null;

export const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const DIRTY_HINT = "Enregistrez ou annulez d'abord les modifications en cours.";

export const KIND_LABELS: Record<string, string> = { github: 'GitHub', gitlab: 'GitLab', azure_devops: 'Azure DevOps', demo: 'Démo' };

export function FeedbackLine({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null;
  return (
    <div
      role="status"
      className={`px-gutter-md py-gutter-sm rounded font-body text-body-sm flex items-center gap-gutter-sm break-words ${
        feedback.type === 'success' ? 'bg-status-success-bg text-status-success-fg' : 'bg-status-error-bg text-status-error-fg'
      }`}
    >
      <Icon name={feedback.type === 'success' ? 'check_circle' : 'error'} size={16} />
      <span className="min-w-0">{feedback.message}</span>
    </div>
  );
}

export function ModeCard({ mode, current, disabled, title, description, onSelect }: {
  mode: ExecutionMode;
  current: string;
  disabled: boolean;
  title: string;
  description: string;
  onSelect: (mode: ExecutionMode) => void;
}) {
  const selected = current === mode;
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      disabled={disabled}
      onClick={() => onSelect(mode)}
      className={`text-left p-gutter-md rounded flex items-start gap-gutter-sm transition-colors duration-100 disabled:opacity-60 ${
        selected
          ? 'border-2 border-light-primary bg-light-secondary-container/25'
          : 'border border-light-outline-variant bg-light-surface-container-lowest hover:bg-light-surface-container-low'
      }`}
    >
      <Icon
        name={selected ? 'radio_button_checked' : 'radio_button_unchecked'}
        className={`mt-0.5 ${selected ? 'text-light-primary' : 'text-light-on-surface-variant'}`}
      />
      <div className="flex flex-col gap-gutter-xs">
        <span className="font-title text-title-sm text-light-on-surface">{title}</span>
        <span className="font-body text-body-sm text-light-on-surface-variant">{description}</span>
      </div>
    </button>
  );
}

/** A titled card of the configuration page. */
export function Section({ id, title, description, aside, children }: {
  id: string;
  title: string;
  description?: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      aria-labelledby={id}
      className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-lg sm:p-gutter-xl flex flex-col gap-gutter-lg"
    >
      <div className="flex flex-wrap items-start justify-between gap-gutter-md">
        <div className="flex flex-col gap-gutter-xs">
          <h2 id={id} className="font-headline text-headline-md text-light-on-surface">
            {title}
          </h2>
          {description && <p className="font-body text-body-sm text-light-on-surface-variant">{description}</p>}
        </div>
        {aside}
      </div>
      {children}
    </section>
  );
}

export const secondaryButton =
  'inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-60';
export const primaryButton =
  'inline-flex items-center justify-center gap-gutter-xs px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-45';
